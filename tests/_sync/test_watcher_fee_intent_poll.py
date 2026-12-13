"""Regression tests for polling REST when SSE emits a non-Commit tag before REST persists."""

from __future__ import annotations

from concurrent.futures import Future

import pytest
from pytest_httpx import HTTPXMock

import ootle._sync._watcher._pending as pending_mod
from ootle._sync._transport import IndexerTransport
from ootle._sync._watcher import PendingTransaction
from ootle._types.reject_reason import ExecutionFailure
from ootle._types.transaction import TransactionId
from ootle.errors import TransactionRejectedError
from tests._helpers.encoded import encoded

_TX = TransactionId("feedface" * 8)
_FINALIZED_REJECT = {
    "result": {
        "Finalized": {
            "final_decision": {"Abort": "exec failed"},
            "execution_result": encoded(
                {"finalize": {"result": {"Reject": {"ExecutionFailure": "exec failed"}}}}
            ),
            "abort_details": "exec failed",
        }
    }
}


class _TagWatcher:
    def __init__(self, tag: str) -> None:
        self._tag = tag

    def register(self, _tx_id: TransactionId) -> Future[str | None]:
        future: Future[str | None] = Future()
        future.set_result(self._tag)
        return future

    def unregister(self, _tx_id: TransactionId) -> None:
        pass


def test_watch_fee_intent_polls_rest_until_persisted(
    httpx_mock: HTTPXMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pending_mod, "_REST_POLL_INTERVAL", 0.001)
    transport = IndexerTransport("http://idx")
    url = f"{transport.url}/transactions/{_TX}/result"
    httpx_mock.add_response(url=url, json={"result": "Pending"})
    httpx_mock.add_response(url=url, json=_FINALIZED_REJECT)
    pending = PendingTransaction(
        tx_id=_TX,
        _transport=transport,
        _watcher=_TagWatcher("FeeIntentCommit"),  # pyright: ignore[reportArgumentType]
        _timeout=5.0,
    )
    with pytest.raises(TransactionRejectedError) as exc:
        pending.watch()
    transport.close()
    assert exc.value.tx_id == _TX
    assert exc.value.reject_reason == ExecutionFailure(message="exec failed")
