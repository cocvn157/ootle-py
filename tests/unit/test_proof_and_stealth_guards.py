"""Regression tests for proof-window rollback and stealth output-body parsing."""

from __future__ import annotations

import json

import pytest

from ootle import TransactionBuilder
from ootle._crypto._wasm_stealth_helpers import parse_output_body
from ootle.errors import InvalidArgumentError
from tests._helpers.builder import build_body


def test_with_authorized_proof_rolls_back_on_callback_exception() -> None:
    builder = (
        TransactionBuilder(0)
        .call_method("component_a", "create_proof")
        .put_last_instruction_output_on_workspace("badge_proof")
    )
    before_count = len(build_body(builder)["instructions"])

    def _boom(b: TransactionBuilder) -> TransactionBuilder:
        b.call_method("component_b", "protected_action")
        msg = "callback failed mid-window"
        raise RuntimeError(msg)

    with pytest.raises(RuntimeError, match="callback failed mid-window"):
        builder.with_authorized_proof("badge_proof", _boom)

    # Opening AuthorizeProof and partial body instruction must both be rolled back.
    after_body = build_body(builder)
    assert len(after_body["instructions"]) == before_count
    assert not any("AuthorizeProof" in ins for ins in after_body["instructions"])

    # Builder remains usable for a subsequent balanced proof window.
    builder.with_authorized_proof("badge_proof", lambda b: b.call_method("component_b", "succeed"))
    final_instructions = build_body(builder)["instructions"]
    assert "AuthorizeProof" in final_instructions[before_count]
    assert "CallMethod" in final_instructions[before_count + 1]
    assert "DropProofAuthorization" in final_instructions[before_count + 2]


def test_parse_output_body_accepts_wrapped_and_bare_payloads() -> None:
    nonce_hex = "11" * 32
    encrypted_hex = "22" * 80
    bare = {
        "commitment": "33" * 32,
        "sender_public_nonce": nonce_hex,
        "encrypted_data": encrypted_hex,
        "minimum_value_promise": 0,
        "viewable_balance_proof": None,
    }
    wrapped = {"output": bare, "auth": {"Key": nonce_hex}, "tag": 0}

    assert parse_output_body(json.dumps(bare)) == (
        bytes.fromhex(nonce_hex),
        bytes.fromhex(encrypted_hex),
    )
    assert parse_output_body(json.dumps(wrapped)) == (
        bytes.fromhex(nonce_hex),
        bytes.fromhex(encrypted_hex),
    )


@pytest.mark.parametrize(
    "raw_json",
    [
        "{not valid json",
        "[]",
        '"a string"',
        json.dumps({"output": None}),
        json.dumps({"output": "corrupt"}),
        json.dumps({"output": {}}),
        json.dumps({"sender_public_nonce": "not-hex", "encrypted_data": "aa"}),
    ],
)
def test_parse_output_body_raises_invalid_argument_error_on_malformed_input(
    raw_json: str,
) -> None:
    with pytest.raises(InvalidArgumentError):
        parse_output_body(raw_json)
