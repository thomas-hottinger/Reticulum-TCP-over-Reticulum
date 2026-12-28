# SPDX-License-Identifier: MIT
"""Die EINZIGE Stelle, die Reticulum (Paket 'rns') benutzt.

Vor einem Versionswechsel doc/Reticulum-Update.md lesen. tests/test_rns_api.py
prüft die hier benutzten Schnittstellen.

Reticulum steht unter der Reticulum License (siehe NOTICE.md).
"""

import os
import queue
import sys
import threading
import time

import RNS
from RNS.vendor import umsgpack

APP_NAME = "rntcp"
ASPECT = "tunnel"
TESTED_RNS_VERSION = "1.6.2"
FRAME_MSGTYPE = 0x5254       # muss < 0xf000 sein (darüber reserviert Reticulum)
MAX_EARLY_FRAMES = 256       # Rahmen, die vor set_receiver() gepuffert werden

packb = umsgpack.packb
unpackb = umsgpack.unpackb


def _log_to_stderr(line):
    try:
        print(line, file=sys.stderr, flush=True)
    except OSError:
        pass


# Schon vor start() umleiten: auch Identity-Funktionen schreiben ins Log.
RNS.logdest = RNS.LOG_CALLBACK
RNS.logcall = _log_to_stderr


class ConnectError(Exception):
    pass


class Frame(RNS.MessageBase):
    """Alle rntcp-Nachrichten laufen als ein Channel-Nachrichtentyp."""

    MSGTYPE = FRAME_MSGTYPE

    def __init__(self, data=b""):
        self.data = data

    def pack(self):
        return self.data

    def unpack(self, raw):
        self.data = bytes(raw)


def rns_version():
    return RNS.__version__


def start(configdir=None, verbosity=0):
    """Reticulum starten bzw. an eine laufende geteilte Instanz anhängen.

    Das Log MUSS nach stderr: stdout gehört im Pipe-Modus den Nutzdaten.
    """
    levels = {-1: RNS.LOG_CRITICAL, 0: RNS.LOG_ERROR, 1: RNS.LOG_INFO}
    level = levels.get(verbosity, RNS.LOG_DEBUG)
    RNS.Reticulum(configdir=configdir, loglevel=level, logdest=_log_to_stderr)


def is_running():
    return RNS.Reticulum.get_instance() is not None


def shutdown(code):
    """Prozess beenden. RNS.exit ruft os._exit, daher vorher selbst flushen."""
    time.sleep(0.2)  # ein eben gesendeter Verbindungsabbau soll noch hinausgehen
    try:
        sys.stderr.flush()
    except OSError:
        pass
    RNS.exit(code)


def load_or_create_identity(path):
    path = os.fspath(path)
    if os.path.exists(path):
        identity = RNS.Identity.from_file(path)
        if identity is None:
            raise ValueError(f"Identitätsdatei ist unlesbar: {path}")
        return identity
    os.makedirs(os.path.dirname(path) or ".", mode=0o700, exist_ok=True)
    identity = RNS.Identity()
    os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
    if not identity.to_file(path):
        raise ValueError(f"Identitätsdatei nicht schreibbar: {path}")
    return identity


class FrameLink:
    """Ein Reticulum-Link als geordneter, zuverlässiger Kanal für Byte-Rahmen.

    Empfangene Rahmen kommen in einem Reticulum-Thread an, der dabei eine Sperre
    des Channels hält: Der Empfänger darf dort nie blockieren oder senden.
    """

    def __init__(self):
        self.closed = threading.Event()
        self.established = threading.Event()
        self._link = None
        self._channel = None
        self._send_lock = threading.Lock()
        self._receive_lock = threading.Lock()
        self._receiver = None
        self._early = queue.Queue()
        self._close_callbacks = []

    # von Reticulum aufgerufen
    def _attach(self, link):
        self._link = link
        link.set_link_closed_callback(self._on_closed)
        self._channel = link.get_channel()
        self._channel.register_message_type(Frame)
        self._channel.add_message_handler(self._on_message)
        self.established.set()

    def _on_message(self, message):
        if not isinstance(message, Frame):
            return False
        with self._receive_lock:
            if self._receiver is not None:
                self._receiver(message.data)
            elif self._early.qsize() < MAX_EARLY_FRAMES:
                self._early.put(message.data)
        return True

    def _on_closed(self, link):
        with self._receive_lock:
            self.closed.set()
            callbacks, self._close_callbacks = self._close_callbacks, []
        for callback in callbacks:
            callback()

    # von rntcp benutzt
    def receive(self, timeout):
        """Nächsten Rahmen holen (nur vor set_receiver). None bei Ablauf oder Ende."""
        deadline = time.monotonic() + timeout
        while True:
            try:
                return self._early.get(timeout=0.1)
            except queue.Empty:
                if self.closed.is_set() or time.monotonic() > deadline:
                    return None

    def set_receiver(self, receiver):
        """Ab jetzt direkt zustellen; bereits gepufferte Rahmen zuerst."""
        with self._receive_lock:
            while not self._early.empty():
                receiver(self._early.get())
            self._receiver = receiver

    def add_close_callback(self, callback):
        with self._receive_lock:
            if not self.closed.is_set():
                self._close_callbacks.append(callback)
                return
        callback()

    @property
    def max_frame(self):
        return self._channel.mdu

    def try_send(self, data):
        """True, wenn der Rahmen angenommen wurde; False, wenn gerade kein Platz ist."""
        with self._send_lock:
            if self.closed.is_set() or self._link.status != RNS.Link.ACTIVE:
                return False
            if not self._channel.is_ready_to_send():
                return False
            try:
                self._channel.send(Frame(data))
            except RNS.Channel.ChannelException as e:
                if e.type == RNS.Channel.CEType.ME_LINK_NOT_READY:
                    return False
                raise
            return True

    def identify(self, identity):
        self._link.identify(identity)

    @property
    def remote_identity(self):
        """Hex-Hash der ausgewiesenen Gegenseite oder None."""
        identity = self._link.get_remote_identity()
        return identity.hash.hex() if identity else None

    @property
    def rtt(self):
        return self._link.rtt or 0.0

    def close(self):
        if self._link is not None:
            self._link.teardown()


class Listener:
    """Die eingehende Destination des Servers."""

    def __init__(self, identity, on_link):
        self._destination = RNS.Destination(identity, RNS.Destination.IN, RNS.Destination.SINGLE,
                                            APP_NAME, ASPECT)

        def established(link):
            frame_link = FrameLink()
            frame_link._attach(link)
            on_link(frame_link)

        self._destination.set_link_established_callback(established)

    @property
    def hash(self):
        return self._destination.hash

    def announce(self):
        self._destination.announce()


def connect(destination_hash, timeout=None):
    """Pfad suchen und Link zum Server aufbauen."""
    deadline = time.monotonic() + (timeout or 60)
    next_request = 0
    while not RNS.Transport.has_path(destination_hash):
        now = time.monotonic()
        if now > deadline:
            raise ConnectError("kein Pfad zum Server gefunden")
        if now >= next_request:
            RNS.Transport.request_path(destination_hash)
            next_request = now + 10
        time.sleep(0.05)

    identity = RNS.Identity.recall(destination_hash)
    if identity is None:
        raise ConnectError("Identität des Servers unbekannt")
    destination = RNS.Destination(identity, RNS.Destination.OUT, RNS.Destination.SINGLE, APP_NAME, ASPECT)
    if destination.hash != destination_hash:
        raise ConnectError("der Destination-Hash gehört nicht zu einem rntcp-Server")

    frame_link = FrameLink()
    link = RNS.Link(destination, established_callback=frame_link._attach,
                    closed_callback=frame_link._on_closed)
    # Ohne --timeout gilt die von Reticulum aus der Hop-Anzahl berechnete Frist.
    deadline = time.monotonic() + (timeout or link.establishment_timeout + 5)
    while not frame_link.established.wait(0.1):
        if frame_link.closed.is_set() or time.monotonic() > deadline:
            link.teardown()
            raise ConnectError("Linkaufbau fehlgeschlagen")
    return frame_link
