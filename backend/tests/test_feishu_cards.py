from datetime import datetime, timezone

import pytest

from app.feishu_cards import COMMENT_PREVIEW_LIMIT, build_event_card
from app.models import Event, Issue


def event(kind, **kwargs):
    values = dict(
        id=1,
        monitor_name="NCP ALL PENDING",
        issue_key="NCP-42",
        event_type=kind,
        event_time=datetime(2026, 8, 12, 4, 30, tzinfo=timezone.utc),
        created_at=datetime(2026, 8, 12, 4, 30, tzinfo=timezone.utc),
    )
    values.update(kwargs)
    return Event(**values)


def issue():
    return Issue(
        monitor_name="NCP ALL PENDING",
        issue_key="NCP-42",
        summary="Core switch is unreachable",
    )


@pytest.mark.parametrize(
    ("kind", "color", "title"),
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
def test_card_header(kind, color, title):
    payload = build_event_card(event(kind), issue(), "https://jira.example.com/")
    assert payload["msg_type"] == "interactive"
    assert payload["card"]["header"]["template"] == color
    assert payload["card"]["header"]["title"]["content"] == title


def test_change_card_and_link():
    payload = build_event_card(
        event("STATUS", old_value="Waiting", new_value="In Progress", author="Alice"),
        issue(),
        "https://jira.example.com/",
    )
    rendered = str(payload)
    assert "Waiting" in rendered and "In Progress" in rendered and "Alice" in rendered
    assert "https://jira.example.com/browse/NCP-42" in rendered


def test_comment_is_labeled_and_truncated():
    body = "x" * (COMMENT_PREVIEW_LIMIT + 20)
    rendered = str(build_event_card(
        event("COMMENT", body=body, author="Customer", public=True),
        issue(),
        "https://jira.example.com",
    ))
    assert "公开回复" in rendered
    assert "x" * COMMENT_PREVIEW_LIMIT in rendered
    assert "x" * (COMMENT_PREVIEW_LIMIT + 1) not in rendered
    assert "…" in rendered


def test_missing_values_have_fallbacks():
    rendered = str(build_event_card(event("ASSIGNEE"), None, "https://jira.example.com"))
    assert "无标题" in rendered
    assert "未设置" in rendered

def test_untrusted_jira_text_is_rendered_as_plain_text():
    payload = build_event_card(event("COMMENT", body="<at id=all></at> [click](https://evil.example)", public=False), issue(), "https://jira.example.com")
    text_elements = [e for e in payload["card"]["elements"] if e["tag"] == "div"]
    assert text_elements
    assert all(
        field["text"]["tag"] == "plain_text"
        for element in text_elements
        for field in element["fields"]
    )

def test_card_uses_aligned_label_value_rows_without_markdown_markers():
    payload = build_event_card(
        event("COMMENT", body="test1", author="Edgar Li", public=False),
        issue(),
        "https://jira.example.com",
    )
    rows = [element for element in payload["card"]["elements"] if element["tag"] == "div"]
    assert rows[0]["fields"][0]["text"]["content"] == "工单"
    assert rows[0]["fields"][1]["text"]["content"] == "NCP-42"
    assert rows[3]["fields"][1]["text"]["content"] == "2026-08-12 12:30:00"
    assert "**" not in str(payload)
