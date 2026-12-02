"""Run real pipe cases, with bounded waits and deterministic split reads."""

import argparse
import json
import os
from pathlib import Path
import select
import subprocess
import sys
from contextlib import ExitStack

from scripts.calendar_pipe import EVENTS

TIMEOUT = 8
CASES = ("normal", "split", "oversize", "header-cut", "body-cut", "invalid", "closed", "retained")


def start(stack, side, fd, scenario):
    process = subprocess.Popen(
        [sys.executable, "-m", "scripts.calendar_pipe", side, str(fd), scenario],
        pass_fds=(fd,), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        bufsize=0,
    )
    stack.callback(stop, process)
    return process


def stop(process):
    if process.poll() is None:
        process.kill()
    process.wait(timeout=TIMEOUT)
    for stream in (process.stdin, process.stdout, process.stderr):
        stream.close()


def read_line(stream):
    if not select.select([stream], [], [], TIMEOUT)[0]:
        raise TimeoutError("child did not respond")
    return stream.readline().decode().strip()


def go(sender):
    sender.stdin.write(b"go\n")


def describe(process, fd, mode):
    base = Path(f"/proc/{process.pid}/fd")
    pipe = os.readlink(base / str(fd))
    flags = next(line for line in (base.parent / "fdinfo" / str(fd)).read_text().splitlines()
                 if line.startswith("flags:"))
    assert int(flags.split()[1], 8) & os.O_ACCMODE == mode
    print(f"PID={process.pid} fd={fd} {pipe} {flags}", flush=True)
    return pipe


def observe(scenario):
    print(f"\n=== {scenario} ===", flush=True)
    with ExitStack() as children:
        read_fd, write_fd = os.pipe()
        open_fds = {read_fd, write_fd}

        def close(fd):
            os.close(fd)
            open_fds.remove(fd)

        try:
            receiver = start(children, "receive", read_fd, scenario)
            sender = start(children, "send", write_fd, scenario)
            for process in (receiver, sender):
                ready = read_line(process.stdout)
                assert ready.startswith(f"READY pid={process.pid} ")
                print(ready, flush=True)
            assert sender.pid != receiver.pid
            assert describe(sender, write_fd, os.O_WRONLY) == describe(receiver, read_fd, os.O_RDONLY)
            close(read_fd)
            if scenario != "retained":
                close(write_fd)

            if scenario == "closed":
                receiver.terminate()
                assert receiver.wait(timeout=TIMEOUT) == -15

            go(sender)
            if scenario == "split":
                first_read = read_line(receiver.stderr)
                assert first_read == f"READ fd={read_fd} bytes=2"
                print(first_read, flush=True)
                go(sender)

            sender_out, sender_err = sender.communicate(timeout=TIMEOUT)
            assert not sender_out
            print(f"sender rc={sender.returncode}", sender_err.decode().strip())
            if scenario == "closed":
                assert sender.returncode == 1 and b"BrokenPipeError errno=32" in sender_err
                print(f"receiver rc={receiver.returncode}, no open readers; EPIPE observed")
                return

            assert sender.returncode == 0 and not sender_err
            if scenario == "retained":
                # Read both complete results first: the outstanding operation is the next header.
                received = [json.loads(read_line(receiver.stdout)) for _ in EVENTS]
                assert received == list(EVENTS)
                try:
                    receiver.wait(timeout=0.25)
                except subprocess.TimeoutExpired:
                    print(f"receiver PID={receiver.pid} still waiting, parent fd={write_fd} open")
                else:
                    raise AssertionError("receiver exited before last writer closed")
                close(write_fd)
                print("parent writer closed")
            else:
                received = []

            output, errors = receiver.communicate(timeout=TIMEOUT)
            received += [json.loads(line) for line in output.splitlines()]
            log = errors.decode().strip()
            print(log)
            print(f"receiver rc={receiver.returncode} events={[e['lesson_id'] for e in received]}")
            if scenario in ("normal", "split", "retained"):
                expected = list(EVENTS[:1] if scenario == "split" else EVENTS)
                assert receiver.returncode == 0 and received == expected
                assert log.endswith(f"READ fd={read_fd} bytes=0")
            else:
                assert receiver.returncode == 1 and not received
                expected = {
                    "oversize": "invalid frame size: 4097",
                    "header-cut": "EOF inside frame",
                    "body-cut": "EOF inside frame",
                    "invalid": "invalid UTF-8/JSON payload",
                }[scenario]
                assert expected in log
                if scenario == "oversize":
                    assert log.count("READ") == 1 and f"READ fd={read_fd} bytes=4" in log
        finally:
            for fd in open_fds:
                os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=(*CASES, "all"), default="all", nargs="?")
    selection = parser.parse_args().case
    for scenario in CASES if selection == "all" else (selection,):
        observe(scenario)
    print("IPC ASSERTIONS PASSED")


if __name__ == "__main__":
    main()
