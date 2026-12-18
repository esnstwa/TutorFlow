"""R1 correctness experiment, with no timing or application integrations."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import ctypes
import hashlib
import json
import multiprocessing
import sys

from app.auth.passwords import Argon2PasswordVerifier


# Public synthetic data only. The fixed salt is for reproducibility, not accounts.
PASSWORD = "TutorFlow-R1-synthetic-password"
SALT = b"TF-R1-salt-00001"
HASH = "$argon2id$v=19$m=65536,t=3,p=4$VEYtUjEtc2FsdC0wMDAwMQ$KiXNBsc39UTqVbOxfGPQoQ2BJeIkTIC5lhAgY51vwzY"
UNIT = (
    (PASSWORD, HASH), ("wrong-synthetic-password", HASH),
    ("", HASH), (PASSWORD, ""), (PASSWORD, "not-an-argon2-hash"),
    ("\ud800", HASH),
)
CASES = UNIT * 12
EXPECTED = (True, False, False, False, False, False) * 12
Case = tuple[str, str]
IndexedCase = tuple[int, Case]


def input_digest(cases: tuple[Case, ...]) -> str:
    canonical = json.dumps(cases, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return hashlib.sha256(canonical).hexdigest()


def available_memory() -> int:
    """Available physical RAM, without allocating an Argon2 work area."""
    if sys.platform == "win32":
        class MemoryStatus(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (name, ctypes.c_ulonglong) for name in (
                    "total_phys", "avail_phys", "total_page", "avail_page",
                    "total_virtual", "avail_virtual", "avail_extended",
                )
            ]
        status = MemoryStatus()
        status.length = ctypes.sizeof(status)
        call = ctypes.WinDLL("kernel32", use_last_error=True).GlobalMemoryStatusEx
        call.argtypes = [ctypes.POINTER(MemoryStatus)]
        call.restype = ctypes.c_int
        if not call(ctypes.byref(status)):
            raise ctypes.WinError(ctypes.get_last_error())
        return status.avail_phys
    if sys.platform.startswith("linux"):
        with open("/proc/meminfo", encoding="ascii") as stream:
            for line in stream:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    raise RuntimeError("Available RAM cannot be established on this platform")


def required_memory(workers: int) -> int:
    # 64 MiB Argon2 + a conservative 64 MiB per interpreter/native overhead;
    # 128 MiB parent allowance and 1 GiB left available to the system.
    return (workers * (64 + 64) + 128 + 1024) * 1024**2


def require_memory(workers: int) -> None:
    available = available_memory()
    required = required_memory(workers)
    if available < required:
        raise RuntimeError(
            f"RAM preflight refused p={workers}: available={available // 1024**2} MiB, "
            f"required={required // 1024**2} MiB. Free memory and retry; "
            "neither worker count nor Argon2 parameters were changed."
        )


def partition(cases: tuple[Case, ...], workers: int) -> tuple[tuple[IndexedCase, ...], ...]:
    """Balanced contiguous blocks, carrying the original position of each pair."""
    # ProcessPoolExecutor's Windows limit applies to CLI preflight too.
    maximum = min(len(cases), 61) if sys.platform == "win32" else len(cases)
    if type(workers) is not int or not 1 <= workers <= maximum:
        raise ValueError(f"workers must be an integer in 1..{maximum} on {sys.platform}")
    quotient, remainder = divmod(len(cases), workers)
    blocks = []
    offset = 0
    for number in range(workers):
        size = quotient + (number < remainder)
        blocks.append(tuple((index, cases[index]) for index in range(offset, offset + size)))
        offset += size
    return tuple(blocks)


def _verify_block(block: tuple[IndexedCase, ...]) -> tuple[tuple[int, bool], ...]:
    # Construct the verifier inside the spawned process, without pickling it.
    verifier = Argon2PasswordVerifier()
    return tuple((index, verifier.verify(password, encoded)) for index, (password, encoded) in block)


def merge(parts: tuple[tuple[tuple[int, bool], ...], ...], count: int) -> tuple[bool, ...]:
    """Restore input order even if blocks arrive in a different order."""
    result = [None] * count
    for part in parts:
        for index, value in part:
            if not 0 <= index < count or result[index] is not None or type(value) is not bool:
                raise ValueError("Invalid or duplicated indexed result")
            result[index] = value
    if any(value is None for value in result):
        raise ValueError("Missing indexed result")
    return tuple(result)


def sequential(cases: tuple[Case, ...] = CASES) -> tuple[bool, ...]:
    verifier = Argon2PasswordVerifier()
    return tuple(verifier.verify(password, encoded) for password, encoded in cases)


def parallel(cases: tuple[Case, ...] = CASES, *, workers: int) -> tuple[bool, ...]:
    blocks = partition(cases, workers)
    require_memory(workers)
    # Explicit spawn is portable to Windows; all worker targets are module-level.
    with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        futures = [pool.submit(_verify_block, block) for block in blocks]
        parts = tuple(future.result() for future in futures)
    # Exiting the context joins workers, including the exception path.
    return merge(parts, len(cases))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--preflight-only", action="store_true")
    args = parser.parse_args()
    try:
        partition(CASES, args.workers)
        require_memory(args.workers)
    except (ValueError, RuntimeError, OSError) as error:
        parser.exit(1, f"{error}\n")
    print(f"p={args.workers}; RAM preflight passed; cases={len(CASES)}; SHA-256={input_digest(CASES)}")
    if args.preflight_only:
        return 0
    first = sequential()
    second = parallel(workers=args.workers)
    if first != EXPECTED or second != EXPECTED:
        raise AssertionError("Full result vector differs from the contract expectation")
    print(f"PASS: sequential == parallel == expected ({len(EXPECTED)} results)")
    print("pool context exited; no performance measurements performed")
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
