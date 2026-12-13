"""Implementation of :meth:`TransactionBuilder.merge`.

Lives in its own module so ``_transaction_builder.py`` stays under the
200-line cap. Workspace ids and blob indices are offset to keep merged
builders collision-free.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ootle._types.instructions import (
    AuthorizeProof,
    CallFunction,
    CallMethod,
    ComponentRefWorkspace,
    CreateAccount,
    DropProofAuthorization,
    Instruction,
    InstructionArg,
    InstructionArgWorkspace,
    PayFeeFromBucket,
    PublishTemplate,
    PutLastInstructionOutputOnWorkspace,
    StealthTransferInstruction,
    WorkspaceOffsetId,
)

if TYPE_CHECKING:
    from ootle._transaction_builder import TransactionBuilder


def _remap_workspace_offset(ws: WorkspaceOffsetId, *, offset: int) -> WorkspaceOffsetId:
    return WorkspaceOffsetId(id=ws.id + offset, offset=ws.offset)


def _remap_arg(arg: InstructionArg, *, offset: int) -> InstructionArg:
    if isinstance(arg, InstructionArgWorkspace):
        return InstructionArgWorkspace(_remap_workspace_offset(arg.workspace, offset=offset))
    return arg


def _remap_instruction(instr: Instruction, *, offset: int, blob_offset: int) -> Instruction:
    if isinstance(instr, PublishTemplate) and blob_offset:
        return PublishTemplate(binary=instr.binary + blob_offset, metadata_hash=instr.metadata_hash)
    if offset == 0:
        return instr
    return _remap_workspace_refs(instr, offset=offset)


def _remap_workspace_refs(instr: Instruction, *, offset: int) -> Instruction:
    """Offset every workspace id an instruction carries (assumes ``offset != 0``)."""
    match instr:
        case PutLastInstructionOutputOnWorkspace(key=key):
            remapped: Instruction = PutLastInstructionOutputOnWorkspace(key=key + offset)
        case CallMethod(call=call, method=method, args=args):
            new_call = (
                ComponentRefWorkspace(workspace_id=call.workspace_id + offset)
                if isinstance(call, ComponentRefWorkspace)
                else call
            )
            remapped = CallMethod(
                call=new_call,
                method=method,
                args=tuple(_remap_arg(a, offset=offset) for a in args),
            )
        case CallFunction(template_address=addr, function=fn, args=args):
            remapped = CallFunction(
                template_address=addr,
                function=fn,
                args=tuple(_remap_arg(a, offset=offset) for a in args),
            )
        case CreateAccount(owner_public_key=pk, bucket_workspace_id=bucket) if bucket is not None:
            remapped = CreateAccount(
                owner_public_key=pk,
                bucket_workspace_id=_remap_workspace_offset(bucket, offset=offset),
            )
        case PayFeeFromBucket(bucket=bucket):
            remapped = PayFeeFromBucket(bucket=_remap_workspace_offset(bucket, offset=offset))
        case StealthTransferInstruction():
            remapped = _remap_stealth_transfer(instr, offset=offset)
        case AuthorizeProof(proof=proof) | DropProofAuthorization(proof=proof):
            remapped = type(instr)(proof=_remap_workspace_offset(proof, offset=offset))
        case _:
            remapped = instr
    return remapped


def _remap_stealth_transfer(
    instr: StealthTransferInstruction, *, offset: int
) -> StealthTransferInstruction:
    bucket = instr.revealed_input_bucket
    if bucket is None:
        return instr
    return StealthTransferInstruction(
        resource=instr.resource,
        statement=instr.statement,
        revealed_input_bucket=WorkspaceOffsetId(id=bucket.id + offset, offset=bucket.offset),
    )


def _merge_workspace_ids(dst_ws: dict[str, int], src_ws: dict[str, int], *, offset: int) -> None:
    """Fold *src_ws* into *dst_ws*, offsetting each id by *offset*."""
    for label, wid in src_ws.items():
        dst_ws.setdefault(label, wid + offset)


def merge_into(dst: TransactionBuilder, src: TransactionBuilder) -> None:
    """Merge *src*'s state into *dst*, remapping workspace ids to avoid conflicts.

    Only instructions, inputs, blobs and workspace labels travel. Envelope
    fields — ``min_epoch``, ``max_epoch``, ``dry_run``, ``nonce`` — belong to
    *dst* alone, so a bound set on *src* is dropped. ``max_epoch`` is mandatory,
    so set it on *dst* (or let ``prepare()`` default it).

    Private fields of both builders are aliased into locals up front so the
    rest of the function operates on plain aliases.
    """
    # Aliases below deliberately reach into TransactionBuilder internals; the
    # alternative is duplicating the merge inside the class and overflowing
    # the 200-line cap on ``_transaction_builder.py``.
    dst_ws, dst_body, dst_fee = dst._workspace_ids, dst._body, dst._fee  # pyright: ignore[reportPrivateUsage]  # internal access
    src_ws, src_body, src_fee = src._workspace_ids, src._body, src._fee  # pyright: ignore[reportPrivateUsage]  # internal access
    offset, blob_offset = len(dst_ws), len(dst_body.blobs)
    _merge_workspace_ids(dst_ws, src_ws, offset=offset)
    dst_body.instructions.extend(
        _remap_instruction(i, offset=offset, blob_offset=blob_offset) for i in src_body.instructions
    )
    dst_fee.instructions.extend(
        _remap_instruction(i, offset=offset, blob_offset=blob_offset) for i in src_fee.instructions
    )
    for req in src_body.inputs:
        dst_body.add_input(req)
    for req in src_fee.inputs:
        dst_fee.add_input(req)
    for blob in src_body.blobs:
        dst_body.add_blob(blob)


def merge_fee_builder(dst: TransactionBuilder, inner: TransactionBuilder) -> None:
    """Merge *inner*'s body into *dst*'s fee block, remapping workspace ids.

    The inner builder allocates workspace ids from 0; *dst* may already use
    some, so every workspace id carried in the appended instructions (and the
    label→id map) is offset by ``len(dst._workspace_ids)`` — the same scheme
    :func:`merge_into` uses. Blobs are folded onto the main body so blob-index
    references stay valid.
    """
    dst_ws, dst_body, dst_fee = dst._workspace_ids, dst._body, dst._fee  # pyright: ignore[reportPrivateUsage]  # internal access
    inner_ws, inner_body, inner_fee = inner._workspace_ids, inner._body, inner._fee  # pyright: ignore[reportPrivateUsage]  # internal access
    offset, blob_offset = len(dst_ws), len(dst_body.blobs)
    _merge_workspace_ids(dst_ws, inner_ws, offset=offset)
    dst_fee.instructions.extend(
        _remap_instruction(i, offset=offset, blob_offset=blob_offset)
        for i in (*inner_body.instructions, *inner_fee.instructions)
    )
    for req in (*inner_body.inputs, *inner_fee.inputs):
        dst_fee.add_input(req)
    for blob in inner_body.blobs:
        dst_body.add_blob(blob)
