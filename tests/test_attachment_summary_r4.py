from dataclasses import FrozenInstanceError
import hashlib
import json

import pytest

from app.core.config import settings
from experiments import attachment_summary_r4 as model
from experiments import attachment_summary_r4_run as runner
from experiments.attachment_batch_r3_run import POWER


def test_canonical_input_and_exact_coverage():
    records = model.prepare(24)
    fixture = runner.prepare_fixture(records, 4)
    assert fixture.manifest["records"][:2] == [[0, "application/pdf", 1024], [1, "image/png", 1088]]
    assert fixture.manifest["blocks"][-1] == {"start_id": 18, "stop_id_exclusive": 24}
    assert fixture.expected["pdf"] == (4, sum(1024 + 64 * i for i in (0, 6, 12, 18)))
    assert fixture.expected["unspecified"][0] == 4
    with pytest.raises(FrozenInstanceError):
        records[0].id = 10
    with pytest.raises(ValueError, match="exactly once"):
        runner.prepare_fixture((records[0], records[0]), 2)


def test_deterministic_witness():
    records = (model.Attachment(0, model.MIMES[0], 1024), model.Attachment(1, model.MIMES[0], 1088))
    fixture = runner.prepare_fixture(records, 2)
    result = model.execute("unsafe", fixture.blocks, witness=True)
    assert fixture.expected["pdf"] == (2, 2112)
    assert result["pdf"] in ((1, 1024), (1, 1088))
    assert model.differences(result, fixture.expected)["categories"].keys() == {"pdf"}
    with pytest.raises(ValueError, match="unsafe mode"):
        model.execute("lock", fixture.blocks, witness=True)


def test_broken_rendezvous_is_a_timeout():
    barrier = model.Barrier(2)
    barrier.abort()
    with pytest.raises(TimeoutError, match="rendezvous"):
        model.rendezvous(barrier)


@pytest.mark.parametrize("variant", model.SAFE_VARIANTS)
@pytest.mark.parametrize("stress", [False, True])
def test_correct_variants_match_reference(variant, stress):
    fixture = runner.prepare_fixture(model.prepare(48), 4)
    assert model.execute(variant, fixture.blocks, stress=stress) == fixture.expected


def test_category_check_detects_equal_totals():
    expected = model.reference(model.prepare(6))
    result = {**expected, "pdf": expected["image"], "image": expected["pdf"]}
    diff = model.differences(result, expected)
    assert not diff["totals"]
    assert set(diff["categories"]) == {"pdf", "image"}


def test_diagnostic_execution_errors_are_not_invariant_violations():
    examples = dict(
        witness=runner.prepare_fixture((model.Attachment(0, model.MIMES[0], 1024),
                                        model.Attachment(1, model.MIMES[0], 1088)), 2),
        stress=runner.prepare_fixture(model.prepare(12), 2),
    )
    summaries = []

    def execute(variant, blocks, *, witness=False, stress=False):
        if stress:
            if variant == "lock":
                raise TimeoutError("test timeout")
            if variant == "unsafe":
                raise OSError("test failure")
        return model.execute(variant, blocks, witness=witness)

    entries = []
    with pytest.raises(RuntimeError, match="Diagnostic expectations"):
        runner.diagnosis(examples, entries.append, summaries.append, execute=execute, repeats=1)
    counts = summaries[0]["stress"]
    assert counts["unsafe"]["errors"] == counts["lock"]["timeouts"] == 1
    assert counts["unsafe"]["violations"] == counts["lock"]["violations"] == 0
    assert counts["local"]["completed"] == 1


@pytest.mark.parametrize(("locked", "result"), [(21, "local быстрее"), (11, "различие не установлено"),
                                                (2, "различие не установлено"), (1, "lock быстрее")])
def test_statistics(locked, result):
    rows = [dict(variant=variant, wall_ns=base + i)
            for variant, base in (("local", 11), ("lock", locked)) for i in range(10)]
    summary = runner.summarize(rows)
    assert summary["series"]["local"] == dict(min_ns=11, median_ns=15.5, max_ns=20,
                                             relative_range_percent=100 * 9 / 15.5)
    assert summary["lock_minus_local_ns"] == locked - 11
    assert summary["lock_minus_local_percent"] == 100 * (locked - 11) / 15.5
    assert summary["direction"] == result


@pytest.mark.parametrize("failure", [None, "warmup", "correctness"])
def test_benchmark_control_flow(failure):
    fixture = runner.prepare_fixture(model.prepare(12), 2)
    emitted, admitted = [], []
    calls = 0

    def fake_measure(variant, blocks):
        nonlocal calls
        calls += 1
        if failure == "correctness":
            return 100, {}
        return (2**calls if failure == "warmup" else 100), fixture.expected

    if failure:
        with pytest.raises(RuntimeError):
            runner.benchmark(fixture, admitted.append, emitted.append, measure=fake_measure)
        assert not any(row["phase"] == "main" for row in admitted)
        assert calls == (1 if failure == "correctness" else 14)
    else:
        result = runner.benchmark(fixture, admitted.append, emitted.append, measure=fake_measure)
        assert result["warmup_pairs"] == 2 and result["main_pairs"] == 10
        assert calls == len(admitted) == 26
        assert [row["variant"] for row in admitted if row["phase"] == "main"] == [
            "local", "lock", "lock", "local"] * 5


def test_session_path_refused_without_writes(tmp_path, monkeypatch):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    storage = tmp_path / "live"
    junction_target = storage / "journal"
    storage.mkdir()
    monkeypatch.chdir(checkout)
    monkeypatch.setattr(runner, "ROOT", checkout)
    monkeypatch.setattr(settings, "file_storage_path", str(storage))
    for target in (checkout / "journal", tmp_path, junction_target):
        with pytest.raises(ValueError, match="disjoint"):
            runner.new_session(target)
        assert not (target / "conditions.json").exists()
    assert not (checkout / "journal").exists()
    assert not junction_target.exists()
    safe = tmp_path / "new-session"
    assert runner.new_session(safe) == safe.resolve()
    with pytest.raises(ValueError, match="must be new"):
        runner.new_session(safe)


def test_session_alias_to_working_storage_refused(tmp_path, monkeypatch):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    storage = tmp_path / "live"
    storage.mkdir()
    alias = tmp_path / "alias"
    monkeypatch.chdir(checkout)
    monkeypatch.setattr(runner, "ROOT", checkout)
    monkeypatch.setattr(settings, "file_storage_path", str(storage))
    if runner.sys.platform == "win32":
        import subprocess
        created = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(alias), str(storage)],
                                 capture_output=True, check=False)
        assert created.returncode == 0
    else:
        alias.symlink_to(storage, target_is_directory=True)
    with pytest.raises(ValueError, match="disjoint"):
        runner.new_session(alias / "journal")
    assert list(storage.iterdir()) == []


@pytest.mark.parametrize(("samples", "expected"), [
    ([12, 4], "READY"), ([12] * 4, "ADMISSION_TIMEOUT"), ([4], "CONDITION_FAILED"),
])
def test_admission_logs_retries_and_strict_failures(samples, expected):
    emitted = []
    current = 0
    loads = iter(samples)

    def fake_probe(seconds):
        nonlocal current
        current += seconds
        return dict(cpu_percent=next(loads), ac_online=expected != "CONDITION_FAILED",
                    power_scheme=POWER, ram_bytes=2**31, free_bytes=2**31)

    result = runner.admission(fake_probe, 30, emitted.append, tag={"phase": "preliminary"},
                              clock=lambda: current)
    assert result["status"] == expected
    assert [row["status"] for row in emitted if row["event"] == "probe_result"][:1] == [
        "CONDITION_FAILED" if expected == "CONDITION_FAILED" else "CPU_BUSY"]
    assert result["elapsed_s"] == len(samples) * 30

def test_session_keeps_preliminary_admission_and_manifest(tmp_path, monkeypatch):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    out = tmp_path / "session"
    monkeypatch.chdir(checkout)
    monkeypatch.setattr(runner, "ROOT", checkout)
    monkeypatch.setattr(settings, "file_storage_path", str(tmp_path / "live"))
    monkeypatch.setattr(runner.sys, "argv", [
        "r4", "diagnose", "--out", str(out), "--windows-power-mode", "test",
        "--laptop-position", "test", "--cooling", "test",
    ])
    monkeypatch.setattr(runner, "metadata", lambda args, fixtures: dict(
        session_id=args.out.name, mode=args.mode, sha="test", protocol=runner.PROTOCOL,
        input_sha256={key: runner.digest(fixture.manifest) for key, fixture in fixtures.items()},
    ))
    windows = []

    def powered_off(seconds, volume):
        windows.append(seconds)
        return dict(ac_online=False, power_scheme=POWER, ram_bytes=2**31, free_bytes=2**31)

    monkeypatch.setattr(runner, "sample", powered_off)
    assert runner.main() == 1
    assert windows == [30]
    def read(name):
        return json.loads((out / name).read_text(encoding="utf-8"))

    preliminary = read("preliminary.json")
    assert preliminary["status"] == "CONDITION_FAILED"
    assert preliminary["session_id"] == read("conditions.json")["session_id"]
    assert preliminary["input_sha256"] == read("conditions.json")["input_sha256"]
    assert read("status.json")["status"] == "FAILED"
    assert read("artifact-manifest.json")["files"]["preliminary.json"] == hashlib.sha256(
        (out / "preliminary.json").read_bytes()
    ).hexdigest()
    assert not (out / "summary.json").exists()
