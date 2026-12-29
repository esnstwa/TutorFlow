from functools import partial
import hashlib
import json
import subprocess

import pytest

from app.core.config import settings
from experiments import password_verify_r5 as r5


def test_pinned_input_and_real_verifier_without_timer():
    manifest = r5.load_input()
    fixture = manifest["fixture"]
    assert manifest["input_sha256"] == r5.INPUT_SHA
    assert fixture["parameters"] == r5.PARAMETERS
    verify = r5.Argon2PasswordVerifier().verify
    assert verify(fixture["password"], fixture["phc"]) is True
    assert verify("Wrong123", fixture["phc"]) is False
    assert verify("", fixture["phc"]) is False
    assert verify(fixture["password"], "") is False
    assert verify(fixture["password"], "malformed") is False


def test_pinned_input_rejects_modified_file(tmp_path):
    path = tmp_path / "input.json"
    manifest = r5.load_input()
    manifest["fixture"]["password"] = "modified"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256"):
        r5.load_input(path)


def test_pinned_input_checks_actual_phc_parameters(tmp_path, monkeypatch):
    manifest = r5.load_input()
    manifest["fixture"]["salt_hex"] = "00" * 16
    manifest["input_sha256"] = r5.digest(manifest["fixture"])
    monkeypatch.setattr(r5, "INPUT_SHA", manifest["input_sha256"])
    path = tmp_path / "input.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="PHC"):
        r5.load_input(path)


def test_timer_covers_only_one_call():
    events = []
    timestamps = iter((10, 52))

    def clock():
        events.append("clock")
        return next(timestamps)

    def verify(password, phc):
        events.append((password, phc))
        return True

    assert r5.measure_call(verify, "password", "phc", clock=clock) == (42, True)
    assert events == ["clock", ("password", "phc"), "clock"]


@pytest.mark.parametrize("failure", [None, "warmup", "correctness", "main_admission"])
def test_baseline_order_and_stop_conditions(failure):
    fixture = dict(password="Password123", phc="test-hash")
    events, admitted = [], []
    timed = 0

    def verify(password, phc):
        return failure == "correctness" or (password, phc) == tuple(fixture.values())

    def ready(tag):
        admitted.append(tag)
        if failure == "main_admission" and tag.get("repeat") == 3:
            raise RuntimeError("ADMISSION_TIMEOUT")

    def measure(verify, *inputs):
        nonlocal timed
        timed += 1
        duration = timed * 100 if failure == "warmup" else (100 if timed <= 3 else 105)
        return duration, verify(*inputs)

    test_run = partial(r5.run_baseline, verify, fixture, ready, events.append, measure=measure)
    if failure:
        with pytest.raises(RuntimeError):
            test_run()
        assert timed == {"correctness": 0, "warmup": 18, "main_admission": 8}[failure]
        allowed = 2 if failure == "main_admission" else 0
        assert sum(row["event"] == "call_result" and row["phase"] == "main" for row in events) == allowed
    else:
        summary = test_run()
        assert timed == 26 and summary["main_calls"] == 20
        assert summary["warmup_medians_ns"] == [100, 105]
        assert summary["min_ns"] == summary["median_ns"] == summary["max_ns"] == 105
        assert summary["relative_range_percent"] == 0
        assert len(admitted) == 31
        assert [row["repeat"] for row in admitted if row["phase"] == "main"] == list(range(1, 21))
        assert all(row["wall_ns"] is None for row in events
                   if row["event"] == "call_result" and row["phase"] == "correctness")


def test_statistics_use_complete_main_runs():
    assert r5.summarize(list(range(1, 21))) == dict(
        min_ns=1, median_ns=10.5, max_ns=20, relative_range_percent=100 * 19 / 10.5,
    )
    with pytest.raises(ValueError, match="complete"):
        r5.summarize([1, 2])


@pytest.mark.parametrize(("loads", "broken", "expected"), [
    ([8, 5], False, "READY"),
    ([8] * 4, False, "ADMISSION_TIMEOUT"),
    ([2], True, "CONDITION_FAILED"),
])
def test_admission_retries_cpu_only(loads, broken, expected):
    ticks = 0
    queue = iter(loads)
    events = []

    def probe(seconds):
        nonlocal ticks
        ticks += seconds
        return dict(cpu_percent=next(queue), ac_online=True, power_scheme=r5.POWER,
                    free_bytes=r5.SPACE_MIN, ram_bytes=r5.RAM_MIN - int(broken))

    result = r5.admission(probe, 30, events.append, dict(phase="preliminary"), clock=lambda: ticks)
    assert result["status"] == expected
    assert result["elapsed_s"] == len(loads) * 30
    assert [row["sample_seconds"] for row in events if row["event"] == "probe_started"] == [30] * len(loads)
    assert len([row for row in events if row["event"] == "probe_result"]) == len(loads)


def test_probe_cannot_admit_after_deadline():
    now = 0

    def probe(seconds):
        nonlocal now
        now += 121
        return dict(cpu_percent=1, ac_online=True, power_scheme=r5.POWER,
                    ram_bytes=r5.RAM_MIN, free_bytes=r5.SPACE_MIN)

    assert r5.admission(probe, 30, lambda row: None, {}, clock=lambda: now)["status"] == "ADMISSION_TIMEOUT"


@pytest.fixture
def isolated_fs(tmp_path, monkeypatch):
    checkout = tmp_path / "checkout"
    live = tmp_path / "live"
    checkout.mkdir()
    live.mkdir()
    monkeypatch.chdir(checkout)
    monkeypatch.setattr(r5, "ROOT", checkout)
    monkeypatch.setattr(settings, "file_storage_path", str(live))
    return checkout, live


def test_path_refusal_leaves_checkout_and_storage_empty(tmp_path, isolated_fs):
    checkout, live = isolated_fs
    for target in (checkout / "out", live / "out", tmp_path, live):
        with pytest.raises(ValueError, match="disjoint"):
            r5.new_session(target)
    assert not list(checkout.iterdir()) and not list(live.iterdir())


def test_path_refuses_storage_alias_before_writes(tmp_path, isolated_fs):
    _, live = isolated_fs
    alias = tmp_path / "alias"
    if r5.sys.platform == "win32":
        subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(alias), str(live)],
                       check=True, capture_output=True)
    else:
        alias.symlink_to(live, target_is_directory=True)
    with pytest.raises(ValueError, match="disjoint"):
        r5.new_session(alias / "out")
    assert not list(live.iterdir())


def test_failed_preliminary_saves_evidence_without_work(tmp_path, monkeypatch, isolated_fs):
    out = tmp_path / "baseline"
    monkeypatch.setattr(r5.sys, "argv", [
        "r5", "--out", str(out), "--windows-power-mode", "test",
        "--laptop-position", "test", "--cooling", "test",
    ])
    monkeypatch.setattr(r5, "metadata", lambda args, source: dict(
        session_id=args.out.name, sha="test", protocol=r5.PROTOCOL,
        hypothesis_commit=r5.HYPOTHESIS, input_sha256=source["input_sha256"],
    ))
    windows = []

    def closed(seconds, volume):
        windows.append(seconds)
        return dict(ac_online=False, power_scheme=r5.POWER, ram_bytes=r5.RAM_MIN, free_bytes=r5.SPACE_MIN)

    def unexpected_work(*args):
        pytest.fail("A failed preliminary admission must prevent all calls")

    monkeypatch.setattr(r5, "sample", closed)
    monkeypatch.setattr(r5, "run_baseline", unexpected_work)
    assert r5.main() == 1
    assert windows == [30]

    def read(name):
        return json.loads((out / name).read_bytes())

    assert read("preliminary.json")["status"] == "CONDITION_FAILED"
    assert read("preliminary.json")["conditions_sha256"] == read("conditions.json")["conditions_sha256"]
    assert read("preliminary.json")["input_sha256"] == read("input.json")["input_sha256"]
    assert read("status.json")["status"] == "FAILED"
    assert read("artifact-manifest.json")["files"]["preliminary.json"] == hashlib.sha256(
        (out / "preliminary.json").read_bytes()
    ).hexdigest()
    assert not (out / "summary.json").exists()
