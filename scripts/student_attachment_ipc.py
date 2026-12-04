"""Учебный однонаправленный обмен синтетическими метаданными через anonymous pipe."""

import argparse
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

MAX_BODY = 65536
SAMPLES = (
    {"attachment_id": 1, "original_name": "ответ.txt", "size": 45056},
    {"attachment_id": 2, "original_name": "решение.pdf", "size": 128},
)


class ProtocolError(ValueError):
    """Некорректный или неполный кадр."""


class TruncatedFrame(ProtocolError):
    """EOF внутри кадра."""


class WriteFailure(OSError):
    """Кадр не удалось полностью передать."""


def validate_metadata(value):
    if not isinstance(value, dict) or set(value) != {
        "attachment_id", "original_name", "size"
    }:
        raise ProtocolError("Ожидаются ровно три поля метаданных")
    if type(value["attachment_id"]) is not int or value["attachment_id"] <= 0:
        raise ProtocolError("attachment_id должен быть положительным целым")
    if not isinstance(value["original_name"], str) or not value["original_name"]:
        raise ProtocolError("original_name должен быть непустой строкой")
    if type(value["size"]) is not int or value["size"] < 0:
        raise ProtocolError("size должен быть неотрицательным целым")
    return value


def encode_frame(metadata):
    validate_metadata(metadata)
    try:
        body = json.dumps(metadata, ensure_ascii=False, separators=(",", ":"),
                          allow_nan=False).encode("utf-8")
    except (ValueError, UnicodeError) as exc:
        raise ProtocolError("Невозможно закодировать метаданные") from exc
    if not 1 <= len(body) <= MAX_BODY:
        raise ProtocolError("Размер тела вне диапазона 1..65536")
    return struct.pack("!I", len(body)) + body


def read_exact(reader, count, *, allow_eof=False, read_size=4096):
    if read_size <= 0:
        raise ValueError("read_size должен быть положительным")
    data = bytearray()
    while len(data) < count:
        chunk = reader.read(min(count - len(data), read_size))
        if not chunk:
            if not data and allow_eof:
                return None
            raise TruncatedFrame("EOF внутри заголовка или тела")
        data.extend(chunk)
    return bytes(data)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError("Повторный ключ JSON")
        result[key] = value
    return result


def receive_frame(reader, *, read_size=4096):
    header = read_exact(reader, 4, allow_eof=True, read_size=read_size)
    if header is None:
        return None
    length = struct.unpack("!I", header)[0]
    if not 1 <= length <= MAX_BODY:
        raise ProtocolError("Размер тела вне диапазона 1..65536")
    body = read_exact(reader, length, read_size=read_size)
    try:
        value = json.loads(body.decode("utf-8"), object_pairs_hook=unique_object)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ProtocolError("Некорректный JSON UTF-8") from exc
    return validate_metadata(value)


def write_frame(writer, metadata, *, fragment_size=4096):
    if fragment_size <= 0:
        raise ValueError("fragment_size должен быть положительным")
    frame = encode_frame(metadata)
    offset = 0
    while offset < len(frame):
        part = frame[offset:offset + fragment_size]
        try:
            written = writer.write(part)
        except OSError as exc:
            raise WriteFailure("Ошибка записи в канал") from exc
        if written is None or written <= 0 or written > len(part):
            raise WriteFailure("Запись не продвинулась корректно")
        offset += written


def announce(event, **details):
    print(json.dumps({"event": event, "pid": os.getpid(), **details}), flush=True)


def receive(read_size):
    announce("receiver-start")
    try:
        with sys.stdin.buffer as reader:
            while True:
                metadata = receive_frame(reader, read_size=read_size)
                if metadata is None:
                    announce("receiver-eof")
                    return 0
                announce("received", metadata=metadata)
    except (ProtocolError, OSError) as exc:
        announce("receiver-error", error=str(exc))
        return 2


def send(fragment_size, read_size, pause_before_close=False):
    announce("sender-start")
    command = [sys.executable, str(Path(__file__).resolve()), "receive",
               "--read-size", str(read_size)]
    try:
        # У ребёнка только stdin-чтение; родитель владеет только концом записи.
        with subprocess.Popen(command, stdin=subprocess.PIPE, bufsize=0,
                              close_fds=True) as child:
            with child.stdin as writer:
                for metadata in SAMPLES:
                    write_frame(writer, metadata, fragment_size=fragment_size)
                if pause_before_close:
                    announce("sender-paused", writer_fd=writer.fileno())
                    input("Enter: закрыть writer; получатель завершится по EOF.\n")
            returncode = child.wait()
    except (OSError, EOFError) as exc:
        announce("sender-error", error=str(exc))
        return 3
    announce("sender-done", receiver_exit=returncode)
    return returncode


def positive_int(text):
    value = int(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("Нужно положительное целое")
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=("send", "receive"))
    parser.add_argument("--fragment-size", type=positive_int, default=4096)
    parser.add_argument("--read-size", type=positive_int, default=4096)
    parser.add_argument("--pause-before-close", action="store_true")
    args = parser.parse_args()
    if args.role == "receive":
        return receive(args.read_size)
    return send(args.fragment_size, args.read_size, args.pause_before_close)


if __name__ == "__main__":
    raise SystemExit(main())
