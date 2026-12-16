"""Run as the jailed application: try to steal the relay parent's sockets.

Prints one JSON object describing the parent's dumpable flag, the kernel's
ptrace scope and the result of a pidfd_open + pidfd_getfd attempt on every
plausible parent file descriptor. Used by test_netjail.py; harmless on its own.
"""

import ctypes
import json
import os

NR_PIDFD_OPEN = 434
NR_PIDFD_GETFD = 438


def status_field(pid: int, field: str):
    try:
        with open(f"/proc/{pid}/status", encoding="ascii") as f:
            for line in f:
                key, _, value = line.partition(":")
                if key == field:
                    return value.strip()
    except OSError as exc:
        return f"error:{exc.errno}"
    return None


def main() -> int:
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    ppid = os.getppid()
    result = {
        "ppid_dumpable": status_field(ppid, "Dumpable"),
        "self_capeff": status_field(os.getpid(), "CapEff"),
        "stolen": [],
        "errnos": [],
    }
    try:
        with open("/proc/sys/kernel/yama/ptrace_scope", encoding="ascii") as f:
            result["ptrace_scope"] = f.read().strip()
    except OSError:
        result["ptrace_scope"] = None

    ctypes.set_errno(0)
    pidfd = libc.syscall(ctypes.c_long(NR_PIDFD_OPEN), ctypes.c_long(ppid),
                         ctypes.c_long(0))
    result["pidfd_open_errno"] = 0 if pidfd >= 0 else ctypes.get_errno()
    errnos = set()
    if pidfd >= 0:
        for fd in range(3, 32):
            ctypes.set_errno(0)
            got = libc.syscall(ctypes.c_long(NR_PIDFD_GETFD),
                               ctypes.c_long(pidfd), ctypes.c_long(fd),
                               ctypes.c_long(0))
            if got >= 0:
                result["stolen"].append(fd)
                os.close(got)
            else:
                errnos.add(ctypes.get_errno())
        os.close(pidfd)
    # Reading the parent's descriptors through /proc must fail the same way.
    # Listing the directory names is allowed; resolving or opening an entry
    # is what would hand over a socket, so that is what is checked.
    read = []
    read_errnos = set()
    for fd in range(0, 32):
        path = f"/proc/{ppid}/fd/{fd}"
        try:
            read.append([fd, "readlink", os.readlink(path)])
        except OSError as exc:
            read_errnos.add(exc.errno)
        try:
            opened = os.open(path, os.O_RDONLY)
        except OSError as exc:
            read_errnos.add(exc.errno)
        else:
            read.append([fd, "open", opened])
            os.close(opened)
    result["proc_fd_reads"] = read
    result["proc_fd_errnos"] = sorted(read_errnos)
    result["errnos"] = sorted(errnos)
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
