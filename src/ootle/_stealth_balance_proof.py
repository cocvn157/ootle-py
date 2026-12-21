"""Shared balance-proof helpers for stealth transfers.

Pure, synchronous functions shared by the async authorizer
(:mod:`ootle._async.stealth.authorizer`, which offloads the crypto call onto a
worker thread) and the faucet stealth path
(:func:`ootle._wallet_stealth.generate_outputs_statement`, which is sync). They
live outside the ``_async`` tree so the sync wallet path can reuse them without
an unasync round-trip; the crypto call itself is synchronous behind the WASM
lock (callers in async contexts wrap it in ``offload``).

Mirrors the balance-proof half of Rust ``StealthTransfer::prepare``
(:file:`crates/wallet/ootle-rs/src/stealth/builder.rs`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from ootle._types.stealth import BalanceProofSignature
from ootle._types.stealth._json import dumps_stable
from ootle.errors import InvalidArgumentError

if TYPE_CHECKING:
    from ootle._crypto._stealth_provider import StealthCryptoProvider
    from ootle._types.stealth import Mask, StealthInputsStatement, StealthOutputsStatement


_BALANCE_PROOF_LEN = 64
# The client never builds covenant claims (they come from spending covenant-locked
# UTXOs), so every balance proof it signs commits to an empty claim list.
_NO_COVENANT_CLAIMS = "[]"


def _require_statement_dict(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        msg = f"balance-proof statement payload must be a dict, got {type(value).__name__}"
        raise InvalidArgumentError(msg)
    return cast("dict[str, Any]", value)


def _coerce_proof_bytes(value: object) -> bytes:
    if isinstance(value, memoryview):
        return value.tobytes()
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    msg = f"balance proof signature must be bytes-like, got {type(value).__name__}"
    raise InvalidArgumentError(msg)


def compact_statement_json(payload: dict[str, Any]) -> str:
    """Encode a balance-proof statement dict via the canonical stable encoder.

    The WASM ``generateStealthBalanceProofSignature`` export ``serde_json``-
    re-parses these strings before hashing, so key order is wire-irrelevant.
    Routing through :func:`dumps_stable` (sorted keys) keeps a single stable
    encoder and pins the output against dataclass field reorders.
    """
    return dumps_stable(_require_statement_dict(payload)).decode("utf-8")


def split_balance_proof_bytes(raw: bytes) -> BalanceProofSignature:
    """Split a 64-byte flat signature into ``(public_nonce, signature)``."""
    buf = _coerce_proof_bytes(raw)
    if len(buf) != _BALANCE_PROOF_LEN:
        msg = f"balance proof signature must be {_BALANCE_PROOF_LEN} bytes, got {len(buf)}"
        raise InvalidArgumentError(msg)
    return BalanceProofSignature(public_nonce=buf[:32], signature=buf[32:])


def sign_balance_proof(
    crypto: StealthCryptoProvider,
    *,
    input_mask: Mask,
    output_mask: Mask,
    inputs_statement: StealthInputsStatement,
    outputs_statement: StealthOutputsStatement,
) -> BalanceProofSignature:
    """Sign the ``inputs == outputs`` balance proof for a stealth transfer.

    Synchronous: invokes :meth:`StealthCryptoProvider.generate_balance_proof_signature`
    directly. Async callers offload this whole call onto a worker thread.
    """
    raw = crypto.generate_balance_proof_signature(
        input_mask=input_mask,
        output_mask=output_mask,
        inputs_statement_json=compact_statement_json(inputs_statement.to_json()),
        outputs_statement_json=compact_statement_json(outputs_statement.to_json()),
        covenant_claims_json=_NO_COVENANT_CLAIMS,
    )
    return split_balance_proof_bytes(raw)
