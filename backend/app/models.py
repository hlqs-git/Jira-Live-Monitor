from datetime import datetime
from sqlalchemy import String, Text, DateTime, Boolean, Integer, BigInteger, UniqueConstraint, Index
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class MonitorState(Base):
    __tablename__ = "monitor_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    monitor_name: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    initialized: Mapped[bool] = mapped_column(Boolean, default=False)
    last_poll_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class Issue(Base):
    __tablename__ = "issues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    monitor_name: Mapped[str] = mapped_column(String(200), index=True)
    issue_key: Mapped[str] = mapped_column(String(64), index=True)
    jira_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    summary: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str | None] = mapped_column(String(200), nullable=True)
    assignee: Mapped[str | None] = mapped_column(String(300), nullable=True)
    reporter: Mapped[str | None] = mapped_column(String(300), nullable=True)
    priority: Mapped[str | None] = mapped_column(String(100), nullable=True)

    created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    in_queue: Mapped[bool] = mapped_column(Boolean, default=True, index=True)

    sla_breached: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    sla_paused: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    sla_remaining_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    __table_args__ = (
        UniqueConstraint("monitor_name", "issue_key", name="uq_monitor_issue"),
    )


class ChangeSeen(Base):
    __tablename__ = "change_seen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    monitor_name: Mapped[str] = mapped_column(String(200), index=True)
    issue_key: Mapped[str] = mapped_column(String(64), index=True)
    change_id: Mapped[str] = mapped_column(String(64), index=True)

    __table_args__ = (
        UniqueConstraint("monitor_name", "issue_key", "change_id", name="uq_change_seen"),
    )


class CommentSeen(Base):
    __tablename__ = "comment_seen"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    monitor_name: Mapped[str] = mapped_column(String(200), index=True)
    issue_key: Mapped[str] = mapped_column(String(64), index=True)
    comment_id: Mapped[str] = mapped_column(String(64), index=True)

    __table_args__ = (
        UniqueConstraint("monitor_name", "issue_key", "comment_id", name="uq_comment_seen"),
    )


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    monitor_name: Mapped[str] = mapped_column(String(200), index=True)
    issue_key: Mapped[str] = mapped_column(String(64), index=True)

    event_type: Mapped[str] = mapped_column(String(64), index=True)
    field: Mapped[str | None] = mapped_column(String(128), nullable=True)
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)

    author: Mapped[str | None] = mapped_column(String(300), nullable=True)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    public: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    event_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)

    __table_args__ = (
        Index("ix_events_monitor_time", "monitor_name", "event_time"),
    )
