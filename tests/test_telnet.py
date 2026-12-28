# SPDX-License-Identifier: MIT
import unittest

from rntcp.telnet import DO, ECHO, IAC, NAWS, SB, SE, TTYPE, WILL, WONT, Telnet


class TelnetTests(unittest.TestCase):
    def test_plain_data_stays_untouched(self):
        t = Telnet()
        self.assertEqual(t.feed(b"SSH-2.0\r\n\0"), (b"SSH-2.0\r\n\0", b""))
        self.assertEqual(t.encode(b"a\r\xff"), b"a\r\xff")

    def test_negotiation_split_over_packets(self):
        t = Telnet("vt100", (80, 24))
        wire = bytes([IAC, WILL, ECHO, IAC, DO, TTYPE, IAC, DO, NAWS, IAC, DO, 99, IAC, SB, TTYPE, 1, IAC, SE])
        out, reply = b"", b""
        for byte in b"a" + wire + b"b":
            o, r = t.feed(bytes([byte]))
            out, reply = out + o, reply + r
        self.assertEqual(out, b"ab")
        self.assertIn(bytes([IAC, SB, TTYPE, 0]) + b"vt100" + bytes([IAC, SE]), reply)
        self.assertIn(bytes([IAC, SB, NAWS, 0, 80, 0, 24, IAC, SE]), reply)
        self.assertIn(bytes([IAC, WONT, 99]), reply)
        self.assertEqual(t.feed(bytes([IAC, WILL, ECHO]))[1], b"")  # keine Schleife
        self.assertEqual(t.encode(b"\r\xff"), b"\r\0\xff\xff")
        self.assertTrue(t.resize((100, 40)))
        self.assertFalse(t.resize((100, 40)))
