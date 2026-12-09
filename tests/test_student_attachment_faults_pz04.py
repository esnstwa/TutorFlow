"""Р2: явно включаемые учебные отказы; в приложении и wheel не используются."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

import pytest
from sqlalchemy import event, select
from starlette.requests import ClientDisconnect

from app.models import FileResource, User
from app.storage import FileStorageError
from tests.conftest import TEST_ENGINE, TestingSessionLocal
from tests.test_student_attachment_storage import storage_case, watch_file

pytestmark = pytest.mark.skipif(
    os.environ.get('TUTORFLOW_ATTACHMENT_FAULTS') != '1',
    reason='Учебные отказы отключены: требуется TUTORFLOW_ATTACHMENT_FAULTS=1',
)
ROOT = Path(__file__).resolve().parents[1]
MATERIALS = ROOT / 'docs/mdk03.02/pz04/student/r2'


def db_snapshot():
    with TestingSessionLocal() as db:
        return [tuple(getattr(row, name) for name in (
            'id', 'owner_id', 'original_name', 'stored_name', 'storage_path',
            'mime_type', 'size', 'title', 'kind', 'description', 'url'))
            for row in db.scalars(select(FileResource).order_by(FileResource.id))]


@pytest.mark.parametrize('case', ['O1', 'O2'])
def test_attachment_fault(case, storage_case, monkeypatch):
    seal = json.loads((MATERIALS / 'evidence/expectations-seal.json').read_text(encoding='utf-8'))
    expectation_hash = hashlib.sha256((MATERIALS / 'EXPECTATIONS.md').read_bytes()).hexdigest()
    assert expectation_hash == seal['sha256']
    started = datetime.now(timezone.utc)
    assert datetime.fromisoformat(seal['recorded_at_utc']) < started
    output = os.environ.get('TUTORFLOW_ATTACHMENT_FAULT_OUTPUT')
    assert output, 'Укажите отдельный TUTORFLOW_ATTACHMENT_FAULT_OUTPUT для нового запуска'
    out = Path(output); out.mkdir(parents=True, exist_ok=True)
    record_path = out / f'{case}.json'
    assert not record_path.exists(), 'Исторический результат не перезаписывается'
    storage, staging, final = storage_case
    preserved = staging.parent / 'preserved.bin'
    previous_bytes = b'previous-student-attachment'
    preserved.write_bytes(previous_bytes)
    before_hash = hashlib.sha256(preserved.read_bytes()).hexdigest()
    with TestingSessionLocal() as db:
        user = User(email=f'fault-{uuid4().hex}@example.com', first_name='Анна',
                    last_name='', role='student', password_hash='unused-synthetic')
        db.add(user); db.flush(); owner_id = user.id
        item = FileResource(owner_id=owner_id, original_name=preserved.name,
                            stored_name=preserved.name, storage_path=str(preserved),
                            mime_type=None, size=len(previous_bytes), title='Synthetic previous file')
        db.add(item); db.commit(); item_id = item.id
    phase = {'active': False, 'module_statements': 0, 'module_checkouts': 0, 'outstanding': 0}
    def statement(*_):
        if phase['active']: phase['module_statements'] += 1
    def checkout(*_):
        phase['outstanding'] += 1
        if phase['active']: phase['module_checkouts'] += 1
    def checkin(*_):
        phase['outstanding'] -= 1
    event.listen(TEST_ENGINE, 'before_cursor_execute', statement)
    event.listen(TEST_ENGINE, 'checkout', checkout)
    event.listen(TEST_ENGINE, 'checkin', checkin)
    try:
        before_db = db_snapshot()
        spec = importlib.util.spec_from_file_location('r1_resource_observer',
            ROOT / 'docs/mdk03.02/pz04/student/r1/diagnose_resources.py')
        observer = importlib.util.module_from_spec(spec); spec.loader.exec_module(observer)
        observer.process_resources()  # Загружаем измерительные API до точки «до».
        before_resources = observer.process_resources()
        opened = watch_file(monkeypatch, staging)
        observed = {'fault_triggered': False, 'first_block_hex': None, 'bytes_before_fault': 0}
        primary = PermissionError('SYNTHETIC denied open') if case == 'O1' else ClientDisconnect()
        if case == 'O1':
            tracked_open = Path.open
            def denied_open(path, *args, **kwargs):
                if path == staging and args == ('xb',):
                    observed['fault_triggered'] = True
                    raise primary
                return tracked_open(path, *args, **kwargs)
            monkeypatch.setattr(Path, 'open', denied_open)
        async def source():
            yield b'abc'
            if case == 'O2':
                assert len(opened) == 1 and not opened[0].closed
                assert opened[0].tell() == 3
                observed['first_block_hex'] = staging.read_bytes().hex()
                assert observed['first_block_hex'] == b'abc'.hex()
                observed['bytes_before_fault'] = opened[0].tell()
                observed['fault_triggered'] = True
                raise primary
        caught = None; success_returned = False
        phase['active'] = True
        try:
            asyncio.run(storage.store_student_attachment('answer.bin', source(), mime_type=None))
            success_returned = True
        except BaseException as error:
            caught = error
        finally:
            phase['active'] = False
        after_resources = observer.process_resources()
        after_db = db_snapshot()
        after_hash = hashlib.sha256(preserved.read_bytes()).hexdigest() if preserved.exists() else None
        checks = {
            'fault_triggered': observed['fault_triggered'],
            'no_false_success': not success_returned,
            'expected_exception': (isinstance(caught, FileStorageError) and caught.status_code == 503
                and 'SYNTHETIC' not in str(caught)) if case == 'O1' else caught is primary,
            'file_objects': len(opened) == (0 if case == 'O1' else 1) and all(f.closed for f in opened),
            'recorded_block': case == 'O1' or (observed['bytes_before_fault'] == 3
                                             and observed['first_block_hex'] == '616263'),
            'previous_file_unchanged': before_hash == after_hash and preserved.read_bytes() == previous_bytes,
            'own_staging_and_final_absent': not staging.exists() and not final.exists(),
            'directory_only_previous_file': sorted(p.name for p in staging.parent.iterdir()) == [preserved.name],
            'db_unchanged': before_db == after_db,
            'no_db_operations_in_module': phase['module_statements'] == phase['module_checkouts'] == 0,
            'connections_returned': phase['outstanding'] == 0,
        }
        sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
        record = dict(case=case, started_at_utc=started.isoformat(), source_sha=sha,
            expectations_sha256=expectation_hash, fault=type(primary).__name__, **observed,
            exception=type(caught).__name__ if caught is not None else None,
            exception_status_code=getattr(caught, 'status_code', None),
            exception_detail=str(caught), same_primary_exception=caught is primary,
            success_returned=success_returned, http_executed=False, persistence_executed=False,
            existing_file_sha256_before=before_hash, existing_file_sha256_after=after_hash,
            real_files_opened=len(opened), real_files_closed=sum(f.closed for f in opened),
            staging_exists=staging.exists(), final_exists=final.exists(),
            directory_entries=sorted(p.name for p in staging.parent.iterdir()),
            db_rows_before=len(before_db), db_rows_after=len(after_db),
            db_snapshot_sha256_before=hashlib.sha256(repr(before_db).encode()).hexdigest(),
            db_snapshot_sha256_after=hashlib.sha256(repr(after_db).encode()).hexdigest(),
            db_module_statements=phase['module_statements'], db_module_checkouts=phase['module_checkouts'],
            control_connections_checked_out=phase['outstanding'],
            resources_before=before_resources, resources_after=after_resources,
            python=sys.version, dev_mode=sys.flags.dev_mode,
            checks=checks, status='PASS' if all(checks.values()) else 'FAIL')
        record_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f"\nCASE {case}: fault={record['fault']}; triggered={observed['fault_triggered']}; "
              f"written_before_fault={observed['bytes_before_fault']}; bytes_hex={observed['first_block_hex']}")
        print(f"REACTION {record['exception']}; exception_status_code={record['exception_status_code']}; "
              f"same_primary={record['same_primary_exception']}; HTTP_EXECUTED=False")
        print(f"DATA previous_file_unchanged={checks['previous_file_unchanged']}; sha256={after_hash}")
        print(f"FILES opened={len(opened)}; closed={record['real_files_closed']}; "
              f"staging={record['staging_exists']}; final={record['final_exists']}; dir={record['directory_entries']}")
        print(f"DB rows={len(before_db)}->{len(after_db)}; unchanged={checks['db_unchanged']}; "
              f"module_statements={phase['module_statements']}; module_checkouts={phase['module_checkouts']}; "
              f"checked_out={phase['outstanding']}")
        print(f"RESOURCES PID={before_resources['pid']}; HANDLE="
              f"{before_resources['handles']}->{after_resources['handles']}; "
              f"THREAD={before_resources['threads']}->{after_resources['threads']}")
        print(f"RESULT {record['status']}; success_returned={success_returned}; "
              f"expectations_sha256={expectation_hash}")
        assert all(checks.values()), checks
    finally:
        event.remove(TEST_ENGINE, 'before_cursor_execute', statement)
        event.remove(TEST_ENGINE, 'checkout', checkout)
        event.remove(TEST_ENGINE, 'checkin', checkin)
        with TestingSessionLocal() as db:
            row = db.get(FileResource, item_id)
            if row is not None: db.delete(row)
            row = db.get(User, owner_id)
            if row is not None: db.delete(row)
            db.commit()
