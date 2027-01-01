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

Before forwarding any client bytes, the proxy requires a bounded, plaintext
TLS ClientHello with one valid lowercase SNI exactly matching the normalized
CONNECT name, and no Encrypted ClientHello extension. It does not decrypt TLS
or inspect HTTP Host or content: SNI matching is not a complete domain/content
guarantee.
"""

from __future__ import annotations

import argparse
import ctypes
import ipaddress
import json
import os
import re
import socket
import stat
import sys
import threading
import time

# ``python3 -I`` drops the script's own directory from sys.path. Add back only
# this file's directory: the read-only assets mount, which holds relay.py.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import relay  # noqa: E402

DEFAULT_ALLOW = ("huggingface.co", "hf.co")
# Names under those suffixes that Hugging Face does not serve itself, or that
# forward requests to other operators. Refused before the allowlist.
DENY_NAMES = (
    "discuss.huggingface.co",   # Discourse hosting
    "status.huggingface.co",    # third-party status hosting
    "router.huggingface.co",    # forwards inference to third-party providers
)
ALLOWED_PORTS = frozenset({443})
MAX_HEAD = 8192
HEAD_TIMEOUT = 10.0
CONNECT_TIMEOUT = 15.0
TLS_HELLO_TIMEOUT = 10.0
MAX_TLS_RECORD = 16384
MAX_TLS_HELLO = 65536  # Includes the four-byte handshake header.
MAX_TLS_BUFFER = 131072  # Also bounds record overhead under fragmentation.
IDLE_TIMEOUT = 300.0
MAX_CLIENTS = 256  # Request readers; each is bounded by HEAD_TIMEOUT.
MAX_TUNNELS = 64  # Established tunnels, which can live for IDLE_TIMEOUT.
# Encrypted/Encrypted-draft ClientHello and the legacy ESNI codepoint: the
# real server name would then be hidden from this check.
ENCRYPTED_HELLO_EXTENSIONS = frozenset(range(0xfe08, 0xfe0e)) | {0xffce}
PR_SET_DUMPABLE = 4
PR_GET_DUMPABLE = 3
PR_CAPBSET_DROP = 24
PR_CAPBSET_READ = 23
PR_SET_NO_NEW_PRIVS = 38
PR_CAP_AMBIENT = 47
PR_CAP_AMBIENT_CLEAR_ALL = 4
_LINUX_CAPABILITY_VERSION_3 = 0x20080522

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
    return all(_LABEL.fullmatch(label) for label in labels)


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
    if name in DENY_NAMES:
        return False, "not-hugging-face-operated", name
    for suffix in allow:
        if name == suffix or name.endswith("." + suffix):
            return True, "allowlisted", name
    return False, "not-allowlisted", name


def resolve_global(name: str, port: int):
    """Resolve ``name``; every address must be globally routable.

    The name is resolved fully qualified (trailing dot) so the resolver cannot
    append a search domain and answer for a different zone.
    """
    infos = resolve(name + ".", port, type=socket.SOCK_STREAM,
                    proto=socket.IPPROTO_TCP)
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
    # One absolute deadline: a client trickling bytes must not be able to keep
    # resetting the timeout and hold a slot open.
    deadline = time.monotonic() + HEAD_TIMEOUT
    buf = b""
    while b"\r\n\r\n" not in buf:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("request head deadline")
        conn.settimeout(remaining)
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


def _client_hello_sni(body: bytes) -> str:
    """Parse length-delimited ClientHello fields, rejecting ambiguous names."""
    pos = 0

    def take(length):
        nonlocal pos
        if pos + length > len(body):
            raise ValueError("truncated ClientHello field")
        value = body[pos:pos + length]
        pos += length
        return value

    def number(width):
        return int.from_bytes(take(width), "big")

    if take(2) not in (b"\x03\x01", b"\x03\x02", b"\x03\x03"):
        raise ValueError("invalid ClientHello version")
    take(32)  # Random.
    session_length = number(1)
    if session_length > 32:
        raise ValueError("invalid session id length")
    take(session_length)
    cipher_length = number(2)
    if cipher_length < 2 or cipher_length % 2:
        raise ValueError("invalid cipher suites length")
    take(cipher_length)
    compression_length = number(1)
    if not compression_length or 0 not in take(compression_length):
        raise ValueError("invalid compression methods")
    extension_length = number(2)
    if extension_length != len(body) - pos:
        raise ValueError("invalid extensions length")
    seen = set()
    name = None
    while pos < len(body):
        kind, length = number(2), number(2)
        value = take(length)
        if kind in seen:
            raise ValueError("duplicate TLS extension")
        seen.add(kind)
        if kind in ENCRYPTED_HELLO_EXTENSIONS:
            raise ValueError("encrypted ClientHello not allowed")
        if kind == 0:
            # Exactly one host_name entry; no unknown types or second names.
            if (len(value) < 5 or int.from_bytes(value[:2], "big") != len(value) - 2
                    or value[2] != 0
                    or int.from_bytes(value[3:5], "big") != len(value) - 5):
                raise ValueError("invalid server name list")
            name = value[5:].decode("ascii")
            if not valid_dns_name(name) or is_ip_literal(name):
                raise ValueError("invalid SNI name")
    if name is None:
        raise ValueError("missing SNI")
    return name


def _read_client_hello(conn: socket.socket, expected_name: str) -> bytes:
    """Quarantine complete TLS records until the first ClientHello is checked.

    The absolute monotonic deadline cannot be extended by trickling bytes.
    No bytes (including record headers) are sent upstream by this function.
    """
    deadline = time.monotonic() + TLS_HELLO_TIMEOUT
    wire = bytearray()
    hello = bytearray()

    def read_exact(length):
        if len(wire) + length > MAX_TLS_BUFFER:
            raise ValueError("TLS buffer limit")
        start = len(wire)
        while len(wire) - start < length:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("TLS ClientHello deadline")
            conn.settimeout(remaining)
            chunk = conn.recv(length - (len(wire) - start))
            if not chunk:
                raise ValueError("truncated TLS ClientHello")
            wire.extend(chunk)
        return wire[start:]

    while True:
        header = read_exact(5)
        if header[0] != 22 or header[1:3] not in (b"\x03\x01", b"\x03\x02", b"\x03\x03"):
            raise ValueError("expected TLS handshake record")
        length = int.from_bytes(header[3:5], "big")
        if not 0 < length <= MAX_TLS_RECORD:
            raise ValueError("invalid TLS record length")
        hello.extend(read_exact(length))
        if len(hello) < 4:
            continue
        hello_length = 4 + int.from_bytes(hello[1:4], "big")
        if hello[0] != 1 or not 4 < hello_length <= MAX_TLS_HELLO:
            raise ValueError("invalid ClientHello header or length")
        if len(hello) < hello_length:
            continue
        if len(hello) != hello_length:
            raise ValueError("extra data in ClientHello record")
        if _client_hello_sni(bytes(hello[4:])) != expected_name:
            raise ValueError("SNI does not match CONNECT name")
        return bytes(wire)


def pipe(a: socket.socket, b: socket.socket) -> None:
    """Only a tunnel idle in *both* directions times out: a long download is
    quiet upstream-to-client for minutes and must not be cut."""
    relay.pump(a, b, IDLE_TIMEOUT)


def handle(conn: socket.socket, allow: tuple[str, ...], tunnels=None) -> None:
    upstream = None
    held = False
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
        if not allowed or name is None:
            log({"decision": "deny", "reason": reason, "method": method,
                 "host": (host or "")[:255], "port": port})
            _reply(conn, "403 Forbidden")
            return
        # Policy answers above need no slot, so a flood of tunnels can never
        # starve the readiness probe, which only asks for a refusal.
        if tunnels is not None:
            if not tunnels.acquire(blocking=False):
                log({"decision": "deny", "reason": "too-many-tunnels", "host": name})
                _reply(conn, "503 Service Unavailable")
                return
            held = True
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
        conn.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        try:
            hello = _read_client_hello(conn, name)
        except (ValueError, OSError) as e:
            # The HTTP tunnel is already established: close, do not send an
            # HTTP error inside TLS. The upstream has received no client bytes.
            log({"decision": "deny", "reason": "tls-client-hello", "host": name,
                 "detail": str(e)[:80]})
            return
        log({"decision": "allow", "host": name, "port": port, "addr": chosen[0]})
        upstream.sendall(hello)
        pipe(conn, upstream)
    finally:
        if held and tunnels is not None:
            tunnels.release()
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
    tunnels = threading.BoundedSemaphore(MAX_TUNNELS)
    while True:
        conn, _ = srv.accept()
        if not slots.acquire(blocking=False):
            _reply(conn, "503 Service Unavailable")
            conn.close()
            continue

        def run(c=conn):
            try:
                handle(c, allow, tunnels)
            finally:
                slots.release()

        threading.Thread(target=run, daemon=True).start()


def lock_down() -> None:
    """Give up privileges the proxy never needs.

    Resolving names, connecting out and serving one Unix socket need no
    capabilities. Dropping them, plus no-new-privileges and the dumpable flag,
    keeps a flaw here from reaching the rest of the container.
    """
    libc = ctypes.CDLL(None, use_errno=True)

    class _Header(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int32)]

    class _Data(ctypes.Structure):
        _fields_ = [("effective", ctypes.c_uint32),
                    ("permitted", ctypes.c_uint32),
                    ("inheritable", ctypes.c_uint32)]

    if libc.prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL, 0, 0, 0) != 0:
        raise SystemExit("egress proxy: cannot clear ambient capabilities")
    # Bounding-set drops need CAP_SETPCAP, so they come before the sets below.
    # A process that already holds no capabilities cannot prune the bounding
    # set and does not need to: with an empty permitted set and
    # no-new-privileges it can never gain one.
    bounded = True
    for cap in range(0, 64):
        if libc.prctl(PR_CAPBSET_READ, cap, 0, 0, 0) != 1:
            continue
        if libc.prctl(PR_CAPBSET_DROP, cap, 0, 0, 0) != 0:
            bounded = False
            break
    header = _Header(_LINUX_CAPABILITY_VERSION_3, 0)
    data = (_Data * 2)()
    if libc.capset(ctypes.byref(header), data) != 0:
        raise SystemExit("egress proxy: cannot clear capabilities")
    if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        raise SystemExit("egress proxy: cannot set no-new-privileges")
    if libc.prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
        raise SystemExit("egress proxy: cannot clear the dumpable flag")
    if libc.prctl(PR_GET_DUMPABLE, 0, 0, 0, 0) != 0:
        raise SystemExit("egress proxy: dumpable flag did not clear")
    expected = {"CapInh": 0, "CapPrm": 0, "CapEff": 0, "CapAmb": 0}
    if bounded:
        expected["CapBnd"] = 0
    seen = {}
    with open("/proc/self/status", encoding="ascii") as f:
        for line in f:
            field, _, value = line.partition(":")
            if field in expected:
                seen[field] = int(value.strip(), 16)
            elif field == "NoNewPrivs":
                seen[field] = int(value.strip())
    if seen != {**expected, "NoNewPrivs": 1}:
        raise SystemExit("egress proxy: privileges did not drop")
    log({"event": "privileges-dropped", "bounding-set-emptied": bounded})


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--socket", required=True)
    p.add_argument("--allow", action="append", default=None,
                   help="allowlisted DNS suffix (repeatable)")
    a = p.parse_args(argv)
    allow = normalize_suffixes(a.allow or DEFAULT_ALLOW)
    lock_down()
    serve_unix(a.socket, allow)
    return 0


if __name__ == "__main__":
    sys.exit(main())
