import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import router
from .database import engine
from .models import Base
from .schema import upgrade_schema
from .config import settings
from .notifier import FeishuNotifier
from .poller import poll_loop


feishu_notifier = FeishuNotifier(settings)


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await upgrade_schema(conn)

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


app = FastAPI(title="Jira NCP Live Monitor", lifespan=lifespan)
app.include_router(router)

static_dir = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.get("/")
async def dashboard():
    return FileResponse(static_dir / "index.html")
