"""Передача опубликованного вложения из ученического запроса в транзакцию БД."""
from __future__ import annotations

import logging
from pathlib import Path
from threading import Lock

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from app.materials import _discard_uncommitted_upload
from app.models import FileResource

logger = logging.getLogger(__name__)


class StudentAttachmentPersistence:
    """До старта worker файл принадлежит запросу, после — операции сохранения."""

    def __init__(self, session_type, bind, owner_id, upload, *, title, kind, serialize):
        self._session_type = session_type
        self._bind = bind
        self._serialize = serialize
        self.owner_id = owner_id
        self.upload = upload
        self.title = title
        self.kind = kind
        self._lock = Lock()
        self._started = False
        self._cancelled = False

    def cancel_before_start(self):
        """Удаляет только свой файл, когда worker ещё не мог начать commit."""
        with self._lock:
            if self._started:
                return
            self._cancelled = True
            self._discard_unpersisted_file()

    def _discard_unpersisted_file(self):
        try:
            Path(self.upload.storage_path).unlink(missing_ok=True)
        except BaseException:
            logger.warning('Student attachment cleanup failed before persistence')

    def __call__(self):
        with self._lock:
            if self._cancelled:
                return None  # Отложенный worker не должен сохранять отменённую загрузку.
            self._started = True
        # Session запроса не передаётся потоку; весь цикл собственной Session — внутри worker.
        with self._session_type(bind=self._bind, autoflush=False, expire_on_commit=False) as db:
            try:
                db.connection()
            except BaseException as error:
                # INSERT ещё не выполнялся: для удаления своего файла проверка БД не нужна.
                self._discard_unpersisted_file()
                if isinstance(error, Exception):
                    raise HTTPException(status_code=503, detail='Не удалось сохранить вложение') from None
                raise
            item = self._persist(db)
            return self._serialize(item)

    def _persist(self, db):
        try:
            item = FileResource(
                owner_id=self.owner_id, original_name=self.upload.original_name,
                stored_name=self.upload.stored_name, storage_path=self.upload.storage_path,
                mime_type=self.upload.mime_type, size=self.upload.size,
                title=self.title, kind=self.kind,
            )
            db.add(item)
            db.commit()
            return item
        except BaseException as error:
            # Общая компенсация проверяет ссылку в БД; при неизвестном исходе не удаляет файл.
            try:
                _discard_uncommitted_upload(db, self.upload)
            except BaseException:
                logger.warning('Student attachment transaction cleanup failed')
            if isinstance(error, IntegrityError):
                raise HTTPException(status_code=422, detail='Данные нарушают ограничения') from error
            if isinstance(error, HTTPException):
                raise
            if isinstance(error, Exception):
                raise HTTPException(status_code=503, detail='Не удалось подтвердить сохранение. Проверьте список материалов перед повтором.') from None
            raise
