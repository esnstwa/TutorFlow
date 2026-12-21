"""Protocol tests use synthetic clock/results, never the expensive R1 calls."""
import json

import pytest

from experiments import password_batch_r2 as bench


def good_state():
    return {"ram_bytes": bench.MIN_RAM, "ac_online": True,
            "power_scheme": bench.POWER_SCHEME, "background_cpu_percent": 0.0}


class ControlledRun:
    def __init__(self):
        self.tick = 0
        self.calls = []
        self.clock_calls = 0

    def clock(self):
        self.clock_calls += 1
        return self.tick

    def execute(self, variant):
        self.calls.append(variant)
        self.tick += {"sequential": 100, "parallel-1": 150, "parallel-2": 50,
                      "parallel-4": 25, "parallel-8": 20, "parallel-12": 30}[variant] * 10**9
        return bench.EXPECTED

    def probe(self):
        self.tick += 999 * 10**9  # Must not be included in the operation duration.
        return good_state()

    def run(self, out, **kwargs):
        return bench.run(out, {"errors": [], "idle_seconds": 5, "test_data_only": True},
                         execute=kwargs.pop("execute", self.execute), before=kwargs.pop("before", self.probe),
                         after=kwargs.pop("after", self.probe), clock=self.clock, **kwargs)


def records(out, phase):
    return [json.loads(s) for s in (out / (phase + ".jsonl")).read_text(encoding="utf8").splitlines()]


@pytest.fixture
def completed(tmp_path):
    out = tmp_path / "controlled"
    driver = ControlledRun()
    assert driver.run(out)["status"] == "COMPLETED"
    return out, driver


def test_fixed_input_balances_expensive_work_for_all_workers():
    assert bench.r1.input_digest(bench.CASES) == bench.INPUT_SHA256
    assert len(bench.CASES) == 288 and sum(bench.EXPECTED) == 48
    for v, data in bench.distribution().items():
        assert data["heavy_per_block"] == [96 // bench.workers(v)] * bench.workers(v)


def test_complete_schedule_clock_boundary_and_separate_logs(completed):
    out, driver = completed
    assert driver.calls == list(bench.VARIANTS) + list(bench.order(0)) + list(bench.order(1)) + [v for i in range(6) for v in bench.order(i)]
    assert driver.clock_calls == 2 * (12 + 36)  # Correctness is untimed.
    assert len(records(out, "correctness")) == 12
    assert len(records(out, "warmup")) == 24
    main = [r for r in records(out, "main") if r["event"] == "result"]
    assert len(main) == 36
    assert [r["elapsed_ns"] for r in main if r["variant"] == "sequential"] == [100 * 10**9] * 6
    for v in bench.VARIANTS:
        assert sorted(bench.order(i).index(v) for i in range(6)) == list(range(6))
    summary = json.loads((out / "summary.json").read_text())
    assert summary[0]["median_s"] == 100
    assert summary[1]["speedup"] == pytest.approx(2 / 3)  # Not the baseline.
    assert summary[2]["speedup"] == 2 and summary[2]["efficiency"] == 1


def test_recalculation_is_identical_and_keeps_raw_files(completed):
    out, _ = completed
    before = {p.name: p.read_bytes() for p in out.iterdir()}
    bench.save_summary(out)
    assert before == {p.name: p.read_bytes() for p in out.iterdir()}


@pytest.mark.parametrize("duration,expected_f", [(20, -0.6), (150, 2.0)])
def test_out_of_range_amdahl_fraction_is_not_clipped(completed, duration, expected_f):
    out, _ = completed
    rows = records(out, "main")
    for r in rows:
        if r["event"] == "result" and r["variant"] == "parallel-2":
            r["elapsed_ns"] = duration * 10**9
    row = bench.summarize(rows)[2]
    assert row["f_hat"] == pytest.approx(expected_f)
    assert row["amdahl_range_compatible"] is False


def test_variability_statistics_and_inconclusive_overlap(completed):
    out, _ = completed
    rows = records(out, "main")
    for r in rows:
        if r["event"] == "result" and r["variant"] == "parallel-2":
            r["elapsed_ns"] = (90 + r["round"] * 10) * 10**9
    row = bench.summarize(rows)[2]
    assert (row["minimum_s"], row["median_s"], row["maximum_s"]) == (90, 115, 140)
    assert row["relative_range"] == pytest.approx(50 / 115)
    assert row["comparison"] == "difference not established"


@pytest.mark.parametrize("failure", ["missing", "failed", "wrong_vector", "duplicate", "mixed_session"])
def test_incomplete_or_invalid_raw_series_is_not_filtered(completed, failure):
    out, _ = completed
    rows = records(out, "main")
    result = next(r for r in rows if r["event"] == "result")
    if failure == "missing":
        rows.remove(result)
    elif failure == "failed":
        result["status"] = "EXCEPTION"
    elif failure == "wrong_vector":
        result["result"][0] = False
    elif failure == "mixed_session":
        result["session_id"] = "different session"
    else:
        rows.append(result.copy())
    with pytest.raises(ValueError):
        bench.summarize(rows)


@pytest.mark.parametrize("change", [{"ram_bytes": bench.MIN_RAM - 1}, {"ac_online": False},
                                  {"power_scheme": "other"}])
def test_condition_failure_is_saved_without_running_work(tmp_path, change):
    out = tmp_path / "refused"
    driver = ControlledRun()
    assert driver.run(out, before=lambda: {**good_state(), **change})["status"] == "FAILED"
    assert not driver.calls and not driver.clock_calls
    assert records(out, "correctness")[-1]["status"] == "CONDITION_FAILED"
    assert not (out / "summary.json").exists()
    with pytest.raises(ValueError):
        bench.save_summary(out)


@pytest.mark.parametrize("failure", ["exception", "wrong_result", "postcondition"])
def test_failed_timed_attempt_keeps_duration_error_and_partial_series(tmp_path, failure):
    out = tmp_path / "failed"
    driver = ControlledRun()
    def execute(v):
        value = driver.execute(v)
        if len(driver.calls) == 19:  # First main attempt, after correctness + warmups.
            if failure == "exception":
                raise RuntimeError("controlled failure")
            if failure == "wrong_result":
                return (False,) * 288
        return value
    def after():
        return {**good_state(), "ac_online": False} if len(driver.calls) == 19 and failure == "postcondition" else good_state()
    assert driver.run(out, execute=execute, after=after)["status"] == "FAILED"
    last = records(out, "main")[-1]
    assert last["elapsed_ns"] == 100 * 10**9
    assert last["status"] != "PASS"
    if failure == "exception":
        assert last["error_type"] == "RuntimeError" and last["error"] == "controlled failure"
    assert not (out / "summary.json").exists()


def test_warmup_stability_gate():
    data = [{"variant": v, "elapsed_ns": t} for v in bench.VARIANTS for t in (100, 94)]
    assert not bench.stable(data)
    data += [{"variant": v, "elapsed_ns": 95} for v in bench.VARIANTS]
    assert bench.stable(data)


def test_existing_output_directory_is_not_reused(completed):
    out, driver = completed
    before = (out / "main.jsonl").read_bytes()
    with pytest.raises(FileExistsError):
        driver.run(out)
    assert (out / "main.jsonl").read_bytes() == before


def test_changed_conditions_cannot_be_used_for_recalculation(completed):
    out, _ = completed
    path = out / "conditions.json"
    data = json.loads(path.read_text())
    data["idle_seconds"] = 30
    path.write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(ValueError, match="conditions"):
        bench.save_summary(out)


def test_forecast_is_the_registered_conditional_scenario():
    assert bench.predicted("parallel-2")["forecast_speedup"] == 1.25
    assert bench.predicted("parallel-12")["forecast_efficiency"] == pytest.approx(0.769230769230769 / 12)


def test_r1_execution_is_only_delegated(monkeypatch):
    calls = []
    def seq(cases):
        calls.append(("sequential", cases));return bench.EXPECTED
    def par(cases, *, workers):
        calls.append((workers, cases));return bench.EXPECTED
    monkeypatch.setattr(bench.r1, "sequential", seq)
    monkeypatch.setattr(bench.r1, "parallel", par)
    for v in bench.VARIANTS:
        assert bench.operation(v)() == bench.EXPECTED
    assert [v for v, _ in calls] == ["sequential", 1, 2, 4, 8, 12]
    assert all(cases is bench.CASES for _, cases in calls)


def test_check_only_never_resolves_a_computation(monkeypatch, capsys):
    monkeypatch.setattr(bench, "metadata", lambda seconds: {"errors": [], "idle_seconds": seconds})
    monkeypatch.setattr(bench, "snapshot", lambda seconds: good_state())
    monkeypatch.setattr(bench, "operation", lambda v: pytest.fail("check-only started work"))
    monkeypatch.setattr(bench.sys, "argv", ["r2", "--check-only"])
    assert bench.main() == 0
    assert json.loads(capsys.readouterr().out)["ready"] is True


def test_metadata_failure_is_persisted_before_any_work(monkeypatch, tmp_path):
    out = tmp_path / "metadata-failure"
    def broken(_):
        raise RuntimeError("controlled metadata failure")
    monkeypatch.setattr(bench, "metadata", broken)
    monkeypatch.setattr(bench, "operation", lambda v: pytest.fail("metadata failure started work"))
    monkeypatch.setattr(bench.sys, "argv", ["r2", "--out", str(out)])
    assert bench.main() == 1
    assert "controlled metadata failure" in json.loads((out / "status.json").read_text())["error"]
    assert not (out / "summary.json").exists()


def test_unstable_warmup_stops_without_main_series(tmp_path):
    out = tmp_path / "unstable"
    driver = ControlledRun()
    def execute(v):
        driver.calls.append(v)
        driver.tick += (10**12 // (1 + len(driver.calls) // 6))
        return bench.EXPECTED
    state = driver.run(out, execute=execute)
    assert state["status"] == "FAILED" and "stabilize" in state["error"]
    assert len([r for r in records(out, "warmup") if r["event"] == "result"]) == 36
    assert not (out / "main.jsonl").exists()


def test_cpu_wait_recovers_and_logs_every_probe():
    tick = [0.0]
    events = []
    values = iter([14.51, 7.97, 5.0])
    def probe(seconds):
        tick[0] += seconds
        return {**good_state(), "background_cpu_percent": next(values)}
    result = bench.admission(probe, 5, events.append, monotonic=lambda: tick[0])
    assert result["status"] == "READY"
    assert result["admission_checks"] == 3 and result["admission_elapsed_s"] == 15
    assert [r["status"] for r in events if r["event"] == "probe_result"] == ["CPU_BUSY", "CPU_BUSY", "READY"]
    assert len(events) == 6


def test_cpu_wait_is_bounded_and_never_relaxes_threshold():
    tick = [0.0]
    events = []
    def probe(seconds):
        tick[0] += seconds
        return {**good_state(), "background_cpu_percent": 5.01}
    result = bench.admission(probe, 5, events.append, monotonic=lambda: tick[0])
    assert result["status"] == "CPU_WAIT_TIMEOUT"
    assert result["admission_elapsed_s"] == 120 and result["admission_checks"] == 24
    assert all(r["status"] == "CPU_BUSY" for r in events if r["event"] == "probe_result")


@pytest.mark.parametrize("change", [{"ram_bytes": bench.MIN_RAM - 1}, {"ac_online": False},
                                  {"power_scheme": "other"}, {"background_cpu_percent": None},
                                  {"background_cpu_percent": float("nan")}])
def test_cpu_wait_does_not_retry_other_violations(change):
    events = []
    result = bench.admission(lambda _: {**good_state(), "background_cpu_percent": 8, **change},
                             5, events.append)
    assert result["status"] == "CONDITION_FAILED" and result["admission_checks"] == 1


def test_cpu_probe_exception_is_logged_and_propagated():
    events = []
    def probe(_):
        raise OSError("controlled probe error")
    with pytest.raises(OSError, match="controlled probe error"):
        bench.admission(probe, 5, events.append)
    assert events[-1]["status"] == "PROBE_ERROR"


def test_late_good_probe_is_not_admitted():
    tick = [0.0]
    def probe(seconds):
        tick[0] += 121
        return good_state()
    result = bench.admission(probe, 5, lambda _: None, monotonic=lambda: tick[0])
    assert result["status"] == "CPU_WAIT_TIMEOUT"


def test_wait_is_outside_timer_and_persisted_for_all_variants(tmp_path):
    out = tmp_path / "wait-recovery"
    driver = ControlledRun()
    tick = [0.0]
    count = [0]
    def before():
        tick[0] += 5
        count[0] += 1
        state = driver.probe()
        return {**state, "background_cpu_percent": 8 if count[0] % 2 else 1}
    assert driver.run(out, before=before, monotonic=lambda: tick[0])["status"] == "COMPLETED"
    attempts = [r for phase in ("correctness", "warmup", "main")
                for r in records(out, phase) if r["event"] == "result"]
    assert all(r["admission_checks"] == 2 and r["admission_elapsed_s"] == 10 for r in attempts)
    assert len(driver.calls) == len(attempts) == 54
    assert json.loads((out / "summary.json").read_text())[0]["median_s"] == 100
    probes = records(out, "admission")
    assert len(probes) == 4 * len(attempts)
    assert all("conditions_sha256" in r and "variant" in r for r in probes)


def test_cpu_timeout_stops_session_and_keeps_probe_logs(tmp_path):
    out = tmp_path / "timeout"
    driver = ControlledRun()
    tick = [0.0]
    def before():
        tick[0] += 5
        return {**good_state(), "background_cpu_percent": 8}
    assert driver.run(out, before=before, monotonic=lambda: tick[0])["status"] == "FAILED"
    assert not driver.calls and not driver.clock_calls
    assert records(out, "correctness")[-1]["status"] == "CPU_WAIT_TIMEOUT"
    assert len(records(out, "admission")) == 48
    assert not (out / "summary.json").exists()
