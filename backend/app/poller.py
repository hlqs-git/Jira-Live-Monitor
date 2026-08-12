from __future__ import annotations

import asyncio
from datetime import datetime, timezone, timedelta

from sqlalchemy import delete, select

from .config import settings
from .database import SessionLocal
from .jira import JiraClient, extract_issue, parse_jira_dt, parse_jsm_iso
from .models import CommentSeen, ChangeSeen, Event, Issue, MonitorState
from .sse import broker


TRACKED_FIELDS = {
    "status": "STATUS",
    "assignee": "ASSIGNEE",
    "priority": "PRIORITY",
}


def utcnow():
    return datetime.now(timezone.utc)


async def emit_event(session, *, issue_key, event_type, event_time=None, field=None,
                     old_value=None, new_value=None, author=None, body=None, public=None,
                     pending_notification_ids=None):
    event_time = event_time or utcnow()
    ev = Event(
        monitor_name=settings.jira_monitor_name,
        issue_key=issue_key,
        event_type=event_type,
        field=field,
        old_value=old_value,
        new_value=new_value,
        author=author,
        body=body,
        public=public,
        event_time=event_time,
        created_at=utcnow(),
    )
    session.add(ev)
    await session.flush()
    if pending_notification_ids is not None:
        pending_notification_ids.append(ev.id)

    await broker.publish({
        "id": ev.id,
        "monitor_name": ev.monitor_name,
        "issue_key": issue_key,
        "event_type": event_type,
        "field": field,
        "old_value": old_value,
        "new_value": new_value,
        "author": author,
        "body": body,
        "public": public,
        "event_time": event_time.isoformat(),
    })


async def get_monitor_state(session) -> MonitorState:
    result = await session.execute(
        select(MonitorState).where(MonitorState.monitor_name == settings.jira_monitor_name)
    )
    state = result.scalar_one_or_none()
    if not state:
        state = MonitorState(monitor_name=settings.jira_monitor_name, initialized=False)
        session.add(state)
        await session.flush()
    return state


async def process_changelog(session, jira: JiraClient, issue_key: str, baseline: bool,
                            pending_notification_ids=None):
    changes = await jira.changelog(issue_key)

    for change in changes:
        cid = str(change.get("id"))
        exists = await session.execute(
            select(ChangeSeen.id).where(
                ChangeSeen.monitor_name == settings.jira_monitor_name,
                ChangeSeen.issue_key == issue_key,
                ChangeSeen.change_id == cid,
            )
        )
        if exists.scalar_one_or_none() is not None:
            continue

        session.add(ChangeSeen(
            monitor_name=settings.jira_monitor_name,
            issue_key=issue_key,
            change_id=cid,
        ))

        if baseline:
            continue

        author = (change.get("author") or {}).get("displayName")
        when = parse_jira_dt(change.get("created")) or utcnow()

        for item in change.get("items", []):
            field = item.get("field")
            event_type = TRACKED_FIELDS.get(field)
            if not event_type:
                continue
            await emit_event(
                session,
                issue_key=issue_key,
                event_type=event_type,
                event_time=when,
                field=field,
                old_value=item.get("fromString"),
                new_value=item.get("toString"),
                author=author,
                pending_notification_ids=pending_notification_ids,
            )


async def process_comments(session, jira: JiraClient, issue_key: str, baseline: bool,
                           pending_notification_ids=None):
    comments = await jira.comments(issue_key)

    for comment in comments:
        cid = str(comment.get("id"))
        exists = await session.execute(
            select(CommentSeen.id).where(
                CommentSeen.monitor_name == settings.jira_monitor_name,
                CommentSeen.issue_key == issue_key,
                CommentSeen.comment_id == cid,
            )
        )
        if exists.scalar_one_or_none() is not None:
            continue

        session.add(CommentSeen(
            monitor_name=settings.jira_monitor_name,
            issue_key=issue_key,
            comment_id=cid,
        ))

        if baseline:
            continue

        author = (comment.get("author") or {}).get("displayName")
        created = parse_jsm_iso((comment.get("created") or {}).get("iso8601")) or utcnow()

        await emit_event(
            session,
            issue_key=issue_key,
            event_type="COMMENT",
            event_time=created,
            author=author,
            body=comment.get("body"),
            public=comment.get("public"),
            pending_notification_ids=pending_notification_ids,
        )


def enqueue_committed_events(event_ids, notification_sink):
    if notification_sink is None:
        return
    for event_id in event_ids:
        try:
            notification_sink.enqueue(event_id)
        except Exception as exc:
            print(f"[feishu] enqueue error event_id={event_id} error={type(exc).__name__}", flush=True)


async def single_poll(notification_sink=None):
    jira = JiraClient()
    now = utcnow()
    pending_notification_ids = []

    async with SessionLocal() as session:
        state = await get_monitor_state(session)
        state.last_poll_at = now
        baseline = not state.initialized

        try:
            queue_items = await jira.queue_issues()
            current = {item["key"]: item for item in queue_items if item.get("key")}

            # Existing database rows for this monitor
            res = await session.execute(
                select(Issue).where(Issue.monitor_name == settings.jira_monitor_name)
            )
            db_issues = {x.issue_key: x for x in res.scalars().all()}

            # Detect removed tickets
            for key, row in db_issues.items():
                if row.in_queue and key not in current:
                    row.in_queue = False
                    row.last_seen_at = now
                    if not baseline:
                        await emit_event(
                            session,
                            issue_key=key,
                            event_type="REMOVED",
                            event_time=now,
                            old_value="IN_QUEUE",
                            new_value="OUT_OF_QUEUE",
                            pending_notification_ids=pending_notification_ids,
                        )

            # New/current tickets
            for key, raw in current.items():
                parsed = extract_issue(raw)
                row = db_issues.get(key)

                if row is None:
                    row = Issue(
                        monitor_name=settings.jira_monitor_name,
                        issue_key=key,
                        jira_id=parsed["jira_id"],
                        summary=parsed["summary"],
                        status=parsed["status"],
                        assignee=parsed["assignee"],
                        reporter=parsed["reporter"],
                        priority=parsed["priority"],
                        created_at=parsed["created_at"],
                        last_seen_at=now,
                        in_queue=True,
                        sla_breached=parsed["sla_breached"],
                        sla_paused=parsed["sla_paused"],
                        sla_remaining_ms=parsed["sla_remaining_ms"],
                    )
                    session.add(row)
                    await session.flush()

                    if not baseline:
                        await emit_event(
                            session,
                            issue_key=key,
                            event_type="NEW",
                            event_time=now,
                            new_value=parsed["summary"],
                            pending_notification_ids=pending_notification_ids,
                        )
                else:
                    was_in_queue = row.in_queue
                    old_sla_breached = row.sla_breached

                    row.jira_id = parsed["jira_id"]
                    row.summary = parsed["summary"]
                    row.status = parsed["status"]
                    row.assignee = parsed["assignee"]
                    row.reporter = parsed["reporter"]
                    row.priority = parsed["priority"]
                    row.created_at = parsed["created_at"]
                    row.last_seen_at = now
                    row.in_queue = True
                    row.sla_breached = parsed["sla_breached"]
                    row.sla_paused = parsed["sla_paused"]
                    row.sla_remaining_ms = parsed["sla_remaining_ms"]

                    if not baseline and not was_in_queue:
                        await emit_event(
                            session,
                            issue_key=key,
                            event_type="NEW",
                            event_time=now,
                            new_value=parsed["summary"],
                            pending_notification_ids=pending_notification_ids,
                        )

                    if not baseline and old_sla_breached is False and parsed["sla_breached"] is True:
                        await emit_event(
                            session,
                            issue_key=key,
                            event_type="SLA_BREACHED",
                            event_time=now,
                            old_value="false",
                            new_value="true",
                            pending_notification_ids=pending_notification_ids,
                        )

                # We intentionally fetch details for all currently monitored tickets.
                # Queue 172 is small in the validated environment and this gives reliable
                # event detection without relying on Jira webhooks/admin privileges.
                await process_changelog(session, jira, key, baseline, pending_notification_ids)
                await process_comments(session, jira, key, baseline, pending_notification_ids)

            state.initialized = True
            state.last_success_at = now
            state.last_error = None

            # Retention cleanup
            cutoff = now - timedelta(days=settings.event_retention_days)
            await session.execute(delete(Event).where(Event.created_at < cutoff))

            await session.commit()
            enqueue_committed_events(pending_notification_ids, notification_sink)

        except Exception as exc:
            error_text = f"{type(exc).__name__}: {exc}"
            await session.rollback()
            state = await get_monitor_state(session)
            state.last_poll_at = now
            state.last_error = error_text
            await session.commit()
            raise


async def poll_loop(notification_sink=None):
    while True:
        try:
            await single_poll(notification_sink)
        except Exception as exc:
            print(f"[poller] error: {exc}", flush=True)
        await asyncio.sleep(max(5, settings.poll_interval))
