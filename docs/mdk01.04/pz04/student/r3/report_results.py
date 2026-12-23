"""Read-only independent R3 verification and display; no application imports."""
import argparse
from collections import Counter
import csv
import hashlib
from itertools import combinations
import json
import math
from pathlib import Path
import statistics

VARIANTS = ('sequential','concurrent-1','concurrent-2','concurrent-4','concurrent-8')
FILES = {'conditions.json','input-manifest.json','status.json','correctness.jsonl',
         'warmup.jsonl','main.jsonl','admission.jsonl','summary.json','summary.csv'}


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=True,separators=(',',':')).encode()).hexdigest()


def verify_session(session):
    session=Path(session)
    require({p.name for p in session.iterdir() if p.is_file()}==FILES,'Expected nine session files')
    load=lambda name:json.loads((session/name).read_text(encoding='utf-8'))
    m,state,inputs=load('conditions.json'),load('status.json'),load('input-manifest.json')
    require(state['status']=='COMPLETED' and state['storage_empty'] is True and not m['errors'],'Incomplete session')
    require(not (session/'storage').exists() or not list((session/'storage').iterdir()),'Storage not empty')
    require((m['protocol'],m['file_count'],m['total_bytes'],m['blocks_per_file'],m['block_bytes'],m['delay_s'],m['main_rounds'])
            ==('r3-io-v1',40,10485760,4,65536,.025,5),'Unexpected workload')
    require((m['idle_seconds'],m['cpu_max'],m['disk_bytes_s_max'],m['ram_min'],m['free_space_min'],m['wait_limit_s'])
            ==(5,5,1048576,1073741824,1073741824,120),'Admission parameters changed')
    rebuilt=[]
    for i in range(40):
        payload=b''.join(hashlib.shake_256(f'TutorFlow-R3:{i}:{b}'.encode()).digest(65536) for b in range(4))
        rebuilt.append(dict(index=i,name=f'synthetic-{i:02}.bin',mime='application/octet-stream',size=262144,
                            sha256=hashlib.sha256(payload).hexdigest()))
    require(inputs==m['input_manifest']==rebuilt,'Input manifest mismatch')
    require(digest(inputs)==m['input_sha256']=='1294fc34d82c67a42d27a7db9a536d8980ac5458222d9beb683a933d7c5f9fcf','Input digest mismatch')
    expected=[dict(**i,previewable=False) for i in inputs]
    require(m['expected_results']==expected,'Expected vector mismatch')
    condition_digest=digest(m)

    def events(name):
        rows=[json.loads(line) for line in (session/(name+'.jsonl')).read_text(encoding='utf-8').splitlines()]
        require(all(r['session_id']==m['session_id'] and r['conditions_sha256']==condition_digest for r in rows),'Session identity/digest mismatch')
        return rows

    def hard(s):
        require(s['ram_bytes']>=m['ram_min'] and s['free_bytes']>=m['free_space_min']
                and s['ac_online'] is True and s['power_scheme']==m['power_scheme'],'Resource condition failed')

    phases={}
    for phase in ('correctness','warmup','main'):
        rows=events(phase)
        require(len(rows)%2==0,'Unfinished operation')
        results=[]
        for start,r in zip(rows[::2],rows[1::2]):
            require(start['event']=='started' and r['event']=='result'
                    and all(start[k]==r[k] for k in ('ordinal','phase','round','variant')),'Operation pairing mismatch')
            require(r['phase']==phase and r['status']=='PASS' and r['cleanup_empty'] is True
                    and r['normalized']==expected,'Normalized result/status mismatch')
            require(r['wall_ns'] is None and r['cpu_ns'] is None if phase=='correctness'
                    else type(r['wall_ns']) is int and r['wall_ns']>0 and type(r['cpu_ns']) is int and r['cpu_ns']>=0,'Invalid timing')
            hard(r['after'])
            results.append(r)
        require(len(results)%5==0,'Incomplete round')
        schedule=[(i,v) for i in range(len(results)//5) for v in VARIANTS[i%5:]+VARIANTS[:i%5]]
        require([(r['round'],r['variant']) for r in results]==schedule,'Cyclic order mismatch')
        phases[phase]=results
    require(len(phases['correctness'])==5 and len(phases['main'])==25 and 10<=len(phases['warmup'])<=30,'Wrong phase counts')
    operations=sum(phases.values(),[])
    require([r['ordinal'] for r in operations]==list(range(1,len(operations)+1)),'Ordinal mismatch')
    for v in VARIANTS:
        times=[r['wall_ns'] for r in phases['warmup'] if r['variant']==v]
        require(abs(times[-1]-times[-2])/times[-2]<=m['warmup_change'],'Warmup not stable')
    probes=events('admission')
    require(len(probes)%2==0,'Incomplete probe')
    complete=[]
    for start,r in zip(probes[::2],probes[1::2]):
        require(start['event']=='probe_started' and r['event']=='probe_result' and start['check']==r['checks']
                and all(start[k]==r[k] for k in ('ordinal','phase','round','variant')),'Probe pairing mismatch')
        s=r['state'];hard(s);hard(s['initial_resources'])
        a,b=s['disk_raw_start'],s['disk_raw_end']
        require(a['Frequency_PerfTime']==b['Frequency_PerfTime'] and b['Frequency_PerfTime']>0,'Disk frequency mismatch')
        period=(b['Timestamp_PerfTime']-a['Timestamp_PerfTime'])/b['Frequency_PerfTime']
        require(period>0,'Invalid disk interval')
        disk=sum(b[k]-a[k] for k in ('DiskReadBytesPersec','DiskWriteBytesPersec'))/period
        require(math.isclose(period,s['disk_interval_s'],rel_tol=1e-12)
                and math.isclose(disk,s['disk_bytes_s'],rel_tol=1e-12) and disk>=0,'Disk rate mismatch')
        require(0<=s['cpu_percent']<=100 and r['elapsed_s']<=120,'Invalid admission value')
        ready=s['cpu_percent']<=m['cpu_max'] and disk<=m['disk_bytes_s_max']
        require(r['status']==('READY' if ready else 'BUSY'),'Admission status mismatch')
        complete.append(r)
    require({r['ordinal'] for r in complete}=={r['ordinal'] for r in operations},'Probe ownership mismatch')
    for op in operations:
        group=[p for p in complete if p['ordinal']==op['ordinal']]
        require([p['checks'] for p in group]==list(range(1,len(group)+1))
                and all(p['status']=='BUSY' for p in group[:-1]) and group[-1]['status']=='READY'
                and all(all(p[k]==op[k] for k in ('phase','round','variant')) for p in group),'Admission sequence mismatch')
        require(op['admission']['state']==group[-1]['state']
                and op['admission']['checks']==len(group) and op['admission']['status']=='READY'
                and op['admission']['elapsed_s']==group[-1]['elapsed_s'],'Operation admission mismatch')

    saved=load('summary.json')
    with (session/'summary.csv').open(encoding='utf-8',newline='') as stream: csv_rows=list(csv.DictReader(stream))
    require([r['variant'] for r in saved]==list(VARIANTS)==[r['variant'] for r in csv_rows],'Summary variants mismatch')
    baseline=[r['wall_ns']/1e9 for r in phases['main'] if r['variant']=='sequential']
    rows=[]
    for v,stored,csv_row in zip(VARIANTS,saved,csv_rows):
        data=[r for r in phases['main'] if r['variant']==v]
        wall=[r['wall_ns']/1e9 for r in data];median=statistics.median(wall)
        k=None if v=='sequential' else int(v.split('-')[1]);speedup=statistics.median(baseline)/median
        separate=max(wall)<min(baseline) or max(baseline)<min(wall)
        row=dict(variant=v,workers=k,n=5,raw_seconds=wall,minimum_s=min(wall),median_s=median,maximum_s=max(wall),
                 relative_range=(max(wall)-min(wall))/median,files_s=40/median,mib_s=10/median,
                 cpu_seconds=[r['cpu_ns']/1e9 for r in data],cpu_to_wall=[r['cpu_ns']/r['wall_ns'] for r in data],
                 speedup=speedup,efficiency=speedup/(k or 1),comparison='baseline' if k is None else
                 'non-overlapping ranges' if separate else 'difference not established')
        for key,value in row.items():
            require(math.isclose(stored[key],value,rel_tol=1e-12,abs_tol=1e-12) if type(value) is float
                    else stored[key]==value,'Summary mismatch: '+key)
        for key,value in stored.items():
            if isinstance(value,list): continue
            require(math.isclose(float(csv_row[key]),value,rel_tol=1e-12,abs_tol=1e-12) if type(value) is float
                    else csv_row[key]==('' if value is None else str(value)),'CSV mismatch: '+key)
        rows.append(row)
    pairs=[dict(a=a['variant'],b=b['variant'],separated=a['maximum_s']<b['minimum_s'] or b['maximum_s']<a['minimum_s'])
           for a,b in combinations(rows,2)]
    busy=Counter(p['variant'] for p in complete if p['status']=='BUSY')
    return dict(session=session.name,metadata=m,status=state,phases=phases,rows=rows,probes=complete,
                conditions_sha256=condition_digest,pairs=pairs,busy_by_variant={v:busy[v] for v in VARIANTS})


def render(report,view):
    m=report['metadata'];ph=report['phases']
    print('READ-ONLY: сохранённые результаты; измерения не запускаются')
    print('Сессия:',report['session']);print('SHA эксперимента:',m['code_commit'])
    print(f"{m['protocol']} | Python {m['python']} | {m['os']}")
    print(f"{m['cpu']['Name']} | {m['cpu']['NumberOfCores']} ядер / {m['cpu']['NumberOfLogicalProcessors']} логических | AC, Balanced")
    print('40 x 256 KiB = 10 MiB; 4 x 64 KiB/file; artificial asyncio.sleep(0.025)/block')
    print('Реальный store_student_attachment; кэш включён; buffered write; без fsync/eviction')
    print('Input SHA256:',m['input_sha256'])
    n=sum(map(len,ph.values()));busy=sum(report['busy_by_variant'].values())
    print(f"{len(ph['correctness'])} correctness + {len(ph['warmup'])} warmup + {len(ph['main'])} main; {n} векторов; {40*n} сохранений")
    print(f"Допуск: {len(report['probes'])} проб, {n} READY/{busy} BUSY; ожидание вне таймера")
    if view=='series':
        print('Полный пакет; создание/join пула включены; проверка байтов и уборка вне таймера')
        print('Пять раундов с циклическим сдвигом; main times (s):')
        for row in report['rows']:
            print(f"{row['variant']:<13} "+' '.join(f'{v:10.7f}' for v in row['raw_seconds']))
        for v in VARIANTS:
            values=[r['wall_ns']/1e9 for r in ph['warmup'] if r['variant']==v]
            print(f'warmup {v:<13}: '+' / '.join(f'{t:.7f}' for t in values))
    else:
        print('variant        min(s)    med(s)    max(s)  range%    S      E%    file/s   MiB/s')
        for row in report['rows']:
            print(f"{row['variant']:<13} {row['minimum_s']:.7f} {row['median_s']:.7f} {row['maximum_s']:.7f} "
                  f"{row['relative_range']*100:6.2f} {row['speedup']:6.4f} {row['efficiency']*100:6.2f} {row['files_s']:7.2f} {row['mib_s']:7.2f}")
        print('variant       model T(s)/MiB/s    measured T(s)/MiB/s    CPU median(s)/CPU:wall median')
        for row in report['rows']:
            k=row['workers'] or 1
            print(f"{row['variant']:<13} {4/k:5.2f}/{2.5*k:5.2f}           {row['median_s']:.7f}/{row['mib_s']:.2f}"
                  f"             {statistics.median(row['cpu_seconds']):.6f}/{statistics.median(row['cpu_to_wall']):.3f}")
        best=min(report['rows'],key=lambda r:r['median_s'])
        print(f"Лучший проверенный: {best['variant']}; сокращение времени {(1-1/best['speedup'])*100:.2f}%")
        comparison='различие не установлено' if report['rows'][1]['comparison']=='difference not established' else 'диапазоны разделены'
        print(f"seq / concurrent-1: {comparison}; разделены {sum(p['separated'] for p in report['pairs'])} из 10 пар диапазонов")
        print('BUSY seq/k1/k2/k4/k8:', '/'.join(str(report['busy_by_variant'][v]) for v in VARIANTS))
        longest=max(r['admission']['elapsed_s'] for rows in ph.values() for r in rows)
        print(f'Максимальный допуск {longest:.2f}s; паузы могут менять охлаждение и кэш')
        print('Насыщение не установлено; не скорость диска/HTTP; CPU не измеряет отдельно ожидание')
    print('VERIFY PASS: вход/условия/векторы/порядок/допуск/JSON/CSV/cleanup; COMPLETED')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--session',type=Path,required=True)
    parser.add_argument('--view',choices=('series','calculations'),required=True)
    args=parser.parse_args()
    render(verify_session(args.session),args.view)
