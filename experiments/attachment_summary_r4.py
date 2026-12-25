"""Учебная агрегация метаданных вложений, изолированная от приложения."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass
from threading import Barrier, BrokenBarrierError, Lock
from time import sleep

CATEGORIES = ("pdf", "image", "audio", "video", "other", "unspecified")
MIMES = ("application/pdf", "image/png", "audio/mpeg", "video/mp4",
         "application/octet-stream", None)
SAFE_VARIANTS = ("local", "lock")
VARIANTS = ("unsafe", *SAFE_VARIANTS)
WORKERS, STRESS_SIZE, BENCH_SIZE = 8, 960, 240_000
STRESS_RUNS, STRESS_ROWS, STRESS_PAUSE = 100, 6, 0.001
BARRIER_TIMEOUT = 10
Summary = dict[str, tuple[int, int]]


@dataclass(frozen=True, slots=True)
class Attachment:
    id: int
    mime_type: str | None
    size_bytes: int


def prepare(count):
    return tuple(Attachment(i, MIMES[i % len(MIMES)], 1024 + 64 * i)
                 for i in range(count))


def partition(records, workers):
    if workers < 1 or len(records) < workers:
        raise ValueError("Expected at least one record per worker")
    width, remainder = divmod(len(records), workers)
    edges = [i * width + min(i, remainder) for i in range(workers + 1)]
    blocks = tuple(records[start:end] for start, end in zip(edges, edges[1:]))
    if (tuple(row for block in blocks for row in block) != records
            or any(row.id != i for i, row in enumerate(records))):
        raise ValueError("Blocks must cover each original index exactly once in order")
    return blocks


def category(mime_type):
    if mime_type is None:
        return "unspecified"
    media = mime_type.split(";", 1)[0].strip().lower()
    if media == "application/pdf":
        return "pdf"
    family = media.partition("/")[0]
    return family if "/" in media and family in ("image", "audio", "video") else "other"


def reference(records):
    """Отдельный последовательный алгоритм на канонических MIME стенда."""
    totals = {key: (0, 0) for key in CATEGORIES}
    for mime, key in zip(MIMES, CATEGORIES, strict=True):
        sizes = [record.size_bytes for record in records if record.mime_type == mime]
        totals[key] = (len(sizes), sum(sizes))
    if sum(count for count, _ in totals.values()) != len(records):
        raise ValueError("Reference input must use the canonical fixture MIME values")
    return totals


def totals(summary):
    return dict(count=sum(count for count, _ in summary.values()),
                size_bytes=sum(size for _, size in summary.values()))


def differences(actual, expected):
    return dict(
        categories={key: dict(expected=expected.get(key), actual=actual.get(key))
                    for key in sorted(actual.keys() | expected.keys())
                    if actual.get(key) != expected.get(key)},
        totals={} if totals(actual) == totals(expected)
        else dict(expected=totals(expected), actual=totals(actual)),
    )


def rendezvous(barrier):
    try:
        barrier.wait()
    except BrokenBarrierError as error:
        raise TimeoutError("Worker rendezvous timed out or broke") from error


def accumulate(block, summary, guard, *, start, after_read, pause):
    if start is not None:
        rendezvous(start)
    for position, row in enumerate(block):
        key = category(row.mime_type)
        with guard:
            count, size = summary[key]
            if after_read is not None:
                rendezvous(after_read)
            if pause and position < STRESS_ROWS:
                sleep(pause)
            summary[key] = (count + 1, size + row.size_bytes)
    return summary


def execute(variant, blocks, *, stress=False, witness=False) -> Summary:
    if variant not in VARIANTS:
        raise ValueError("Unknown variant")
    if witness and (variant != "unsafe" or stress or tuple(map(len, blocks)) != (1, 1)
                    or category(blocks[0][0].mime_type) != category(blocks[1][0].mime_type)):
        raise ValueError("Witness requires two single-record blocks of one category and unsafe mode")
    shared = dict.fromkeys(CATEGORIES, (0, 0))
    guard = Lock() if variant == "lock" else nullcontext()
    start = Barrier(len(blocks), timeout=BARRIER_TIMEOUT) if stress else None
    after_read = Barrier(2, timeout=BARRIER_TIMEOUT) if witness else None
    pause = STRESS_PAUSE if stress else 0
    with ThreadPoolExecutor(max_workers=len(blocks)) as pool:
        futures = [
            pool.submit(accumulate, block, shared.copy() if variant == "local" else shared,
                        guard, start=start, after_read=after_read, pause=pause)
            for block in blocks
        ]
        parts = [future.result() for future in futures]
    if variant == "local":
        return {key: (sum(part[key][0] for part in parts),
                      sum(part[key][1] for part in parts)) for key in CATEGORIES}
    return shared
