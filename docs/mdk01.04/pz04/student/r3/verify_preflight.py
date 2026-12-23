"""Read historical evidence only. No imports of application or measurement code."""
import ast
from datetime import datetime
import hashlib
import json
from pathlib import Path

SHA='d9ca714364983c4de7d935881936972a7c64757ee289e67ab7ab07191e8b4670'
EXPERIMENT='2a2bdfb3694fd89a8802b26484abb7dca743044e'


def require(value,message):
    if not value: raise ValueError(message)


def verify(root):
    root=Path(root);e=root/'evidence'
    raw=(e/'preflight/preflight-20261222-powershell.md').read_bytes()
    require(len(raw)==29593 and hashlib.sha256(raw).hexdigest()==SHA,'Original checksum mismatch')
    text=raw.decode('utf-8');start=text.index('{',text.index('--check-only --idle-seconds 30'))
    pre,length=json.JSONDecoder().raw_decode(text[start:])
    require(pre==json.loads((e/'preflight/preflight-20261222-extracted.json').read_text(encoding='utf-8')),'Derived JSON mismatch')
    manifest=json.loads((e/'preflight-manifest.json').read_text())
    require(manifest['extraction']['json_start_byte']==len(text[:start].encode()) and
            manifest['extraction']['json_length_bytes']==len(text[start:start+length].encode()),'Extraction span mismatch')
    for f in manifest['files']:
        value=(e/f['path']).read_bytes()
        require(hashlib.sha256(value).hexdigest()==f['sha256'] and len(value)==f['size_bytes'],'Manifest mismatch')
    session=e/'sessions/20261222-142247-534'
    meta=json.loads((session/'conditions.json').read_text());status=json.loads((session/'status.json').read_text())
    pm=pre['metadata'];shared=set(pm)&set(meta)
    require(len(shared)==32 and set(meta)-set(pm)=={'session_id','storage_isolated','volume'} and not set(pm)-set(meta),'Unexpected fields')
    matched=sorted(shared-{'created_utc','idle_seconds'})
    require(all(pm[k]==meta[k] for k in matched),'Metadata mismatch')
    require(pm['protocol']=='r3-io-v1' and pm['code_commit']==EXPERIMENT and not pm['errors']
            and pm['idle_seconds']==30 and meta['idle_seconds']==5,'Wrong code/protocol')
    checks=pre['checks'];finished=[r for r in checks if r['event']=='probe_result']
    require(len(checks)==4 and [r['status'] for r in finished]==['BUSY','READY']
            and [r['checks'] for r in finished]==[1,2] and pre['ready'] is True
            and pre['admission']=={k:v for k,v in finished[-1].items() if k not in ('event','utc')},'Unexpected admission events')
    for event in finished:
        s=event['state']
        for state in (s,s['initial_resources']):
            require(state['ram_bytes']>=pm['ram_min'] and state['free_bytes']>=pm['free_space_min']
                    and state['ac_online'] is True and state['power_scheme']==pm['power_scheme'],'Resource condition failed')
        a,b=s['disk_raw_start'],s['disk_raw_end']
        period=(b['Timestamp_PerfTime']-a['Timestamp_PerfTime'])/b['Frequency_PerfTime']
        speed=sum(b[k]-a[k] for k in ('DiskReadBytesPersec','DiskWriteBytesPersec'))/period
        require(abs(speed-s['disk_bytes_s'])<1e-8,'Disk counter mismatch')
        ready=s['cpu_percent']<=pm['cpu_max'] and speed<=pm['disk_bytes_s_max']
        require(ready==(event['status']=='READY'),'Admission classification mismatch')
    end=finished[-1]['utc'];gap=(datetime.fromisoformat(status['started_utc'])-datetime.fromisoformat(end)).total_seconds()
    require(gap>0,'Invalid chronology')
    i=text.index('{',text.index('--out $Run --idle-seconds 5',start+length))
    completion,_=json.JSONDecoder().raw_decode(text[i:])
    require(completion==status and '20261222-142247-534' in text,'Console/session mismatch')
    # Volume is proven by historical code, NOT by inserting a missing JSON field.
    raw_code=(e/'preflight/historical-runner.py.txt').read_bytes()
    blob=hashlib.sha1(b'blob '+str(len(raw_code)).encode()+b'\0'+raw_code).hexdigest()
    require(blob==manifest['historical_code']['git_blob'] and manifest['historical_code']['commit']==EXPERIMENT,'Historical code blob mismatch')
    source=raw_code.decode('utf-8')
    main=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=='main')
    volumes=[n.args[1].value for n in ast.walk(main) if isinstance(n,ast.Call) and isinstance(n.func,ast.Name)
             and n.func.id=='snapshot' and len(n.args)>1 and isinstance(n.args[1],ast.Constant)]
    require(len(volumes)==1 and volumes[0].replace('\\','')=='D:','Historical volume proof failed')
    state=finished[-1]['state']
    return dict(status='PASS',source_sha256=SHA,source_size_bytes=len(raw),experiment_commit=EXPERIMENT,
                common_fields=32,matched_fields=matched,expected_differences=['created_utc','idle_seconds'],
                session_only_fields=['session_id','storage_isolated','volume'],volume_basis='Historical main() AST snapshot argument; no field added to original JSON',
                historical_volume='D:',preflight_statuses=['BUSY','READY'],ready=True,completed_utc=end,
                session_started_utc=status['started_utc'],gap_seconds=gap,cpu_percent=state['cpu_percent'],
                ram_bytes=state['ram_bytes'],disk_bytes_s=state['disk_bytes_s'],separate_intr_session_probes=58)


if __name__=='__main__':
    print(json.dumps(verify(Path(__file__).resolve().parent),indent=2))
