from pathlib import Path

import pytest
from fastapi import Request
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError

from app.core.config import settings
from app.models import FileResource
from tests.test_material_files import files_case, link_student
from tests.test_teacher_schedule import schedule_case


URL = '/api/student/files/upload'
HEADERS = {'X-Filename': 'answer.bin', 'Content-Type': 'application/octet-stream'}


def saved_rows(case):
    with case['sessions']() as db:
        return [(item.id, item.owner_id, item.size, Path(item.storage_path)) for item in db.scalars(select(FileResource))]


def assert_no_saved_file(case):
    assert not saved_rows(case)
    assert not list(Path(settings.file_storage_path).glob('*'))


@pytest.mark.parametrize("mime_type", ["application/octet-stream", None])
def test_student_upload_consumes_stream_without_buffering_request_body(files_case, monkeypatch, mime_type):
    link_student(files_case)
    original_body = Request.body
    async def body(request):
        assert request.url.path != URL, 'student upload must stream the body'
        return await original_body(request)
    monkeypatch.setattr(Request, 'body', body)
    headers = {'X-Filename': 'answer.bin'}
    if mime_type is not None:
        headers['Content-Type'] = mime_type
    response = files_case['student_client'].post(URL, content=b'abc\x00def', headers=headers)
    assert response.status_code == 200, response.text
    assert set(response.json()) == {'ok', 'file'} and response.json()['ok'] is True
    assert response.json()['file']['mime_type'] == mime_type
    file_id, owner, size, path = saved_rows(files_case)[0]
    assert (file_id, owner, size) == (response.json()['file']['id'], files_case['student_user_id'], 7)
    with files_case['sessions']() as db:
        assert db.get(FileResource, file_id).mime_type == mime_type
    assert path.read_bytes() == b'abc\x00def'
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize('case,status', [('empty',422), ('anonymous',401), ('teacher',403), ('unlinked',403), ('csrf',403)])
def test_student_upload_rejects_before_creating_file(files_case, case, status):
    client = files_case['student_client']
    if case != 'unlinked':
        link_student(files_case)
    if case == 'anonymous':
        client.cookies.clear()
    elif case == 'teacher':
        client = files_case['client']
    elif case == 'csrf':
        client.headers.pop('X-CSRF-Token')
    response = client.post(URL, content=b'' if case == 'empty' else b'abc', headers=HEADERS)
    assert response.status_code == status, response.text
    assert_no_saved_file(files_case)


@pytest.mark.parametrize('hook,committed', [('before_commit', False), ('after_commit', True)])
def test_student_upload_recovers_file_consistently_on_db_error(files_case, hook, committed):
    link_student(files_case)
    sessions = files_case['sessions']
    def fail(_db):
        raise OperationalError('private query', {}, RuntimeError('DO-NOT-DISCLOSE'))
    event.listen(sessions.class_, hook, fail)
    try:
        response = files_case['student_client'].post(URL, content=b'abc', headers=HEADERS)
    finally:
        event.remove(sessions.class_, hook, fail)
    assert response.status_code == 503 and 'DO-NOT-DISCLOSE' not in response.text
    if not committed:
        assert_no_saved_file(files_case)
    else:
        [(_, owner, size, path)] = saved_rows(files_case)
        assert owner == files_case['student_user_id'] and size == 3 and path.read_bytes() == b'abc'
        assert list(path.parent.iterdir()) == [path]


def test_student_upload_response_failure_does_not_delete_committed_file(files_case, monkeypatch):
    from app.web import router
    link_student(files_case)
    def fail(_item):
        raise RuntimeError('response formatting refused')
    monkeypatch.setattr(router, 'file_dict', fail)
    with pytest.raises(RuntimeError, match='response formatting refused'):
        files_case['student_client'].post(URL, content=b'abc', headers=HEADERS)
    [(_, _, _, path)] = saved_rows(files_case)
    assert path.read_bytes() == b'abc' and list(path.parent.iterdir()) == [path]
