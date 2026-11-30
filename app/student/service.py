"""Student-safe read projections, not a second homework/schedule domain."""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.homework.service import MOSCOW, RECIPIENT_LABELS, local_aware, recipient_status, student_brief, student_recipients
from app.models import Lesson, Student
from app.schedule.calendar import localize
from app.student.schemas import AssignmentCard, Dashboard, LessonCard, NextAction, StudentSummary, TeacherSummary

ACTIONABLE = {"ASSIGNED", "OVERDUE", "REVISION_REQUIRED"}
PRIORITY = {"REVISION_REQUIRED": 0, "OVERDUE": 1, "ASSIGNED": 2, "SUBMITTED": 3, "COMPLETED": 4}


def assignment_order(item: AssignmentCard):
    return (PRIORITY[item.status], item.due_at or datetime.max.replace(tzinfo=timezone.utc), item.recipient_id)


WEEKDAYS = ('понедельник', 'вторник', 'среда', 'четверг', 'пятница', 'суббота', 'воскресенье')
WEEKDAYS_SHORT = ('пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс')
MONTHS = ('января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря')
MONTHS_SHORT = ('янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек')


def long_date(day: date) -> str:
    return f'{day.day} {MONTHS[day.month - 1]}'


def dashboard_data(db: Session, student: Student, *, page_context: dict | None = None) -> Dashboard:
    teacher_name = f"{student.teacher.first_name} {student.teacher.last_name}".strip()
    counts = {key: 0 for key in (*RECIPIENT_LABELS, "OVERDUE")}
    assignments = []
    # Reuse canonical student-scoped reads and status rules, not teacher serializers.
    recipients = student_recipients(db, student.id)
    for item in recipients:
        status, label = recipient_status(item)
        counts[status] += 1
        due = local_aware(item.homework.due_at)
        if due is not None:
            due = due.astimezone(MOSCOW)
        assignments.append(AssignmentCard(
            recipient_id=item.id, title=item.homework.title,
            status=status, status_label=label, due_at=due,
            due_label=due.strftime("%d.%m.%Y, %H:%M") if due else "Без срока",
            url=f"/student/homework/{item.id}",
        ))
    assignments.sort(key=assignment_order)
    deadlines = sorted(
        (item for item in assignments if item.status in ACTIONABLE and item.due_at is not None),
        key=lambda item: (item.due_at, item.recipient_id),
    )
    now = datetime.now(timezone.utc)
    today = now.astimezone(MOSCOW).date()
    week_end = today + timedelta(days=6)
    lessons = []
    statement = select(Lesson).where(
        Lesson.student_id == student.id, Lesson.teacher_id == student.teacher_id,
        Lesson.status == "scheduled",
    ).order_by(Lesson.start_at, Lesson.id)
    for item in db.scalars(statement):
        start, end = localize(item.start_at), localize(item.end_at)
        if end <= now:
            continue
        if len(lessons) >= 3 and (page_context is None or start.astimezone(MOSCOW).date() > week_end):
            break
        lessons.append(LessonCard(
            id=item.id, topic=item.topic, subject=item.subject,
            start_at=start, end_at=end, date_label=start.strftime("%d.%m.%Y"),
            time_label=f"{start:%H:%M}–{end:%H:%M}",
            location=item.location or "Место пока не указано", teacher_name=teacher_name,
        ))


    action = NextAction(
        kind="idle", title="Всё под контролем",
        description="Новые задания появятся здесь, когда преподаватель их назначит.",
        label="Мои задания", url="/student/homework",
    )
    active = next((item for item in assignments if item.status in ACTIONABLE), None)
    if active:
        titles = {"REVISION_REQUIRED": "Вернуться к работе", "OVERDUE": "Закрыть просроченное задание", "ASSIGNED": "Продолжить обучение"}
        action = NextAction(kind="assignment", title=titles[active.status], description=active.title, label="Открыть задание", url=active.url)
    elif lessons:
        action = NextAction(kind="lesson", title="Подготовиться к занятию", description=lessons[0].topic, label="Посмотреть занятие", url="/student#student-next-lesson")
    elif counts["SUBMITTED"]:
        action = NextAction(kind="idle", title="Работы на проверке", description="Ответы отправлены. Результат проверки появится в заданиях.", label="Проверить задания", url="/student/homework")
    if page_context is not None:
        week = {today + timedelta(days=offset): [] for offset in range(7)}
        for lesson in lessons:
            day = lesson.start_at.astimezone(MOSCOW).date()
            # A lesson still in progress can have started before midnight.
            if max(day, today) in week:
                week[max(day, today)].append(lesson)
        attention = [item for item in assignments if item.status in ACTIONABLE]
        closed = [item for item in assignments if item.status not in ACTIONABLE]
        attention_limit = max(3, 5 - len(closed))
        closed_limit = 5 - min(attention_limit, len(attention))
        homework_meta = {}
        for recipient in recipients:
            homework = recipient.homework
            teacher = homework.teacher
            homework_meta[recipient.id] = (
                homework.lesson.subject if homework.lesson else None,
                f'{teacher.first_name} {teacher.last_name}'.strip(),
            )
        page_context.update(
            today=today, today_caption=f'{WEEKDAYS[today.weekday()].capitalize()}, {long_date(today)}',
            week_caption=f'{long_date(today)} — {long_date(week_end)}', week=week,
            weekdays=WEEKDAYS_SHORT, months=MONTHS_SHORT, lessons=lessons,
            task_groups=(('Требуют внимания', len(attention), attention[:attention_limit]),
                         ('На проверке и завершённые', len(closed), closed[:closed_limit])),
            homework_meta=homework_meta,
        )
    return Dashboard(
        student=StudentSummary.model_validate(student_brief(student)),
        teacher=TeacherSummary(name=teacher_name), counts=counts,
        total_assignments=len(assignments), active_assignments=sum(counts[key] for key in ACTIONABLE),
        upcoming_lessons=lessons[:3], assignments=assignments[:5], deadlines=deadlines[:5], next_action=action,
    )
