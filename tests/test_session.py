# SPDX-License-Identifier: MIT
"""Weiterleitung ohne Netzwerk: zwei verbundene Attrappen statt Reticulum."""
import hashlib
import os
import queue
import socket
import threading
import time
import unittest

from rntcp import protocol as p
from rntcp.endpoints import SocketEndpoint
from rntcp.session import ABORTED, CLEAN, LOST, Session


class FakeLink:
    max_frame = 420
    rtt = 0.01

    def __init__(self):
        self.closed = threading.Event()
        self.inbox = queue.Queue()
        self.callbacks = []
        self.peer = None

    def try_send(self, frame):
        assert len(frame) <= self.max_frame
        if self.peer.inbox.qsize() > 16:
            return False
        self.peer.inbox.put(frame)
        return True

    def set_receiver(self, receiver):
        def deliver():
            while not (self.closed.is_set() and self.inbox.empty()):
                try:
                    receiver(self.inbox.get(timeout=0.02))
                except queue.Empty:
                    pass
            for callback in self.callbacks:
                callback()
        threading.Thread(target=deliver, daemon=True).start()

    def add_close_callback(self, callback):
        self.callbacks.append(callback)

    def close(self):
        self.closed.set()
        self.peer.closed.set()


def pair(window=8192):
    """(Anwendung, Ziel, Sitzungen, Ergebnisse, Threads)"""
    a, b = FakeLink(), FakeLink()
    a.peer, b.peer = b, a
    app, local = socket.socketpair()
    remote, target = socket.socketpair()
    sessions = [Session(a, SocketEndpoint(local), window, window),
                Session(b, SocketEndpoint(remote), window, window)]
    results = [None, None]

    def run(i):
        results[i] = sessions[i].run()

    threads = [threading.Thread(target=run, args=(i,), daemon=True) for i in (0, 1)]
    for t in threads:
        t.start()
    return app, target, sessions, results, threads


def read_all(sock, delay=0.0):
    data = bytearray()
    while chunk := sock.recv(4096):
        data += chunk
        time.sleep(delay)
    return bytes(data)


class SessionTests(unittest.TestCase):
    def join(self, threads):
        for t in threads:
            t.join(20)
            self.assertFalse(t.is_alive(), "Sitzung hängt")

    def test_both_directions_with_slow_receiver(self):
        app, target, sessions, results, threads = pair()
        payload = os.urandom(300_000)
        got = {}
        workers = [
            threading.Thread(target=lambda: got.setdefault("target", read_all(target, 0.001))),
            threading.Thread(target=lambda: got.setdefault("app", read_all(app))),
        ]
        for w in workers:
            w.start()

        def send(sock):
            sock.sendall(payload)
            sock.shutdown(socket.SHUT_WR)

        senders = [threading.Thread(target=send, args=(s,)) for s in (app, target)]
        for s in senders:
            s.start()
        for t in senders + workers:
            t.join(30)
        self.join(threads)
        digest = hashlib.sha256(payload).digest()
        for side in ("app", "target"):
            self.assertEqual(hashlib.sha256(got[side]).digest(), digest, side)
        self.assertEqual(results, [CLEAN, CLEAN])

    def test_window_limits_unconsumed_data(self):
        app, target, sessions, results, threads = pair(window=4096)
        app.setblocking(False)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:  # Ziel liest nie
            try:
                app.send(b"x" * 65536)
            except BlockingIOError:
                time.sleep(0.01)
        self.assertLessEqual(sessions[1]._outstanding, 4096)
        self.assertIsNone(sessions[1].abort_reason)
        sessions[0].abort("Test")
        target.close()
        self.join(threads)
        self.assertEqual(results[0], ABORTED)

    def test_link_loss_closes_sockets(self):
        app, target, sessions, results, threads = pair()
        app.sendall(b"hallo")
        self.assertEqual(target.recv(10), b"hallo")
        sessions[0].link.close()
        self.join(threads)
        self.assertEqual(results, [LOST, LOST])
        self.assertEqual(app.recv(10), b"")
        self.assertEqual(target.recv(10), b"")

    def test_data_over_window_is_a_protocol_error(self):
        app, target, sessions, results, threads = pair(window=1024)
        for _ in range(8):
            sessions[0].link.try_send(p.encode_data(b"z" * 400))
        self.join(threads[1:])
        self.assertIn("Empfangsfenster", sessions[1].abort_reason or "")
