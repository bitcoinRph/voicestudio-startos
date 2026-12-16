"""Bidirectional byte pump shared by the jail relay and the egress proxy.

A connection is closed only when **both** directions have been silent for the
idle timeout. Timing each direction on its own would cut a long upload,
download, streaming response or model transfer that is quiet one way, because
uvicorn reads a half-close as the client leaving.

Two clocks, because they answer different questions. The idle timeout bounds a
connection on which nobody has anything to say; a caller that waits minutes
for a synchronous answer is in that state legitimately, so the caller of
``pump`` picks it. The stall timeout bounds a peer that has stopped *reading*
while bytes are waiting for it, which no healthy client does.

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


def pump(a: socket.socket, b: socket.socket, idle_timeout: float,
         stall_timeout: float | None = None) -> None:
    """Copy both ways until both directions are idle or either side ends.

    ``stall_timeout`` (default: ``idle_timeout``) is how long one side may
    refuse pending bytes before the connection is dropped.
    """
    if stall_timeout is None:
        stall_timeout = idle_timeout
    for s in (a, b):
        s.setblocking(True)
        s.settimeout(None)
    last = [time.monotonic()]
    lock = threading.Lock()

    def one_way(src: socket.socket, dst: socket.socket) -> None:
        # A clean end of input is passed on as a half-close and leaves the
        # other direction running. A stalled or broken peer ends the whole
        # connection: the other direction would otherwise wait out the idle
        # timeout on a connection that can no longer be answered.
        broken = False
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
                _send_all(dst, data, time.monotonic() + stall_timeout)
                with lock:
                    last[0] = time.monotonic()
        except (OSError, ValueError):
            broken = True
            return
        finally:
            ends = (((dst, socket.SHUT_RDWR), (src, socket.SHUT_RDWR)) if broken
                    else ((dst, socket.SHUT_WR), (src, socket.SHUT_RD)))
            for s, how in ends:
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
