import json
import keyword
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_TESTS = 20
MAX_TEST_BYTES = 16_384
MAX_SOURCE_BYTES = 65_536
RUNTIME_VERSION = "python3.12-gvisor-v1"


def check_text(value: str, limit: int) -> str:
    try:
        valid = len(value.encode("utf-8")) <= limit and "\0" not in value
    except UnicodeEncodeError:
        valid = False
    if not valid:
        raise ValueError(f"Допустим текст UTF-8 без NUL, до {limit} байт")
    return value


class TestCaseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stdin: str = Field(max_length=MAX_TEST_BYTES)
    expected: str = Field(max_length=MAX_TEST_BYTES)
    public: bool = Field(strict=True)
    number: int = Field(strict=True, ge=1, le=MAX_TESTS)

    @field_validator("stdin", "expected")
    @classmethod
    def validate_text(cls, value: str) -> str:
        return check_text(value, MAX_TEST_BYTES)


class TestSuiteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: Literal["python3.12"] = "python3.12"
    function_name: str | None = Field(default=None, max_length=64)
    input_format: str = Field(default="", max_length=4000)
    output_format: str = Field(default="", max_length=4000)
    constraints: str = Field(default="", max_length=4000)
    tests: list[TestCaseInput] = Field(min_length=1, max_length=MAX_TESTS)

    @field_validator("function_name")
    @classmethod
    def validate_function(cls, value: str | None) -> str | None:
        if value is None:
            return None
        name = value.strip()
        if not name or not name.isidentifier() or keyword.iskeyword(name) or name == "__debug__":
            raise ValueError("Укажите имя функции Python без скобок, например delivery_stats")
        return name

    @field_validator("input_format", "output_format", "constraints")
    @classmethod
    def validate_text(cls, value: str) -> str:
        return check_text(value, 16_000)

    @model_validator(mode="after")
    def unique_numbers(self):
        if len({test.number for test in self.tests}) != len(self.tests):
            raise ValueError("Номера тестов должны быть уникальными")
        if self.function_name:
            for test in self.tests:
                try:
                    json.loads(test.stdin, parse_constant=reject_constant)
                except (ValueError, RecursionError):
                    raise ValueError(f"Тест {test.number}: укажите один аргумент в формате JSON") from None
        return self


def reject_constant(value: str):
    raise ValueError(value)


class AttemptInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(strict=True, ge=1)
    mode: Literal["examples", "full"]
    source: str = Field(min_length=1, max_length=MAX_SOURCE_BYTES)

    @field_validator("source")
    @classmethod
    def validate_source(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Введите код или загрузите файл .py")
        return check_text(value, MAX_SOURCE_BYTES)
