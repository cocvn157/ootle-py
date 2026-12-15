"""Regression tests for stealth wire-carrier round-trip fidelity and invariants."""

from __future__ import annotations

from typing import Any

import pytest

from ootle._types.stealth import (
    DecryptedData,
    ElgamalVerifiableBalance,
    EncryptedData,
    OneTimePublicKey,
    RevealedOutput,
    StealthInput,
    StealthInputsStatement,
    StealthOutputBody,
    StealthTransferStatement,
    StealthUnspentOutput,
    UnspentOutput,
    ViewableBalanceProof,
)
from ootle._types.stealth._json import dumps_stable, hex_to_bytes, require_amount

U64_LARGE = (1 << 53) + 777
U64_MAX = (1 << 64) - 1
U128_MAX = (1 << 128) - 1


def test_stealth_transfer_statement_preserves_covenant_claims_and_witness() -> None:
    """TIP-0006 covenant claims and non-KeyPath witnesses survive round-trip byte-identically."""
    claim: dict[str, Any] = {
        "commitment": "11" * 32,
        "condition_witness": {"Script": {"args": ["aa"]}},
    }
    payload: dict[str, Any] = {
        "inputs_statement": {
            "inputs": [
                {
                    "commitment": "22" * 32,
                    "witness": {"Covenant": {"claim_index": 0}},
                }
            ],
            "revealed_amount": "0",
        },
        "outputs_statement": {
            "outputs": [],
            "revealed_output": {"amount": "500", "receiver": "33" * 32},
            "agg_range_proof": "",
        },
        "balance_proof": None,
        "covenant_claims": [claim],
    }

    parsed = StealthTransferStatement.from_json(payload)
    assert parsed.covenant_claims == (claim,)
    assert parsed.inputs_statement.inputs[0].witness == {"Covenant": {"claim_index": 0}}

    reencoded = parsed.to_json()
    assert reencoded["covenant_claims"] == [claim]
    assert reencoded["inputs_statement"]["inputs"][0]["witness"] == {"Covenant": {"claim_index": 0}}
    assert dumps_stable(StealthTransferStatement.from_json(reencoded).to_json()) == dumps_stable(
        reencoded
    )


def test_stealth_input_defaults_witness_and_rejects_invalid_witness() -> None:
    """Omitted witness defaults to KeyPath; empty or non-str/dict witnesses are rejected."""
    parsed = StealthInput.from_json({"commitment": "aa" * 32})
    assert parsed.witness == "KeyPath"
    assert parsed.to_json() == {"commitment": "aa" * 32, "witness": "KeyPath"}

    with pytest.raises(ValueError, match="witness"):
        StealthInput(commitment=b"\xaa" * 32, witness="")
    with pytest.raises(ValueError, match="witness"):
        StealthInput(commitment=b"\xaa" * 32, witness={})
    with pytest.raises(TypeError, match="witness"):
        StealthInput.from_json({"commitment": "aa" * 32, "witness": 123})


def test_stringified_u64_amounts_parse_across_utxo_and_decrypted_carriers() -> None:
    """Stringified u64 values (> 2^53) from WASM/indexer JSON parse cleanly."""
    body = StealthOutputBody.from_json(
        {
            "public_nonce": "aa" * 32,
            "encrypted_data": "00" * 80,
            "minimum_value_promise": str(U64_LARGE),
            "viewable_balance": {"encrypted": "bb" * 32, "public_nonce": "cc" * 32},
        }
    )
    assert body.minimum_value_promise == U64_LARGE
    assert StealthOutputBody.from_json(body.to_json()) == body

    unspent = UnspentOutput.from_json(
        {
            "commitment": "11" * 32,
            "sender_public_nonce": "22" * 32,
            "encrypted_data": "00" * 80,
            "minimum_value_promise": str(U64_MAX),
            "viewable_balance_proof": None,
        }
    )
    assert unspent.minimum_value_promise == U64_MAX

    decrypted = DecryptedData.from_json(
        {
            "mask": "33" * 32,
            "value": str(U64_LARGE),
            "memo": None,
        }
    )
    assert decrypted.value == U64_LARGE


def test_u64_and_u128_bounds_and_bool_rejection_on_stealth_carriers() -> None:
    """Booleans, negative values, and integer overflows beyond u64/u128/u32 are rejected."""
    enc = EncryptedData(raw=b"\x00" * 80)

    with pytest.raises(TypeError, match="bool"):
        StealthOutputBody(public_nonce=b"\xaa" * 32, encrypted_data=enc, minimum_value_promise=True)
    with pytest.raises(ValueError, match="u64"):
        StealthOutputBody(
            public_nonce=b"\xaa" * 32,
            encrypted_data=enc,
            minimum_value_promise=U64_MAX + 1,
        )
    with pytest.raises(ValueError, match="public_nonce"):
        StealthOutputBody(public_nonce=b"\xaa" * 31, encrypted_data=enc, minimum_value_promise=0)

    with pytest.raises(TypeError, match="bool"):
        UnspentOutput(
            commitment=b"\x11" * 32,
            sender_public_nonce=b"\x22" * 32,
            encrypted_data=enc,
            minimum_value_promise=False,
        )
    with pytest.raises(ValueError, match="u64"):
        UnspentOutput(
            commitment=b"\x11" * 32,
            sender_public_nonce=b"\x22" * 32,
            encrypted_data=enc,
            minimum_value_promise=U64_MAX + 1,
        )

    valid_unspent = UnspentOutput(
        commitment=b"\x11" * 32,
        sender_public_nonce=b"\x22" * 32,
        encrypted_data=enc,
        minimum_value_promise=0,
    )
    with pytest.raises(TypeError, match="bool"):
        StealthUnspentOutput(output=valid_unspent, auth={"Key": "ff" * 32}, tag=True)
    with pytest.raises(ValueError, match="auth"):
        StealthUnspentOutput(output=valid_unspent, auth={}, tag=0)

    with pytest.raises(TypeError, match="bool"):
        DecryptedData(mask=b"\x01" * 32, value=True)
    with pytest.raises(ValueError, match="u64"):
        DecryptedData(mask=b"\x01" * 32, value=U64_MAX + 1)
    with pytest.raises(ValueError, match="memo"):
        DecryptedData(mask=b"\x01" * 32, value=1, memo=b"\x00" * 256)

    with pytest.raises(TypeError, match="bool"):
        StealthInputsStatement(inputs=(), revealed_amount=True)
    with pytest.raises(ValueError, match="u128"):
        StealthInputsStatement(inputs=(), revealed_amount=U128_MAX + 1)

    with pytest.raises(TypeError, match="bool"):
        RevealedOutput(amount=True, receiver=b"\x44" * 32)
    with pytest.raises(ValueError, match="u128"):
        RevealedOutput(amount=U128_MAX + 1, receiver=b"\x44" * 32)


def test_proof_and_hex_carriers_enforce_32_byte_lengths_and_strict_hex() -> None:
    """ElgamalVerifiableBalance, ViewableBalanceProof, and hex decoders reject malformed inputs."""
    with pytest.raises(ValueError, match="encrypted"):
        ElgamalVerifiableBalance(encrypted=b"\x01" * 31, public_nonce=b"\x02" * 32)
    with pytest.raises(ValueError, match="public_nonce"):
        ElgamalVerifiableBalance(encrypted=b"\x01" * 32, public_nonce=b"\x02" * 33)

    with pytest.raises(ValueError, match="s_r"):
        ViewableBalanceProof(
            elgamal_encrypted=b"\x01" * 32,
            elgamal_public_nonce=b"\x02" * 32,
            c_prime=b"\x03" * 32,
            e_prime=b"\x04" * 32,
            r_prime=b"\x05" * 32,
            s_v=b"\x06" * 32,
            s_m=b"\x07" * 32,
            s_r=b"\x08" * 16,
        )

    for bad_hex in ("0X" + "aa" * 32, "aa " + "bb" * 31, " " + "aa" * 32):
        with pytest.raises(ValueError):
            hex_to_bytes(bad_hex)
        with pytest.raises(ValueError):
            OneTimePublicKey.from_json(bad_hex)

    with pytest.raises(ValueError):
        EncryptedData.from_json("00 " + "00" * 79)

    for bad_amount in (" 10", "10_00", "+10", "١٢"):
        with pytest.raises(TypeError):
            require_amount({"amount": bad_amount}, "amount")
