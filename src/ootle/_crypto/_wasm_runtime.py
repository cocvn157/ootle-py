"""WASM runtime loader.

Loads a vendored blob (``ootle_wasm_bg.wasm``, or the ``ootle-wasm-bor``
decoders), verifies its SHA-256 against the committed ``VERSION`` metadata,
and instantiates a ``wasmtime`` Engine + Store + Module + Instance for it.

Layers 1-3 never touch ``wasmtime`` directly — this module is the only
place that imports it.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from collections.abc import Callable
from dataclasses import dataclass
from importlib.resources import files

import wasmtime

from ootle.errors import CryptoBridgeError

logger = logging.getLogger(__name__)

VERSION_FILENAME = "VERSION"


@dataclass(frozen=True, slots=True)
class BlobSpec:
    """Where a vendored blob lives: its resource package and file name."""

    pkg: str
    filename: str


CORE_BLOB = BlobSpec("ootle._crypto.wasm", "ootle_wasm_bg.wasm")
BOR_BLOB = BlobSpec("ootle._crypto.wasm_bor", "ootle_wasm_bor_bg.wasm")

ImportProvider = Callable[[wasmtime.Store, wasmtime.Module, wasmtime.Linker], None]
"""Callback that defines all ``__wbg_*`` host imports on a Linker.

Wired by ``_crypto._bridge`` in M0.T4. The runtime stays agnostic to the
specific bridge implementation.
"""


@dataclass(frozen=True, slots=True)
class _Version:
    upstream: str
    sha256: str
    fetched: str
    source: str


_VERSION_KEYS = frozenset({"upstream", "sha256", "fetched", "source"})
_SHA256_HEX_LEN = 64
_HEX_DIGITS = frozenset("0123456789abcdef")


def _parse_version(text: str) -> _Version:
    """Parse the four ``key: value`` entries of the ``VERSION`` manifest."""
    fields: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            raise CryptoBridgeError(
                f"VERSION line missing ':': {raw_line!r}", context="VERSION parse"
            )
        raw_key, raw_val = line.split(":", 1)
        key, val = raw_key.strip(), raw_val.strip()
        if key not in _VERSION_KEYS:
            raise CryptoBridgeError(f"VERSION unknown key: {key!r}", context="VERSION parse")
        if key in fields:
            raise CryptoBridgeError(f"VERSION duplicate key: {key!r}", context="VERSION parse")
        if not val:
            raise CryptoBridgeError(f"VERSION empty value for {key!r}", context="VERSION parse")
        fields[key] = val
    missing = sorted(_VERSION_KEYS - fields.keys())
    if missing:
        msg = f"VERSION missing required keys: {', '.join(missing)}"
        raise CryptoBridgeError(msg, context="VERSION parse")
    sha256 = fields["sha256"].lower()
    if len(sha256) != _SHA256_HEX_LEN or any(ch not in _HEX_DIGITS for ch in sha256):
        msg = f"VERSION sha256 must be {_SHA256_HEX_LEN} hex characters, got {fields['sha256']!r}"
        raise CryptoBridgeError(msg, context="VERSION parse")
    return _Version(
        upstream=fields["upstream"],
        sha256=sha256,
        fetched=fields["fetched"],
        source=fields["source"],
    )


def _read_version(spec: BlobSpec = CORE_BLOB) -> _Version:
    text = (files(spec.pkg) / VERSION_FILENAME).read_text(encoding="utf-8")
    return _parse_version(text)


def _read_blob(spec: BlobSpec = CORE_BLOB) -> bytes:
    return (files(spec.pkg) / spec.filename).read_bytes()


def load_blob(spec: BlobSpec = CORE_BLOB) -> tuple[bytes, _Version]:
    """Read the vendored blob and assert ``sha256(blob) == VERSION.sha256``."""
    version = _read_version(spec)
    blob = _read_blob(spec)
    actual = hashlib.sha256(blob).hexdigest()
    if not hmac.compare_digest(actual, version.sha256):
        logger.error(
            "WASM blob SHA-256 mismatch: upstream=%s expected=%s actual=%s",
            version.upstream,
            version.sha256,
            actual,
        )
        raise CryptoBridgeError(
            f"WASM blob SHA-256 mismatch: expected {version.sha256}, got {actual}",
            context="blob verify",
        )
    logger.debug(
        "WASM blob loaded: upstream=%s sha256=%s size=%d",
        version.upstream,
        version.sha256,
        len(blob),
    )
    return blob, version


@dataclass(slots=True)
class WasmRuntime:
    """Single-instance handle to the loaded WASM module."""

    engine: wasmtime.Engine
    store: wasmtime.Store
    module: wasmtime.Module
    instance: wasmtime.Instance
    memory: wasmtime.Memory
    version: _Version

    @classmethod
    def load(
        cls, *, define_imports: ImportProvider | None = None, spec: BlobSpec = CORE_BLOB
    ) -> WasmRuntime:
        """Load, verify, and instantiate the vendored blob.

        Args:
            spec: Which vendored blob to load (the core blob by default).
            define_imports: Callback that registers the ``__wbg_*`` host
                imports on the Linker. ``None`` installs ``NotImplementedError``
                stubs — useful only for the M0.T3 smoke path where exports
                are not yet called.
        """
        blob, version = load_blob(spec)
        engine = wasmtime.Engine()
        store = wasmtime.Store(engine)
        module = wasmtime.Module(engine, blob)
        linker = wasmtime.Linker(engine)
        if define_imports is None:
            _install_stub_imports(store, module, linker)
        else:
            define_imports(store, module, linker)
        instance = linker.instantiate(store, module)
        memory_export = instance.exports(store).get("memory")
        if not isinstance(memory_export, wasmtime.Memory):
            raise CryptoBridgeError(
                "WASM module is missing the expected `memory` export",
                context="instantiate",
            )
        return cls(
            engine=engine,
            store=store,
            module=module,
            instance=instance,
            memory=memory_export,
            version=version,
        )


def _stub(name: str) -> Callable[..., object]:
    def _raise(*_args: object) -> object:
        msg = f"WASM import {name!r} called before bridge wiring (M0.T4)"
        raise NotImplementedError(msg)

    return _raise


def _install_stub_imports(
    store: wasmtime.Store, module: wasmtime.Module, linker: wasmtime.Linker
) -> None:
    """Register stubs for every host import declared by the module."""
    for imp in module.imports:
        if not isinstance(imp.type, wasmtime.FuncType):
            continue
        name = imp.name or "<anonymous>"
        module_name = imp.module or ""
        func = wasmtime.Func(store, imp.type, _stub(name))
        linker.define(store, module_name, name, func)
