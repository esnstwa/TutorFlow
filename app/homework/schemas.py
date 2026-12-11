from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.programming.schemas import TestSuiteInput


class HomeworkCreate(BaseModel):
    kind: Literal["regular", "programming"] = "regular"
    programming: TestSuiteInput | None = None
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=20_000)
    recipient_ids: list[int] = Field(min_length=1)
    attachment_ids: list[int] = Field(default_factory=list)
    due_at: datetime | None = None
    lesson_id: int | None = None

    @field_validator("title", "description", mode="before")
    @classmethod
    def strip_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("recipient_ids", "attachment_ids")
    @classmethod
    def unique_ids(cls, values: list[int]) -> list[int]:
        return list(dict.fromkeys(values))

    @model_validator(mode="after")
    def content_is_required(self) -> "HomeworkCreate":
        if self.kind == "programming" and (not self.description or self.programming is None):
            raise ValueError("Добавьте условие и хотя бы один тест")
        if self.kind == "regular" and self.programming is not None:
            raise ValueError("Тесты доступны для задач по программированию")
        if not self.description and not self.attachment_ids:
            raise ValueError("Добавьте описание или хотя бы один файл")
        return self


class HomeworkSubmissionCreate(BaseModel):
    comment: str = Field(default="", max_length=20_000)
    attachment_ids: list[int] = Field(default_factory=list)

    @field_validator("comment", mode="before")
    @classmethod
    def strip_comment(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("attachment_ids")
    @classmethod
    def unique_ids(cls, values: list[int]) -> list[int]:
        return list(dict.fromkeys(values))

    @model_validator(mode="after")
    def content_is_required(self) -> "HomeworkSubmissionCreate":
        if not self.comment and not self.attachment_ids:
            raise ValueError("Добавьте комментарий или хотя бы один файл")
        return self


class HomeworkReviewCreate(BaseModel):
    action: Literal["REVISION_REQUIRED", "COMPLETED"]
    programming_attempt_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    teacher_comment: str = Field(default="", max_length=20_000)

    @field_validator("teacher_comment", mode="before")
    @classmethod
    def strip_comment(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value
