from copy import deepcopy
import json

import pytest
from argon2 import PasswordHasher, Type

from experiments import password_verify_r5_report as report


@pytest.fixture(scope="module")
def result():
    return report.verify()


def test_archived_verification_recomputed(result):
    assert result == json.loads((report.DOCS / "VERIFICATION.json").read_bytes())
    assert result["functional_pass"] == 5
    assert result["successful_calls"] == 34 and result["operation_events"] == 71
    assert result["summary"]["warmup_medians_ns"] == [39958900, 43156100, 43659300]
    assert [block["stabilized"] for block in result["warmup"]] == [False, False, True]
    assert result["summary"]["main_calls"] == 20
    assert result["summary"]["median_ns"] == 42603900
    assert result["r6_reference_ms"] == pytest.approx(63.90585)
    assert result["admission"]["counts"] == {"READY": 35, "CPU_BUSY": 22}
    assert [row["tag"]["repeat"] for row in result["admission"]["retries"]] == [4, 15, 16, 20]
    assert [len(row["busy_cpu_percent"]) for row in result["admission"]["retries"]] == [1, 3, 1, 17]


def test_synthetic_p4_hash_is_reproducible_without_measurement():
    data = json.loads((report.ARCHIVE / "input.json").read_bytes())["fixture"]
    params = {name: data["parameters"][name] for name in
              ("memory_cost", "time_cost", "parallelism", "salt_len", "hash_len", "encoding")}
    phc = PasswordHasher(**params, type=Type.ID).hash(data["password"], salt=bytes.fromhex(data["salt_hex"]))
    assert phc == data["phc"]


@pytest.mark.parametrize(("view", "details"), [
    ("conditions", ("Argon2id v=19", "3.1770%", "8.0012%", "1.1660%", "5/5 PASS")),
    ("series", ("43073000", "42269900", "42.6039", "18.2483%", "63.90585")),
])
def test_read_only_renderer(result, view, details):
    text = report.render(result, view)
    assert "READ-ONLY" in text and "VERIFY PASS" in text and report.SHA in text
    assert all(value in text for value in details)
    assert max(map(len, text.splitlines())) <= 110


def test_archived_bytes_cannot_change(tmp_path):
    for path in report.ARCHIVE.iterdir():
        (tmp_path / path.name).write_bytes(path.read_bytes())
    with (tmp_path / "operations.jsonl").open("ab") as stream:
        stream.write(b"\n")
    with pytest.raises(ValueError, match="SHA-256"):
        report.verify(tmp_path)


@pytest.fixture(scope="module")
def source():
    return report.read_archive(report.ARCHIVE)[0]


def test_wrong_warmup_decision_rejected(source):
    rows = deepcopy(source["operations.jsonl"])
    warm = next(row for row in rows if row["event"] == "warmup_block_result" and row["block"] == 2)
    warm["stabilized"] = True
    with pytest.raises(ValueError, match="Warmup decision mismatch"):
        report.verify_operations(rows)


def test_wrong_cpu_counter_rejected(source):
    rows = deepcopy(source["admission.jsonl"])
    rows[1]["state"]["cpu_raw_end"][0] += 1_000_000
    calls, *_ = report.verify_operations(source["operations.jsonl"])
    with pytest.raises(ValueError, match="CPU reading or outcome mismatch"):
        report.verify_admission(rows, source["preliminary.json"], calls)


def test_call_before_ready_rejected(source):
    calls, *_ = report.verify_operations(source["operations.jsonl"])
    calls[0]["start"] = source["preliminary.json"]["finished_utc"]
    with pytest.raises(ValueError, match="Call before READY"):
        report.verify_admission(source["admission.jsonl"], source["preliminary.json"], calls)

def test_supplemental_figures_and_shell_transcript(result):
    from PIL import Image
    import hashlib

    folder = report.ARCHIVE.parent
    manifest = json.loads((folder / "supplemental-manifest.json").read_bytes())
    assert result["shell_transcript"]["shell_exit_code"] == 0
    assert result["shell_transcript"]["sha256"] == manifest["transcript"]["sha256"]
    assert {row["view"] for row in manifest["figures"]} == {"conditions", "series"}
    for row in manifest["figures"]:
        image_path = folder / row["file"]
        assert hashlib.sha256(image_path.read_bytes()).hexdigest() == row["sha256"]
        with Image.open(image_path) as image:
            assert image.format == row["format"] and image.size == (row["width_px"], row["height_px"])
            image.verify()


def test_nonzero_shell_exit_rejected_even_with_updated_checksum(tmp_path, source):
    import hashlib

    folder = report.ARCHIVE.parent
    manifest = json.loads((folder / "supplemental-manifest.json").read_bytes())
    row = manifest["transcript"]
    raw = (folder / row["file"]).read_bytes()
    decoded = raw.decode("utf-8-sig")
    altered = decoded.replace("$LASTEXITCODE" + ("\r\n" if "\r\n" in decoded else "\n") + "0",
                              "$LASTEXITCODE\n1").encode("utf-8")
    assert b"$LASTEXITCODE\n1" in altered
    row.update(size_bytes=len(altered), sha256=hashlib.sha256(altered).hexdigest())
    (tmp_path / row["file"]).write_bytes(altered)
    (tmp_path / "supplemental-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="Transcript exit code mismatch"):
        report.verify_transcript(tmp_path / "baseline", source["conditions.json"])
