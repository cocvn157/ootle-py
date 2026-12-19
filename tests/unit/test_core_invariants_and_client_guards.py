"""Unit tests for core value/signer invariants and client timeout validation."""

from __future__ import annotations

import math
from typing import Any, cast

import pytest

from ootle import (
    Amount,
    Arg,
    AsyncOotleClient,
    LocalSigner,
    Network,
    OotleClient,
    OotleSecretKey,
    SubstateId,
    SubstateRequirement,
    TransactionOutcome,
    metadata,
    workspace,
)
from ootle._async._transport import AsyncIndexerTransport
from ootle._sync._transport import IndexerTransport
from ootle.errors import InvalidArgumentError
from tests._helpers.crypto import MockCryptoProvider


class TestAmountBounds:
    def test_accepts_zero_and_u128_max(self) -> None:
        assert Amount(0) == 0
        max_u128 = (1 << 128) - 1
        assert Amount(max_u128) == max_u128
        assert Amount("123456") == 123_456

    @pytest.mark.parametrize("bad", [-1, -100, 1 << 128, True, False, "not-a-number", "-5"])
    def test_rejects_bool_negative_overflow_and_invalid_strings(self, bad: Any) -> None:
        with pytest.raises(InvalidArgumentError):
            Amount(bad)


class TestSubstateInvariants:
    @pytest.mark.parametrize("bad_id", ["", "   ", "\t\n"])
    def test_substate_id_rejects_empty_or_whitespace(self, bad_id: str) -> None:
        with pytest.raises(InvalidArgumentError):
            SubstateId(bad_id)

    @pytest.mark.parametrize("bad_ver", [-1, -5, True, False])
    def test_substate_requirement_rejects_negative_or_bool_version(self, bad_ver: Any) -> None:
        with pytest.raises(InvalidArgumentError):
            SubstateRequirement(SubstateId("vault_1"), version=bad_ver)

    def test_merge_rejects_mismatched_substate_ids(self) -> None:
        a = SubstateRequirement(SubstateId("vault_1"), version=1, is_write=False)
        b = SubstateRequirement(SubstateId("vault_2"), version=1, is_write=True)
        with pytest.raises(InvalidArgumentError, match="cannot merge"):
            a.merge(b)

    def test_merge_rejects_conflicting_explicit_versions(self) -> None:
        a = SubstateRequirement(SubstateId("vault_1"), version=1, is_write=False)
        b = SubstateRequirement(SubstateId("vault_1"), version=2, is_write=True)
        with pytest.raises(InvalidArgumentError, match="conflicting versions"):
            a.merge(b)

    def test_merge_combines_matching_id_and_upgrades_write_access(self) -> None:
        a = SubstateRequirement(SubstateId("vault_1"), version=None, is_write=False)
        b = SubstateRequirement(SubstateId("vault_1"), version=3, is_write=True)
        merged = a.merge(b)
        assert merged == SubstateRequirement(SubstateId("vault_1"), version=3, is_write=True)
        same_ver = SubstateRequirement(SubstateId("vault_1"), version=3, is_write=False)
        assert b.merge(same_ver) == SubstateRequirement(
            SubstateId("vault_1"), version=3, is_write=True
        )


class TestTransactionOutcomeInvariants:
    def test_commit_rejects_reason_or_reject_reason(self) -> None:
        with pytest.raises(InvalidArgumentError):
            TransactionOutcome(kind="commit", reason="unexpected")

    @pytest.mark.parametrize("kind", ["only_fee_commit", "reject"])
    def test_non_commit_requires_reason(self, kind: Any) -> None:
        with pytest.raises(InvalidArgumentError):
            TransactionOutcome(kind=kind, reason=None)

    def test_rejects_unknown_outcome_kind(self) -> None:
        with pytest.raises(InvalidArgumentError):
            TransactionOutcome(kind=cast("Any", "bogus"), reason="x")

    def test_valid_constructors_preserve_invariants(self) -> None:
        assert TransactionOutcome.commit().is_commit
        assert TransactionOutcome.only_fee_commit("err").is_only_fee_commit
        assert TransactionOutcome.reject("err").is_reject


class TestInstructionArgValidation:
    @pytest.mark.parametrize("bad_label", ["", "   ", 123])
    def test_workspace_rejects_blank_or_non_str(self, bad_label: Any) -> None:
        with pytest.raises(InvalidArgumentError):
            workspace(bad_label)

    def test_metadata_rejects_non_mapping_and_non_str_entries(self) -> None:
        with pytest.raises(InvalidArgumentError):
            metadata(cast("Any", [("k", "v")]))
        with pytest.raises(InvalidArgumentError):
            metadata(cast("Any", {1: "v"}))
        with pytest.raises(InvalidArgumentError):
            metadata(cast("Any", {"k": 123}))
        with pytest.raises(InvalidArgumentError):
            metadata(k=cast("Any", 456))
        with pytest.raises(InvalidArgumentError):
            Arg.Metadata(entries=cast("Any", {"k": None}))

    def test_metadata_accepts_valid_strings(self) -> None:
        m = metadata({"a": "1"}, b="2")
        assert isinstance(m, Arg.Metadata)
        assert dict(m.entries) == {"a": "1", "b": "2"}


class TestLocalSignerValidation:
    def _signer(self) -> LocalSigner:
        sk = OotleSecretKey(
            network=Network.LOCAL_NET,
            owner_secret=b"\x01" * 32,
            view_secret=b"\x02" * 32,
        )
        return LocalSigner(sk)

    def test_repr_redacts_secrets(self) -> None:
        signer = self._signer()
        assert repr(signer) == "LocalSigner(<redacted>)"
        assert "0101" not in repr(signer)

    def test_add_signature_validates_seal_pk_and_authorizers(self) -> None:
        signer = self._signer()
        mock = MockCryptoProvider()
        good_pk = b"\x11" * 32
        with pytest.raises(InvalidArgumentError, match="seal_pk"):
            signer.add_signature("{}", b"\x11" * 31, [good_pk], crypto=mock)
        with pytest.raises(InvalidArgumentError, match=r"authorizers\[0\]"):
            signer.add_signature("{}", good_pk, [b"\x22" * 16], crypto=mock)

    def test_stealth_methods_validate_nonce_seal_pk_and_authorizers(self) -> None:
        signer = self._signer()
        mock = MockCryptoProvider()
        good_pk = b"\x11" * 32
        with pytest.raises(InvalidArgumentError, match="public_nonce"):
            signer.stealth_public_key(b"\x07" * 31, crypto=mock)
        with pytest.raises(InvalidArgumentError, match="public_nonce"):
            signer.add_stealth_signature("{}", b"\x07" * 33, good_pk, [good_pk], crypto=mock)
        with pytest.raises(InvalidArgumentError, match="seal_pk"):
            signer.add_stealth_signature("{}", b"\x07" * 32, b"\x11" * 8, [good_pk], crypto=mock)
        with pytest.raises(InvalidArgumentError, match=r"authorizers\[1\]"):
            signer.add_stealth_signature(
                "{}", b"\x07" * 32, good_pk, [good_pk, b"\x22"], crypto=mock
            )


class TestClientTimeoutValidation:
    @pytest.mark.parametrize("bad_timeout", [0, 0.0, -1.0, math.nan, math.inf, -math.inf, True])
    def test_async_and_sync_clients_reject_invalid_transaction_timeout(
        self, bad_timeout: Any
    ) -> None:
        with pytest.raises(InvalidArgumentError, match="transaction_timeout"):
            AsyncOotleClient(
                AsyncIndexerTransport("http://localhost:12500"),
                transaction_timeout=bad_timeout,
            )
        with pytest.raises(InvalidArgumentError, match="transaction_timeout"):
            OotleClient(
                IndexerTransport("http://localhost:12500"),
                transaction_timeout=bad_timeout,
            )
