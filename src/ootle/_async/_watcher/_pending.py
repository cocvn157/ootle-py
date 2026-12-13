"""``AsyncPendingTransaction`` — handle for a submitted transaction.

``await pending.watch()`` registers with the client's multiplexed SSE
watcher (already subscribed to ``/events`` since before this transaction
was submitted — see :class:`~ootle._async._watcher._actor.AsyncTransactionWatcher`)
and awaits the matching ``TransactionFinalized`` event. ``FeeIntentCommit``,
any deadline, and an unavailable watcher all fall back to
``GET /transactions/{id}/result``, mirroring Rust's ``tx_watcher.rs``.

The indexer emits that event only when a receipt commits, and an aborted
transaction commits none, so the SSE wait also checks the REST result every
``_ABORT_POLL_INTERVAL`` seconds to surface an abort before the deadline.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Self

from ootle._types.outcome import TransactionOutcome
from ootle.errors import IndexerClientError, TransactionRejectedError, TransactionTimeoutError

if TYPE_CHECKING:
    from ootle._async._transport import AsyncIndexerTransport
    from ootle._async._watcher._actor import AsyncTransactionWatcher
    from ootle._types.receipt import TransactionReceipt
    from ootle._types.transaction import TransactionId

logger = logging.getLogger(__name__)

_COMMIT_TAG = "Commit"
_REST_POLL_INTERVAL = 1.0
"""Seconds between REST polls when the SSE watcher is unavailable."""
_ABORT_POLL_INTERVAL = 2.0
"""Seconds between REST checks while waiting on SSE (aborts emit no event)."""
_RECEIPT_POLL_INTERVAL = 0.5
"""Seconds between receipt polls while the indexer persists the result."""
_RECEIPT_WAIT_TIMEOUT = 10.0
"""Total seconds to wait for the receipt after finalisation before giving up."""


def _caller_cancelling() -> bool:
    """Whether the surrounding task itself has a pending cancellation.

    Distinguishes a watcher-initiated future cancellation (safe to swallow and
    fall back to REST) from a genuine cancellation of the caller's task (which
    must propagate). See ``asyncio.Task.cancelling``.
    """
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0


@dataclass(frozen=True, slots=True)
class AsyncPendingTransaction:
    """Handle for a submitted transaction; await :meth:`watch` to finalise."""

    tx_id: TransactionId
    _transport: AsyncIndexerTransport
    _watcher: AsyncTransactionWatcher | None = field(default=None)
    _timeout: float = field(default=60.0)

    def with_timeout(self, timeout: float) -> Self:
        """Return a copy with a new finalisation deadline (seconds)."""
        return dataclasses.replace(self, _timeout=timeout)

    async def watch(self) -> TransactionOutcome:
        """Wait for the transaction to finalise. Raises on rejection / timeout.

        Returns :meth:`TransactionOutcome.commit` /
        :meth:`~TransactionOutcome.only_fee_commit`. ``Commit`` is taken
        from the SSE event directly; any other finalisation tag is confirmed
        by polling the REST result for whatever time remains until the deadline.
        While waiting, the REST result is
        checked every ``_ABORT_POLL_INTERVAL`` seconds, since an abort emits
        no SSE event. If the SSE wait yields nothing — deadline reached, or
        the watcher stopped before finalisation — fall back to polling REST
        for whatever time remains, matching the no-watcher path.

        Raises:
            TransactionRejectedError: Consensus rejected the transaction.
            TransactionTimeoutError: Finalisation was not observed in time.
        """
        if self._watcher is None:
            return await self._poll_until_finalized(self._timeout)
        deadline = time.monotonic() + self._timeout
        future = self._watcher.register(self.tx_id)
        try:
            while (remaining := deadline - time.monotonic()) > 0:
                tag = await self._await_sse(future, min(_ABORT_POLL_INTERVAL, remaining))
                if tag == _COMMIT_TAG:
                    return TransactionOutcome.commit()
                if tag is not None:
                    return await self._poll_until_finalized(max(deadline - time.monotonic(), 0.0))
                # Watcher stopped, an event without a usable tag, or the deadline: poll below.
                if future.done() or time.monotonic() >= deadline:
                    break
                is_finalized, outcome = await self._transport.get_transaction_result(self.tx_id)
                if is_finalized and outcome is not None:
                    return self._classify(outcome)
        finally:
            self._watcher.unregister(self.tx_id)
        if not future.done():
            logger.warning("transaction %s: SSE deadline reached, polling result", self.tx_id)
        return await self._poll_until_finalized(max(deadline - time.monotonic(), 0.0))

    async def get_receipt(self, *, timeout: float | None = None) -> TransactionReceipt:
        """Fetch the full transaction receipt, polling until it is available.

        After :meth:`watch` observes finalisation over SSE, the indexer may not
        have persisted the receipt at ``GET /transaction-receipts/{id}`` yet, so
        a single fetch can race and 404. Poll until the receipt resolves or
        *timeout* seconds elapse.

        Args:
            timeout: Seconds to wait for the receipt. Defaults to
                ``_RECEIPT_WAIT_TIMEOUT``; pass ``0`` to attempt exactly once.

        Raises:
            IndexerClientError: The receipt did not become available in time.
        """
        deadline = time.monotonic() + (_RECEIPT_WAIT_TIMEOUT if timeout is None else timeout)
        while True:
            receipt = await self._transport.get_transaction_receipt(self.tx_id)
            if receipt is not None:
                return receipt
            if time.monotonic() >= deadline:
                msg = f"transaction receipt for {self.tx_id} not found"
                raise IndexerClientError(msg, status=404, body="", url=self._transport.url)
            await asyncio.sleep(_RECEIPT_POLL_INTERVAL)

    async def _await_sse(self, future: asyncio.Future[str | None], timeout: float) -> str | None:
        try:
            return await asyncio.wait_for(asyncio.shield(future), timeout)
        except TimeoutError:
            return None
        except asyncio.CancelledError:
            if not future.cancelled() or _caller_cancelling():
                raise
            logger.warning("transaction %s: SSE watcher stopped, polling result", self.tx_id)
            return None

    async def _poll_until_finalized(self, timeout: float) -> TransactionOutcome:
        deadline = time.monotonic() + timeout
        while True:
            is_finalized, outcome = await self._transport.get_transaction_result(self.tx_id)
            if is_finalized and outcome is not None:
                return self._classify(outcome)
            if time.monotonic() >= deadline:
                msg = f"transaction {self.tx_id} did not finalise within {self._timeout}s"
                raise TransactionTimeoutError(msg, tx_id=self.tx_id)
            await asyncio.sleep(_REST_POLL_INTERVAL)

    def _classify(self, outcome: TransactionOutcome) -> TransactionOutcome:
        if outcome.is_reject:
            msg = f"transaction {self.tx_id} rejected: {outcome.reason}"
            raise TransactionRejectedError(
                msg,
                tx_id=self.tx_id,
                reason=outcome.reason or "",
                reject_reason=outcome.reject_reason,
            )
        return outcome
