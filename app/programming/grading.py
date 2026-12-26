import json
import logging
from typing import Literal, Protocol
from urllib.request import ProxyHandler, Request, build_opener

from pydantic import BaseModel, Field

from app.programming.models import TestCase

logger = logging.getLogger(__name__)

RunnerStatus = Literal[
    "accepted", "syntax_error", "runtime_error", "time_limit_exceeded",
    "memory_limit_exceeded", "output_limit_exceeded", "system_error",
]


class RunResult(BaseModel):
    status: RunnerStatus
    stdout: str = Field(default="", max_length=65_536)
    invalid_utf8: bool = False
    stdout_bytes: int = Field(default=0, ge=0, le=65_536)
    elapsed_ms: int | None = Field(default=None, ge=0)
    exit_code: int | None = None
    image_id: str | None = Field(default=None, max_length=80)


class Runner(Protocol):
    def run(self, source: str, stdin: str) -> RunResult: ...


class RunnerUnavailable(Exception):
    pass


class HttpRunner:
    def __init__(self, base_url: str):
        self.url = base_url.rstrip("/") + "/execute"
        self.opener = build_opener(ProxyHandler({}))

    def run(self, source: str, stdin: str) -> RunResult:
        request = Request(
            self.url, data=json.dumps({"source": source, "stdin": stdin}).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with self.opener.open(request, timeout=16) as response:
                return RunResult.model_validate_json(response.read(400_000))
        except OSError:
            logger.warning("runner_failure stage=runner_transport")
            raise RunnerUnavailable from None
        except ValueError:
            logger.warning("runner_failure stage=runner_response_invalid")
            raise RunnerUnavailable from None


def normalize_output(value: str) -> str:
    lines = value.replace("\r\n", "\n").split("\n")
    return "\n".join(line.rstrip(" \t") for line in lines).rstrip("\n")


def function_source(source: str, name: str | None) -> str:
    """Append the call only to the sandbox copy. Each test supplies one JSON value."""
    if not name:
        return source
    return (
        source + "\n\nimport builtins as _tf_io, json as _tf_json, sys as _tf_sys\n"
        f"_tf_io.print(_tf_io.globals()[{name!r}](_tf_json.load(_tf_sys.stdin)))\n"
    )


def grade(runner: Runner, source: str, tests: list[TestCase]) -> tuple[str, int, list[dict]]:
    results = []
    for case in tests:
        outcome = runner.run(source, case.stdin)
        if outcome.status == "system_error":
            raise RunnerUnavailable
        status = outcome.status
        if status == "accepted" and (
            outcome.invalid_utf8 or normalize_output(outcome.stdout) != normalize_output(case.expected)
        ):
            status = "wrong_answer"
        results.append({
            "number": case.number, "status": status, "stdout": outcome.stdout,
            "elapsed_ms": outcome.elapsed_ms, "stdout_bytes": outcome.stdout_bytes,
            "exit_code": outcome.exit_code, "image_id": outcome.image_id,
        })
    passed = sum(row["status"] == "accepted" for row in results)
    status = next((row["status"] for row in results if row["status"] != "accepted"), "accepted")
    return status, 100 * passed // len(tests), results
