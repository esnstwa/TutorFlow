"""Read-only evidence checks; never run the password workload."""
import hashlib
import json
from pathlib import Path
import runpy
import shutil

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / 'docs/mdk01.04/pz04/student/r2'
SESSION = REPORT / 'evidence/successful-sessions/20261221-165202-030'
FUNCTIONS = runpy.run_path(str(REPORT / 'report_results.py'))


def test_independent_recalculation_of_published_session():
    result = FUNCTIONS['verify_session'](SESSION)
    assert [len(result['phases'][p]) for p in ('correctness', 'warmup', 'main')] == [6, 12, 36]
    assert result['admission_statuses'] == {'READY': 54, 'CPU_BUSY': 2}
    assert result['all_ranges_separated'] is True
    best = min(result['rows'], key=lambda row: row['median_s'])
    assert best['variant'] == 'parallel-4'
    assert best['median_s'] == pytest.approx(2.24808705)
    assert best['speedup'] == pytest.approx(1.679689316301164)


@pytest.mark.parametrize('change', ['vector', 'summary', 'csv', 'probe'])
def test_verifier_rejects_modified_evidence(tmp_path, change):
    copied = tmp_path / 'session'
    shutil.copytree(SESSION, copied)
    if change == 'csv':
        path = copied / 'summary.csv'
        text = path.read_text(encoding='utf-8')
        assert '1.679689316301164' in text
        path.write_text(text.replace('1.679689316301164', '0'), encoding='utf-8')
    elif change == 'summary':
        path = copied / 'summary.json'
        rows = json.loads(path.read_text(encoding='utf-8'))
        rows[3]['median_s'] += 1
        path.write_text(json.dumps(rows), encoding='utf-8')
    else:
        path = copied / ('main.jsonl' if change == 'vector' else 'admission.jsonl')
        rows = [json.loads(s) for s in path.read_text(encoding='utf-8').splitlines()]
        if change == 'vector':
            next(r for r in rows if r['event'] == 'result')['result'][0] = False
        else:
            next(r for r in rows if r.get('status') == 'CPU_BUSY')['status'] = 'READY'
        path.write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
    with pytest.raises(ValueError):
        FUNCTIONS['verify_session'](copied)


def test_terminal_views_leave_all_source_bytes_unchanged(capsys):
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in SESSION.iterdir()}
    result = FUNCTIONS['verify_session'](SESSION)
    for view in ('series', 'calculations'):
        FUNCTIONS['render'](result, view)
    text = capsys.readouterr().out
    assert 'VERIFY PASS' in text and '2.24808705' in text
    assert before == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in SESSION.iterdir()}
