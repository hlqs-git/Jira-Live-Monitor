import asyncio
from datetime import datetime, timezone

import pytest

from app.config import Settings
from app.feishu_client import FeishuDeliveryError
from app.models import Event, Issue
from app.notifier import FeishuNotifier


class FakeClient:
    def __init__(self, outcomes=None):
        self.outcomes = list(outcomes or [None])
        self.calls = []
        self.closed = False

    async def send(self, payload):
        self.calls.append(payload)
        outcome = self.outcomes.pop(0) if self.outcomes else None
        if isinstance(outcome, Exception):
            raise outcome

    async def close(self):
        self.closed = True


def settings(**overrides):
    values = dict(
        jira_email="a@b.com", jira_token="x", jira_cloud_id="c",
        database_url="sqlite+aiosqlite:///:memory:", feishu_enabled=True,
        feishu_webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test", feishu_secret="secret",
    )
    values.update(overrides)
    return Settings(_env_file=None, **values)


def context():
    now = datetime.now(timezone.utc)
    return (
        Event(id=1, monitor_name="NCP ALL PENDING", issue_key="NCP-1",
              event_type="NEW", event_time=now, created_at=now),
        Issue(monitor_name="NCP ALL PENDING", issue_key="NCP-1", summary="Test"),
    )


async def load_context(event_id):
    return context()


def test_enqueue_rejects_before_start():
    notifier = FeishuNotifier(settings(), client=FakeClient(), loader=load_context)
    assert notifier.enqueue(1) is False


@pytest.mark.asyncio
async def test_queue_full_drops_without_blocking():
    notifier = FeishuNotifier(settings(feishu_queue_size=1), client=FakeClient(), loader=load_context)
    notifier.accepting = True
    assert notifier.enqueue(1) is True
    assert notifier.enqueue(2) is False


@pytest.mark.asyncio
async def test_retryable_errors_back_off_then_succeed():
    client = FakeClient([
        FeishuDeliveryError("temporary", retryable=True),
        FeishuDeliveryError("temporary", retryable=True), None,
    ])
    delays = []
    async def sleep(delay): delays.append(delay)
    notifier = FeishuNotifier(settings(), client=client, loader=load_context, sleep=sleep)
    await notifier.deliver(1)
    assert len(client.calls) == 3
    assert delays == [1, 2]


@pytest.mark.asyncio
async def test_start_processes_and_stop_closes():
    client = FakeClient()
    notifier = FeishuNotifier(settings(), client=client, loader=load_context)
    await notifier.start()
    assert notifier.enqueue(1) is True
    await asyncio.wait_for(notifier.queue.join(), timeout=1)
    await notifier.stop()
    assert len(client.calls) == 1
    assert client.closed is True


@pytest.mark.asyncio
async def test_disabled_notifier_is_noop():
    notifier = FeishuNotifier(settings(feishu_enabled=False), client=FakeClient(), loader=load_context)
    await notifier.start()
    assert notifier.enqueue(1) is False
    await notifier.stop()

@pytest.mark.asyncio
async def test_unexpected_worker_error_log_does_not_include_exception_message(caplog):
    async def bad_loader(event_id):
        raise RuntimeError("SENTINEL_SECRET_BODY")
    notifier = FeishuNotifier(settings(), client=FakeClient(), loader=bad_loader)
    await notifier.start()
    notifier.enqueue(1)
    await asyncio.wait_for(notifier.queue.join(), timeout=1)
    await notifier.stop()
    assert "SENTINEL_SECRET_BODY" not in caplog.text