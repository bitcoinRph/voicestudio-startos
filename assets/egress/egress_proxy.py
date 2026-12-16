"""Allowlisting CONNECT proxy: the only egress path out of VoiceStudio's jail.

Runs in its own subcontainer, in the service container's network namespace,
listening on a Unix socket that the jail's relay reaches. Standard library
only; run it with ``python3 -I``.

Policy (fail closed):
  * only ``CONNECT host:443`` is served; every other method is refused;
  * ``host`` must be a DNS name equal to, or a subdomain of, an allowlisted
    suffix (label boundary); IP literals and malformed names are refused;
  * a refused name is never resolved, so no DNS query for it leaves the box;
  * an allowed name is resolved here (the client cannot choose the address)
    and every resolved address must be globally routable.

The proxy cannot see inside TLS: it decides by the CONNECT name and the
address it resolved itself, not by SNI or Host header.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import socket
import stat
import sys
import threading
import time

DEFAULT_ALLOW = ("huggingface.co", "hf.co")
ALLOWED_PORTS = frozenset({443})
MAX_HEAD = 8192
HEAD_TIMEOUT = 10.0
CONNECT_TIMEOUT = 15.0
IDLE_TIMEOUT = 300.0
MAX_CLIENTS = 64

_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_REQUEST_LINE = re.compile(r"^([A-Z]{1,16}) (\S{1,300}) HTTP/1\.[01]$")

# Replaced by tests so they can prove which names were (not) resolved.
resolve = socket.getaddrinfo
log_stream = sys.stdout


def log(event: dict) -> None:
    event["ts"] = round(time.time(), 3)
    try:
        log_stream.write(json.dumps(event, sort_keys=True) + "\n")
        log_stream.flush()
    except Exception:
        pass


def normalize_suffixes(suffixes) -> tuple[str, ...]:
    out = []
    for s in suffixes:
        s = s.strip().lower().rstrip(".")
        if not s or not valid_dns_name(s) or "." not in s:
            raise ValueError(f"invalid allowlist suffix: {s!r}")
        out.append(s)
    if not out:
        raise ValueError("empty allowlist")
    return tuple(out)


def valid_dns_name(host: str) -> bool:
    if not host or len(host) > 253:
        return False
    labels = host.split(".")
    return all(_LABEL.match(label) for label in labels)


def is_ip_literal(host: str) -> bool:
    h = host.strip("[]")
    try:
        ipaddress.ip_address(h)
        return True
    except ValueError:
        pass
    # Shorthand/numeric IPv4 forms (``1``, ``0x7f.1``) that inet_aton accepts.
    if re.fullmatch(r"[0-9a-fx.]+", h) and not re.search(r"[g-wyz]", h):
        try:
            socket.inet_aton(h)
            return True
        except OSError:
            return False
    return False


def parse_request_line(line: str):
    """Return (method, host, port) or raise ValueError."""
    m = _REQUEST_LINE.match(line)
    if not m:
        raise ValueError("malformed request line")
    method, target = m.group(1), m.group(2)
    if method != "CONNECT":
        return method, None, None
    if target.startswith("["):
        host, sep, port = target[1:].partition("]:")
        if not sep:
            raise ValueError("malformed CONNECT target")
        host = "[" + host + "]"
    else:
        host, sep, port = target.rpartition(":")
        if not sep:
            raise ValueError("CONNECT target without port")
    if not port.isdigit() or not 0 < int(port) < 65536:
        raise ValueError("invalid port")
    return method, host, int(port)


def decide(method: str, host: str | None, port: int | None, allow: tuple[str, ...]):
    """Pure policy decision. Returns (allowed: bool, reason: str, name: str|None)."""
    if method != "CONNECT":
        return False, "method-not-allowed", None
    if port not in ALLOWED_PORTS:
        return False, "port-not-allowed", None
    name = (host or "").strip().lower()
    if name.endswith("."):
        name = name[:-1]
    if is_ip_literal(name):
        return False, "ip-literal", None
    if not valid_dns_name(name):
        return False, "invalid-name", None
    for suffix in allow:
        if name == suffix or name.endswith("." + suffix):
            return True, "allowlisted", name
    return False, "not-allowlisted", name


def resolve_global(name: str, port: int):
    """Resolve ``name``; every address must be globally routable."""
    infos = resolve(name, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    addrs = []
    for family, _t, _p, _c, sockaddr in infos:
        ip = ipaddress.ip_address(sockaddr[0])
        if not ip.is_global or ip.is_multicast:
            raise PermissionError(f"non-global address for {name}")
        addrs.append((family, sockaddr))
    if not addrs:
        raise OSError("no addresses")
    return addrs


def _reply(conn: socket.socket, status: str) -> None:
    try:
        conn.sendall(
            f"HTTP/1.1 {status}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode()
        )
    except OSError:
        pass


def _read_head(conn: socket.socket) -> bytes:
    conn.settimeout(HEAD_TIMEOUT)
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = conn.recv(1024)
        if not chunk:
            raise ValueError("eof before end of head")
        buf += chunk
        if len(buf) > MAX_HEAD:
            raise ValueError("head too large")
    head, _sep, rest = buf.partition(b"\r\n\r\n")
    if rest:
        # A client must wait for 200 before sending tunnel bytes.
        raise ValueError("data before tunnel established")
    return head


def pipe(a: socket.socket, b: socket.socket) -> None:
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

    a.settimeout(IDLE_TIMEOUT)
    b.settimeout(IDLE_TIMEOUT)
    t = threading.Thread(target=one_way, args=(b, a), daemon=True)
    t.start()
    one_way(a, b)
    t.join()


def handle(conn: socket.socket, allow: tuple[str, ...]) -> None:
    upstream = None
    try:
        try:
            head = _read_head(conn)
            line = head.split(b"\r\n", 1)[0].decode("ascii")
            method, host, port = parse_request_line(line)
        except (ValueError, UnicodeDecodeError, OSError) as e:
            log({"decision": "deny", "reason": "bad-request", "detail": str(e)[:80]})
            _reply(conn, "400 Bad Request")
            return
        allowed, reason, name = decide(method, host, port, allow)
        if not allowed:
            log({"decision": "deny", "reason": reason, "method": method,
                 "host": (host or "")[:255], "port": port})
            _reply(conn, "403 Forbidden")
            return
        try:
            addrs = resolve_global(name, port)
        except PermissionError as e:
            log({"decision": "deny", "reason": "non-global-address", "host": name})
            _reply(conn, "403 Forbidden")
            return
        except OSError as e:
            log({"decision": "deny", "reason": "resolve-failed", "host": name})
            _reply(conn, "502 Bad Gateway")
            return
        last = None
        chosen = None
        for family, sockaddr in addrs:
            candidate = socket.socket(family, socket.SOCK_STREAM)
            try:
                candidate.settimeout(CONNECT_TIMEOUT)
                candidate.connect(sockaddr)
            except OSError as e:
                last = e
                candidate.close()
                continue
            upstream, chosen = candidate, sockaddr
            break
        if upstream is None or chosen is None:
            log({"decision": "deny", "reason": "connect-failed", "host": name,
                 "detail": str(last)[:80]})
            _reply(conn, "502 Bad Gateway")
            return
        log({"decision": "allow", "host": name, "port": port, "addr": chosen[0]})
        conn.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        pipe(conn, upstream)
    finally:
        for s in (conn, upstream):
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass


def serve_unix(path: str, allow: tuple[str, ...], ready=None) -> None:
    directory = os.path.dirname(path) or "."
    st = os.lstat(directory)
    if not stat.S_ISDIR(st.st_mode):
        raise SystemExit("socket directory is not a directory")
    try:
        if stat.S_ISSOCK(os.lstat(path).st_mode):
            os.unlink(path)
        else:
            raise SystemExit("refusing to replace a non-socket at the socket path")
    except FileNotFoundError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o077)
    try:
        srv.bind(path)
    finally:
        os.umask(old)
    os.chmod(path, 0o600)
    srv.listen(128)
    log({"event": "listening", "socket": path, "allow": list(allow)})
    if ready is not None:
        ready.set()
    slots = threading.BoundedSemaphore(MAX_CLIENTS)
    while True:
        conn, _ = srv.accept()
        if not slots.acquire(blocking=False):
            _reply(conn, "503 Service Unavailable")
            conn.close()
            continue

        def run(c=conn):
            try:
                handle(c, allow)
            finally:
                slots.release()

        threading.Thread(target=run, daemon=True).start()


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--socket", required=True)
    p.add_argument("--allow", action="append", default=None,
                   help="allowlisted DNS suffix (repeatable)")
    a = p.parse_args(argv)
    allow = normalize_suffixes(a.allow or DEFAULT_ALLOW)
    serve_unix(a.socket, allow)
    return 0


if __name__ == "__main__":
    sys.exit(main())
