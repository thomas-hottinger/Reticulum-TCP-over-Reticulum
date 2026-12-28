# TCPOverReticulum – Spezifikation

**Stand:** 2026-12-28 · **Status:** freigegeben am 2026-12-28, umgesetzt in Version 0.1.0rc1 (Nachträge in Abschnitt 14) · **Basis:** Reticulum (`rns`) 1.6.2

Abschnitt 13 nennt die Entscheidungen, Abschnitt 14 die Änderungen während der Umsetzung.

## 1. Ziel

TCP-Verbindungen durch ein Reticulum-Netz tunneln, vor allem SSH und Telnet. Der Server öffnet ausschliesslich Ziele, die bei ihm hinterlegt sind. Der Tunnel funktioniert über jede Strecke, auf der ein Reticulum-Link möglich ist, auch über LoRa.

```
Programm ──TCP/Pipe──> rntcp (Client) ══Reticulum-Link══> rntcp serve (Server) ──TCP──> Ziel
```

### Nicht Teil von Version 1
- UDP
- SOCKS-Proxy und transparentes Abfangen von Verbindungen
- Rückwärtstunnel (Server öffnet Verbindungen zum Client)
- Wiederaufnahme einer Sitzung nach Linkabbruch
- Platzhalter für Hostnamen (z. B. `*.example.org`), für eine spätere Version vorgesehen

## 2. Programm und Befehle

Ein Programm `rntcp` mit Unterbefehlen.

| Befehl | Zweck |
|---|---|
| `rntcp serve` | Server starten |
| `rntcp pipe <server>:<ziel>` | Verbindung auf stdin/stdout |
| `rntcp listen [bind:]<port> <server>:<ziel>` | lokalen TCP-Port öffnen |
| `rntcp term <server>:<ziel>` | interaktiv im Terminal |
| `rntcp list <server>` | freigegebene Ziele anzeigen |
| `rntcp id` | eigenen Identitäts-Hash anzeigen (wird bei Bedarf erzeugt) |

- `<server>`: Kurzname aus der Client-Konfiguration oder Destination-Hash (32 Hex-Zeichen).
- `<ziel>`: Kurzname des Ziels oder Adresse `host:port`, die ein hinterlegtes Ziel oder ein Bereich erlaubt, IPv6 als `[2001:db8::1]:22`.
- Getrennt wird am ersten Doppelpunkt; Server-Kurznamen dürfen keinen enthalten.
- Gemeinsame Optionen: `--config <datei>`, `--identity <datei>`, `--rnsconfig <verzeichnis>`, `--timeout <sekunden>`, `-v`, `-q`.

### 2.1 Pipe-Modus
- stdout enthält nur Nutzdaten, alle Meldungen gehen nach stderr.
- EOF auf stdin schliesst nur die Senderichtung; Antworten werden weiter empfangen.
- Schliesst die Gegenseite, endet das Programm spätestens 5 Sekunden später, auch wenn stdin offen bleibt.
- Beispiel: `ssh -o ProxyCommand="rntcp pipe heim:ssh" tom@heim`

### 2.2 Socket-Modus
- Bindet ohne Angabe nur an `127.0.0.1`. Andere Adressen (auch `[::1]`) müssen ausdrücklich angegeben werden.
- Jede angenommene TCP-Verbindung erhält einen eigenen Link.
- Läuft, bis das Programm beendet wird. Ein Fehler in einer Verbindung beendet die anderen nicht.

### 2.3 Terminal-Modus
- Terminal im Raw-Modus, beim Beenden wird der alte Zustand wiederhergestellt. Unter Windows wird die Konsole in den VT-Modus geschaltet.
- Telnet-Optionsverhandlung (IAC): ECHO, SUPPRESS-GO-AHEAD, TERMINAL-TYPE, NAWS (Fenstergrösse; auf allen Plattformen durch regelmässiges Abfragen). Alle anderen Optionen werden abgelehnt.
- Die Verhandlung wird erst aktiv, wenn die Gegenseite IAC sendet. Sonst verhält sich der Modus wie `netcat`. `--raw` schaltet sie ganz ab.
- Beenden mit `Ctrl-]`.
- SSH wird nicht selbst implementiert; dafür dient der Pipe-Modus.

## 3. Reticulum-Anbindung

- Der Server hat eine dauerhafte Identität und eine eingehende `SINGLE`-Destination mit App-Name `rntcp`, Aspekt `tunnel`.
- Programme nutzen eine laufende geteilte Instanz (`rnsd`), falls vorhanden. Für den Client wird `rnsd` empfohlen, weil der Pipe-Modus sonst bei jedem Aufruf alle Interfaces neu starten muss.
- Announce beim Start und danach alle 6 Stunden (einstellbar, `0` = aus).
- Der Client fordert bei Bedarf den Pfad an (`Transport.request_path`).
- **Ein Link pro TCP-Verbindung.** Verschlüsselung und Authentisierung liefert der Link.
- Steuerung und Daten laufen über den `Channel` des Links.
- Alle Zugriffe auf `rns` liegen in `rns_adapter.py` (siehe `Reticulum-Update.md`).

## 4. Protokoll (Version 1)

### 4.1 Nachrichten

Es gibt **einen** `Channel`-Nachrichtentyp (`0x5254`). Das erste Byte jedes Rahmens ist der rntcp-Typ. Steuernachrichten enthalten danach eine msgpack-Liste.

| Nr. | Typ | Richtung | Inhalt |
|---|---|---|---|
| 1 | `OPEN` | C→S | Protokollversion, Ziel (höchstens 256 Bytes), Empfangsfenster |
| 2 | `OPEN_OK` | S→C | Protokollversion, Empfangsfenster |
| 3 | `LIST` | C→S | Protokollversion |
| 4 | `LIST_REPLY` | S→C | Einträge (Name oder leer, Adresse oder Bereich), Kennzeichen „letzte Nachricht“ |
| 5 | `ERROR` | S→C | Fehlercode, Kurztext |
| 6 | `DATA` | beide | 1 Byte Flags (1 = zlib), höchstens 16 KiB Nutzdaten entpackt |
| 7 | `EOF` | beide | – |
| 8 | `CREDIT` | beide | Anzahl verarbeiteter Bytes |
| 9 | `CLOSE` | beide | Grund: `eof`, `quit` oder `abort` |
| 10 | `CLOSE_ACK` | beide | – |

### 4.2 Ablauf
1. Client baut den Link auf.
2. Client weist sich mit `link.identify()` aus.
3. Client sendet `OPEN`.
4. Server prüft Zugriff und Ziel, verbindet per TCP und antwortet `OPEN_OK` oder `ERROR`.
5. Daten fliessen in beide Richtungen.
6. `EOF` wird als halbes Schliessen an den TCP-Socket weitergegeben.
7. Ist eine Seite fertig, sendet sie `CLOSE`. Die andere schreibt erst alle davor empfangenen Daten weg, antwortet mit `CLOSE_ACK`, und der Empfänger von `CLOSE_ACK` baut den Link ab. So gehen keine Daten verloren.

`identify()` wird nicht quittiert. Fehlt dem Server bei `OPEN` die Identität und braucht er sie, antwortet er `NOT_IDENTIFIED`. Der Client wiederholt dann Schritt 2 und 3, höchstens dreimal.

### 4.3 Flusskontrolle
Reticulum quittiert Channel-Nachrichten unabhängig davon, ob sie schon verarbeitet sind. Damit ein schneller Sender bei langsamem Empfänger den Speicher nicht füllt, darf jede Seite höchstens so viele unbestätigte Bytes senden, wie die Gegenseite als Fenster angekündigt hat (Vorgabe 64 KiB). Der Empfänger gibt mit `CREDIT` Platz frei, sobald er Daten an Socket oder Pipe übergeben hat. Ist das Fenster voll, wird vom lokalen Socket nicht mehr gelesen. Wer das Fenster überschreitet, wird wegen Protokollfehlers getrennt.

### 4.4 Fehlercodes

| Code | Bedeutung |
|---|---|
| `VERSION` | Protokollversion nicht unterstützt |
| `NOT_IDENTIFIED` | Identität fehlt |
| `DENIED` | Client nicht zugelassen |
| `UNKNOWN_TARGET` | Ziel nicht hinterlegt |
| `CONNECT_FAILED` | TCP-Verbindung zum Ziel fehlgeschlagen |
| `LIMIT` | zu viele Verbindungen |

Ein Client erhält `UNKNOWN_TARGET` nur, wenn er nach der Server-Einstellung zugelassen ist. Sonst lautet die Antwort `DENIED`, sodass er nicht erfährt, ob ein Ziel existiert. `LIST_REPLY` enthält nur Ziele und Bereiche, die dieser Client nutzen darf.

## 5. Zugriff und Sicherheit

- Zwei Betriebsarten: `list` (nur eingetragene Identitäten) und `all` (jeder).
- Die Einstellung gilt für den ganzen Server (Vorgabe `list`). Jedes Ziel und jeder Bereich kann den Zugriff zusätzlich einschränken, aber nie erweitern, siehe 5.1.
- Der Server vergleicht die vom Client verlangte Zeichenfolge mit seinen Kurznamen und normalisierten Adressen (Hostname ohne Beachtung der Gross-/Kleinschreibung, IPv6 in Kurzform). Bei einem Einzelziel wird mit der Adresse aus der Server-Konfiguration verbunden, bei einem Bereich mit der geprüften IP-Adresse bzw. dem geprüften Hostnamen und Port.
- Hostnamen werden erst beim Verbinden aufgelöst. IPv4 und IPv6 werden der Reihe nach versucht.
- Identitätsdateien werden mit Rechten `0600` angelegt.
- Ist der Server offen, kann jeder, der den Destination-Hash kennt, alle Ziele ohne eigene Liste erreichen, auch solche auf `localhost`. Der Server schreibt beim Start für jedes davon eine Warnung ins Log.

### 5.1 Regeln je Ziel
Ein Ziel oder Bereich kann eine eigene Liste `clients` haben. Ein Client kommt nur durch, wenn **Server und Ziel** ihn zulassen.

| Server | Ziel | Zugriff haben |
|---|---|---|
| offen | offen (ohne Liste) | alle |
| offen | Liste | die IDs der Ziel-Liste |
| Liste | offen (ohne Liste) | die IDs der Server-Liste |
| Liste | Liste | nur IDs, die in **beiden** Listen stehen |

- Die Server-Liste ist damit die äussere Schranke: Eine ID, die nur am Ziel steht, erhält bei `access = "list"` keinen Zugriff.
- Der Server warnt beim Laden, wenn eine ID an einem Ziel dadurch wirkungslos ist.
- Ziele haben keine eigene Einstellung `access`; ohne `clients` sind sie offen im Rahmen der Server-Einstellung.

### 5.2 Bereiche
- IP-Netze in CIDR-Schreibweise (`192.168.1.0/24:22`, `[2001:db8::/64]:22`) und Portbereiche (`192.168.1.10:8000-8100`), auch beides zusammen. Portbereiche gelten auch für Hostnamen.
- Bereiche haben **keinen Namen**; ein `name` ist dort ein Konfigurationsfehler.
- Ein IP-Netz passt nur, wenn der Client eine IP-Adresse angibt. Hostnamen werden dafür nicht aufgelöst. IPv4-Adressen in IPv6-Schreibweise (`::ffff:…`) werden vor dem Vergleich in IPv4 umgewandelt.

### 5.3 Welcher Eintrag gilt
1. Ein Einzelziel (Name oder exakte Adresse) geht jedem Bereich vor.
2. Unter Bereichen gewinnt der engste: zuerst längstes Netzpräfix, dann kleinster Portbereich, dann der frühere Eintrag.
3. Geprüft werden die Server-Einstellung und die Liste des so gewählten Eintrags; andere passende Einträge zählen nicht.

Der Vergleich ist rein textlich. Ein auf `localhost:22` beschränktes Ziel ist **nicht** geschützt, wenn ein offener Bereich `127.0.0.0/8:22` erlaubt, weil der Client dann `127.0.0.1:22` verlangen kann. Der Server warnt beim Laden, wenn ein Bereich Loopback-Adressen einschliesst.

## 6. Konfiguration

Format TOML. Dateien `server.toml` und `client.toml`, die Identitäten liegen daneben. Vorgabeverzeichnis: `~/.config/rntcp/` (Linux, Termux), `%APPDATA%\rntcp\` (Windows).

### 6.1 Server

```toml
access = "list"              # "list" oder "all"
clients = [
  "0123456789abcdef0123456789abcdef",  # Laptop
]
announce_interval = 21600    # Sekunden, 0 = aus
max_connections = 32
max_connections_per_client = 8
connect_timeout = 10

[[target]]
name = "ssh"                 # optional
address = "localhost:22"

[[target]]
address = "example.org:3022"

[[target]]
name = "router"
address = "192.168.1.1:80"

[[target]]
name = "v6"
address = "[2001:db8::1]:22"

[[target]]
name = "web"
address = "localhost:443"       # ohne eigene Liste: alle aus der Server-Liste

[[target]]
address = "192.168.1.0/24:22"   # Bereich, ohne Name
clients = ["0123456789abcdef0123456789abcdef"]  # nur der Laptop
```

### 6.2 Client

```toml
[servers]
heim = "fedcba9876543210fedcba9876543210"
```

### 6.3 Neu laden
Der Server erkennt Änderungen an seiner Datei innerhalb von 5 Sekunden. Eine fehlerhafte Datei wird abgelehnt und geloggt, die bisherige Konfiguration bleibt aktiv. Bestehende Verbindungen, die nach der neuen Konfiguration nicht mehr erlaubt wären, werden geschlossen.

`max_connections_per_client` gilt nur für ausgewiesene Clients, `max_connections` immer.

## 7. Betrieb

- Linux: systemd-**Benutzer**dienst (`systemctl --user`), eine Unit-Datei wird mitgeliefert. Damit er ohne angemeldeten Benutzer läuft, ist einmalig `loginctl enable-linger` nötig.
- Windows 11: Start von Hand (`rntcp serve`). Autostart oder ein Tray-Icon werden später geprüft.
- Termux: Start von Hand.
- `rntcp serve` gibt beim Start den eigenen Destination-Hash aus.
- Protokoll (stderr, unter systemd im Journal): Zeit, Client-Identität, Ziel, Beginn, Ende, Dauer, Bytes je Richtung, Ablehnungen. Nie Inhalte.

## 8. Verhalten bei Störungen

- Reisst der Link ab, werden beide TCP-Verbindungen geschlossen. Einen stillen Ausfall bemerkt Reticulum unter Umständen erst nach mehreren Minuten.
- `SIGINT`, `SIGTERM` und `SIGHUP` bauen die Links ab (`ssh` beendet ProxyCommands mit `SIGHUP`).
- Zeitlimits für Pfadsuche und Linkaufbau richten sich nach der Strecke (Hop-Anzahl), `--timeout` überschreibt sie.
- Kein Leerlauf-Abbruch durch `rntcp`; die Lebenszeichen des Links übernimmt Reticulum.

Exit-Codes des Clients: `0` Erfolg, `1` sonstiger Fehler, `2` Aufruf oder Konfiguration, `3` Server nicht erreichbar, `4` abgelehnt, `5` Ziel unbekannt oder nicht erreichbar, `6` Verbindung abgerissen, `130` mit Ctrl-C abgebrochen.

## 9. Langsame Strecken

- Über LoRa sind interaktive Sitzungen möglich, aber träge; Dateiübertragungen sind kaum sinnvoll.
- Kompression hilft bei Telnet und HTTP, bei SSH (verschlüsselt) praktisch nicht.
- Für SSH über Funk empfiehlt die Anleitung höhere Werte für `ConnectTimeout` und `ServerAliveInterval`.

## 10. Technik und Plattformen

- Python ab 3.11, Abhängigkeit `rns >= 1.6.2`, sonst möglichst nur Standardbibliothek.
- Client und Server auf Linux und Windows 11.
- Termux (Android): fakultativ, ohne Abnahmepflicht.
- macOS wird nicht getestet.
- Plattformabhängig sind vor allem Terminal, stdin/stdout (binär, unter Windows eigene Lese-Threads) und Pfade. Identitätsdateien sind unter Windows durch das Benutzerprofil geschützt statt durch `0600`.
- Installation mit `pipx`.

## 11. Aufbau

```
rntcp/
  cli.py          Befehle und Optionen
  config.py       TOML und Zugriffsregeln
  addresses.py    Adressen und Bereiche
  rns_adapter.py  einzige Stelle mit Reticulum
  protocol.py     Nachrichten
  session.py      Weiterleitung, Flusskontrolle, Abbau
  endpoints.py    Socket, stdin/stdout
  server.py
  client.py       pipe, listen, list, term
  terminal.py     Raw-Modus (POSIX und Windows)
  telnet.py
tests/
packaging/rntcp.service   systemd-Benutzerdienst
```

## 12. Abnahmekriterien

1. SSH-Anmeldung über `pipe` und über `listen`.
2. 10 MB in beide Richtungen sind bitgenau (Prüfsumme), auch bei künstlich langsamem Empfänger; der Speicherverbrauch bleibt begrenzt.
3. Nicht hinterlegte Ziele und nicht eingetragene Clients werden abgewiesen.
4. Ziele über Hostname, IPv4 und IPv6 funktionieren.
5. Telnet-Anmeldung im Terminal-Modus, das Terminal ist danach unverändert.
6. Konfigurationsänderungen wirken ohne Neustart.
7. Nach Linkabbruch bleiben keine offenen Sockets oder Threads zurück.
8. Eine interaktive Sitzung funktioniert auf einer gedrosselten Strecke in LoRa-Grössenordnung.
9. Bereiche, Vorrang und Regeln je Ziel verhalten sich wie in 5.1 bis 5.3.
10. Die Kriterien 1 bis 7 gelten auch unter Windows 11.

Tests: Einheitentests für Konfiguration, Adressen, Protokoll und Telnet; Integrationstests mit zwei lokalen Reticulum-Instanzen.

## 13. Entscheidungen

### Bestätigt (2026-12-28)
1. Terminal-Modus: rohe Verbindung plus Telnet-Protokoll.
2. Ziel als Adresse oder optionaler Kurzname, Liste abfragbar; Bereiche möglich, aber ohne Namen.
3. Linkabbruch schliesst die Verbindung.
4. Linux und Windows 11, Termux fakultativ.
5. Mehrere Server mit Kurznamen.
6. systemd als Benutzerdienst, TOML, Neuladen ohne Neustart, Log ohne Inhalte.
7. Zugriff je Server und je Ziel; haben beide eine Liste, muss die ID in beiden stehen (ersetzt die frühere Regel „Ziel überschreibt Server“).
8. Name des Programms: `rntcp`.
9. Bereiche sind IP-Netze und Portbereiche; Domains mit Wildcard folgen später.
10. Windows 11: Start von Hand; Autostart oder Tray-Icon später.


## 14. Änderungen während der Umsetzung (2026-12-28)

- Eigene Nachrichten `DATA`/`EOF` mit zlib statt des `Buffer`-Streams von Reticulum: dessen Empfangspuffer ist unbegrenzt.
- `CLOSE_ACK` statt Abfragen der internen Zustellbestätigung.
- Reticulum-Log nach stderr umgeleitet.
- Neue Option `--identity`.
- Unbekannte Einträge in der Konfiguration sind Fehler.
- Reticulum steht unter der Reticulum License, die keine anerkannte Open-Source-Lizenz ist (siehe `NOTICE.md`).

### Stand der Abnahme
- Erfüllt unter Linux auf localhost: 1 bis 6, 9.
- 7: Linkabbruch nur mit Attrappen geprüft, nicht mit echtem stillen Ausfall.
- 8: mit künstlich auf 600 Byte/s gedrosselter Strecke geprüft, nicht über Funk.
- 10 (Windows 11): **offen**.
- Zu 2: mit 10 MB geprüft (`RNTCP_TEST_BYTES=10000000`, Vorgabe 1 MB); die Speichergrenze durch den Test des Empfangsfensters.
