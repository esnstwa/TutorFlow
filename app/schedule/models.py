from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models import TimestampMixin, utc_now


class WeeklyScheduleTemplateSet(Base):
    __tablename__ = "weekly_schedule_template_sets"
    __table_args__ = (
        Index("ix_weekly_template_sets_teacher_week", "teacher_id", "source_week_start"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    source_week_start: Mapped[date] = mapped_column(Date, nullable=False)
    timezone_name: Mapped[str] = mapped_column(String(64), default="Europe/Moscow", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class CalendarPreference(TimestampMixin, Base):
    __tablename__ = "calendar_preferences"
    __table_args__ = (
        CheckConstraint(
            "display_start_minute >= 0 AND display_start_minute < display_end_minute AND display_end_minute <= 1440",
            name="ck_calendar_preferences_display_range",
        ),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    display_start_minute: Mapped[int] = mapped_column(SmallInteger, default=0, server_default=text("0"), nullable=False)
    display_end_minute: Mapped[int] = mapped_column(SmallInteger, default=1440, server_default=text("1440"), nullable=False)
    auto_repeat_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)
    active_template_set_id: Mapped[int | None] = mapped_column(
        ForeignKey("weekly_schedule_template_sets.id", ondelete="SET NULL", name="fk_calendar_preferences_template_set"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)


class WeeklyScheduleTemplate(Base):
    __tablename__ = "weekly_schedule_templates"
    __table_args__ = (
        CheckConstraint("weekday BETWEEN 1 AND 7", name="ck_weekly_schedule_templates_weekday"),
        CheckConstraint("start_minute BETWEEN 0 AND 1439", name="ck_weekly_schedule_templates_start_minute"),
        CheckConstraint("duration_minutes BETWEEN 1 AND 1440", name="ck_weekly_schedule_templates_duration"),
        UniqueConstraint("template_set_id", "source_lesson_id", name="uq_weekly_schedule_templates_source"),
        Index("ix_weekly_schedule_templates_weekday", "template_set_id", "weekday"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    template_set_id: Mapped[int] = mapped_column(ForeignKey("weekly_schedule_template_sets.id", ondelete="CASCADE"), nullable=False)
    source_lesson_id: Mapped[int | None] = mapped_column(ForeignKey("lessons.id", ondelete="SET NULL"))
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), nullable=False)
    weekday: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    start_minute: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    duration_minutes: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    subject: Mapped[str] = mapped_column(String(120), nullable=False)
    topic: Mapped[str] = mapped_column(String(200), nullable=False)
    location: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    meeting_url: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class WeeklyScheduleOccurrence(Base):
    __tablename__ = "weekly_schedule_occurrences"
    __table_args__ = (
        CheckConstraint(
            "state IN ('created', 'skipped_conflict', 'skipped_student_unavailable', 'deleted')",
            name="ck_weekly_schedule_occurrences_state",
        ),
        UniqueConstraint("template_id", "occurrence_date", name="uq_weekly_schedule_occurrences_template_date"),
        Index("ix_weekly_schedule_occurrences_date", "occurrence_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("weekly_schedule_templates.id", ondelete="CASCADE"), nullable=False)
    occurrence_date: Mapped[date] = mapped_column(Date, nullable=False)
    lesson_id: Mapped[int | None] = mapped_column(ForeignKey("lessons.id", ondelete="SET NULL"), unique=True)
    state: Mapped[str] = mapped_column(String(40), default="created", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
