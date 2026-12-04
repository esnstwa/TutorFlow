"""Потоковое сохранение одного вложения ученика с владением временным файлом."""
from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterable
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import uuid4

from app.storage import FileStorageError, StoredUpload, storage_root, validate_filename

logger = logging.getLogger(__name__)


def _unlink_after_failure(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.warning('Student attachment cleanup failed; storage reconciliation may be needed')


def _publish(staging: Path, final: Path) -> None:
    # Windows отказывает при существующей цели; POSIX rename заменил бы её.
    if os.name == 'nt':
        os.rename(staging, final)
        return
    os.link(staging, final)
    try:
        staging.unlink()
    except OSError:
        _unlink_after_failure(final)  # Удаляем только созданную нами ссылку.
        raise


@contextmanager
def _owned_file(path: Path):
    """Владеет открытым объектом; вторичная ошибка закрытия не заменяет первичную."""
    opened = path.open('xb')
    try:
        yield opened
    except BaseException:
        try:
            opened.close()
        except BaseException:
            logger.warning('Student attachment close failed during error handling')
        raise
    else:
        opened.close()


async def store_student_attachment(
    original_name: str,
    chunks: AsyncIterable[bytes],
    *,
    mime_type: str | None,
) -> StoredUpload:
    """Сохраняет заимствованный поток bytes; возвращает метаданные закрытого файла.

    Вход: декодированное имя, поток до EOF, MIME или None; пустые блоки пропускаются.
    Функция владеет только созданным файлом, не закрывает источник и не работает с БД.
    Ошибки: пустой поток — FileStorageError(422), файловый отказ — 503;
    исключения источника и отмена передаются вызывающему коду.
    После возврата за итоговый путь отвечает вызывающий слой сохранения метаданных.
    Контракт и пример: docs/mdk01.04/pz03/student/ATTACHMENT-CONTRACT.md.
    """
    suffix = Path(original_name).suffix[:16]
    stored_name = validate_filename(f'{uuid4().hex}{suffix}')
    staging = None
    opened = None
    size = 0
    source_error = None
    iterator = aiter(chunks)
    try:
        with ExitStack() as files:
            while True:
                try:
                    chunk = await anext(iterator)
                except StopAsyncIteration:
                    break
                except OSError as error:
                    source_error = error
                    raise
                if not chunk:
                    continue
                if opened is None:
                    root = storage_root()
                    candidate = root / f'.{stored_name}.uploading'
                    opened = files.enter_context(_owned_file(candidate))
                    staging = candidate  # Владение путём возникает после успешного открытия.
                written = opened.write(chunk)
                if written != len(chunk):
                    raise OSError('Short attachment write')
                size += written

        if staging is None:
            raise FileStorageError(422, 'Файл пуст')
        final = staging.with_name(stored_name)
        _publish(staging, final)
        return StoredUpload(original_name, stored_name, str(final), mime_type, size, False)
    except BaseException as error:
        if staging is not None:
            _unlink_after_failure(staging)
        if isinstance(error, OSError) and error is not source_error:
            raise FileStorageError(503, 'Не удалось сохранить вложение') from None
        raise
