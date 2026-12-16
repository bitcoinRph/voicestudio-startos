"""Bidirectional byte pump shared by the jail relay and the egress proxy.

A connection is closed only when **both** directions have been silent for the
idle timeout. Timing each direction on its own would cut a long upload,
download, streaming response or model transfer that is quiet one way, because
uvicorn reads a half-close as the client leaving.

Standard library only; imported by scripts run with ``python3 -I``.
"""

from __future__ import annotations

import select
import socket
import threading
import time

POLL_INTERVAL = 5.0
CHUNK = 65536


def _send_all(sock: socket.socket, data: bytes, deadline: float) -> None:
    """Send everything, waiting only while the peer can still be written to."""
    view = memoryview(data)
    while view:
        if time.monotonic() > deadline:
            raise TimeoutError("peer stopped reading")
        if not select.select([], [sock], [], POLL_INTERVAL)[1]:
            continue
        sent = sock.send(view)
        if not sent:
            raise OSError("peer closed")
        view = view[sent:]


def pump(a: socket.socket, b: socket.socket, idle_timeout: float) -> None:
    """Copy both ways until both directions are idle or either side ends."""
    for s in (a, b):
        s.setblocking(True)
        s.settimeout(None)
    last = [time.monotonic()]
    lock = threading.Lock()

    def one_way(src: socket.socket, dst: socket.socket) -> None:
        try:
            while True:
                if not select.select([src], [], [], POLL_INTERVAL)[0]:
                    with lock:
                        quiet = time.monotonic() - last[0]
                    if quiet > idle_timeout:
                        return
                    continue
                data = src.recv(CHUNK)
                if not data:
                    return
                with lock:
                    last[0] = time.monotonic()
                _send_all(dst, data, time.monotonic() + idle_timeout)
                with lock:
                    last[0] = time.monotonic()
        except (OSError, ValueError):
            return
        finally:
            for s, how in ((dst, socket.SHUT_WR), (src, socket.SHUT_RD)):
                try:
                    s.shutdown(how)
                except OSError:
                    pass

    worker = threading.Thread(target=one_way, args=(b, a), daemon=True)
    worker.start()
    one_way(a, b)
    worker.join()
    for s in (a, b):
        try:
            s.close()
        except OSError:
            pass
