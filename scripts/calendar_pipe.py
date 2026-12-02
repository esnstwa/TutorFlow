"""Sender and receiver entry points for the Linux observation stand."""

import argparse
import json
import os
import sys

from app.schedule.calendar_ipc import MAX_BODY_SIZE, FrameError, encode_frame, read_events, write_all

EVENTS = (
    {"lesson_id": 41, "kind": "lesson", "title": "Синтетическое занятие"},
    {"lesson_id": 42, "kind": "lesson", "title": "Второе занятие"},
)


def receive(fd: int) -> None:
    def observed_read(pipe_fd: int, count: int) -> bytes:
        chunk = os.read(pipe_fd, count)
        print(f"READ fd={pipe_fd} bytes={len(chunk)}", file=sys.stderr, flush=True)
        return chunk

    for event in read_events(fd, read=observed_read):
        print(json.dumps(event), flush=True)


def send(fd: int, scenario: str) -> None:
    # Wait for the observation stand to capture both open descriptors.
    if sys.stdin.readline().strip() != "go":
        raise RuntimeError("sender did not receive start signal")
    first = encode_frame(EVENTS[0])
    if scenario == "split":
        write_all(fd, first[:2])
        if sys.stdin.readline().strip() != "go":
            raise RuntimeError("sender did not receive continuation signal")
        write_all(fd, first[2:])
    elif scenario == "oversize":
        write_all(fd, (MAX_BODY_SIZE + 1).to_bytes(4, "big"))
    elif scenario == "header-cut":
        write_all(fd, first[:2])
    elif scenario == "body-cut":
        write_all(fd, first[:-1])
    elif scenario == "invalid":
        write_all(fd, b"\0\0\0\x01\xff")
    else:
        write_all(fd, first)
        write_all(fd, encode_frame(EVENTS[1]))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("side", choices=["send", "receive"])
    parser.add_argument("fd", type=int)
    parser.add_argument("scenario", nargs="?", default="normal")
    args = parser.parse_args()
    print(f"READY pid={os.getpid()} fd={args.fd} side={args.side}", flush=True)
    try:
        if args.side == "send":
            send(args.fd, args.scenario)
        else:
            receive(args.fd)
    except (FrameError, OSError, RuntimeError) as error:
        print(f"ERROR {type(error).__name__} errno={getattr(error, 'errno', None)}: {error}",
              file=sys.stderr)
        return 1
    finally:
        os.close(args.fd)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
