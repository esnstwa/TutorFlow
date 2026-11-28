"""Student-safe read projections, not a second homework/schedule domain."""
from datetime import datetime, timezone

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


def dashboard_data(db: Session, student: Student) -> Dashboard:
    teacher_name = f"{student.teacher.first_name} {student.teacher.last_name}".strip()
    counts = {key: 0 for key in (*RECIPIENT_LABELS, "OVERDUE")}
    assignments = []
    # Reuse canonical student-scoped reads and status rules, not teacher serializers.
    for item in student_recipients(db, student.id):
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
    lessons = []
    statement = select(Lesson).where(
        Lesson.student_id == student.id, Lesson.teacher_id == student.teacher_id,
        Lesson.status == "scheduled",
    ).order_by(Lesson.start_at, Lesson.id)
    for item in db.scalars(statement):
        start, end = localize(item.start_at), localize(item.end_at)
        if end <= now:
            continue
        lessons.append(LessonCard(
            id=item.id, topic=item.topic, subject=item.subject,
            start_at=start, end_at=end, date_label=start.strftime("%d.%m.%Y"),
            time_label=f"{start:%H:%M}–{end:%H:%M}",
            location=item.location or "Место пока не указано", teacher_name=teacher_name,
        ))
        if len(lessons) == 3:
            break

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
    return Dashboard(
        student=StudentSummary.model_validate(student_brief(student)),
        teacher=TeacherSummary(name=teacher_name), counts=counts,
        total_assignments=len(assignments), active_assignments=sum(counts[key] for key in ACTIONABLE),
        upcoming_lessons=lessons, assignments=assignments[:5], deadlines=deadlines[:5], next_action=action,
    )
