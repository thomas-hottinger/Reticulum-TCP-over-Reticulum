# SPDX-License-Identifier: MIT
"""Prüft die Reticulum-Schnittstellen, die rntcp/rns_adapter.py benutzt.

Schlägt nach einem Update von 'rns' etwas fehl: doc/Reticulum-Update.md.
"""
import inspect
import unittest

import RNS

from rntcp import rns_adapter


class RnsApiTests(unittest.TestCase):
    def check(self, function, *parameters):
        present = inspect.signature(function).parameters
        for name in parameters:
            self.assertIn(name, present, f"{function.__qualname__}: Parameter {name!r} fehlt")

    def test_signatures(self):
        self.check(RNS.Reticulum.__init__, "configdir", "loglevel", "logdest")
        self.check(RNS.Destination.__init__, "identity", "direction", "type", "app_name")
        self.check(RNS.Link.__init__, "destination", "established_callback", "closed_callback")
        for owner, names in (
            (RNS.Link, "identify get_remote_identity get_channel teardown set_link_closed_callback"),
            (RNS.Channel.Channel, "register_message_type add_message_handler is_ready_to_send send mdu"),
            (RNS.Destination, "set_link_established_callback announce"),
            (RNS.Transport, "has_path request_path"),
            (RNS.Identity, "recall from_file to_file"),
            (RNS.Reticulum, "get_instance"),
        ):
            for name in names.split():
                self.assertTrue(hasattr(owner, name), f"{owner.__name__}.{name} fehlt")

    def test_constants(self):
        for name in ("MessageBase", "logdest", "logcall", "LOG_CALLBACK", "exit"):
            self.assertTrue(hasattr(RNS, name), name)
        self.assertTrue(hasattr(RNS.Channel.CEType, "ME_LINK_NOT_READY"))
        self.assertTrue(hasattr(RNS.Link, "ACTIVE"))
        self.assertLess(rns_adapter.FRAME_MSGTYPE, 0xF000)
        self.assertEqual(rns_adapter.unpackb(rns_adapter.packb([1, "a", True])), [1, "a", True])

    def test_frame_fits_smallest_link(self):
        # Steuernachrichten müssen in einen Rahmen beim Standard-MTU passen.
        self.assertGreaterEqual(RNS.Link.MDU - 6, 384)
