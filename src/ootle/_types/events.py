"""``TransactionEvent`` and ``TransactionEventFilter``.

Template-emitted events as the indexer streams them over SSE. The
filter object is consumed by ``client.watch_events(...)`` in M6.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

from ootle._types.substate import SubstateId
from ootle.errors import InvalidArgumentError

if TYPE_CHECKING:
    from ootle._types.address import TemplateAddress
    from ootle._types.transaction import TransactionId


def _validate_non_empty_str(value: object, field_name: str) -> None:
    if not isinstance(value, str):
        msg = f"{field_name} must be a string, got {type(value).__name__}"
        raise TypeError(msg)
    if not value.strip():
        msg = f"{field_name} must not be empty or whitespace"
        raise ValueError(msg)


def _validate_event_payload(payload: object) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        msg = f"payload must be a mapping, got {type(payload).__name__}"
        raise TypeError(msg)
    raw_payload = cast("Mapping[object, Any]", payload)
    clean_payload: dict[str, Any] = {}
    for key, val in raw_payload.items():
        if not isinstance(key, str):
            msg = f"payload keys must be strings, got {type(key).__name__}"
            raise TypeError(msg)
        clean_payload[key] = val
    return clean_payload


def _validate_optional_event_id(event_id: object) -> None:
    if event_id is None:
        return
    if isinstance(event_id, bool) or not isinstance(event_id, int):
        msg = f"id must be an int, got {type(event_id).__name__}"
        raise TypeError(msg)
    if event_id < 0:
        msg = f"id must be non-negative, got {event_id}"
        raise ValueError(msg)


def _validate_optional_substate_id(value: object, *, as_invalid_arg: bool = False) -> None:
    if value is not None and not isinstance(value, SubstateId):
        if as_invalid_arg:
            msg = (
                "TransactionEventFilter.substate_id must be a SubstateId when provided, "
                f"got {type(value).__name__}"
            )
            raise InvalidArgumentError(msg)
        msg = f"substate_id must be a SubstateId, got {type(value).__name__}"
        raise TypeError(msg)


def _validate_optional_filter_str(value: object, label: str) -> None:
    if value is not None and (not isinstance(value, str) or not value.strip()):
        msg = f"{label} must be a non-empty string when provided"
        raise InvalidArgumentError(msg)


@dataclass(frozen=True, slots=True)
class TransactionEvent:
    """A single template-emitted event.

    Attributes:
        topic: Event topic, typically ``"<Template>::<EventName>"``. The
            indexer transmits this on the SSE ``event:`` line.
        payload: Decoded event body as a JSON-shaped mapping.
        template_address: The template that emitted the event.
        substate_id: The substate (component / vault / resource) that
            emitted the event, if attributable.
        id: Monotonic event id assigned by the indexer (SSE ``id:`` line);
            ``None`` for synthetic events that never traversed the indexer.
        transaction_id: Transaction that produced the event; ``None`` for
            events that don't carry one (e.g. older indexers).
    """

    topic: str
    payload: dict[str, Any] = field(default_factory=dict[str, Any])
    template_address: TemplateAddress | None = None
    substate_id: SubstateId | None = None
    id: int | None = None
    transaction_id: TransactionId | None = None

    def __post_init__(self) -> None:
        _validate_non_empty_str(self.topic, "topic")
        object.__setattr__(self, "payload", _validate_event_payload(self.payload))
        if self.template_address is not None:
            _validate_non_empty_str(self.template_address, "template_address")
        _validate_optional_substate_id(self.substate_id)
        _validate_optional_event_id(self.id)
        if self.transaction_id is not None:
            _validate_non_empty_str(self.transaction_id, "transaction_id")


@dataclass(frozen=True, slots=True)
class TransactionEventFilter:
    """Subscription filter passed to ``client.watch_events(...)``.

    Each ``None`` field is treated as a wildcard. An all-``None`` filter
    subscribes to every event.
    """

    topic: str | None = None
    substate_id: SubstateId | None = None
    template_address: TemplateAddress | None = None

    def __post_init__(self) -> None:
        _validate_optional_filter_str(self.topic, "TransactionEventFilter.topic")
        _validate_optional_substate_id(self.substate_id, as_invalid_arg=True)
        _validate_optional_filter_str(
            self.template_address, "TransactionEventFilter.template_address"
        )
