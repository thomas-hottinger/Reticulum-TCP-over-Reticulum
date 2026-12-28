# SPDX-License-Identifier: MIT
import unittest

from rntcp import addresses, config as cfg
from rntcp.cli import parse_local, split_target

A, B, C = "a" * 32, "b" * 32, "c" * 32


def server(targets, **top):
    return cfg.parse_server({**top, "target": targets})


class AddressTests(unittest.TestCase):
    def test_normalisation(self):
        self.assertEqual(addresses.parse_address("EXAMPLE.ORG.:3022"), ("example.org", 3022))
        self.assertEqual(addresses.parse_address("[2001:DB8:0::1]:22"), ("2001:db8::1", 22))
        self.assertEqual(addresses.parse_address("[::ffff:192.168.1.1]:80"), ("192.168.1.1", 80))

    def test_invalid(self):
        for text in ("host", "host:0", "host:65536", "2001:db8::1:22", "[host]:1", "a b:1", ":22", "h:²"):
            with self.assertRaises(ValueError, msg=text):
                addresses.parse_address(text)
        for text in ("192.168.1.7/24:22", "h:30-20"):
            with self.assertRaises(ValueError, msg=text):
                addresses.parse_rule(text)


class AccessTests(unittest.TestCase):
    def outcome(self, config, request, identity):
        try:
            return config.authorize(request, identity)
        except cfg.AccessError as e:
            return e.code

    def test_server_and_target_must_both_allow(self):
        target = [{"address": "h:1", "clients": [A, C]}]
        opened = server(target, access="all")
        self.assertEqual(self.outcome(opened, "h:1", A), ("h", 1))
        self.assertEqual(self.outcome(opened, "h:1", B), cfg.DENIED)
        listed = server(target, clients=[A, B])
        self.assertEqual(self.outcome(listed, "h:1", A), ("h", 1))   # in beiden
        self.assertEqual(self.outcome(listed, "h:1", B), cfg.DENIED)  # nur Server
        self.assertEqual(self.outcome(listed, "h:1", C), cfg.DENIED)  # nur Ziel
        plain = server([{"address": "h:1"}], clients=[B])
        self.assertEqual(self.outcome(plain, "h:1", B), ("h", 1))
        self.assertEqual(self.outcome(plain, "h:1", A), cfg.DENIED)
        both_open = server([{"address": "h:1"}], access="all")
        self.assertEqual(self.outcome(both_open, "h:1", None), ("h", 1))

    def test_unknown_target_is_hidden_from_strangers(self):
        config = server([{"address": "h:1"}], clients=[A])
        self.assertEqual(self.outcome(config, "x:1", A), cfg.UNKNOWN_TARGET)
        self.assertEqual(self.outcome(config, "x:1", B), cfg.DENIED)
        self.assertEqual(self.outcome(config, "x:1", None), cfg.NOT_IDENTIFIED)

    def test_names_and_ranges(self):
        config = server([
            {"name": "ssh", "address": "localhost:22"},
            {"address": "10.0.0.0/8:1-1000", "clients": [A]},
            {"address": "10.1.0.0/16:22"},
            {"address": "[2001:db8::/64]:22"},
            {"address": "web:8000-8100"},
        ], access="all")
        self.assertEqual(self.outcome(config, "ssh", None), ("localhost", 22))
        self.assertEqual(self.outcome(config, "LOCALHOST:22", None), ("localhost", 22))
        self.assertEqual(self.outcome(config, "10.1.2.3:22", B), ("10.1.2.3", 22))  # engster Bereich
        self.assertEqual(self.outcome(config, "10.2.2.3:22", B), cfg.DENIED)
        self.assertEqual(self.outcome(config, "[2001:db8::5]:22", None), ("2001:db8::5", 22))
        self.assertEqual(self.outcome(config, "web:8050", None), ("web", 8050))
        for request in ("10.1.2.3:2000", "127.1:22", "host.example:22", "SSH"):
            self.assertEqual(self.outcome(config, request, None), cfg.UNKNOWN_TARGET, request)

    def test_single_target_beats_range(self):
        config = server([{"address": "10.0.0.0/8:22"},
                         {"address": "10.0.0.1:22", "clients": [A]}], access="all")
        self.assertEqual(self.outcome(config, "10.0.0.1:22", B), cfg.DENIED)

    def test_list_shows_only_usable_entries(self):
        config = server([{"name": "x", "address": "h:1"}, {"address": "h:2", "clients": [A]}],
                        clients=[A, B])
        self.assertEqual(config.visible(B), [("x", "h:1")])
        self.assertEqual(len(config.visible(A)), 2)
        with self.assertRaises(cfg.AccessError):
            config.visible(C)


class ConfigTests(unittest.TestCase):
    def test_rejected(self):
        bad = [
            {"access": "open"},
            {"clients": ["abc"]},
            {"target": [{"address": "h:1", "client": [A]}]},  # Tippfehler
            {"target": [{"address": "h:1", "access": "all"}]},
            {"target": [{"name": "n", "address": "h:1-2"}]},
            {"target": [{"name": "a:b", "address": "h:1"}]},
            {"target": [{"address": "h:1"}, {"address": "H:1"}]},
            {"max_connections": 0},
        ]
        for data in bad:
            with self.assertRaises(cfg.ConfigError, msg=data):
                cfg.parse_server(data)

    def test_warnings(self):
        config = server([{"address": "127.0.0.0/8:22", "clients": [B]}], clients=[A])
        text = " ".join(config.warnings)
        self.assertIn("wirkungslos", text)
        self.assertIn("Loopback", text)

    def test_cli_parsing(self):
        self.assertEqual(parse_local("2222"), ("127.0.0.1", 2222))
        self.assertEqual(parse_local("[::1]:2222"), ("::1", 2222))
        self.assertEqual(split_target("heim:[::1]:22"), ("heim", "[::1]:22"))
        self.assertEqual(cfg.resolve_server(A, {}), bytes.fromhex(A))
        with self.assertRaises(cfg.ConfigError):
            cfg.resolve_server("nix", {})
