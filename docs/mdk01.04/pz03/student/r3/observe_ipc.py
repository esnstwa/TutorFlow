"""Внешний стенд Р3: управляемые паузы, собственные PID и HANDLE канала."""

import argparse
import ctypes
from ctypes import wintypes
from datetime import datetime
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
CONFIG = json.loads((HERE / "preparation.json").read_text(encoding="utf-8"))
REPO = Path(CONFIG["repo"])
sys.path.insert(0, str(REPO))
from scripts import student_attachment_ipc as ipc  # noqa: E402

TIMEOUT = 900


def save(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def event(run, role, name, **details):
    row = {"time": datetime.now().astimezone().isoformat(), "pid": os.getpid(),
           "role": role, "event": name, **details}
    with (run / (role + "-events.jsonl")).open("a", encoding="utf-8") as output:
        output.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(json.dumps(row, ensure_ascii=True), flush=True)


def wait_for(run, action):
    deadline = time.monotonic() + TIMEOUT
    while not (run / action).exists():
        if time.monotonic() > deadline:
            raise TimeoutError("Не получено действие: " + action)
        time.sleep(0.05)


def handle_info(stream):
    fd = stream.fileno()
    handle = msvcrt.get_osfhandle(fd)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetFileType.argtypes = [wintypes.HANDLE]
    kernel.GetFileType.restype = wintypes.DWORD
    file_type = kernel.GetFileType(handle)

    class UnicodeString(ctypes.Structure):
        _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT),
                    ("Buffer", ctypes.c_void_p)]

    query = ctypes.WinDLL("ntdll").NtQueryObject
    query.argtypes = [wintypes.HANDLE, wintypes.ULONG, ctypes.c_void_p,
                      wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)]
    query.restype = ctypes.c_long
    data = ctypes.create_string_buffer(65536)
    needed = wintypes.ULONG()
    status = query(handle, 1, data, len(data), ctypes.byref(needed))
    name = None
    if status == 0:
        value = UnicodeString.from_buffer(data)
        if value.Length and value.Buffer:
            name = ctypes.wstring_at(value.Buffer, value.Length // 2)
    return {"fd": fd, "handle_hex": hex(handle), "file_type": file_type,
            "is_pipe": file_type == 3, "object_name": name,
            "name_query_status": status}


class CloseReader(Exception):
    """Управляемое прекращение чтения после получения двух кадров."""


def receiver(run, scenario):
    info = handle_info(sys.stdin.buffer)
    save(run / "receiver-ready.json", {"pid": os.getpid(), "reader": info})
    event(run, "receiver", "ready", reader=info)
    wait_for(run, "start")
    received = 0

    def announce(name, **details):
        nonlocal received
        event(run, "receiver", name, **details)
        if name == "received":
            received += 1
            if received == len(ipc.SAMPLES):
                save(run / "frames-received.json", {"pid": os.getpid(), "count": received})
                if scenario == "reader":
                    event(run, "receiver", "waiting-close-reader")
                    wait_for(run, "close-reader")
                    raise CloseReader()

    # Меняется только внешний диагностический вывод, не формат и обработка кадров.
    ipc.announce = announce
    try:
        code = ipc.receive(2)
        reason = "receive-returned"
    except CloseReader:
        # Выход из receive прошёл через with stdin: конец чтения уже закрыт.
        code, reason = 0, "reader-closed-by-action"
    result = {"pid": os.getpid(), "code": code, "reason": reason,
              "received": received, "reader_closed": sys.stdin.buffer.closed}
    save(run / "receiver-result.json", result)
    event(run, "receiver", "finished", **{k: v for k, v in result.items() if k != "pid"})
    return code


def sender(run, scenario):
    actual = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO, text=True).strip()
    module = REPO / "scripts/student_attachment_ipc.py"
    if actual != CONFIG["commit"] or hashlib.sha256(module.read_bytes()).hexdigest() != CONFIG["module_sha256"]:
        raise RuntimeError("Версия или модуль не соответствует подготовке")
    run.mkdir(parents=True, exist_ok=False)
    (run / "EXPECTATIONS.md").write_bytes((HERE / "EXPECTATIONS.md").read_bytes())
    save(run / "conditions.json", {**CONFIG, "scenario": scenario, "sender_pid": os.getpid(),
         "experiments_executed": True, "started_at": datetime.now().astimezone().isoformat(),
         "python": sys.version, "platform": platform.platform(),
         "harness_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
         "expectations_sha256": hashlib.sha256((HERE / "EXPECTATIONS.md").read_bytes()).hexdigest()})
    # Базовый Python не оставляет промежуточный venv-launcher владельцем reader.
    command = [sys._base_executable, "-X", "utf8", "-u", str(Path(__file__).resolve()),
               "--receiver", "--scenario", scenario, "--out", str(run)]
    child = subprocess.Popen(command, stdin=subprocess.PIPE, bufsize=0, close_fds=True)
    writer, extra = child.stdin, None
    try:
        if scenario == "duplicate":
            fd = os.dup(writer.fileno())
            os.set_inheritable(fd, False)
            extra = os.fdopen(fd, "wb", buffering=0)
        wait_for(run, "receiver-ready.json")
        ready = json.loads((run / "receiver-ready.json").read_text(encoding="utf-8"))
        info = {"pid": os.getpid(), "writer": handle_info(writer),
                "receiver_pid": ready["pid"],
                "extra_writer": handle_info(extra) if extra else None}
        save(run / "sender-ready.json", info)
        event(run, "sender", "ready", **{k: v for k, v in info.items() if k != "pid"})
        print("RUN_DIR=" + str(run), flush=True)
        print("Пауза: подготовьте фильтры, затем создайте файл start.", flush=True)
        wait_for(run, "start")
        event(run, "sender", "exchange-start")
        for value in ipc.SAMPLES:
            ipc.write_frame(writer, value)
        wait_for(run, "frames-received.json")
        event(run, "sender", "two-frames-confirmed")
        if scenario == "reader":
            wait_for(run, "close-reader")
            child.wait(timeout=10)
            try:
                ipc.write_frame(writer, ipc.SAMPLES[0])
            except ipc.WriteFailure as exc:
                cause = exc.__cause__
                event(run, "sender", "write-failure", error=repr(exc), cause=repr(cause),
                      errno=getattr(cause, "errno", None), winerror=getattr(cause, "winerror", None))
            else:
                raise RuntimeError("После закрытия всех reader запись неожиданно успешна")
            writer.close()
        else:
            wait_for(run, "close-writer")
            writer.close()
            event(run, "sender", "primary-writer-closed")
            if extra:
                time.sleep(1)
                result_exists = (run / "receiver-result.json").exists()
                event(run, "sender", "after-primary-close", receiver_alive=child.poll() is None,
                      receiver_result_exists=result_exists, extra_writer=handle_info(extra))
                if child.poll() is not None or result_exists:
                    raise RuntimeError("Получатель завершился до закрытия последнего writer")
                print("Дополнительный writer открыт. Снимок 5, затем файл close-last.", flush=True)
                wait_for(run, "close-last")
                extra.close()
                event(run, "sender", "last-writer-closed")
        code = child.wait(timeout=10)
        result = json.loads((run / "receiver-result.json").read_text(encoding="utf-8"))
        save(run / "result.json", {"scenario": scenario, "receiver": result,
                                  "child_exit": code, "sender_pid": os.getpid()})
        event(run, "sender", "finished", child_exit=code)
        return code
    finally:
        writer.close()
        if extra:
            extra.close()
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=("writer", "reader", "duplicate"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--receiver", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    run = args.out.resolve()
    try:
        return receiver(run, args.scenario) if args.receiver else sender(run, args.scenario)
    except (OSError, RuntimeError, TimeoutError, subprocess.SubprocessError) as exc:
        if run.exists():
            event(run, "receiver" if args.receiver else "sender", "experiment-error", error=repr(exc))
        print("EXPERIMENT_ERROR: " + repr(exc), file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
