"""``Amount`` value type and the ``TARI`` µTari constant.

``Amount`` subclasses ``int`` so that arithmetic stays ergonomic
(``2 * TARI`` is a plain Python expression) while still being a distinct
nominal type for pyright.
"""

from __future__ import annotations

from typing import Final, Self, override

from ootle.errors import InvalidArgumentError

TARI: Final[int] = 1_000_000
"""µTari per 1 TARI."""

_MAX_U128: Final[int] = (1 << 128) - 1


class Amount(int):
    """A µTari quantity.

    1 TARI = 1_000_000 µTari. ``Amount`` inherits from ``int`` so that
    operators like ``+``/``-``/``*`` work without ceremony; the result
    of those operators is a plain ``int``, which is intentional —
    callers cast back to ``Amount`` only when handing values to typed
    APIs that demand it.
    """

    __slots__ = ()

    def __new__(cls, value: int | str = 0) -> Self:
        if isinstance(value, bool):
            msg = "Amount cannot be constructed from a bool"
            raise InvalidArgumentError(msg)
        try:
            parsed = super().__new__(cls, value)
        except (TypeError, ValueError) as exc:
            msg = f"Amount expects a non-negative integer, got {value!r}"
            raise InvalidArgumentError(msg) from exc
        if parsed < 0 or parsed > _MAX_U128:
            msg = f"Amount must be between 0 and {_MAX_U128}, got {int(parsed)}"
            raise InvalidArgumentError(msg)
        return parsed

    @override
    def __repr__(self) -> str:
        return f"Amount({int(self)})"
