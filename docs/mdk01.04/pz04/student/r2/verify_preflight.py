"""Read-only validation of historical preflight evidence; never runs a probe."""
from datetime import datetime
import hashlib
import json
from pathlib import Path

SOURCE_SHA256='46803f36b0e1ec59129821f8d8b26a9fb2b89127e70e2957029ba013d697073c'
EXPERIMENT='e9d49c847ca4bc234c2d7824bdc70e17e7b0cae2'
SESSION='20261221-165202-030'


def require(value,message):
    if not value:
        raise ValueError(message)


def verify(root):
    root=Path(root)
    evidence=root/'evidence'
    raw=(evidence/'preflight/preflight-20261221-powershell.md').read_bytes()
    require(hashlib.sha256(raw).hexdigest()==SOURCE_SHA256,'Original output checksum mismatch')
    text=raw.decode('utf-8')
    marker='--check-only --idle-seconds 30'
    start=text.index('{',text.index(marker))
    pre,length=json.JSONDecoder().raw_decode(text[start:])
    extracted=json.loads((evidence/'preflight/preflight-20261221-extracted.json').read_text(encoding='utf-8'))
    require(pre==extracted,'Extracted JSON differs from original output')
    manifest=json.loads((evidence/'preflight-manifest.json').read_text(encoding='utf-8'))
    for f in manifest['files']:
        content=(evidence/f['path']).read_bytes()
        require(hashlib.sha256(content).hexdigest()==f['sha256'] and len(content)==f['size_bytes'],'Manifest mismatch')
    span=manifest['extraction']
    require(span['json_start_byte']==len(text[:start].encode('utf-8'))
            and span['json_length_bytes']==len(text[start:start+length].encode('utf-8')),'Extraction span mismatch')
    session=evidence/'successful-sessions'/SESSION
    meta=json.loads((session/'conditions.json').read_text(encoding='utf-8'))
    status=json.loads((session/'status.json').read_text(encoding='utf-8'))
    pm=pre['metadata']
    excluded={'created_utc','idle_seconds','session_id'}
    require(set(pm)==set(meta)-{'session_id'},'Unexpected metadata keys')
    keys=sorted(set(pm)-excluded)
    require(all(pm[k]==meta[k] for k in keys),'Preflight/session metadata mismatch')
    require(pm['code_commit']==meta['code_commit']==EXPERIMENT and pm['protocol']=='r2-cpu-v2','Wrong code or protocol')
    require(pm['idle_seconds']==30 and meta['idle_seconds']==5 and not pm['errors'],'Wrong sampling windows')
    require(pre['ready'] is True and not pre['reasons'],'Preflight was not ready')
    checks=pre['admission_checks']
    require(len(checks)==2 and checks[0]['event']=='probe_started' and checks[0]['sample_seconds']==30
            and checks[1]['event']=='probe_result' and checks[1]['status']=='READY'
            and checks[0]['check']==checks[1]['check']==1 and not checks[1]['reasons'],'Wrong preflight event sequence')
    s=checks[1]['state']
    require(s==pre['probe'] and 0<=s['background_cpu_percent']<=5 and s['ram_bytes']>=pm['minimum_ram_bytes']
            and s['ac_online'] is True and s['power_scheme']==pm['power_scheme'],'Preflight condition failed')
    require(30<=checks[1]['elapsed_s']<=pm['cpu_wait_limit_s'],'Invalid preflight elapsed time')
    end=checks[1]['utc']  # probe.utc is the sampling start, not its completion.
    interval=(datetime.fromisoformat(status['started_utc'])-datetime.fromisoformat(end)).total_seconds()
    require(interval>0 and status['status']=='COMPLETED','Invalid chronology')
    run_command='--out $Run --idle-seconds 5'
    i=text.index('{',text.index(run_command,start+length))
    completed,_=json.JSONDecoder().raw_decode(text[i:])
    require(completed==status and 'D:\\TutorFlow-pz04-r2-runs\\'+SESSION in text,'Console/session identity mismatch')
    within=[json.loads(s) for s in (session/'admission.jsonl').read_text(encoding='utf-8').splitlines()]
    within=[r for r in within if r['event']=='probe_result']
    require(len(within)==56 and sum(r['status']=='READY' for r in within)==54
            and sum(r['status']=='CPU_BUSY' for r in within)==2,'Wrong intr_session counts')
    return dict(status='PASS',session=SESSION,source_sha256=SOURCE_SHA256,experiment_commit=EXPERIMENT,
                matched_metadata_fields=keys,allowed_differences=['created_utc','idle_seconds (30 vs 5)','session_id (session only)'],
                preflight_status='READY',ready=True,preflight_completed_utc=end,session_started_utc=status['started_utc'],
                gap_seconds=interval,cpu_percent=s['background_cpu_percent'],ram_bytes=s['ram_bytes'],
                ac_online=s['ac_online'],power_scheme=s['power_scheme'],preflight_probe_count=1,
                intr_session_probe_count=len(within),notes='Separate historical preflight; extracted JSON, no new execution')


if __name__=='__main__':
    print(json.dumps(verify(Path(__file__).resolve().parent),ensure_ascii=False,indent=2))
