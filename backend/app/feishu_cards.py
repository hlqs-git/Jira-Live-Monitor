from datetime import timedelta, timezone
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


def _value(value, fallback="未设置"):
    if value is None or str(value).strip() == "":
        return fallback
    return str(value).replace("\r", " ").replace("\n", " ")


def build_event_card(event: Event, issue: Issue | None, jira_site_url: str) -> dict[str, Any]:
    title, color = EVENT_PRESENTATION[event.event_type]
    summary = _value(issue.summary if issue else None, "无标题")
    fields = [
        ("工单", event.issue_key),
        ("标题", summary),
        ("监控队列", event.monitor_name),
        ("时间", event.event_time.astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")),
    ]
    if event.event_type in {"STATUS", "ASSIGNEE", "PRIORITY"}:
        fields += [("旧值", _value(event.old_value)), ("新值", _value(event.new_value)),
                   ("操作人", _value(event.author, "未知"))]
    elif event.event_type == "COMMENT":
        body = _value(event.body, "无内容")
        if len(body) > COMMENT_PREVIEW_LIMIT:
            body = body[:COMMENT_PREVIEW_LIMIT] + "…"
        fields += [("评论类型", "公开回复" if event.public is True else "内部评论"),
                   ("评论人", _value(event.author, "未知")), ("评论内容", body)]
    elif event.event_type == "NEW":
        fields.append(("队列状态", "进入队列"))
    elif event.event_type == "REMOVED":
        fields.append(("队列状态", "离开队列"))
    elif event.event_type == "SLA_BREACHED":
        fields.append(("SLA", "已超时，请及时处理"))

    field_elements = [
        {
            "tag": "div",
            "fields": [
                {
                    "is_short": True,
                    "text": {"tag": "plain_text", "content": name},
                },
                {
                    "is_short": True,
                    "text": {"tag": "plain_text", "content": value},
                },
            ],
        }
        for name, value in fields
    ]
    url = f"{jira_site_url.rstrip('/')}/browse/{quote(event.issue_key, safe='')}"
    return {
        "msg_type": "interactive",
        "card": {
            "header": {"template": color, "title": {"tag": "plain_text", "content": title}},
            "elements": [
                *field_elements,
                {"tag": "action", "actions": [{
                    "tag": "button", "type": "primary",
                    "text": {"tag": "plain_text", "content": "打开 Jira 工单"},
                    "url": url,
                }]},
            ],
        },
    }
