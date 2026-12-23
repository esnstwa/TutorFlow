"""Verification of saved evidence only; never execute storage or delays."""
import hashlib
import json
from pathlib import Path
import runpy
import shutil

import pytest

ROOT=Path(__file__).resolve().parents[1]/'docs/mdk01.04/pz04/student/r3'
SESSION=ROOT/'evidence/sessions/20261222-142247-534'
REPORT=runpy.run_path(str(ROOT/'report_results.py'))


def test_independent_recalculation():
    result=REPORT['verify_session'](SESSION)
    assert [len(result['phases'][p]) for p in ('correctness','warmup','main')]==[5,10,25]
    assert len(result['probes'])==58 and sum(p['status']=='BUSY' for p in result['probes'])==18
    assert list(result['busy_by_variant'].values())==[2,6,0,0,10]
    assert sum(p['separated'] for p in result['pairs'])==9
    assert result['rows'][1]['comparison']=='difference not established'
    assert result['rows'][-1]['speedup']==pytest.approx(6.919555353249931)


@pytest.mark.parametrize('change',['vector','identity','summary','csv','probe','input'])
def test_corrupt_evidence_is_rejected(tmp_path,change):
    copied=tmp_path/'session';shutil.copytree(SESSION,copied)
    if change=='csv':
        path=copied/'summary.csv';text=path.read_text(encoding='utf-8')
        assert '6.919555353249931' in text
        path.write_text(text.replace('6.919555353249931','0'),encoding='utf-8')
    elif change in ('summary','input'):
        path=copied/('summary.json' if change=='summary' else 'input-manifest.json')
        data=json.loads(path.read_text(encoding='utf-8'))
        if change=='summary': data[2]['cpu_seconds'][0]+=1
        else: data[0]['sha256']='wrong'
        path.write_text(json.dumps(data),encoding='utf-8')
    else:
        path=copied/('admission.jsonl' if change=='probe' else 'main.jsonl')
        data=[json.loads(s) for s in path.read_text(encoding='utf-8').splitlines()]
        if change=='probe': next(p for p in data if p.get('status')=='BUSY')['status']='READY'
        elif change=='vector': data[1]['normalized'][0]['size']+=1
        else: data[1]['conditions_sha256']='wrong'
        path.write_text('\n'.join(json.dumps(r) for r in data)+'\n',encoding='utf-8')
    with pytest.raises(ValueError): REPORT['verify_session'](copied)


def test_display_keeps_all_nine_files_unchanged(capsys):
    before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in SESSION.iterdir()}
    result=REPORT['verify_session'](SESSION)
    REPORT['render'](result,'series');REPORT['render'](result,'calculations')
    output=capsys.readouterr().out
    assert 'VERIFY PASS' in output and '0.7445281' in output and '40.59s' in output
    assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in SESSION.iterdir()}
