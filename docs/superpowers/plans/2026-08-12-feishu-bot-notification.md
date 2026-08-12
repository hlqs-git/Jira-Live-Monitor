# Feishu Bot Notification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Send all seven committed Jira monitor event types to one signed Feishu custom-bot webhook as interactive cards without blocking Jira polling, database persistence, or SSE.

**Architecture:** A poll records newly created event IDs and enqueues them only after its database transaction commits. A bounded in-memory `FeishuNotifier` worker reloads each committed event and issue, formats a card, and delivers it through an async signed `FeishuClient` with bounded retry. FastAPI lifespan owns notifier startup and graceful shutdown.

**Tech Stack:** Python 3.12, FastAPI lifespan, asyncio, SQLAlchemy 2 async ORM, httpx 0.28.1, pydantic-settings 2.10.1, pytest, pytest-asyncio, aiosqlite.

## Global Constraints

- Support exactly one Feishu group and all event types: `NEW`, `REMOVED`, `STATUS`, `ASSIGNEE`, `PRIORITY`, `COMMENT`, `SLA_BREACHED`.
- Require both Webhook URL and signing secret whenever `FEISHU_ENABLED=true`; never log either value.
- Enqueue only committed `Event.id` values; first-run baseline produces no notification.
- Queue capacity defaults to `1000`; a full queue drops the notification with a warning and never blocks the poller.
- Request timeout defaults to `10` seconds; retry count defaults to `3` and must be between `0` and `10`.
- Retry temporary failures after `1`, `2`, `4`, then at most `8` seconds; permanent failures are not retried.
- Graceful shutdown has a fixed `10` second queue-drain limit; unfinished in-memory tasks may be lost afterward.
- Comment cards show at most `500` characters and logs never include comment bodies.
- Tests must use fake or mock HTTP transports and must never call a real Feishu webhook.
- Do not change Jira event-detection rules, database retention, SSE payloads, or browser notification behavior.
- Treat Feishu business code `11232` as retryable rate limiting; use `code == 0` as the primary success signal and `StatusCode == 0` only as legacy compatibility, per the [official custom-bot guide](https://open.feishu.cn/document/ukTMukTMukTM/ucTM5YjL3ETO24yNxkjN?lang=zh-CN).

## File Map

- Create `backend/requirements-dev.txt`: test-only dependencies layered on production requirements.
- Create `backend/pytest.ini`: asyncio test configuration and test discovery.
- Create `backend/tests/conftest.py`: safe required environment variables before application imports.
- Create `backend/tests/test_config.py`: Feishu configuration validation.
- Modify `backend/app/config.py`: Feishu settings and cross-field validation.
- Create `backend/app/feishu_cards.py`: pure interactive-card formatting.
- Create `backend/tests/test_feishu_cards.py`: all event-card variants, truncation, fallbacks, and links.
- Create `backend/app/feishu_client.py`: signing, HTTP delivery, response classification, and redacted errors.
- Create `backend/tests/test_feishu_client.py`: signature and HTTP behavior using `httpx.MockTransport`.
- Create `backend/app/notifier.py`: bounded queue, database loading, retry, and graceful shutdown.
- Create `backend/tests/test_notifier.py`: queue, retries, loading, and shutdown behavior.
- Modify `backend/app/poller.py`: collect IDs, rollback partial work on errors, enqueue after commit.
- Modify `backend/app/main.py`: own notifier lifecycle and pass the sink to the poll loop.
- Create `backend/tests/test_poller_notifications.py`: commit-order, rollback, and baseline integration tests.
- Create `backend/tests/test_main_lifespan.py`: notifier lifecycle ordering.
- Modify `.env.example`: Feishu variables with non-secret placeholders.
- Modify `README.md`: bot setup, deployment, validation, and troubleshooting.

---

### Task 1: Test Infrastructure and Feishu Configuration

**Files:**
- Create: `backend/requirements-dev.txt`
- Create: `backend/pytest.ini`
- Create: `backend/tests/conftest.py`
- Create: `backend/tests/test_config.py`
- Modify: `backend/app/config.py`

**Interfaces:**
- Consumes: Existing `Settings` fields and `.env` loading behavior.
- Produces: `Settings.feishu_enabled: bool`, `feishu_webhook_url: str | None`, `feishu_secret: str | None`, `feishu_timeout: float`, `feishu_max_retries: int`, and `feishu_queue_size: int`.

- [ ] **Step 1: Add the test dependency manifest and pytest configuration**

Create `backend/requirements-dev.txt`:

```text
-r requirements.txt
pytest==8.4.1
pytest-asyncio==1.1.0
aiosqlite==0.21.0
```

Create `backend/pytest.ini`:

```ini
[pytest]
asyncio_mode = auto
testpaths = tests
```

Create `backend/tests/conftest.py` so importing `app.config` never reads real credentials:

```python
import os

os.environ.setdefault("JIRA_EMAIL", "test@example.com")
os.environ.setdefault("JIRA_TOKEN", "test-jira-token")
os.environ.setdefault("JIRA_CLOUD_ID", "test-cloud-id")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
```

- [ ] **Step 2: Install test dependencies**

Run from `backend`:

```bash
python -m pip install -r requirements-dev.txt
```

Expected: installation completes and `python -m pytest --version` prints pytest `8.4.1`.

- [ ] **Step 3: Write failing configuration tests**

Create `backend/tests/test_config.py`:

```python
import pytest
from pydantic import ValidationError

from app.config import Settings


BASE = {
    "jira_email": "test@example.com",
    "jira_token": "jira-token",
    "jira_cloud_id": "cloud-id",
    "database_url": "sqlite+aiosqlite:///:memory:",
}


def make_settings(**overrides):
    return Settings(_env_file=None, **BASE, **overrides)


def test_feishu_is_disabled_by_default():
    value = make_settings()
    assert value.feishu_enabled is False
    assert value.feishu_webhook_url is None
    assert value.feishu_secret is None
    assert value.feishu_timeout == 10
    assert value.feishu_max_retries == 3
    assert value.feishu_queue_size == 1000


@pytest.mark.parametrize("missing", ["feishu_webhook_url", "feishu_secret"])
def test_enabled_feishu_requires_both_credentials(missing):
    values = {
        "feishu_enabled": True,
        "feishu_webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/test",
        "feishu_secret": "secret",
    }
    values[missing] = None
    with pytest.raises(ValidationError, match=missing):
        make_settings(**values)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("feishu_timeout", 0),
        ("feishu_max_retries", -1),
        ("feishu_max_retries", 11),
        ("feishu_queue_size", 0),
    ],
)
def test_feishu_numeric_ranges(field, value):
    with pytest.raises(ValidationError):
        make_settings(**{field: value})
```

- [ ] **Step 4: Run the configuration tests and verify they fail**

Run from `backend`:

```bash
python -m pytest tests/test_config.py -v
```

Expected: FAIL because `Settings` does not expose the `feishu_*` fields or enforce credential validation.

- [ ] **Step 5: Implement the minimal settings and cross-field validation**

Modify `backend/app/config.py` to add constrained fields and an after-validator:

```python
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Existing Jira, polling, database, and retention fields remain unchanged.
    feishu_enabled: bool = False
    feishu_webhook_url: str | None = None
    feishu_secret: str | None = None
    feishu_timeout: float = Field(default=10, gt=0)
    feishu_max_retries: int = Field(default=3, ge=0, le=10)
    feishu_queue_size: int = Field(default=1000, gt=0)

    @model_validator(mode="after")
    def validate_feishu_credentials(self):
        if self.feishu_enabled:
            if not self.feishu_webhook_url:
                raise ValueError("feishu_webhook_url is required when Feishu is enabled")
            if not self.feishu_secret:
                raise ValueError("feishu_secret is required when Feishu is enabled")
        return self
```

Keep `model_config` and the module-level `settings = Settings()` unchanged.

- [ ] **Step 6: Run tests and commit**

Run from `backend`:

```bash
python -m pytest tests/test_config.py -v
```

Expected: all configuration tests PASS.

Then run from repository root:

```bash
git add backend/requirements-dev.txt backend/pytest.ini backend/tests/conftest.py backend/tests/test_config.py backend/app/config.py
git commit -m "feat: configure Feishu notifications"
```

---

### Task 2: Interactive Card Formatter

**Files:**
- Create: `backend/app/feishu_cards.py`
- Create: `backend/tests/test_feishu_cards.py`

**Interfaces:**
- Consumes: `app.models.Event`, optional `app.models.Issue`, and a configured Jira site URL.
- Produces: `build_event_card(event: Event, issue: Issue | None, jira_site_url: str) -> dict[str, Any]` and `COMMENT_PREVIEW_LIMIT = 500`.

- [ ] **Step 1: Write failing tests for all seven event variants**

Create `backend/tests/test_feishu_cards.py` with a small factory and parameterized expectations:

```python
from datetime import datetime, timezone

import pytest

from app.feishu_cards import COMMENT_PREVIEW_LIMIT, build_event_card
from app.models import Event, Issue


def make_event(event_type, **values):
    defaults = {
        "id": 7,
        "monitor_name": "NCP ALL PENDING",
        "issue_key": "NCP-42",
        "event_type": event_type,
        "event_time": datetime(2026, 8, 12, 4, 30, tzinfo=timezone.utc),
        "created_at": datetime(2026, 8, 12, 4, 30, tzinfo=timezone.utc),
    }
    defaults.update(values)
    return Event(**defaults)


def make_issue():
    return Issue(
        monitor_name="NCP ALL PENDING",
        issue_key="NCP-42",
        summary="Core switch is unreachable",
    )


@pytest.mark.parametrize(
    ("event_type", "template", "title"),
    [
        ("NEW", "blue", "新工单进入队列"),
        ("REMOVED", "grey", "工单离开队列"),
        ("STATUS", "orange", "状态变更"),
        ("ASSIGNEE", "orange", "经办人变更"),
        ("PRIORITY", "orange", "优先级变更"),
        ("COMMENT", "green", "新增评论"),
        ("SLA_BREACHED", "red", "SLA 已超时"),
    ],
)
def test_card_header_for_every_event(event_type, template, title):
    card = build_event_card(make_event(event_type), make_issue(), "https://jira.example.com/")
    assert card["msg_type"] == "interactive"
    assert card["card"]["header"]["template"] == template
    assert card["card"]["header"]["title"]["content"] == title


def test_change_card_contains_old_new_author_and_encoded_jira_link():
    event = make_event(
        "STATUS", old_value="Waiting", new_value="In Progress", author="Alice Chen"
    )
    card = build_event_card(event, make_issue(), "https://jira.example.com/")
    rendered = str(card)
    assert "Waiting" in rendered
    assert "In Progress" in rendered
    assert "Alice Chen" in rendered
    assert "https://jira.example.com/browse/NCP-42" in rendered


def test_comment_card_labels_public_and_truncates_body():
    body = "x" * (COMMENT_PREVIEW_LIMIT + 20)
    card = build_event_card(
        make_event("COMMENT", author="Customer", body=body, public=True),
        make_issue(),
        "https://jira.example.com",
    )
    rendered = str(card)
    assert "公开回复" in rendered
    assert "x" * COMMENT_PREVIEW_LIMIT in rendered
    assert "x" * (COMMENT_PREVIEW_LIMIT + 1) not in rendered
    assert "…" in rendered


def test_missing_issue_and_values_use_readable_fallbacks():
    card = build_event_card(make_event("ASSIGNEE"), None, "https://jira.example.com")
    rendered = str(card)
    assert "无标题" in rendered
    assert "未设置" in rendered
```

- [ ] **Step 2: Run formatter tests and verify they fail**

Run from `backend`:

```bash
python -m pytest tests/test_feishu_cards.py -v
```

Expected: collection FAILS with `ModuleNotFoundError: No module named 'app.feishu_cards'`.

- [ ] **Step 3: Implement the pure formatter**

Create `backend/app/feishu_cards.py` with these public constants and function:

```python
from typing import Any
from urllib.parse import quote

from .models import Event, Issue

COMMENT_PREVIEW_LIMIT = 500
EVENT_PRESENTATION = {
    "NEW": ("新工单进入队列", "blue"),
    "REMOVED": ("工单离开队列", "grey"),
    "STATUS": ("状态变更", "orange"),
    "ASSIGNEE": ("经办人变更", "orange"),
    "PRIORITY": ("优先级变更", "orange"),
    "COMMENT": ("新增评论", "green"),
    "SLA_BREACHED": ("SLA 已超时", "red"),
}


def build_event_card(
    event: Event,
    issue: Issue | None,
    jira_site_url: str,
) -> dict[str, Any]:
    """Return a Feishu custom-bot interactive message payload."""
```

Implementation requirements:

- Strip the trailing slash from `jira_site_url` and URL-encode `event.issue_key` with `quote(event.issue_key, safe="")`.
- Add fixed fields for 工单, 标题, 监控队列, and 时间.
- Add 旧值, 新值, and 操作人 for `STATUS`, `ASSIGNEE`, and `PRIORITY`.
- Add 评论类型, 评论人, and 评论内容 for `COMMENT`; use `公开回复` when `public is True`, otherwise `内部评论`.
- Add 队列状态 for `NEW` and `REMOVED`, and an SLA warning for `SLA_BREACHED`.
- Use `未设置`, `未知`, and `无标题` fallbacks; escape or normalize content so user text cannot break `lark_md` structure.
- Add one `action` element with a primary `button` whose text is `打开 Jira 工单` and whose URL is the generated Jira link.

- [ ] **Step 4: Run formatter tests and commit**

Run from `backend`:

```bash
python -m pytest tests/test_feishu_cards.py -v
```

Expected: all formatter tests PASS.

Then run from repository root:

```bash
git add backend/app/feishu_cards.py backend/tests/test_feishu_cards.py
git commit -m "feat: format Feishu event cards"
```

---

### Task 3: Signed Feishu HTTP Client

**Files:**
- Create: `backend/app/feishu_client.py`
- Create: `backend/tests/test_feishu_client.py`

**Interfaces:**
- Consumes: Webhook URL, signing secret, timeout, an interactive-card payload, and optionally an injected `httpx.AsyncClient`.
- Produces: `generate_signature(timestamp: int, secret: str) -> str`, `FeishuDeliveryError(message: str, retryable: bool, status_code: int | None = None)`, and `FeishuClient.send(payload: dict) -> None` / `close() -> None`.

- [ ] **Step 1: Write failing signature and client tests**

Create `backend/tests/test_feishu_client.py`:

```python
import base64
import hashlib
import hmac

import httpx
import pytest

from app.feishu_client import FeishuClient, FeishuDeliveryError, generate_signature


def test_signature_matches_feishu_algorithm():
    timestamp = 1723435200
    secret = "signing-secret"
    expected = base64.b64encode(
        hmac.new(f"{timestamp}\n{secret}".encode(), digestmod=hashlib.sha256).digest()
    ).decode()
    assert generate_signature(timestamp, secret) == expected


@pytest.mark.asyncio
async def test_send_adds_timestamp_signature_and_card():
    captured = {}

    def handler(request):
        captured.update(request=request, body=request.read())
        return httpx.Response(200, json={"code": 0, "msg": "success"})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = FeishuClient(
        "https://open.feishu.cn/open-apis/bot/v2/hook/test",
        "signing-secret",
        timeout=10,
        http_client=http,
        clock=lambda: 1723435200,
    )
    await client.send({"msg_type": "interactive", "card": {"elements": []}})
    payload = __import__("json").loads(captured["body"])
    assert payload["timestamp"] == "1723435200"
    assert payload["sign"] == generate_signature(1723435200, "signing-secret")
    assert payload["msg_type"] == "interactive"
    await client.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [429, 500, 503])
async def test_temporary_http_status_is_retryable(status):
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(status))
    )
    client = FeishuClient("https://example.invalid/hook", "secret", 10, http_client=http)
    with pytest.raises(FeishuDeliveryError) as caught:
        await client.send({"msg_type": "interactive", "card": {}})
    assert caught.value.retryable is True
    assert caught.value.status_code == status
    await client.close()


@pytest.mark.asyncio
async def test_permanent_http_and_business_errors_are_not_retryable():
    responses = iter(
        [httpx.Response(400), httpx.Response(200, json={"code": 19021, "msg": "bad sign"})]
    )
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: next(responses))
    )
    client = FeishuClient("https://example.invalid/hook", "secret", 10, http_client=http)
    for _ in range(2):
        with pytest.raises(FeishuDeliveryError) as caught:
            await client.send({"msg_type": "interactive", "card": {}})
        assert caught.value.retryable is False
    await client.close()
```

Also add a connection-error test whose `MockTransport` handler raises `httpx.ConnectError` and assert `retryable is True`.

- [ ] **Step 2: Run client tests and verify they fail**

Run from `backend`:

```bash
python -m pytest tests/test_feishu_client.py -v
```

Expected: collection FAILS because `app.feishu_client` does not exist.

- [ ] **Step 3: Implement signing, delivery, and safe errors**

Create `backend/app/feishu_client.py` with this shape:

```python
import base64
import hashlib
import hmac
import time
from collections.abc import Callable
from typing import Any

import httpx


class FeishuDeliveryError(Exception):
    def __init__(self, message: str, *, retryable: bool, status_code: int | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code


def generate_signature(timestamp: int, secret: str) -> str:
    key = f"{timestamp}\n{secret}".encode("utf-8")
    digest = hmac.new(key, digestmod=hashlib.sha256).digest()
    return base64.b64encode(digest).decode("utf-8")


class FeishuClient:
    def __init__(
        self,
        webhook_url: str,
        secret: str,
        timeout: float,
        *,
        http_client: httpx.AsyncClient | None = None,
        clock: Callable[[], float] = time.time,
    ):
        self._webhook_url = webhook_url
        self._secret = secret
        self._clock = clock
        self._owns_client = http_client is None
        self._http = http_client or httpx.AsyncClient(
            timeout=timeout,
            headers={"Content-Type": "application/json; charset=utf-8"},
        )

    async def send(self, payload: dict[str, Any]) -> None:
        timestamp = int(self._clock())
        request_payload = dict(payload)
        request_payload["timestamp"] = str(timestamp)
        request_payload["sign"] = generate_signature(timestamp, self._secret)
        try:
            response = await self._http.post(self._webhook_url, json=request_payload)
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            raise FeishuDeliveryError(
                f"Feishu network error: {type(exc).__name__}", retryable=True
            ) from exc

        if response.status_code == 429 or response.status_code >= 500:
            raise FeishuDeliveryError(
                "Feishu temporary HTTP error",
                retryable=True,
                status_code=response.status_code,
            )
        if response.status_code >= 400:
            raise FeishuDeliveryError(
                "Feishu permanent HTTP error",
                retryable=False,
                status_code=response.status_code,
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise FeishuDeliveryError(
                "Feishu returned invalid JSON", retryable=False
            ) from exc

        code = data.get("code")
        if code is None:
            code = data.get("StatusCode")
        if code == 0:
            return
        raise FeishuDeliveryError(
            f"Feishu business error code={code}",
            retryable=code == 11232,
        )

    async def close(self) -> None:
        if self._owns_client:
            await self._http.aclose()
```

Implementation requirements:

- Merge `timestamp` as a decimal string and `sign` into a copy of the formatter payload.
- Convert `httpx.TimeoutException`, `httpx.ConnectError`, HTTP `429`, and HTTP `5xx` to retryable errors.
- Convert other HTTP `4xx`, invalid JSON, and nonzero Feishu business codes to permanent errors, except official rate-limit code `11232`; add `test_rate_limit_business_code_is_retryable` using a `200` response body of `{"code": 11232, "msg": "rate limited"}`.
- Error messages may include status and Feishu business code but never the request URL, secret, sign, full response body, or payload.
- Close only the internally created client; an injected client remains owned by its test/caller.

- [ ] **Step 4: Run client tests and commit**

Run from `backend`:

```bash
python -m pytest tests/test_feishu_client.py -v
```

Expected: all client tests PASS.

Then run from repository root:

```bash
git add backend/app/feishu_client.py backend/tests/test_feishu_client.py
git commit -m "feat: send signed Feishu webhooks"
```

---

### Task 4: Bounded Notification Worker and Retry

**Files:**
- Create: `backend/app/notifier.py`
- Create: `backend/tests/test_notifier.py`

**Interfaces:**
- Consumes: `Settings`, `SessionLocal`, `FeishuClient`, `build_event_card`, and committed integer event IDs.
- Produces: `load_event_context(event_id: int, session_factory) -> tuple[Event, Issue | None] | None`, `FeishuNotifier.start()`, synchronous `enqueue(event_id: int) -> bool`, and async `stop() -> None`.

- [ ] **Step 1: Write failing loader, queue, and retry tests**

Create `backend/tests/test_notifier.py`. Use simple fakes for isolated worker behavior:

```python
import asyncio
from datetime import datetime, timezone

import pytest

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


def context():
    event = Event(
        id=1,
        monitor_name="NCP ALL PENDING",
        issue_key="NCP-1",
        event_type="NEW",
        event_time=datetime.now(timezone.utc),
        created_at=datetime.now(timezone.utc),
    )
    issue = Issue(
        monitor_name="NCP ALL PENDING", issue_key="NCP-1", summary="Test issue"
    )
    return event, issue


async def load_context(event_id):
    return context()


@pytest.mark.asyncio
async def test_enqueue_is_nonblocking_and_returns_false_when_full(settings_factory):
    notifier = FeishuNotifier(
        settings_factory(feishu_queue_size=1),
        client=FakeClient(),
        loader=load_context,
    )
    assert notifier.enqueue(1) is True
    assert notifier.enqueue(2) is False


@pytest.mark.asyncio
async def test_retryable_failure_uses_expected_delays(settings_factory):
    client = FakeClient([
        FeishuDeliveryError("temporary", retryable=True),
        FeishuDeliveryError("temporary", retryable=True),
        None,
    ])
    delays = []

    async def fake_sleep(delay):
        delays.append(delay)

    notifier = FeishuNotifier(
        settings_factory(feishu_max_retries=3),
        client=client,
        loader=load_context,
        sleep=fake_sleep,
    )
    await notifier.deliver(1)
    assert len(client.calls) == 3
    assert delays == [1, 2]


@pytest.mark.asyncio
async def test_permanent_failure_is_not_retried(settings_factory):
    client = FakeClient([FeishuDeliveryError("bad request", retryable=False)])
    notifier = FeishuNotifier(
        settings_factory(), client=client, loader=load_context
    )
    await notifier.deliver(1)
    assert len(client.calls) == 1


@pytest.mark.asyncio
async def test_start_processes_queue_and_stop_closes_client(settings_factory):
    client = FakeClient()
    notifier = FeishuNotifier(
        settings_factory(), client=client, loader=load_context
    )
    await notifier.start()
    assert notifier.enqueue(1) is True
    await asyncio.wait_for(notifier.queue.join(), timeout=1)
    await notifier.stop()
    assert len(client.calls) == 1
    assert client.closed is True
```

Add a `settings_factory` fixture to this test module or `conftest.py` that returns a fully valid enabled `Settings`. Add tests that a missing event is skipped, `FEISHU_ENABLED=false` is a no-op, delay caps at `8`, and `stop()` cancels the worker after a patched short equivalent of the 10-second timeout.

- [ ] **Step 2: Run notifier tests and verify they fail**

Run from `backend`:

```bash
python -m pytest tests/test_notifier.py -v
```

Expected: collection FAILS because `app.notifier` does not exist.

- [ ] **Step 3: Implement the database loader and notifier**

Create `backend/app/notifier.py` with these boundaries:

```python
import asyncio
import logging
from collections.abc import Awaitable, Callable

from sqlalchemy import select

from .config import Settings
from .database import SessionLocal
from .feishu_cards import build_event_card
from .feishu_client import FeishuClient, FeishuDeliveryError
from .models import Event, Issue

logger = logging.getLogger(__name__)
Context = tuple[Event, Issue | None]


async def load_event_context(event_id: int, session_factory=SessionLocal) -> Context | None:
    async with session_factory() as session:
        event = await session.get(Event, event_id)
        if event is None:
            return None
        result = await session.execute(
            select(Issue).where(
                Issue.monitor_name == event.monitor_name,
                Issue.issue_key == event.issue_key,
            )
        )
        return event, result.scalar_one_or_none()


class FeishuNotifier:
    def __init__(
        self,
        settings: Settings,
        *,
        client: FeishuClient | None = None,
        loader: Callable[[int], Awaitable[Context | None]] | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        shutdown_timeout: float = 10,
    ):
        self.settings = settings
        self.queue: asyncio.Queue[int] = asyncio.Queue(settings.feishu_queue_size)
        self.client = client
        self.loader = loader or load_event_context
        self.sleep = sleep
        self.shutdown_timeout = shutdown_timeout
        self.worker: asyncio.Task | None = None
        self.accepting = False

    async def start(self) -> None:
        if not self.settings.feishu_enabled:
            return
        if self.client is None:
            self.client = FeishuClient(
                self.settings.feishu_webhook_url,
                self.settings.feishu_secret,
                self.settings.feishu_timeout,
            )
        self.accepting = True
        self.worker = asyncio.create_task(self._run())

    def enqueue(self, event_id: int) -> bool:
        if not self.settings.feishu_enabled or not self.accepting:
            return False
        try:
            self.queue.put_nowait(event_id)
            return True
        except asyncio.QueueFull:
            logger.warning("Feishu queue full event_id=%s", event_id)
            return False

    async def deliver(self, event_id: int) -> None:
        context = await self.loader(event_id)
        if context is None:
            logger.warning("Feishu event missing event_id=%s", event_id)
            return
        event, issue = context
        payload = build_event_card(event, issue, self.settings.jira_site_url)
        for attempt in range(self.settings.feishu_max_retries + 1):
            try:
                await self.client.send(payload)
                return
            except FeishuDeliveryError as exc:
                if not exc.retryable or attempt == self.settings.feishu_max_retries:
                    logger.error(
                        "Feishu delivery failed event_id=%s issue_key=%s attempt=%s error=%s",
                        event_id, event.issue_key, attempt + 1, type(exc).__name__,
                    )
                    return
                await self.sleep(min(2 ** attempt, 8))

    async def _run(self) -> None:
        while True:
            event_id = await self.queue.get()
            try:
                await self.deliver(event_id)
            except Exception as exc:
                logger.exception(
                    "Feishu worker error event_id=%s error=%s",
                    event_id, type(exc).__name__,
                )
            finally:
                self.queue.task_done()

    async def stop(self) -> None:
        if not self.settings.feishu_enabled:
            return
        self.accepting = False
        try:
            await asyncio.wait_for(self.queue.join(), timeout=self.shutdown_timeout)
        except TimeoutError:
            logger.warning("Feishu queue drain timed out")
        if self.worker is not None:
            self.worker.cancel()
            try:
                await self.worker
            except asyncio.CancelledError:
                pass
        if self.client is not None:
            await self.client.close()
```

Implementation requirements:

- Construct an `asyncio.Queue[int]` with `settings.feishu_queue_size`.
- Disabled mode returns `False` from `enqueue`, and `start`/`stop` are safe no-ops.
- `enqueue` uses `put_nowait`; catch `asyncio.QueueFull`, log only event ID, and return `False`.
- The Worker always calls `queue.task_done()` in `finally`, catches unexpected per-task exceptions, logs event ID and error type, then continues.
- `deliver` loads fresh committed rows, builds the card with `settings.jira_site_url`, and retries only `FeishuDeliveryError(retryable=True)`.
- Delay is `min(2 ** retry_index, 8)` where the first retry index is zero, yielding `1, 2, 4, 8`.
- Logs include event ID, issue key when available, attempt count, status/error type; omit payload, body, Webhook, secret, and signature.
- `stop` rejects new enqueue calls, waits for `queue.join()` with the fixed production default of 10 seconds, cancels and awaits the Worker, then closes the client.

- [ ] **Step 4: Add a real async-SQLite loader test**

In `backend/tests/test_notifier.py`, create an engine using `sqlite+aiosqlite:///:memory:` and `StaticPool`, create all `Base.metadata`, insert one matching `Event` and `Issue`, and assert `load_event_context` returns both. Dispose the engine in `finally`. This proves the production query uses `monitor_name + issue_key` correctly.

- [ ] **Step 5: Run notifier tests and commit**

Run from `backend`:

```bash
python -m pytest tests/test_notifier.py -v
```

Expected: all notifier tests PASS with no real network calls.

Then run from repository root:

```bash
git add backend/app/notifier.py backend/tests/test_notifier.py
git commit -m "feat: queue Feishu notifications"
```

---

### Task 5: Commit-After-Notify Poller Integration

**Files:**
- Modify: `backend/app/poller.py`
- Create: `backend/tests/test_poller_notifications.py`

**Interfaces:**
- Consumes: A sink with synchronous `enqueue(event_id: int) -> bool`.
- Produces: `emit_event(session, *, pending_notification_ids: list[int], issue_key, event_type, event_time=None, field=None, old_value=None, new_value=None, author=None, body=None, public=None)`, propagated pending-ID lists in changelog/comment processing, `single_poll(notification_sink=None)`, and `poll_loop(notification_sink=None)`.

- [ ] **Step 1: Write failing integration tests for commit order, baseline, and rollback**

Create `backend/tests/test_poller_notifications.py` with an async SQLite database and monkeypatch `app.poller.SessionLocal` to its session factory. Define:

```python
class RecordingSink:
    def __init__(self, session_factory):
        self.session_factory = session_factory
        self.ids = []

    def enqueue(self, event_id):
        self.ids.append(event_id)
        return True


class FakeJira:
    def __init__(self, *, fail_comments=False):
        self.fail_comments = fail_comments

    async def queue_issues(self):
        return [{
            "id": "10001",
            "key": "NCP-1",
            "fields": {
                "summary": "New outage",
                "status": {"name": "Open"},
                "priority": {"name": "High"},
            },
        }]

    async def changelog(self, issue_key):
        return []

    async def comments(self, issue_key):
        if self.fail_comments:
            raise RuntimeError("Jira comments unavailable")
        return []
```

Test cases:

- Seed `MonitorState(initialized=True)`, patch `JiraClient` to `FakeJira`, call `single_poll(sink)`, and assert the sink receives the committed `NEW` event ID and the event is queryable in a new session.
- Seed `MonitorState(initialized=False)`, call `single_poll(sink)`, and assert no event or notification is generated.
- Seed initialized state, use `FakeJira(fail_comments=True)`, expect `RuntimeError`, assert no new `Issue`/`Event` remains and `sink.ids == []`; assert `MonitorState.last_error` is stored in a clean follow-up transaction.

- [ ] **Step 2: Run the poller integration tests and verify they fail**

Run from `backend`:

```bash
python -m pytest tests/test_poller_notifications.py -v
```

Expected: FAIL because `single_poll` does not accept a sink and the exception path currently commits partial poll changes.

- [ ] **Step 3: Thread pending event IDs through event creation**

Modify signatures in `backend/app/poller.py`:

```python
async def emit_event(
    session,
    *,
    pending_notification_ids: list[int],
    issue_key,
    event_type,
    event_time=None,
    field=None,
    old_value=None,
    new_value=None,
    author=None,
    body=None,
    public=None,
):
    # Existing Event construction, flush, and SSE publish remain.
    pending_notification_ids.append(ev.id)


```

Change `process_changelog` to the exact signature `async def process_changelog(session, jira: JiraClient, issue_key: str, baseline: bool, pending_notification_ids: list[int])` and add `pending_notification_ids=pending_notification_ids` to its existing `emit_event` call. Change `process_comments` identically and add the keyword to its existing `emit_event` call. Do not alter their seen-marker or baseline branches.

Create one `pending_notification_ids: list[int] = []` at the start of `single_poll` and pass the same list to every `emit_event`, `process_changelog`, and `process_comments` call.

- [ ] **Step 4: Enqueue only after successful commit and rollback partial failures**

Change the poll entry points to:

```python
async def single_poll(notification_sink=None):
    # Existing poll work.
    await session.commit()
    if notification_sink is not None:
        for event_id in pending_notification_ids:
            notification_sink.enqueue(event_id)


async def poll_loop(notification_sink=None):
    while True:
        try:
            await single_poll(notification_sink)
        except Exception as exc:
            print(f"[poller] error: {exc}", flush=True)
        await asyncio.sleep(max(5, settings.poll_interval))
```

In the `single_poll` exception block, first capture a redacted `error_text`, then `await session.rollback()`. Start a clean transaction by calling `get_monitor_state(session)`, set `last_poll_at` and `last_error`, commit only that state, and re-raise. This prevents partially built Issues, Events, and seen markers from being committed after a failed poll.

- [ ] **Step 5: Run poller integration and existing tests, then commit**

Run from `backend`:

```bash
python -m pytest tests/test_poller_notifications.py -v
python -m pytest -v
```

Expected: all tests PASS; the failure test confirms zero notification IDs and zero partial Event rows.

Then run from repository root:

```bash
git add backend/app/poller.py backend/tests/test_poller_notifications.py
git commit -m "feat: dispatch committed events to Feishu"
```

---

### Task 6: FastAPI Lifecycle Wiring

**Files:**
- Modify: `backend/app/main.py`
- Create: `backend/tests/test_main_lifespan.py`

**Interfaces:**
- Consumes: `FeishuNotifier(settings)`, `start()`, `stop()`, and `poll_loop(notification_sink)`.
- Produces: One application-owned notifier that starts before the poll task and drains after the poll task is cancelled.

- [ ] **Step 1: Write a failing lifespan-order test**

Create `backend/tests/test_main_lifespan.py` and monkeypatch the module-owned notifier plus `poll_loop`:

```python
import asyncio
from contextlib import asynccontextmanager

import pytest

import app.main as main


@pytest.mark.asyncio
async def test_lifespan_starts_notifier_before_poller_and_stops_after_cancel(monkeypatch):
    calls = []

    class FakeNotifier:
        async def start(self):
            calls.append("notifier-start")

        async def stop(self):
            calls.append("notifier-stop")

    async def fake_poll_loop(sink):
        calls.append(("poll-start", sink))
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            calls.append("poll-cancel")
            raise

    @asynccontextmanager
    async def fake_engine_begin():
        class Connection:
            async def run_sync(self, fn):
                calls.append("db-init")
        yield Connection()

    fake = FakeNotifier()
    monkeypatch.setattr(main, "feishu_notifier", fake)
    monkeypatch.setattr(main, "poll_loop", fake_poll_loop)
    monkeypatch.setattr(main.engine, "begin", fake_engine_begin)

    async with main.lifespan(main.app):
        await asyncio.sleep(0)
        assert calls[:3] == ["db-init", "notifier-start", ("poll-start", fake)]

    assert calls[-2:] == ["poll-cancel", "notifier-stop"]
```

Use the shown async context manager as the engine fake; if SQLAlchemy attribute assignment rejects the instance patch, patch `main.engine` with an object exposing `begin = fake_engine_begin`. Preserve the asserted lifecycle order.

- [ ] **Step 2: Run the lifespan test and verify it fails**

Run from `backend`:

```bash
python -m pytest tests/test_main_lifespan.py -v
```

Expected: FAIL because `main` has no `feishu_notifier` and calls `poll_loop()` without a sink.

- [ ] **Step 3: Wire notifier startup and shutdown**

Modify `backend/app/main.py`:

```python
from .config import settings
from .notifier import FeishuNotifier

feishu_notifier = FeishuNotifier(settings)


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    await feishu_notifier.start()
    task = asyncio.create_task(poll_loop(feishu_notifier))
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        await feishu_notifier.stop()
```

If notifier startup fails, do not start the poller; allow application startup to fail clearly.

- [ ] **Step 4: Run lifecycle and full test suites, then commit**

Run from `backend`:

```bash
python -m pytest tests/test_main_lifespan.py -v
python -m pytest -v
```

Expected: all tests PASS and no test contacts an external Webhook.

Then run from repository root:

```bash
git add backend/app/main.py backend/tests/test_main_lifespan.py
git commit -m "feat: manage Feishu notifier lifecycle"
```

---

### Task 7: Deployment Documentation and Final Verification

**Files:**
- Modify: `.env.example`
- Modify: `README.md`

**Interfaces:**
- Consumes: Final configuration names and operational behavior from Tasks 1–6.
- Produces: Copy-pasteable deployment configuration, Feishu setup instructions, and troubleshooting guidance without real secrets.

- [ ] **Step 1: Add safe environment-variable examples**

Append this section to `.env.example`:

```dotenv
# ===== Feishu notifications =====
# Create a custom bot in the target group and enable signature verification.
FEISHU_ENABLED=false
FEISHU_WEBHOOK_URL=https://open.feishu.cn/open-apis/bot/v2/hook/REPLACE_WITH_YOUR_WEBHOOK_ID
FEISHU_SECRET=REPLACE_WITH_YOUR_SIGNING_SECRET
FEISHU_TIMEOUT=10
FEISHU_MAX_RETRIES=3
FEISHU_QUEUE_SIZE=1000
```

Do not add a working URL, token, signature, or secret.

- [ ] **Step 2: Document setup, validation, and failure behavior**

Update `README.md` with a “飞书机器人通知” section that explicitly covers:

1. Add a custom bot to the target Feishu group.
2. Enable signature verification and copy Webhook plus Secret into the server's untracked `.env`.
3. Set `FEISHU_ENABLED=true` and recreate the app container with `docker compose up -d --force-recreate app`.
4. Trigger a disposable Jira event and verify the card title, fields, and “打开 Jira 工单” button.
5. Explain all seven sent event types, retry behavior, queue-full dropping, the 10-second shutdown limit, and loss of queued notifications on process crash/restart.
6. Explain that startup fails when enabled credentials are absent, and show `docker compose logs --tail=200 app` for diagnosis.
7. Warn users never to paste the Webhook or Secret into Git, tickets, chat, logs, or screenshots.

- [ ] **Step 3: Run automated and static verification**

Run from `backend`:

```bash
python -m pytest -v
python -m compileall -q app
```

Expected: all tests PASS and compileall exits `0`.

Run from repository root:

```bash
git diff --check
git grep -nE "(REPLACE_WITH_YOUR_SIGNING_SECRET|REPLACE_WITH_YOUR_WEBHOOK_ID)" -- .env.example README.md
```

Expected: `git diff --check` exits `0`; placeholder values appear only in documentation/example configuration, with no real credentials.

- [ ] **Step 4: Build the production container**

Run from repository root:

```bash
docker compose build app
```

Expected: image builds successfully with production dependencies only; test dependencies are not installed in the runtime image.

- [ ] **Step 5: Commit documentation**

```bash
git add .env.example README.md
git commit -m "docs: configure Feishu bot notifications"
```

- [ ] **Step 6: Review final scope and history**

Run:

```bash
git status --short
git log --oneline -7
```

Expected: working tree is clean and history contains one focused commit for each completed task. Do not push or open a pull request unless the user separately requests it.
