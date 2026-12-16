"""The shared relay pump: a tunnel busy one way must not be timed out."""

from pathlib import Path
import socket
import sys
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "assets" / "egress"))
import relay  # type: ignore[import-not-found]  # noqa: E402 (path set above)
import egress_proxy  # type: ignore[import-not-found]  # noqa: E402
import netjail  # type: ignore[import-not-found]  # noqa: E402


class Limits(unittest.TestCase):
    def test_the_jail_never_asks_for_more_tunnels_than_the_proxy_serves(self):
        self.assertLessEqual(netjail.MAX_EGRESS_RELAYS, egress_proxy.MAX_TUNNELS)
        self.assertLessEqual(egress_proxy.MAX_TUNNELS, egress_proxy.MAX_CLIENTS)


class Pump(unittest.TestCase):
    def pair(self):
        left, a = socket.socketpair()
        b, right = socket.socketpair()
        for s in (left, right):
            s.settimeout(5)
        worker = threading.Thread(target=relay.pump, args=(a, b, self.idle),
                                  daemon=True)
        worker.start()
        for s in (left, right, a, b):
            self.addCleanup(s.close)
        return left, right, worker

    def setUp(self):
        self.idle = 1.0
        self.poll = relay.POLL_INTERVAL
        relay.POLL_INTERVAL = 0.05
        self.addCleanup(setattr, relay, "POLL_INTERVAL", self.poll)

    def test_both_ways_are_copied_and_a_half_close_is_passed_on(self):
        left, right, worker = self.pair()
        left.sendall(b"request")
        self.assertEqual(right.recv(16), b"request")
        right.sendall(b"response")
        self.assertEqual(left.recv(16), b"response")
        left.shutdown(socket.SHUT_WR)
        self.assertEqual(right.recv(16), b"")
        right.close()
        worker.join(5)
        self.assertFalse(worker.is_alive())

    def test_a_long_one_way_transfer_outlives_the_idle_timeout(self):
        """A model download is quiet client-to-upstream for minutes."""
        left, right, worker = self.pair()
        left.sendall(b"GET /model HTTP/1.1\r\n\r\n")
        self.assertEqual(right.recv(64), b"GET /model HTTP/1.1\r\n\r\n")
        received = bytearray()
        chunks = 15
        for index in range(chunks):
            right.sendall(b"%04d" % index)
            time.sleep(self.idle / 5)
            received.extend(left.recv(4))
        self.assertEqual(bytes(received),
                         b"".join(b"%04d" % i for i in range(chunks)))
        self.assertTrue(worker.is_alive())

    def test_a_tunnel_idle_both_ways_is_closed(self):
        left, right, worker = self.pair()
        left.sendall(b"ping")
        self.assertEqual(right.recv(8), b"ping")
        worker.join(self.idle * 6)
        self.assertFalse(worker.is_alive(), "an idle tunnel was never closed")
        self.assertEqual(left.recv(8), b"")


if __name__ == "__main__":
    unittest.main()
