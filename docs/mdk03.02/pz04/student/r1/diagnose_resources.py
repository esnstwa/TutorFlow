"""Изолированный наблюдатель ресурсов ученического сохранения, результат Р1."""
from __future__ import annotations

import argparse
import asyncio
import ctypes
from ctypes import wintypes as W
from concurrent.futures import ThreadPoolExecutor
import gc
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import warnings

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(ROOT))
os.environ['DATABASE_URL'] = 'sqlite+pysqlite:///:memory:'


class Memory(ctypes.Structure):
    _fields_ = [('cb', W.DWORD), ('faults', W.DWORD)] + [
        (name, ctypes.c_size_t) for name in ('peak_ws', 'ws', 'peak_paged', 'paged',
                                           'peak_nonpaged', 'nonpaged', 'pagefile',
                                           'peak_pagefile', 'private')]


class ThreadEntry(ctypes.Structure):
    _fields_ = [(name, W.DWORD) for name in ('size', 'usage', 'tid', 'pid')] + [
        ('base', W.LONG), ('delta', W.LONG), ('flags', W.DWORD)]


def process_resources():
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    p = ctypes.WinDLL('psapi', use_last_error=True)
    k.GetCurrentProcess.restype = W.HANDLE
    process = k.GetCurrentProcess()
    k.GetProcessHandleCount.argtypes = [W.HANDLE, ctypes.POINTER(W.DWORD)]
    k.GetProcessTimes.argtypes = [W.HANDLE] + [ctypes.POINTER(W.FILETIME)] * 4
    p.GetProcessMemoryInfo.argtypes = [W.HANDLE, ctypes.POINTER(Memory), W.DWORD]
    count = W.DWORD()
    mem = Memory(); mem.cb = ctypes.sizeof(mem)
    times = [W.FILETIME() for _ in range(4)]
    for ok in (k.GetProcessHandleCount(process, ctypes.byref(count)),
               p.GetProcessMemoryInfo(process, ctypes.byref(mem), mem.cb),
               k.GetProcessTimes(process, *(ctypes.byref(t) for t in times))):
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())
    k.CreateToolhelp32Snapshot.argtypes = [W.DWORD, W.DWORD]
    k.CreateToolhelp32Snapshot.restype = W.HANDLE
    k.Thread32First.argtypes = k.Thread32Next.argtypes = [W.HANDLE, ctypes.POINTER(ThreadEntry)]
    k.CloseHandle.argtypes = [W.HANDLE]
    snapshot = k.CreateToolhelp32Snapshot(4, 0)
    if snapshot == W.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    threads = 0
    try:
        entry = ThreadEntry(); entry.size = ctypes.sizeof(entry)
        ok = k.Thread32First(snapshot, ctypes.byref(entry))
        while ok:
            threads += entry.pid == os.getpid()
            ok = k.Thread32Next(snapshot, ctypes.byref(entry))
    finally:
        k.CloseHandle(snapshot)
    seconds = lambda t: ((t.dwHighDateTime << 32) + t.dwLowDateTime) / 10_000_000
    return dict(pid=os.getpid(), handles=count.value, threads=threads,
                working_set_bytes=mem.ws, private_bytes=mem.private,
                cpu_user_seconds=seconds(times[3]), cpu_kernel_seconds=seconds(times[2]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--cycles', type=int, default=30)
    args = parser.parse_args()
    if os.name != 'nt' or not sys.flags.dev_mode:
        parser.error('Нужны Windows и python -X dev')
    if not 1 <= args.cycles <= 1000:
        parser.error('cycles: от 1 до 1000')
    args.out.mkdir(parents=True, exist_ok=True)
    if (args.out / 'resources.json').exists():
        parser.error('Каталог уже содержит результат; выберите новый --out')
    observed_warnings = []
    original_showwarning = warnings.showwarning
    def showwarning(message, category, filename, lineno, file=None, line=None):
        if issubclass(category, ResourceWarning):
            observed_warnings.append(dict(message=str(message), file=filename, line=lineno))
        original_showwarning(message, category, filename, lineno, file, line)
    warnings.showwarning = showwarning
    warnings.simplefilter('always', ResourceWarning)
    from sqlalchemy import create_engine, delete, event, select, func
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import QueuePool
    from app.core.config import settings
    from app.core.database import Base
    from app.models import User, FileResource
    from app.student import attachment_storage as storage
    from app.student.attachment_upload import StudentAttachmentPersistence
    from app.storage import FileStorageError
    versions = {name: importlib.metadata.version(name) for name in
                ('pytest', 'pydantic', 'email-validator', 'sqlalchemy', 'fastapi',
                 'starlette', 'anyio', 'httpx', 'uvicorn', 'psycopg', 'argon2-cffi')}
    paths = ['app/student/attachment_storage.py', 'app/student/attachment_upload.py',
             'app/web/router.py', 'tests/test_registration_validation.py']
    hashes = {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in paths}
    report = dict(sha=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
                  python=sys.version, os=platform.platform(), versions=versions,
                  dev_mode=sys.flags.dev_mode, resourcewarning='always',
                  cycles_per_batch=args.cycles, batches=3, warmup_cycles=5,
                  payload_bytes=65536, code_sha256=hashes, snapshots=[], warnings=observed_warnings)
    print('SHA', report['sha'], flush=True)
    print('CONFIG', platform.python_version(), platform.platform(),
          'dev_mode=True ResourceWarning=always',
          f'3 batches x {args.cycles} cycles; warmup=5; payload=65536 bytes', flush=True)
    print('DEPENDENCIES', json.dumps(versions), flush=True)
    print('PHASE | PID | HANDLE | THREAD | WS MiB | PRIVATE MiB | CPU s | CLOSED/OPENED | POOL | DIR', flush=True)
    original_open = Path.open
    real_files = []
    counters = dict(success=0, empty_422=0, real_files_opened=0, real_files_closed=0)
    def observed_open(path, *a, **kw):
        raw = original_open(path, *a, **kw)
        if a == ('xb',):
            real_files.append(raw)
            counters['real_files_opened'] += 1
        return raw
    old_storage = settings.file_storage_path
    with tempfile.TemporaryDirectory(prefix='student-r1-', dir=args.out) as temp:
        folder = Path(temp); uploads = folder / 'uploads'; uploads.mkdir()
        settings.file_storage_path = str(uploads)
        engine = create_engine('sqlite+pysqlite:///' + (folder / 'test.db').as_posix(),
                               poolclass=QueuePool, pool_size=1, max_overflow=0,
                               connect_args={'check_same_thread': False})
        @event.listens_for(engine, 'connect')
        def foreign_keys(connection, _):
            cursor = connection.cursor()
            try: cursor.execute('PRAGMA foreign_keys=ON')
            finally: cursor.close()
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            user = User(email='student.r1@example.com', password_hash='unused-synthetic',
                        first_name='Анна', last_name='', role='student')
            db.add(user); db.commit(); owner = user.id
        payload = b'attachment-r1-01' * 4096
        assert len(payload) == 65536
        async def chunks(empty=False):
            if empty:
                yield b''
            else:
                for start in range(0, len(payload), 16384):
                    yield payload[start:start+16384]
        def verify_closed():
            assert real_files and all(f.closed for f in real_files), 'Незакрытый собственный файл'
            counters['real_files_closed'] += len(real_files)
            real_files.clear()
        def snapshot(phase):
            gc.collect()
            assert not real_files and not list(uploads.iterdir())
            assert engine.pool.checkedout() == 0
            data = dict(phase=phase, **process_resources(), pool_checkedout=0,
                        upload_directory_entries=0, **counters)
            report['snapshots'].append(data)
            print(f"{phase} | {data['pid']} | {data['handles']} | {data['threads']} | "
                  f"{data['working_set_bytes']/1048576:.3f} | {data['private_bytes']/1048576:.3f} | "
                  f"{data['cpu_user_seconds']+data['cpu_kernel_seconds']:.6f} | "
                  f"{data['real_files_closed']}/{data['real_files_opened']} | 0 | 0", flush=True)
        try:
            Path.open = observed_open
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix='student-r1') as worker:
                async def cycle():
                    for empty in (False, True, False):
                        if empty:
                            before = counters['real_files_opened']
                            try:
                                await storage.store_student_attachment('answer.bin', chunks(True), mime_type=None)
                            except FileStorageError as error:
                                assert error.status_code == 422
                            else:
                                raise AssertionError('Пустой поток объявлен успешным')
                            assert counters['real_files_opened'] == before and not list(uploads.iterdir())
                            counters['empty_422'] += 1
                            continue
                        upload = await storage.store_student_attachment('answer.bin', chunks(), mime_type=None)
                        verify_closed()
                        path = Path(upload.storage_path)
                        assert path.read_bytes() == payload and upload.size == len(payload)
                        assert list(uploads.iterdir()) == [path]
                        persistence = StudentAttachmentPersistence(Session, engine, owner, upload,
                            title='Synthetic attachment', kind='Файл',
                            serialize=lambda row: dict(id=row.id, size=row.size, owner=row.owner_id))
                        result = await asyncio.get_running_loop().run_in_executor(worker, persistence)
                        assert result['size'] == len(payload) and result['owner'] == owner
                        assert engine.pool.checkedout() == 0
                        with Session(engine) as db:
                            row = db.get(FileResource, result['id'])
                            assert row is not None and row.storage_path == str(path)
                            db.delete(row); db.commit()
                            assert db.scalar(select(func.count()).select_from(FileResource)) == 0
                        path.unlink()
                        assert not list(uploads.iterdir()) and engine.pool.checkedout() == 0
                        counters['success'] += 1
                async def repeat(count):
                    for _ in range(count): await cycle()
                # Измерения ОС и сборка мусора выполняются вне задач приложения.
                with asyncio.Runner() as runner:
                    runner.run(repeat(5))
                    snapshot('idle_after_warmup')
                    for batch in range(1, 4):
                        runner.run(repeat(args.cycles))
                        snapshot(f'idle_after_batch_{batch}')
            engine.dispose()
            snapshot('after_worker_shutdown_and_engine_dispose')
            assert hashes == {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in paths}
            report['status'] = 'PASS' if not observed_warnings else 'REVIEW_RESOURCE_WARNING'
        finally:
            Path.open = original_open
            settings.file_storage_path = old_storage
            engine.dispose()
    report['temporary_directory_removed'] = not folder.exists()
    (args.out / 'resources.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('RESULT', report['status'], 'ResourceWarning='+str(len(observed_warnings)),
          json.dumps(counters), 'temporary_directory_removed='+str(report['temporary_directory_removed']))
    return 0 if report['status'] == 'PASS' else 2


if __name__ == '__main__':
    raise SystemExit(main())
