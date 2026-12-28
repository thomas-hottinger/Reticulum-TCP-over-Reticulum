# Neue Reticulum-Version einbinden

Reticulum ist jung und ändert sich. Damit ein Update überschaubar bleibt, greift
**nur `rntcp/rns_adapter.py`** auf `rns` zu. Der Rest kennt nur `FrameLink`,
`Listener`, `connect()` und wenige Hilfsfunktionen.

Zuletzt geprüft: **rns 1.6.2** (2026-12-28). In `pyproject.toml` steht nur eine
Untergrenze (`rns>=1.6.2`), eine neue Version wird also bei Neuinstallationen
automatisch benutzt.

## Vorgehen

1. **Lizenz prüfen.** `LICENSE` der neuen Version mit dem Text in `NOTICE.md`
   vergleichen. Bei Änderungen zuerst entscheiden, ob die Version benutzt werden
   darf.
2. **Änderungen lesen:** Changelog und Releases auf
   <https://github.com/markqvist/Reticulum>, besonders zu Link, Channel,
   Destination, Identity und Logging.
3. **In eigener Umgebung testen:**
   ```sh
   python -m venv /tmp/rns-neu && . /tmp/rns-neu/bin/activate
   pip install -e . "rns==X.Y.Z"
   python -m unittest -v
   ```
4. **Gegen die alte Version testen:** Server mit neuer und Client mit alter
   Version und umgekehrt (die automatischen Tests tun das nicht).
5. **Anpassen:** nur `rns_adapter.py`. Danach `TESTED_RNS_VERSION`, die Angaben
   hier, in `README.md`, `NOTICE.md` und `doc/Spec.md` nachführen.

## Benutzte Schnittstellen

| Schnittstelle | Wofür | Annahme, die gelten muss |
|---|---|---|
| `Reticulum(configdir, loglevel, logdest)` | Start | `logdest` darf eine Funktion sein |
| `RNS.logdest`, `logcall`, `LOG_CALLBACK` | Log nach stderr | sonst verfälscht das Log den Pipe-Modus |
| `RNS.exit`, `Reticulum.get_instance` | Ende | `exit` beendet den Prozess hart, vorher flushen |
| `Identity()`, `from_file`, `to_file`, `recall` | Schlüssel | Dateiformat bleibt lesbar |
| `Destination(..)`, `set_link_established_callback`, `announce` | Server | Callback läuft, bevor Daten ankommen oder diese werden wiederholt |
| `Transport.has_path`, `request_path` | Pfadsuche | |
| `Link(..)`, `identify`, `get_remote_identity`, `teardown`, `status`, `ACTIVE`, `rtt`, `establishment_timeout` | Verbindung | `identify` wird nicht quittiert |
| `link.get_channel()`, `register_message_type`, `add_message_handler` | Empfang | geordnet, ohne Duplikate; Callback hält eine Sperre |
| `is_ready_to_send`, `send`, `mdu`, `ChannelException`, `CEType.ME_LINK_NOT_READY` | Senden | `send` blockiert nicht |
| `MessageBase` mit `MSGTYPE < 0xf000` | Rahmen | rntcp benutzt `0x5254` |
| `RNS.vendor.umsgpack` | Serialisierung | **intern, am ehesten von Änderungen betroffen**; Ersatz wäre das Paket `msgpack` |

## Kompatibilität

- Das rntcp-Protokoll hat eine eigene Versionsnummer (`protocol.VERSION`). Sie
  ist unabhängig von der Reticulum-Version und wird nur erhöht, wenn sich die
  Nachrichten ändern.
- App-Name und Aspekt (`rntcp.tunnel`) bestimmen den Destination-Hash. Nicht
  ändern, sonst müssen alle Clients neu eingerichtet werden.
