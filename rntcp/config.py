# SPDX-License-Identifier: MIT
"""Konfiguration (TOML) und Zugriffsregeln (Spec Abschnitt 5 und 6)."""

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import addresses

HASH = re.compile(r"^[0-9a-f]{32}$")

DENIED = "DENIED"
NOT_IDENTIFIED = "NOT_IDENTIFIED"
UNKNOWN_TARGET = "UNKNOWN_TARGET"


class ConfigError(Exception):
    pass


class AccessError(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def default_dir():
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or Path.home()) / "rntcp"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "rntcp"


@dataclass(frozen=True)
class Target:
    text: str                  # Adresse wie konfiguriert
    rule: addresses.AddressRule
    name: str = ""
    clients: frozenset = None  # None = keine eigene Liste


@dataclass(frozen=True)
class ServerConfig:
    access: str = "list"
    clients: frozenset = frozenset()
    targets: tuple = ()
    announce_interval: int = 21600
    max_connections: int = 32
    max_connections_per_client: int = 8
    connect_timeout: int = 10
    warnings: tuple = field(default=())

    def find(self, request):
        """Der für eine Anfrage massgebende Eintrag (Spec 5.3) und die Zieladresse."""
        for target in self.targets:
            if target.name and target.name == request:
                return target, (target.rule.host, target.rule.low)
        try:
            host, port = addresses.parse_address(request)
        except ValueError:
            return None, None
        best = None
        for index, target in enumerate(self.targets):
            if target.rule.matches(host, port):
                key = (target.rule.is_range, target.rule.narrowness(), index)
                if best is None or key < best[0]:
                    best = (key, target)
        if best is None:
            return None, None
        return best[1], (host, port)

    def _server_allows(self, identity):
        return self.access == "all" or identity in self.clients

    def authorize(self, request, identity):
        """Gibt (host, port) zurück oder wirft AccessError. identity: Hex-Hash oder None."""
        if identity is None and self.access == "list":
            raise AccessError(NOT_IDENTIFIED)
        target, address = self.find(request)
        if target is None:
            raise AccessError(UNKNOWN_TARGET if self._server_allows(identity) else DENIED)
        if identity is None and target.clients is not None:
            raise AccessError(NOT_IDENTIFIED)
        if not self._server_allows(identity):
            raise AccessError(DENIED)
        if target.clients is not None and identity not in target.clients:
            raise AccessError(DENIED)
        return address

    def visible(self, identity):
        """(name, adresse) aller Einträge, die dieser Client nutzen darf."""
        if identity is None and self.access == "list":
            raise AccessError(NOT_IDENTIFIED)
        if not self._server_allows(identity):
            raise AccessError(DENIED)
        return [(t.name, t.text) for t in self.targets
                if t.clients is None or identity in t.clients]


def _check_keys(table, allowed, where):
    unknown = sorted(set(table) - set(allowed))
    if unknown:
        # Streng, damit z. B. 'client' statt 'clients' ein Ziel nicht offen lässt.
        raise ConfigError(f"unbekannte Einträge in {where}: {', '.join(unknown)}")


def _hashes(value, where):
    if not isinstance(value, list):
        raise ConfigError(f"{where}: 'clients' muss eine Liste sein")
    result = set()
    for item in value:
        text = item.lower() if isinstance(item, str) else ""
        if not HASH.match(text):
            raise ConfigError(f"{where}: kein Identitäts-Hash (32 Hex-Zeichen): {item!r}")
        result.add(text)
    return frozenset(result)


def _integer(table, key, default, lowest):
    value = table.get(key, default)
    if type(value) is not int or value < lowest:
        raise ConfigError(f"'{key}' muss eine ganze Zahl ab {lowest} sein")
    return value


def _read_toml(path):
    try:
        # utf-8-sig: der Windows-Editor schreibt gern ein BOM
        return tomllib.loads(Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise ConfigError(f"Datei fehlt: {path}")
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"{path}: {e}")


def parse_server(data):
    _check_keys(data, ("access", "clients", "target", "announce_interval", "max_connections",
                       "max_connections_per_client", "connect_timeout"), "server.toml")
    access = data.get("access", "list")
    if access not in ("list", "all"):
        raise ConfigError("'access' muss \"list\" oder \"all\" sein")
    clients = _hashes(data.get("clients", []), "server.toml")

    tables = data.get("target", [])
    if not isinstance(tables, list) or not all(isinstance(t, dict) for t in tables):
        raise ConfigError("Ziele werden als [[target]] angegeben")
    targets, names, singles = [], set(), set()
    for number, table in enumerate(tables, 1):
        where = f"[[target]] Nr. {number}"
        _check_keys(table, ("name", "address", "clients"), where)
        text = table.get("address")
        if not isinstance(text, str):
            raise ConfigError(f"{where}: 'address' fehlt")
        try:
            rule = addresses.parse_rule(text)
        except ValueError as e:
            raise ConfigError(f"{where}: {e}")
        name = table.get("name", "")
        if not isinstance(name, str) or ":" in name or len(name.encode()) > 64:
            raise ConfigError(f"{where}: 'name' höchstens 64 Bytes und ohne Doppelpunkt")
        if name and rule.is_range:
            raise ConfigError(f"{where}: Bereiche dürfen keinen Namen haben")
        if name in names:
            raise ConfigError(f"{where}: Name doppelt: {name}")
        if not rule.is_range:
            if (rule.host, rule.low) in singles:
                raise ConfigError(f"{where}: Adresse doppelt: {text}")
            singles.add((rule.host, rule.low))
        if name:
            names.add(name)
        if len(text) > 128:
            raise ConfigError(f"{where}: Adresse zu lang")
        own = _hashes(table["clients"], where) if "clients" in table else None
        targets.append(Target(text=text, rule=rule, name=name, clients=own))

    warnings = []
    if access == "list" and not clients:
        warnings.append("access = \"list\", aber 'clients' ist leer: niemand kommt durch")
    for t in targets:
        if access == "list" and t.clients is not None and t.clients - clients:
            warnings.append(f"{t.text}: IDs stehen nicht in der Server-Liste und sind wirkungslos: "
                            + ", ".join(sorted(t.clients - clients)))
        if access == "all" and t.clients is None and t.rule.covers_loopback():
            warnings.append(f"{t.text}: lokales Ziel ist für jeden offen")
        if t.rule.is_range and t.rule.covers_loopback():
            warnings.append(f"{t.text}: Bereich schliesst Loopback ein und kann die Liste "
                            "eines Einzelziels umgehen (z. B. localhost gegenüber 127.0.0.1)")
    if access == "all":
        warnings.append("access = \"all\": jeder mit dem Destination-Hash erreicht alle Ziele ohne eigene Liste")

    return ServerConfig(
        access=access, clients=clients, targets=tuple(targets),
        announce_interval=_integer(data, "announce_interval", 21600, 0),
        max_connections=_integer(data, "max_connections", 32, 1),
        max_connections_per_client=_integer(data, "max_connections_per_client", 8, 1),
        connect_timeout=_integer(data, "connect_timeout", 10, 1),
        warnings=tuple(warnings))


def load_server(path):
    return parse_server(_read_toml(path))


def load_client(path, required=False):
    """Kurznamen der Server. Die Datei ist freiwillig."""
    if not required and not Path(path).exists():
        return {}
    data = _read_toml(path)
    _check_keys(data, ("servers",), "client.toml")
    servers = data.get("servers", {})
    if not isinstance(servers, dict):
        raise ConfigError("[servers] erwartet: name = \"hash\"")
    for name, value in servers.items():
        if ":" in name or not isinstance(value, str) or not HASH.match(value.lower()):
            raise ConfigError(f"client.toml: ungültiger Server-Eintrag {name!r}")
    return {name: value.lower() for name, value in servers.items()}


def resolve_server(spec, servers):
    if spec in servers:
        return bytes.fromhex(servers[spec])
    if HASH.match(spec.lower()):
        return bytes.fromhex(spec)
    raise ConfigError(f"unbekannter Server: {spec!r} (weder Kurzname noch Destination-Hash)")
