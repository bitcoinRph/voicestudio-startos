"""Exercise the real Linux namespace/capability gate before package packing."""

import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "assets" / "egress"))
import netjail  # type: ignore[import-not-found]  # noqa: E402 (path set above)

JAIL = Path(__file__).resolve().parents[2] / "assets" / "egress" / "netjail.py"
CAP_WRAPPER = Path(__file__).with_name("inh_wrapper.py")
FD_THEFT = Path(__file__).with_name("fd_theft.py")
PROXY = Path(__file__).resolve().parents[2] / "assets" / "egress" / "egress_proxy.py"
DROP_CAPS = (12, 13, 18, 19, 21, 27)
CHILD = (
    "import json; from pathlib import Path; "
    "fields={}; "
    "[fields.__setitem__(k.strip(), v.strip()) for k,v in "
    "(line.split(':',1) for line in Path('/proc/self/status').read_text().splitlines() "
    "if line.startswith(('CapInh:', 'CapPrm:', 'CapEff:', 'CapBnd:', 'CapAmb:', 'NoNewPrivs:')))] ; "
    "print(json.dumps(fields))"
)


class Ipv6Tables(unittest.TestCase):
    """A kernel without IPv6 has no /proc/self/net/if_inet6 or ipv6_route."""

    def setUp(self):
        self.addCleanup(setattr, netjail, "ipv6_sockets_unsupported",
                        netjail.ipv6_sockets_unsupported)
        self.missing = str(Path(tempfile.gettempdir()) / "no-such-ipv6-table")

    def test_a_missing_table_is_empty_when_the_kernel_has_no_ipv6(self):
        netjail.ipv6_sockets_unsupported = lambda: True
        self.assertEqual(netjail.ipv6_table(self.missing), [])

    def test_a_missing_table_beside_working_ipv6_refuses_to_start(self):
        netjail.ipv6_sockets_unsupported = lambda: False
        with self.assertRaises(netjail.JailError):
            netjail.ipv6_table(self.missing)

    def test_an_existing_table_is_read_whatever_the_kernel_reports(self):
        netjail.ipv6_sockets_unsupported = lambda: True
        with tempfile.NamedTemporaryFile("w", suffix=".table") as f:
            f.write("fe80000000000000 02 40 20 80 eth0\n\n")
            f.flush()
            self.assertEqual([line.split()[-1] for line in netjail.ipv6_table(f.name)],
                             ["eth0"])


class NativeJailCheck(unittest.TestCase):
    def test_child_has_no_escape_caps_in_any_set(self):
        self.assertTrue(JAIL.is_file())
        for mode in ("default", "inheritable", "ambient"):
            with self.subTest(mode=mode):
                command = ["unshare", "-Urn", "/usr/bin/python3", "-I"]
                if mode != "default":
                    command.extend([str(CAP_WRAPPER), mode, "/usr/bin/python3", "-I"])
                command.extend([
                    str(JAIL), "--listen", "127.0.0.1:0", "--app-port", "3900",
                    "--proxy-socket", "/nonexistent-qa-only", "--",
                    sys.executable, "-u", "-I", "-c", CHILD,
                ])
                done = subprocess.run(command, text=True, capture_output=True, timeout=20, check=False)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("jail ready:", done.stderr)
                fields = json.loads(done.stdout.strip())
                self.assertEqual(fields["NoNewPrivs"], "1")
                mask = sum(1 << cap for cap in DROP_CAPS)
                for name in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb"):
                    self.assertEqual(int(fields[name], 16) & mask, 0, name)

    def test_application_cannot_take_the_relay_parents_sockets(self):
        """The parent still holds sockets with a route; it must be unreadable.

        Where kernel.yama.ptrace_scope is 1, pidfd_getfd fails whatever the
        launcher does, but reading the parent's descriptors through /proc does
        not, so that assertion still catches a missing fix. The logged value is
        the launcher's own prctl readback, not a fixed string.
        """
        self.assertTrue(FD_THEFT.is_file())
        done = subprocess.run(
            ["unshare", "-Urn", "/usr/bin/python3", "-I", str(JAIL),
             "--listen", "127.0.0.1:0", "--app-port", "3900",
             "--proxy-socket", "/nonexistent-qa-only", "--",
             sys.executable, "-u", "-I", str(FD_THEFT)],
            text=True, capture_output=True, timeout=20, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("dumpable 0", done.stderr)
        result = json.loads(done.stdout.strip())
        self.assertEqual(result["stolen"], [], result)
        self.assertNotEqual(result["errnos"], [], result)
        self.assertEqual(result["proc_fd_reads"], [], result)
        self.assertNotEqual(result["proc_fd_errnos"], [], result)

    def test_a_killed_launcher_takes_the_application_with_it(self):
        """Otherwise a restart meets a second VoiceStudio on one database."""
        workdir = tempfile.TemporaryDirectory()
        self.addCleanup(workdir.cleanup)
        marker = Path(workdir.name) / "pid"
        child = (
            "import os, pathlib, time;"
            f"pathlib.Path({str(marker)!r}).write_text(str(os.getpid()));"
            "time.sleep(60)"
        )
        launcher = subprocess.Popen(
            ["unshare", "-Urn", "/usr/bin/python3", "-I", str(JAIL),
             "--listen", "127.0.0.1:0", "--app-port", "3900",
             "--proxy-socket", "/nonexistent-qa-only", "--",
             sys.executable, "-I", "-c", child],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(launcher.kill)
        for stream in (launcher.stdout, launcher.stderr):
            if stream is not None:
                self.addCleanup(stream.close)
        deadline = time.monotonic() + 15
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertTrue(marker.exists(), "the app never started")
        app = int(marker.read_text())
        launcher.kill()
        launcher.wait(10)
        for _ in range(100):
            if not Path(f"/proc/{app}").exists():
                break
            time.sleep(0.1)
        self.assertFalse(Path(f"/proc/{app}").exists(),
                         "the application outlived the killed launcher")


class InboundRelay(unittest.TestCase):
    """The relay must reach the application as 127.0.0.2 and drop idle clients."""

    def setUp(self):
        self.app = socket.socket()
        self.app.bind(("127.0.0.1", 0))
        self.app.listen(4)
        self.app.settimeout(3)
        self.addCleanup(self.app.close)
        self.port = self.app.getsockname()[1]

        self.front = socket.socket()
        self.front.bind(("127.0.0.1", 0))
        self.front.listen(4)
        self.front.settimeout(3)
        self.addCleanup(self.front.close)

    def connect(self):
        client = socket.create_connection(self.front.getsockname(), timeout=3)
        self.addCleanup(client.close)
        conn, _ = self.front.accept()
        worker = threading.Thread(
            target=netjail.relay_inbound, args=(conn, self.port, "127.0.0.2"),
            daemon=True)
        worker.start()
        return client, worker

    def test_relayed_request_arrives_from_the_non_local_source(self):
        client, worker = self.connect()
        client.sendall(b"GET /health HTTP/1.1\r\n\r\n")
        served, peer = self.app.accept()
        with served:
            self.assertEqual(peer[0], "127.0.0.2")
            self.assertEqual(served.recv(64), b"GET /health HTTP/1.1\r\n\r\n")
            served.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
        self.assertEqual(client.recv(64), b"HTTP/1.1 200 OK\r\n\r\n")
        client.close()  # The relay holds the tunnel open until the client ends it.
        worker.join(5)
        self.assertFalse(worker.is_alive())

    def test_silent_client_releases_its_slot_without_reaching_the_app(self):
        original = netjail.INBOUND_FIRST_BYTE_TIMEOUT
        netjail.INBOUND_FIRST_BYTE_TIMEOUT = 0.2
        self.addCleanup(setattr, netjail, "INBOUND_FIRST_BYTE_TIMEOUT", original)
        started = time.monotonic()
        client, worker = self.connect()
        worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertLess(time.monotonic() - started, 3)
        self.app.settimeout(0.3)
        with self.assertRaises(OSError):
            self.app.accept()
        self.assertEqual(client.recv(16), b"")


class ProxyLockdown(unittest.TestCase):
    SCRIPT = (
            "import json,sys;"
            "sys.path.insert(0, %r);"
            "import egress_proxy;"
            "egress_proxy.log_stream=open('/dev/null','w');"
            "egress_proxy.lock_down();"
            "import ctypes;"
            "dumpable=ctypes.CDLL(None).prctl(3,0,0,0,0);"
            "print(json.dumps({k.strip(): v.strip() for k, v in "
            "(l.split(':',1) for l in open('/proc/self/status')) "
            "if k in ('CapInh','CapPrm','CapEff','CapBnd','CapAmb',"
            "'NoNewPrivs')} | {'dumpable': dumpable}))"
    )

    def run_lock_down(self, command):
        self.assertTrue(PROXY.is_file())
        script = self.SCRIPT % str(PROXY.parent)
        done = subprocess.run(command + ["-c", script],
                              text=True, capture_output=True, timeout=20, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout.strip())

    def test_proxy_gives_up_every_capability(self):
        fields = self.run_lock_down(["unshare", "-Ur", "/usr/bin/python3", "-I"])
        for name in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb"):
            self.assertEqual(int(fields[name], 16), 0, name)
        self.assertEqual(fields["NoNewPrivs"], "1")
        self.assertEqual(fields["dumpable"], 0)

    def test_proxy_starts_where_the_bounding_set_cannot_be_pruned(self):
        """An already unprivileged runtime must still start, with no powers."""
        fields = self.run_lock_down([sys.executable, "-I"])
        for name in ("CapInh", "CapPrm", "CapEff", "CapAmb"):
            self.assertEqual(int(fields[name], 16), 0, name)
        self.assertEqual(fields["NoNewPrivs"], "1")
        self.assertEqual(fields["dumpable"], 0)

    def test_main_locks_down_before_it_serves(self):
        script = (
            "import json,sys;"
            f"sys.path.insert(0, {str(PROXY.parent)!r});"
            "import egress_proxy;"
            "order=[];"
            "egress_proxy.lock_down=lambda: order.append('lock_down');"
            "egress_proxy.serve_unix=lambda *a, **k: order.append('serve');"
            "egress_proxy.main(['--socket','/nonexistent-qa-only']);"
            "print(json.dumps(order))"
        )
        done = subprocess.run([sys.executable, "-I", "-c", script], text=True,
                              capture_output=True, timeout=20, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout.strip()), ["lock_down", "serve"])


if __name__ == "__main__":
    unittest.main()
