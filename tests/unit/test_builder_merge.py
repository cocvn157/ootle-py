"""Coverage for ``TransactionBuilder.merge`` workspace + input remapping."""

from __future__ import annotations

from ootle import TransactionBuilder
from ootle._types.network import Network
from ootle._types.substate import SubstateId, SubstateRequirement
from tests._helpers.builder import build_body
from tests._helpers.stealth import REVEALED_RECEIVER


def test_merge_remaps_workspace_ids_when_dst_already_has_buckets() -> None:
    """Workspace ids in src should be offset by the count already in dst."""
    dst = (
        TransactionBuilder(Network.LOCAL_NET)
        .call_method("component_a", "take")
        .put_last_instruction_output_on_workspace("dst_bucket")
    )
    src = (
        TransactionBuilder(Network.LOCAL_NET)
        .call_method("component_b", "take")
        .put_last_instruction_output_on_workspace("src_bucket")
        .call_method_on_workspace("src_bucket", "deposit")
    )
    dst.merge(src)
    body = build_body(dst)
    # dst's bucket is at id 0; src's bucket should be remapped to id 1.
    keys = [
        i["PutLastInstructionOutputOnWorkspace"]["key"]
        for i in body["instructions"]
        if "PutLastInstructionOutputOnWorkspace" in i
    ]
    assert keys == [0, 1]
    workspace_calls = [
        i["CallMethod"]["call"]
        for i in body["instructions"]
        if "CallMethod" in i and isinstance(i["CallMethod"]["call"], dict)
    ]
    assert {"Workspace": 1} in workspace_calls


def test_merge_remaps_args_referencing_remapped_workspace() -> None:
    """A workspace-referenced ``InstructionArg`` survives the offset rewrite."""
    from ootle._types.instructions import (  # noqa: PLC0415
        InstructionArgWorkspace,
        WorkspaceOffsetId,
    )

    dst = (
        TransactionBuilder(Network.LOCAL_NET)
        .call_method("component_x", "x")
        .put_last_instruction_output_on_workspace("dst_buck")
    )
    src_b = TransactionBuilder(Network.LOCAL_NET)
    src_b.call_method("component_b", "take").put_last_instruction_output_on_workspace("src_buck")
    wid = src_b._workspace_ids["src_buck"]  # pyright: ignore[reportPrivateUsage]  # internal access
    src_b.call_method(
        "component_b",
        "consume",
        (InstructionArgWorkspace(WorkspaceOffsetId(id=wid)),),
    )
    dst.merge(src_b)
    body = build_body(dst)
    consume = next(
        i["CallMethod"]
        for i in body["instructions"]
        if i.get("CallMethod", {}).get("method") == "consume"
    )
    arg = consume["args"][0]
    # Original wid was 0; offset by len(dst._workspace_ids) (=1) → 1.
    assert arg["Workspace"]["id"] == 1


def test_merge_remaps_stealth_transfer_revealed_input_bucket() -> None:
    """A merged ``StealthTransferInstruction``'s revealed-input bucket is offset."""
    from ootle._types._tari_constants import TARI_TOKEN  # noqa: PLC0415
    from ootle._types.address import ResourceAddress  # noqa: PLC0415
    from ootle._types.instructions import (  # noqa: PLC0415
        StealthTransferInstruction,
        WorkspaceOffsetId,
    )
    from ootle._types.stealth import StealthTransferStatement  # noqa: PLC0415

    dst = (
        TransactionBuilder(Network.LOCAL_NET)
        .call_method("component_x", "x")
        .put_last_instruction_output_on_workspace("dst_buck")
    )
    src = TransactionBuilder(Network.LOCAL_NET)
    src.add_instruction(
        StealthTransferInstruction(
            resource=ResourceAddress(TARI_TOKEN),
            statement=StealthTransferStatement.revealed_only(100, 100, REVEALED_RECEIVER),
            revealed_input_bucket=WorkspaceOffsetId(id=0),
        )
    )
    dst.merge(src)
    body = build_body(dst)
    transfer = next(i["StealthTransfer"] for i in body["instructions"] if "StealthTransfer" in i)
    # dst already holds one bucket (id 0) → offset 1 → src's ref 0 becomes 1.
    assert transfer["revealed_input_bucket"]["id"] == 1


def test_merge_carries_inputs_from_src() -> None:
    dst = TransactionBuilder(Network.LOCAL_NET)
    req = SubstateRequirement(id=SubstateId("component_carried"), version=None)
    src = TransactionBuilder(Network.LOCAL_NET).add_input(req)
    dst.merge(src)
    body = build_body(dst)
    assert any(i["substate_id"] == "component_carried" for i in body["inputs"])


def test_merge_no_offset_when_dst_empty() -> None:
    """Offset = 0 path: src is copied verbatim into a fresh dst."""
    dst = TransactionBuilder(Network.LOCAL_NET)
    src = (
        TransactionBuilder(Network.LOCAL_NET)
        .call_method("component_b", "take")
        .put_last_instruction_output_on_workspace("solo")
    )
    dst.merge(src)
    body = build_body(dst)
    keys = [
        i["PutLastInstructionOutputOnWorkspace"]["key"]
        for i in body["instructions"]
        if "PutLastInstructionOutputOnWorkspace" in i
    ]
    assert keys == [0]


def test_merge_remaps_create_account_bucket_workspace_id() -> None:
    """A merged ``CreateAccount`` instruction's deposit bucket id and offset survive remapping."""
    from ootle._types.instructions import (  # noqa: PLC0415
        CreateAccount,
        WorkspaceOffsetId,
    )

    dst = (
        TransactionBuilder(Network.LOCAL_NET)
        .call_method("component_x", "x")
        .put_last_instruction_output_on_workspace("dst_buck")
    )
    src = (
        TransactionBuilder(Network.LOCAL_NET)
        .call_method("component_b", "withdraw")
        .put_last_instruction_output_on_workspace("deposit_buck")
        .add_instruction(
            CreateAccount(
                owner_public_key=b"\x11" * 32,
                bucket_workspace_id=WorkspaceOffsetId(id=0, offset=2),
            )
        )
        .add_instruction(CreateAccount(owner_public_key=b"\x22" * 32, bucket_workspace_id=None))
    )
    dst.merge(src)
    body = build_body(dst)
    creates = [i["CreateAccount"] for i in body["instructions"] if "CreateAccount" in i]
    assert creates[0]["bucket_workspace_id"] == {"id": 1, "offset": 2}
    assert creates[1]["bucket_workspace_id"] is None


def test_merge_remaps_pay_fee_from_bucket_workspace_id() -> None:
    """``PayFeeFromBucket`` in both body and fee instructions is remapped when dst holds buckets."""
    from ootle._types.instructions import (  # noqa: PLC0415
        PayFeeFromBucket,
        WorkspaceOffsetId,
    )

    dst = (
        TransactionBuilder(Network.LOCAL_NET)
        .call_method("component_x", "x")
        .put_last_instruction_output_on_workspace("dst_buck")
    )
    src = TransactionBuilder(Network.LOCAL_NET)
    src.add_instruction(PayFeeFromBucket(bucket=WorkspaceOffsetId(id=0, offset=1)))
    src.with_fee_instructions_builder(
        lambda f: (
            f.call_method("component_fee", "withdraw")
            .put_last_instruction_output_on_workspace("fee_buck")
            .pay_fee_from_bucket("fee_buck")
        )
    )
    dst.merge(src)
    body = build_body(dst)
    body_pay = next(i["PayFeeFromBucket"] for i in body["instructions"] if "PayFeeFromBucket" in i)
    assert body_pay["bucket"] == {"id": 1, "offset": 1}
    fee_put = next(
        i["PutLastInstructionOutputOnWorkspace"]
        for i in body["fee_instructions"]
        if "PutLastInstructionOutputOnWorkspace" in i
    )
    fee_pay = next(
        i["PayFeeFromBucket"] for i in body["fee_instructions"] if "PayFeeFromBucket" in i
    )
    assert fee_put["key"] == 1
    assert fee_pay["bucket"] == {"id": 1, "offset": None}
