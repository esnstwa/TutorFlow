from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class StudentSummary(BaseModel):
    first_name: str
    name: str
    initials: str
    subject: str
    grade: str


class TeacherSummary(BaseModel):
    name: str


class LessonCard(BaseModel):
    id: int
    topic: str
    subject: str
    start_at: datetime
    end_at: datetime
    date_label: str
    time_label: str
    location: str
    teacher_name: str


class AssignmentCard(BaseModel):
    recipient_id: int
    title: str
    status: str
    status_label: str
    due_at: datetime | None
    due_label: str
    url: str


class NextAction(BaseModel):
    kind: Literal["assignment", "lesson", "idle"]
    title: str
    description: str
    label: str
    url: str


class Dashboard(BaseModel):
    ok: bool = True
    student: StudentSummary
    teacher: TeacherSummary
    counts: dict[str, int]
    total_assignments: int = 0
    active_assignments: int = 0
    upcoming_lessons: list[LessonCard] = Field(default_factory=list)
    assignments: list[AssignmentCard] = Field(default_factory=list)
    deadlines: list[AssignmentCard] = Field(default_factory=list)
    next_action: NextAction
