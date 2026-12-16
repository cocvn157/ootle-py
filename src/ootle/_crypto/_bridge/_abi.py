"""ABI helpers: linear-memory I/O, externref-table access, alloc/free.

These helpers are bound late: they take a :class:`Bridge` so they can read
``bridge.memory`` and ``bridge.exports`` dynamically. WASM memory grows
during execution, so the underlying buffer must be re-resolved on every
use rather than cached.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import wasmtime

if TYPE_CHECKING:
    from . import Bridge


_U32_MASK = 0xFFFF_FFFF


def read_bytes(bridge: Bridge, ptr: int, length: int) -> bytes:
    """Read ``length`` bytes starting at ``ptr`` from WASM linear memory."""
    offset = ptr & _U32_MASK
    size = length & _U32_MASK
    return bytes(bridge.memory.read(bridge.store, offset, offset + size))


def write_bytes(bridge: Bridge, data: bytes | bytearray, ptr: int) -> None:
    bridge.memory.write(bridge.store, bytes(data), ptr & _U32_MASK)


def read_str(bridge: Bridge, ptr: int, length: int) -> str:
    return read_bytes(bridge, ptr, length).decode("utf-8")


def alloc_bytes(bridge: Bridge, data: bytes) -> tuple[int, int]:
    """``passArray8ToWasm0`` — copy ``data`` into a fresh WASM allocation."""
    raw = bytes(data)
    length = len(raw)
    ptr = _as_u32(bridge.exports["__wbindgen_malloc"](bridge.store, length, 1))
    try:
        write_bytes(bridge, raw, ptr)
    except BaseException:
        free(bridge, ptr, length)
        raise
    return ptr, length


def alloc_optional_bytes(bridge: Bridge, data: bytes | None) -> tuple[int, int]:
    """Encode ``Uint8Array | null`` — ``None`` → ``(0, 0)``."""
    if data is None:
        return 0, 0
    return alloc_bytes(bridge, data)


def alloc_str(bridge: Bridge, text: str) -> tuple[int, int]:
    """``passStringToWasm0`` — UTF-8 encode and copy into a fresh allocation."""
    encoded = text.encode("utf-8")
    return alloc_bytes(bridge, encoded)


def free(bridge: Bridge, ptr: int, length: int, align: int = 1) -> None:
    offset = ptr & _U32_MASK
    size = length & _U32_MASK
    if offset == 0 and size == 0:
        return
    bridge.exports["__wbindgen_free"](bridge.store, offset, size, align)


def take_owned_bytes(bridge: Bridge, ptr: int, length: int) -> bytes:
    """Read a slice and immediately ``__wbindgen_free`` it.

    Mirrors the JS ``v1 = getArrayU8FromWasm0(...).slice(); free(...)`` pattern.
    """
    try:
        return read_bytes(bridge, ptr, length)
    finally:
        free(bridge, ptr, length)


def take_owned_str(bridge: Bridge, ptr: int, length: int) -> str:
    try:
        return read_str(bridge, ptr, length)
    finally:
        free(bridge, ptr, length)


def add_externref(bridge: Bridge, obj: Any) -> int:
    """Allocate a slot in ``__wbindgen_externrefs`` and store ``obj`` there."""
    table = _as_table(bridge.exports["__wbindgen_externrefs"])
    idx = _as_u32(bridge.exports["__externref_table_alloc"](bridge.store))
    try:
        table.set(bridge.store, idx, obj)
    except BaseException:
        bridge.exports["__externref_table_dealloc"](bridge.store, idx)
        raise
    return idx


def take_externref(bridge: Bridge, idx: int) -> Any:
    """Read and deallocate the externref at ``idx``."""
    slot = idx & _U32_MASK
    table = _as_table(bridge.exports["__wbindgen_externrefs"])
    try:
        value = table.get(bridge.store, slot)
    finally:
        bridge.exports["__externref_table_dealloc"](bridge.store, slot)
    if isinstance(value, wasmtime.Val):
        return value.value
    return value


def _as_int(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"expected i32, got {type(value).__name__}"
        raise TypeError(msg)
    return value


def _as_u32(value: Any) -> int:
    return _as_int(value) & _U32_MASK


def _as_table(value: Any) -> wasmtime.Table:
    if not isinstance(value, wasmtime.Table):
        msg = f"expected wasmtime.Table, got {type(value).__name__}"
        raise TypeError(msg)
    return value
