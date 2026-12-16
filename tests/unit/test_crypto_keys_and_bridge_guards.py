"""Regression tests for crypto bridge, key invariants, VERSION parsing, and SSE guards."""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import Any

import pytest
import wasmtime

from ootle._crypto import CryptoProvider
from ootle._crypto import _wasm_runtime as rt
from ootle._crypto._bor import EncodedKind, decode
from ootle._crypto._bridge import _abi
from ootle._transaction_builder import TransactionBuilder
from ootle._types._sse_events import parse_finalized_event
from ootle._types.keys import OotlePublicKey, OotleSecretKey
from ootle._types.network import Network
from ootle.errors import CryptoBridgeError, InvalidArgumentError

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "update_wasm.py"


def _unsigned_json() -> str:
    return TransactionBuilder(Network.LOCAL_NET).with_max_epoch(5).build_unsigned().json


def test_public_key_rejects_non_bytes_and_wrong_length() -> None:
    bad_str: Any = "aa" * 32
    bad_buf: Any = bytearray(32)
    with pytest.raises(InvalidArgumentError, match="owner_pk must be bytes"):
        OotlePublicKey(owner_pk=bad_str, view_pk=b"\x02" * 32)
    with pytest.raises(InvalidArgumentError, match="owner_pk must be bytes"):
        OotlePublicKey(owner_pk=bad_buf, view_pk=b"\x02" * 32)
    with pytest.raises(InvalidArgumentError, match="view_pk must be 32 bytes"):
        OotlePublicKey(owner_pk=b"\x01" * 32, view_pk=b"\x02" * 31)


def test_secret_key_rejects_non_bytes_wrong_length_and_bad_network() -> None:
    bad_net: Any = 0
    bad_buf: Any = bytearray(32)
    with pytest.raises(InvalidArgumentError, match="network must be a Network"):
        OotleSecretKey(network=bad_net, owner_secret=b"\x01" * 32, view_secret=b"\x02" * 32)
    with pytest.raises(InvalidArgumentError, match="owner_secret must be bytes"):
        OotleSecretKey(
            network=Network.LOCAL_NET,
            owner_secret=bad_buf,
            view_secret=b"\x02" * 32,
        )
    with pytest.raises(InvalidArgumentError, match="owner_secret must be 32 bytes"):
        OotleSecretKey(
            network=Network.LOCAL_NET,
            owner_secret=b"\x01" * 16,
            view_secret=b"\x02" * 32,
        )
    with pytest.raises(InvalidArgumentError, match="view_secret must be 32 bytes"):
        OotleSecretKey(
            network=Network.LOCAL_NET,
            owner_secret=b"\x01" * 32,
            view_secret=b"\x02" * 33,
        )


def test_authorizers_rejects_boundary_shifted_and_bare_bytes_inputs(
    crypto: CryptoProvider,
) -> None:
    sk_a, pk_a = crypto.generate_keypair()
    _, pk_b = crypto.generate_keypair()
    tx = _unsigned_json()

    # Split chunks whose total length is still 64 (divisible by 32) must NOT be concatenated.
    shifted = [pk_a[:16], pk_a[16:] + pk_b]
    with pytest.raises(CryptoBridgeError, match=r"authorizers\[0\] must be 32-byte bytes") as exc:
        crypto.hash_unsigned_transaction(tx, bytes(32), shifted)
    assert exc.value.context == "hash_unsigned_transaction"

    with pytest.raises(CryptoBridgeError, match=r"authorizers\[0\] must be 32-byte bytes") as exc2:
        crypto.add_transaction_signer(tx, sk_a, bytes(32), [b"", pk_a])
    assert exc2.value.context == "add_transaction_signer"

    # Passing a bare 32-byte bytes buffer instead of Sequence[bytes] must be rejected cleanly.
    bare_bytes: Any = pk_a
    with pytest.raises(CryptoBridgeError, match="sequence of 32-byte public keys"):
        crypto.hash_unsigned_transaction(tx, bytes(32), bare_bytes)


def test_wasm_provider_validates_fixed_32_byte_keys(crypto: CryptoProvider) -> None:
    with pytest.raises(CryptoBridgeError, match="sk must be 32-byte bytes") as exc:
        crypto.public_key_from_secret(b"short")
    assert exc.value.context == "public_key_from_secret"

    with pytest.raises(CryptoBridgeError, match="seal_sk must be 32-byte bytes") as exc2:
        crypto.seal_transaction(_unsigned_json(), b"short")
    assert exc2.value.context == "seal_transaction"


def test_parse_version_validates_keys_order_independently_and_normalizes_sha256() -> None:
    digest_upper = hashlib.sha256(b"demo").hexdigest().upper()
    reordered = (
        "# comment line\n\n"
        f"sha256: {digest_upper}\n"
        "source: https://example.invalid/pkg\n"
        "upstream: 0.57.0\n"
        "fetched: 2026-12-16\n"
    )
    parsed = rt._parse_version(reordered)  # pyright: ignore[reportPrivateUsage]
    assert parsed.upstream == "0.57.0"
    assert parsed.sha256 == digest_upper.lower()
    assert parsed.fetched == "2026-12-16"

    with pytest.raises(CryptoBridgeError, match="duplicate key"):
        rt._parse_version(  # pyright: ignore[reportPrivateUsage]
            f"upstream: 1\nupstream: 2\nsha256: {digest_upper}\nfetched: d\nsource: s\n"
        )
    with pytest.raises(CryptoBridgeError, match="64 hex characters"):
        rt._parse_version(  # pyright: ignore[reportPrivateUsage]
            "upstream: 0.57.0\nsha256: not-a-sha256\nfetched: 2026-12-16\nsource: test\n"
        )


def test_abi_take_owned_str_frees_allocation_on_utf8_decode_error() -> None:
    freed: list[tuple[int, int, int]] = []

    def _record_free(_s: object, ptr: int, length: int, align: int) -> None:
        freed.append((ptr, length, align))

    class _FakeMemory:
        def read(self, _store: object, start: int, stop: int) -> bytes:
            assert (start, stop) == (0x8000_0010, 0x8000_0012)
            return b"\xff\xfe"

    class _FakeBridge:
        def __init__(self) -> None:
            self.store: object = object()
            self.memory: Any = _FakeMemory()
            self.exports: dict[str, Any] = {"__wbindgen_free": _record_free}

    fake_bridge: Any = _FakeBridge()
    with pytest.raises(UnicodeDecodeError):
        _abi.take_owned_str(fake_bridge, -0x7FFF_FFF0, 2)
    assert freed == [(0x8000_0010, 2, 1)]

    assert _abi._as_u32(-1) == 0xFFFF_FFFF  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(TypeError, match="expected i32"):
        _abi._as_u32(True)  # pyright: ignore[reportPrivateUsage]


def test_abi_take_externref_deallocates_slot_even_on_error() -> None:
    deallocated: list[int] = []

    def _record_dealloc(_s: object, idx: int) -> None:
        deallocated.append(idx)

    engine = wasmtime.Engine()
    store = wasmtime.Store(engine)
    table_ty = wasmtime.TableType(wasmtime.ValType.externref(), wasmtime.Limits(8, 8))
    table = wasmtime.Table(store, table_ty, None)
    table.set(store, 3, "err-obj")

    class _BridgeHolder:
        def __init__(self) -> None:
            self.store = store
            self.exports: dict[str, Any] = {
                "__wbindgen_externrefs": table,
                "__externref_table_dealloc": _record_dealloc,
            }

    fake_bridge: Any = _BridgeHolder()
    assert _abi.take_externref(fake_bridge, 3) == "err-obj"
    assert deallocated == [3]


def test_bor_decode_rejects_non_string_with_crypto_bridge_error() -> None:
    bad_input: Any = 12345
    with pytest.raises(CryptoBridgeError, match="expected base64 string") as exc:
        decode(EncodedKind.EVENT, bad_input)
    assert exc.value.context == "decodeEvent"


def test_parse_finalized_event_rejects_blank_tx_id_and_blank_outcome() -> None:
    assert parse_finalized_event(json.dumps({"transaction_id": "", "outcome": "Commit"})) is None
    assert parse_finalized_event(json.dumps({"transaction_id": "   ", "outcome": "Commit"})) is None
    assert parse_finalized_event(json.dumps({"transaction_id": "tx_1", "outcome": "  "})) == (
        "tx_1",
        None,
    )
    assert parse_finalized_event(json.dumps({"transaction_id": "tx_1", "outcome": {"": None}})) == (
        "tx_1",
        None,
    )


def test_update_wasm_rejects_path_injection_version_and_symlink_tar_entries() -> None:
    bad = subprocess.run(  # noqa: S603
        [sys.executable, str(SCRIPT), "--version", "0.57.0/../../evil"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode != 0
    assert "invalid npm package version" in bad.stderr

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        sym = tarfile.TarInfo("package/ootle_wasm_bg.wasm")
        sym.type = tarfile.SYMTYPE
        sym.linkname = "/etc/passwd"
        tar.addfile(sym)
    code = (
        "import sys; sys.path.insert(0, 'scripts'); "
        "import update_wasm; "
        f"update_wasm._extract_blob({buf.getvalue()!r}, 'ootle_wasm_bg.wasm')"
    )
    sym_res = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code],
        cwd=SCRIPT.parents[1],
        capture_output=True,
        text=True,
        check=False,
    )
    assert sym_res.returncode != 0
    assert "not a regular file" in sym_res.stderr
