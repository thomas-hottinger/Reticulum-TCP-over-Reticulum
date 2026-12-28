# SPDX-License-Identifier: MIT
"""Client-Seite: Ziel öffnen, Liste abfragen, pipe, listen, term."""

import logging
import socket
import sys
import threading
import time

from . import protocol as p
from . import rns_adapter
from .endpoints import SocketEndpoint, StdioEndpoint
from .session import ABORTED, LOST, Session

log = logging.getLogger("rntcp")

EXIT_OK, EXIT_ERROR, EXIT_USAGE, EXIT_UNREACHABLE, EXIT_DENIED, EXIT_TARGET, EXIT_LOST = range(7)

_ERROR_EXITS = {"DENIED": EXIT_DENIED, "NOT_IDENTIFIED": EXIT_DENIED, "LIMIT": EXIT_DENIED,
                "UNKNOWN_TARGET": EXIT_TARGET, "CONNECT_FAILED": EXIT_TARGET}


class ClientError(Exception):
    def __init__(self, message, exit_code=EXIT_ERROR):
        super().__init__(message)
        self.exit_code = exit_code


class Client:
    def __init__(self, identity, destination, timeout=None):
        self.identity = identity
        self.destination = destination
        self.timeout = timeout

    def _connect(self):
        try:
            return rns_adapter.connect(self.destination, self.timeout)
        except rns_adapter.ConnectError as e:
            raise ClientError(str(e), EXIT_UNREACHABLE)

    def _send(self, link, frame):
        while not link.try_send(frame):
            if link.closed.wait(0.02):
                raise ClientError("Verbindung abgerissen", EXIT_LOST)

    def _answer(self, link):
        raw = link.receive(self.timeout or max(30, link.rtt * 10 + 20))
        if raw is None:
            raise ClientError("keine Antwort vom Server", EXIT_LOST)
        try:
            return p.decode(raw)
        except p.ProtocolError as e:
            raise ClientError(f"Protokollfehler: {e}")

    def _request(self, link, frame):
        """identify + Anfrage; bei NOT_IDENTIFIED bis zu dreimal wiederholen."""
        for attempt in range(3):
            link.identify(self.identity)
            self._send(link, frame)
            kind, fields = self._answer(link)
            if not (kind == p.ERROR and fields[0] == "NOT_IDENTIFIED" and attempt < 2):
                break
        if kind == p.ERROR:
            code, text = fields
            raise ClientError(f"Server lehnt ab: {code} {text}".strip(), _ERROR_EXITS.get(code, EXIT_ERROR))
        return kind, fields

    def open(self, target):
        """Gibt (link, Sendefenster) zurück."""
        if len(target.encode()) > p.MAX_TARGET:
            raise ClientError("Zielangabe zu lang", EXIT_USAGE)
        link = self._connect()
        try:
            kind, fields = self._request(link, p.encode(p.OPEN, p.VERSION, target, p.DEFAULT_WINDOW))
            if kind != p.OPEN_OK or not p.valid_window(fields[1]):
                raise ClientError("unerwartete Antwort vom Server")
        except BaseException:
            link.close()
            raise
        return link, fields[1]

    def list(self):
        link = self._connect()
        try:
            kind, fields = self._request(link, p.encode(p.LIST, p.VERSION))
            entries = []
            while True:
                if kind != p.LIST_REPLY:
                    raise ClientError("unerwartete Antwort vom Server")
                entries += fields[0]
                if fields[1]:
                    return entries
                if len(entries) > 10000:
                    raise ClientError("Liste zu lang")
                kind, fields = self._answer(link)
        finally:
            link.close()


def _exit_code(session, result):
    if result == LOST:
        log.error("Verbindung abgerissen")
        return EXIT_LOST
    if result == ABORTED:
        log.error("abgebrochen: %s", session.abort_reason or "durch den Server")
        return EXIT_ERROR
    return EXIT_OK


def pipe(client, target):
    link, window = client.open(target)
    session = Session(link, StdioEndpoint(), send_window=window, remote_eof_grace=5)
    return _exit_code(session, session.run())


def terminal(client, target, raw):
    from .terminal import TerminalEndpoint, raw_mode

    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise ClientError("'term' braucht ein Terminal, sonst 'pipe' benutzen", EXIT_USAGE)
    link, window = client.open(target)
    print("Verbunden. Beenden mit Ctrl-]", file=sys.stderr)
    with raw_mode():
        holder = []
        endpoint = TerminalEndpoint(raw=raw, on_quit=lambda: holder[0].stop())
        holder.append(Session(link, endpoint, send_window=window, remote_eof_grace=0))
        result = holder[0].run()
    print(file=sys.stderr)
    return _exit_code(holder[0], result)


def _serve_local(client, target, sock, peer, sessions):
    session = None
    try:
        link, window = client.open(target)
        session = Session(link, SocketEndpoint(sock), send_window=window)
        sessions.add(session)
        _exit_code(session, session.run())
    except ClientError as e:
        log.error("%s: %s", peer, e)
    except Exception:
        log.exception("%s: unerwarteter Fehler", peer)
    finally:
        sessions.discard(session)
        sock.close()


def listen(client, target, bind, port, stop):
    family = socket.AF_INET6 if ":" in bind else socket.AF_INET
    with socket.create_server((bind, port), family=family) as server:
        server.settimeout(0.2)
        sessions = set()
        log.info("lausche auf %s Port %d", bind, server.getsockname()[1])
        while not stop.is_set():
            try:
                sock, address = server.accept()
            except TimeoutError:
                continue
            sock.settimeout(None)
            threading.Thread(target=_serve_local, args=(client, target, sock, address[0], sessions),
                             daemon=True).start()
    for session in list(sessions):  # ordentlich abbauen
        session.stop()
    deadline = time.monotonic() + 5
    while sessions and time.monotonic() < deadline:
        time.sleep(0.05)
    return EXIT_OK
