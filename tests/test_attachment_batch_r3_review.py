"""Historical evidence and unchanged measured-path checks; no new experiment."""
import ast
import hashlib
import json
from pathlib import Path
import runpy
import shutil

import pytest

REPO=Path(__file__).resolve().parents[1]
ROOT=REPO/'docs/mdk01.04/pz04/student/r3'
CHECK=runpy.run_path(str(ROOT/'verify_preflight.py'))['verify']


def test_historical_preflight():
    result=CHECK(ROOT)
    assert result['status']=='PASS' and result['gap_seconds']==14.738835
    assert len(result['matched_fields'])==30 and result['historical_volume']=='D:'


@pytest.mark.parametrize('change',['source','derived','session'])
def test_preflight_modification_is_rejected(tmp_path,change):
    target=tmp_path/'r3';shutil.copytree(ROOT/'evidence',target/'evidence')
    e=target/'evidence'
    if change=='source':
        p=e/'preflight/preflight-20261222-powershell.md';p.write_bytes(p.read_bytes()+b'changed')
    elif change=='derived':
        p=e/'preflight/preflight-20261222-extracted.json';d=json.loads(p.read_text());d['ready']=False;p.write_text(json.dumps(d))
    else:
        p=e/'sessions/20261222-142247-534/conditions.json';d=json.loads(p.read_text());d['input_sha256']='wrong';p.write_text(json.dumps(d))
    with pytest.raises(ValueError):CHECK(target)


def test_measured_functions_unchanged_from_registered_ast():
    proof=json.loads((ROOT/'evidence/review-isolation/compatibility.json').read_text())
    for record in proof['functions']:
        module=ast.parse((REPO/record['file']).read_text(encoding='utf-8'))
        node=next(n for n in ast.walk(module) if isinstance(n,ast.FunctionDef) and n.name==record['function'])
        value=hashlib.sha256(ast.dump(node,include_attributes=False).encode()).hexdigest()
        assert value==record['ast_sha256'],record['function']
