# SPDX-License-Identifier: MIT
"""Kleiner Telnet-Client-Teil (RFC 854, 857, 858, 1073, 1091) ohne Ein-/Ausgabe."""

IAC, DONT, DO, WONT, WILL, SB, SE = 255, 254, 253, 252, 251, 250, 240
ECHO, SGA, TTYPE, NAWS = 1, 3, 24, 31
_ACCEPT_REMOTE = {ECHO, SGA}        # Optionen, die der Server einschalten darf
_ACCEPT_LOCAL = {SGA, TTYPE, NAWS}  # Optionen, die wir einschalten
_MAX_SUB = 512


class Telnet:
    def __init__(self, terminal_type="xterm", size=(80, 24)):
        self.active = False  # erst, wenn die Gegenseite IAC sendet
        self.terminal_type = terminal_type
        self.size = size
        self._state = "data"
        self._command = 0
        self._sub = bytearray()
        self._local = set()
        self._remote = set()

    def feed(self, data):
        """Daten der Gegenseite -> (für das Terminal, Antworten an die Gegenseite)."""
        out, reply = bytearray(), bytearray()
        for byte in data:
            if self._state == "data":
                if byte == IAC:
                    self._state = "iac"
                elif not (byte == 0 and self.active and out[-1:] == b"\r"):
                    out.append(byte)
            elif self._state == "iac":
                self._state = "data"
                if byte == IAC:
                    out.append(IAC)
                elif byte in (DO, DONT, WILL, WONT):
                    self.active = True
                    self._command, self._state = byte, "option"
                elif byte == SB:
                    self.active = True
                    self._sub.clear()
                    self._state = "sub"
                else:
                    self.active = True  # NOP, GA usw.
            elif self._state == "option":
                self._negotiate(self._command, byte, reply)
                self._state = "data"
            elif self._state == "sub":
                if byte == IAC:
                    self._state = "sub-iac"
                elif len(self._sub) < _MAX_SUB:
                    self._sub.append(byte)
            elif self._state == "sub-iac":
                if byte == IAC:
                    if len(self._sub) < _MAX_SUB:
                        self._sub.append(IAC)
                    self._state = "sub"
                else:
                    if byte == SE:
                        self._subnegotiate(reply)
                    self._state = "data"
        return bytes(out), bytes(reply)

    def _negotiate(self, command, option, reply):
        # Nur bei Zustandswechsel antworten, sonst drohen Endlosschleifen.
        if command == DO:
            if option in _ACCEPT_LOCAL:
                if option not in self._local:
                    self._local.add(option)
                    reply += bytes([IAC, WILL, option])
                    if option == NAWS:
                        reply += self._naws()
            else:
                reply += bytes([IAC, WONT, option])
        elif command == DONT:
            if option in self._local:
                self._local.discard(option)
                reply += bytes([IAC, WONT, option])
        elif command == WILL:
            if option in _ACCEPT_REMOTE:
                if option not in self._remote:
                    self._remote.add(option)
                    reply += bytes([IAC, DO, option])
            else:
                reply += bytes([IAC, DONT, option])
        elif command == WONT:
            if option in self._remote:
                self._remote.discard(option)
                reply += bytes([IAC, DONT, option])

    def _subnegotiate(self, reply):
        if bytes(self._sub) == bytes([TTYPE, 1]) and TTYPE in self._local:  # SEND
            name = self.terminal_type.encode("ascii", "replace")[:40]
            reply += bytes([IAC, SB, TTYPE, 0]) + name + bytes([IAC, SE])

    def _naws(self):
        width, height = self.size
        body = width.to_bytes(2, "big") + height.to_bytes(2, "big")
        return bytes([IAC, SB, NAWS]) + body.replace(b"\xff", b"\xff\xff") + bytes([IAC, SE])

    def resize(self, size):
        """Neue Fenstergrösse; gibt die zu sendenden Bytes zurück."""
        if size == self.size:
            return b""
        self.size = size
        return self._naws() if NAWS in self._local else b""

    def encode(self, data):
        """Tastatureingaben für die Leitung aufbereiten."""
        if not self.active:
            return data
        return data.replace(b"\xff", b"\xff\xff").replace(b"\r", b"\r\0")
