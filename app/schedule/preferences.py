from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator
from sqlalchemy.orm import Session

from app.models import User
from app.schedule.models import CalendarPreference


class CalendarPreferencesPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_start_minute: StrictInt | None = Field(default=None, ge=0, le=1380)
    display_end_minute: StrictInt | None = Field(default=None, ge=60, le=1440)

    @model_validator(mode="after")
    def validate_patch(self) -> CalendarPreferencesPatch:
        if not self.model_fields_set:
            raise ValueError("Укажи настройки для сохранения")
        if any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("Время отображения не может быть пустым")
        if any(
            getattr(self, field) is not None and getattr(self, field) % 60
            for field in ("display_start_minute", "display_end_minute")
        ):
            raise ValueError("Границы отображаемого дня должны быть кратны часу")
        if self.display_start_minute is not None and self.display_end_minute is not None:
            if self.display_end_minute <= self.display_start_minute:
                raise ValueError("Конец отображаемого дня должен быть позже начала")
        return self



def calendar_preferences(db: Session, teacher_id: int) -> dict[str, int]:
    item = db.get(CalendarPreference, teacher_id)
    return {
        "display_start_minute": item.display_start_minute if item else 9 * 60,
        "display_end_minute": item.display_end_minute if item else 21 * 60,
    }


def save_display_range(db: Session, teacher_id: int, *, display_start_minute: int | None,
                       display_end_minute: int | None) -> dict[str, int]:
    # Serialize the first insert and concurrent edits of opposite boundaries.
    db.get(User, teacher_id, with_for_update=True)
    values = calendar_preferences(db, teacher_id)
    if display_start_minute is not None:
        values["display_start_minute"] = display_start_minute
    if display_end_minute is not None:
        values["display_end_minute"] = display_end_minute
    if values["display_start_minute"] >= values["display_end_minute"]:
        raise ValueError("Конец дня должен быть позже начала")
    db.merge(CalendarPreference(user_id=teacher_id, **values))
    return values
