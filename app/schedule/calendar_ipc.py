"""Byte framing for a local one-way pipe carrying calendar snapshots."""

import json
import os
from collections.abc import Callable, Iterator
from typing import Any

HEADER_SIZE = 4
MAX_BODY_SIZE = 4096


class FrameError(ValueError):
    """The stream contains an incomplete or invalid frame."""


def encode_frame(event: dict[str, Any]) -> bytes:
    body = json.dumps(event, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(body) > MAX_BODY_SIZE:
        raise FrameError("invalid frame size")
    return len(body).to_bytes(HEADER_SIZE, "big") + body


def write_all(fd: int, data: bytes) -> None:
    remaining = memoryview(data)
    while remaining:
        written = os.write(fd, remaining)
        if not written:
            raise OSError("pipe write made no progress")
        remaining = remaining[written:]


def _read_exact(
    fd: int,
    size: int,
    read: Callable[[int, int], bytes],
    *,
    eof_allowed: bool = False,
) -> bytes | None:
    data = bytearray()
    while len(data) < size:
        chunk = read(fd, size - len(data))
        if not chunk:
            if eof_allowed and not data:
                return None
            raise FrameError("EOF inside frame")
        data.extend(chunk)
    return bytes(data)


def _reject_constant(value: str) -> None:
    raise FrameError(f"invalid JSON constant: {value}")


def read_events(
    fd: int, *, read: Callable[[int, int], bytes] = os.read
) -> Iterator[dict[str, Any]]:
    while (header := _read_exact(fd, HEADER_SIZE, read, eof_allowed=True)) is not None:
        size = int.from_bytes(header, "big")
        if not 1 <= size <= MAX_BODY_SIZE:
            raise FrameError(f"invalid frame size: {size}")
        body = _read_exact(fd, size, read)
        assert body is not None
        try:
            event = json.loads(body.decode("utf-8"), parse_constant=_reject_constant)
        except (UnicodeError, ValueError, RecursionError) as error:
            raise FrameError("invalid UTF-8/JSON payload") from error
        if not isinstance(event, dict):
            raise FrameError("expected a JSON object")
        yield event
