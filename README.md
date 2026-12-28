# rntcp – TCP über Reticulum

rntcp tunnelt TCP-Verbindungen, etwa SSH oder Telnet, durch ein
[Reticulum](https://reticulum.network)-Netz. Der Server öffnet nur Ziele, die
bei ihm hinterlegt sind.

```
Programm ──TCP/Pipe──> rntcp ══Reticulum-Link══> rntcp serve ──TCP──> Ziel
```

> **Lizenzhinweis:** rntcp steht unter der MIT-Lizenz. Es braucht Reticulum, das
> unter der **Reticulum License** steht. Diese verbietet den Einsatz in Systemen,
> die Menschen gezielt Schaden zufügen können, und die Verwendung für
> KI-Trainingsdatensätze. Siehe [NOTICE.md](NOTICE.md).

**Status:** Version 0.1.0, frühe Fassung. Getestet unter Linux (Debian 13,
Python 3.13, rns 1.6.2) auf localhost. **Noch nicht getestet:** Windows 11,
Termux und echte Funkstrecken.

## Schnellstart

Zwei Rechner sind beteiligt:

- **Server:** dort sind die Ziele erreichbar, zum Beispiel der SSH-Dienst.
- **Client:** von dort aus willst du dich verbinden.

Auf beiden muss Reticulum so eingerichtet sein, dass sie sich erreichen
(`~/.reticulum/config`).

### 1. rntcp installieren — auf Server **und** Client

Voraussetzung: Python 3.11 oder neuer, `git` und `pipx`.

Linux (Debian, Ubuntu):

```sh
sudo apt install git pipx
pipx ensurepath                 # danach ein neues Terminal öffnen
git clone https://git.t71.ch/tom/TCP-Over-Reticulum.git rntcp
cd rntcp
pipx install .
rntcp --version
```

Windows 11 (PowerShell, ungetestet; Python und Git vorher installieren):

```powershell
py -m pip install --user pipx
py -m pipx ensurepath           # danach ein neues Terminal öffnen
git clone https://git.t71.ch/tom/TCP-Over-Reticulum.git rntcp
cd rntcp
pipx install .
rntcp --version
```

Termux (fakultativ, ungetestet):

```sh
pkg install git python python-cryptography
git clone https://git.t71.ch/tom/TCP-Over-Reticulum.git rntcp
cd rntcp
pip install .
```

Aktualisieren: im Verzeichnis `rntcp` `git pull` und danach
`pipx install --force .`

pipx installiert Reticulum (`rns`) als Abhängigkeit mit. Auf dem Client wird ein
laufender `rnsd` empfohlen: Sonst startet jeder Aufruf alle Interfaces neu, was
den Verbindungsaufbau verzögert.

### 2. Identität anzeigen — auf dem **Client**

```sh
rntcp id
```

Den ausgegebenen Hash brauchst du im nächsten Schritt.

### 3. Server einrichten und starten — auf dem **Server**

`~/.config/rntcp/server.toml` anlegen (Windows: `%APPDATA%\rntcp\server.toml`):

```toml
clients = ["<Hash aus Schritt 2>"]

[[target]]
name = "ssh"
address = "localhost:22"
```

Starten:

```sh
rntcp serve
```

Beim Start erscheint die Zeile `Destination-Hash: …`. Diesen Hash braucht der
Client. Für den Dauerbetrieb siehe [Als Dienst betreiben](#als-dienst-betreiben).

### 4. Kurznamen vergeben (freiwillig) — auf dem **Client**

`~/.config/rntcp/client.toml` anlegen (Windows: `%APPDATA%\rntcp\client.toml`):

```toml
[servers]
heim = "<Destination-Hash aus Schritt 3>"
```

Ohne diese Datei setzt du in allen Befehlen den Hash anstelle von `heim` ein.

### 5. Verbinden — auf dem **Client**

```sh
rntcp list heim                 # zeigt die freigegebenen Ziele
ssh -o ProxyCommand="rntcp pipe heim:ssh" benutzer@heim
```

`benutzer` ist ein Benutzerkonto auf dem Server.

## Befehle

| Befehl | Läuft auf | Zweck |
|---|---|---|
| `rntcp serve` | Server | Server starten |
| `rntcp pipe SERVER:ZIEL` | Client | Verbindung auf stdin/stdout |
| `rntcp listen [BIND:]PORT SERVER:ZIEL` | Client | lokalen TCP-Port öffnen (Vorgabe nur `127.0.0.1`) |
| `rntcp term SERVER:ZIEL` | Client | interaktiv mit Telnet-Unterstützung, Ende mit `Ctrl-]`; `--raw` ohne Telnet |
| `rntcp list SERVER` | Client | freigegebene Ziele anzeigen |
| `rntcp id` | Client | eigenen Identitäts-Hash anzeigen |

`SERVER` ist ein Kurzname oder ein Destination-Hash. `ZIEL` ist der Name eines
Eintrags oder `host:port` (IPv6: `[2001:db8::1]:22`).

Optionen: `--config`, `--identity`, `--rnsconfig`, `--timeout`, `-v`, `-q`.
Sie stehen **nach** dem Befehl.

```sh
rntcp term heim:192.168.1.1:23  # Telnet
```

## SSH-Verbindungen starten

Alle Befehle in diesem Abschnitt laufen auf dem **Client**. `ssh` ist der Name
des Ziels aus `server.toml`.

### Direkt mit ProxyCommand

Kein offener Port, die Verbindung entsteht mit dem Aufruf:

```sh
ssh -o ProxyCommand="rntcp pipe heim:ssh" benutzer@heim
```

Ohne Kurznamen, mit dem Destination-Hash:

```sh
ssh -o ProxyCommand="rntcp pipe <Destination-Hash>:ssh" benutzer@heim
```

Mit der hinterlegten Adresse statt des Zielnamens:

```sh
ssh -o ProxyCommand="rntcp pipe heim:localhost:22" benutzer@heim
```

Mit abweichendem Reticulum-Verzeichnis und längerem Zeitlimit:

```sh
ssh -o ProxyCommand="rntcp pipe --rnsconfig /pfad/zu/reticulum --timeout 120 heim:ssh" benutzer@heim
```

### Fest in `~/.ssh/config`

```
Host heim
    User benutzer
    ProxyCommand rntcp pipe heim:ssh
    ConnectTimeout 120
    ServerAliveInterval 60
```

Danach genügt:

```sh
ssh heim
```

### Über einen lokalen Port

Erstes Terminal (bleibt offen, Ende mit `Ctrl-C`):

```sh
rntcp listen 2222 heim:ssh
```

Zweites Terminal:

```sh
ssh -p 2222 -o HostKeyAlias=heim benutzer@127.0.0.1
```

`HostKeyAlias` sorgt dafür, dass `ssh` den Schlüssel unter dem Namen `heim`
speichert und nicht unter `127.0.0.1`.

Soll der Port auch für andere Rechner in deinem Netz offen sein:

```sh
rntcp listen 0.0.0.0:2222 heim:ssh
```

Dann kann **jeder, der diesen Port erreicht**, den Tunnel mit deiner Identität
benutzen. Von einem anderen Rechner aus:

```sh
ssh -p 2222 benutzer@<Adresse des Clients>
```

### Dateien übertragen (scp, sftp, rsync)

```sh
scp -o ProxyCommand="rntcp pipe heim:ssh" datei.txt benutzer@heim:
sftp -o ProxyCommand="rntcp pipe heim:ssh" benutzer@heim
rsync -av -e 'ssh -o ProxyCommand="rntcp pipe heim:ssh"' ordner/ benutzer@heim:ordner/
```

Mit dem Eintrag in `~/.ssh/config` genügt `scp datei.txt heim:`. Über einen
lokalen Port heisst die Option bei `scp` und `sftp` `-P 2222` (grosses P).

### SSH-Portweiterleitung durch den Tunnel

```sh
ssh -L 8080:localhost:80 heim    # Webserver des Servers auf http://localhost:8080
ssh -D 1080 heim                 # SOCKS-Proxy über den Server
```

Beides setzt den Eintrag in `~/.ssh/config` voraus. Die Weiterleitung macht der
SSH-Server, die Zielliste von rntcp gilt dafür **nicht**.

### Nicht möglich: `rntcp term`

`rntcp term` ist für Telnet und Klartextprotokolle gedacht. SSH ist
verschlüsselt und braucht immer einen SSH-Client.

## Server-Konfiguration

Eine kommentierte Vorlage liegt in [doc/server.example.toml](doc/server.example.toml).

```toml
access = "list"                 # "list" (Vorgabe) oder "all" (jeder)
clients = ["0123456789abcdef0123456789abcdef"]
announce_interval = 21600       # Sekunden, 0 = keine Announces
max_connections = 32
max_connections_per_client = 8
connect_timeout = 10

[[target]]
name = "ssh"                    # freiwillig
address = "localhost:22"

[[target]]
address = "[2001:db8::1]:22"

[[target]]
address = "192.168.1.0/24:80"   # IP-Netz, ohne Name

[[target]]
address = "build.example.org:8000-8100"   # Portbereich, ohne Name
clients = ["0123456789abcdef0123456789abcdef"]
```

Änderungen wirken nach wenigen Sekunden ohne Neustart. Eine fehlerhafte Datei
wird abgelehnt, die bisherige bleibt aktiv. Unbekannte Einträge gelten als
Fehler.

### Wer darf was?

**Server und Ziel müssen den Client beide zulassen.**

| Server | Ziel | Zugriff haben |
|---|---|---|
| `access = "all"` | ohne `clients` | alle |
| `access = "all"` | mit `clients` | die IDs am Ziel |
| `access = "list"` | ohne `clients` | die IDs am Server |
| `access = "list"` | mit `clients` | IDs, die in beiden Listen stehen |

Passen mehrere Einträge, gilt: Ein Einzelziel geht jedem Bereich vor, unter
Bereichen gewinnt der engste.

## Als Dienst betreiben

**Linux (systemd-Benutzerdienst):**

```sh
mkdir -p ~/.config/systemd/user
cp packaging/rntcp.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now rntcp
loginctl enable-linger "$USER"     # läuft auch ohne Anmeldung
journalctl --user -u rntcp -f
```

**Windows 11:** `rntcp serve` von Hand starten. Die Dateien liegen unter
`%APPDATA%\rntcp\`.

**Termux (fakultativ, ungetestet):** `pkg install python python-cryptography`,
danach `pip install .`.

## Sicherheit

- Verschlüsselung und Authentisierung kommen vom Reticulum-Link.
- Die Identitätsdateien sind private Schlüssel. Nicht weitergeben, nicht einchecken.
- `access = "all"` öffnet die Ziele für jeden, der den Destination-Hash kennt.
  Announces machen diesen Hash im Netz sichtbar.
- Adressen werden als Text verglichen. Ein Bereich wie `127.0.0.0/8:22` erlaubt
  `127.0.0.1:22` auch dann, wenn `localhost:22` enger beschränkt ist. Der Server
  warnt beim Laden.
- Das Protokoll (Log) enthält Client-Hash, Ziel, Dauer und Datenmenge, keine Inhalte.
- rntcp wurde keiner unabhängigen Sicherheitsprüfung unterzogen.

## Grenzen

- Nur TCP. Kein UDP, kein SOCKS, keine Rückwärtstunnel, keine Hostnamen-Platzhalter.
- Reisst der Link ab, endet die Verbindung. Einen stillen Ausfall bemerkt
  Reticulum unter Umständen erst nach mehreren Minuten.
- Über LoRa sind interaktive Sitzungen möglich, aber träge.

## Entwicklung

```sh
python -m venv .venv && . .venv/bin/activate
pip install -e .
python -m unittest -v
```

- [doc/Spec.md](doc/Spec.md): Spezifikation und Protokoll
- [doc/Reticulum-Update.md](doc/Reticulum-Update.md): Vorgehen bei neuen Reticulum-Versionen

## Lizenz und Haftung

[MIT](LICENSE): Du darfst die Software nutzen, ändern und weitergeben, solange
Copyright- und Lizenzhinweis erhalten bleiben. **Die Software wird ohne jede
Gewährleistung bereitgestellt. Die Autoren haften nicht für Schäden, soweit dies
gesetzlich zulässig ist.** Verbindlich ist der englische Text in `LICENSE`.
Für Reticulum gelten zusätzlich dessen Bedingungen ([NOTICE.md](NOTICE.md)).

Wer rntcp betreibt, ist selbst dafür verantwortlich, die Gesetze einzuhalten,
auch die Funkvorschriften (Verschlüsselung ist zum Beispiel im Amateurfunk in
vielen Ländern nicht erlaubt), und nur auf Systeme zuzugreifen, für die eine
Erlaubnis besteht.

rntcp ist ein unabhängiges Projekt und steht in keiner Verbindung zu den
Entwicklern von Reticulum.
