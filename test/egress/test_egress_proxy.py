"""Synthetic policy and loopback TLS-gate tests. No public-network access.

Run: python3 -I test/egress/test_egress_proxy.py
"""

import importlib.util
import io
import os
import socket
import ssl
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock


def uint16(value):
    return value.to_bytes(2, "big")


def extension(kind, data):
    return uint16(kind) + uint16(len(data)) + data


def server_name(name):
    entry = b"\x00" + uint16(len(name)) + name
    return extension(0, uint16(len(entry)) + entry)


def client_hello(name=b"huggingface.co", extensions=None):
    if extensions is None:
        extensions = server_name(name)
    body = (b"\x03\x03" + b"\x00" * 32 + b"\x00" + b"\x00\x02\x13\x01"
            + b"\x01\x00" + uint16(len(extensions)) + extensions)
    return b"\x01" + len(body).to_bytes(3, "big") + body


def tls_record(data):
    return b"\x16\x03\x01" + uint16(len(data)) + data

sys.dont_write_bytecode = True

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "..", "assets", "egress", "egress_proxy.py")
spec = importlib.util.spec_from_file_location("egress_proxy", SRC)
ep = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ep)

ALLOW = ep.normalize_suffixes(ep.DEFAULT_ALLOW)

EXCLUDED = [
    "hf-mirror.com", "www.hf-mirror.com", "modelscope.cn", "www.modelscope.cn",
    "dashscope-intl.aliyuncs.com", "maas-api.cn-huabei-1.xf-yun.com",
    "api.deepseek.com", "api.moonshot.ai", "api.minimax.io", "api.z.ai",
    "api.siliconflow.com", "gitee.com", "pypi.tuna.tsinghua.edu.cn",
    "www.bilibili.com", "www.douyin.com",
]
LOOKALIKES = [
    "huggingface.co.evil.example", "evilhuggingface.co", "xhf.co",
    "hf.co.cn", "huggingface.com", "hf-mirror.co", "huggingface.co-mirror.com",
]


class Policy(unittest.TestCase):
    def test_official_endpoints_allowed(self):
        for host in ["huggingface.co", "HuggingFace.co.", "cdn-lfs.huggingface.co",
                     "cdn-lfs-us-1.hf.co", "cas-bridge.xethub.hf.co", "hf.co"]:
            ok, reason, _ = ep.decide("CONNECT", host, 443, ALLOW)
            self.assertTrue(ok, (host, reason))

    def test_excluded_and_lookalikes_denied(self):
        for host in EXCLUDED + LOOKALIKES:
            ok, reason, _ = ep.decide("CONNECT", host, 443, ALLOW)
            self.assertFalse(ok, host)
            self.assertEqual(reason, "not-allowlisted", host)

    def test_ip_literals_denied(self):
        for host in ["1.2.3.4", "[2606:4700::1]", "2606:4700::1", "0x7f.1",
                     "127.1", "3232235777"]:
            ok, reason, _ = ep.decide("CONNECT", host, 443, ALLOW)
            self.assertFalse(ok, host)
            self.assertEqual(reason, "ip-literal", host)

    def test_ports_methods_names(self):
        self.assertEqual(ep.decide("CONNECT", "huggingface.co", 80, ALLOW)[1], "port-not-allowed")
        self.assertEqual(ep.decide("CONNECT", "huggingface.co", 8443, ALLOW)[1], "port-not-allowed")
        self.assertEqual(ep.decide("GET", None, None, ALLOW)[1], "method-not-allowed")
        for bad in ["", "huggingface..co", "-x.huggingface.co", "a b.hf.co",
                    "hugging_face.co", "x" * 64 + ".hf.co", "hf.co\x00.evil"]:
            self.assertFalse(ep.decide("CONNECT", bad, 443, ALLOW)[0], repr(bad))

    def test_request_line_parsing(self):
        self.assertEqual(ep.parse_request_line("CONNECT huggingface.co:443 HTTP/1.1"),
                         ("CONNECT", "huggingface.co", 443))
        self.assertEqual(ep.parse_request_line("CONNECT [::1]:443 HTTP/1.1"),
                         ("CONNECT", "[::1]", 443))
        self.assertEqual(ep.parse_request_line("GET http://hf-mirror.com/ HTTP/1.1")[0], "GET")
        for bad in ["CONNECT huggingface.co HTTP/1.1", "CONNECT huggingface.co:0 HTTP/1.1",
                    "CONNECT huggingface.co:99999 HTTP/1.1", "connect huggingface.co:443 HTTP/1.1",
                    "CONNECT huggingface.co:443 HTTP/2"]:
            with self.assertRaises(ValueError, msg=bad):
                ep.parse_request_line(bad)

    def test_allowlist_validation(self):
        for bad in [[], [""], ["co"], ["*.hf.co"], ["1.2.3.4x y"]]:
            with self.assertRaises(ValueError, msg=bad):
                ep.normalize_suffixes(bad)


class LiveSocket(unittest.TestCase):
    """The real Unix-socket server, with resolution stubbed and recorded."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="egress-test-")
        cls.path = os.path.join(cls.tmp, "proxy.sock")
        cls.resolved = []
        cls.answers = {}

        def fake_resolve(name, port, **kw):
            cls.resolved.append(name)
            ip = cls.answers.get(name, "127.0.0.1")
            fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
            return [(fam, socket.SOCK_STREAM, 6, "", (ip, port))]

        ep.resolve = fake_resolve
        ep.log_stream = io.StringIO()
        ready = threading.Event()
        threading.Thread(target=ep.serve_unix, args=(cls.path, ALLOW, ready),
                         daemon=True).start()
        assert ready.wait(5)

    def ask(self, raw: bytes) -> bytes:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
            c.settimeout(5)
            c.connect(self.path)
            c.sendall(raw)
            data = b""
            while True:
                try:
                    chunk = c.recv(4096)
                except ConnectionResetError:
                    return data or b"RESET"
                if not chunk:
                    break
                data += chunk
            return data

    def test_socket_is_private(self):
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_excluded_names_never_resolved(self):
        self.resolved.clear()
        for host in EXCLUDED + LOOKALIKES:
            r = self.ask(f"CONNECT {host}:443 HTTP/1.1\r\nHost: {host}:443\r\n\r\n".encode())
            self.assertTrue(r.startswith(b"HTTP/1.1 403"), (host, r))
        self.assertEqual(self.resolved, [])

    def test_plain_http_and_absolute_form_refused(self):
        self.resolved.clear()
        r = self.ask(b"GET http://hf-mirror.com/api/models HTTP/1.1\r\nHost: hf-mirror.com\r\n\r\n")
        self.assertTrue(r.startswith(b"HTTP/1.1 403"), r)
        r = self.ask(b"GET http://huggingface.co/ HTTP/1.1\r\nHost: huggingface.co\r\n\r\n")
        self.assertTrue(r.startswith(b"HTTP/1.1 403"), r)
        self.assertEqual(self.resolved, [])

    def test_allowed_name_resolving_to_private_address_refused(self):
        # DNS rebinding / poisoned answer: an allowlisted name must not reach LAN.
        for ip in ["127.0.0.1", "10.0.3.1", "192.168.1.1", "100.64.0.1", "fd00:3::1", "::1"]:
            self.answers["huggingface.co."] = ip
            r = self.ask(b"CONNECT huggingface.co:443 HTTP/1.1\r\n\r\n")
            self.assertTrue(r.startswith(b"HTTP/1.1 403"), (ip, r))

    def test_allowed_names_are_resolved_fully_qualified(self):
        # A resolver search domain must not be able to answer for another zone.
        self.resolved.clear()
        self.answers["huggingface.co."] = "10.0.3.1"
        r = self.ask(b"CONNECT huggingface.co:443 HTTP/1.1\r\n\r\n")
        self.assertTrue(r.startswith(b"HTTP/1.1 403"), r)
        self.assertEqual(self.resolved, ["huggingface.co."])

    def test_names_other_operators_serve_are_refused(self):
        # Under the allowed suffixes, but not served by Hugging Face itself.
        self.resolved.clear()
        for host in ep.DENY_NAMES:
            r = self.ask(f"CONNECT {host}:443 HTTP/1.1\r\n\r\n".encode())
            self.assertTrue(r.startswith(b"HTTP/1.1 403"), (host, r))
        self.assertEqual(self.resolved, [])

    def test_a_trickled_request_cannot_hold_a_slot_open(self):
        """The head has one absolute deadline, not a per-byte timeout.

        A client that keeps sending a byte inside the timeout resets a per-byte
        timeout forever, so the proxy must give up at a fixed point instead.
        """
        trickle, gap = 3.0, 0.1
        with mock.patch.object(ep, "HEAD_TIMEOUT", 0.5):
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
                c.connect(self.path)
                c.settimeout(0.01)
                started = time.monotonic()
                ended = 0.0
                while time.monotonic() - started < trickle and not ended:
                    try:
                        c.sendall(b"X")
                        if c.recv(64):
                            ended = time.monotonic()
                    except TimeoutError:
                        pass
                    except OSError:
                        ended = time.monotonic()
                    time.sleep(gap)
        self.assertTrue(ended, "the proxy never gave up on the request")
        self.assertLess(ended - started, trickle / 2)

    def test_a_refusal_is_served_while_every_tunnel_slot_is_taken(self):
        # The readiness probe only asks for a refusal, so it must never starve.
        tunnels = threading.BoundedSemaphore(1)
        self.assertTrue(tunnels.acquire(blocking=False))
        client, proxy = socket.socketpair()
        with client, proxy:
            client.settimeout(5)
            worker = threading.Thread(target=ep.handle, args=(proxy, ALLOW, tunnels))
            worker.start()
            client.sendall(b"CONNECT denied.invalid:443 HTTP/1.1\r\n\r\n")
            self.assertTrue(client.recv(64).startswith(b"HTTP/1.1 403"))
            worker.join(5)
            self.assertFalse(worker.is_alive())

    def test_garbage_and_oversized_heads(self):
        self.assertTrue(self.ask(b"\x16\x03\x01garbage\r\n\r\n").startswith(b"HTTP/1.1 400"))
        r = self.ask(b"CONNECT huggingface.co:443 HTTP/1.1\r\n" + b"X: y\r\n" * 2000 + b"\r\n")
        self.assertTrue(r.startswith(b"HTTP/1.1 400") or r == b"RESET", r)
        # Tunnel bytes sent before the 200 are refused (no pipelining into a tunnel).
        self.assertTrue(self.ask(b"CONNECT huggingface.co:443 HTTP/1.1\r\n\r\n\x16\x03\x01")
                        .startswith(b"HTTP/1.1 400"))


class TLSGate(unittest.TestCase):
    """Cross the real handler and TCP boundary; never use public upstreams."""

    def exchange(self, payload, host="huggingface.co", fragments=None, keep_open=False,
                 send_interval=None):
        received = bytearray()
        errors = []
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(3)

            def upstream():
                try:
                    with listener.accept()[0] as remote:
                        remote.settimeout(3)
                        while chunk := remote.recv(65536):
                            received.extend(chunk)
                        remote.sendall(b"upstream-finished")
                except OSError as exc:
                    errors.append(exc)

            client, proxy = socket.socketpair()
            client.settimeout(3)
            with mock.patch.object(ep, "resolve_global", return_value=[
                (socket.AF_INET, listener.getsockname())
            ]), mock.patch.object(ep, "log_stream", io.StringIO()) as logs:
                server = threading.Thread(target=upstream)
                handler = threading.Thread(target=ep.handle, args=(proxy, ALLOW))
                server.start()
                handler.start()
                sender = None
                stop = threading.Event()

                def send():
                    try:
                        for part in fragments if fragments is not None else [payload]:
                            if send_interval is not None and stop.wait(send_interval):
                                return
                            client.sendall(part)
                        if not keep_open:
                            client.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass  # A rejection may close before all input is sent.

                try:
                    client.sendall(f"CONNECT {host}:443 HTTP/1.1\r\n\r\n".encode())
                    response = b""
                    while not response.endswith(b"\r\n\r\n"):
                        response += client.recv(1)
                    self.assertEqual(response, b"HTTP/1.1 200 Connection Established\r\n\r\n")
                    if send_interval is None:
                        send()
                    else:
                        sender = threading.Thread(target=send)
                        sender.start()
                    try:
                        while client.recv(4096):
                            pass
                    except ConnectionResetError:
                        pass
                finally:
                    stop.set()
                    if sender is not None:
                        sender.join(2)
                        self.assertFalse(sender.is_alive(), "sender leaked")
                    client.close()
                    handler.join(4)
                    server.join(4)
                self.assertFalse(handler.is_alive(), "handler leaked")
                self.assertFalse(server.is_alive(), "upstream leaked")
                self.assertEqual(errors, [])
                return bytes(received), logs.getvalue()

    def test_invalid_hellos_never_reach_upstream(self):
        hello = client_hello()
        sni = server_name(b"huggingface.co")
        cases = {
            "absent-sni": tls_record(client_hello(extensions=b"")),
            "duplicate-sni-extension": tls_record(client_hello(extensions=sni + sni)),
            "duplicate-host-name": tls_record(client_hello(extensions=extension(
                0, uint16(32) + (b"\x00\x00\x0dhuggingface.co" * 2)))),
            "unknown-name-type": tls_record(client_hello(extensions=extension(
                0, b"\x00\x10\x01\x00\x0dhuggingface.co"))),
            "ech-after-sni": tls_record(client_hello(extensions=sni + extension(0xfe0d, b"\x00"))),
            "ech-before-sni": tls_record(client_hello(extensions=extension(0xfe0d, b"") + sni)),
            "esni-legacy": tls_record(client_hello(extensions=sni + extension(0xffce, b"\x00"))),
            "ech-draft-08": tls_record(client_hello(extensions=sni + extension(0xfe08, b"\x00"))),
            "ech-draft-09": tls_record(client_hello(extensions=sni + extension(0xfe09, b"\x00"))),
            "ech-draft-0a": tls_record(client_hello(extensions=sni + extension(0xfe0a, b"\x00"))),
            "ech-draft-0b": tls_record(client_hello(extensions=sni + extension(0xfe0b, b"\x00"))),
            "ech-draft-0c": tls_record(client_hello(extensions=sni + extension(0xfe0c, b"\x00"))),
            "extension-truncated": tls_record(client_hello(extensions=sni + b"\x00")),
            "extension-length": tls_record(client_hello(extensions=sni + b"\x00\x15\xff\xff")),
            "sni-list-length": tls_record(client_hello(extensions=extension(
                0, b"\x00\x0f\x00\x00\x0dhuggingface.co"))),
            "sni-name-length": tls_record(client_hello(extensions=extension(
                0, b"\x00\x10\x00\x00\x0chuggingface.co"))),
            "non-tls": b"GET / HTTP/1.1\r\nHost: huggingface.co\r\n\r\n",
            "ssl3-record": b"\x16\x03\x00" + uint16(len(hello)) + hello,
            "non-handshake-record": b"\x17\x03\x03" + uint16(len(hello)) + hello,
            "empty-record": tls_record(b""),
            "oversized-record": b"\x16\x03\x01\xff\xff",
            "oversized-handshake": tls_record(b"\x01\xff\xff\xff"),
            "not-client-hello": tls_record(b"\x02" + hello[1:]),
            "truncated-header": b"\x16\x03\x01\x00",
            "truncated-record": tls_record(hello)[:-1],
            "truncated-handshake": tls_record(hello[:-1]),
            "ssl3-hello": tls_record(hello[:4] + b"\x03\x00" + hello[6:]),
            "session-id-too-long": tls_record(hello[:38] + b"\x21" + hello[39:]),
            "empty-cipher-suites": tls_record(hello[:39] + b"\x00\x00" + hello[41:]),
            "odd-cipher-suites": tls_record(hello[:39] + b"\x00\x03" + hello[41:]),
            "empty-compression": tls_record(hello[:43] + b"\x00" + hello[44:]),
            "no-null-compression": tls_record(hello[:44] + b"\x01" + hello[45:]),
            "extensions-length": tls_record(hello[:45] + b"\x00\x00" + hello[47:]),
            "duplicate-other-extension": tls_record(client_hello(extensions=(
                sni + extension(21, b"") + extension(21, b"")))),
            "extra-handshake-data-in-record": tls_record(hello + b"\x01\x00\x00\x00"),
            "non-handshake-continuation": tls_record(hello[:10]) + (
                b"\x17\x03\x03" + uint16(len(hello) - 10) + hello[10:]),
        }
        for name in [b"", b"Huggingface.co", b"huggingface.co.", b"huggingface..co",
                     b"hugging_face.co", b"-x.huggingface.co", b"x-.huggingface.co",
                     b"x" * 64 + b".hf.co", b"a." * 127 + b"hf.co", b"\xff.hf.co",
                     b"huggingface.co\x00", b"127.0.0.1", b"hf.co"]:
            cases[repr(name)] = tls_record(client_hello(name))
        for label, payload in cases.items():
            with self.subTest(label=label):
                received, logs = self.exchange(payload)
                self.assertEqual(received, b"", label)
                self.assertIn('"decision": "deny"', logs)
                self.assertNotIn('"decision": "allow"', logs)

    def test_sni_parser_rejects_trailing_newline(self):
        with self.assertRaises(ValueError):
            ep._client_hello_sni(client_hello(b"huggingface.co\n")[4:])

    def test_record_overhead_cannot_exceed_wire_buffer(self):
        payload = tls_record(b"\x01\x00\xff\xfc")
        payload += tls_record(b"\x00") * ((ep.MAX_TLS_BUFFER - len(payload)) // 6 + 1)
        received, logs = self.exchange(payload)
        self.assertEqual(received, b"")
        self.assertIn("TLS buffer limit", logs)

    def test_deadline_rejects_silent_partial_and_trickling_clients(self):
        payload = tls_record(client_hello())
        with mock.patch.object(ep, "TLS_HELLO_TIMEOUT", 0.15):
            for label, data, parts, interval in [
                ("silent", b"", None, None),
                ("partial", b"\x16", None, None),
                ("trickling", b"", [payload[i:i + 1] for i in range(5)] + [payload[5:]], 0.04),
            ]:
                with self.subTest(label=label):
                    started = time.monotonic()
                    received, logs = self.exchange(data, fragments=parts,
                                                   keep_open=(label != "trickling"),
                                                   send_interval=interval)
                    self.assertEqual(received, b"")
                    self.assertIn('"reason": "tls-client-hello"', logs)
                    self.assertLess(time.monotonic() - started, 0.7)

    def test_plaintext_record_size_boundary(self):
        sni = server_name(b"huggingface.co")
        for delta in [0, 1]:
            with self.subTest(delta=delta):
                padding = ep.MAX_TLS_RECORD + delta - len(client_hello()) - 4
                payload = tls_record(client_hello(extensions=sni + extension(21, b"\x00" * padding)))
                received, _ = self.exchange(payload)
                self.assertEqual(received, payload if delta == 0 else b"")

    def test_client_hello_size_and_wire_buffer_boundaries(self):
        base = client_hello()
        sni = server_name(b"huggingface.co")
        for delta in [0, 1]:
            with self.subTest(limit="handshake", delta=delta):
                padding = ep.MAX_TLS_HELLO + delta - len(base) - 4
                hello = client_hello(extensions=sni + extension(21, b"\x00" * padding))
                payload = b"".join(tls_record(hello[i:i + 16384])
                                   for i in range(0, len(hello), 16384))
                received, logs = self.exchange(payload)
                self.assertEqual(received, payload if delta == 0 else b"")
        payload = tls_record(base)
        for delta in [0, -1]:
            with self.subTest(limit="wire", delta=delta), mock.patch.object(
                    ep, "MAX_TLS_BUFFER", len(payload) + delta):
                received, logs = self.exchange(payload)
                self.assertEqual(received, payload if delta == 0 else b"")
                if delta:
                    self.assertIn("TLS buffer limit", logs)

    def test_openssl_client_hellos_without_network(self):
        for version in [ssl.TLSVersion.TLSv1_2, ssl.TLSVersion.TLSv1_3]:
            with self.subTest(version=version.name):
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                ctx.minimum_version = ctx.maximum_version = version
                incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
                client = ctx.wrap_bio(incoming, outgoing, server_hostname="huggingface.co")
                with self.assertRaises(ssl.SSLWantReadError):
                    client.do_handshake()
                payload = outgoing.read()
                received, _ = self.exchange(payload)
                self.assertEqual(received, payload)

    def test_all_truncated_prefixes_are_refused(self):
        payload = tls_record(client_hello())
        for end in range(len(payload)):
            with self.subTest(end=end):
                received, _ = self.exchange(payload[:end])
                self.assertEqual(received, b"")

    def test_matching_sni_and_xet_preserve_tunnel_bytes(self):
        for host in ["huggingface.co", "hf.co", "cas-bridge.xethub.hf.co",
                     "cas-server.xethub.hf.co", "transfer.xethub.hf.co"]:
            with self.subTest(host=host):
                payload = tls_record(client_hello(host.encode())) + b"following-tunnel-bytes"
                received, logs = self.exchange(payload, host=host)
                self.assertEqual(received, payload)
                self.assertIn('"decision": "allow"', logs)

    def test_fragmented_hello_preserves_record_and_tcp_bytes(self):
        hello = client_hello()
        records = b"".join(tls_record(hello[i:i + 7]) for i in range(0, len(hello), 7))
        received, _ = self.exchange(records, host="HuggingFace.co.",
                                    fragments=[records[i:i + 1] for i in range(len(records))])
        self.assertEqual(received, records)

    def test_mismatched_sni_never_reaches_upstream(self):
        received, logs = self.exchange(tls_record(client_hello(b"example.com")))
        self.assertEqual(received, b"", "CONNECT must not permit domain-fronted TLS")
        self.assertIn('"decision": "deny"', logs)
        self.assertNotIn('"decision": "allow"', logs)


if __name__ == "__main__":
    unittest.main(verbosity=2)
