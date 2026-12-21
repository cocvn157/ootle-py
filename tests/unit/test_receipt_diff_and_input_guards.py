"""Unit tests for receipt, diff-summary, event, network, template, want-input, and vendor guards."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any, Protocol, cast

import pytest

from ootle._stealth_balance_proof import compact_statement_json, split_balance_proof_bytes
from ootle._types.address import ComponentAddress, ResourceAddress, TemplateAddress
from ootle._types.amount import Amount
from ootle._types.diff_summary import DiffSummary, DownSubstate, UpSubstate
from ootle._types.events import TransactionEvent, TransactionEventFilter
from ootle._types.network import Network, NetworkInfo, default_indexer_url
from ootle._types.receipt import FeeReceipt, TransactionReceipt
from ootle._types.substate import SubstateId
from ootle._types.template import TemplateBlob
from ootle._types.transaction import TransactionId
from ootle._types.want_input import WantInput
from ootle.errors import InvalidArgumentError


class _WasmVendorModule(Protocol):
    def read_local_blob(self, path: Path) -> bytes: ...
    def pkg_json_version(self, pkg_dir: Path) -> str | None: ...
    def local_label(self, explicit: str | None, pkg_dir: Path | None) -> str: ...
    def local_source(self, explicit: str | None, origin: Path) -> str: ...


def _load_wasm_vendor() -> _WasmVendorModule:
    script_path = Path(__file__).resolve().parents[2] / "scripts" / "_wasm_vendor.py"
    spec = importlib.util.spec_from_file_location("_wasm_vendor_under_test", script_path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return cast("_WasmVendorModule", module)


def test_network_info_and_default_indexer_url_guards() -> None:
    info = NetworkInfo(network=Network.LOCAL_NET, epoch=0)
    assert info.epoch == 0
    with pytest.raises(TypeError, match="network must be a Network"):
        NetworkInfo(network=cast("Any", 0x10), epoch=1)
    with pytest.raises(TypeError, match="epoch must be an int"):
        NetworkInfo(network=Network.LOCAL_NET, epoch=True)
    with pytest.raises(ValueError, match="epoch must be non-negative"):
        NetworkInfo(network=Network.LOCAL_NET, epoch=-1)
    with pytest.raises(InvalidArgumentError, match="Network enum member"):
        default_indexer_url(cast("Any", 0x10))


def test_fee_receipt_and_transaction_receipt_invariants() -> None:
    source_breakdown = {"storage": 120, "compute": 80}
    fee = FeeReceipt(
        total_fee_payment=Amount(250),
        total_fees_paid=Amount(200),
        total_fee_overcharge=Amount(0),
        cost_breakdown=source_breakdown,
    )
    source_breakdown["storage"] = 999_999
    assert fee.total_fees_charged == Amount(200)

    with pytest.raises(TypeError, match="total_fee_payment must be an int"):
        FeeReceipt(cast("Any", True), Amount(0), Amount(0))
    with pytest.raises(ValueError, match="total_fees_paid"):
        FeeReceipt(Amount(0), cast("Any", -1), Amount(0))
    with pytest.raises(TypeError, match="cost_breakdown\\['x'\\] must be an int"):
        FeeReceipt(Amount(0), Amount(0), Amount(0), {"x": cast("Any", True)})
    with pytest.raises(ValueError, match="cost_breakdown\\['x'\\]"):
        FeeReceipt(Amount(100), Amount(100), Amount(0), {"x": -10})
    with pytest.raises(ValueError, match="cost_breakdown keys"):
        FeeReceipt(Amount(0), Amount(0), Amount(0), {"  ": 1})
    with pytest.raises(ValueError, match="exceeds u128 maximum"):
        FeeReceipt(Amount(0), Amount(0), Amount(0), {"a": (1 << 128) - 1, "b": 1})

    receipt = TransactionReceipt(
        epoch=5,
        fee_receipt=fee,
        events=cast("Any", [TransactionEvent(topic="Tpl::Ok")]),
        logs=cast("Any", ["ok"]),
    )
    assert isinstance(receipt.events, tuple)
    assert isinstance(receipt.logs, tuple)

    with pytest.raises(ValueError, match="epoch must be non-negative"):
        TransactionReceipt(epoch=-1, fee_receipt=fee)
    with pytest.raises(TypeError, match="logs must be an iterable of strings"):
        TransactionReceipt(epoch=1, fee_receipt=fee, logs=cast("Any", "not-a-sequence-of-lines"))


def test_diff_summary_guards_and_normalization() -> None:
    sid = SubstateId("component_abc")
    up = UpSubstate(substate_id=sid, version=0, value_hash="a0b1")
    down = DownSubstate(substate_id=sid, version=2)
    summary = DiffSummary(upped=cast("Any", [up]), downed=cast("Any", [down]))
    assert summary.upped == (up,)
    assert summary.downed == (down,)

    with pytest.raises(TypeError, match="version must be an int"):
        UpSubstate(substate_id=sid, version=True, value_hash="aa")
    with pytest.raises(ValueError, match="version must be non-negative"):
        DownSubstate(substate_id=sid, version=-1)
    for bad_hash in ("", "   ", "abc", "zz", " aa"):
        with pytest.raises(ValueError, match="value_hash"):
            UpSubstate(substate_id=sid, version=0, value_hash=bad_hash)


def test_event_and_filter_guards() -> None:
    src = {"k": 1}
    ev = TransactionEvent(
        topic="Counter::Inc",
        payload=src,
        template_address=TemplateAddress("template_1"),
        substate_id=SubstateId("component_1"),
        id=0,
        transaction_id=TransactionId("deadbeef"),
    )
    src["k"] = 99
    assert ev.payload == {"k": 1}

    with pytest.raises(ValueError, match="topic must not be empty"):
        TransactionEvent(topic="   ")
    with pytest.raises(TypeError, match="id must be an int"):
        TransactionEvent(topic="T::E", id=True)
    with pytest.raises(ValueError, match="id must be non-negative"):
        TransactionEvent(topic="T::E", id=-1)
    with pytest.raises(InvalidArgumentError, match="topic"):
        TransactionEventFilter(topic="  ")
    with pytest.raises(InvalidArgumentError, match="template_address"):
        TransactionEventFilter(template_address=TemplateAddress(""))


def test_template_blob_want_input_and_balance_proof_guards() -> None:
    mutable_wasm = bytearray(b"\x00asm\x01\x00\x00\x00")
    blob = TemplateBlob(blob=cast("Any", mutable_wasm))
    mutable_wasm[0] = 0xFF
    assert isinstance(blob.blob, bytes)
    assert blob.blob[0] == 0x00
    assert hash(blob) == hash(TemplateBlob(blob=b"\x00asm\x01\x00\x00\x00"))
    with pytest.raises(InvalidArgumentError, match="must not be empty"):
        TemplateBlob(blob=b"")
    with pytest.raises(InvalidArgumentError, match="bytes-like"):
        TemplateBlob(blob=cast("Any", "wasm"))

    mut_commitment = bytearray(b"\x11" * 32)
    sc = WantInput.StealthCommitment(
        commitment=cast("Any", mut_commitment),
        resource=ResourceAddress("resource_1"),
    )
    mut_commitment[0] = 0x00
    assert sc.commitment == b"\x11" * 32
    assert len({sc}) == 1
    with pytest.raises(InvalidArgumentError, match="32 bytes"):
        WantInput.StealthCommitment(commitment=b"\x11" * 31, resource=ResourceAddress("resource_1"))
    with pytest.raises(InvalidArgumentError, match="non-empty string"):
        WantInput.AllComponentVaults(component=ComponentAddress(" "))

    sig = split_balance_proof_bytes(cast("Any", bytearray(b"\x22" * 64)))
    assert len(sig.public_nonce) == 32
    with pytest.raises(InvalidArgumentError, match="bytes-like"):
        split_balance_proof_bytes(cast("Any", "a" * 64))
    with pytest.raises(InvalidArgumentError, match="must be a dict"):
        compact_statement_json(cast("Any", []))


def test_wasm_vendor_helpers(tmp_path: Path) -> None:
    vendor = _load_wasm_vendor()
    pkg_dir = tmp_path / "pkg"
    pkg_dir.mkdir()
    (pkg_dir / "package.json").write_text('{"version": "  "}\n', encoding="utf-8")
    assert vendor.pkg_json_version(pkg_dir) is None
    with pytest.raises(SystemExit, match="--label is required"):
        vendor.local_label(None, pkg_dir)
    with pytest.raises(SystemExit, match="empty or whitespace"):
        vendor.local_label("   ", pkg_dir)
    with pytest.raises(SystemExit, match="newline"):
        vendor.local_source("bad\nline", pkg_dir)

    (pkg_dir / "package.json").write_text("{not-json", encoding="utf-8")
    with pytest.raises(SystemExit, match="failed to read"):
        vendor.pkg_json_version(pkg_dir)

    empty_blob = tmp_path / "empty.wasm"
    empty_blob.write_bytes(b"")
    with pytest.raises(SystemExit, match="blob is empty"):
        vendor.read_local_blob(empty_blob)
