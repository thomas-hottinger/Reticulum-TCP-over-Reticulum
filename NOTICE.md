**[Deutsch](#deutsch)** · **[English](#english)** · **[Reticulum License](#reticulum-license-text)**

<a id="deutsch"></a>

# Lizenzen verwendeter Software

rntcp selbst steht unter der MIT-Lizenz (siehe `LICENSE`). Dieses Repository
enthält **keinen** Code der unten genannten Projekte; sie werden bei der
Installation separat bezogen und behalten ihre eigenen Lizenzen.

| Komponente | Zweck | Lizenz |
|---|---|---|
| [Reticulum (`rns`)](https://github.com/markqvist/Reticulum) | Netzwerkstapel | Reticulum License (Text unten) |
| u-msgpack-python (in `rns` enthalten) | Serialisierung | MIT |
| [cryptography](https://github.com/pyca/cryptography) (über `rns`) | Kryptografie | Apache-2.0 oder BSD-3-Clause |
| [pyserial](https://github.com/pyserial/pyserial) (über `rns`) | serielle Schnittstellen | BSD-3-Clause |
| [cffi](https://github.com/python-cffi/cffi) (über cryptography) | C-Anbindung | MIT-0 |
| [pycparser](https://github.com/eliben/pycparser) (über cffi) | C-Parser | BSD-3-Clause |
| Python und Standardbibliothek | Laufzeit | PSF License |
| setuptools (nur zum Bauen) | Paketbau | MIT |

Stand: geprüft am 2026-12-28 mit rns 1.6.2.

**Zur Reticulum License:** Sie ist **keine von der Open Source Initiative
anerkannte Lizenz**. Der Quellcode ist offen, die Nutzung aber eingeschränkt. Wer
rntcp betreibt, benutzt Reticulum und muss diese Bedingungen einhalten.

---

<a id="english"></a>

# Third-party software licenses

rntcp itself is released under the MIT License (see `LICENSE`). This repository
contains **no** code from the projects listed below; they are obtained separately
during installation and keep their own licenses.

| Component | Purpose | License |
|---|---|---|
| [Reticulum (`rns`)](https://github.com/markqvist/Reticulum) | network stack | Reticulum License (text below) |
| u-msgpack-python (included in `rns`) | serialization | MIT |
| [cryptography](https://github.com/pyca/cryptography) (via `rns`) | cryptography | Apache-2.0 or BSD-3-Clause |
| [pyserial](https://github.com/pyserial/pyserial) (via `rns`) | serial ports | BSD-3-Clause |
| [cffi](https://github.com/python-cffi/cffi) (via cryptography) | C interface | MIT-0 |
| [pycparser](https://github.com/eliben/pycparser) (via cffi) | C parser | BSD-3-Clause |
| Python and standard library | runtime | PSF License |
| setuptools (build only) | packaging | MIT |

Checked on 2026-12-28 with rns 1.6.2.

**About the Reticulum License:** it is **not a license approved by the Open
Source Initiative**. The source code is open, but its use is restricted. Whoever
runs rntcp is using Reticulum and must comply with these terms.

---

<a id="reticulum-license-text"></a>

## Reticulum License (Originaltext / original text)

```
Reticulum License

Copyright (c) 2016-2026 Mark Qvist

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

- The Software shall not be used in any kind of system which includes amongst
  its functions the ability to purposefully do harm to human beings.

- The Software shall not be used, directly or indirectly, in the creation of
  an artificial intelligence, machine learning or language model training
  dataset, including but not limited to any use that contributes to the
  training or development of such a model or algorithm.

- The above copyright notice and this permission notice shall be included in
  all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
