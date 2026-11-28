# sonos-tool – Sonos Play:1 ohne Sonos-App

Steuert einen Sonos Play:1 im Heimnetz und spielt Musik von Mac und iPhone darauf ab:

- **AirPlay-Brücke:** Der Play:1 erscheint auf iPhone und Mac als AirPlay-Lautsprecher.
  Dafür nutzt das Tool [AirConnect](https://github.com/philippe44/AirConnect) (`airupnp`).
- **Kommandozeile:** `sonos status`, `sonos vol 30`, `sonos pause` und weitere Befehle.
- **Web-Oberfläche** fürs iPhone mit großen Buttons. Sie lässt sich zum Home-Bildschirm hinzufügen
  und ist nur im lokalen Netz erreichbar.

```
iPhone / Mac ──AirPlay──▶ airupnp (auf dem Mac) ──HTTP-Stream──▶ Play:1
iPhone-Safari ──http://<mac>:8080──▶ Web-Server (Python) ──UPnP──▶ Play:1
Terminal ──sonos …──▶ Python + SoCo ──UPnP──▶ Play:1
```

Hinweis: Der Play:1 hat weder Bluetooth noch AirPlay 2 noch Line-In. Deshalb braucht es
die Brücke. Sie empfängt AirPlay und reicht das Audio als HTTP-Stream an den Sonos weiter.

---

## Inhalt

1. [Installation](#installation)
2. [Benutzung](#benutzung)
3. [Konfiguration](#konfiguration)
4. [Dienste verwalten](#dienste-verwalten)
5. [Gut zu wissen (Grenzen)](#gut-zu-wissen-grenzen)
6. [Fehlerbehebung](#fehlerbehebung)
7. [Sicherheit](#sicherheit)
8. [Deinstallation](#deinstallation)
9. [Für Entwickler: Aufbau und Tests](#für-entwickler-aufbau-und-tests)
10. [Umzug auf einen Raspberry Pi](docs/raspberry-pi.md)
11. [Checkliste für den Test am echten Play:1](docs/test-checkliste.md)

---

## Installation

### Voraussetzungen

- Mac mit macOS 13 oder neuer, Apple Silicon oder Intel (wird automatisch erkannt)
- **Python 3.11 oder neuer von python.org**: https://www.python.org/downloads/macos/
  Nach der Installation im Finder-Fenster doppelt auf `Install Certificates.command` klicken.
- Mac, iPhone und Play:1 sind im **selben WLAN** (nicht im Gäste-WLAN).
- Homebrew und Xcode werden **nicht** gebraucht.

> Nicht `/usr/bin/python3` von macOS verwenden. Das ist nur ein Platzhalter, der das
> Installationsfenster für die Xcode-Entwicklerwerkzeuge öffnet. `install.sh` überspringt ihn.

### Installieren mit dem Installer (ohne Terminal)

1. **Python 3.11+** von [python.org](https://www.python.org/downloads/macos/) installieren (falls noch nicht da).
2. `Sonos-Tool-<Version>.dmg` öffnen → **„Sonos-Tool installieren“** doppelklicken → durchklicken.
   Die Installation läuft nur für deinen Benutzer und braucht **kein Admin-Passwort**.
   Fehlt Python, sagt der Installer das gleich am Anfang.
3. Bei den Fragen nach dem **lokalen Netzwerk** jeweils **Erlauben** klicken (siehe unten).

Der Installer macht dasselbe wie `./install.sh` (siehe nächster Abschnitt); das Protokoll steht in
`~/Library/Logs/SonosTool/installer.log`. Erneut installieren = aktualisieren, die Konfiguration
bleibt. Deinstallieren: **„Sonos-Tool deinstallieren“** aus demselben Image öffnen.

> **„Kann nicht geöffnet werden … nicht überprüft“?** Der Installer ist nicht bei Apple signiert
> (das kostet 99 €/Jahr). Auf einem anderen Mac einmal: *Systemeinstellungen → Datenschutz &
> Sicherheit* → ganz unten bei „Sonos-Tool installieren“ **„Dennoch öffnen“**.

Installer selbst bauen (nur Bordmittel von macOS): `tools/installer/build.sh` → `dist/`.

### Installieren im Terminal

Im Terminal in diesen Ordner wechseln und ausführen:

```bash
./install.sh
```

Das Skript erledigt Folgendes:

1. Es sucht Python (≥ 3.11) und legt eine eigene Umgebung an unter
   `~/Library/Application Support/SonosTool/venv`.
2. Es installiert den Befehl `sonos` nach `~/.local/bin/sonos` und nimmt den Ordner bei Bedarf in den PATH auf.
3. Es legt die Konfiguration `~/.config/sonos-tool/config.toml` an. Eine vorhandene bleibt unverändert.
4. Es lädt die neueste AirConnect-Version von GitHub und prüft die **SHA-256-Prüfsumme**.
   Verwendet wird die „static“-Variante, die ohne Homebrew/OpenSSL auskommt.
5. Es startet die AirPlay-Brücke, die Web-Oberfläche und das **Symbol in der Menüleiste** und richtet den
   **Autostart beim Login** ein (LaunchAgents).

Nach der Installation kannst du den Projektordner verschieben oder löschen: Alles Nötige liegt
an festen Orten. Ein erneutes `./install.sh` aktualisiert Programm und AirConnect.

Optionen: `--no-bridge`, `--no-web`, `--no-menubar`, `--no-start` (siehe `./install.sh --help`).

### Wichtig: Berechtigung „Lokales Netzwerk“

macOS fragt beim ersten Start, ob **„airupnp“** und **„Python“** Geräte im lokalen
Netzwerk finden dürfen. Beide Male **„Erlauben“** klicken. Ohne diese Berechtigung findet die
Brücke den Sonos nicht.

Falls du die Abfrage verpasst hast: **Systemeinstellungen → Datenschutz & Sicherheit →
Lokales Netzwerk** → „airupnp“, „Python“ und dein Terminal-Programm einschalten. Danach:

```bash
sonos bridge restart && sonos web restart
```

---

## Benutzung

### Musik per AirPlay

- **iPhone:** Kontrollzentrum öffnen, auf das AirPlay-Symbol der Musik-Kachel tippen und
  **„SONOS (AirPlay)“** wählen. Statt „SONOS“ steht dort dein Raumname.
  Alternativ in Musik, Spotify, Podcasts usw. auf das AirPlay-Symbol tippen.
- **Mac:** In der Musik-App das AirPlay-Symbol nutzen, oder für den gesamten Ton des Macs
  im Kontrollzentrum unter **Ton** „SONOS (AirPlay)“ als Ausgabe wählen.

Die Lautstärke am iPhone bzw. Mac steuert direkt den Play:1.
Etwa 30 Sekunden nach dem Start der Brücke taucht der Lautsprecher in der Liste auf.

### Kommandozeile

| Befehl | Wirkung |
|---|---|
| `sonos status` | Zustand, Lautstärke, Titel, Quelle |
| `sonos now` | nur der aktuelle Titel |
| `sonos play` / `sonos pause` / `sonos toggle` | abspielen / pausieren / umschalten |
| `sonos next` / `sonos prev` | nächster / vorheriger Titel |
| `sonos vol` | Lautstärke anzeigen |
| `sonos vol 30` | Lautstärke auf 30 |
| `sonos vol +5` / `sonos vol -5` | lauter / leiser um 5 |
| `sonos vol +` / `sonos vol -` | ein Schritt lauter / leiser (Schrittweite aus der Konfiguration) |
| `sonos mute` / `sonos unmute` | stumm / Ton an |
| `sonos eq` | Klang anzeigen (Bass, Höhen, Loudness) |
| `sonos eq bass -2` / `sonos eq treble 1` | Bass bzw. Höhen direkt setzen (-10 bis +10) |
| `sonos eq bass +` / `sonos eq treble -` | eine Stufe mehr / weniger |
| `sonos eq loudness an` / `aus` | Loudness (hebt Bass/Höhen bei leiser Wiedergabe an) |
| `sonos eq neutral` | Bass 0, Höhen 0, Loudness an |
| `sonos eq preset` | Presets mit Werten anzeigen; `sonos eq preset rock` setzt eins |
| `sonos play ~/Music/lied.mp3` | Audiodatei vom Mac abspielen (Fenster offen lassen) |
| `sonos play https://…` | Webradio- oder Audio-URL abspielen |
| `sonos discover` | alle Sonos-Geräte im Netz mit IP anzeigen |
| `sonos doctor` | **alles prüfen** und Tipps geben |
| `sonos --ip 192.168.178.25 status` | IP direkt angeben, ohne Suche |
| `sonos --help` | Hilfe |

Die Lautstärke wird nie über `[volume] max` gesetzt (Standard: 70), damit ein Tippfehler
wie `sonos vol 90` nicht die Nachbarn weckt.

### Web-Oberfläche auf dem iPhone

1. `sonos web status` zeigt die Adressen, z. B. `http://192.168.178.37:8080`
   oder `http://MacBook-Pro.local:8080`.
2. Die Adresse in **Safari** auf dem iPhone öffnen.
3. **Teilen** (Quadrat mit Pfeil) → **Zum Home-Bildschirm** → **Hinzufügen**.

Ab dann startet die Seite wie eine App im Vollbild. Sie sieht aus wie das Fenster in der
Menüleiste und kann fast dasselbe: Wiedergabe, Lautstärke, **Klang** (Bass, Höhen, Loudness,
Presets) und **AirPlay ein/aus**. Der Hintergrund nimmt die Farben des Covers an. (Mac-Ton gibt
es nur im Fenster am Mac selbst.)
Sie aktualisiert sich alle 2,5 Sekunden, solange sie geöffnet ist.

- **AirPlay-Schalter:** schaltet vom Handy aus nur die Brücke. Die Fernbedienung selbst bleibt
  erreichbar, damit man AirPlay von dort auch wieder einschalten kann.

> Tipp: Die `.local`-Adresse funktioniert auch, wenn sich die IP des Macs ändert.
> Noch stabiler wird es mit einer festen IP für den Mac im Router.

### Das Fenster in der Menüleiste

Oben rechts sitzt ein Lautsprecher-Box-Symbol: **gefüllt = an**, **nur Umriss = aus**.
Ein Klick öffnet ein Fenster im Stil des Kontrollzentrums (Klick daneben schließt es):

```
┌─────────────────────────────────────┐
│ ● SONOS · spielt         AirPlay [━◯]│  Ein/Aus der Brücke (monochrom)
│ [Cover] Titel                        │
│         Interpret                    │
│         Quelle                       │
│          ⏮      ⏯      ⏭             │
│ 🔈 ━━━━━━━━●━━━━━━━━━━━━━━━━━━   13  │  Lautstärke (live)
│ Klang                                │
│ Bass   ━━━━━━━━━━━━●━━━━━━━━━   +4  │  -10 … +10
│ Höhen  ━━━━━━━━━━━●━━━━━━━━━━   +1  │
│ Loudness [━◯]       [Rock          ⌄]│  Klang-Presets
│ Mac-Ton · MacBook Pro  [Auf Play:1 …]│
│    📱       📺       📄       …       │  iPhone · Fire-TV · Logs · Mehr
└─────────────────────────────────────┘
```

- **Farben aus dem Cover:** Die Hauptfarben des Covers laufen als weicher Verlauf in den
  Hintergrund und gleiten bei jedem Titelwechsel über. Ohne Cover bleibt er neutral.
- **Kein Warten beim Öffnen:** Das Fenster zoomt sofort auf. Sind die Daten älter als ein paar
  Sekunden, stehen kurz Platzhalter da, und Titel und Cover blenden nach ca. 0,2 s weich ein.
- **Sparsam:** Bei geschlossenem Fenster fragt das Tool den Lautsprecher gar nicht ab – nur alle
  60 s lokal, ob die Brücke läuft (fürs Symbol). Offen aktualisiert es alle 3 s.
- **Klang-Presets:** Neutral, Rock, Pop, Hip-Hop, Elektronisch, Jazz, Klassik, Akustik,
  Sprache / Podcast, Bass-Boost. Bei der Auswahl gleiten Bass- und Höhen-Regler auf die Werte;
  verschiebt man selbst einen Regler, steht dort „Benutzerdefiniert“. Loudness bleibt unberührt.
- **Mac-Ton:** „Auf Play:1 …“ öffnet die Ton-Einstellungen; dort „SONOS (AirPlay)“ anklicken.
  Läuft der Ton schon dort, heißt der Knopf „Zum MacBook“ und schaltet sofort zurück.
- Unter **…**: Symbol ausblenden (bis zum nächsten Login).

**„Aus“ bleibt aus**, auch nach einem Neustart, bis du wieder einschaltest. „SONOS (AirPlay)“
verschwindet dann vom iPhone. Der Befehl `sonos` im Terminal und Spotify Connect funktionieren
unabhängig davon immer.

Dasselbe im Terminal: `sonos on`, `sonos off`, `sonos power` (Zustand), `sonos power toggle`,
`sonos mac-audio` (Mac-Ton anzeigen), `sonos mac-audio play1`, `sonos mac-audio mac`.

> **Warum „Mac-Ton auf Play:1“ einen Klick braucht:** macOS lässt fremde Programme die Ausgabe
> nicht auf ein AirPlay-Ziel umstellen. AirPlay-Ziele sind über die öffentliche Audio-Schnittstelle
> nicht wählbar, und Apples AirPlay-Schnittstelle verlangt eine Sonderfreigabe von Apple.
> Vollautomatisch ginge es nur, wenn man Python die Berechtigung „Bedienungshilfen“ gibt; darauf
> verzichtet das Tool bewusst. Zurück auf die eingebauten Lautsprecher geht dagegen ohne Klick.
Das Symbol selbst: `sonos menubar start | stop | disable`.

### Ein/Aus im Kontrollzentrum oder per Siri (Kurzbefehl)

Eigene Kontrollzentrum-Symbole bräuchten Xcode. Über einen Kurzbefehl geht es trotzdem:

1. App **Kurzbefehle** öffnen → **Einstellungen → Erweitert** → **„Ausführen von Skripts erlauben“** einschalten.
2. Neuen Kurzbefehl anlegen (**+**), Name: **Sonos an/aus**.
3. Aktion **„Shell-Skript ausführen“** hinzufügen, Inhalt:
   ```bash
   ~/.local/bin/sonos power toggle
   ```
4. Optional die Aktion **„Mitteilung anzeigen“** dahinter, mit der Variablen *Shell-Skript-Ergebnis*.
   Dann siehst du „Sonos-Tool ist jetzt an/aus“.
5. **Ins Kontrollzentrum:** Kontrollzentrum öffnen → ganz unten **„Steuerelemente bearbeiten“**
   → **Kurzbefehle** → „Sonos an/aus“ wählen (macOS 26). Bei älteren Versionen im Kurzbefehl
   unter *Details* **„In Menüleiste anheften“** wählen.
6. Per **Siri**: „Sonos an aus“.

### Fernbedienung auf dem Fernseher (Fire TV)

Eine eigene, schlanke Seite für den Fernseher, bedienbar mit der Fire-TV-Fernbedienung.
Sie ist auf 16:9 ausgelegt, hat große Felder und eine Schrift, die man vom Sofa aus lesen kann.

1. `sonos web status` zeigt unter „Fire TV“ die Adresse, z. B. `http://192.168.178.37:8080/tv`.
2. Auf dem Fire TV den **Silk-Browser** öffnen (ggf. aus dem Amazon Appstore installieren)
   und die Adresse eingeben. **Die IP-Adresse verwenden, nicht den `.local`-Namen**, den
   Android-Browser meist nicht auflösen.
3. Als Lesezeichen speichern (Menütaste ☰ → Lesezeichen hinzufügen).

Bedienung:

| Taste | Wirkung |
|---|---|
| Pfeiltasten | Feld wählen |
| Mitte / OK | ausgewähltes Feld auslösen |
| ⏯ Play/Pause | Play/Pause, egal welches Feld ausgewählt ist |
| ⏪ / ⏩ | vorheriger / nächster Titel |

> Damit die Adresse dauerhaft stimmt, gib dem **Mac in der FRITZ!Box eine feste IP**:
> *Heimnetz → Netzwerk → (dein Mac) → „Diesem Netzwerkgerät immer die gleiche
> IPv4-Adresse zuweisen“*.

Ton **vom** Fire TV lässt sich nicht über den Play:1 abspielen. Der Play:1 hat keinen passenden
Eingang, und über einen Stream käme der Ton rund 1,5 Sekunden nach dem Bild. Musik geht trotzdem:
Die Spotify-App auf dem Fire TV spielt per Spotify Connect direkt auf dem Play:1.

### Von Windows und Android abspielen

Die Brücke spricht nur AirPlay (das „klassische“ AirPlay 1). Windows und Android können es
nicht von Haus aus, kommen aber trotzdem auf den Play:1:

| Was | Windows | Android | Mac nötig? |
|---|---|---|---|
| **Spotify Connect** (Spotify-App → Geräte → Play:1) | ✔ | ✔ | nein |
| **Steuern** über die Web-App bzw. `/tv` (Browser) | ✔ | ✔ | ja |
| **Eigene Musikdateien** per DLNA/UPnP (z. B. BubbleUPnP) | – | ✔ | nein |
| **Ganzer PC-Ton per AirPlay-Sender → Brücke** (z. B. TuneBlade) | ✔ | – | ja |
| **Ganzer PC-Ton direkt an Sonos** (RoomRelay, ohne Brücke) | ✔ | – | nein |

**Windows – ganzer Ton über die Brücke:** Ein AirPlay-Sender wie **TuneBlade** (Testversion
gratis, Vollversion einmalig ca. 10 $) schickt den kompletten Windows-Ton per AirPlay. Mac und
Brücke müssen laufen; dann erscheint **„SONOS (AirPlay)“** in TuneBlade wie auf dem iPhone:

1. TuneBlade installieren und starten (Windows-PC im selben WLAN wie der Mac).
2. In der Liste bei **„SONOS (AirPlay)“** auf **Verbinden** klicken.
3. Windows-Ton läuft jetzt über den Play:1. Startlautstärke (`airplay_start`) und Rauschschutz
   gelten auch hier.

Hinweise: Rechne mit gut 2 s Verzögerung (für Musik ok, für Videos/Spiele nicht). TuneBlade wird
seit Jahren kaum weiterentwickelt; **Airfoil für Windows** gibt es nicht mehr. Getestet ist dieser
Weg mit dem Tool nicht (kein Windows-PC vorhanden) – technisch ist es dasselbe wie AirPlay vom iPhone.

**Windows – ganzer Ton direkt an Sonos, ohne Mac:** Das quelloffene **RoomRelay**
(github.com/guicn555/RoomRelay) schickt den Windows-Ton ohne Umweg über das Heimnetz an Sonos.
Laut Nutzerberichten mit einigen Sekunden Verzögerung und teils leichtem Knistern; ob es mit dem
Play:1 läuft, ist nicht belegt.

**Android:** Googles Gegenstück zu AirPlay (Google Cast/Chromecast) versteht der Play:1 nicht,
und eine Brücke von Google Cast zu Sonos gibt es nicht. Am besten **Spotify Connect**; für eigene
Musikdateien eine DLNA-App wie **BubbleUPnP** (spielt direkt auf den Play:1). Den kompletten
Handy-Ton können nur Spezial-Apps (z. B. AirMusic) – kostenpflichtig, je nach Android-Version
eingeschränkt und mit spürbarer Verzögerung.

---

## Konfiguration

Datei: `~/.config/sonos-tool/config.toml`. Alle Einstellungen sind dort kommentiert.
`sonos config` zeigt die aktuellen Werte.

| Abschnitt | Einstellung | Bedeutung |
|---|---|---|
| `[speaker]` | `name` | Raumname, falls mehrere Sonos im Netz sind |
| | `ip` | Fallback-IP, wenn die automatische Suche nichts findet |
| | `prefer_ip` | `true` = gar nicht suchen, immer `ip` verwenden (schneller) |
| `[volume]` | `max`, `step`, `airplay_start`, `airplay_max` | Obergrenze und Schrittweite. `airplay_start`: Bei jeder neuen AirPlay-Verbindung startet der Play:1 mit dieser Lautstärke statt mit der von iPhone/Mac (0 = aus); danach regeln iPhone/Mac wie gewohnt. `airplay_max` (Standard 100): volle iPhone/Mac-Lautstärke = dieser Wert am Play:1 |
| `[web]` | `port` | Port der Web-Oberfläche (Standard 8080) |
| `[bridge]` | `latency` | Puffer in ms `AirPlay:Stille` (Standard `500:300`). Stottert der Anfang: `500:1000`; allgemeine Aussetzer: `1000:2000` |
| | `stream_type` | `track` (Standard, Start in ca. 1,5 s) oder `broadcast` (ca. 3–4 s) |
| | `guard` | Rauschschutz, Standard `true` – für `track` + `wav` Pflicht (siehe unten) |
| | `codec` | `wav` (Standard: verlustfrei, schneller Start), `aac:256` / `mp3:320` (mit Titelanzeige). **Nicht `flac`:** Der Play:1 puffert dann über 10 s. |
| | `name_format` | Name in der AirPlay-Liste, `%s` = Raumname |

Danach neu starten: `sonos bridge restart` bzw. `sonos web restart`.

**Feste IP für den Play:1:** In der FRITZ!Box unter *Heimnetz → Netzwerk → (Play:1) →
„Diesem Netzwerkgerät immer die gleiche IPv4-Adresse zuweisen“*. Danach in der Konfiguration
`ip = "192.168.178.25"` eintragen. So klappt die Steuerung auch, wenn die automatische Suche
blockiert ist.

So sucht das Tool den Lautsprecher:
1. automatische Suche (SSDP-Multicast)
2. IP aus der Konfiguration
3. zuletzt erfolgreich benutzte IP
4. direkter Scan des Subnetzes

---

## Dienste verwalten

| | AirPlay-Brücke | Web-Oberfläche |
|---|---|---|
| Starten und Autostart einrichten | `sonos bridge start` | `sonos web start` |
| Stoppen (bis zum nächsten Login) | `sonos bridge stop` | `sonos web stop` |
| Neu starten | `sonos bridge restart` | `sonos web restart` |
| Status | `sonos bridge status` | `sonos web status` |
| Log anzeigen | `sonos bridge logs` | `sonos web logs` |
| Autostart dauerhaft entfernen | `sonos bridge disable` | `sonos web disable` |
| AirConnect aktualisieren | `sonos bridge install` | – |

Logs liegen in `~/Library/Logs/SonosTool/`. Die LaunchAgents heißen
`local.sonos-tool.bridge`, `local.sonos-tool.web` und `local.sonos-tool.menubar`
(in `~/Library/LaunchAgents/`).
Stürzt ein Dienst ab, startet launchd ihn nach 10 Sekunden neu.

---

## Mac-Ton auf den Play:1

**Warum nur über die Ton-Einstellungen?** Getestet (macOS 26.1) und verworfen:
- *Apples AirPlay-Auswahl im Fenster* (AVRoutePickerView): zeigt die Geräte, ignoriert in fremden
  Programmen aber die Auswahl.
- *Direkt über CoreAudio*: „SONOS (AirPlay)“ lässt sich als Ausgabe setzen, macOS baut die
  AirPlay-Verbindung dann aber nicht auf – der Mac bleibt stumm.
- *Apples AirPlay-Schnittstelle* (AVOutputContext): nur für Apple-eigene Programme freigegeben.


## Titel und Cover bei AirPlay

| Woher kommt der Ton? | Was angezeigt wird |
|---|---|
| **Mac** – Spotify oder Musik | Titel, Interpret, Album **und Cover** |
| **Mac** – Safari, Chrome, Firefox, Podcasts, … | Titel (z. B. YouTube-Videotitel), Interpret/Kanal, Cover, falls die Seite eins anbietet |
| **Mac** – Quelle, die macOS nicht kennt | „Wiedergabe vom Mac“ |
| **iPhone/iPad** | Titel und Interpret, wenn das Gerät sie mitschickt, sonst „Wiedergabe vom iPhone“ (ohne Cover) |
| Spotify Connect / Radio direkt am Play:1 | wie vom Play:1 gemeldet, mit Cover |

So funktioniert es auf dem Mac: Das Tool fragt dieselbe „Läuft gerade“-Information ab, die macOS im
Kontrollzentrum zeigt. Seit macOS 15.4 beantwortet macOS das nur Apple-eigenen Programmen, deshalb
läuft die Abfrage über das mitgelieferte `/usr/bin/perl` (nur lesend, keine Berechtigung nötig).
Sollte Apple das per Update ändern, fällt das Tool automatisch zurück auf Spotify und Musik.

Cover von Spotify bzw. Musik holt das Tool direkt aus der App. Beim ersten Mal fragt macOS:
**„Python“ möchte „Spotify“ (bzw. „Musik“) steuern** → **OK**. Verpasst? *Systemeinstellungen →
Datenschutz & Sicherheit → Automation → Python* → Spotify/Musik einschalten.

## Beste Tonqualität

- **Die Übertragung ist verlustfrei:** AirPlay liefert ALAC mit 16 Bit/44,1 kHz (CD-Qualität), die
  Brücke gibt das unkomprimiert als WAV an den Play:1 weiter. Mehr überträgt AirPlay nicht, und mehr
  gibt der Play:1 nicht wieder.
- **Klang:** `sonos eq` bzw. Menü → Klang. Am unverfälschtesten ist `sonos eq neutral`
  (Bass 0, Höhen 0). Loudness ist bei leiser Wiedergabe sinnvoll.
- **Trueplay** (Raumeinmessung mit dem iPhone-Mikrofon) bringt oft am meisten. Es geht nur einmalig
  über die Sonos-App; danach braucht man sie nicht mehr.
- **Spotify:** In der Spotify-App den Play:1 direkt wählen (Spotify Connect). Dann holt er die
  Musik selbst, ohne Umweg über iPhone und Brücke.
- **Stabilität:** Der Play:1 funkt nur auf 2,4 GHz. Ein **LAN-Kabel** am Play:1 verhindert Aussetzer
  zuverlässig; alternativ in der FRITZ!Box den 2,4-GHz-Kanal wechseln.

## Gut zu wissen (Grenzen)

- **Verzögerung von etwa 1,5 Sekunden** bei Start, Pause und Skip. Die Brücke puffert, damit es nicht stottert.
  Die Lautstärke reagiert sofort. Pausierst du am iPhone, beendet iOS die AirPlay-Verbindung;
  beim Weiterspielen startet der Stream neu, daher die kurze Wartezeit. Für Musik ist
  das egal. **Für Videos ist es ungeeignet:** Bild und Ton laufen nicht synchron, und das lässt sich
  technisch nicht beheben (AirPlay → HTTP-Umwandlung).
- **Pause in der Sonos-Steuerung bei AirPlay:** `sonos pause` bzw. Pause in der Web-Oberfläche
  pausiert das iPhone bzw. den Mac. **Fortsetzen geht dann nur am iPhone/Mac.** Diese Einschränkung
  kommt von AirConnect. Gleiches gilt für Weiter/Zurück.
- **Kein Titel bei AirPlay mit WAV:** Beim Standard `codec = "wav"` zeigt der Sonos keine Titelinfos.
  Wer Titel und Interpret in `sonos status` und der Web-Oberfläche sehen will, stellt
  `codec = "aac:256"` ein (etwas geringere Qualität).
- **Der Mac muss laufen.** Schläft der Mac, verschwindet „SONOS (AirPlay)“ aus der Liste.
  Damit er wach bleibt: *Systemeinstellungen → Batterie → Optionen → „Automatischen
  Ruhezustand verhindern, wenn der Bildschirm ausgeschaltet ist“* (gilt am Netzteil). Ohne Mac-Dauerbetrieb siehe
  [Raspberry Pi](docs/raspberry-pi.md).
- **Spotify Connect** funktioniert weiterhin direkt aus der Spotify-App, ganz ohne Brücke.
  `sonos status` zeigt dann „Spotify Connect“ als Quelle, Weiter/Zurück geht.
- **Firmware-Updates** des Play:1 laufen weiterhin nur über die Sonos-App.

---

## Fehlerbehebung

**Erster Schritt immer:** `sonos doctor`. Es prüft Netzwerk, Lautsprecher, Brücke und
Web-Oberfläche und nennt konkrete Tipps.

### „Play:1 erscheint nicht in AirPlay“

1. `sonos bridge status` ausführen:
   - *„Läuft: nein“* → `sonos bridge start`, dann `sonos bridge logs` ansehen.
   - *„Kein Gerät der Brücke sichtbar“* → 30–60 Sekunden warten. AirConnect sucht alle 30 s.
   - *„No route to host“ im Log* → Berechtigung **Lokales Netzwerk** fehlt (siehe oben).
2. Wird der Sonos überhaupt gefunden? `sonos discover`. Falls nicht, siehe
   „Kein Sonos-Lautsprecher gefunden“.
3. iPhone und Mac im **selben WLAN**? Viele Router haben ein Gäste-WLAN, das Geräte trennt.
4. **WLAN-Isolation / AP-Isolation** im Router ausschalten. In der FRITZ!Box steht das unter
   *WLAN → Gastzugang* bzw. *„WLAN-Geräte dürfen untereinander kommunizieren“*.
5. **Mesh-Systeme und Repeater** blockieren manchmal Multicast/Bonjour. In dem Fall hilft es,
   Mac und Play:1 testweise mit demselben Zugangspunkt zu verbinden.
6. Bluetooth/WLAN am iPhone kurz aus- und einschalten. Das leert die AirPlay-Liste.
7. **Zwei Brücken gleichzeitig** (z. B. Mac und Raspberry Pi) erzeugen doppelte Einträge und
   Störungen. Es darf nur eine laufen. Läuft sie auf dem Pi, am Mac einmal
   `sonos bridge remote sonospi.local` – dann schaltet die Menüleiste den Pi und startet keine zweite.

### „Kein Sonos-Lautsprecher gefunden“

- Ist der Play:1 an? Die Status-LED leuchtet weiß oder ist aus, wenn das in der App eingestellt
  ist. Orange blinkend bedeutet keine Verbindung zum Netz.
- Berechtigung **Lokales Netzwerk** für das Terminal-Programm (Terminal, iTerm …) bzw. „Python“ erlauben.
- IP des Play:1 im Router nachsehen und als Fallback eintragen:
  `~/.config/sonos-tool/config.toml` → `[speaker] ip = "…"`.
  Oder einmalig testen: `sonos --ip 192.168.178.25 status`.
- *„antwortet nicht“* trotz richtiger IP: Play:1 kurz vom Strom trennen.

### macOS-Firewall

Unter *Systemeinstellungen → Netzwerk → Firewall*:
- Ist sie **an**, fragt macOS beim ersten Start, ob „airupnp“ bzw. „Python“ eingehende
  Verbindungen annehmen dürfen. Beide **erlauben**. Der Play:1 holt sich den Ton per HTTP vom Mac,
  und das iPhone ruft die Web-Oberfläche auf.
- Verpasst? *Firewall → Optionen…* → „airupnp“ und „Python“ auf „Eingehende Verbindungen erlauben“ stellen.
- **„Alle eingehenden Verbindungen blockieren“** darf nicht aktiv sein.
- Tipp: Die Pfade stehen in `sonos bridge status` bzw. lauten
  `~/Library/Application Support/SonosTool/bin/airupnp` und
  `/Library/Frameworks/Python.framework/Versions/3.x/Resources/Python.app`.

### Web-Oberfläche vom iPhone nicht erreichbar

- `sonos web status`: Läuft sie? Welche Adresse?
- Auf dem Mac selbst `http://localhost:8080` öffnen. Klappt das, liegt es am Netz bzw. an der Firewall.
- Das iPhone darf nicht im Mobilfunknetz oder im Gäste-WLAN sein.
- *„Port 8080 ist schon belegt“*: In der Konfiguration `[web] port = 8090` setzen,
  dann `sonos web restart`.
- *„Nur aus dem lokalen Netz erreichbar“*: Die Anfrage kam nicht aus dem Heimnetz, z. B. über VPN.

### Ton kommt erst nach 10 Sekunden oder später

Das passiert mit `codec = "flac"`: Der Play:1 füllt dann einen großen Puffer, bevor er spielt.
Gemessen wurden 11–13 Sekunden, mit WAV dagegen unter 2 Sekunden. Abhilfe:
`[bridge] codec = "wav"` (Standard), dann `sonos bridge restart`. Prüfen mit
`sonos bridge logs`: Die Zeilen `setURI …stream-N.wav` und `uPNP playing` sollten nur
2–3 Sekunden auseinanderliegen.

### Plötzlich lautes, übersteuertes Rauschen / kurze Lücke von ca. 3 Sekunden

**Ursache:** Im schnellen Modus (`track` + `wav`) setzt der Play:1 nach einem kurzen
WLAN-Aussetzer den Stream an einer Byte-Position fort. Passt sie nicht zu den
4-Byte-Abtastwerten (im Log: `Content-Range: bytes …`), liest er alles verschoben → Rauschen.

**Rauschschutz (`guard = true`, Standard):** Die Brücke läuft unter Aufsicht des Tools
(`sonos bridge run`), das jede Zeile von AirConnect sofort mitliest. Erkennt es eine schiefe
Fortsetzung, schaltet es den Play:1 stumm, solange er noch puffert, lässt ihn den Stream sauber
neu abrufen und hebt die Stummschaltung wieder auf. Du hörst dann eine Lücke von ca. 3 Sekunden
statt Rauschen. Im Log steht „sonos-tool: Schiefes Fortsetzen erkannt …“.

**Falls es trotzdem einmal rauscht:** im Menü die AirPlay-Brücke aus- und wieder einschalten und
`sonos bridge logs` ansehen. Ganz ohne Risiko (aber mit ca. 3–4 s Start) geht
`stream_type = "broadcast"`. Am zuverlässigsten: **LAN-Kabel am Play:1**, dann gibt es kaum
Aussetzer.

### Aussetzer / Stottern

- In der Konfiguration `[bridge] latency = "1000:2000"` setzen (bei starken Problemen `"1500:3000"`), dann `sonos bridge restart`.
- WLAN-Empfang des Play:1 verbessern oder ihn per LAN-Kabel anschließen.
- Bei Klickgeräuschen nach langer Wiedergabe: Die Ursache ist die Zeitkorrektur
  von AirConnect (siehe AirConnect-README, Option `-r`).

### „Programm kann nicht geöffnet werden“ / Gatekeeper

AirConnect wird per `curl` geladen und hat daher kein Quarantäne-Attribut. Falls macOS
trotzdem warnt: *Systemeinstellungen → Datenschutz & Sicherheit → „Trotzdem öffnen“*, oder
`xattr -d com.apple.quarantine ~/Library/Application\ Support/SonosTool/bin/airupnp`.

### Fenster „Befehlszeilen-Entwicklerwerkzeuge installieren“

Es erscheint, wenn irgendwo `/usr/bin/python3`, `git`, `otool` o. Ä. aufgerufen wird. Für dieses
Tool wird das nicht gebraucht: Fenster schließen. Meldet es *„…nicht auf dem
Softwareupdate-Server verfügbar“*, ist das ein Problem bei Apple und hier ohne Belang.

---

## Sicherheit

- Die Web-Oberfläche lauscht nur auf **IPv4** und beantwortet nur Anfragen aus **privaten
  Netzen** (192.168.x.x, 10.x.x.x, 172.16–31.x.x, 169.254.x.x, localhost). Alles andere wird
  mit 403 abgelehnt.
- Aus dem Internet ist sie ohnehin nur erreichbar, wenn man im Router eine
  **Portweiterleitung** für Port 8080 einrichtet. **Das bitte nicht tun.**
- Schutz gegen bösartige Webseiten, die im Browser eines Heimnetz-Geräts laufen: Der Host-Name
  wird geprüft (gegen DNS-Rebinding), und Befehle brauchen einen eigenen HTTP-Header (gegen CSRF).
- Gegen Lahmlegen: Halb gesendete Anfragen werden nach 15 s geschlossen, mehr als 64
  gleichzeitige Verbindungen sofort abgewiesen.
- Es gibt kein Passwort: Jeder im WLAN kann Lautstärke, Klang und Wiedergabe steuern, AirPlay
  aus- und einschalten und sieht, was
  gerade läuft (auch Titel vom Mac, z. B. YouTube-Videotitel aus Safari). Das geht mit der
  Sonos-App aber genauso. Gäste deshalb ins **Gäste-WLAN** der FRITZ!Box.
- In **fremden WLANs** (Café, Hotel) läuft die Web-Oberfläche weiter. Dort findet sie keinen
  Play:1, andere Gäste könnten aber das Cover sehen, das gerade auf dem Mac läuft. Wer das nicht
  möchte: `sonos web stop` (bzw. über das Menü ausschalten).
- AirConnect wird nur von GitHub geladen und per SHA-256-Prüfsumme verifiziert.

---

## Deinstallation

```bash
./uninstall.sh
```

Das entfernt Dienste, Autostart, Programm, AirConnect und Logs. Die Konfiguration bleibt erhalten;
mit `./uninstall.sh --all` wird auch sie gelöscht.

---

## Für Entwickler: Aufbau und Tests

```
sonos-tool/
├─ install.sh / uninstall.sh
├─ config.example.toml          Vorlage für ~/.config/sonos-tool/config.toml
├─ pyproject.toml               einzige Abhängigkeit: soco
├─ src/sonos_tool/
│  ├─ cli.py                    Befehl `sonos`
│  ├─ speaker.py                Suche, Steuerung, deutsche Fehlermeldungen (SoCo)
│  ├─ bridge.py                 AirConnect laden/prüfen, Aufsicht (`bridge run`), Status
│  ├─ guard.py                  Rauschschutz bei schiefem Fortsetzen
│  ├─ service.py                launchd (macOS) / systemd --user (Linux)
│  ├─ web.py                    Web-Server mit LAN-Zugriffsschutz
│  ├─ media.py                  `sonos play <datei|URL>`
│  ├─ power.py                  Ein/Aus (Brücke + Web gemeinsam)
│  ├─ menubar.py                Symbol in der Menüleiste (rumps)
│  ├─ macaudio.py               Mac-Tonausgabe anzeigen/zurückschalten (CoreAudio)
│  ├─ config.py, paths.py, errors.py
│  └─ static/                   index.html (iPhone), tv.html (Fire TV), Manifest, Icons
├─ tools/make_icons.py          erzeugt die App-Icons
├─ tools/installer/build.sh     baut Mac-Installer (.pkg/.dmg) und aktualisiert site/
├─ tools/site/build.py          Webseite: Linux-Paket, iPhone-Vorschau, Versionsangaben
├─ site/                        Download- und Spendenseite (GitHub Pages)
├─ .github/workflows/pages.yml  veröffentlicht site/ bei jedem Push auf main
├─ tests/                       Tests ohne Hardware (simulierter Lautsprecher)
└─ docs/                        Raspberry Pi, Test-Checkliste
```

Tests ausführen (nach `install.sh`):

```bash
~/Library/Application\ Support/SonosTool/venv/bin/python -m unittest discover -s tests -v
```

Web-Oberfläche im Vordergrund starten (zum Ausprobieren): `sonos web run`.

### Webseite (Download und Spenden)

`site/` ist eine fertige, statische Webseite: Download für Mac (`Sonos-Tool.dmg`) und Linux
(`sonos-tool-linux.tar.gz`), Anleitung für Mac, Raspberry Pi und Server, Spendenbereich und eine
Vorschau zum Anfassen. Die iPhone-Vorschau ist die echte `static/index.html` mit einem
Beispiel-Lautsprecher (`site/demo/store.js`); das Menüleisten-Fenster ist in
`site/demo/menubar.js` nachgebaut (Maße aus `popover_ui.py`).

- **Neu bauen:** `tools/installer/build.sh` (Mac-Installer + Webseite) oder nur
  `python3 tools/site/build.py` (Linux-Paket, iPhone-Vorschau, Versionsangaben).
- **Spendenlinks, Impressum, GitHub:** oben in `site/index.html` im Block `window.SITE`.
- **Schriften** liegen in `site/fonts/` (SIL Open Font License, Lizenztexte daneben). Die Seite lädt
  nichts von Google oder anderen fremden Servern.
- **Veröffentlichen:** Repository auf GitHub, dann *Settings → Pages → Source: GitHub Actions*.
  Jeder Push auf `main`, der `site/` ändert, stellt die Seite neu online
  (`https://<name>.github.io/<repo>/`).
- **Lokal ansehen:** `python3 -m http.server -d site 8000` → http://localhost:8000

## Lizenz

Sonos-Tool steht unter der [MIT-Lizenz](LICENSE): nutzen, ändern und weitergeben erlaubt,
solange Lizenz und Copyright-Hinweis erhalten bleiben.

AirConnect ist ein eigenständiges Open-Source-Projekt von philippe44 (MIT-Lizenz).
SoCo: https://github.com/SoCo/SoCo (MIT-Lizenz).
