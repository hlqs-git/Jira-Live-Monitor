from datetime import datetime

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import settings
from .database import get_db
from .models import Event, Issue, MonitorState
from .sse import broker

router = APIRouter(prefix="/api")


@router.get("/health")
async def health(db: AsyncSession = Depends(get_db)):
    res = await db.execute(
        select(MonitorState).where(MonitorState.monitor_name == settings.jira_monitor_name)
    )
    s = res.scalar_one_or_none()
    return {
        "ok": bool(s and s.last_success_at),
        "monitor_name": settings.jira_monitor_name,
        "service_desk_id": settings.jira_service_desk_id,
        "queue_id": settings.jira_queue_id,
        "jira_site_url": settings.jira_site_url,
        "poll_interval": settings.poll_interval,
        "initialized": bool(s and s.initialized),
        "last_poll_at": s.last_poll_at if s else None,
        "last_success_at": s.last_success_at if s else None,
        "last_error": s.last_error if s else None,
    }


@router.get("/issues")
async def issues(db: AsyncSession = Depends(get_db)):
    res = await db.execute(
        select(Issue)
        .where(
            Issue.monitor_name == settings.jira_monitor_name,
            Issue.in_queue.is_(True),
        )
        .order_by(Issue.created_at.desc().nullslast())
    )
    rows = res.scalars().all()
    return [
        {
            "issue_key": r.issue_key,
            "summary": r.summary,
            "status": r.status,
            "assignee": r.assignee,
            "reporter": r.reporter,
            "priority": r.priority,
            "created_at": r.created_at,
            "last_seen_at": r.last_seen_at,
            "sla_breached": r.sla_breached,
            "sla_paused": r.sla_paused,
            "sla_remaining_ms": r.sla_remaining_ms,
        }
        for r in rows
    ]


@router.get("/events")
async def events(
    limit: int = Query(default=100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Event)
        .where(Event.monitor_name == settings.jira_monitor_name)
        .order_by(desc(Event.event_time), desc(Event.id))
        .limit(limit)
    )
    rows = res.scalars().all()
    return [
        {
            "id": r.id,
            "issue_key": r.issue_key,
            "event_type": r.event_type,
            "field": r.field,
            "old_value": r.old_value,
            "new_value": r.new_value,
            "author": r.author,
            "body": r.body,
            "public": r.public,
            "event_time": r.event_time,
        }
        for r in rows
    ]


@router.get("/stream")
async def stream():
    return StreamingResponse(
        broker.subscribe(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
