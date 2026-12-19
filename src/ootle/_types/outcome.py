"""``TransactionOutcome`` — committed, fee-only-committed, or rejected.

The Rust upstream uses an ``enum`` with three variants. Python uses a
single dataclass with a ``kind`` discriminator plus three classmethod
constructors that enforce the ``reason`` invariant: ``commit`` carries
no reason; the other two require one.

When the outcome is a rejection (full or fee-only), ``reject_reason``
holds the structured engine variant — see
:mod:`ootle._types.reject_reason`. It is ``None`` only when the
indexer falls back to a free-form ``abort_details`` string with no
structured form available.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Self

from ootle.errors import InvalidArgumentError

if TYPE_CHECKING:
    from ootle._types.reject_reason import RejectReason

OutcomeKind = Literal["commit", "only_fee_commit", "reject"]


@dataclass(frozen=True, slots=True)
class TransactionOutcome:
    """The on-chain outcome of a finalised transaction."""

    kind: OutcomeKind
    reason: str | None = None
    reject_reason: RejectReason | None = None

    def __post_init__(self) -> None:
        if self.kind == "commit":
            if self.reason is not None or self.reject_reason is not None:
                msg = "commit outcome must not carry a reason or reject_reason"
                raise InvalidArgumentError(msg)
        elif self.kind in ("only_fee_commit", "reject"):
            if self.reason is None:
                msg = f"{self.kind} outcome requires a reason"
                raise InvalidArgumentError(msg)
        else:
            msg = f"unknown TransactionOutcome kind: {self.kind!r}"
            raise InvalidArgumentError(msg)

    @classmethod
    def commit(cls) -> Self:
        """The transaction was fully committed."""
        return cls(kind="commit", reason=None)

    @classmethod
    def only_fee_commit(cls, reason: str, reject_reason: RejectReason | None = None) -> Self:
        """The transaction failed but its fee instructions committed."""
        return cls(kind="only_fee_commit", reason=reason, reject_reason=reject_reason)

    @classmethod
    def reject(cls, reason: str, reject_reason: RejectReason | None = None) -> Self:
        """The transaction was rejected without any state changes."""
        return cls(kind="reject", reason=reason, reject_reason=reject_reason)

    @property
    def is_commit(self) -> bool:
        return self.kind == "commit"

    @property
    def is_only_fee_commit(self) -> bool:
        return self.kind == "only_fee_commit"

    @property
    def is_reject(self) -> bool:
        return self.kind == "reject"
