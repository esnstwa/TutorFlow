from copy import deepcopy
import json

import pytest

from experiments import attachment_summary_r4_report as report


@pytest.fixture(scope="module")
def verified():
    return report.verify(report.ARCHIVE)


def test_published_verification_matches_raw_logs(verified):
    saved = json.loads((report.ARCHIVE.parent / "VERIFICATION.json").read_bytes())
    assert verified == saved
    assert {key: len(verified[key]["artifacts_sha256"]) for key in ("diagnose", "benchmark")} == {
        "diagnose": 9, "benchmark": 8,
    }
    diagnosis = verified["diagnose"]
    assert diagnosis["witness"] == {"expected": [2, 2112], "actual": [1, 1024]}
    assert diagnosis["retained"] == [748, 785, 787]
    assert diagnosis["lost_range"] == [173, 212]
    assert diagnosis["affected_categories"] == dict.fromkeys(report.CATEGORIES, 100)
    assert {key: row["violations"] for key, row in diagnosis["stress"].items()} == {
        "unsafe": 100, "local": 0, "lock": 0,
    }
    benchmark = verified["benchmark"]
    assert benchmark["operations_verified"] == 26
    assert benchmark["summary"]["lock_minus_local_ns"] == -1_809_000
    assert benchmark["summary"]["direction"] == "различие не установлено"
    assert benchmark["admission"]["probes"] == 29
    assert [row["tag"]["pair"] for row in benchmark["admission"]["busy"]] == [6, 6]


@pytest.mark.parametrize(("view", "details"), [
    ("race", ("Unsafe: 100/100", "медиана 785", "1 вложение, 1024 байт")),
    ("series", ("local 0/100", "102683800", "100158000", "105984400")),
    ("comparison", ("102.7616", "100.9526", "-1.809", "различие не установлено")),
])
def test_read_only_views(verified, view, details):
    output = report.render(verified, view)
    assert "READ-ONLY" in output and "VERIFY PASS" in output and report.SHA in output
    assert all(detail in output for detail in details)
    assert max(map(len, output.splitlines())) <= 115


def test_byte_change_breaks_provenance(tmp_path):
    source = report.ARCHIVE / "diagnose"
    archive = tmp_path / "diagnose"
    archive.mkdir()
    for path in source.iterdir():
        (archive / path.name).write_bytes(path.read_bytes())
    with (archive / "operations.jsonl").open("ab") as stream:
        stream.write(b"\n")
    with pytest.raises(ValueError, match="artifact SHA-256"):
        report.read_archived_session(tmp_path, "diagnose")


def test_wrong_category_totals_fail_independent_check(verified):
    data, _ = report.read_archived_session(report.ARCHIVE, "diagnose")
    actual = data["operations.jsonl"][3]["actual"]
    actual["pdf"], actual["image"] = actual["image"], actual["pdf"]
    with pytest.raises(ValueError, match="status or differences"):
        report.diagnose(data, verified["diagnose"]["inputs"])


@pytest.fixture(scope="module")
def bench_data():
    return report.read_archived_session(report.ARCHIVE, "benchmark")[0]


def test_benchmark_rejects_relabelled_order(verified, bench_data):
    data = deepcopy(bench_data)
    for row in data["operations.jsonl"][:2]:
        row["position"] = 2
    with pytest.raises(ValueError, match="pair order"):
        report.benchmark(data, verified["benchmark"]["inputs"]["benchmark"]["categories"])


def test_operation_before_ready_is_rejected(verified, bench_data):
    data = deepcopy(bench_data)
    data["operations.jsonl"][0]["utc"] = data["preliminary.json"]["finished_utc"]
    with pytest.raises(ValueError, match="operation before READY"):
        report.benchmark(data, verified["benchmark"]["inputs"]["benchmark"]["categories"])
