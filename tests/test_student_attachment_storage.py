import asyncio
import os
from pathlib import Path
from uuid import UUID

import pytest
from starlette.requests import ClientDisconnect

from app.core.config import settings
from app.storage import FileStorageError


async def chunks(*parts):
    for part in parts:
        yield part


@pytest.fixture
def storage_case(monkeypatch, tmp_path):
    from app.student import attachment_storage as storage

    monkeypatch.setattr(settings, 'file_storage_path', str(tmp_path))
    identifier = UUID(int=1)
    monkeypatch.setattr(storage, 'uuid4', lambda: identifier)
    return storage, tmp_path / f'.{identifier.hex}.bin.uploading', tmp_path / f'{identifier.hex}.bin'


def watch_file(monkeypatch, staging, *, fail_write=False, fail_close=False):
    original_open = Path.open
    opened = []

    class ObservedFile:
        def __init__(self, raw):
            self.raw = raw
            self.writes = 0

        def write(self, data):
            self.writes += 1
            if fail_write and self.writes == 2:
                assert self.raw.tell() == 3
                assert staging.read_bytes() == b'abc'
                raise OSError('PRIVATE write')
            # Наблюдатель сбрасывает буфер, чтобы проверить реальные байты до отказа.
            written = self.raw.write(data)
            self.raw.flush()
            return written

        def close(self):
            self.raw.close()
            if fail_close:
                raise OSError('PRIVATE close')

    def open_file(path, *args, **kwargs):
        raw = original_open(path, *args, **kwargs)
        if path == staging and args == ('xb',):
            opened.append(raw)
            return ObservedFile(raw)
        return raw

    monkeypatch.setattr(Path, 'open', open_file)
    return opened


def test_success_preserves_existing_payload_contract(storage_case, monkeypatch):
    storage, staging, final = storage_case
    opened = watch_file(monkeypatch, staging)
    upload = asyncio.run(storage.store_student_attachment('answer.bin', chunks(b'', b'abc', b'def'), mime_type=None))
    assert len(opened) == 1 and opened[0].closed
    assert final.read_bytes() == b'abcdef' and not staging.exists()
    assert (upload.storage_path, upload.size, upload.mime_type) == (str(final), 6, None)


def test_open_error_is_safe_and_does_not_delete_anything(storage_case, monkeypatch):
    storage, staging, final = storage_case
    original_open = Path.open
    def fail_open(path, *args, **kwargs):
        if path == staging:
            raise PermissionError('PRIVATE open')
        return original_open(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'open', fail_open)
    with pytest.raises(FileStorageError) as error:
        asyncio.run(storage.store_student_attachment('answer.bin', chunks(b'abc'), mime_type=None))
    assert error.value.status_code == 503
    assert 'PRIVATE' not in str(error.value) and not staging.exists() and not final.exists()


@pytest.mark.parametrize('location', ['staging', 'final'])
def test_collision_never_overwrites_existing_file(storage_case, location):
    storage, staging, final = storage_case
    existing = staging if location == 'staging' else final
    existing.write_bytes(b'previous')
    with pytest.raises(FileStorageError):
        asyncio.run(storage.store_student_attachment('answer.bin', chunks(b'new'), mime_type=None))
    assert list(existing.parent.iterdir()) == [existing] and existing.read_bytes() == b'previous'


@pytest.mark.parametrize('failure', ['write', 'close', 'publish', 'disconnect', 'cancel'])
def test_failure_after_open_closes_the_real_file(storage_case, monkeypatch, failure):
    storage, staging, final = storage_case
    opened = watch_file(monkeypatch, staging, fail_write=failure == 'write', fail_close=failure == 'close')
    if failure == 'publish':
        def fail_publish(*_):
            assert opened[0].closed and staging.read_bytes() == b'abcdef'
            raise OSError('PRIVATE publish')
        monkeypatch.setattr(os, 'rename' if os.name == 'nt' else 'link', fail_publish)
    async def source():
        yield b'abc'
        assert staging.exists() and not opened[0].closed and opened[0].tell() == 3
        assert staging.read_bytes() == b'abc'
        if failure == 'disconnect':
            raise ClientDisconnect()
        if failure == 'cancel':
            asyncio.current_task().cancel()
            await asyncio.sleep(0)
        yield b'def'
    expected = {'disconnect': ClientDisconnect, 'cancel': asyncio.CancelledError}.get(failure, FileStorageError)
    with pytest.raises(expected) as error:
        asyncio.run(storage.store_student_attachment('answer.bin', source(), mime_type=None))
    assert 'PRIVATE' not in str(error.value)
    assert len(opened) == 1 and opened[0].closed
    assert list(staging.parent.iterdir()) == []
    print(f'case={failure}; real_file_closed={opened[0].closed}; directory_empty=True; success_not_returned=True')


def test_empty_stream_does_not_open_file(storage_case, monkeypatch):
    storage, staging, final = storage_case
    opened = watch_file(monkeypatch, staging)
    with pytest.raises(FileStorageError) as error:
        asyncio.run(storage.store_student_attachment('answer.bin', chunks(b'', b''), mime_type=None))
    assert error.value.status_code == 422 and not opened and not final.exists()


def test_secondary_errors_do_not_replace_stream_error(storage_case, monkeypatch, caplog):
    storage, staging, final = storage_case
    opened = watch_file(monkeypatch, staging, fail_close=True)
    original_unlink = Path.unlink
    def fail_unlink(path, *args, **kwargs):
        if path == staging:
            raise PermissionError('PRIVATE cleanup')
        return original_unlink(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'unlink', fail_unlink)
    disconnect = ClientDisconnect()
    async def source():
        yield b'abc'
        raise disconnect
    with pytest.raises(ClientDisconnect) as error:
        asyncio.run(storage.store_student_attachment('answer.bin', source(), mime_type=None))
    assert error.value is disconnect and opened[0].closed
    assert staging.read_bytes() == b'abc' and not final.exists()
    assert 'close' in caplog.text and 'cleanup' in caplog.text and 'PRIVATE' not in caplog.text


@pytest.mark.parametrize('secondary_failure', [False, True])
def test_input_oserror_identity_survives_cleanup(storage_case, monkeypatch, secondary_failure):
    storage, staging, final = storage_case
    opened = watch_file(monkeypatch, staging, fail_close=secondary_failure)
    original_unlink = Path.unlink
    if secondary_failure:
        def fail_unlink(path, *args, **kwargs):
            if path == staging:
                raise PermissionError('PRIVATE cleanup')
            return original_unlink(path, *args, **kwargs)
        monkeypatch.setattr(Path, 'unlink', fail_unlink)
    primary = OSError('PRIVATE source')
    async def source():
        yield b'abc'
        assert staging.read_bytes() == b'abc'
        raise primary
    with pytest.raises(OSError) as caught:
        asyncio.run(storage.store_student_attachment('answer.bin', source(), mime_type=None))
    assert caught.value is primary
    assert len(opened) == 1 and opened[0].closed and not final.exists()
    if secondary_failure:
        assert staging.read_bytes() == b'abc'
    else:
        assert list(staging.parent.iterdir()) == []
