"""Bootstrap executed entirely inside the disposable sandbox."""
import ctypes
import errno
import json
import os
import resource
import sys
import tempfile
import types


def load_job():
    job = json.loads(sys.stdin.buffer.readline(520_000))
    # Limit virtual memory as well as the Docker cgroup limit for resident memory.
    memory = 128 * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    with tempfile.TemporaryFile(dir="/tmp") as stdin:
        stdin.write(job["stdin"].encode("utf-8"))
        stdin.seek(0)
        os.dup2(stdin.fileno(), 0)
    sys.stdin = open(0, encoding="utf-8", closefd=False)
    return job["source"]


def restrict_process_creation():
    library = ctypes.CDLL("libseccomp.so.2")
    library.seccomp_init.argtypes = [ctypes.c_uint32]
    library.seccomp_init.restype = ctypes.c_void_p
    library.seccomp_release.argtypes = [ctypes.c_void_p]
    library.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    library.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    library.seccomp_load.argtypes = [ctypes.c_void_p]
    allow = 0x7FFF0000  # SCMP_ACT_ALLOW
    deny = 0x00050000 | errno.EPERM  # SCMP_ACT_ERRNO
    context = library.seccomp_init(allow)
    if not context:
        return False
    try:
        for name in (b"clone", b"clone3", b"fork", b"vfork", b"ptrace",
                     b"process_vm_readv", b"process_vm_writev"):
            syscall = library.seccomp_syscall_resolve_name(name)
            if syscall >= 0 and library.seccomp_rule_add(context, deny, syscall, 0) != 0:
                return False
        return library.seccomp_load(context) == 0
    finally:
        library.seccomp_release(context)


def main():
    try:
        source = load_job()
    except (OSError, ValueError, KeyError):
        return 67
    try:
        code = compile(source, "solution.py", "exec")
    except SyntaxError:
        return 65
    except MemoryError:
        return 66
    del source
    # The unprivileged peer must not be able to inspect or alter the supervisor.
    set_dumpable = 4  # PR_SET_DUMPABLE
    if ctypes.CDLL(None).prctl(set_dumpable, 0, 0, 0, 0) != 0:
        return 67
    try:
        ready, notify = os.pipe()
        child = os.fork()
    except OSError:
        return 67
    if child == 0:
        os.close(ready)
        try:
            if not restrict_process_creation():
                return 67
            os.write(notify, b"1")
        except OSError:
            return 67
        finally:
            os.close(notify)
        return run_program(code)
    os.close(notify)
    configured = os.read(ready, 1)
    os.close(ready)
    _, status = os.waitpid(child, 0)
    if configured != b"1":
        return 67
    exit_code = os.waitstatus_to_exitcode(status)
    if exit_code < 0:
        return 128 - exit_code
    # Setup verdicts belong to the supervisor. Program exit codes cannot
    # request another infrastructure retry.
    return exit_code if exit_code in {0, 66} else 1


def run_program(code):
    main_module = types.ModuleType("__main__")
    main_module.__file__ = "solution.py"
    sys.modules["__main__"] = main_module
    sys.argv = ["solution.py"]
    try:
        exec(code, main_module.__dict__)
    except SystemExit as error:
        return 0 if error.code is None or error.code == 0 else 1
    except MemoryError:
        return 66
    return 0


if __name__ == "__main__":
    sys.exit(main())
