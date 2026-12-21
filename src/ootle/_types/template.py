"""``TemplateBlob`` — compiled WASM template binary wrapper."""

from __future__ import annotations

from dataclasses import dataclass

from ootle.errors import InvalidArgumentError


def _coerce_template_blob(value: object) -> bytes:
    if isinstance(value, memoryview):
        raw = value.tobytes()
    elif isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
    else:
        msg = f"TemplateBlob.blob must be bytes-like, got {type(value).__name__}"
        raise InvalidArgumentError(msg)
    if not raw:
        msg = "TemplateBlob.blob must not be empty"
        raise InvalidArgumentError(msg)
    return raw


@dataclass(frozen=True, slots=True)
class TemplateBlob:
    """A compiled WASM template binary.

    Accepted by :meth:`IAsyncAccount.publish_template` alongside raw ``bytes``.
    Mirrors Rust's ``tari_ootle_common_types::engine_types::published_template::TemplateBlob``.
    """

    blob: bytes

    def __post_init__(self) -> None:
        object.__setattr__(self, "blob", _coerce_template_blob(self.blob))
