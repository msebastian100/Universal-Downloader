# Universal Downloader

Ein Downloader für Videos, Hörfunk, Serien und gekaufte Kurse – für privaten Gebrauch.

[![Version](https://img.shields.io/github/v/release/msebastian100/Universal-Downloader?label=Version&color=2ea44f)](https://github.com/msebastian100/Universal-Downloader/releases/latest)
[![Release](https://img.shields.io/github/release-date/msebastian100/Universal-Downloader?label=Release)](https://github.com/msebastian100/Universal-Downloader/releases/latest)
[![Lizenz: MIT](https://img.shields.io/github/license/msebastian100/Universal-Downloader)](LICENSE)
[![Snap Store](https://snapcraft.io/universal-downloader/badge.svg)](https://snapcraft.io/universal-downloader)

Die Buttons zeigen immer die letzte veröffentlichte Fassung und ihr Datum. Fertige Pakete liegen auf der [Release-Seite](https://github.com/msebastian100/Universal-Downloader/releases/latest). Die installierte App prüft dort selbst auf Updates.

## Wichtiger Hinweis

Dieser Downloader ist nur für privaten Gebrauch bestimmt. Bitte beachten Sie die Nutzungsbedingungen der jeweiligen Plattformen, Urheberrechte und die lokalen Gesetze zum Herunterladen geschützten Materials.

## Funktionen

- **Video:** YouTube und öffentlich-rechtliche Mediatheken (ARD, ZDF, ORF, SWR, BR, WDR, MDR, NDR, HR, RBB, SR, Phoenix, Arte, Tagesschau, RocketBeans TV). Format MP4, MKV oder MP3, Qualitätsauswahl, Playlists.
- **Hörfunk und Audiothek:** ARD Audiothek, ARD Sounds, die Audiotheken von BR, NDR, WDR, MDR, SWR, rbb, SR und HR, Deutschlandfunk, ORF-Radiothek, LibriVox. Ausgabe als MP3.
- **Kurse:** Udemy, Heise Academy und LinkedIn Learning. Mit der gespeicherten Anmeldung lassen sich gekaufte Kurse suchen und laden, einzeln oder komplett. Die Suche geht nach Kursname oder Thema und zeigt den Kursnamen mit Vorschaubild. Die Kursseite öffnet sich über ihre Adresse.
- **Plex:** Filme und Serien vom eigenen Server. Ein Film startet direkt, eine Serie über die Folgenauswahl. Gespeichert wird die Originaldatei.
- **Serien-Wächter:** prüft Sendungen und Playlists, zeigt den Seriennamen und startet den Download von dort. „Link kopieren“, Doppelklick oder Rechtsklick legt die Adresse in die Zwischenablage. Pro Serie eigenes Format, ARD Sounds als MP3.
- Fortschritt mit Prozent und Geschwindigkeit, Protokoll, Update über die GitHub-Releases.

## Installation

Windows, macOS und das Linux-Paket liegen auf der [letzten Release-Seite](https://github.com/msebastian100/Universal-Downloader/releases/latest). Im Dateinamen steht die Versionsnummer. Die Seite selbst zeigt immer den aktuellen Stand.

### Windows

`UniversalDownloader_Setup_v….exe` herunterladen und starten. Daneben liegt das ZIP `universal-downloader_v….zip` (Programm ohne Setup).

### macOS

- `UniversalDownloader_…_arm64.dmg` für Apple Silicon
- `UniversalDownloader_…_x86_64.dmg` für Intel

### Linux (APT)

Für Linux Mint, Ubuntu und Debian, AMD und ARM. Das Programm erscheint danach im Anwendungsmenü und aktualisiert sich wie andere Systempakete, auch in der Aktualisierungsverwaltung.

Die Datei liegt auf GitHub, nicht auf dem eigenen Rechner. Der Befehl lädt sie zuerst herunter und startet sie dann. Nichts vorher klonen oder speichern.

1. Terminal öffnen (unter Linux Mint und Ubuntu: Menü nach „Terminal“ suchen, oder `Strg+Alt+T`).
2. Diesen Block komplett markieren, kopieren, im Terminal einfügen und Enter drücken:

```bash
curl -fsSL -o /tmp/install_apt_linux.sh https://raw.githubusercontent.com/msebastian100/Universal-Downloader/main/install_apt_linux.sh && chmod +x /tmp/install_apt_linux.sh && sudo /tmp/install_apt_linux.sh
```

3. Das Passwort eingeben. Im Terminal bleibt das Feld leer, die Zeichen werden nicht angezeigt. Danach Enter.
4. Warten, bis das Skript fertig ist. **Universal Downloader** steht dann im Anwendungsmenü.

Das Skript holt den Schlüssel von `https://ppa.plertanix.de/apt`, trägt die Paketquelle ein und installiert `universal-downloader`. Schlägt der Schlüsselimport fehl, etwa wegen SSL, nutzt es die Quelle ohne Schlüsselprüfung. Fehler schreibt es nach `/var/log/` oder `/tmp/` (`universal-downloader-install_ERROR_*.log`).

Spätere Updates: in der Aktualisierungsverwaltung, oder im Terminal `sudo apt update && sudo apt install --only-upgrade universal-downloader`.

Entfernen: `sudo apt remove universal-downloader`. Die Quelle liegt in `/etc/apt/sources.list.d/universal-downloader.list`, der Schlüssel in `/etc/apt/trusted.gpg.d/universal-downloader.gpg`.

### Linux (Snap)

Über den Snap Store, für Ubuntu und Linux Mint, AMD und ARM. Die Fassung im Store ist dieselbe wie das letzte Release, inklusive der Ubuntu-Sicherheitsupdates des jeweiligen Baus.

Ubuntu, wenn Snap schon eingerichtet ist:

```bash
sudo snap install universal-downloader
```

Linux Mint sperrt Snap zuerst. Dafür diesen Block im Terminal einfügen. Er hebt die Sperre auf, installiert Snap und danach das Programm:

```bash
curl -fsSL -o /tmp/install_snap_linux.sh https://raw.githubusercontent.com/msebastian100/Universal-Downloader/main/install_snap_linux.sh && chmod +x /tmp/install_snap_linux.sh && sudo /tmp/install_snap_linux.sh
```

Spätere Updates: `sudo snap refresh universal-downloader`.

Entfernen: `sudo snap remove universal-downloader`.

### Linux (.deb aus dem Release)

Wer das Paket einmalig von GitHub holen will: auf der [letzten Release-Seite](https://github.com/msebastian100/Universal-Downloader/releases/latest) die Datei `universal-downloader_…_all.deb` laden und installieren:

```bash
sudo apt install ./universal-downloader_*_all.deb
```

Laufende Updates kommen über die APT-Quelle oder über Snap.

## Lizenz

MIT. Siehe [LICENSE](LICENSE).
