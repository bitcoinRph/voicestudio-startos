"""Run VoiceStudio in a network namespace whose only exit is the egress proxy.

Started as the daemon command, as root in the service container (StartOS LXC
grants root every capability scoped to the container's user namespace).

  1. Bind the public listener(s) in the service container's network namespace.
     A socket keeps the namespace it was created in.
  2. unshare(CLONE_NEWNET): from here on this process, and everything it
     starts, lives in a fresh namespace with loopback and no route. Kernel-
     created tunnel interfaces are allowed only if down, unaddressed and
     unrouted.
  3. Bring loopback up, open the egress listener (127.0.0.1:<proxy-port>)
     and prove fail-closed: a connect to a TEST-NET-1 address must fail with
     ENETUNREACH before the application starts.
  4. Remove network/namespace/chroot/mknod escape capabilities from every
     capability set, set no-new-privileges and verify them before exec.
  5. Make this process non-dumpable. It still holds the service container's
     sockets, and the application runs as the same user; without this the
     application could take those sockets with pidfd_getfd and reach the
     network directly.
  6. Start the application and relay:
       outer listener  -> 127.0.0.1:<app-port>, from source <app-source>
       127.0.0.1:<proxy-port> -> Unix socket of the allowlisting proxy

The inbound relay connects from 127.0.0.2, not 127.0.0.1: VoiceStudio exempts
exactly "127.0.0.1", "::1" and "localhost" from its API key
(backend/core/auth.py is_loopback), and proxied callers must not look local.

Standard library only; run with ``python3 -I``.
"""

from __future__ import annotations

import argparse
import ctypes
import errno
import fcntl
import os
import selectors
import signal
import socket
import struct
import sys
import threading

# ``python3 -I`` drops the script's own directory from sys.path. Add back only
# this file's directory: the read-only assets mount, which holds relay.py.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import relay  # noqa: E402

CLONE_NEWNET = 0x40000000
PR_CAPBSET_READ = 23
PR_CAPBSET_DROP = 24
PR_GET_DUMPABLE = 3
PR_SET_DUMPABLE = 4
PR_SET_PDEATHSIG = 1
PR_SET_NO_NEW_PRIVS = 38
PR_CAP_AMBIENT = 47
PR_CAP_AMBIENT_CLEAR_ALL = 4
_LINUX_CAPABILITY_VERSION_3 = 0x20080522
CAP_NET_ADMIN = 12
CAP_NET_RAW = 13
CAP_SYS_CHROOT = 18
CAP_SYS_PTRACE = 19
CAP_SYS_ADMIN = 21
CAP_MKNOD = 27
DROP_CAPS = (CAP_SYS_ADMIN, CAP_NET_ADMIN, CAP_NET_RAW,
             CAP_SYS_PTRACE, CAP_SYS_CHROOT, CAP_MKNOD)
SIOCGIFFLAGS = 0x8913
SIOCGIFADDR = 0x8915
SIOCSIFFLAGS = 0x8914
IFF_UP = 0x1
PROBE_ADDR = ("192.0.2.1", 443)  # TEST-NET-1 (RFC 5737): never routed
PROBE_ADDR_V6 = ("2001:db8::1", 443, 0, 0)
MAX_INBOUND_CLIENTS = 256
MAX_EGRESS_RELAYS = 48  # At or below the proxy's own client limit.
RELAY_IDLE_TIMEOUT = 300
# Inbound requests are different from tunnels: VoiceStudio answers a
# synchronous request (/generate, /v1/audio/transcriptions, /dub/translate,
# /dub/download) only when the work is done, and neither side sends a byte
# while it computes. Upstream budgets 600 s of CPU compute per generation,
# growing with the text, after up to 1800 s in its queue (docs/performance.md,
# OMNIVOICE_CPU_GENERATE_TIMEOUT_S and OMNIVOICE_GPU_QUEUE_TIMEOUT_S). The
# 300 s tunnel clock cut those requests on a CPU host. A client that has gone
# away is detected by TCP keepalive instead (about two minutes), so this
# value is only a backstop for a connection both ends still hold open.
INBOUND_IDLE_TIMEOUT = 4 * 60 * 60
INBOUND_KEEPALIVE_IDLE = 60
INBOUND_KEEPALIVE_INTERVAL = 20
INBOUND_KEEPALIVE_PROBES = 3
# An inbound client that sends nothing must not hold a slot for the idle
# timeout: that would let anyone on the LAN exhaust the relay before the
# application ever authenticates them.
INBOUND_FIRST_BYTE_TIMEOUT = 10

class _CapHeader(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int32)]

class _CapData(ctypes.Structure):
    _fields_ = [("effective", ctypes.c_uint32),
                ("permitted", ctypes.c_uint32),
                ("inheritable", ctypes.c_uint32)]

_CapDataPair = _CapData * 2

_libc = ctypes.CDLL(None, use_errno=True)


class JailError(RuntimeError):
    pass


def log(msg: str) -> None:
    sys.stderr.write(f"netjail: {msg}\n")
    sys.stderr.flush()


def netns_id() -> str:
    return os.readlink("/proc/self/ns/net")


def interfaces() -> list[str]:
    with open("/proc/self/net/dev") as f:
        lines = f.read().splitlines()[2:]
    return sorted(line.split(":", 1)[0].strip() for line in lines)


def unshare_net() -> None:
    if hasattr(os, "unshare"):
        os.unshare(CLONE_NEWNET)
        return
    if _libc.unshare(CLONE_NEWNET) != 0:
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e))


def loopback_up() -> None:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        ifr = struct.pack("16sH14x", b"lo", 0)
        flags = struct.unpack("16sH14x", fcntl.ioctl(s, SIOCGIFFLAGS, ifr))[1]
        fcntl.ioctl(s, SIOCSIFFLAGS, struct.pack("16sH14x", b"lo", flags | IFF_UP))
    finally:
        s.close()


def _no_route(family: int, address: tuple, allowed_errors: tuple[int, ...]) -> None:
    with socket.socket(family, socket.SOCK_STREAM) as s:
        s.settimeout(2)
        try:
            s.connect(address)
        except OSError as e:
            if e.errno not in allowed_errors:
                raise JailError(f"probe {family} failed with {e.errno}, expected no route")
        else:
            raise JailError(f"probe {family} connected: namespace has a route")


def ipv6_sockets_unsupported() -> bool:
    """True only if this kernel cannot create an IPv6 socket at all."""
    try:
        socket.socket(socket.AF_INET6, socket.SOCK_STREAM).close()
    except OSError as e:
        return e.errno == errno.EAFNOSUPPORT
    return False


def ipv6_table(path: str) -> list[str]:
    """Non-empty lines of an IPv6 /proc table; none on a kernel without IPv6.

    A kernel built or booted without IPv6 (``ipv6.disable=1``) has no
    /proc/self/net/if_inet6 or ipv6_route. That is as fail-closed as an empty
    table, but only if IPv6 sockets really cannot be made: a missing table
    beside a working IPv6 stack is not something this check can vouch for.
    """
    try:
        with open(path, encoding="ascii") as f:
            return [line for line in f if line.strip()]
    except FileNotFoundError:
        if not ipv6_sockets_unsupported():
            raise JailError(f"{path} is missing but IPv6 sockets work")
        return []


def assert_fail_closed() -> None:
    names = interfaces()
    if "lo" not in names:
        raise JailError("namespace has no loopback interface")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for name in names:
            if name == "lo":
                continue
            encoded = name.encode("ascii")
            if len(encoded) > 15:
                raise JailError("interface name too long")
            ifr = struct.pack("16sH14x", encoded, 0)
            flags = struct.unpack("16sH14x", fcntl.ioctl(s, SIOCGIFFLAGS, ifr))[1]
            if flags & IFF_UP:
                raise JailError(f"unexpected interface up: {name}")
            try:
                fcntl.ioctl(s, SIOCGIFADDR, ifr)
            except OSError as e:
                if e.errno != errno.EADDRNOTAVAIL:
                    raise JailError(f"unexpected interface address probe error: {e.errno}")
            else:
                raise JailError(f"unexpected IPv4 address on: {name}")
    if any(line.split()[-1] != "lo"
           for line in ipv6_table("/proc/self/net/if_inet6")):
        raise JailError("unexpected IPv6 interface address")
    with open("/proc/self/net/route", encoding="ascii") as f:
        if any(line.split()[0] != "lo" for line in f.readlines()[1:] if line.strip()):
            raise JailError("unexpected IPv4 route")
    if any(line.split()[-1] != "lo"
           for line in ipv6_table("/proc/self/net/ipv6_route")):
        raise JailError("unexpected IPv6 route")
    _no_route(socket.AF_INET, PROBE_ADDR, (errno.ENETUNREACH,))
    # When IPv6 is disabled, EAFNOSUPPORT is as fail-closed as no route.
    try:
        _no_route(socket.AF_INET6, PROBE_ADDR_V6,
                  (errno.ENETUNREACH, errno.EAFNOSUPPORT))
    except OSError as e:
        if e.errno != errno.EAFNOSUPPORT:
            raise


def drop_bounding_caps() -> None:
    """Remove escape powers from every capability set before starting the app."""
    if _libc.prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL, 0, 0, 0) != 0:
        raise JailError("cannot clear ambient capabilities")
    hdr = _CapHeader(_LINUX_CAPABILITY_VERSION_3, 0)
    data = _CapDataPair()
    if _libc.capget(ctypes.byref(hdr), data) != 0:
        raise JailError("cannot read process capabilities")
    for cap in DROP_CAPS:
        word, bit = divmod(cap, 32)
        mask = ~(1 << bit) & 0xFFFFFFFF
        data[word].effective &= mask
        data[word].permitted &= mask
        data[word].inheritable &= mask
    if _libc.capset(ctypes.byref(hdr), data) != 0:
        raise JailError("cannot clear effective/permitted/inheritable capabilities")
    for cap in DROP_CAPS:
        if _libc.prctl(PR_CAPBSET_DROP, cap, 0, 0, 0) != 0:
            e = ctypes.get_errno()
            raise JailError(f"cannot drop capability {cap}: {os.strerror(e)}")
        if _libc.prctl(PR_CAPBSET_READ, cap, 0, 0, 0) != 0:
            raise JailError(f"capability {cap} still in bounding set")
    if _libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        raise JailError("cannot set no-new-privileges")
    forbidden = sum(1 << cap for cap in DROP_CAPS)
    found = set()
    with open("/proc/self/status", encoding="ascii") as f:
        for line in f:
            field, _, value = line.partition(":")
            if field in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb"):
                found.add(field)
                if int(value.strip(), 16) & forbidden:
                    raise JailError(f"forbidden capability remains in {field}")
            elif field == "NoNewPrivs":
                found.add(field)
                if value.strip() != "1":
                    raise JailError("no-new-privileges did not persist")
    if found != {"CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb", "NoNewPrivs"}:
        raise JailError("cannot verify all capability sets")


def parse_hostport(value: str) -> tuple[str, int]:
    host, _, port = value.rpartition(":")
    return host.strip("[]"), int(port)


def hide_from_children() -> int:
    """Stop the application from taking this process's sockets.

    The relay keeps the service container's listening and accepted sockets,
    which still have a route out. The application runs as the same user with
    the same capability sets, so without this it can read them straight out of
    this process with pidfd_open plus pidfd_getfd, or through /proc/<pid>/fd.
    A non-dumpable process can only be inspected with CAP_SYS_PTRACE, which the
    application does not have, whatever kernel.yama.ptrace_scope is set to.
    """
    if _libc.prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
        raise JailError("cannot clear the dumpable flag")
    # /proc/<pid>/status has no dumpable field; prctl is the only readback.
    dumpable = _libc.prctl(PR_GET_DUMPABLE, 0, 0, 0, 0)
    if dumpable != 0:
        raise JailError("dumpable flag did not clear")
    return dumpable


def outer_listener(value: str) -> socket.socket:
    host, port = parse_hostport(value)
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    s = socket.socket(family, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if family == socket.AF_INET6:
        s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
    s.bind((host, port))
    s.listen(256)
    return s


def splice(a: socket.socket, b: socket.socket,
           idle_timeout: float | None = None) -> None:
    """Relay both ways; only a connection idle in *both* directions times out.

    The idle timeout defaults to RELAY_IDLE_TIMEOUT. A peer that stops reading
    pending bytes is dropped after RELAY_IDLE_TIMEOUT whatever it is.
    """
    if idle_timeout is None:
        idle_timeout = RELAY_IDLE_TIMEOUT
    relay.pump(a, b, idle_timeout, RELAY_IDLE_TIMEOUT)


def keep_alive(conn: socket.socket) -> None:
    """Have the kernel notice a client that vanished without closing."""
    conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE,
                    INBOUND_KEEPALIVE_IDLE)
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL,
                    INBOUND_KEEPALIVE_INTERVAL)
    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT,
                    INBOUND_KEEPALIVE_PROBES)


def relay_inbound(conn: socket.socket, app_port: int, source: str) -> None:
    up = None
    try:
        # Wait for the client's first byte before spending an upstream
        # connection or a long idle timeout on it.
        conn.settimeout(INBOUND_FIRST_BYTE_TIMEOUT)
        if not conn.recv(1, socket.MSG_PEEK):
            conn.close()
            return
        keep_alive(conn)
        up = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        up.settimeout(5)
        up.bind((source, 0))
        up.connect(("127.0.0.1", app_port))
    except OSError:
        if up is not None:
            up.close()
        conn.close()
        return
    # The application decides how long an answer may take; see
    # INBOUND_IDLE_TIMEOUT.
    splice(conn, up, INBOUND_IDLE_TIMEOUT)


def relay_egress(conn: socket.socket, proxy_socket: str) -> None:
    up = None
    try:
        up = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        up.settimeout(5)
        up.connect(proxy_socket)
    except OSError:
        if up is not None:
            up.close()
        conn.close()
        return
    splice(conn, up)


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--listen", action="append", required=True,
                   help="outer listener host:port (repeatable)")
    p.add_argument("--app-port", type=int, required=True)
    p.add_argument("--app-source", default="127.0.0.2")
    p.add_argument("--proxy-socket", required=True)
    p.add_argument("--proxy-port", type=int, default=3128)
    p.add_argument("--cwd", default=None)
    p.add_argument("command", nargs=argparse.REMAINDER)
    a = p.parse_args(argv)
    cmd = a.command[1:] if a.command[:1] == ["--"] else a.command
    if not cmd:
        p.error("missing application command after --")
    if a.app_source in ("127.0.0.1", "::1", "localhost"):
        p.error("app-source must not be an address VoiceStudio treats as local")

    try:
        outer = [outer_listener(v) for v in a.listen]
        before = netns_id()
        unshare_net()
        if netns_id() == before:
            raise JailError("unshare did not create a new network namespace")
        loopback_up()
        assert_fail_closed()
        egress = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        egress.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        egress.bind(("127.0.0.1", a.proxy_port))
        egress.listen(256)
        drop_bounding_caps()
        dumpable = hide_from_children()
    except (OSError, JailError) as e:
        log(f"refusing to start the application: {e}")
        return 70
    log(f"jail ready: netns {netns_id()} interfaces {interfaces()} "
        f"dumpable {dumpable}")

    env = dict(os.environ)
    proxy_url = f"http://127.0.0.1:{a.proxy_port}"
    for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy",
              "ALL_PROXY", "all_proxy"):
        env[k] = proxy_url
    env["NO_PROXY"] = env["no_proxy"] = "localhost,127.0.0.1,::1"

    parent = os.getpid()
    child = os.fork()
    if child == 0:
        try:
            # If StartOS kills the launcher, the app must not outlive it and
            # meet a second copy of itself on the same database at restart.
            if _libc.prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0) != 0:
                raise JailError("cannot set the parent-death signal")
            if os.getppid() != parent:
                raise JailError("the launcher exited before the app started")
            for s in outer + [egress]:
                s.close()
            if a.cwd:
                os.chdir(a.cwd)
            os.execvpe(cmd[0], cmd, env)
        except BaseException as e:  # never fall back into the relay loop
            os.write(2, f"netjail: exec failed: {e}\n".encode())
        finally:
            os._exit(127)

    def forward(signum, _frame):
        try:
            os.kill(child, signum)
        except ProcessLookupError:
            pass

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, forward)

    def reaper():
        _, status = os.waitpid(child, 0)
        code = os.waitstatus_to_exitcode(status)
        log(f"application exited ({code})")
        os._exit(code if code >= 0 else 128 - code)

    threading.Thread(target=reaper, daemon=True).start()

    sel = selectors.DefaultSelector()
    for s in outer:
        sel.register(s, selectors.EVENT_READ, "in")
    sel.register(egress, selectors.EVENT_READ, "out")
    slots = {"in": threading.BoundedSemaphore(MAX_INBOUND_CLIENTS),
             "out": threading.BoundedSemaphore(MAX_EGRESS_RELAYS)}
    while True:
        for key, _ in sel.select():
            try:
                conn, _addr = key.fileobj.accept()
            except OSError:
                continue
            slot = slots[key.data]
            if not slot.acquire(blocking=False):
                conn.close()
                continue
            if key.data == "in":
                target, args = relay_inbound, (conn, a.app_port, a.app_source)
            else:
                target, args = relay_egress, (conn, a.proxy_socket)

            def run(task=target, values=args, token=slot):
                try:
                    task(*values)
                finally:
                    token.release()

            threading.Thread(target=run, daemon=True).start()


if __name__ == "__main__":
    sys.exit(main())
