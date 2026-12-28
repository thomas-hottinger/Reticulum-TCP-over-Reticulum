# SPDX-License-Identifier: MIT
"""Befehlszeile."""

import argparse
import logging
import signal
import sys
import threading

from . import __version__, addresses
from . import config as cfg


def _parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", help="Konfigurationsdatei")
    common.add_argument("--identity", help="Identitätsdatei")
    common.add_argument("--rnsconfig", help="Reticulum-Konfigurationsverzeichnis")
    common.add_argument("--timeout", type=float, help="Zeitlimit in Sekunden (Client)")
    common.add_argument("-v", "--verbose", action="count", default=0)
    common.add_argument("-q", "--quiet", action="store_true")

    parser = argparse.ArgumentParser(prog="rntcp", description="TCP-Verbindungen durch Reticulum tunneln")
    parser.add_argument("--version", action="version", version=f"rntcp {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, text):
        return commands.add_parser(name, help=text, description=text, parents=[common])

    command("serve", "Server starten")
    command("pipe", "Verbindung auf stdin/stdout").add_argument("target", metavar="SERVER:ZIEL")
    sub = command("listen", "lokalen TCP-Port öffnen")
    sub.add_argument("local", metavar="[BIND:]PORT")
    sub.add_argument("target", metavar="SERVER:ZIEL")
    sub = command("term", "interaktiv im Terminal (mit Telnet)")
    sub.add_argument("target", metavar="SERVER:ZIEL")
    sub.add_argument("--raw", action="store_true", help="ohne Telnet-Verhandlung")
    command("list", "freigegebene Ziele anzeigen").add_argument("server", metavar="SERVER")
    command("id", "eigenen Identitäts-Hash anzeigen")
    return parser


def parse_local(text):
    """'[BIND:]PORT'; ohne BIND nur 127.0.0.1. Port 0 = freien Port wählen."""
    if text.isdigit():
        return "127.0.0.1", addresses.parse_port(text, lowest=0)
    host, port = addresses.split_host_port(text)
    return host, addresses.parse_port(port, lowest=0)


def split_target(text):
    server, sep, target = text.partition(":")
    if not sep or not server or not target:
        raise cfg.ConfigError(f"erwartet SERVER:ZIEL, nicht {text!r}")
    return server, target


def _run(args, stop):
    from . import client, rns_adapter

    directory = cfg.default_dir()
    verbosity = -1 if args.quiet else args.verbose

    def start():
        rns_adapter.start(args.rnsconfig, verbosity)
        # Reticulum setzt eigene Signal-Handler, die ohne Aufräumen beenden.
        signal.signal(signal.SIGINT, stop.handler)
        signal.signal(signal.SIGTERM, stop.handler)
        if hasattr(signal, "SIGHUP"):  # ssh beendet ProxyCommands damit
            signal.signal(signal.SIGHUP, stop.handler)

    if args.command == "serve":
        from .server import Server
        server = Server(args.config or directory / "server.toml",
                        args.identity or directory / "server_identity")
        start()
        server.run(stop.event)
        return client.EXIT_OK

    identity_path = args.identity or directory / "client_identity"
    if args.command == "id":
        identity = rns_adapter.load_or_create_identity(identity_path)
        print(identity.hash.hex(), flush=True)
        return client.EXIT_OK

    servers = cfg.load_client(args.config or directory / "client.toml", required=bool(args.config))
    if args.command == "list":
        server_name, target = args.server, None
    else:
        server_name, target = split_target(args.target)
    destination = cfg.resolve_server(server_name, servers)
    local = parse_local(args.local) if args.command == "listen" else None
    identity = rns_adapter.load_or_create_identity(identity_path)
    start()
    connection = client.Client(identity, destination, args.timeout)

    if args.command == "pipe":
        stop.interrupt = True
        return client.pipe(connection, target)
    if args.command == "term":
        stop.interrupt = True
        return client.terminal(connection, target, args.raw)
    if args.command == "listen":
        return client.listen(connection, target, local[0], local[1], stop.event)
    stop.interrupt = True
    for name, address in connection.list():
        # Text kommt vom Server: keine Steuerzeichen aufs Terminal lassen
        print(_printable(f"{name or '-':20} {address}"))
    sys.stdout.flush()
    return client.EXIT_OK


def _printable(text):
    return "".join(c if c.isprintable() else "?" for c in text)


class _Stop:
    """Signal: Ereignis setzen; bei Einzelbefehlen zusätzlich unterbrechen."""

    def __init__(self):
        self.event = threading.Event()
        self.interrupt = False

    def handler(self, signum, frame):
        self.event.set()
        if self.interrupt:
            raise KeyboardInterrupt


def main(argv=None):
    args = _parser().parse_args(argv)
    level = logging.ERROR if args.quiet else logging.INFO if (args.verbose or args.command in ("serve", "listen")) else logging.WARNING
    logging.basicConfig(stream=sys.stderr, level=level, format="%(asctime)s %(levelname)s %(message)s")
    log = logging.getLogger("rntcp")

    from . import client, rns_adapter

    stop = _Stop()
    try:
        code = _run(args, stop)
    except client.ClientError as e:
        log.error("%s", e)
        code = e.exit_code
    except (cfg.ConfigError, ValueError) as e:
        log.error("%s", e)
        code = client.EXIT_USAGE
    except OSError as e:
        log.error("%s", e)
        code = client.EXIT_ERROR
    except KeyboardInterrupt:
        code = 130
    if rns_adapter.is_running():
        rns_adapter.shutdown(code)
    sys.exit(code)
