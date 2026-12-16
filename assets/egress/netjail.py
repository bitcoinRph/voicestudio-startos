"""Run VoiceStudio in a network namespace whose only exit is the egress proxy.

Started as the daemon command, as root in the service container (StartOS LXC
grants root every capability scoped to the container's user namespace).

  1. Bind the public listener(s) in the service container's network namespace.
     A socket keeps the namespace it was created in.
  2. unshare(CLONE_NEWNET): from here on this process, and everything it
     starts, lives in a fresh namespace that has only a loopback interface,
     no route and no resolver.
  3. Bring loopback up, open the egress listener (127.0.0.1:<proxy-port>)
     and prove fail-closed: a connect to a TEST-NET-1 address must fail with
     ENETUNREACH before the application starts.
  4. Drop CAP_SYS_ADMIN, CAP_NET_ADMIN, CAP_NET_RAW and CAP_SYS_PTRACE from
     the bounding set, so the application cannot setns() back into the
     container's namespace or reconfigure its own.
  5. Start the application and relay:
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

CLONE_NEWNET = 0x40000000
PR_CAPBSET_READ = 23
PR_CAPBSET_DROP = 24
CAP_NET_ADMIN = 12
CAP_NET_RAW = 13
CAP_SYS_PTRACE = 19
CAP_SYS_ADMIN = 21
DROP_CAPS = (CAP_SYS_ADMIN, CAP_NET_ADMIN, CAP_NET_RAW, CAP_SYS_PTRACE)
SIOCGIFFLAGS = 0x8913
SIOCSIFFLAGS = 0x8914
IFF_UP = 0x1
PROBE_ADDR = ("192.0.2.1", 443)  # TEST-NET-1 (RFC 5737): never routed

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


def assert_fail_closed() -> None:
    names = interfaces()
    if names != ["lo"]:
        raise JailError(f"namespace has interfaces other than lo: {names}")
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(2)
    try:
        s.connect(PROBE_ADDR)
    except OSError as e:
        if e.errno != errno.ENETUNREACH:
            raise JailError(f"probe connect failed with {e.errno}, expected ENETUNREACH")
    else:
        raise JailError("probe connect succeeded: namespace has a route")
    finally:
        s.close()


def drop_bounding_caps() -> None:
    for cap in DROP_CAPS:
        if _libc.prctl(PR_CAPBSET_DROP, cap, 0, 0, 0) != 0:
            e = ctypes.get_errno()
            raise JailError(f"cannot drop capability {cap}: {os.strerror(e)}")
        if _libc.prctl(PR_CAPBSET_READ, cap, 0, 0, 0) != 0:
            raise JailError(f"capability {cap} still in bounding set")


def parse_hostport(value: str) -> tuple[str, int]:
    host, _, port = value.rpartition(":")
    return host.strip("[]"), int(port)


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


def splice(a: socket.socket, b: socket.socket) -> None:
    def one_way(src, dst):
        try:
            while True:
                data = src.recv(65536)
                if not data:
                    break
                dst.sendall(data)
        except OSError:
            pass
        finally:
            for s, how in ((dst, socket.SHUT_WR), (src, socket.SHUT_RD)):
                try:
                    s.shutdown(how)
                except OSError:
                    pass

    t = threading.Thread(target=one_way, args=(b, a), daemon=True)
    t.start()
    one_way(a, b)
    t.join()
    a.close()
    b.close()


def relay_inbound(conn: socket.socket, app_port: int, source: str) -> None:
    try:
        up = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        up.bind((source, 0))
        up.connect(("127.0.0.1", app_port))
    except OSError:
        conn.close()
        return
    splice(conn, up)


def relay_egress(conn: socket.socket, proxy_socket: str) -> None:
    try:
        up = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        up.connect(proxy_socket)
    except OSError:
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
    except (OSError, JailError) as e:
        log(f"refusing to start the application: {e}")
        return 70
    log(f"jail ready: netns {netns_id()} interfaces {interfaces()}")

    env = dict(os.environ)
    proxy_url = f"http://127.0.0.1:{a.proxy_port}"
    for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy",
              "ALL_PROXY", "all_proxy"):
        env[k] = proxy_url
    env["NO_PROXY"] = env["no_proxy"] = "localhost,127.0.0.1,::1"

    child = os.fork()
    if child == 0:
        try:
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
    while True:
        for key, _ in sel.select():
            try:
                conn, _addr = key.fileobj.accept()
            except OSError:
                continue
            if key.data == "in":
                target, args = relay_inbound, (conn, a.app_port, a.app_source)
            else:
                target, args = relay_egress, (conn, a.proxy_socket)
            threading.Thread(target=target, args=args, daemon=True).start()


if __name__ == "__main__":
    sys.exit(main())
