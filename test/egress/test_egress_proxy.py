"""Synthetic tests for the egress proxy policy. No network: resolution is stubbed.

Run: python3 -I test/egress/test_egress_proxy.py
"""

import importlib.util
import io
import os
import socket
import sys
import tempfile
import threading
import time
import unittest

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
            self.answers["huggingface.co"] = ip
            r = self.ask(b"CONNECT huggingface.co:443 HTTP/1.1\r\n\r\n")
            self.assertTrue(r.startswith(b"HTTP/1.1 403"), (ip, r))

    def test_garbage_and_oversized_heads(self):
        self.assertTrue(self.ask(b"\x16\x03\x01garbage\r\n\r\n").startswith(b"HTTP/1.1 400"))
        r = self.ask(b"CONNECT huggingface.co:443 HTTP/1.1\r\n" + b"X: y\r\n" * 2000 + b"\r\n")
        self.assertTrue(r.startswith(b"HTTP/1.1 400") or r == b"RESET", r)
        # Tunnel bytes sent before the 200 are refused (no pipelining into a tunnel).
        self.assertTrue(self.ask(b"CONNECT huggingface.co:443 HTTP/1.1\r\n\r\n\x16\x03\x01")
                        .startswith(b"HTTP/1.1 400"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
