import asyncio

import pytest

import app.main as main
from app.poller import enqueue_committed_events


class Sink:
    def __init__(self): self.ids = []
    def enqueue(self, event_id):
        self.ids.append(event_id)
        return True


def test_committed_event_ids_are_forwarded_in_order():
    sink = Sink()
    enqueue_committed_events([3, 5, 8], sink)
    assert sink.ids == [3, 5, 8]


def test_missing_sink_is_safe():
    enqueue_committed_events([3], None)


@pytest.mark.asyncio
async def test_lifespan_starts_notifier_before_poller_and_stops_after_cancel(monkeypatch):
    calls = []

    class Notifier:
        async def start(self): calls.append("notifier-start")
        async def stop(self): calls.append("notifier-stop")

    async def poll_loop(sink):
        calls.append(("poll-start", sink))
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            calls.append("poll-cancel")
            raise

    class Begin:
        async def __aenter__(self):
            class Conn:
                async def run_sync(self, fn): calls.append("db-init")
            return Conn()
        async def __aexit__(self, *args): return False

    class Engine:
        def begin(self): return Begin()

    notifier = Notifier()
    monkeypatch.setattr(main, "engine", Engine())
    monkeypatch.setattr(main, "feishu_notifier", notifier, raising=False)
    monkeypatch.setattr(main, "poll_loop", poll_loop)
    async with main.lifespan(main.app):
        await asyncio.sleep(0)
        assert calls[:3] == ["db-init", "notifier-start", ("poll-start", notifier)]
    assert calls[-2:] == ["poll-cancel", "notifier-stop"]

def test_sink_failure_does_not_escape():
    class BrokenSink:
        def enqueue(self, event_id):
            raise RuntimeError("queue unavailable")
    enqueue_committed_events([3], BrokenSink())