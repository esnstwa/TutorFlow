"""Calendar alternative. The lesson query changes only the scalar loader chain."""
from collections.abc import Sequence
from contextlib import closing
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import joinedload, selectinload

from app.models import Homework, HomeworkRecipient, Lesson, Student
from app.schedule.calendar import MOSCOW, CalendarLesson
from app.schedule.sqlalchemy_source import SQLAlchemyCalendarEventSource


class JoinedCalendarSource(SQLAlchemyCalendarEventSource):
    def lessons_for_teacher(
        self,
        teacher_id: int,
        *,
        date_from: date | None = None,
        date_to: date | None = None,
    ) -> Sequence[CalendarLesson]:
        statement = select(Lesson).options(
            joinedload(Lesson.student).joinedload(Student.user),
            selectinload(Lesson.materials),
            selectinload(Lesson.homeworks).selectinload(Homework.attachments),
            selectinload(Lesson.homeworks)
            .selectinload(Homework.recipients)
            .selectinload(HomeworkRecipient.student),
            selectinload(Lesson.homeworks)
            .selectinload(Homework.recipients)
            .selectinload(HomeworkRecipient.submissions),
            selectinload(Lesson.homeworks)
            .selectinload(Homework.recipients)
            .selectinload(HomeworkRecipient.reviews),
        ).where(Lesson.teacher_id == teacher_id)
        if date_from is not None:
            statement = statement.where(
                (Lesson.end_at > datetime.combine(date_from, time.min, tzinfo=MOSCOW))
                if self._include_overlapping_lessons
                else (Lesson.start_at >= datetime.combine(date_from, time.min, tzinfo=MOSCOW))
            )
        if date_to is not None:
            statement = statement.where(
                Lesson.start_at
                < datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=MOSCOW)
            )

        with (
            self._session.no_autoflush,
            closing(self._session.scalars(statement.order_by(Lesson.start_at))) as lessons,
        ):
            return [
                CalendarLesson(
                    teacher_id=item.teacher_id,
                    lesson_id=item.id,
                    start_at=item.start_at,
                    end_at=item.end_at,
                    status=item.status,
                    lesson=self._lesson_serializer(item),
                )
                for item in lessons
            ]
