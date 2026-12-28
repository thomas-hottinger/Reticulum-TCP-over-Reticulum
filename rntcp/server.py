# SPDX-License-Identifier: MIT
"""rntcp serve."""

import logging
import socket
import threading
import time
from pathlib import Path

from . import config as cfg
from . import protocol as p
from . import rns_adapter
from .endpoints import SocketEndpoint
from .session import Session

log = logging.getLogger("rntcp")

REQUEST_TIMEOUT = 60
RELOAD_INTERVAL = 2


class Server:
    def __init__(self, config_path, identity_path):
        self.path = Path(config_path)
        self._stamp = self._file_stamp()
        self.config = cfg.load_server(self.path)
        self.identity = rns_adapter.load_or_create_identity(identity_path)
        self._lock = threading.Lock()
        self._links = set()
        self._active = {}  # Session oder Platzhalter -> (Anfrage, Identität, Adresse)

    def _file_stamp(self):
        try:
            stat = self.path.stat()
            return stat.st_mtime_ns, stat.st_size
        except OSError:
            return None

    def run(self, stop):
        for warning in self.config.warnings:
            log.warning(warning)
        listener = rns_adapter.Listener(self.identity, self._on_link)
        log.info("Destination-Hash: %s", listener.hash.hex())
        log.info("%d Ziele, Zugriff: %s", len(self.config.targets), self.config.access)
        next_announce, next_reload = 0, time.monotonic() + RELOAD_INTERVAL
        while not stop.wait(0.2):
            now = time.monotonic()
            interval = self.config.announce_interval
            if interval and now >= next_announce:
                listener.announce()
                next_announce = now + interval
            if now >= next_reload:
                self.reload()
                next_reload = now + RELOAD_INTERVAL
        # Clients sollen nicht erst nach Ablauf der Link-Frist vom Ende erfahren.
        with self._lock:
            links = list(self._links)
        for link in links:
            link.close()

    def reload(self):
        stamp = self._file_stamp()
        if stamp == self._stamp:
            return
        self._stamp = stamp
        try:
            new = cfg.load_server(self.path)
        except cfg.ConfigError as e:
            log.error("Konfiguration abgelehnt, die bisherige bleibt aktiv: %s", e)
            return
        with self._lock:
            self.config = new
            active = list(self._active.items())
        log.info("Konfiguration neu geladen")
        for warning in new.warnings:
            log.warning(warning)
        for session, (request, identity, address) in active:
            try:
                allowed = new.authorize(request, identity) == address
            except cfg.AccessError:
                allowed = False
            if not allowed and isinstance(session, Session):
                session.abort("durch neue Konfiguration nicht mehr erlaubt")

    def _on_link(self, link):
        with self._lock:
            if len(self._links) >= self.config.max_connections * 2:
                link.close()
                return
            self._links.add(link)
        threading.Thread(target=self._serve_link, args=(link,), daemon=True).start()

    def _serve_link(self, link):
        try:
            self._handle(link)
        except Exception:
            log.exception("Fehler in einer Verbindung")
        finally:
            link.close()
            with self._lock:
                self._links.discard(link)

    def _reply(self, link, frame):
        deadline = time.monotonic() + 30
        while not link.closed.is_set() and time.monotonic() < deadline:
            if link.try_send(frame):
                return True
            time.sleep(0.02)
        return False

    def _refuse(self, link, code, identity, request, text=""):
        log.warning("abgelehnt: %s client=%s ziel=%r %s", code, identity or "-", request, text)
        self._reply(link, p.error(code, text))

    def _handle(self, link):
        """Anfragen eines Links bearbeiten: LIST oder OPEN."""
        attempts = 0
        while attempts < 4:
            raw = link.receive(REQUEST_TIMEOUT)
            if raw is None:
                return
            attempts += 1
            try:
                kind, fields = p.decode(raw)
            except p.ProtocolError:
                return
            if kind not in (p.OPEN, p.LIST):
                return
            if fields[0] != p.VERSION:
                self._reply(link, p.error("VERSION", f"Server spricht Version {p.VERSION}"))
                break
            identity = self._identity_of(link)
            config = self.config
            request = fields[1] if kind == p.OPEN else "(Liste)"
            try:
                if kind == p.LIST:
                    for frame in p.list_replies(config.visible(identity), link.max_frame):
                        self._reply(link, frame)
                    break
                if len(request.encode()) > p.MAX_TARGET or not p.valid_window(fields[2]):
                    return
                address = config.authorize(request, identity)
            except cfg.AccessError as e:
                self._refuse(link, e.code, identity, request)
                if e.code == cfg.NOT_IDENTIFIED:
                    continue  # identify() wird nicht quittiert, Client wiederholt
                break
            self._tunnel(link, identity, request, address, fields[2], config)
            return
        link.closed.wait(30)  # Antwort zustellen lassen, der Client baut ab

    def _identity_of(self, link):
        deadline = time.monotonic() + min(1 + link.rtt * 2, 10)
        while link.remote_identity is None and time.monotonic() < deadline and not link.closed.is_set():
            time.sleep(0.02)
        return link.remote_identity

    def _tunnel(self, link, identity, request, address, window, config):
        token = object()
        with self._lock:
            same = sum(1 for _, who, _ in self._active.values() if identity and who == identity)
            full = (len(self._active) >= config.max_connections
                    or same >= config.max_connections_per_client)
            if not full:
                self._active[token] = (request, identity, address)
        if full:
            self._refuse(link, "LIMIT", identity, request)
            link.closed.wait(30)
            return
        try:
            try:
                sock = socket.create_connection(address, timeout=config.connect_timeout)
            except OSError as e:
                # Fehlertext nur ins Log, nicht an den Client
                log.warning("Ziel nicht erreichbar: %r: %s", request, e)
                self._refuse(link, "CONNECT_FAILED", identity, request)
                link.closed.wait(30)
                return
            sock.settimeout(None)
            session = Session(link, SocketEndpoint(sock), send_window=window)
            with self._lock:
                del self._active[token]
                token = session
                self._active[token] = (request, identity, address)
                current = self.config
            if current is not config:  # während des Verbindens neu geladen
                try:
                    current.authorize(request, identity)
                except cfg.AccessError as e:
                    sock.close()
                    self._refuse(link, e.code, identity, request)
                    link.closed.wait(30)
                    return
            if link.closed.is_set() or not self._reply(link, p.encode(p.OPEN_OK, p.VERSION, p.DEFAULT_WINDOW)):
                sock.close()
                return
            started = time.monotonic()
            log.info("Beginn client=%s ziel=%r", identity or "-", request)
            result = session.run()
            log.info("Ende client=%s ziel=%r dauer=%.1fs gesendet=%d empfangen=%d ergebnis=%s %s",
                     identity or "-", request, time.monotonic() - started,
                     session.bytes_received, session.bytes_sent, result, session.abort_reason or "")
        finally:
            with self._lock:
                self._active.pop(token, None)
