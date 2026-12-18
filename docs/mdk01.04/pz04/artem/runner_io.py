"""Measure only private HTTP requests to the real gVisor gateway."""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter_ns, sleep
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from execution import PROTOCOL, blocks, freeze, write

from app.programming.grading import RunResult

ROOT = Path("docs/examples/programming")
URL = "http://127.0.0.1:58404/execute"


def examples():
    cases = json.loads((ROOT / "sum-tests.json").read_text(encoding="utf-8"))
    solutions = [(ROOT / filename).read_text(encoding="utf-8") for filename in ("sum.py", "partial.py")]
    jobs = [(index % 2, (index // 2) % 3) for index in range(24)]
    return solutions, cases, jobs


def request(source, stdin, deadline, max_tries=20):
    opener = build_opener(ProxyHandler({}))
    body = json.dumps({"source": source, "stdin": stdin}).encode()
    calls = []
    for _ in range(max_tries):
        began = perf_counter_ns()
        remaining = (deadline - began) / 1e9
        if remaining <= 0:
            break
        try:
            with opener.open(Request(URL, data=body, headers={"Content-Type": "application/json"}),
                             timeout=min(remaining, 16)) as response:
                result = RunResult.model_validate_json(response.read(400000)).model_dump()
            calls.append({"start_ns": began, "end_ns": perf_counter_ns(), "http": 200})
            return result, calls
        except HTTPError as exc:
            calls.append({"start_ns": began, "end_ns": perf_counter_ns(), "http": exc.code})
            if exc.code != 503:
                break
        except (URLError, TimeoutError, ValueError):
            calls.append({"start_ns": began, "end_ns": perf_counter_ns(), "http": None})
            break
        if perf_counter_ns()+100_000_000 < deadline:
            sleep(0.1)
    return None, calls


def sample_result(result):
    return result["status"], result["stdout"], result["exit_code"]


def capture_replay(out):
    solutions, cases, jobs = examples()
    freeze(out / "runner-input.json", {"solutions": solutions, "cases": cases, "jobs": jobs})
    variants = []
    for source in solutions:
        outcomes = []
        for case in cases:
            result, calls = request(source, case["stdin"], perf_counter_ns()+120_000_000_000)
            assert result and result["status"] == "accepted", (result, calls)
            outcomes.append(result)
        variants.append((source, outcomes))
    freeze(out / "replay.json", {"variants": variants, "cases": cases})


def run_series(out, workers=(1, 2, 4, 8)):
    solutions, cases, jobs = examples()
    replay = json.loads((out / "replay.json").read_text(encoding="utf-8"))
    expected = [sample_result(replay["variants"][s][1][i]) for s, i in jobs]
    checksum = (out / "runner-input.sha256").read_text(encoding="ascii").split()[0]
    rows = []
    for block, k in blocks(tuple(workers)):
        began = perf_counter_ns()
        deadline = began+120_000_000_000

        def run(pair, deadline=deadline):
            s, i = pair
            return request(solutions[s], cases[i]["stdin"], deadline)

        if k == 1:
            results = list(map(run, jobs))
        else:
            with ThreadPoolExecutor(k) as pool:
                results = list(pool.map(run, jobs))
        wall = perf_counter_ns()-began
        successful = sum(result is not None and sample_result(result) == item
                         for (result, _), item in zip(results, expected, strict=True))
        equivalent = successful == len(jobs)
        rows.append({"block": block, "warmup": block<2, "k": k, "wall_ns": wall,
                         "successful": successful, "equivalent": equivalent, "results": results})
        write(out / "runner-io.json", {"protocol": PROTOCOL, "source_sha256": checksum, "rows": rows})
        print("runner", block, k, round(wall/1e9, 3), successful, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("series", choices=("capture", "run"))
    parser.add_argument("out", type=Path)
    parser.add_argument("--workers", type=int, nargs="+", default=(1, 2, 4, 8))
    args = parser.parse_args()
    if args.series == "capture":
        capture_replay(args.out)
    else:
        run_series(args.out, args.workers)
