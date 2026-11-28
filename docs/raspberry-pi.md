# Umzug der Brücke auf einen Raspberry Pi

Damit der Mac nicht ständig laufen muss, kann ein Raspberry Pi die AirPlay-Brücke und die
Web-Oberfläche übernehmen. Er braucht rund 2–4 Watt und läuft rund um die Uhr. Der Code ist
derselbe: Auf Linux verwendet `sonos` automatisch **systemd** statt launchd.

Den Befehl `sonos` auf dem Mac kannst du danach weiter benutzen, denn die Steuerung braucht keine Brücke.

## Was du brauchst

- Raspberry Pi 3B+, 4, 5 oder Zero 2 W. Ein Pi 1 oder Zero (ARMv6) geht auch, ist aber knapp.
- microSD-Karte (8 GB oder mehr) und Netzteil
- Am besten ein **LAN-Kabel** zum Router (stabiler als WLAN). WLAN funktioniert aber auch.

## 1. Raspberry Pi OS installieren

1. Am Mac den **Raspberry Pi Imager** laden: https://www.raspberrypi.com/software/
2. Gerät wählen, als System **Raspberry Pi OS Lite (64-bit)** nehmen (ohne Desktop reicht).
3. Bei „Einstellungen anpassen“:
   - Hostname: `sonospi`
   - Benutzername und Passwort festlegen
   - WLAN eintragen (falls kein Kabel), Land: DE
   - unter „Dienste“ **SSH aktivieren**
4. Karte schreiben, in den Pi stecken, einschalten und 2–3 Minuten warten.

## 2. Verbinden und vorbereiten

Am Mac im Terminal:

```bash
ssh <benutzername>@sonospi.local
```

Auf dem Pi:

```bash
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y python3 python3-venv curl avahi-utils
python3 --version     # muss 3.11 oder neuer sein (Bookworm: 3.11, Trixie: 3.13)
```

`avahi-utils` ist optional. Es wird nur für die AirPlay-Prüfung in `sonos bridge status` gebraucht.

## 3. Projekt laden und installieren

**Am einfachsten von der Webseite:** Unter „Installieren → Raspberry Pi“ steht ein fertiger
Befehl zum Kopieren. Er lädt `sonos-tool-linux.tar.gz`, entpackt es und startet `install.sh`:

```bash
curl -fsSL <adresse-der-webseite>/sonos-tool-linux.tar.gz | tar xz && ./sonos-tool/install.sh
sudo loginctl enable-linger $USER
```

**Oder vom Mac kopieren** (im Ordner, der `sonos-tool` enthält):

```bash
scp -r sonos-tool <benutzername>@sonospi.local:~/
```

Auf dem Pi:

```bash
cd ~/sonos-tool
./install.sh
sudo loginctl enable-linger $USER
```

Der Befehl `enable-linger` sorgt dafür, dass Brücke und Web-Oberfläche **beim Booten**
starten, ohne dass sich jemand anmeldet. Das Skript lädt automatisch die passende AirConnect-Version
(`linux-aarch64` bzw. `linux-arm`).

Danach prüfen:

```bash
~/.local/bin/sonos doctor
```

## 4. Den Mac auf den Pi umstellen

Am Mac einmal:

```bash
sonos bridge remote sonospi.local
```

Das schaltet die Brücke auf dem Mac ab (es darf **nur eine** laufen, sonst erscheint der
Lautsprecher doppelt in AirPlay) und merkt sich, dass sie jetzt auf dem Pi läuft. Danach
funktioniert am Mac alles wie gewohnt:

- **Menüleiste:** Das Symbol zeigt, ob die Brücke auf dem Pi läuft. Der AirPlay-Schalter im
  Fenster schaltet die Brücke auf dem Pi ein und aus. Titel, Lautstärke, Klang und Mac-Ton wie bisher.
- **`sonos on` / `sonos off` / `sonos power`** wirken ebenfalls auf den Pi.
- **iPhone-Seite:** Egal ob sie auf den Mac oder auf den Pi zeigt, der AirPlay-Schalter schaltet den Pi.

Zurück auf den Mac: `sonos bridge remote aus`, auf dem Pi `sonos off`, dann am Mac `sonos on`.

## 5. iPhone umstellen

- AirPlay: Es erscheint wieder **„SONOS (AirPlay)“**, nur kommt es jetzt vom Pi. Dafür musst du nichts ändern.
- Web-Oberfläche: in Safari **`http://sonospi.local:8080`** öffnen und erneut
  **zum Home-Bildschirm hinzufügen**. Das alte Symbol, das auf den Mac zeigt, kannst du löschen.

## Verwaltung auf dem Pi

Die Befehle sind dieselben wie auf dem Mac:

```bash
sonos bridge status | restart | logs
sonos web status | restart | logs
```

Im Hintergrund laufen systemd-User-Dienste. Mit systemd-Bordmitteln:

```bash
systemctl --user status local.sonos-tool.bridge
journalctl --user -u local.sonos-tool.bridge -f      # nur falls Log-Datei leer
```

Logs liegen in `~/.local/share/sonos-tool/logs/`.

## Aktualisieren

Projektordner neu auf den Pi kopieren (siehe Schritt 3), dann `./install.sh`. Nur AirConnect
aktualisieren: `sonos bridge install`.

## Fehlerbehebung Pi

- **`sonospi.local` nicht gefunden:** IP des Pi im Router nachsehen und stattdessen benutzen.
- **„Kein Sonos gefunden“:** Ist der Pi im selben Netz (nicht im Gäste-WLAN)? Bei WLAN zuerst
  ein LAN-Kabel versuchen.
- **Dienste starten nach Neustart nicht:** Wurde `sudo loginctl enable-linger $USER` ausgeführt?
  Prüfen mit `loginctl show-user $USER -p Linger`.
- **Aussetzer:** Ein Pi am WLAN-2,4-GHz-Band hat wenig Reserven. Hier hilft LAN-Kabel oder
  `[bridge] latency = "1000:2000"`.
