"""``WantInput`` — the discriminated union of input-resolution requests.

Mirrors Rust's tagged enum via a namespace class plus three nested
frozen-slots dataclasses. Members are hashable so callers can hold a
``set[WantInput.*]`` for deduplication.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ootle._types.substate import SubstateId
from ootle.errors import InvalidArgumentError

if TYPE_CHECKING:
    from ootle._types.address import ComponentAddress, ResourceAddress

_COMMITMENT_LEN = 32


def _require_non_empty_str(value: object, label: str) -> None:
    if not isinstance(value, str) or not value.strip():
        msg = f"{label} must be a non-empty string"
        raise InvalidArgumentError(msg)


def _require_bool(value: object, label: str) -> None:
    if not isinstance(value, bool):
        msg = f"{label} must be a bool, got {type(value).__name__}"
        raise InvalidArgumentError(msg)


def _require_substate_id(value: object, label: str) -> None:
    if not isinstance(value, SubstateId):
        msg = f"{label} must be a SubstateId, got {type(value).__name__}"
        raise InvalidArgumentError(msg)


def _coerce_commitment(value: object) -> bytes:
    if isinstance(value, memoryview):
        raw = value.tobytes()
    elif isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
    else:
        msg = f"StealthCommitment.commitment must be bytes-like, got {type(value).__name__}"
        raise InvalidArgumentError(msg)
    if len(raw) != _COMMITMENT_LEN:
        msg = f"StealthCommitment.commitment must be {_COMMITMENT_LEN} bytes, got {len(raw)}"
        raise InvalidArgumentError(msg)
    return raw


class WantInput:
    """Namespace for the want-input variants.

    Use a ``match`` statement to deconstruct::

        match want:
            case WantInput.VaultForResource(component=c, resource=r):
                ...
            case WantInput.SpecificSubstate(id=i):
                ...
            case WantInput.AllComponentVaults(component=c):
                ...
    """

    @dataclass(frozen=True, slots=True)
    class VaultForResource:
        """Resolve the vault on ``component`` for the given ``resource``."""

        component: ComponentAddress
        resource: ResourceAddress
        required: bool = True

        def __post_init__(self) -> None:
            _require_non_empty_str(self.component, "VaultForResource.component")
            _require_non_empty_str(self.resource, "VaultForResource.resource")
            _require_bool(self.required, "VaultForResource.required")

    @dataclass(frozen=True, slots=True)
    class SpecificSubstate:
        """Resolve a single substate by id."""

        id: SubstateId
        required: bool = True

        def __post_init__(self) -> None:
            _require_substate_id(self.id, "SpecificSubstate.id")
            _require_bool(self.required, "SpecificSubstate.required")

    @dataclass(frozen=True, slots=True)
    class AllComponentVaults:
        """Resolve every vault attached to the given component."""

        component: ComponentAddress

        def __post_init__(self) -> None:
            _require_non_empty_str(self.component, "AllComponentVaults.component")

    @dataclass(frozen=True, slots=True)
    class StealthCommitment:
        """Declare a stealth UTXO (by 32-byte commitment) as a transaction input.

        The resolver derives the on-chain ``UtxoAddress``
        (``utxo_<resource>_<commitment>``) and adds it to the transaction's
        inputs (unversioned) so the engine can lock and DOWN it while executing
        the ``StealthTransfer`` instruction — see
        :func:`ootle._async._resolver_helpers.resolve_stealth_commitment` and
        Rust ``crates/wallet/ootle-rs/src/stealth/builder.rs``. The stealth
        authorizer separately fetches the same substate to hydrate the balance
        proof.
        """

        commitment: bytes
        resource: ResourceAddress
        required: bool = True

        def __post_init__(self) -> None:
            object.__setattr__(self, "commitment", _coerce_commitment(self.commitment))
            _require_non_empty_str(self.resource, "StealthCommitment.resource")
            _require_bool(self.required, "StealthCommitment.required")
