from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Lesson, Student
from app.schedule.calendar import MOSCOW, localize
from app.schedule.models import (
    CalendarPreference,
    WeeklyScheduleOccurrence,
    WeeklyScheduleTemplate,
    WeeklyScheduleTemplateSet,
)

DEFAULT_TIMEZONE = "Europe/Moscow"
DEFAULT_DISPLAY_START = 540
DEFAULT_DISPLAY_END = 1260


class TemplateSourceConflict(ValueError):
    def __init__(self, current_source_week: date) -> None:
        super().__init__("Для автоповторения уже выбран другой шаблон недели")
        self.current_source_week = current_source_week


class EmptySourceWeek(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ReconciliationResult:
    created: int = 0
    skipped: int = 0
    skipped_past: int = 0
    failures: int = 0

    @property
    def changed(self) -> bool:
        return bool(self.created or self.skipped)


def _monday(value: date) -> date:
    return value - timedelta(days=value.weekday())


def _preference(db: Session, teacher_id: int, *, lock: bool = False) -> CalendarPreference | None:
    statement = select(CalendarPreference).where(CalendarPreference.user_id == teacher_id)
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    return db.scalar(statement)


def _ensure_preference(db: Session, teacher_id: int, *, lock: bool = False) -> CalendarPreference:
    item = _preference(db, teacher_id, lock=lock)
    if item is None:
        try:
            with db.begin_nested():
                db.add(CalendarPreference(
                    user_id=teacher_id,
                    display_start_minute=DEFAULT_DISPLAY_START,
                    display_end_minute=DEFAULT_DISPLAY_END,
                ))
                db.flush()
        except IntegrityError:
            item = _preference(db, teacher_id, lock=lock)
            if item is None:
                raise
        else:
            item = _preference(db, teacher_id, lock=lock)
            if item is None:
                raise RuntimeError("Не удалось создать настройки календаря")
    return item


def lock_schedule_writes(db: Session, teacher_id: int) -> CalendarPreference:
    """Serialize schedule slot checks and writes for one teacher."""
    return _ensure_preference(db, teacher_id, lock=True)


def calendar_preferences(db: Session, teacher_id: int) -> dict[str, Any]:
    item = _preference(db, teacher_id)
    template_set = db.get(WeeklyScheduleTemplateSet, item.active_template_set_id) if item and item.active_template_set_id else None
    if template_set and template_set.teacher_id != teacher_id:
        template_set = None
    return {
        "display_start_minute": item.display_start_minute if item else DEFAULT_DISPLAY_START,
        "display_end_minute": item.display_end_minute if item else DEFAULT_DISPLAY_END,
        "auto_repeat_enabled": bool(item.auto_repeat_enabled) if item else False,
        "source_week_start": template_set.source_week_start.isoformat() if template_set else None,
        "timezone": template_set.timezone_name if template_set else DEFAULT_TIMEZONE,
    }


def save_display_range(
    db: Session,
    teacher_id: int,
    *,
    display_start_minute: int | None = None,
    display_end_minute: int | None = None,
) -> dict[str, Any]:
    item = _ensure_preference(db, teacher_id, lock=True)
    start = item.display_start_minute if display_start_minute is None else display_start_minute
    end = item.display_end_minute if display_end_minute is None else display_end_minute
    if isinstance(start, bool) or isinstance(end, bool) or not (0 <= start < end <= 1440):
        raise ValueError("Конец отображаемого дня должен быть позже начала")
    if start % 60 or end % 60:
        raise ValueError("Границы отображаемого дня должны быть кратны часу")
    item.display_start_minute = start
    item.display_end_minute = end
    db.flush()
    return calendar_preferences(db, teacher_id)


def _template_signature(template: WeeklyScheduleTemplate) -> tuple[Any, ...]:
    return (
        template.source_lesson_id,
        template.student_id,
        template.weekday,
        template.start_minute,
        template.duration_minutes,
        template.subject,
        template.topic,
        template.location or "",
        template.meeting_url,
    )


def _capture_template_set(
    db: Session,
    teacher_id: int,
    source_week_start: date,
    *,
    include_generated: bool = False,
    reuse_matching: bool = False,
) -> WeeklyScheduleTemplateSet:
    lower = datetime.combine(source_week_start, time.min, tzinfo=MOSCOW)
    upper = lower + timedelta(days=7)
    generated_lesson = select(WeeklyScheduleOccurrence.id).where(
        WeeklyScheduleOccurrence.lesson_id == Lesson.id
    ).exists()
    statement = (
        select(Lesson)
        .join(Student, Student.id == Lesson.student_id)
        .where(
            Lesson.teacher_id == teacher_id,
            Lesson.status == "scheduled",
            Lesson.start_at >= lower,
            Lesson.start_at < upper,
            Student.teacher_id == teacher_id,
            Student.archived_at.is_(None),
        )
        .order_by(Lesson.start_at, Lesson.id)
    )
    if not include_generated:
        statement = statement.where(~generated_lesson)
    lessons = db.scalars(statement).all()

    specs: list[tuple[int, int, int, int, int, str, str, str, str | None]] = []
    for lesson in lessons:
        start = localize(lesson.start_at)
        end = localize(lesson.end_at)
        duration = round((end.astimezone(timezone.utc) - start.astimezone(timezone.utc)).total_seconds() / 60)
        if duration < 1 or duration > 1440:
            continue
        specs.append((
            lesson.id,
            lesson.student_id,
            start.isoweekday(),
            start.hour * 60 + start.minute,
            duration,
            lesson.subject,
            lesson.topic,
            lesson.location or "",
            lesson.meeting_url,
        ))

    if not specs:
        raise EmptySourceWeek("В выбранной неделе нет запланированных занятий для копирования")
    specs.sort(key=lambda spec: (spec[2], spec[3], spec[0]))

    if reuse_matching:
        candidates = db.scalars(
            select(WeeklyScheduleTemplateSet)
            .where(
                WeeklyScheduleTemplateSet.teacher_id == teacher_id,
                WeeklyScheduleTemplateSet.source_week_start == source_week_start,
                WeeklyScheduleTemplateSet.timezone_name == DEFAULT_TIMEZONE,
            )
            .order_by(WeeklyScheduleTemplateSet.id.desc())
        ).all()
        expected_signature = tuple(specs)
        for candidate in candidates:
            existing_templates = db.scalars(
                select(WeeklyScheduleTemplate)
                .where(WeeklyScheduleTemplate.template_set_id == candidate.id)
            ).all()
            existing_signature = tuple(
                _template_signature(template)
                for template in sorted(
                    existing_templates,
                    key=lambda template: (
                        template.weekday,
                        template.start_minute,
                        template.source_lesson_id or 0,
                    ),
                )
            )
            if existing_signature == expected_signature:
                return candidate

    template_set = WeeklyScheduleTemplateSet(
        teacher_id=teacher_id,
        source_week_start=source_week_start,
        timezone_name=DEFAULT_TIMEZONE,
    )
    db.add(template_set)
    db.flush()

    templates = [
        WeeklyScheduleTemplate(
            template_set_id=template_set.id,
            source_lesson_id=source_lesson_id,
            student_id=student_id,
            weekday=weekday,
            start_minute=start_minute,
            duration_minutes=duration,
            subject=subject,
            topic=topic,
            location=location,
            meeting_url=meeting_url,
        )
        for (
            source_lesson_id,
            student_id,
            weekday,
            start_minute,
            duration,
            subject,
            topic,
            location,
            meeting_url,
        ) in specs
    ]
    db.add_all(templates)
    db.flush()
    return template_set


def set_weekly_repeat(
    db: Session,
    teacher_id: int,
    *,
    enabled: bool,
    source_week_start: date | None = None,
    replace_source: bool = False,
) -> dict[str, Any]:
    item = _ensure_preference(db, teacher_id, lock=True)
    if not enabled:
        item.auto_repeat_enabled = False
        db.flush()
        return calendar_preferences(db, teacher_id)
    if source_week_start is None:
        raise ValueError("Выбери неделю-источник расписания")

    selected_week = _monday(source_week_start)
    active_set = db.get(WeeklyScheduleTemplateSet, item.active_template_set_id) if item.active_template_set_id else None
    if active_set and active_set.teacher_id != teacher_id:
        raise ValueError("Шаблон расписания не принадлежит этому преподавателю")
    if active_set and active_set.source_week_start != selected_week and not replace_source:
        raise TemplateSourceConflict(active_set.source_week_start)
    if active_set and active_set.source_week_start == selected_week and not replace_source:
        item.auto_repeat_enabled = True
        db.flush()
        return calendar_preferences(db, teacher_id)

    new_set = _capture_template_set(
        db, teacher_id, selected_week, include_generated=True, reuse_matching=True
    )
    item.active_template_set_id = new_set.id
    item.auto_repeat_enabled = True
    db.flush()
    return calendar_preferences(db, teacher_id)


def _local_start(day: date, minute: int, zone: ZoneInfo) -> datetime:
    naive = datetime.combine(day, time(hour=minute // 60, minute=minute % 60))
    candidate = naive.replace(tzinfo=zone, fold=0)
    round_trip = candidate.astimezone(timezone.utc).astimezone(zone)
    if round_trip.replace(tzinfo=None) != naive:
        return round_trip
    return candidate


def _materialize_template_range(
    db: Session,
    teacher_id: int,
    template_set: WeeklyScheduleTemplateSet,
    *,
    first_day: date,
    horizon_end: date,
    current_utc: datetime,
    zone: ZoneInfo,
) -> ReconciliationResult:
    templates = db.scalars(
        select(WeeklyScheduleTemplate)
        .where(WeeklyScheduleTemplate.template_set_id == template_set.id)
        .order_by(WeeklyScheduleTemplate.weekday, WeeklyScheduleTemplate.start_minute, WeeklyScheduleTemplate.id)
    ).all()
    created = 0
    skipped = 0
    skipped_past = 0

    for template in templates:
        day = first_day + timedelta(days=(template.weekday - first_day.isoweekday()) % 7)
        while day <= horizon_end:
            existing = db.scalar(
                select(WeeklyScheduleOccurrence).where(
                    WeeklyScheduleOccurrence.template_id == template.id,
                    WeeklyScheduleOccurrence.occurrence_date == day,
                )
            )
            if existing is not None and existing.state in {"created", "deleted"}:
                day += timedelta(days=7)
                continue

            start_at = _local_start(day, template.start_minute, zone)
            if start_at.astimezone(timezone.utc) < current_utc:
                skipped_past += 1
                day += timedelta(days=7)
                continue

            student = db.get(Student, template.student_id)
            if student is None or student.teacher_id != teacher_id or student.archived_at is not None:
                if existing is None:
                    db.add(WeeklyScheduleOccurrence(
                        template_id=template.id,
                        occurrence_date=day,
                        state="skipped_student_unavailable",
                    ))
                    db.flush()
                    skipped += 1
                elif existing.state != "skipped_student_unavailable":
                    existing.state = "skipped_student_unavailable"
                    existing.lesson_id = None
                    db.flush()
                    skipped += 1
                day += timedelta(days=7)
                continue

            start_utc = start_at.astimezone(timezone.utc)
            end_at = (start_utc + timedelta(minutes=template.duration_minutes)).astimezone(zone)
            conflict_id = db.scalar(
                select(Lesson.id)
                .where(
                    Lesson.teacher_id == teacher_id,
                    Lesson.status != "cancelled",
                    Lesson.start_at < end_at,
                    Lesson.end_at > start_at,
                )
                .limit(1)
            )
            if conflict_id is not None:
                if existing is None:
                    db.add(WeeklyScheduleOccurrence(
                        template_id=template.id,
                        occurrence_date=day,
                        state="skipped_conflict",
                    ))
                    db.flush()
                    skipped += 1
                elif existing.state != "skipped_conflict":
                    existing.state = "skipped_conflict"
                    existing.lesson_id = None
                    db.flush()
                    skipped += 1
                day += timedelta(days=7)
                continue

            lesson = Lesson(
                teacher_id=teacher_id,
                student_id=template.student_id,
                subject=template.subject,
                topic=template.topic,
                start_at=start_at,
                end_at=end_at,
                location=template.location,
                meeting_url=template.meeting_url,
                teacher_note="",
                status="scheduled",
            )
            db.add(lesson)
            db.flush()
            if existing is None:
                db.add(WeeklyScheduleOccurrence(
                    template_id=template.id,
                    occurrence_date=day,
                    lesson_id=lesson.id,
                    state="created",
                ))
            else:
                existing.lesson_id = lesson.id
                existing.state = "created"
            db.flush()
            created += 1
            day += timedelta(days=7)

    return ReconciliationResult(created=created, skipped=skipped, skipped_past=skipped_past)


def _template_zone(template_set: WeeklyScheduleTemplateSet) -> ZoneInfo:
    try:
        return ZoneInfo(template_set.timezone_name)
    except ZoneInfoNotFoundError as error:
        raise ValueError("Неизвестный часовой пояс шаблона расписания") from error


def _current_utc(now: datetime | None, zone: ZoneInfo) -> datetime:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=zone)
    return current.astimezone(timezone.utc)


def copy_schedule_to_future_weeks(
    db: Session,
    teacher_id: int,
    *,
    source_week_start: date,
    weeks: int,
    now: datetime | None = None,
) -> ReconciliationResult:
    if isinstance(weeks, bool) or not isinstance(weeks, int) or not 1 <= weeks <= 52:
        raise ValueError("Количество недель должно быть от 1 до 52")

    selected_week = _monday(source_week_start)
    lock_schedule_writes(db, teacher_id)
    template_set = _capture_template_set(
        db,
        teacher_id,
        selected_week,
        include_generated=True,
        reuse_matching=True,
    )
    zone = _template_zone(template_set)
    first_day = selected_week + timedelta(days=7)
    horizon_end = selected_week + timedelta(days=weeks * 7 + 6)
    return _materialize_template_range(
        db,
        teacher_id,
        template_set,
        first_day=first_day,
        horizon_end=horizon_end,
        current_utc=_current_utc(now, zone),
        zone=zone,
    )


def reconcile_weekly_repeats(
    db: Session,
    teacher_id: int,
    *,
    now: datetime | None = None,
) -> ReconciliationResult:
    item = _preference(db, teacher_id)
    if item is None or not item.auto_repeat_enabled or item.active_template_set_id is None:
        return ReconciliationResult()

    item = _preference(db, teacher_id, lock=True)
    if item is None or not item.auto_repeat_enabled or item.active_template_set_id is None:
        return ReconciliationResult()

    template_set = db.get(WeeklyScheduleTemplateSet, item.active_template_set_id)
    if template_set is None or template_set.teacher_id != teacher_id:
        return ReconciliationResult()
    zone = _template_zone(template_set)

    current_utc = _current_utc(now, zone)
    today = current_utc.astimezone(zone).date()
    first_day = max(today, template_set.source_week_start + timedelta(days=7))
    horizon_end = max(_monday(today) + timedelta(days=13), template_set.source_week_start + timedelta(days=13))
    if first_day > horizon_end:
        return ReconciliationResult()

    return _materialize_template_range(
        db,
        teacher_id,
        template_set,
        first_day=first_day,
        horizon_end=horizon_end,
        current_utc=current_utc,
        zone=zone,
    )


def mark_occurrence_deleted(db: Session, teacher_id: int, lesson_id: int) -> bool:
    occurrence = db.scalar(
        select(WeeklyScheduleOccurrence)
        .join(WeeklyScheduleTemplate, WeeklyScheduleTemplate.id == WeeklyScheduleOccurrence.template_id)
        .join(WeeklyScheduleTemplateSet, WeeklyScheduleTemplateSet.id == WeeklyScheduleTemplate.template_set_id)
        .where(
            WeeklyScheduleOccurrence.lesson_id == lesson_id,
            WeeklyScheduleTemplateSet.teacher_id == teacher_id,
        )
    )
    if occurrence is None:
        return False
    occurrence.state = "deleted"
    db.flush()
    return True


def reconcile_all_enabled_schedules(session_factory: Any, *, now: datetime | None = None) -> ReconciliationResult:
    """Materialize upcoming occurrences for every teacher with repeats enabled."""
    with session_factory() as db:
        teacher_ids = list(
            db.scalars(
                select(CalendarPreference.user_id)
                .where(CalendarPreference.auto_repeat_enabled.is_(True))
                .order_by(CalendarPreference.user_id)
            )
        )

    created = 0
    skipped = 0
    failures = 0
    for teacher_id in teacher_ids:
        try:
            with session_factory() as db:
                result = reconcile_weekly_repeats(db, teacher_id, now=now)
                if result.changed:
                    db.commit()
                created += result.created
                skipped += result.skipped
        except Exception:
            failures += 1

    return ReconciliationResult(created=created, skipped=skipped, failures=failures)
