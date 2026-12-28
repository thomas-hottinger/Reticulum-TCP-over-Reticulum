# SPDX-License-Identifier: MIT
"""Adressen und Bereiche: parsen und normalisieren. Keine Namensauflösung."""

import ipaddress
import re
from dataclasses import dataclass

_HOSTNAME = re.compile(r"^[a-z0-9_]([a-z0-9_.-]*[a-z0-9_])?$")


def normalize_host(host):
    """Hostname in Kleinschreibung, IP-Adressen in Kurzform."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        name = host.lower().rstrip(".")
        if len(name) > 253 or not _HOSTNAME.match(name):
            raise ValueError(f"ungültiger Hostname: {host!r}")
        return name
    mapped = getattr(ip, "ipv4_mapped", None)
    return str(mapped or ip)


def split_host_port(text):
    """'host:port' oder '[v6]:port' trennen. Gibt (host, porttext) zurück."""
    if text.startswith("["):
        host, sep, port = text[1:].partition("]:")
        if not sep or ":" not in host:
            raise ValueError(f"ungültige Adresse: {text!r}")
    else:
        host, sep, port = text.rpartition(":")
        if not sep or not host or ":" in host:
            raise ValueError(f"erwartet host:port bzw. [IPv6]:port: {text!r}")
    return host, port


def parse_port(text, lowest=1):
    if not (text.isascii() and text.isdigit()) or not lowest <= int(text) <= 65535:
        raise ValueError(f"ungültiger Port: {text!r}")
    return int(text)


def format_address(host, port):
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def parse_address(text):
    """Eine einzelne Adresse als (host, port)."""
    host, port = split_host_port(text)
    return normalize_host(host), parse_port(port)


@dataclass(frozen=True)
class AddressRule:
    """Ein Eintrag der Server-Konfiguration: Einzeladresse oder Bereich."""

    host: str        # Hostname oder IP; leer, wenn 'network' gesetzt ist
    network: object  # ipaddress-Netz oder None
    low: int
    high: int

    @property
    def is_range(self):
        return self.network is not None or self.low != self.high

    def matches(self, host, port):
        """host muss bereits normalisiert sein."""
        if not self.low <= port <= self.high:
            return False
        if self.network is None:
            return host == self.host
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            return False  # Hostnamen werden nie für Netze aufgelöst
        return ip.version == self.network.version and ip in self.network

    def narrowness(self):
        """Sortierschlüssel: kleiner = enger."""
        if self.network is not None:
            prefix = self.network.prefixlen
        else:
            try:
                prefix = ipaddress.ip_address(self.host).max_prefixlen
            except ValueError:
                prefix = 128
        return (-prefix, self.high - self.low)

    def covers_loopback(self):
        if self.network is None:
            if self.host == "localhost":
                return True
            try:
                ip = ipaddress.ip_address(self.host)
            except ValueError:
                return False
            return ip.is_loopback or ip.is_unspecified
        local = ("127.0.0.0/8", "0.0.0.0/32") if self.network.version == 4 else ("::1/128", "::/128")
        return any(self.network.overlaps(ipaddress.ip_network(n)) for n in local)


def parse_rule(text):
    """'host:port', 'host:von-bis', 'netz/präfix:port' oder '[v6netz/präfix]:port'."""
    host, ports = split_host_port(text)
    low, dash, high = ports.partition("-")
    low = parse_port(low)
    high = parse_port(high) if dash else low
    if high < low:
        raise ValueError(f"Portbereich verkehrt herum: {text!r}")
    if "/" in host:
        # strict=True: '192.168.1.7/24' ist vermutlich ein Tippfehler
        return AddressRule("", ipaddress.ip_network(host, strict=True), low, high)
    return AddressRule(normalize_host(host), None, low, high)
