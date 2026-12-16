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

    def test_a_silent_wait_longer_than_the_stall_timeout_is_kept(self):
        """Both sides are quiet while a synchronous request is computed."""
        left, a = socket.socketpair()
        b, right = socket.socketpair()
        for s in (left, right):
            s.settimeout(5)
        worker = threading.Thread(target=relay.pump, args=(a, b, 5.0, 0.3),
                                  daemon=True)
        worker.start()
        for s in (left, right, a, b):
            self.addCleanup(s.close)
        left.sendall(b"POST /generate")
        self.assertEqual(right.recv(32), b"POST /generate")
        time.sleep(1.2)  # Four stall timeouts of silence in both directions.
        self.assertTrue(worker.is_alive(), "a waiting request was cut")
        right.sendall(b"audio")
        self.assertEqual(left.recv(8), b"audio")

    def test_a_peer_that_stops_reading_is_dropped_on_the_stall_timeout(self):
        left, a = socket.socketpair()
        b, right = socket.socketpair()
        worker = threading.Thread(target=relay.pump, args=(a, b, 60.0, 0.5),
                                  daemon=True)
        worker.start()
        for s in (left, right, a, b):
            self.addCleanup(s.close)
        left.settimeout(0.05)
        deadline = time.monotonic() + 10
        # ``right`` never reads: fill every buffer on the way to it.
        while worker.is_alive() and time.monotonic() < deadline:
            try:
                left.send(b"x" * 65536)
            except (TimeoutError, BlockingIOError):
                time.sleep(0.05)
            except OSError:
                break
        worker.join(5)
        self.assertFalse(worker.is_alive(),
                         "a stalled peer was held for the idle timeout")


class Inbound(unittest.TestCase):
    """The jail's inbound relay, against an application that answers late."""

    def setUp(self):
        for name, value in (("RELAY_IDLE_TIMEOUT", 0.4),
                            ("INBOUND_IDLE_TIMEOUT", 20.0)):
            self.addCleanup(setattr, netjail, name, getattr(netjail, name))
            setattr(netjail, name, value)
        self.addCleanup(setattr, relay, "POLL_INTERVAL", relay.POLL_INTERVAL)
        relay.POLL_INTERVAL = 0.05

    def test_a_slow_synchronous_answer_reaches_the_client(self):
        """On a CPU host /generate is silent for minutes before it answers.

        The tunnel clock (RELAY_IDLE_TIMEOUT) must not apply to it.
        """
        app = socket.socket()
        app.bind(("127.0.0.1", 0))
        app.listen(1)
        front = socket.socket()
        front.bind(("127.0.0.1", 0))
        front.listen(1)
        for s in (app, front):
            self.addCleanup(s.close)
        seen = {}

        def application():
            conn, peer = app.accept()
            seen["source"] = peer[0]
            conn.recv(64)
            time.sleep(netjail.RELAY_IDLE_TIMEOUT * 4)
            conn.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
            conn.close()

        threading.Thread(target=application, daemon=True).start()
        client = socket.create_connection(front.getsockname())
        client.settimeout(10)
        self.addCleanup(client.close)
        conn, _ = front.accept()
        client.sendall(b"POST /generate HTTP/1.1\r\n\r\n")
        watched = []
        real_keep_alive = netjail.keep_alive
        self.addCleanup(setattr, netjail, "keep_alive", real_keep_alive)

        def keep_alive(sock):
            watched.append(sock)
            real_keep_alive(sock)

        netjail.keep_alive = keep_alive
        threading.Thread(target=netjail.relay_inbound,
                         args=(conn, app.getsockname()[1], "127.0.0.2"),
                         daemon=True).start()
        self.assertEqual(client.recv(64), b"HTTP/1.1 200 OK\r\n\r\n")
        self.assertEqual(seen["source"], "127.0.0.2")
        self.assertEqual(watched, [conn], "the client socket has no keepalive")

    def test_inbound_clients_are_watched_by_tcp_keepalive(self):
        front = socket.socket()
        front.bind(("127.0.0.1", 0))
        front.listen(1)
        client = socket.create_connection(front.getsockname())
        conn, _ = front.accept()
        for s in (front, client, conn):
            self.addCleanup(s.close)
        netjail.keep_alive(conn)
        self.assertEqual(conn.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE), 1)
        detect = (conn.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE)
                  + conn.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL)
                  * conn.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT))
        self.assertLessEqual(detect, 300, "a vanished client holds a slot too long")


class InboundBudget(unittest.TestCase):
    def test_the_inbound_idle_clock_covers_upstreams_own_budgets(self):
        # docs/performance.md at the pinned tag: up to 1800 s in the queue
        # (OMNIVOICE_GPU_QUEUE_TIMEOUT_S) plus 600 s of CPU compute
        # (OMNIVOICE_CPU_GENERATE_TIMEOUT_S), which grows with the text.
        self.assertGreaterEqual(netjail.INBOUND_IDLE_TIMEOUT, 2 * (1800 + 600))
        self.assertLessEqual(netjail.RELAY_IDLE_TIMEOUT, 300)


if __name__ == "__main__":
    unittest.main()
