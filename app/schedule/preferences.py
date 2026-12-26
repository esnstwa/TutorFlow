from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator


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


class WeeklyRepeatPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool
    source_week_start: date | None = None
    replace_source: StrictBool = False


class WeeklyScheduleCopy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_week_start: date
    weeks: StrictInt = Field(ge=1, le=52)
