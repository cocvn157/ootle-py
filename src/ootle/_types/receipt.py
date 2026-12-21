"""``TransactionReceipt`` — the full receipt the indexer returns.

The shape mirrors the Rust ``TransactionReceipt`` JSON. v1 spells out
the fields users access programmatically; ``diff_summary`` carries the
typed list of substates the transaction created or updated.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import cast

from ootle._types.amount import Amount
from ootle._types.diff_summary import DiffSummary
from ootle._types.events import TransactionEvent

_MAX_U128 = (1 << 128) - 1


def _validate_fee_amount(value: object, field_name: str) -> Amount:
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"{field_name} must be an int, got {type(value).__name__}"
        raise TypeError(msg)
    raw = int(value)
    if raw < 0 or raw > _MAX_U128:
        msg = f"{field_name} must be in [0, 2^128 - 1], got {raw}"
        raise ValueError(msg)
    return value if isinstance(value, Amount) else Amount(raw)


def _validate_cost_breakdown(value: object) -> dict[str, int]:
    if not isinstance(value, Mapping):
        msg = f"cost_breakdown must be a mapping, got {type(value).__name__}"
        raise TypeError(msg)
    raw_map = cast("Mapping[object, object]", value)
    clean: dict[str, int] = {}
    total = 0
    for key, val in raw_map.items():
        if not isinstance(key, str):
            msg = f"cost_breakdown keys must be strings, got {type(key).__name__}"
            raise TypeError(msg)
        if not key.strip():
            msg = "cost_breakdown keys must not be empty or whitespace"
            raise ValueError(msg)
        if isinstance(val, bool) or not isinstance(val, int):
            msg = f"cost_breakdown[{key!r}] must be an int, got {type(val).__name__}"
            raise TypeError(msg)
        int_val = int(val)
        if int_val < 0 or int_val > _MAX_U128:
            msg = f"cost_breakdown[{key!r}] must be in [0, 2^128 - 1], got {int_val}"
            raise ValueError(msg)
        clean[key] = int_val
        total += int_val
    if total > _MAX_U128:
        msg = "cost_breakdown sum exceeds u128 maximum"
        raise ValueError(msg)
    return clean


def _validate_receipt_fields(
    epoch: object,
    fee_receipt: object,
    events: object,
    logs: object,
    diff_summary: object,
) -> tuple[tuple[TransactionEvent, ...], tuple[str, ...]]:
    if isinstance(epoch, bool) or not isinstance(epoch, int):
        msg = f"epoch must be an int, got {type(epoch).__name__}"
        raise TypeError(msg)
    if epoch < 0:
        msg = f"epoch must be non-negative, got {epoch}"
        raise ValueError(msg)
    if not isinstance(fee_receipt, FeeReceipt):
        msg = f"fee_receipt must be a FeeReceipt, got {type(fee_receipt).__name__}"
        raise TypeError(msg)
    if isinstance(events, (str, bytes)) or not isinstance(events, Iterable):
        msg = f"events must be an iterable of TransactionEvent, got {type(events).__name__}"
        raise TypeError(msg)
    events_list: list[TransactionEvent] = []
    for ev in cast("Iterable[object]", events):
        if not isinstance(ev, TransactionEvent):
            msg = f"events items must be TransactionEvent, got {type(ev).__name__}"
            raise TypeError(msg)
        events_list.append(ev)
    if isinstance(logs, (str, bytes)) or not isinstance(logs, Iterable):
        msg = f"logs must be an iterable of strings, got {type(logs).__name__}"
        raise TypeError(msg)
    logs_list: list[str] = []
    for line in cast("Iterable[object]", logs):
        if not isinstance(line, str):
            msg = f"logs items must be strings, got {type(line).__name__}"
            raise TypeError(msg)
        logs_list.append(line)
    if not isinstance(diff_summary, DiffSummary):
        msg = f"diff_summary must be a DiffSummary, got {type(diff_summary).__name__}"
        raise TypeError(msg)
    return tuple(events_list), tuple(logs_list)


@dataclass(frozen=True, slots=True)
class FeeReceipt:
    """Fee accounting reported by the network (mirrors engine ``FeeReceipt``)."""

    total_fee_payment: Amount
    total_fees_paid: Amount
    total_fee_overcharge: Amount
    cost_breakdown: dict[str, int] = field(default_factory=dict[str, int])

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "total_fee_payment",
            _validate_fee_amount(self.total_fee_payment, "total_fee_payment"),
        )
        object.__setattr__(
            self,
            "total_fees_paid",
            _validate_fee_amount(self.total_fees_paid, "total_fees_paid"),
        )
        object.__setattr__(
            self,
            "total_fee_overcharge",
            _validate_fee_amount(self.total_fee_overcharge, "total_fee_overcharge"),
        )
        object.__setattr__(self, "cost_breakdown", _validate_cost_breakdown(self.cost_breakdown))

    @property
    def total_fees_charged(self) -> Amount:
        """Total fees charged — the engine-computed sum of :attr:`cost_breakdown`."""
        return Amount(sum(self.cost_breakdown.values()))


@dataclass(frozen=True, slots=True)
class TransactionReceipt:
    """The receipt returned by ``client.get_transaction_receipt(...)``.

    Attributes:
        epoch: Epoch in which the transaction was finalised.
        fee_receipt: Fee summary.
        events: Template-emitted events, in commit order.
        logs: Free-form log lines emitted by the engine.
        diff_summary: Substates this transaction created or updated.
            See :class:`~ootle._types.diff_summary.DiffSummary`.
    """

    epoch: int
    fee_receipt: FeeReceipt
    events: tuple[TransactionEvent, ...] = ()
    logs: tuple[str, ...] = ()
    diff_summary: DiffSummary = field(default_factory=DiffSummary)

    def __post_init__(self) -> None:
        events_tuple, logs_tuple = _validate_receipt_fields(
            self.epoch,
            self.fee_receipt,
            self.events,
            self.logs,
            self.diff_summary,
        )
        object.__setattr__(self, "events", events_tuple)
        object.__setattr__(self, "logs", logs_tuple)
