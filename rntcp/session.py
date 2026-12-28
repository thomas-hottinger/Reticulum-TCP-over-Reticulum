# SPDX-License-Identifier: MIT
"""Weiterleitung zwischen einem lokalen Endpunkt und einem FrameLink.

Ein Endpunkt hat: read(n) -> bytes (b"" = Ende), write(daten), close_write(),
abort() (muss blockierte read/write-Aufrufe möglichst lösen).
"""

import queue
import threading
import time

from . import protocol as p

# Ergebnisse von run()
CLEAN, LOST, ABORTED = "clean", "lost", "aborted"

_LINK_CLOSED, _WAKE = -1, -2


class Session:
    def __init__(self, link, endpoint, send_window, receive_window=p.DEFAULT_WINDOW,
                 remote_eof_grace=None, close_timeout=600):
        self.link = link
        self.endpoint = endpoint
        self.bytes_sent = 0
        self.bytes_received = 0
        self._receive_window = receive_window
        self._grace = remote_eof_grace
        self._close_timeout = close_timeout
        self._queue = queue.Queue()
        self._credit = send_window
        self._outstanding = 0
        self._condition = threading.Condition()
        self._finished = threading.Event()
        self._sent_eof = False
        self._abort_reason = None
        self._stop_requested = False

    def abort(self, reason):
        """Aus jedem Thread aufrufbar; sendet selbst nichts."""
        if self._abort_reason is None:
            self._abort_reason = reason
            self.endpoint.abort()
            self._queue.put((_WAKE, None))

    def stop(self):
        """Ordentlich beenden (z. B. Ctrl-] im Terminal)."""
        self._stop_requested = True
        self._queue.put((_WAKE, None))

    @property
    def abort_reason(self):
        return self._abort_reason

    def on_frame(self, raw):
        """Läuft im Reticulum-Thread: nur einreihen, nie blockieren."""
        try:
            kind, value = p.decode(raw)
        except p.ProtocolError as e:
            self.abort(f"Protokollfehler: {e}")
            return
        if kind == p.CREDIT:
            with self._condition:
                self._credit = min(self._credit + max(value[0], 0), p.MAX_WINDOW)
                self._condition.notify_all()
            return
        if kind == p.DATA:
            with self._condition:
                self._outstanding += len(value)
                overflow = self._outstanding > self._receive_window
            if overflow:
                self.abort("Protokollfehler: Empfangsfenster überschritten")
                return
        self._queue.put((kind, value))

    def _send(self, frame, timeout=None):
        deadline = None if timeout is None else time.monotonic() + timeout
        pause = 0.002
        while not self.link.closed.is_set() and not self._finished.is_set():
            if self.link.try_send(frame):
                return True
            if deadline is not None and time.monotonic() > deadline:
                return False
            time.sleep(pause)
            pause = min(pause * 1.5, 0.05)
        return False

    def _read_loop(self):
        try:
            while not self._finished.is_set():
                with self._condition:
                    if self._credit <= 0:
                        self._condition.wait(0.2)
                        continue
                    size = min(self._credit, self.link.max_frame - p.DATA_OVERHEAD, p.MAX_CHUNK)
                data = self.endpoint.read(size)
                if not data:
                    if self._send(p.encode(p.EOF)):
                        self._sent_eof = True
                        self._queue.put((_WAKE, None))
                    return
                with self._condition:
                    self._credit -= len(data)
                if not self._send(p.encode_data(data)):
                    return
                self.bytes_sent += len(data)
        except Exception as e:
            if not self._finished.is_set():
                self.abort(f"Lesen fehlgeschlagen: {e}")

    def run(self):
        """Blockiert bis zum Ende der Verbindung."""
        self.link.set_receiver(self.on_frame)
        self.link.add_close_callback(lambda: self._queue.put((_LINK_CLOSED, None)))
        threading.Thread(target=self._read_loop, daemon=True).start()
        try:
            return self._write_loop()
        finally:
            self._finished.set()
            self.endpoint.abort()
            self.link.close()

    def _write_loop(self):
        unacknowledged = 0
        remote_eof_at = None
        peer_close = None   # Grund aus CLOSE der Gegenseite
        sent_close = None
        deadline = None
        while True:
            if self._abort_reason is not None:
                self._send(p.encode(p.CLOSE, "abort"), timeout=5)
                self._wait_for_ack(5)
                return ABORTED
            try:
                kind, value = self._queue.get(timeout=0.2)
            except queue.Empty:
                kind, value = _WAKE, None

            try:
                if kind == p.DATA:
                    self.endpoint.write(value)
                    self.bytes_received += len(value)
                    unacknowledged += len(value)
                    if unacknowledged >= self._receive_window // 4 or self._queue.empty():
                        with self._condition:
                            self._outstanding -= unacknowledged
                        self._send(p.encode(p.CREDIT, unacknowledged))
                        unacknowledged = 0
                elif kind == p.EOF:
                    self.endpoint.close_write()
                    remote_eof_at = time.monotonic()
                elif kind == p.CLOSE:
                    # Alles davor ist bereits geschrieben (geordneter Kanal).
                    peer_close = value[0]
                    self._send(p.encode(p.CLOSE_ACK), timeout=5)
                    deadline = time.monotonic() + 10  # die Gegenseite baut den Link ab
                elif kind == p.CLOSE_ACK:
                    return ABORTED if peer_close == "abort" else CLEAN
                elif kind == p.ERROR:
                    self.abort(f"Gegenseite meldet {value[0]}: {value[1]}")
                    continue
                elif kind == _LINK_CLOSED:
                    return self._result(peer_close, sent_close, remote_eof_at)
            except OSError as e:
                self.abort(f"Schreiben fehlgeschlagen: {e}")
                continue

            now = time.monotonic()
            if sent_close is None and peer_close is None:
                if self._stop_requested:
                    sent_close, deadline = "quit", now + 5
                elif remote_eof_at is not None and (
                        self._sent_eof or (self._grace is not None and now - remote_eof_at >= self._grace)):
                    sent_close, deadline = "eof", now + self._close_timeout
                if sent_close is not None:
                    self._send(p.encode(p.CLOSE, sent_close))
            if deadline is not None and now > deadline:
                return self._result(peer_close, sent_close, remote_eof_at)

    def _result(self, peer_close, sent_close, remote_eof_at):
        if peer_close == "abort":
            return ABORTED
        if peer_close is not None or sent_close == "quit" or (remote_eof_at is not None and self._sent_eof):
            return CLEAN
        return LOST

    def _wait_for_ack(self, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not self.link.closed.is_set():
            try:
                if self._queue.get(timeout=0.1)[0] == p.CLOSE_ACK:
                    return
            except queue.Empty:
                pass
