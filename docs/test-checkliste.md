# Checkliste: Test am echten Play:1

Hake die Punkte nacheinander ab. Klappt etwas nicht, steht der passende Tipp im
README unter **Fehlerbehebung**, und `sonos doctor` zeigt den Gesamtzustand.

## Bereits bei der Entwicklung geprüft (27.11.2026)

Diese Tests liefen auf deinem Mac in einem Testordner, nur lesend am Play:1:

- [x] `sonos discover` findet „SONOS“, Play:1, 192.168.178.25
- [x] `sonos status` zeigt Zustand, Lautstärke und Quelle (Spotify Connect), Antwort < 1 s
- [x] AirConnect 1.12.4 lädt, die Prüfsumme stimmt, es läuft nativ auf Apple Silicon (M5)
- [x] Die Brücke meldet „SONOS (AirPlay)“ per Bonjour im Netz, bei 0 % CPU im Leerlauf
- [x] Die Web-Oberfläche zeigt Live-Daten vom Play:1, auch über die WLAN-IP des Macs
- [x] launchd-Start/Stopp/Neustart funktioniert (mit einem Test-Dienst geprüft)

**Nicht getestet, weil das deine Zustimmung bzw. deine Geräte braucht:** Ton abspielen,
Lautstärke ändern, Bedienung vom iPhone, Autostart nach echtem Login.

---

## A. Installation (Mac)

- [ ] 1. Terminal öffnen, in den Projektordner wechseln: `cd <pfad>/sonos-tool`
- [ ] 2. `./install.sh` ausführen. Am Ende muss „5/5 Fertig“ stehen.
- [ ] 3. Erscheinen Abfragen wie *„airupnp möchte Geräte im lokalen Netzwerk finden“* bzw. dasselbe für Python, jeweils **Erlauben** klicken.
- [ ] 4. Falls die Firewall an ist: eingehende Verbindungen für airupnp und Python **erlauben**.
- [ ] 5. **Neues** Terminal-Fenster öffnen, damit der Befehl `sonos` gefunden wird.
- [ ] 6. `sonos doctor` meldet „✓ Alles in Ordnung“.

## B. Steuerung per Kommandozeile

Lautstärke vorher am Play:1 niedrig lassen.

- [ ] 7. `sonos status` zeigt Name, Modell „Sonos Play:1“, IP und Lautstärke.
- [ ] 8. `sonos vol 15`: Der Play:1 wird hörbar auf 15 gestellt, die Ausgabe lautet „Lautstärke: 15“.
- [ ] 9. `sonos vol +5`, dann `sonos vol -`: zurück auf 15.
- [ ] 10. `sonos vol 95` bleibt bei 70 stehen und zeigt einen Hinweis aufs Maximum.
- [ ] 11. `sonos mute`: stumm. `sonos unmute`: Ton wieder an.
- [ ] 12. In Spotify (Connect) etwas auf dem Play:1 starten. Dann `sonos pause`, `sonos play`, `sonos next`, `sonos now`.
- [ ] 13. Fehlerfall: `sonos --ip 192.168.178.250 status` (falsche IP) zeigt eine verständliche Meldung „antwortet nicht“.

## C. AirPlay vom iPhone

- [ ] 14. `sonos bridge status` zeigt „Läuft: ja“ und „SONOS (AirPlay)“ unter „AirPlay-Geräte im Netz“.
- [ ] 15. iPhone: Kontrollzentrum → AirPlay-Symbol. **„SONOS (AirPlay)“** ist in der Liste.
- [ ] 16. Auswählen und Musik starten (Apple Music, Spotify, Podcast). Nach 1–2 s kommt Ton aus dem Play:1.
- [ ] 17. Die Lautstärketasten am iPhone ändern die Lautstärke am Play:1. Gegenprobe: `sonos vol`.
- [ ] 18. Pause/Play am iPhone funktioniert.
- [ ] 19. 10 Minuten durchlaufen lassen: keine Aussetzer. Wenn doch: `latency = "1000:2000"` (README).
- [ ] 20. Optional für Titelanzeige: `codec = "aac:256"` einstellen, `sonos bridge restart`, dann zeigt `sonos now` den Titel.

## D. AirPlay vom Mac

- [ ] 21. In der Musik-App das AirPlay-Symbol wählen, dann „SONOS (AirPlay)“. Der Ton kommt aus dem Play:1.
- [ ] 22. Alternativ Kontrollzentrum → Ton → „SONOS (AirPlay)“. Dann läuft der gesamte Mac-Ton über den Play:1.
- [ ] 23. Danach den Ton wieder auf die Mac-Lautsprecher zurückstellen.
- [ ] 24. Optional: `sonos play ~/Music/<eine-datei>.mp3` spielt die Datei direkt, ohne AirPlay.

## E. Web-Oberfläche auf dem iPhone

- [ ] 25. `sonos web status` notieren, z. B. `http://MacBook-Pro.local:8080`.
- [ ] 26. Die Adresse in Safari auf dem iPhone öffnen: Raumname, Zustand und Lautstärke werden angezeigt.
- [ ] 27. Play/Pause, Lauter/Leiser, Regler und Stumm ausprobieren. Der Play:1 reagiert sofort.
- [ ] 28. Teilen → **Zum Home-Bildschirm**. Das Icon antippen: Die Seite öffnet sich im Vollbild ohne Safari-Leiste.
- [ ] 29. Fehlerfall: `sonos web stop` am Mac. Die Seite zeigt nach wenigen Sekunden „Mac nicht erreichbar“. Mit `sonos web start` geht es wieder, dann „Erneut versuchen“ antippen.
- [ ] 30. Kontrolle „nur lokal“: Am iPhone WLAN aus (Mobilfunk) → die Seite ist **nicht** erreichbar.

## E2. Fernbedienung auf dem Fire TV

- [ ] 30a. `sonos web status` zeigt die Fire-TV-Adresse, z. B. `http://192.168.178.37:8080/tv`.
- [ ] 30b. Auf dem Fire TV im Silk-Browser öffnen. Raumname, Titel und Lautstärke erscheinen.
- [ ] 30c. Mit den Pfeiltasten wandert die weiße Markierung zwischen den 6 Feldern.
- [ ] 30d. OK auf „Lauter“ macht den Play:1 lauter, OK auf „Pause“ pausiert.
- [ ] 30e. Die ⏯-Taste der Fernbedienung schaltet Play/Pause um, egal welches Feld markiert ist.
- [ ] 30f. Als Lesezeichen speichern und nach einem Neustart des Fire TV wieder öffnen.

## E3. Ein/Aus-Schalter in der Menüleiste

- [ ] 30g. Oben rechts in der Menüleiste ist eine gefüllte Lautsprecher-Box (= an). Im Dock erscheint **kein** Python-Symbol.
- [ ] 30h. Klick aufs Symbol: Das Menü zeigt „Sonos-Tool: an“ und den Play:1 mit Lautstärke.
- [ ] 30i. „Ausschalten“: Nach wenigen Sekunden zeigt das Symbol nur noch den Umriss, „SONOS (AirPlay)“ verschwindet vom iPhone (bis zu 1 min).
- [ ] 30j. „Einschalten“: Das Symbol ist wieder gefüllt, „SONOS (AirPlay)“ ist wieder da.
- [ ] 30k. Ausschalten, Mac neu starten: Das Tool bleibt aus. Danach wieder einschalten.
- [ ] 30k2. Fenster → „Auf Play:1 …“: Die Ton-Einstellungen öffnen sich. „SONOS (AirPlay)“ anklicken, dann kommt der Mac-Ton aus dem Play:1.
- [ ] 30k4. Menü → „Mac-Ton zurück auf MacBook“: Der Ton kommt sofort wieder aus dem MacBook.
- [ ] 30k5. `sonos eq` zeigt Bass, Höhen und Loudness. Menü → Klang: Den Bass-Regler ziehen – der Wert darüber ändert sich live, der Klang nach Bruchteilen einer Sekunde. Danach zeigt `sonos eq` denselben Wert.
- [ ] 30l. Optional: Kurzbefehl „Sonos an/aus“ anlegen (README) und ins Kontrollzentrum legen.

## E4. Schneller Modus mit Rauschschutz

- [ ] 30m. `sonos bridge logs` zeigt „sonos-tool: Rauschschutz aktiv (WAV im Modus track)“.
- [ ] 30n. Start, Pause/Weiter und Skip reagieren nach ca. 1,5 s.
- [ ] 30o. Längere Zeit hören: kein Rauschen. Taucht im Log „Schiefes Fortsetzen erkannt“ auf, sollte an der Stelle nur eine kurze Lücke zu hören gewesen sein.

## F. Autostart

- [ ] 31. Mac neu starten bzw. ab- und wieder anmelden.
- [ ] 32. Ohne etwas zu tun: `sonos doctor` meldet nach ~1 Minute „Alles in Ordnung“, und „SONOS (AirPlay)“ ist am iPhone wieder da.
- [ ] 33. `sonos bridge stop`: Der Play:1 verschwindet aus AirPlay (nach bis zu 1 min). `sonos bridge start`: Er ist wieder da.

## G. Wenn alles läuft

- [ ] 34. Im Router eine **feste IP** für den Play:1 (und den Mac) vergeben und die Play:1-IP in `~/.config/sonos-tool/config.toml` unter `[speaker] ip` eintragen.
- [ ] 35. Energieeinstellung prüfen, damit der Mac nicht einschläft (README → „Gut zu wissen“). Oder später auf den [Raspberry Pi](raspberry-pi.md) umziehen.
