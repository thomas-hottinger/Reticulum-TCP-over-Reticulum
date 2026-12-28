# SPDX-License-Identifier: MIT
"""Echte rntcp-Prozesse über zwei eigene Reticulum-Instanzen auf localhost.

Zwischen beiden liegt ein Proxy, der die Strecke drosseln oder kappen kann.
Berührt weder die Reticulum-Konfiguration des Benutzers noch sein Netz.
"""
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Proxy:
    def __init__(self, target_port):
        self.target_port = target_port
        self.rate = None  # Bytes pro Sekunde
        self.sockets = []
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        self.cut_off = False
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            client, _ = self.server.accept()
            if self.cut_off:
                client.close()
                continue
            try:
                upstream = socket.create_connection(("127.0.0.1", self.target_port))
            except OSError:
                client.close()
                continue
            self.sockets += [client, upstream]
            for a, b in ((client, upstream), (upstream, client)):
                threading.Thread(target=self._pump, args=(a, b), daemon=True).start()

    def _pump(self, source, sink):
        try:
            while data := source.recv(256 if self.rate else 65536):
                if self.rate:
                    time.sleep(len(data) / self.rate)
                sink.sendall(data)
        except OSError:
            pass


class Echo:
    def __init__(self, family=socket.AF_INET, host="127.0.0.1"):
        self.server = socket.create_server((host, 0), family=family)
        self.port = self.server.getsockname()[1]
        self.open = 0
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            sock, _ = self.server.accept()
            self.open += 1
            threading.Thread(target=self._echo, args=(sock,), daemon=True).start()

    def _echo(self, sock):
        try:
            while data := sock.recv(65536):
                sock.sendall(data)
        except OSError:
            pass
        sock.close()
        self.open -= 1


def rns_config(directory, interface):
    directory.mkdir()
    (directory / "config").write_text(
        "[reticulum]\n  enable_transport = No\n  share_instance = No\n"
        "[logging]\n  loglevel = 1\n[interfaces]\n  [[test]]\n    enabled = yes\n" + interface)


@unittest.skipIf(os.name == "nt" and not os.environ.get("RNTCP_WINDOWS_INTEGRATION"),
                 "unter Windows mit RNTCP_WINDOWS_INTEGRATION=1 einschalten")
class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.temp.name)
        port = free_port()
        cls.proxy = Proxy(port)
        rns_config(cls.dir / "rns-server",
                   f"    type = TCPServerInterface\n    listen_ip = 127.0.0.1\n    listen_port = {port}\n")
        rns_config(cls.dir / "rns-client",
                   f"    type = TCPClientInterface\n    target_host = 127.0.0.1\n    target_port = {cls.proxy.port}\n")
        cls.echo = Echo()
        cls.echo6 = Echo(socket.AF_INET6, "::1") if socket.has_ipv6 else None
        cls.client_id = cls.rntcp_output("id", "--identity", cls.dir / "me")
        cls.stranger_id = cls.rntcp_output("id", "--identity", cls.dir / "stranger")
        cls.write_config()
        cls.log = open(cls.dir / "server.log", "w+")
        cls.server = cls.spawn("serve", "--config", cls.dir / "server.toml", "--identity",
                               cls.dir / "server_id", "--rnsconfig", cls.dir / "rns-server",
                               stderr=cls.log)
        deadline = time.monotonic() + 30
        while "Destination-Hash: " not in cls.server_log():
            assert time.monotonic() < deadline and cls.server.poll() is None, cls.server_log()
            time.sleep(0.1)
        cls.hash = cls.server_log().split("Destination-Hash: ")[1].split()[0]

    @classmethod
    def tearDownClass(cls):
        cls.server.terminate()
        cls.server.wait(10)
        cls.log.close()
        cls.temp.cleanup()

    @classmethod
    def write_config(cls, extra=""):
        six = f'[[target]]\nname = "six"\naddress = "[::1]:{cls.echo6.port}"\n' if cls.echo6 else ""
        (cls.dir / "server.toml").write_text(
            f'clients = ["{cls.client_id}"]\n'
            f'[[target]]\nname = "echo"\naddress = "127.0.0.1:{cls.echo.port}"\n'
            f'[[target]]\nname = "byname"\naddress = "localhost:{cls.echo.port}"\n'
            f'[[target]]\nname = "closed"\naddress = "127.0.0.1:{free_port()}"\n' + six + extra)

    @classmethod
    def server_log(cls):
        return (cls.dir / "server.log").read_text()

    @classmethod
    def spawn(cls, *args, **kwargs):
        options = {"stdin": subprocess.PIPE, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
        options.update(kwargs)
        return subprocess.Popen([sys.executable, "-m", "rntcp", *map(str, args)], cwd=ROOT, **options)

    @classmethod
    def rntcp_output(cls, *args):
        return subprocess.run([sys.executable, "-m", "rntcp", *map(str, args)], cwd=ROOT, check=True,
                              capture_output=True, text=True, timeout=30).stdout.strip()

    def client(self, command, *args, identity="me", **kwargs):
        return self.spawn(command, *args, "--identity", self.dir / identity,
                          "--rnsconfig", self.dir / "rns-client", **kwargs)

    def pipe(self, target, data=b"", identity="me", timeout=60):
        process = self.client("pipe", f"{self.hash}:{target}", identity=identity)
        out, err = process.communicate(data, timeout=timeout)
        return process.returncode, out, err.decode()

    def test_1_echo_and_addresses(self):
        data = os.urandom(20_000)
        targets = ["echo", f"127.0.0.1:{self.echo.port}", "byname"] + (["six"] if self.echo6 else [])
        for target in targets:
            code, out, err = self.pipe(target, data)
            self.assertEqual((code, out), (0, data), f"{target}: {err}")

    def test_2_large_transfer(self):
        data = os.urandom(int(os.environ.get("RNTCP_TEST_BYTES", 1_000_000)))
        started = time.monotonic()
        code, out, err = self.pipe("echo", data, timeout=600)
        print(f"\n{len(data)} Bytes hin und zurück: {time.monotonic() - started:.1f} s", file=sys.stderr)
        self.assertEqual(code, 0, err)
        self.assertTrue(out == data, f"{len(out)} von {len(data)} Bytes oder verfälscht")

    def test_3_refusals(self):
        code, out, err = self.pipe("echo", identity="stranger")
        self.assertEqual(code, 4, err)
        self.assertEqual(self.pipe("nichts:1")[0], 5)
        self.assertEqual(self.pipe("closed")[0], 5)

    def test_4_listen_and_list(self):
        process = self.client("listen", "0", f"{self.hash}:echo")
        try:
            line = process.stderr.readline().decode()
            while "Port" not in line:
                self.assertIsNone(process.poll(), line)
                line = process.stderr.readline().decode()
            port = int(line.split()[-1])
            socks = [socket.create_connection(("127.0.0.1", port), timeout=30) for _ in range(3)]
            for number, sock in enumerate(socks):
                sock.sendall(b"ping %d" % number)
                self.assertEqual(sock.recv(100), b"ping %d" % number)
            for sock in socks:
                sock.close()
        finally:
            process.terminate()
            process.communicate(timeout=20)
        listing = self.client("list", self.hash)
        out, err = listing.communicate(timeout=30)
        self.assertEqual(listing.returncode, 0, err)
        self.assertIn(b"echo", out)

    def test_5_reload(self):
        later = f"later:{self.echo.port}"
        self.assertIn("UNKNOWN_TARGET", self.pipe(later)[2])
        self.write_config(f'[[target]]\naddress = "later:{self.echo.port}"\n')
        time.sleep(3)
        self.assertIn("Konfiguration neu geladen", self.server_log())
        # jetzt bekannt (Name löst nicht auf, daher CONNECT_FAILED)
        self.assertIn("CONNECT_FAILED", self.pipe(later)[2])
        running = self.client("pipe", f"{self.hash}:echo")
        running.stdin.write(b"x")
        running.stdin.flush()
        self.assertEqual(running.stdout.read(1), b"x")
        client, self.__class__.client_id = self.client_id, self.stranger_id
        try:
            self.write_config()  # Zugang entzogen: laufende Verbindung muss enden
            running.wait(20)
            self.assertNotEqual(running.returncode, 0)
        finally:
            self.__class__.client_id = client
            running.kill()
            running.communicate()
            self.write_config()
            time.sleep(3)

    def test_6_slow_link(self):
        self.proxy.rate = 600  # Grössenordnung LoRa (rund 5 kbit/s)
        try:
            process = self.client("pipe", f"{self.hash}:echo", "--timeout", "120")
            for word in (b"ls\n", b"pwd\n"):
                process.stdin.write(word)
                process.stdin.flush()
                self.assertEqual(process.stdout.read(len(word)), word)
            process.communicate(timeout=120)
            self.assertEqual(process.returncode, 0)
        finally:
            self.proxy.rate = None

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "nur POSIX")
    def test_7_hangup_frees_server(self):
        process = self.client("pipe", f"{self.hash}:echo")
        process.stdin.write(b"x")
        process.stdin.flush()
        self.assertEqual(process.stdout.read(1), b"x")
        process.send_signal(signal.SIGHUP)
        process.communicate(timeout=20)
        deadline = time.monotonic() + 10
        while self.echo.open and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertEqual(self.echo.open, 0)


if __name__ == "__main__":
    unittest.main()
