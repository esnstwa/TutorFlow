"""Read-only verification and terminal presentation; no workload imports or calls."""
import argparse
from collections import Counter
import csv
import hashlib
from itertools import combinations
import json
import math
from pathlib import Path
import statistics

VARIANTS = ('sequential', 'parallel-1', 'parallel-2', 'parallel-4', 'parallel-8', 'parallel-12')
EXPECTED = [True, False, False, False, False, False] * 48
FILES = {'conditions.json', 'status.json', 'correctness.jsonl', 'warmup.jsonl',
         'main.jsonl', 'admission.jsonl', 'summary.json', 'summary.csv'}


def require(value, message):
    if not value:
        raise ValueError(message)


def schedule(round_number):
    offset = round_number % len(VARIANTS)
    return VARIANTS[offset:] + VARIANTS[:offset]


def verify_session(session):
    """Recalculate from raw data without calling the measurement harness."""
    session = Path(session)
    require({p.name for p in session.iterdir() if p.is_file()} == FILES, 'Expected eight session files')
    meta = json.loads((session / 'conditions.json').read_text(encoding='utf-8'))
    state = json.loads((session / 'status.json').read_text(encoding='utf-8'))
    require(state['status'] == 'COMPLETED' and not meta['errors'], 'Incomplete session')
    require(meta['protocol'] == 'r2-cpu-v2' and meta['main_repeats'] == 6
            and meta['records'] == 288 and meta['heavy'] == 96 and meta['true'] == 48, 'Unexpected protocol')
    require(meta['idle_seconds'] == 5 and meta['max_background_cpu_percent'] == 5
            and meta['minimum_ram_bytes'] == 3 * 1024**3 and meta['cpu_wait_limit_s'] == 120
            and meta['minimum_warmups'] == 2 and meta['maximum_warmups'] == 6, 'Protocol limits changed')
    digest = hashlib.sha256(json.dumps(meta, sort_keys=True, ensure_ascii=True,
                                      separators=(',', ':')).encode()).hexdigest()

    def load(phase):
        events = [json.loads(s) for s in (session / (phase + '.jsonl')).read_text(encoding='utf-8').splitlines()]
        require(all(r['session_id'] == meta['session_id'] and r['conditions_sha256'] == digest
                    for r in events), 'Session identity or conditions digest mismatch')
        return events

    def conditions(snapshot, cpu=False):
        require(snapshot['ram_bytes'] >= meta['minimum_ram_bytes'] and snapshot['ac_online'] is True
                and snapshot['power_scheme'] == meta['power_scheme'], 'Resource or power condition failed')
        if cpu:
            require(0 <= snapshot['background_cpu_percent'] <= meta['max_background_cpu_percent'], 'CPU admission failed')

    phases = {}
    for phase in ('correctness', 'warmup', 'main'):
        events = load(phase)
        require(len(events) % 2 == 0, 'Unfinished attempt')
        results = []
        for start, result in zip(events[::2], events[1::2]):
            require(start['event'] == 'started' and result['event'] == 'result'
                    and all(start[k] == result[k] for k in ('ordinal', 'phase', 'round', 'variant')),
                    'Attempt pairing mismatch')
            require(result['phase'] == phase and result['status'] == 'PASS'
                    and result['matches_expected'] is True and result['result'] == EXPECTED
                    and all(type(v) is bool for v in result['result']), 'Wrong result vector or status')
            require(result['elapsed_ns'] is None if phase == 'correctness'
                    else type(result['elapsed_ns']) is int and result['elapsed_ns'] > 0, 'Invalid duration')
            conditions(result['before'], cpu=True)
            conditions(result['after'])
            results.append(result)
        require(len(results) % 6 == 0, 'Incomplete round')
        rounds = len(results) // 6
        require([(r['round'], r['variant']) for r in results]
                == [(i, v) for i in range(rounds) for v in schedule(i)], 'Cyclic order mismatch')
        phases[phase] = results
    require(len(phases['correctness']) == 6 and len(phases['main']) == 36
            and 12 <= len(phases['warmup']) <= 36, 'Unexpected phase counts')
    attempts = sum(phases.values(), [])
    require([r['ordinal'] for r in attempts] == list(range(1, len(attempts) + 1)), 'Ordinal mismatch')
    for v in VARIANTS:
        times = [r['elapsed_ns'] for r in phases['warmup'] if r['variant'] == v]
        require(abs(times[-1] - times[-2]) / times[-2] <= meta['warmup_relative_change'], 'Unstable warmup')

    probes = load('admission')
    require(len(probes) % 2 == 0, 'Unfinished admission probe')
    finished = []
    for start, result in zip(probes[::2], probes[1::2]):
        require(start['event'] == 'probe_started' and result['event'] == 'probe_result'
                and all(start[k] == result[k] for k in ('ordinal', 'check', 'phase', 'round', 'variant')),
                'Probe pairing mismatch')
        conditions(result['state'])
        cpu = result['state']['background_cpu_percent']
        require(0 <= cpu <= 100 and result['elapsed_s'] <= meta['cpu_wait_limit_s'], 'Invalid probe')
        require(result['status'] == ('READY' if cpu <= meta['max_background_cpu_percent'] else 'CPU_BUSY'),
                'Probe status mismatch')
        finished.append(result)
    require({r['ordinal'] for r in finished} == {r['ordinal'] for r in attempts}, 'Probe ordinals mismatch')
    for attempt in attempts:
        group = [r for r in finished if r['ordinal'] == attempt['ordinal']]
        require([r['check'] for r in group] == list(range(1, len(group) + 1))
                and all(r['status'] == 'CPU_BUSY' for r in group[:-1]) and group[-1]['status'] == 'READY'
                and all(all(r[k] == attempt[k] for k in ('phase', 'round', 'variant')) for r in group)
                and attempt['before'] == group[-1]['state']
                and attempt['admission_checks'] == len(group)
                and attempt['admission_elapsed_s'] == group[-1]['elapsed_s'], 'Admission sequence mismatch')

    saved = json.loads((session / 'summary.json').read_text(encoding='utf-8'))
    with (session / 'summary.csv').open(encoding='utf-8', newline='') as stream:
        csv_rows = list(csv.DictReader(stream))
    require([r['variant'] for r in saved] == list(VARIANTS)
            and [r['variant'] for r in csv_rows] == list(VARIANTS), 'Summary row order mismatch')
    rows = []
    baseline = statistics.median(r['elapsed_ns'] / 1e9 for r in phases['main'] if r['variant'] == 'sequential')
    for v, stored, csv_row in zip(VARIANTS, saved, csv_rows):
        values = [r['elapsed_ns'] / 1e9 for r in phases['main'] if r['variant'] == v]
        p = None if v == 'sequential' else int(v.split('-')[1])
        median = statistics.median(values)
        speedup = baseline / median
        fraction = None if p in (None, 1) else (1 / speedup - 1 / p) / (1 - 1 / p)
        forecast = 1.0 if p is None else 1 / (.10 + .90 / min(p, 2) + .15 + .05 * p)
        row = dict(variant=v, workers=p, n=6, raw_seconds=values, minimum_s=min(values),
                   median_s=median, maximum_s=max(values), relative_range=(max(values) - min(values)) / median,
                   speedup=speedup, efficiency=speedup / (p or 1), f_hat=fraction,
                   ideal_speedup=float(p or 1), conditional_speedup=1.0 if p is None else 1 / (.1 + .9 / p),
                   forecast_speedup=forecast, forecast_efficiency=forecast / (p or 1))
        sequential = [r['elapsed_ns']/1e9 for r in phases['main'] if r['variant'] == 'sequential']
        different = max(values) < min(sequential) or max(sequential) < min(values)
        row['comparison'] = 'baseline' if p is None else ('non-overlapping ranges' if different else 'difference not established')
        row['amdahl_range_compatible'] = None if fraction is None else 0 <= fraction <= 1
        for key, value in row.items():
            actual = stored[key]
            if type(value) is float:
                require(math.isclose(actual, value, rel_tol=1e-12, abs_tol=1e-12), 'Summary statistic mismatch: ' + key)
            else:
                require(actual == value, 'Summary value mismatch: ' + key)
        for key, value in stored.items():
            if key == 'raw_seconds':
                continue
            text = csv_row[key]
            require(math.isclose(float(text), value, rel_tol=1e-12, abs_tol=1e-12)
                    if type(value) is float else text == ('' if value is None else str(value)),
                    'CSV mismatch: ' + key)
        row['conditional_limit'] = None if fraction is None or fraction <= 0 else 1 / fraction
        rows.append(row)
    separated = all(a['maximum_s'] < b['minimum_s'] or b['maximum_s'] < a['minimum_s']
                    for a, b in combinations(rows, 2))
    return dict(session=session.name, metadata=meta, status=state, rows=rows, phases=phases, probes=finished,
                conditions_sha256=digest, all_ranges_separated=separated,
                admission_statuses=dict(Counter(r['status'] for r in finished)))


def render(report, view):
    m = report['metadata']
    print('READ-ONLY: сохранённая сессия; измерения не запускаются')
    print('Сессия:', report['session'])
    print('SHA эксперимента:', m['code_commit'])
    print(f"{m['protocol']} | Python {m['python']} | {m['os']}")
    print('CPU:', m['cpu']['Name'], f"| {m['cpu']['NumberOfCores']} ядер / {m['cpu']['NumberOfLogicalProcessors']} логических | AC, Balanced")
    print('N=288; Argon2id m=65536 KiB, t=3, lanes=4; expensive=96; True=48')
    print('Input SHA256:', m['input_sha256'])
    counts = [len(report['phases'][phase]) for phase in ('correctness', 'warmup', 'main')]
    print(f'{counts[0]} correctness + {counts[1]} warmup + {counts[2]} main; '
          f"{sum(counts)} вектора PASS; {len(report['probes'])} проб ({report['admission_statuses'].get('CPU_BUSY', 0)} CPU_BUSY)")
    attempts = sum(report['phases'].values(), [])
    ram = [r[side]['ram_bytes']/1024**3 for r in attempts for side in ('before', 'after')]
    cpu = [r['before']['background_cpu_percent'] for r in attempts]
    print(f'RAM до/после {min(ram):.3f}–{max(ram):.3f} GiB; CPU допуска {min(cpu):.3f}–{max(cpu):.3f}%')
    if view == 'series':
        print('Полный вызов Р1; perf_counter_ns; spawn/IPC/merge/shutdown включены')
        print('Циклический сдвиг порядка; warmup отдельно; main — шесть раундов')
        print('variant        r1         r2         r3         r4         r5         r6 (s)')
        for r in report['rows']:
            print(f"{r['variant']:<12} " + ' '.join(f'{v:10.7f}' for v in r['raw_seconds']))
        for phase in ('warmup',):
            for v in VARIANTS:
                times = [r['elapsed_ns'] / 1e9 for r in report['phases'][phase] if r['variant'] == v]
                print(f"warmup {v:<12}: " + ' / '.join(f'{t:.7f}' for t in times))
    else:
        print('variant       min(s)    med(s)    max(s)  range%    S      E%    f_hat   1/f*')
        for r in report['rows']:
            f = '-' if r['f_hat'] is None else f"{r['f_hat']:.4f}"
            cap = '-' if r['conditional_limit'] is None else f"{r['conditional_limit']:.4f}"
            print(f"{r['variant']:<12} {r['minimum_s']:.8f} {r['median_s']:.8f} {r['maximum_s']:.8f} "
                  f"{r['relative_range']*100:6.3f} {r['speedup']:6.4f} {r['efficiency']*100:6.2f} {f:>7} {cap:>7}")
        print('p     S forecast / measured      E forecast / measured (%)')
        for r in report['rows'][1:]:
            print(f"{r['workers']:2}    {r['forecast_speedup']:.4f} / {r['speedup']:.4f}"
                  f"                {r['forecast_efficiency']*100:.2f} / {r['efficiency']*100:.2f}")
        best = min(report['rows'], key=lambda r: r['median_s'])
        print(f"Лучший среди проверенных: {best['variant']}; сокращение времени {(1-1/best['speedup'])*100:.2f}%")
        print('* 1/f_hat — условная экстраполяция модели; не аппаратный предел')
        print('Все 15 пар диапазонов разделены:', report['all_ranges_separated'])
    print('VERIFY PASS: векторы/порядок/digest/допуск/JSON/CSV; session COMPLETED')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--session', type=Path, required=True)
    parser.add_argument('--view', choices=('series', 'calculations'), required=True)
    args = parser.parse_args()
    render(verify_session(args.session), args.view)
