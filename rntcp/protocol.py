# SPDX-License-Identifier: MIT
"""Protokoll Version 1 (Spec Abschnitt 4): 1 Byte Typ, danach der Inhalt."""

import zlib

from .rns_adapter import packb, unpackb

VERSION = 1

OPEN, OPEN_OK, LIST, LIST_REPLY, ERROR, DATA, EOF, CREDIT, CLOSE, CLOSE_ACK = range(1, 11)

MAX_CHUNK = 16 * 1024
DATA_OVERHEAD = 2               # Typ und Flags
DEFAULT_WINDOW = 64 * 1024
MIN_WINDOW, MAX_WINDOW = 1024, 16 * 1024 * 1024
MAX_TARGET = 256                # Bytes der Zielangabe in OPEN

# Felder je Steuernachricht
_FIELDS = {
    OPEN: (int, str, int),      # Version, Ziel, Fenster
    OPEN_OK: (int, int),        # Version, Fenster
    LIST: (int,),               # Version
    LIST_REPLY: (list, bool),   # [[Name, Adresse], ...], letzte Nachricht?
    ERROR: (str, str),          # Code, Text
    EOF: (),
    CREDIT: (int,),             # verarbeitete Bytes
    CLOSE: (str,),              # "eof", "quit" oder "abort"
    CLOSE_ACK: (),
}


class ProtocolError(Exception):
    pass


def encode(kind, *fields):
    return bytes([kind]) + packb(list(fields))


def encode_data(chunk):
    """Ein Datenblock (höchstens MAX_CHUNK); komprimiert nur, wenn es sich lohnt."""
    if len(chunk) > 32:
        packed = zlib.compress(chunk)
        if len(packed) < len(chunk):
            return bytes([DATA, 1]) + packed
    return bytes([DATA, 0]) + chunk


def decode(raw):
    """Gibt (Typ, Felder) zurück; bei DATA sind die Felder die entpackten Bytes."""
    try:
        kind = raw[0]
        if kind == DATA:
            flags, body = raw[1], raw[2:]
            if flags == 0:
                data = body
            elif flags == 1:
                unpacker = zlib.decompressobj()
                data = unpacker.decompress(body, MAX_CHUNK)
                if not unpacker.eof:
                    raise ProtocolError("Datenblock zu gross oder unvollständig")
            else:
                raise ProtocolError("unbekannte Flags")
            if not data or len(data) > MAX_CHUNK:
                raise ProtocolError("ungültige Blockgrösse")
            return DATA, data
        types = _FIELDS[kind]
        fields = unpackb(raw[1:])
        if not isinstance(fields, list) or len(fields) < len(types):
            raise ProtocolError("Felder fehlen")
        fields = fields[:len(types)]
        if any(type(value) is not expected for value, expected in zip(fields, types)):
            raise ProtocolError("falscher Feldtyp")
        return kind, fields
    except ProtocolError:
        raise
    except Exception as e:  # Eingaben der Gegenseite dürfen nie durchschlagen
        raise ProtocolError(f"unlesbarer Rahmen: {e}")


def valid_window(value):
    return MIN_WINDOW <= value <= MAX_WINDOW


def list_replies(entries, max_frame):
    """Einträge auf so viele Nachrichten verteilen, wie nötig."""
    batch = []
    for entry in entries:
        entry = list(entry)
        if batch and len(encode(LIST_REPLY, batch + [entry], False)) > max_frame:
            yield encode(LIST_REPLY, batch, False)
            batch = []
        batch.append(entry)
    yield encode(LIST_REPLY, batch, True)


def error(code, text=""):
    return encode(ERROR, code, text[:120])
