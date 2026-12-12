import asyncio
from http.client import HTTPConnection
import json
from threading import Thread

import pytest

from app.programming.grading import HttpRunner, RunnerUnavailable
from runner import gateway

SECRET = "synthetic-secret-never-in-diagnostics"


def state(*, started=True, exit_code=0, status="exited", error=""):
    fields = {
        "StartedAt": "2026-12-09T12:00:00Z" if started else "0001-01-01T00:00:00Z",
        "Status": status, "ExitCode": exit_code, "Error": error, "OOMKilled": False,
    }
    return 0, json.dumps(fields).encode() + b" sha256:demo"


@pytest.mark.parametrize(("scenario", "expected"), [
    ("create", "create_failed"),
    ("no_runtime", "runtime_unavailable"),
    ("daemon_offline", "runtime_unavailable"),
    ("oci_start", "start_failed"),
    ("bootstrap", "start_failed"),
    ("start_timeout", "start_failed"),
    ("inspect", "inspect_failed"),
    ("cleanup", "cleanup_failed"),
])
def test_failure_phase_does_not_log_command_output(monkeypatch, caplog, scenario, expected):
    # Gateway runs on Linux. Simulate its signal table on Windows pytest.
    monkeypatch.setattr(gateway.signal, "SIGXCPU", 24, raising=False)
    calls = []

    async def docker(args, **opts):
        command = args[0]
        calls.append(command)
        if command == "create":
            if scenario in {"create", "no_runtime", "daemon_offline"}:
                return 1, SECRET.encode()
            return 0, b""
        if command == "info":
            if scenario == "daemon_offline":
                raise OSError(SECRET)
            return 0, b'{}' if scenario == "no_runtime" else b'{"runsc": {}}'
        if command == "start":
            assert SECRET.encode() in opts["body"]
            if scenario == "start_timeout":
                raise TimeoutError(SECRET)
            return 0, SECRET.encode()
        if command == "inspect":
            if scenario == "inspect":
                return 0, SECRET.encode()
            if scenario == "oci_start":
                return state(started=False, status="created", error=SECRET)
            if scenario == "start_timeout":
                return state(started=False, status="created")
            return state(exit_code=67 if scenario == "bootstrap" else 0)
        if command == "rm":
            return (1, SECRET.encode()) if scenario == "cleanup" else (0, b"")
        if command == "ps":
            return 0, b"still exists"
        raise AssertionError(command)

    monkeypatch.setattr(gateway, "docker", docker)
    outcome = asyncio.run(gateway.execute(SECRET.encode()))
    assert outcome == {"status": "system_error"}
    assert "rm" in calls
    assert f"stage={expected}" in caplog.text
    assert SECRET not in caplog.text


@pytest.mark.parametrize(("exception", "verdict"), [
    (TimeoutError, "time_limit_exceeded"),
    (gateway.TooMuchOutput, "output_limit_exceeded"),
])
def test_running_program_limits_always_remove_container(monkeypatch, caplog, exception, verdict):
    commands = []

    async def docker(args, **opts):
        commands.append(args)
        match args[0]:
            case "create":
                assert args[args.index("--runtime") + 1] == "runsc"
                assert args[args.index("--network") + 1] == "none"
                assert "/var/run/docker.sock" not in " ".join(args)
                assert "--privileged" not in args and "--read-only" in args
                return 0, b""
            case "start":
                opts["capture"].extend(b"partial output")
                raise exception
            case "inspect":
                return state(status="running")
            case "rm":
                return 0, b""
            case _:
                raise AssertionError(args)

    monkeypatch.setattr(gateway, "docker", docker)
    result = asyncio.run(gateway.execute(b"payload"))
    assert (result["status"], result["stdout"]) == (verdict, "partial output")
    name = commands[0][commands[0].index("--name") + 1]
    assert commands[-1] == ["rm", "-f", name]
    assert "runner_failure" not in caplog.text


def test_reaper_only_removes_stale_owned_sandboxes(monkeypatch, caplog):
    old = gateway.PREFIX + "a" * 32
    new = gateway.PREFIX + "b" * 32
    removed = []

    async def docker(args, **opts):
        if args[0] == "ps":
            assert "label=org.tutorflow.sandbox" in args
            return 0, f"{old} 100\n{new} 149\nthird-party 100\n".encode()
        removed.append(args[-1])
        return 0, b""

    monkeypatch.setattr(gateway, "docker", docker)
    monkeypatch.setattr(gateway.time, "time", lambda: 150)
    caplog.set_level("INFO", logger="tutorflow.runner")
    asyncio.run(gateway.reap_once())
    assert removed == [old]
    assert f"stage=reaped sandbox={old}" in caplog.text


def test_missing_container_is_successful_cleanup(monkeypatch, caplog):
    async def docker(args, **opts):
        if args[0] == "rm":
            return 1, SECRET.encode()
        assert args[0] == "ps"
        return 0, b""

    monkeypatch.setattr(gateway, "docker", docker)
    assert asyncio.run(gateway.remove(gateway.PREFIX + "c" * 32))
    assert "cleanup_failed" not in caplog.text and SECRET not in caplog.text


def test_http_request_line_is_not_logged(caplog):
    with gateway.RunnerServer(("127.0.0.1", 0), gateway.Handler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
        try:
            connection.request("POST", f"/{SECRET}")
            response = connection.getresponse()
            assert response.status == 404
        finally:
            connection.close()
            server.shutdown()
            thread.join(3)
    assert SECRET not in caplog.text


@pytest.mark.parametrize(("error", "stage"), [
    (OSError(SECRET), "runner_transport"), (ValueError(SECRET), "runner_response_invalid"),
])
def test_worker_reports_runner_unavailability_without_exception_text(monkeypatch, caplog, error, stage):
    runner = HttpRunner("http://runner:8090")

    def fail(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(runner.opener, "open", fail)
    with pytest.raises(RunnerUnavailable):
        runner.run(SECRET, SECRET)
    assert f"stage={stage}" in caplog.text and SECRET not in caplog.text
