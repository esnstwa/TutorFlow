"""Calculate observable boundaries using only the captured broker and engine events."""
import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median

from execution import write


def json_lines(path):
    if not path.exists():
        return []
    entries = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        try:
            entries.append(json.loads(line))
        except ValueError:
            continue
    return entries


def docker_trace(path):
    events = json_lines(path)
    actors = defaultdict(dict)
    for event in events:
        actor = event.get("Actor", {})
        name = actor.get("Attributes", {}).get("name", "")
        if name.startswith(("tutorflow-", "tf-")):
            actors[actor.get("ID")][event["Action"]] = int(event["timeNano"])
    segments = {}
    for first, last in (("create","start"),("start","die"),("die","destroy"),("create","destroy")):
        values = [(marks[last]-marks[first])/1e6 for marks in actors.values()
                  if first in marks and last in marks and marks[last]>=marks[first]]
        segments[f"{first}_to_{last}"] = {"n": len(values), "median_ms": median(values) if values else None}
    return {"events": len(events), "actions": Counter(event["Action"] for event in events),
                "containers": len(actors), "segments": segments}


def celery_trace(out):
    observed = json.loads((out / "celery.json").read_text(encoding="utf-8"))["rows"]
    dispatched = defaultdict(list)
    for row in json_lines(out / "celery-dispatch.jsonl"):
        if row.get("stage") == "published":
            dispatched[row["id"]].append(row)
    events = defaultdict(lambda: defaultdict(list))
    for row in json_lines(out / "celery-events.jsonl"):
        if "uuid" in row:
            events[row["uuid"]][row["type"]].append(row)
    result = []
    for batch in observed:
        for attempt_id, attempt in batch["attempts"].items():
            sent = dispatched[attempt_id]
            handled = events[attempt_id]
            made = datetime.fromisoformat(attempt["created"]).timestamp()
            ended = datetime.fromisoformat(attempt["finished"]).timestamp() if attempt["finished"] else None
            started = handled["task-started"]
            published_ns = sent[0]["end_ns"] if sent else None
            worker = started[0]["timestamp"] if started else None
            result.append({"id": attempt_id, "block": batch["block"], "replicas": batch["replicas"],
                               "warmup": batch["warmup"], "postgres_created": made, "postgres_finished": ended,
                               "published_ns": published_ns, "worker_started": worker,
                               "publish_count": len(sent), "events": {k: len(v) for k,v in handled.items()},
                               "dispatch_ms": (published_ns/1e9-made)*1000 if published_ns else None,
                               "broker_ms": (worker-published_ns/1e9)*1000 if published_ns and worker else None,
                               "worker_to_finish_ms": (ended-worker)*1000 if ended and worker else None})
    write(out/"celery-stage-rows.json", result)
    by_replica = {}
    for n in (1, 2):
        picked = [r for r in result if not r["warmup"] and r["replicas"] == n]
        row = {"n": len(picked), "publications": sum(r["publish_count"] for r in picked),
                   "started": sum(r["worker_started"] is not None for r in picked)}
        for key in ("dispatch_ms","broker_ms","worker_to_finish_ms"):
            values = [r[key] for r in picked if r[key] is not None]
            row[key] = median(values) if values else None
        by_replica[n] = row
    return by_replica


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    folder = parser.parse_args().out
    summary = {name: docker_trace(folder / f"{name}-docker-events.jsonl")
               for name in ("runner","celery")}
    if (folder / "celery.json").exists():
        summary["celery_by_replica"] = celery_trace(folder)
    write(folder/"trace-summary.json", summary)
