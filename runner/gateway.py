"""Private, bounded HTTP bridge to a Docker daemon configured with gVisor."""
import asyncio
import contextlib
import json
import logging
import os
import re
import signal
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import BoundedSemaphore, Thread
from uuid import uuid4

OUTPUT_LIMIT = 65_536
WALL_SECONDS = 5
LABEL = "org.tutorflow.sandbox="
PREFIX = "tutorflow-sandbox-"
IMAGE = os.environ.get("SANDBOX_IMAGE", "tutorflow-python-sandbox:3.12-v1")
logger = logging.getLogger("tutorflow.runner")
SLOTS = BoundedSemaphore(int(os.environ.get("RUNNER_SLOTS", "4")))


class TooMuchOutput(Exception):
    pass


async def docker(args, *, body=None, timeout=3, limit=OUTPUT_LIMIT, capture=None):
    proc = await asyncio.create_subprocess_exec(
        "docker", *args,
        stdin=asyncio.subprocess.PIPE if body is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        close_fds=True,
    )
    remaining = limit

    async def read(stream, chunks):
        nonlocal remaining
        while chunk := await stream.read(4096):
            if remaining > 0:
                chunks.extend(chunk[:remaining])
            remaining -= len(chunk)
            if remaining < 0:
                raise TooMuchOutput
        return bytes(chunks)

    async def send():
        if body is None:
            return
        try:
            proc.stdin.write(body)
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            proc.stdin.close()

    stdout_buffer = capture if capture is not None else bytearray()
    tasks = [asyncio.create_task(read(proc.stdout, stdout_buffer)),
             asyncio.create_task(read(proc.stderr, bytearray())),
             asyncio.create_task(send()), asyncio.create_task(proc.wait())]
    try:
        stdout, _, _, code = await asyncio.wait_for(asyncio.gather(*tasks), timeout)
        return code, stdout
    finally:
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for stream in (proc.stdout, proc.stderr):
            with contextlib.suppress(Exception):
                await stream.read()
        await proc.wait()


def failure(name, stage):
    # Only internal stage names and generated sandbox IDs cross the log boundary.
    logger.warning("runner_failure stage=%s sandbox=%s", stage, name)
    return {"status": "system_error"}


async def remove(name):
    try:
        code, _ = await docker(["rm", "-f", name])
        if code == 0:
            return True
        # A failed create, or a concurrent removal, can mean there is no container.
        code, names = await docker([
            "ps", "-a", "--filter", f"name=^/{name}$", "--format", "{{.Names}}",
        ])
        if code == 0 and not names.strip():
            return True
    except (OSError, TimeoutError, TooMuchOutput):
        pass
    failure(name, "cleanup_failed")
    return False


async def phase_failure(name, stage):
    try:
        code, output = await docker(["info", "--format", "{{json .Runtimes}}"])
        if code != 0 or "runsc" not in json.loads(output):
            stage = "runtime_unavailable"
    except (OSError, TimeoutError, TooMuchOutput, ValueError, TypeError):
        stage = "runtime_unavailable"
    return failure(name, stage)


async def create(name):
    code, _ = await docker([
        "create", "-i", "--name", name, "--label", LABEL + str(int(time.time())),
        "--runtime", "runsc", "--pull", "never", "--network", "none",
        "--read-only", "--ipc", "none", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges", "--user", "65534:65534",
        "--memory", "128m", "--memory-swap", "128m", "--cpus", "1",
        "--pids-limit", "128", "--ulimit", "nproc=16:16", "--ulimit", "cpu=2:3",
        "--ulimit", "fsize=1048576:1048576", "--ulimit", "core=0:0",
        "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=2m,mode=1777",
        "--log-driver", "none", IMAGE,
    ])
    return code == 0


async def run_sandbox(name, body):
    try:
        created = await create(name)
    except (OSError, TimeoutError, TooMuchOutput):
        created = False
    if not created:
        return await phase_failure(name, "create_failed")

    started = time.monotonic()
    output = bytearray()
    limit_status = None
    try:
        await docker(["start", "-ai", name], body=body, timeout=WALL_SECONDS, capture=output)
    except TimeoutError:
        limit_status = "time_limit_exceeded"
    except TooMuchOutput:
        limit_status = "output_limit_exceeded"
    except OSError:
        return await phase_failure(name, "start_failed")

    try:
        code, metadata = await docker([
            "inspect", "--format", "{{json .State}} {{.Image}}", name,
        ])
        if code:
            return await phase_failure(name, "start_failed")
        state_json, _, image = metadata.strip().rpartition(b" ")
        state = json.loads(state_json)
        image_id = image.decode("ascii")
        if state["Error"] or state["StartedAt"].startswith("0001-") or (
            not limit_status and state["Status"] != "exited"
        ):
            return failure(name, "start_failed")
        exit_code = state["ExitCode"] if state["Status"] == "exited" else None
        if limit_status:
            status = limit_status
        elif state["OOMKilled"] or exit_code == 66:
            status = "memory_limit_exceeded"
        elif exit_code in {2, 67}:
            return failure(name, "start_failed")
        else:
            status = {
                0: "accepted", 65: "syntax_error",
                128 + signal.SIGXCPU: "time_limit_exceeded",
            }.get(exit_code, "runtime_error")
    except (OSError, TimeoutError, TooMuchOutput, ValueError, KeyError, TypeError):
        return failure(name, "inspect_failed")

    stdout = bytes(output)
    decoded = stdout.decode("utf-8", errors="replace")
    return {
        "status": status, "stdout": decoded, "invalid_utf8": decoded.encode() != stdout,
        "image_id": image_id, "stdout_bytes": len(stdout),
        "elapsed_ms": round((time.monotonic() - started) * 1000), "exit_code": exit_code,
    }


async def execute(body):
    name = PREFIX + uuid4().hex
    try:
        result = await run_sandbox(name, body)
    finally:
        cleaned = await remove(name)
    return result if cleaned else {"status": "system_error"}


async def reap_once():
    try:
        code, rows = await docker([
            "ps", "-a", "--filter", "label=org.tutorflow.sandbox",
            "--format", '{{.Names}} {{.Label "org.tutorflow.sandbox"}}',
        ])
        if code != 0:
            failure("-", "cleanup_scan_failed")
            return
        for row in rows.decode().splitlines():
            name, _, stamp = row.partition(" ")
            if (re.fullmatch(PREFIX + "[0-9a-f]{32}", name)
                    and re.fullmatch(r"[0-9]{1,14}", stamp)
                    and time.time() - int(stamp) > 30):
                if await remove(name):
                    logger.info("runner_cleanup stage=reaped sandbox=%s", name)
    except (OSError, TimeoutError, TooMuchOutput, ValueError):
        failure("-", "cleanup_scan_failed")


async def reap():
    while True:
        await reap_once()
        await asyncio.sleep(10)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, _format, *_args):
        # The default access/error logger can contain the raw HTTP request line.
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(3)

    def do_POST(self):
        if self.path != "/execute":
            self.send_error(404)
            return
        if not SLOTS.acquire(blocking=False):
            self.send_error(503)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 500_000:
                self.send_error(413)
                return
            body = self.rfile.read(size)
            job = json.loads(body)
            if (
                not isinstance(job, dict) or set(job) != {"source", "stdin"}
                or not isinstance(job["source"], str) or not isinstance(job["stdin"], str)
                or len(job["source"].encode()) > 65_536 or len(job["stdin"].encode()) > 16_384
                or "\0" in job["source"] or "\0" in job["stdin"]
            ):
                self.send_error(422)
                return
            body = (json.dumps(job, ensure_ascii=False) + "\n").encode()
            try:
                result = asyncio.run(execute(body))
            except (OSError, TimeoutError, TooMuchOutput, ValueError, KeyError):
                result = failure("-", "internal_error")
            content = json.dumps(result, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        except (OSError, ValueError, RecursionError):
            return
        finally:
            SLOTS.release()


class RunnerServer(ThreadingHTTPServer):
    def handle_error(self, _request, _client_address):
        failure("-", "http_handler_failed")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    Thread(target=lambda: asyncio.run(reap()), daemon=True).start()
    with RunnerServer(("0.0.0.0", 8090), Handler) as server:
        server.daemon_threads = False

        def stop(*_):
            Thread(target=server.shutdown, daemon=True).start()

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        server.serve_forever()
