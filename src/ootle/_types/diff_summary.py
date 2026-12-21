"""``DiffSummary`` — the substate-diff side of ``TransactionReceipt``.

Mirrors the Rust ``DiffSummary`` / ``UpSubstate`` structs in
``engine_types::transaction_receipt``. ``upped`` lists every substate
the transaction created or updated, in commit order; ``downed`` the
substates it consumed without replacing.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import cast

from ootle._types.substate import SubstateId


def _validate_substate_and_version(substate_id: object, version: object) -> None:
    if not isinstance(substate_id, SubstateId):
        msg = f"substate_id must be a SubstateId, got {type(substate_id).__name__}"
        raise TypeError(msg)
    if isinstance(version, bool) or not isinstance(version, int):
        msg = f"version must be an int, got {type(version).__name__}"
        raise TypeError(msg)
    if version < 0:
        msg = f"version must be non-negative, got {version}"
        raise ValueError(msg)


def _validate_value_hash(value_hash: object) -> None:
    if not isinstance(value_hash, str):
        msg = f"value_hash must be a string, got {type(value_hash).__name__}"
        raise TypeError(msg)
    if not value_hash or value_hash != value_hash.strip() or len(value_hash) % 2 != 0:
        msg = "value_hash must be a non-empty even-length hex string without whitespace"
        raise ValueError(msg)
    try:
        bytes.fromhex(value_hash)
    except ValueError as exc:
        msg = f"value_hash must be valid hex: {exc}"
        raise ValueError(msg) from exc


def _normalize_upped(values: object) -> tuple[UpSubstate, ...]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Iterable):
        msg = f"upped must be an iterable of UpSubstate, got {type(values).__name__}"
        raise TypeError(msg)
    out: list[UpSubstate] = []
    for item in cast("Iterable[object]", values):
        if not isinstance(item, UpSubstate):
            msg = f"upped items must be UpSubstate, got {type(item).__name__}"
            raise TypeError(msg)
        out.append(item)
    return tuple(out)


def _normalize_downed(values: object) -> tuple[DownSubstate, ...]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Iterable):
        msg = f"downed must be an iterable of DownSubstate, got {type(values).__name__}"
        raise TypeError(msg)
    out: list[DownSubstate] = []
    for item in cast("Iterable[object]", values):
        if not isinstance(item, DownSubstate):
            msg = f"downed items must be DownSubstate, got {type(item).__name__}"
            raise TypeError(msg)
        out.append(item)
    return tuple(out)


@dataclass(frozen=True, slots=True)
class UpSubstate:
    """A single substate that was created or updated by a transaction.

    Attributes:
        substate_id: The substate identifier (prefixed string —
            ``component_…``, ``vault_…``, ``resource_…``, etc.).
        version: The post-transaction substate version.
        value_hash: Hex-encoded 32-byte hash of the substate value, as
            computed by the engine.
    """

    substate_id: SubstateId
    version: int
    value_hash: str

    def __post_init__(self) -> None:
        _validate_substate_and_version(self.substate_id, self.version)
        _validate_value_hash(self.value_hash)


@dataclass(frozen=True, slots=True)
class DownSubstate:
    """A substate a transaction downed without upping a later version.

    Attributes:
        substate_id: The substate identifier (e.g. a spent ``utxo_…``).
        version: The version that was downed.
    """

    substate_id: SubstateId
    version: int

    def __post_init__(self) -> None:
        _validate_substate_and_version(self.substate_id, self.version)


@dataclass(frozen=True, slots=True)
class DiffSummary:
    """The substate-diff payload of a ``TransactionReceipt``.

    ``upped`` is the canonical answer to "what substates did this
    transaction produce". For a freshly-deployed component, the new
    ``component_…`` address shows up here. ``downed`` lists substates the
    transaction consumed outright (spent UTXOs, confidential outputs); downs
    implied by an ``upped`` entry are left out.
    """

    upped: tuple[UpSubstate, ...] = ()
    downed: tuple[DownSubstate, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "upped", _normalize_upped(self.upped))
        object.__setattr__(self, "downed", _normalize_downed(self.downed))
