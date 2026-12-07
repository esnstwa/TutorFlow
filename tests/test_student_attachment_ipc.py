"""Проверки контракта Р2 и реального обмена между процессами."""

import io
import json
import os
import struct
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import student_attachment_ipc as ipc

SCRIPT = Path(ipc.__file__).resolve()


def packed(body):
    return struct.pack("!I", len(body)) + body


def events(output):
    return [json.loads(line) for line in output.splitlines()]


def run_receiver(data):
    return subprocess.run([sys.executable, str(SCRIPT), "receive", "--read-size", "2"],
                          input=data, capture_output=True, timeout=10)


def test_multiple_frames_partial_reads_and_clean_eof():
    stream = io.BytesIO(b"".join(ipc.encode_frame(x) for x in ipc.SAMPLES))
    assert [ipc.receive_frame(stream, read_size=1) for _ in ipc.SAMPLES] == list(ipc.SAMPLES)
    assert ipc.receive_frame(stream) is None
    assert ipc.receive_frame(io.BytesIO()) is None


@pytest.mark.parametrize("data", [b"\x00", b"\x00\x00", b"\x00\x00\x00",
                                 struct.pack("!I", 10), struct.pack("!I", 10) + b"123"])
def test_truncated_frame(data):
    with pytest.raises(ipc.TruncatedFrame):
        ipc.receive_frame(io.BytesIO(data))


@pytest.mark.parametrize("length", [0, ipc.MAX_BODY + 1, 2**32 - 1])
def test_bad_length_rejected_before_body_read(length):
    stream = io.BytesIO(struct.pack("!I", length) + b"unread")
    with pytest.raises(ipc.ProtocolError):
        ipc.receive_frame(stream)
    assert stream.tell() == 4


@pytest.mark.parametrize("body", [b"\xff", b"{", b"[]", b"null", b"\xef\xbb\xbf{}",
    b'{"attachment_id":1,"attachment_id":2,"original_name":"x","size":0}',
    b'{"attachment_id":true,"original_name":"x","size":0}',
    b'{"attachment_id":0,"original_name":"x","size":0}',
    b'{"attachment_id":1,"original_name":"","size":0}',
    b'{"attachment_id":1,"original_name":"x","size":-1}',
    b'{"attachment_id":1,"original_name":"x","size":false}',
    b'{"attachment_id":1,"original_name":"x","size":0,"extra":1}'])
def test_invalid_payload(body):
    with pytest.raises(ipc.ProtocolError):
        ipc.receive_frame(io.BytesIO(packed(body)))


def test_size_boundary_and_sender_rejects_before_writing():
    value = {"attachment_id": 1, "original_name": "x", "size": 0}
    overhead = len(ipc.encode_frame(value)) - 4 - 1
    value["original_name"] = "x" * (ipc.MAX_BODY - overhead)
    frame = ipc.encode_frame(value)
    assert len(frame) == ipc.MAX_BODY + 4
    assert ipc.receive_frame(io.BytesIO(frame)) == value
    value["original_name"] += "x"
    output = io.BytesIO()
    with pytest.raises(ipc.ProtocolError):
        ipc.write_frame(output, value)
    assert output.getvalue() == b""


def test_partial_writes_are_completed():
    class PartialWriter(io.BytesIO):
        def write(self, data):
            return super().write(data[:2])

    writer = PartialWriter()
    ipc.write_frame(writer, ipc.SAMPLES[0], fragment_size=3)
    assert writer.getvalue() == ipc.encode_frame(ipc.SAMPLES[0])


@pytest.mark.parametrize("progress", [None, 0, -1, 100000])
def test_invalid_write_progress(progress):
    class Writer:
        def write(self, data):
            return progress

    with pytest.raises(ipc.WriteFailure):
        ipc.write_frame(Writer(), ipc.SAMPLES[0])


def test_closed_pipe_reader_is_write_failure():
    reader, writer = os.pipe()
    os.close(reader)
    with os.fdopen(writer, "wb", buffering=0) as stream:
        with pytest.raises(ipc.WriteFailure) as raised:
            ipc.write_frame(stream, ipc.SAMPLES[0])
        assert isinstance(raised.value.__cause__, OSError)
    assert stream.closed


def test_read_os_error_is_not_eof():
    class Reader:
        def read(self, size):
            raise OSError("synthetic read failure")

    with pytest.raises(OSError, match="synthetic read failure"):
        ipc.receive_frame(Reader())


def test_receiver_closes_input_after_read_error(monkeypatch):
    class FailingInput(io.BytesIO):
        def read(self, size):
            raise OSError("synthetic read failure")

    reader = FailingInput()
    monkeypatch.setattr(ipc.sys, "stdin", SimpleNamespace(buffer=reader))
    assert ipc.receive(2) == 2
    assert reader.closed


def test_sender_closes_writer_and_waits_after_write_failure(monkeypatch):
    children = []
    original_popen = subprocess.Popen

    def start(*args, **kwargs):
        child = original_popen(*args, **kwargs)
        children.append(child)
        return child

    def fail_write(*args, **kwargs):
        raise ipc.WriteFailure("synthetic write failure")

    monkeypatch.setattr(ipc.subprocess, "Popen", start)
    monkeypatch.setattr(ipc, "write_frame", fail_write)
    assert ipc.send(1, 2) == 3
    assert children[0].stdin.closed
    assert children[0].returncode == 0


@pytest.mark.parametrize("data,exit_code,last_event", [
    (b"", 0, "receiver-eof"),
    (b"\x00", 2, "receiver-error"),
    (struct.pack("!I", 5) + b"{}", 2, "receiver-error"),
    (packed(b"{bad}"), 2, "receiver-error"),
    (struct.pack("!I", ipc.MAX_BODY + 1), 2, "receiver-error"),
])
def test_receiver_process_exit(data, exit_code, last_event):
    result = run_receiver(data)
    assert result.returncode == exit_code, result.stderr
    assert events(result.stdout)[-1]["event"] == last_event


@pytest.mark.parametrize("fragment_size,read_size", [(4096, 4096), (1, 2)])
def test_real_sender_receiver_pids_frames_and_eof(fragment_size, read_size):
    result = subprocess.run([sys.executable, str(SCRIPT), "send", "--fragment-size",
                             str(fragment_size), "--read-size", str(read_size)],
                            capture_output=True, timeout=10)
    assert result.returncode == 0, (result.stdout, result.stderr)
    log = events(result.stdout)
    sender = next(x["pid"] for x in log if x["event"] == "sender-start")
    receiver = next(x["pid"] for x in log if x["event"] == "receiver-start")
    assert sender != receiver
    assert [x["metadata"] for x in log if x["event"] == "received"] == list(ipc.SAMPLES)
    assert [x["pid"] for x in log if x["event"] == "receiver-eof"] == [receiver]
    assert log[-1] == {"event": "sender-done", "pid": sender, "receiver_exit": 0}
