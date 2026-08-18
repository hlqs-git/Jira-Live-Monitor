import asyncio

import pytest

import app.main as main


@pytest.mark.asyncio
async def test_lifespan_upgrades_schema_before_background_services(monkeypatch):
    calls = []

    class Notifier:
        async def start(self):
            calls.append("notifier-start")

        async def stop(self):
            calls.append("notifier-stop")

    async def poll_loop(sink):
        calls.append("poll-start")
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            raise

    async def upgrade_schema(conn):
        calls.append("db-upgrade")

    class Begin:
        async def __aenter__(self):
            class Conn:
                async def run_sync(self, fn):
                    calls.append("db-create")

            return Conn()

        async def __aexit__(self, *args):
            return False

    class Engine:
        def begin(self):
            return Begin()

    monkeypatch.setattr(main, "engine", Engine())
    monkeypatch.setattr(main, "upgrade_schema", upgrade_schema, raising=False)
    monkeypatch.setattr(main, "feishu_notifier", Notifier())
    monkeypatch.setattr(main, "poll_loop", poll_loop)

    async with main.lifespan(main.app):
        await asyncio.sleep(0)

    assert calls[:4] == ["db-create", "db-upgrade", "notifier-start", "poll-start"]
