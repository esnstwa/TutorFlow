"""Isolated file-storage experiment; no HTTP, database or production changes."""
import asyncio
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
from pathlib import Path
from threading import Lock

COUNT, BLOCK, BLOCKS, DELAY = 40, 65536, 4, .025
TOTAL_BYTES = COUNT * BLOCK * BLOCKS
VARIANTS = ('sequential', 'concurrent-1', 'concurrent-2', 'concurrent-4', 'concurrent-8')
_scope_lock = Lock()


def isolated_path(target):
    """Resolve existing aliases and missing suffixes, then reject overlapping trees.

    Read-only: callers must invoke this before creating any session artifact.
    No other process may retarget filesystem links during the standalone run.
    """
    from app.core.config import settings
    target = Path(target).expanduser().resolve()
    configured = Path(settings.file_storage_path).expanduser().resolve()
    if target.is_relative_to(configured) or configured.is_relative_to(target):
        raise ValueError('Session and configured storage must be disjoint')
    return target


@dataclass(frozen=True)
class Case:
    index: int
    name: str
    mime: str
    blocks: tuple[bytes, ...]


def prepare():
    return tuple(Case(i, f'synthetic-{i:02}.bin', 'application/octet-stream',
                      tuple(hashlib.shake_256(f'TutorFlow-R3:{i}:{b}'.encode()).digest(BLOCK)
                            for b in range(BLOCKS))) for i in range(COUNT))


def manifest(cases):
    return [dict(index=c.index, name=c.name, mime=c.mime, size=sum(map(len, c.blocks)),
                 sha256=hashlib.sha256(b''.join(c.blocks)).hexdigest()) for c in cases]


@contextmanager
def storage_scope(root):
    # Standalone experiment only. No server or unrelated worker may share this process.
    from app.core.config import settings
    root = Path(root).resolve()
    if not root.is_dir() or any(root.iterdir()):
        raise ValueError('Experimental storage must be a new empty directory')
    with _scope_lock:
        previous = settings.file_storage_path
        original = Path(previous).resolve()
        if root.is_relative_to(original) or original.is_relative_to(root):
            raise ValueError('Experimental and configured storage must be disjoint')
        settings.file_storage_path = str(root)
        try:
            yield
        finally:
            settings.file_storage_path = previous


def save_one(case, *, delay=DELAY):
    from app.student.attachment_storage import store_student_attachment
    async def source():
        for block in case.blocks:
            await asyncio.sleep(delay)
            yield block
    # Identical loop lifetime in the caller thread for both execution models.
    return case.index, asyncio.run(store_student_attachment(case.name, source(), mime_type=case.mime))


def sequential(cases, *, worker=save_one):
    return tuple(worker(c) for c in cases)


def concurrent(cases, *, workers, worker=save_one):
    if type(workers) is not int or workers not in (1, 2, 4, 8):
        raise ValueError('workers must be one of 1, 2, 4, 8')
    source = iter(cases)
    results = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = set()
        def submit():
            case = next(source, None)
            if case is not None:
                pending.add(pool.submit(worker, case))
        for _ in range(workers):
            submit()
        try:
            while pending:
                done, pending = wait(pending, return_when=FIRST_COMPLETED)
                for future in done:
                    index, upload = future.result()
                    if index in results:
                        raise ValueError('Duplicate result index')
                    results[index] = upload
                for _ in done:
                    submit()
        except BaseException:
            for future in pending:
                future.cancel()
            raise  # Executor joins running work before propagation and external cleanup.
    return tuple((c.index, results[c.index]) for c in cases)


def execute(variant, cases):
    if variant == 'sequential':
        return sequential(cases)
    if variant not in VARIANTS:
        raise ValueError('Unknown variant')
    return concurrent(cases, workers=int(variant.split('-')[1]))


def verify(results, cases, root):
    root = Path(root).resolve()
    expected = manifest(cases)
    if len(results) != len(expected):
        raise AssertionError('Incomplete result')
    paths = []
    normalized = []
    for (index, upload), item, case in zip(results, expected, cases):
        path = Path(upload.storage_path).resolve()
        assert path.parent == root and path.name == upload.stored_name
        actual = (index, upload.original_name, upload.mime_type, upload.size, upload.previewable)
        assert actual == (item['index'], item['name'], item['mime'], item['size'], False)
        with path.open('rb') as stream:
            payload = stream.read()
        assert payload == b''.join(case.blocks), 'File bytes differ'
        assert hashlib.sha256(payload).hexdigest() == item['sha256']
        paths.append(path)
        normalized.append(dict(**item, previewable=False))
    assert len(set(paths)) == len(cases)
    assert set(root.iterdir()) == set(paths), 'Staging or unexpected files remain'
    return normalized


def cleanup(root):
    # Called only for the newly owned, isolated directory, after all workers joined.
    root = Path(root)
    for path in root.iterdir():
        if not path.is_file() or path.is_symlink():
            raise RuntimeError('Unexpected entry in isolated storage')
        path.unlink()
    if any(root.iterdir()):
        raise RuntimeError('Storage cleanup incomplete')
