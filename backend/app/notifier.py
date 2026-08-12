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
        result = await session.execute(select(Issue).where(
            Issue.monitor_name == event.monitor_name,
            Issue.issue_key == event.issue_key,
        ))
        return event, result.scalar_one_or_none()


class FeishuNotifier:
    def __init__(self, settings: Settings, *, client: FeishuClient | None = None,
                 loader: Callable[[int], Awaitable[Context | None]] | None = None,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 shutdown_timeout: float = 10):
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
            self.client = FeishuClient(self.settings.feishu_webhook_url,
                                       self.settings.feishu_secret,
                                       self.settings.feishu_timeout)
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
                    logger.error("Feishu delivery failed event_id=%s issue_key=%s attempt=%s error=%s",
                                 event_id, event.issue_key, attempt + 1, type(exc).__name__)
                    return
                await self.sleep(min(2 ** attempt, 8))

    async def _run(self) -> None:
        while True:
            event_id = await self.queue.get()
            try:
                await self.deliver(event_id)
            except Exception as exc:
                logger.exception("Feishu worker error event_id=%s error=%s",
                                 event_id, type(exc).__name__)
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
