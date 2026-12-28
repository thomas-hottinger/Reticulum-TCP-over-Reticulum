# SPDX-License-Identifier: MIT
import os
import unittest
import zlib

from rntcp import protocol as p


class ProtocolTests(unittest.TestCase):
    def test_roundtrip(self):
        self.assertEqual(p.decode(p.encode(p.OPEN, 1, "ssh", 65536)), (p.OPEN, [1, "ssh", 65536]))
        for data in (b"x", b"a" * p.MAX_CHUNK, os.urandom(400)):
            self.assertEqual(p.decode(p.encode_data(data)), (p.DATA, data))
        self.assertLess(len(p.encode_data(b"a" * 1000)), 100)

    def test_hostile_input(self):
        bomb = bytes([p.DATA, 1]) + zlib.compress(b"0" * (p.MAX_CHUNK * 100))
        for raw in (b"", bytes([99]), bytes([p.OPEN]), bomb, bytes([p.DATA, 0]),
                    bytes([p.DATA, 7, 1]), p.encode(p.CREDIT, "viel"), p.encode(p.OPEN, 1)):
            with self.assertRaises(p.ProtocolError, msg=raw[:20]):
                p.decode(raw)

    def test_list_is_split(self):
        entries = [(f"n{i}", f"host{i}.example:22") for i in range(100)]
        frames = list(p.list_replies(entries, 400))
        self.assertGreater(len(frames), 1)
        self.assertTrue(all(len(f) <= 400 for f in frames))
        got = [tuple(e) for f in frames for e in p.decode(f)[1][0]]
        self.assertEqual(got, entries)
        self.assertEqual([p.decode(f)[1][1] for f in frames], [False] * (len(frames) - 1) + [True])
