"""Historical evidence validation, not a new admission or benchmark."""
import hashlib
import json
from pathlib import Path
import runpy
import shutil

import pytest

ROOT=Path(__file__).resolve().parents[1]/'docs/mdk01.04/pz04/student/r2'
FUNCTIONS=runpy.run_path(str(ROOT/'verify_preflight.py'))


def test_historical_preflight_matches_session_and_is_readonly():
    paths=list((ROOT/'evidence/preflight').iterdir())
    before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    result=FUNCTIONS['verify'](ROOT)
    assert result['status']=='PASS' and result['gap_seconds']==18.502466
    assert result['preflight_probe_count']==1 and result['intr_session_probe_count']==56
    assert len(result['matched_metadata_fields'])==29
    assert before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


@pytest.mark.parametrize('change',['original','extracted','session','chronology'])
def test_modified_historical_evidence_is_rejected(tmp_path,change):
    copied=tmp_path/'r2';shutil.copytree(ROOT/'evidence',copied/'evidence')
    e=copied/'evidence'
    if change=='original':
        path=e/'preflight/preflight-20261221-powershell.md'
        path.write_bytes(path.read_bytes()+b'changed')
    elif change=='extracted':
        path=e/'preflight/preflight-20261221-extracted.json'
        d=json.loads(path.read_text(encoding='utf-8'));d['ready']=False
        path.write_text(json.dumps(d),encoding='utf-8')
    else:
        folder=e/'successful-sessions/20261221-165202-030'
        path=folder/('conditions.json' if change=='session' else 'status.json')
        d=json.loads(path.read_text(encoding='utf-8'))
        if change=='session': d['input_sha256']='wrong'
        else: d['started_utc']='2026-12-21T13:50:00+00:00'
        path.write_text(json.dumps(d),encoding='utf-8')
    with pytest.raises(ValueError): FUNCTIONS['verify'](copied)
