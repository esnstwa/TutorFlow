"""Opt-in R3 protocol. No workload is run by --check-only or --summarize."""
import argparse
import ctypes
from datetime import datetime, timezone
import hashlib
from importlib.metadata import distributions
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import statistics
import subprocess
import sys
import time
import uuid

from experiments import attachment_batch_r3 as batch

ROOT = Path(__file__).resolve().parents[1]
BASE = '2ac13c7d4fb16df53295237fae0aa2bb69d7982d'
EXPECTATIONS_COMMIT = '996faab8b6474038a1e0e48564d9af29315019ed'
EXPECTATIONS_PATH = 'docs/mdk01.04/pz04/student/r3/EXPECTATIONS.md'
EXPECTATIONS_BLOB = '1c0d09b3d180ffc67a5754455f3d1129f91d7f48'
INPUT_SHA256 = '1294fc34d82c67a42d27a7db9a536d8980ac5458222d9beb683a933d7c5f9fcf'
POWER = '381b4222-f694-41f0-9685-ff5bb260df2e'
RAM_MIN = SPACE_MIN = 1024**3
CPU_MAX, DISK_MAX, WAIT_LIMIT = 5., 1024**2, 120.
ROUNDS, WARM_MIN, WARM_MAX, WARM_CHANGE = 5, 2, 6, .05


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
                                    separators=(',', ':')).encode()).hexdigest()


def git(*args):
    return subprocess.check_output(['git', '-C', str(ROOT), *args],
                                   env={**os.environ, 'GIT_OPTIONAL_LOCKS': '0'}).decode().strip()


def ps(command):
    return subprocess.check_output(['powershell', '-NoProfile', '-NonInteractive', '-Command', command],
                                   creationflags=subprocess.CREATE_NO_WINDOW, timeout=15)


def resources(volume):
    if sys.platform != 'win32':
        raise RuntimeError('Registered telemetry requires Windows')
    class Memory(ctypes.Structure):
        _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong)] + [
            (n, ctypes.c_ulonglong) for n in ('total', 'available', 'page', 'free_page', 'virtual', 'free_virtual', 'extended')]
    class Power(ctypes.Structure):
        _fields_ = [('ac', ctypes.c_ubyte), ('flags', ctypes.c_ubyte), ('percent', ctypes.c_ubyte),
                    ('reserved', ctypes.c_ubyte), ('life', ctypes.c_ulong), ('full', ctypes.c_ulong)]
    memory, power = Memory(), Power()
    memory.length = ctypes.sizeof(memory)
    native = ctypes.WinDLL('kernel32', use_last_error=True)
    if not native.GlobalMemoryStatusEx(ctypes.byref(memory)) or not native.GetSystemPowerStatus(ctypes.byref(power)):
        raise ctypes.WinError(ctypes.get_last_error())
    scheme = subprocess.check_output(['powercfg', '/GETACTIVESCHEME'],
                                    creationflags=subprocess.CREATE_NO_WINDOW, timeout=15)
    match = re.search(rb'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}', scheme)
    if match is None:
        raise RuntimeError('Power scheme unknown')
    return dict(utc=now(), ram_bytes=memory.available, free_bytes=shutil.disk_usage(volume).free,
                ac_online=power.ac == 1, power_scheme=match.group().decode().lower())


def cpu_times():
    idle, kernel, user = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
    if not ctypes.WinDLL('kernel32', use_last_error=True).GetSystemTimes(
            ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        raise ctypes.WinError(ctypes.get_last_error())
    return idle.value, kernel.value + user.value


def disk_counter(volume):
    drive = Path(volume).drive.upper()
    if not re.fullmatch('[A-Z]:', drive):
        raise RuntimeError('A local Windows drive is required')
    command = ("Get-CimInstance Win32_PerfRawData_PerfDisk_LogicalDisk -Filter \"Name='" + drive +
               "'\" | Select-Object DiskReadBytesPersec,DiskWriteBytesPersec,Timestamp_PerfTime,Frequency_PerfTime | ConvertTo-Json -Compress")
    data = json.loads(ps(command))
    if not isinstance(data, dict):
        raise RuntimeError('Logical disk counters unavailable')
    return data


def hard_violations(state):
    errors = []
    for key, threshold in [('ram_bytes', RAM_MIN), ('free_bytes', SPACE_MIN)]:
        if state.get(key, 0) < threshold:
            errors.append(key + ' below 1 GiB')
    if state.get('ac_online') is not True:
        errors.append('AC power required')
    if state.get('power_scheme') != POWER:
        errors.append('Power scheme changed')
    return errors


def snapshot(seconds, volume):
    initial = resources(volume)
    if hard_violations(initial):
        return initial
    c1, d1 = cpu_times(), disk_counter(volume)
    time.sleep(seconds)
    d2, c2 = disk_counter(volume), cpu_times()
    total = c2[1] - c1[1]
    period = (d2['Timestamp_PerfTime'] - d1['Timestamp_PerfTime']) / d2['Frequency_PerfTime']
    if total <= 0 or period <= 0 or d1['Frequency_PerfTime'] != d2['Frequency_PerfTime']:
        raise RuntimeError('Invalid telemetry interval')
    delta = sum(d2[k] - d1[k] for k in ('DiskReadBytesPersec', 'DiskWriteBytesPersec'))
    if delta < 0:
        raise RuntimeError('Disk counters reset')
    return dict(**resources(volume), initial_resources=initial, cpu_percent=100*(1-(c2[0]-c1[0])/total),
                disk_bytes_s=delta/period, disk_interval_s=period, disk_raw_start=d1, disk_raw_end=d2)


def admission(probe, interval, emit, *, monotonic=time.monotonic):
    start = monotonic()
    attempts = 0
    while True:
        remaining = WAIT_LIMIT - (monotonic() - start)
        # Do not admit on a shortened sampling window near the deadline.
        if remaining < interval:
            result = dict(status='ADMISSION_TIMEOUT', checks=attempts, elapsed_s=monotonic()-start)
            emit(dict(event='admission_end', utc=now(), **result))
            return result
        attempts += 1
        emit(dict(event='probe_started', utc=now(), check=attempts, sample_seconds=interval))
        try:
            state = probe(interval)
            strict = hard_violations(state) + hard_violations(state.get('initial_resources', state))
            cpu, disk = state.get('cpu_percent'), state.get('disk_bytes_s')
            valid = (type(cpu) in (int, float) and math.isfinite(cpu) and 0 <= cpu <= 100
                     and type(disk) in (int, float) and math.isfinite(disk) and disk >= 0)
            elapsed = monotonic() - start
            status = ('CONDITION_FAILED' if strict else 'PROBE_ERROR' if not valid else
                      'ADMISSION_TIMEOUT' if elapsed > WAIT_LIMIT else
                      'READY' if cpu <= CPU_MAX and disk <= DISK_MAX else 'BUSY')
            result = dict(status=status, checks=attempts, elapsed_s=elapsed, state=state, reasons=strict)
            emit(dict(event='probe_result', utc=now(), **result))
        except Exception as error:
            result = dict(status='PROBE_ERROR', checks=attempts, elapsed_s=monotonic()-start,
                          error_type=type(error).__name__, error=str(error))
            emit(dict(event='probe_result', utc=now(), **result))
        if result['status'] != 'BUSY':
            return result


def order(round_number):
    offset = round_number % len(batch.VARIANTS)
    return batch.VARIANTS[offset:] + batch.VARIANTS[:offset]


def session_target(path):
    # This check must precede mkdir, metadata files, logs and storage_scope.
    target = batch.isolated_path(path)
    if target.is_relative_to(ROOT):
        raise ValueError('Session directory must be outside checkout')
    return target


def stable(records):
    for variant in batch.VARIANTS:
        values = [r['wall_ns'] for r in records if r['variant'] == variant]
        if len(values) < WARM_MIN or abs(values[-1]-values[-2])/values[-2] > WARM_CHANGE:
            return False
    return True


def summarize(records, meta):
    starts = [r for r in records if r['event'] == 'started']
    results = [r for r in records if r['event'] == 'result']
    expected = [(i, v) for i in range(ROUNDS) for v in order(i)]
    if ([(r['round'], r['variant']) for r in starts] != expected
            or [(r['round'], r['variant']) for r in results] != expected
            or any(r['status'] != 'PASS' or r['wall_ns'] <= 0 or r['cpu_ns'] < 0
                   or r['normalized'] != meta['expected_results'] for r in results)
            or any(r['session_id'] != meta['session_id'] or r['conditions_sha256'] != digest(meta) for r in records)):
        raise ValueError('Incomplete, failed or mixed series; no comparison')
    rows = []
    for v in batch.VARIANTS:
        rr = [r for r in results if r['variant'] == v]
        values = [r['wall_ns']/1e9 for r in rr]
        median = statistics.median(values)
        k = None if v == 'sequential' else int(v.split('-')[1])
        rows.append(dict(variant=v, workers=k, n=ROUNDS, raw_seconds=values, minimum_s=min(values),
                         median_s=median, maximum_s=max(values), relative_range=(max(values)-min(values))/median,
                         files_s=meta['file_count']/median, mib_s=meta['total_bytes']/1024**2/median,
                         cpu_seconds=[r['cpu_ns']/1e9 for r in rr],
                         cpu_to_wall=[r['cpu_ns']/r['wall_ns'] for r in rr]))
    base = rows[0]
    for row in rows:
        speedup = base['median_s']/row['median_s']
        separated = row['maximum_s'] < base['minimum_s'] or base['maximum_s'] < row['minimum_s']
        row.update(speedup=speedup, efficiency=speedup/(row['workers'] or 1),
                   comparison='baseline' if row['workers'] is None else
                   'non-overlapping ranges' if separated else 'difference not established')
    return rows


def metadata(interval, cases):
    errors = []
    if sys.platform != 'win32' or platform.python_implementation() != 'CPython' or sys.version_info[:3] != (3,12,13):
        errors.append('Windows and CPython 3.12.13 required')
    if sys.gettrace() or sys.getprofile() or sys.flags.dev_mode or sys.flags.optimize:
        errors.append('No debugger, profiler, development or optimized mode')
    if git('status', '--porcelain', '--untracked-files=all'):
        errors.append('Working tree must be clean')
    for name in ('app/student/attachment_storage.py', 'app/storage.py', 'app/core/config.py', 'uv.lock'):
        if git('rev-parse', 'HEAD:'+name) != git('rev-parse', BASE+':'+name):
            errors.append('Registered dependency differs: '+name)
    if git('rev-parse', 'HEAD:'+EXPECTATIONS_PATH) != EXPECTATIONS_BLOB:
        errors.append('Preregistered expectations changed')
    machine = json.loads(ps('Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors | ConvertTo-Json -Compress')) if sys.platform == 'win32' else {}
    inputs = batch.manifest(cases)
    if digest(inputs) != INPUT_SHA256:
        errors.append('Input differs from preregistered dataset')
    return dict(protocol='r3-io-v2', created_utc=now(), code_commit=git('rev-parse','HEAD'), base_commit=BASE,
                expectations_commit=EXPECTATIONS_COMMIT, expectations_blob=EXPECTATIONS_BLOB,
                python=platform.python_version(), os=platform.platform(), cpu=machine,
                packages=dict(sorted((d.metadata['Name'],d.version) for d in distributions())),
                lock_sha256=hashlib.sha256((ROOT/'uv.lock').read_bytes()).hexdigest(),
                input_manifest=inputs, input_sha256=digest(inputs), file_count=len(cases),
                total_bytes=sum(i['size'] for i in inputs), expected_results=[dict(**i,previewable=False) for i in inputs],
                blocks_per_file=batch.BLOCKS, block_bytes=batch.BLOCK, delay_s=batch.DELAY,
                idle_seconds=interval, cpu_max=CPU_MAX, disk_bytes_s_max=DISK_MAX,
                ram_min=RAM_MIN, free_space_min=SPACE_MIN, wait_limit_s=WAIT_LIMIT,
                power_scheme=POWER, main_rounds=ROUNDS, warmup_min=WARM_MIN, warmup_max=WARM_MAX,
                warmup_change=WARM_CHANGE, cache='enabled, buffered writes; no forced eviction or fsync', errors=errors)


def run(out, meta, cases, *, execute=batch.execute, verify=batch.verify, probe=None,
        after=None, wall=time.perf_counter_ns, cpu=time.process_time_ns, monotonic=time.monotonic):
    out = session_target(out)
    out.mkdir(parents=True, exist_ok=False)
    root = out/'storage'
    root.mkdir()
    meta = dict(meta, session_id=uuid.uuid4().hex, volume=str(out.anchor), storage_isolated=True)
    identity = dict(session_id=meta['session_id'], conditions_sha256=digest(meta))
    def write(name, value):
        (out/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    def append(name, value):
        with (out/name).open('a',encoding='utf-8') as stream:
            stream.write(json.dumps(dict(**value,**identity),ensure_ascii=False)+'\n')
            stream.flush()
    write('conditions.json',meta)
    write('input-manifest.json',meta['input_manifest'])
    probe = probe or (lambda seconds: snapshot(seconds, out.anchor))
    after = after or (lambda: resources(out.anchor))
    state = dict(status='RUNNING',started_utc=now())
    warmups = []
    ordinal = 0
    def attempt(phase, number, variant):
        nonlocal ordinal
        ordinal += 1
        record = dict(ordinal=ordinal,phase=phase,round=number,variant=variant,utc=now())
        append(phase+'.jsonl',dict(record,event='started'))
        record.update(event='result',status='PROBE_ERROR',wall_ns=None,cpu_ns=None)
        try:
            admitted = admission(probe,meta['idle_seconds'],lambda value: append('admission.jsonl',dict(value,ordinal=ordinal,phase=phase,round=number,variant=variant)),monotonic=monotonic)
            record['admission'] = admitted
            if admitted['status'] != 'READY':
                raise RuntimeError('Admission: '+admitted['status'])
            timed = phase != 'correctness'
            record['operation_start_utc'] = now()
            c0 = cpu() if timed else None
            w0 = wall() if timed else None
            try:
                results = execute(variant,cases)
            finally:
                w1 = wall() if timed else None
                c1 = cpu() if timed else None
                if timed:
                    record.update(wall_ns=w1-w0,cpu_ns=c1-c0)
                record['operation_end_utc'] = now()
            record['after'] = after()
            if hard_violations(record['after']):
                raise RuntimeError('Postcondition: '+str(hard_violations(record['after'])))
            record['normalized'] = verify(results,cases,root)
            if record['normalized'] != meta['expected_results']:
                raise AssertionError('Normalized result differs')
            if timed and (record['wall_ns'] <= 0 or record['cpu_ns'] < 0):
                raise ValueError('Invalid timer')
            record['status'] = 'PASS'
        except BaseException as error:
            record.update(status='FAILED',error_type=type(error).__name__,error=str(error))
            if isinstance(error,(KeyboardInterrupt,SystemExit)):
                raise
        finally:
            try:
                batch.cleanup(root)
                record['cleanup_empty'] = True
            except BaseException as error:
                record.update(status='FAILED',cleanup_error=str(error),cleanup_empty=False)
            append(phase+'.jsonl',record)
        if record['status'] != 'PASS':
            raise RuntimeError(f'{phase}/{variant}: {record.get("error",record.get("cleanup_error"))}')
        return record
    try:
        if meta['errors']:
            raise RuntimeError('; '.join(meta['errors']))
        with batch.storage_scope(root):
            for v in order(0): attempt('correctness',0,v)
            for i in range(WARM_MAX):
                warmups.extend(attempt('warmup',i,v) for v in order(i))
                if stable(warmups): break
            else: raise RuntimeError('Warmup not stable within six rounds')
            for i in range(ROUNDS):
                for v in order(i): attempt('main',i,v)
        raw = [json.loads(s) for s in (out/'main.jsonl').read_text(encoding='utf-8').splitlines()]
        rows = summarize(raw,meta)
        write('summary.json',rows)
        import csv
        with (out/'summary.csv').open('w',encoding='utf-8',newline='') as stream:
            keys=[k for k in rows[0] if k not in ('raw_seconds','cpu_seconds','cpu_to_wall')]
            writer=csv.DictWriter(stream,fieldnames=keys);writer.writeheader()
            writer.writerows({k:r[k] for k in keys} for r in rows)
        state['status']='COMPLETED'
    except BaseException as error:
        state.update(status='FAILED',error_type=type(error).__name__,error=str(error))
        if isinstance(error,(KeyboardInterrupt,SystemExit)): raise
    finally:
        state.update(finished_utc=now(),storage_empty=not any(root.iterdir()))
        write('status.json',state)
    return state


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--check-only',action='store_true')
    group.add_argument('--out',type=Path)
    group.add_argument('--summarize',type=Path)
    parser.add_argument('--target-path',type=Path,help='Prospective session path for check-only (default: D:/TutorFlow-pz04-r3-runs)')
    parser.add_argument('--idle-seconds',type=int,default=5)
    args=parser.parse_args()
    if args.idle_seconds < 1 or args.idle_seconds > 30 or (args.out and args.idle_seconds != 5):
        parser.error('Use 5 seconds for measurement; 1..30 for check-only')
    if args.target_path is not None and not args.check_only:
        parser.error('--target-path is only used with --check-only; --out sets the run target')
    if args.summarize:
        out=args.summarize
        if json.loads((out/'status.json').read_text())['status']!='COMPLETED':
            raise ValueError('Incomplete session')
        meta=json.loads((out/'conditions.json').read_text())
        raw=[json.loads(s) for s in (out/'main.jsonl').read_text().splitlines()]
        print(json.dumps(summarize(raw,meta),ensure_ascii=False,indent=2));return 0
    if args.out and (args.out.exists() or args.out.resolve().is_relative_to(ROOT)):
        parser.error('Use a new session directory outside checkout')
    try:
        target = session_target(args.out if args.out else args.target_path or Path('D:/TutorFlow-pz04-r3-runs'))
    except (ValueError, OSError) as error:
        parser.error(str(error))  # Rejection is printed, never written into the target.
    cases=batch.prepare()
    try: meta=metadata(args.idle_seconds,cases)
    except Exception as error:
        meta=dict(errors=[f'Metadata: {type(error).__name__}: {error}'],idle_seconds=args.idle_seconds,
                  input_manifest=batch.manifest(cases))
    meta.update(target_path=str(target), volume=str(target.anchor))
    if args.check_only:
        checks=[]
        try:
            result=admission(lambda seconds:snapshot(seconds,target.anchor),args.idle_seconds,checks.append)
        except Exception as error: result=dict(status='PROBE_ERROR',error=str(error))
        ready=not meta['errors'] and result['status']=='READY'
        print(json.dumps(dict(metadata=meta,admission=result,checks=checks,ready=ready),ensure_ascii=False,indent=2));return int(not ready)
    state=run(target,meta,cases)
    print(json.dumps(state,ensure_ascii=False,indent=2));return int(state['status']!='COMPLETED')


if __name__=='__main__':
    raise SystemExit(main())
