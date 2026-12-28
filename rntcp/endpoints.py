# SPDX-License-Identifier: MIT
"""Lokale Endpunkte: TCP-Socket und stdin/stdout."""

import os
import socket


class SocketEndpoint:
    def __init__(self, sock):
        self.sock = sock

    def read(self, size):
        return self.sock.recv(size)

    def write(self, data):
        self.sock.sendall(data)

    def close_write(self):
        try:
            self.sock.shutdown(socket.SHUT_WR)
        except OSError:
            pass  # Gegenseite ist schon weg

    def abort(self):
        for action in (lambda: self.sock.shutdown(socket.SHUT_RDWR), self.sock.close):
            try:
                action()
            except OSError:
                pass


def binary_stdio():
    if os.name == "nt":
        import msvcrt
        msvcrt.setmode(0, os.O_BINARY)
        msvcrt.setmode(1, os.O_BINARY)


def write_all(fd, data):
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]


class StdioEndpoint:
    """Ein blockiertes read auf stdin lässt sich nicht lösen; der Lese-Thread ist
    ein Daemon und endet mit dem Prozess."""

    def __init__(self, input_fd=0, output_fd=1):
        binary_stdio()
        self.input_fd = input_fd
        self.output_fd = output_fd

    def read(self, size):
        return os.read(self.input_fd, size)

    def write(self, data):
        write_all(self.output_fd, data)

    def close_write(self):
        # Dem Leser von stdout das Ende anzeigen, fd-Nummer belegt lassen.
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, self.output_fd)
        os.close(devnull)

    def abort(self):
        pass
