import json
from pathlib import Path
from threading import Event, Lock, Thread

import pytest

from experiments import attachment_batch_r3 as b
from experiments import attachment_batch_r3_run as r


def small():
    return tuple(b.Case(i,f'answer-{i}.bin','application/octet-stream',(bytes([i]),b'abc')) for i in range(3))


def good():
    return dict(ram_bytes=r.RAM_MIN,free_bytes=r.SPACE_MIN,ac_online=True,power_scheme=r.POWER,
                cpu_percent=1.,disk_bytes_s=0.)


def test_fixed_input_manifest_is_deterministic():
    cases=b.prepare()
    assert len(cases)==40 and sum(sum(map(len,c.blocks)) for c in cases)==10*1024**2
    assert all(len(c.blocks)==4 and all(len(x)==65536 for x in c.blocks) for c in cases)
    assert b.manifest(cases)==b.manifest(b.prepare())
    assert r.digest(b.manifest(cases))==r.INPUT_SHA256
    assert len({c['sha256'] for c in b.manifest(cases)})==40


def test_real_storage_both_models_same_bytes_and_closed_files(tmp_path,monkeypatch):
    from app.core.config import settings
    original=settings.file_storage_path
    root=tmp_path/'storage';root.mkdir()
    opened=[];lock=Lock();real=Path.open
    def observe(path,mode='r',*args,**kwargs):
        value=real(path,mode,*args,**kwargs)
        if mode=='xb':
            with lock: opened.append(value)
        return value
    monkeypatch.setattr(Path,'open',observe)
    with b.storage_scope(root):
        baseline=b.verify(b.sequential(small(),worker=lambda c:b.save_one(c,delay=0)),small(),root)
        assert all(f.closed for f in opened);b.cleanup(root)
        for k in (1,2,4,8):
            result=b.concurrent(small(),workers=k,worker=lambda c:b.save_one(c,delay=0))
            assert b.verify(result,small(),root)==baseline
            assert all(f.closed for f in opened);b.cleanup(root)
    assert settings.file_storage_path==original and not list(root.iterdir())


def test_thread_limit_bounded_submission_order_and_join():
    cases=tuple(b.Case(i,'a.bin','application/octet-stream',(b'a',)) for i in range(8))
    lock=Lock();release=Event();started=Event();active=[0];peak=[0];calls=[];output=[]
    def worker(c):
        with lock:
            active[0]+=1;peak[0]=max(peak[0],active[0]);calls.append(c.index)
            if active[0]==2: started.set()
        assert release.wait(5)
        with lock: active[0]-=1
        return c.index,c.index
    thread=Thread(target=lambda:output.extend(b.concurrent(cases,workers=2,worker=worker)))
    thread.start()
    try:
        assert started.wait(5)
        assert len(calls)==2  # No next operation before a slot is released.
    finally: release.set();thread.join(5)
    assert not thread.is_alive() and peak[0]==2 and active[0]==0
    assert output==[(i,i) for i in range(8)]


def test_failure_closes_real_file_and_joins_other_worker(tmp_path,monkeypatch):
    from app.student import attachment_storage as storage
    from app.core.config import settings
    root=tmp_path/'storage';root.mkdir();original=settings.file_storage_path
    real=Path.open;opened=[];lock=Lock()
    def observe(path,mode='r',*args,**kwargs):
        value=real(path,mode,*args,**kwargs)
        if mode=='xb':
            with lock: opened.append(value)
        return value
    monkeypatch.setattr(Path,'open',observe)
    failure=OSError('synthetic source failure')
    real_store=storage.store_student_attachment
    async def failing(name,chunks,*,mime_type):
        if name=='answer-0.bin':
            async def source():
                yield b'abc'
                raise failure
            chunks=source()
        return await real_store(name,chunks,mime_type=mime_type)
    monkeypatch.setattr(storage,'store_student_attachment',failing)
    with pytest.raises(OSError) as exc:
        with b.storage_scope(root):
            try: b.concurrent(small(),workers=2,worker=lambda c:b.save_one(c,delay=0))
            finally:
                assert opened and all(f.closed for f in opened)
                b.cleanup(root)
    assert exc.value is failure and settings.file_storage_path==original
    assert not list(root.iterdir())


def test_invalid_scope_cannot_use_configured_storage(tmp_path):
    from app.core.config import settings
    saved=settings.file_storage_path
    settings.file_storage_path=str(tmp_path)
    try:
        with pytest.raises(ValueError):
            with b.storage_scope(tmp_path): pass
    finally: settings.file_storage_path=saved


def test_verification_rejects_modified_file(tmp_path):
    root=tmp_path/'storage';root.mkdir()
    with b.storage_scope(root):
        results=b.sequential(small(),worker=lambda c:b.save_one(c,delay=0))
        Path(results[0][1].storage_path).write_bytes(b'changed')
        with pytest.raises(AssertionError): b.verify(results,small(),root)
        b.cleanup(root)


@pytest.mark.parametrize('bad',[0,3,True,12])
def test_invalid_concurrency(bad):
    with pytest.raises(ValueError): b.concurrent(small(),workers=bad)


def test_admission_retries_cpu_and_disk_and_preserves_every_probe():
    clock=[0.];events=[];values=iter([(8.,0.),(1.,r.DISK_MAX+1),(5.,r.DISK_MAX)])
    def probe(seconds):
        clock[0]+=seconds
        cpu,disk=next(values)
        return dict(good(),cpu_percent=cpu,disk_bytes_s=disk)
    result=r.admission(probe,5,events.append,monotonic=lambda:clock[0])
    assert result['status']=='READY' and result['checks']==3 and result['elapsed_s']==15
    assert [x['status'] for x in events if x['event']=='probe_result']==['BUSY','BUSY','READY']


@pytest.mark.parametrize('change',[{'ram_bytes':0},{'free_bytes':0},{'ac_online':False},{'power_scheme':'other'}])
def test_hard_failures_do_not_wait(change):
    result=r.admission(lambda _:dict(good(),**change),5,lambda _:None)
    assert result['status']=='CONDITION_FAILED' and result['checks']==1


def test_timeout_and_probe_error():
    tick=[0.];events=[]
    def probe(seconds): tick[0]+=seconds;return dict(good(),cpu_percent=6.)
    result=r.admission(probe,5,events.append,monotonic=lambda:tick[0])
    assert result['status']=='ADMISSION_TIMEOUT' and tick[0]==120 and result['checks']==24
    assert events[-1]['event']=='admission_end'
    def broken(_): raise OSError('counter unavailable')
    assert r.admission(broken,5,events.append)['status']=='PROBE_ERROR'


class Controlled:
    def __init__(self): self.tick=0;self.cpu=0;self.calls=[]
    def execute(self,v,cases):
        self.calls.append(v)
        self.tick+=1000000000 if v=='sequential' else 2000000000/int(v.split('-')[1])
        self.cpu+=10000000
        return []
    def probe(self,seconds): self.tick+=99000000000;return good()
    def metadata(self):
        inputs=b.manifest(small())
        return dict(errors=[],idle_seconds=5,input_manifest=inputs,expected_results=[dict(**i,previewable=False) for i in inputs],file_count=3,total_bytes=sum(i['size'] for i in inputs))
    def run(self,out,**kwargs):
        m=self.metadata()
        return r.run(out,m,small(),execute=kwargs.pop('execute',self.execute),verify=kwargs.pop('verify',lambda *args:m['expected_results']),
                     probe=kwargs.pop('probe',self.probe),after=kwargs.pop('after',good),wall=lambda:int(self.tick),cpu=lambda:self.cpu,**kwargs)


def test_schedule_timing_statistics_and_readonly_recalculation(tmp_path):
    out=tmp_path/'session';driver=Controlled()
    assert driver.run(out)['status']=='COMPLETED'
    assert len(driver.calls)==40  # 5 correctness + 10 warmup + 25 main.
    rows=json.loads((out/'summary.json').read_text())
    assert rows[0]['median_s']==1 and rows[1]['median_s']==2
    assert rows[-1]['speedup']==4 and rows[-1]['efficiency']==.5
    assert rows[-1]['files_s']==12
    assert all(sorted(r.order(i).index(v) for i in range(5))==list(range(5)) for v in b.VARIANTS)
    raw=[json.loads(s) for s in (out/'main.jsonl').read_text().splitlines()]
    m=json.loads((out/'conditions.json').read_text())
    assert r.summarize(raw,m)==rows
    assert all(x['cleanup_empty'] for x in raw if x['event']=='result')
    for mode in ('missing','failed','mixed'):
        altered=json.loads(json.dumps(raw))
        if mode=='missing': altered.pop()
        elif mode=='failed': altered[1]['status']='FAILED'
        else: altered[1]['session_id']='another'
        with pytest.raises(ValueError): r.summarize(altered,m)


@pytest.mark.parametrize('fault',['exception','wrong_result','postcondition','unstable'])
def test_failure_is_preserved_and_settings_restored(tmp_path,fault):
    from app.core.config import settings
    original=settings.file_storage_path
    out=tmp_path/fault;driver=Controlled()
    def execute(v,cases):
        value=driver.execute(v,cases)
        if fault=='exception': raise OSError('controlled error')
        if fault=='unstable': driver.tick+=100000000000//len(driver.calls)
        return value
    def verify(*args):
        if fault=='wrong_result': raise AssertionError('bytes differ')
        return driver.metadata()['expected_results']
    state=driver.run(out,execute=execute,verify=verify,after=lambda:dict(good(),free_bytes=0) if fault=='postcondition' else good())
    assert state['status']=='FAILED' and state['storage_empty']
    assert not (out/'summary.json').exists() and settings.file_storage_path==original
    assert list(out.glob('*.jsonl'))


def test_warmup_and_variability_and_cpu_ratio(tmp_path):
    driver=Controlled();out=tmp_path/'stats';driver.run(out)
    m=json.loads((out/'conditions.json').read_text())
    raw=[json.loads(s) for s in (out/'main.jsonl').read_text().splitlines()]
    for row in raw:
        if row['event']=='result' and row['variant']=='concurrent-2':
            row['wall_ns']=(.9+row['round']*.1)*1e9
            row['cpu_ns']=2*row['wall_ns']  # Process CPU may exceed wall on several threads.
    row=r.summarize(raw,m)[2]
    assert row['median_s']==pytest.approx(1.1) and row['relative_range']==pytest.approx(.4/1.1)
    assert row['comparison']=='difference not established' and row['cpu_to_wall']==[2]*5


def test_check_only_cannot_execute_work(monkeypatch,capsys,tmp_path):
    monkeypatch.setattr(r,'metadata',lambda *args:{'errors':[]})
    monkeypatch.setattr(r,'snapshot',lambda *args:good())
    monkeypatch.setattr(r,'run',lambda *args:pytest.fail('Unexpected workload'))
    monkeypatch.setattr(r.sys,'argv',['r3','--check-only','--target-path',str(tmp_path/'session')])
    assert r.main()==0 and json.loads(capsys.readouterr().out)['ready']


def test_timeout_keeps_failed_session_without_any_operation(tmp_path):
    driver=Controlled();out=tmp_path/'timeout';tick=[0.]
    def probe(seconds): tick[0]+=seconds;return dict(good(),disk_bytes_s=r.DISK_MAX+1)
    assert driver.run(out,probe=probe,monotonic=lambda:tick[0])['status']=='FAILED'
    assert not driver.calls and not (out/'summary.json').exists()
    records=[json.loads(s) for s in (out/'admission.jsonl').read_text().splitlines()]
    assert records[-1]['status']=='ADMISSION_TIMEOUT'


def test_metadata_failure_and_existing_session_are_not_hidden(tmp_path):
    out=tmp_path/'metadata';driver=Controlled();meta=driver.metadata();meta['errors']=['wrong version']
    state=r.run(out,meta,small(),execute=lambda *args:pytest.fail('Unexpected work'))
    assert state['status']=='FAILED' and (out/'conditions.json').exists()
    before=(out/'status.json').read_bytes()
    with pytest.raises(FileExistsError): driver.run(out)
    assert (out/'status.json').read_bytes()==before


def test_scope_does_not_touch_configured_files(tmp_path):
    from app.core.config import settings
    original=settings.file_storage_path
    configured=tmp_path/'configured';configured.mkdir();marker=configured/'previous.bin';marker.write_bytes(b'old')
    root=tmp_path/'isolated';root.mkdir()
    settings.file_storage_path=str(configured)
    try:
        with b.storage_scope(root):
            b.sequential(small(),worker=lambda c:b.save_one(c,delay=0));b.cleanup(root)
        assert marker.read_bytes()==b'old' and settings.file_storage_path==str(configured)
    finally: settings.file_storage_path=original


@pytest.mark.parametrize('relation',['equal','inside','contains','relative'])
def test_session_overlap_rejected_before_any_write(tmp_path,monkeypatch,relation):
    from app.core.config import settings
    configured=tmp_path/'configured';configured.mkdir()
    marker=configured/'previous.bin';marker.write_bytes(b'preserved')
    if relation=='equal': target=configured
    elif relation=='inside': target=configured/'new'
    elif relation=='contains': target=tmp_path
    else:
        monkeypatch.chdir(tmp_path)
        target=Path('configured/../configured/new')
    monkeypatch.setattr(settings,'file_storage_path',str(configured))
    if relation=='relative':
        monkeypatch.setattr(settings,'file_storage_path','configured')
    before=sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob('*'))
    with monkeypatch.context() as guarded:
        guarded.setattr(Path,'mkdir',lambda *a,**k:pytest.fail('mkdir before rejection'))
        guarded.setattr(Path,'write_text',lambda *a,**k:pytest.fail('write before rejection'))
        with pytest.raises(ValueError,match='disjoint'): Controlled().run(target)
    assert before==sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob('*'))
    assert marker.read_bytes()==b'preserved'


@pytest.mark.parametrize('kind',['symlink','junction'])
def test_reparse_alias_overlap_is_rejected(tmp_path,monkeypatch,kind):
    import os
    import subprocess
    from app.core.config import settings
    configured=tmp_path/'configured';configured.mkdir();marker=configured/'previous.bin';marker.write_bytes(b'old')
    alias=tmp_path/'alias'
    if kind=='symlink':
        try: alias.symlink_to(configured,target_is_directory=True)
        except OSError as error: pytest.skip('Directory symlink unavailable: '+str(error))
    else:
        if os.name!='nt': pytest.skip('Windows junction only')
        result=subprocess.run(['cmd','/c','mklink','/J',str(alias),str(configured)],capture_output=True)
        assert result.returncode==0
    monkeypatch.setattr(settings,'file_storage_path',str(configured))
    with pytest.raises(ValueError,match='disjoint'): Controlled().run(alias/'new')
    assert not (configured/'new').exists() and marker.read_bytes()==b'old'
    monkeypatch.setattr(settings,'file_storage_path',str(alias))
    with pytest.raises(ValueError,match='disjoint'): Controlled().run(configured/'new')
    assert not (configured/'new').exists()


def test_similar_neighbor_is_allowed_and_target_volume_is_shared(tmp_path,monkeypatch,capsys):
    from app.core.config import settings
    configured=tmp_path/'uploads';configured.mkdir();marker=configured/'previous.bin';marker.write_bytes(b'old')
    monkeypatch.setattr(settings,'file_storage_path',str(configured))
    target=tmp_path/'uploads-other'/'session';observed=[]
    monkeypatch.setattr(r,'metadata',lambda *a:{'errors':[]})
    monkeypatch.setattr(r,'snapshot',lambda seconds,volume:(observed.append(volume) or good()))
    monkeypatch.setattr(r.sys,'argv',['r3','--check-only','--target-path',str(target)])
    assert r.main()==0
    output=json.loads(capsys.readouterr().out)
    assert observed==[target.resolve().anchor] and output['metadata']['target_path']==str(target.resolve())
    assert not target.exists()  # check-only does not create even an allowed target.
    assert Controlled().run(target)['status']=='COMPLETED'
    assert marker.read_bytes()==b'old' and settings.file_storage_path==str(configured)


def test_unsafe_cli_target_rejected_without_writing(tmp_path,monkeypatch):
    from app.core.config import settings
    configured=tmp_path/'configured';configured.mkdir()
    monkeypatch.setattr(settings,'file_storage_path',str(configured))
    for args in (['--out',str(configured/'new')],['--check-only','--target-path',str(configured/'new')]):
        monkeypatch.setattr(r.sys,'argv',['r3',*args])
        with pytest.raises(SystemExit) as exc: r.main()
        assert exc.value.code==2 and not list(configured.iterdir())


def test_missing_configured_descendant_rejected_without_creating_parent(tmp_path,monkeypatch):
    from app.core.config import settings
    target=tmp_path/'new-session'
    monkeypatch.setattr(settings,'file_storage_path',str(target/'future-uploads'))
    with pytest.raises(ValueError,match='disjoint'):Controlled().run(target)
    assert not target.exists()
