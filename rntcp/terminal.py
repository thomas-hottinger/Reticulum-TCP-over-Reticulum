# SPDX-License-Identifier: MIT
"""Interaktiver Terminal-Modus (Spec 2.3) für POSIX und Windows."""

import os
import shutil
import threading
import time
from contextlib import contextmanager

from .endpoints import binary_stdio, write_all
from .telnet import Telnet

QUIT_KEY = 0x1D  # Ctrl-]


@contextmanager
def raw_mode():
    """Terminal roh schalten und in jedem Fall wiederherstellen."""
    if os.name == "nt":
        with _raw_windows():
            yield
        return
    import termios
    import tty
    saved = termios.tcgetattr(0)
    try:
        tty.setraw(0)
        yield
    finally:
        termios.tcsetattr(0, termios.TCSADRAIN, saved)


@contextmanager
def _raw_windows():
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.windll.kernel32
    kernel.GetStdHandle.restype = wintypes.HANDLE
    kernel.GetConsoleMode.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.SetConsoleMode.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    stdin, stdout = kernel.GetStdHandle(-10), kernel.GetStdHandle(-11)
    in_mode, out_mode = wintypes.DWORD(), wintypes.DWORD()
    kernel.GetConsoleMode(stdin, ctypes.byref(in_mode))
    kernel.GetConsoleMode(stdout, ctypes.byref(out_mode))
    code_pages = kernel.GetConsoleCP(), kernel.GetConsoleOutputCP()
    try:
        # ohne PROCESSED (0x1), LINE (0x2), ECHO (0x4); mit VT-Eingabe (0x200)
        kernel.SetConsoleMode(stdin, (in_mode.value & ~0x7) | 0x200)
        # PROCESSED_OUTPUT (0x1), VT-Ausgabe (0x4)
        kernel.SetConsoleMode(stdout, out_mode.value | 0x5)
        kernel.SetConsoleCP(65001)
        kernel.SetConsoleOutputCP(65001)
        yield
    finally:
        kernel.SetConsoleMode(stdin, in_mode.value)
        kernel.SetConsoleMode(stdout, out_mode.value)
        kernel.SetConsoleCP(code_pages[0])
        kernel.SetConsoleOutputCP(code_pages[1])


def _size():
    size = shutil.get_terminal_size()
    return size.columns, size.lines


class TerminalEndpoint:
    def __init__(self, raw=False, on_quit=lambda: None):
        binary_stdio()
        self.telnet = None if raw else Telnet(os.environ.get("TERM") or "xterm", _size())
        self.on_quit = on_quit
        self._buffer = bytearray()
        self._condition = threading.Condition()
        self._closed = False
        threading.Thread(target=self._keyboard, daemon=True).start()
        if self.telnet:
            threading.Thread(target=self._watch_size, daemon=True).start()

    def _queue(self, data):
        with self._condition:
            self._buffer += data
            self._condition.notify_all()

    def _keyboard(self):
        while not self._closed:
            try:
                data = os.read(0, 1024)
            except OSError:
                break
            if not data:
                break
            quit_at = data.find(QUIT_KEY)
            if quit_at >= 0:
                data = data[:quit_at]
            if data:
                self._queue(self.telnet.encode(data) if self.telnet else data)
            if quit_at >= 0:
                self.on_quit()
                return
            with self._condition:  # Rückstau, wenn die Strecke langsam ist
                while len(self._buffer) > 65536 and not self._closed:
                    self._condition.wait(0.2)

    def _watch_size(self):
        while not self._closed:
            time.sleep(0.5)
            data = self.telnet.resize(_size())
            if data:
                self._queue(data)

    def read(self, size):
        with self._condition:
            while not self._buffer and not self._closed:
                self._condition.wait(0.2)
            data = bytes(self._buffer[:size])
            del self._buffer[:size]
            self._condition.notify_all()
            return data

    def write(self, data):
        if self.telnet:
            data, reply = self.telnet.feed(data)
            if reply:
                self._queue(reply)
        write_all(1, data)

    def close_write(self):
        pass

    def abort(self):
        with self._condition:
            self._closed = True
            self._condition.notify_all()
