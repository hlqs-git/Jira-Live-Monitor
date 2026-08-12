from __future__ import annotations
from datetime import datetime
from typing import Any

import httpx

from .config import settings


class JiraClient:
    def __init__(self):
        self.base = f"https://api.atlassian.com/ex/jira/{settings.jira_cloud_id}"
        self.auth = (settings.jira_email, settings.jira_token)
        self.timeout = settings.jira_timeout

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> dict:
        async with httpx.AsyncClient(
            timeout=self.timeout,
            auth=self.auth,
            headers={"Accept": "application/json"},
        ) as client:
            r = await client.get(f"{self.base}{path}", params=params)
            r.raise_for_status()
            return r.json()

    async def queue_issues(self) -> list[dict]:
        values: list[dict] = []
        start = 0
        while True:
            data = await self._get(
                f"/rest/servicedeskapi/servicedesk/{settings.jira_service_desk_id}/queue/{settings.jira_queue_id}/issue",
                params={"start": start, "limit": 50},
            )
            batch = data.get("values", [])
            values.extend(batch)
            if data.get("isLastPage", True):
                return values
            start += len(batch)
            if not batch:
                return values

    async def changelog(self, issue_key: str) -> list[dict]:
        values: list[dict] = []
        start_at = 0
        while True:
            data = await self._get(
                f"/rest/api/3/issue/{issue_key}/changelog",
                params={"startAt": start_at, "maxResults": 100},
            )
            batch = data.get("values", [])
            values.extend(batch)
            if data.get("isLast", True):
                return values
            start_at += len(batch)
            if not batch:
                return values

    async def comments(self, issue_key: str) -> list[dict]:
        values: list[dict] = []
        start = 0
        while True:
            data = await self._get(
                f"/rest/servicedeskapi/request/{issue_key}/comment",
                params={"start": start, "limit": 50},
            )
            batch = data.get("values", [])
            values.extend(batch)
            if data.get("isLastPage", True):
                return values
            start += len(batch)
            if not batch:
                return values


def parse_jira_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    # Jira examples: 2026-08-11T11:54:20.221+0800
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            pass
    return None


def parse_jsm_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            pass
    return None


def extract_issue(issue: dict) -> dict:
    fields = issue.get("fields", {})
    sla = fields.get("customfield_10051") or {}
    ongoing = sla.get("ongoingCycle") or {}

    assignee = fields.get("assignee") or {}
    reporter = fields.get("reporter") or {}
    priority = fields.get("priority") or {}
    status = fields.get("status") or {}

    return {
        "jira_id": issue.get("id"),
        "issue_key": issue.get("key"),
        "summary": fields.get("summary") or "",
        "status": status.get("name"),
        "assignee": assignee.get("displayName"),
        "reporter": reporter.get("displayName"),
        "priority": priority.get("name"),
        "created_at": parse_jira_dt(fields.get("created")),
        "sla_breached": ongoing.get("breached"),
        "sla_paused": ongoing.get("paused"),
        "sla_remaining_ms": (ongoing.get("remainingTime") or {}).get("millis"),
    }
