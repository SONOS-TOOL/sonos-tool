"""Kommandozeile: `sonos status`, `sonos vol 30`, `sonos pause`, …"""

from __future__ import annotations

import argparse
import re
import sys

from . import __version__, paths
from . import config as config_mod
from .errors import ToolError

EPILOG = """\
Beispiele:
  sonos status            Was läuft gerade, wie laut?
  sonos vol 30            Lautstärke auf 30
  sonos vol +5 / vol -    Lauter um 5 / leiser um einen Schritt
  sonos pause / play      Pause / weiter
  sonos next / prev       Nächster / vorheriger Titel
  sonos mute / unmute     Stumm / Ton an
  sonos eq                Klang anzeigen (Bass, Höhen, Loudness)
  sonos eq bass -2        Bass auf -2 (Höhen: sonos eq treble …)
  sonos eq neutral        Bass 0, Höhen 0, Loudness an
  sonos eq preset         Klang-Presets anzeigen; sonos eq preset rock
  sonos play song.mp3     Datei vom Mac abspielen
  sonos play https://…    Webradio-Stream abspielen
  sonos discover          Sonos-Geräte im Netz auflisten
  sonos bridge status     AirPlay-Brücke prüfen
  sonos web status        Web-Oberfläche prüfen
  sonos doctor            Alles prüfen und Tipps geben
  sonos on / sonos off    Ganzes Tool ein-/ausschalten
  sonos power toggle      Umschalten (z. B. für einen Kurzbefehl)
"""


def _print_status(st) -> None:
    mute = " (stumm)" if st.muted else ""
    print(f"{st.name}  ·  {st.model}  ·  {st.ip}")
    print(f"Zustand:     {st.state_label}")
    print(f"Lautstärke:  {st.volume}{mute}")
    if st.title or st.artist:
        line = " – ".join(x for x in (st.artist, st.title) if x)
        print(f"Titel:       {line}")
        if st.album:
            print(f"Album:       {st.album}")
        if st.duration and st.duration not in ("0:00:00", "NOT_IMPLEMENTED"):
            print(f"Position:    {st.position} / {st.duration}")
    elif st.state == "PLAYING":
        print("Titel:       (keine Titelinfo – bei AirPlay mit FLAC normal, siehe README)")
    print(f"Quelle:      {st.source}")


def _speaker(cfg):
    from .speaker import find
    return find(cfg, log=lambda m: print(m, file=sys.stderr))


def parse_volume(arg: str, step: int) -> tuple[str, int]:
    """'30' → ('set', 30); '+5' → ('delta', 5); '-' → ('delta', -step)."""
    arg = arg.strip()
    if arg in ("+", "up", "lauter"):
        return "delta", step
    if arg in ("-", "down", "leiser"):
        return "delta", -step
    if re.fullmatch(r"[+-]\d{1,3}", arg):
        return "delta", int(arg)
    if re.fullmatch(r"\d{1,3}", arg):
        value = int(arg)
        if value > 100:
            raise ToolError("Die Lautstärke geht von 0 bis 100.")
        return "set", value
    raise ToolError(f"„{arg}“ ist keine gültige Lautstärke.", "Beispiele: sonos vol 30, sonos vol +5, sonos vol -")


# ---------------------------------------------------------------------------
# Befehle
# ---------------------------------------------------------------------------

def cmd_status(cfg, args):
    _print_status(_speaker(cfg).status())


def cmd_now(cfg, args):
    st = _speaker(cfg).status()
    if st.title or st.artist:
        print(" – ".join(x for x in (st.artist, st.title) if x))
    else:
        print(f"(kein Titel – {st.state_label}, Quelle: {st.source})")


def cmd_play(cfg, args):
    sp = _speaker(cfg)
    if args.target:
        from .media import play
        play(sp, args.target)
    else:
        sp.play()
        print("▶ spielt")


def cmd_simple(name, method, message):
    def run(cfg, args):
        getattr(_speaker(cfg), method)()
        print(message)
    run.__name__ = name
    return run


def cmd_toggle(cfg, args):
    print("▶ spielt" if _speaker(cfg).toggle() == "spielt" else "⏸ pausiert")


def cmd_vol(cfg, args):
    sp = _speaker(cfg)
    if args.value is None:
        print(f"Lautstärke: {sp.get_volume()}")
        return
    kind, value = parse_volume(args.value, cfg.volume.step)
    new = sp.set_volume(value) if kind == "set" else sp.change_volume(value)
    requested = value if kind == "set" else None
    print(f"Lautstärke: {new}")
    if requested is not None and requested > new:
        print(f"(begrenzt auf das Maximum {cfg.volume.max} – änderbar in {paths.config_path()} unter [volume] max)")


def cmd_mute(cfg, args):
    _speaker(cfg).set_mute(True)
    print("🔇 stumm")


def cmd_unmute(cfg, args):
    _speaker(cfg).set_mute(False)
    print("🔊 Ton an")


def parse_eq_value(arg: str | None, setting: str):
    """Bass/Höhen: Zahl -10…10 (direkt) oder + / - (eine Stufe). Loudness: an/aus."""
    if arg is None:
        raise ToolError(f"Wert fehlt für {setting}.",
                        "Beispiele: sonos eq bass 0, sonos eq treble -2, sonos eq bass +, sonos eq loudness aus")
    a = arg.strip().lower()
    if setting == "loudness":
        if a in ("an", "on", "ein", "1", "true", "ja"):
            return ("set", True)
        if a in ("aus", "off", "0", "false", "nein"):
            return ("set", False)
        raise ToolError(f"„{arg}“ ist kein gültiger Wert für Loudness.", "Erlaubt: an, aus")
    if a in ("+", "hoch", "up"):
        return ("delta", 1)
    if a in ("-", "runter", "down"):
        return ("delta", -1)
    try:
        value = int(a)
    except ValueError:
        raise ToolError(f"„{arg}“ ist kein gültiger Wert.", "Zahl von -10 bis +10, oder + / -") from None
    if not -10 <= value <= 10:
        raise ToolError("Bass und Höhen gehen von -10 bis +10.")
    return ("set", value)


def cmd_eq(cfg, args):
    from .speaker import format_eq
    sp = _speaker(cfg)
    setting = {"höhen": "treble", "hoehen": "treble"}.get(args.setting, args.setting)
    if setting is None:
        print(f"Klang: {format_eq(sp.eq())}")
        return 0
    if setting == "preset":
        from .speaker import EQ_PRESETS, find_preset, preset_for
        if not args.value:
            current = preset_for(sp.eq())
            print("Presets (Bass / Höhen):")
            for key, (name, bass, treble) in EQ_PRESETS.items():
                mark = "  ← aktuell" if key == current else ""
                sb = f"+{bass}" if bass > 0 else str(bass)
                st = f"+{treble}" if treble > 0 else str(treble)
                print(f"  {key:<13} {name:<18} {sb:>3} / {st:>3}{mark}")
            print("\nSetzen: sonos eq preset <name>   (Loudness bleibt unverändert)")
            return 0
        eq = sp.apply_preset(find_preset(args.value))
    elif setting == "neutral":
        eq = sp.neutral_eq()
    else:
        kind, value = parse_eq_value(args.value, setting)
        eq = sp.change_eq(setting, value) if kind == "delta" else sp.set_eq(**{setting: value})
    print(f"Klang: {format_eq(eq)}")
    return 0


def cmd_discover(cfg, args):
    from .speaker import discover_all
    print("Suche Sonos-Geräte …")
    devices = discover_all(timeout=cfg.speaker.discovery_timeout)
    if not devices:
        raise ToolError(
            "Keine Sonos-Geräte gefunden.",
            "Gleiches WLAN? macOS: Systemeinstellungen → Datenschutz & Sicherheit → "
            "Lokales Netzwerk → Terminal erlauben.",
        )
    for d in devices:
        try:
            model = d.get_speaker_info().get("model_name", "")
        except Exception:  # noqa: BLE001
            model = ""
        print(f"  {d.player_name:<20} {d.ip_address:<16} {model}")
    print(f"\nFeste IP als Fallback eintragen: {paths.config_path()} → [speaker] ip = \"…\"")


def cmd_config(cfg, args):
    path = paths.config_path()
    print(f"Konfigurationsdatei: {path}{'' if path.exists() else '  (fehlt – es gelten Standardwerte)'}")
    for section in ("speaker", "volume", "web", "bridge"):
        print(f"[{section}]")
        for key, value in vars(getattr(cfg, section)).items():
            print(f"  {key} = {value!r}")


# --- Brücke ---------------------------------------------------------------

def _restart_if_running(spec) -> bool:
    """Dienst neu starten, damit er neue Einstellungen liest – nur wenn er gerade läuft."""
    from .service import service_for
    svc = service_for(spec)
    if svc.status().running:
        svc.restart()
        return True
    return False


def cmd_bridge_remote(cfg, target):
    """`sonos bridge remote [ADRESSE|aus]` – Brücke auf einem anderen Gerät (z. B. Pi) nutzen."""
    from . import bridge, remote
    from . import config as config_mod
    if not target:
        if cfg.bridge.remote:
            print(f"Die Brücke läuft auf {cfg.bridge.remote}. Zurück auf diesen Rechner: sonos bridge remote aus")
        else:
            print("Die Brücke läuft auf diesem Rechner. Anderes Gerät nutzen: sonos bridge remote sonospi.local")
        return 0
    if target.lower() in ("aus", "off", "lokal", "hier", "none"):
        config_mod.set_value("bridge", "remote", None)
        print("Die Brücke läuft wieder auf diesem Rechner.")
        print("Starten mit: sonos bridge start   (vorher auf dem anderen Gerät abschalten, sonst gibt es sie doppelt)")
        new_cfg = config_mod.load()
    else:
        try:
            state = remote.bridge_on(target)
        except ToolError as exc:
            if "nicht erreichbar" not in exc.message:
                raise
            raise ToolError(f"{target} antwortet nicht.",
                            "Läuft dort das Sonos-Tool (sonos web status) und ist das Gerät im selben WLAN? "
                            "Adresse prüfen, z. B. sonospi.local oder die IP aus dem Router.") from None
        config_mod.set_value("bridge", "remote", target)
        new_cfg = config_mod.load()
        bridge.disable(new_cfg)     # hier keine zweite Brücke – sonst erscheint der Lautsprecher doppelt
        print(f"Fertig: Die Brücke auf {target} ist {'an' if state else 'aus'}.")
        print("Menüleiste, iPhone-Seite und `sonos on/off` schalten ab jetzt dort. "
              "Die Brücke auf diesem Rechner ist abgeschaltet.")
    # laufende Dienste neu starten, damit sie die neue Einstellung kennen
    from .power import web_spec
    _restart_if_running(web_spec(new_cfg))
    if paths.IS_MAC:
        from . import menubar
        _restart_if_running(menubar.spec())
    return 0


def cmd_bridge(cfg, args):
    from . import bridge
    action = args.action
    if action == "remote":
        return cmd_bridge_remote(cfg, args.target)
    if cfg.bridge.remote and action in ("start", "restart", "status"):
        from . import power
        on = power.bridge_running(cfg)
        state = {True: "an", False: "aus", None: "nicht erreichbar"}[on]
        print(f"Die AirPlay-Brücke läuft auf {cfg.bridge.remote}: {state}.")
        if action != "status":
            print("Hier wird keine zweite Brücke gestartet. Einschalten: sonos on  ·  "
                  "zurück auf diesen Rechner: sonos bridge remote aus")
        return 0 if (on or action != "status") else 1
    if action == "install":
        before = bridge.installed_version()
        after = bridge.install(force=args.force)
        status = bridge.service_for(bridge.spec(cfg)).status()
        # nur neu starten, wenn sich wirklich etwas geändert hat (unterbricht laufende Musik)
        if status.running and (after != before or args.force):
            bridge.restart(cfg)
            print("Brücke mit neuer Version neu gestartet.")
    elif action == "start":
        bridge.start(cfg)
        ok = bridge.wait_running(cfg)
        print("AirPlay-Brücke läuft und startet ab jetzt automatisch beim Login." if ok
              else "Start angefordert – Status prüfen mit: sonos bridge status")
        if ok:
            print("Nach ca. 30 s erscheint der Play:1 in der AirPlay-Liste "
                  f"(Name: {cfg.bridge.name_format.replace('%s', '<Raumname>')}).")
    elif action == "stop":
        bridge.stop(cfg)
        print("AirPlay-Brücke gestoppt (startet beim nächsten Login wieder; dauerhaft aus: sonos bridge disable).")
    elif action == "restart":
        bridge.restart(cfg)
        print("AirPlay-Brücke neu gestartet.")
    elif action == "disable":
        bridge.disable(cfg)
        print("AirPlay-Brücke gestoppt, Autostart entfernt.")
    elif action == "status":
        ok, lines = bridge.status_report(cfg)
        print("\n".join(lines))
        return 0 if ok else 1
    elif action == "run":
        return bridge.run_supervised(cfg)      # von launchd/systemd gestartet
    elif action == "logs":
        from .service import tail
        text = tail(paths.airupnp_log(), args.lines)
        print(text or f"(noch kein Log unter {paths.airupnp_log()})")
    return 0


# --- Web ------------------------------------------------------------------

def _web_spec(cfg):
    from .power import web_spec
    return web_spec(cfg)


def cmd_web(cfg, args):
    from . import web
    from .service import rotate_log, service_for, tail
    svc = service_for(_web_spec(cfg))
    action = args.action
    if action == "run":
        web.serve(cfg)
    elif action == "start":
        rotate_log(paths.web_log())
        svc.start()
        print("Web-Oberfläche läuft im Hintergrund und startet automatisch beim Login.")
        for u in web.urls(cfg):
            print(f"  {u}")
        if web.urls(cfg):
            print(f"  Fernseher / Fire TV:  {web.urls(cfg)[0]}/tv")
    elif action == "stop":
        svc.stop()
        print("Web-Oberfläche gestoppt (startet beim nächsten Login wieder; dauerhaft aus: sonos web disable).")
    elif action == "restart":
        svc.restart()
        print("Web-Oberfläche neu gestartet.")
    elif action == "disable":
        svc.disable()
        print("Web-Oberfläche gestoppt, Autostart entfernt.")
    elif action == "status":
        st = svc.status()
        print(f"Autostart:  {'ja (beim Login)' if st.installed else 'nein  →  sonos web start'}")
        print(f"Läuft:      {f'ja (PID {st.pid})' if st.running else f'nein ({st.detail})  →  sonos web start'}")
        if st.running:
            addrs = web.urls(cfg)
            print("Adressen:   " + "  ".join(addrs))
            if addrs:
                print(f"Fire TV:    {addrs[0]}/tv")
        print(f"Log:        {paths.web_log()}")
        return 0 if st.running else 1
    elif action == "logs":
        print(tail(paths.web_log(), args.lines) or "(noch kein Log)")
    return 0


# --- Ein/Aus ---------------------------------------------------------------

def cmd_on(cfg, args):
    from . import bridge, power
    power.turn_on(cfg)
    if cfg.bridge.remote:
        print(f"AirPlay-Brücke auf {cfg.bridge.remote} ist an.")
        return
    bridge.wait_running(cfg)
    print("Sonos-Tool ist an: AirPlay-Brücke und Web-Oberfläche laufen (auch nach Neustart).")


def cmd_off(cfg, args):
    from . import power
    power.turn_off(cfg)
    if cfg.bridge.remote:
        print(f"AirPlay-Brücke auf {cfg.bridge.remote} ist aus (bleibt aus bis `sonos on`).")
        return
    print("Sonos-Tool ist aus: AirPlay-Brücke und Web-Oberfläche gestoppt (bleiben aus bis `sonos on`).")


def cmd_power(cfg, args):
    from . import power
    if args.action == "toggle":
        now_on = power.toggle(cfg)
        print("Sonos-Tool ist jetzt an." if now_on else "Sonos-Tool ist jetzt aus.")
        return 0
    st = power.state(cfg)
    print(f"Sonos-Tool: {st.label}")
    return 0 if st.on else 1


# --- Mac-Tonausgabe -----------------------------------------------------------

def cmd_mac_audio(cfg, args):
    from . import macaudio
    if args.action == "status":
        out = macaudio.current_output()
        print(f"Mac-Ton geht an: {macaudio.describe(out)}")
    elif args.action == "play1":
        name = cfg.bridge.name_format.replace("%s", _speaker(cfg).name)
        macaudio.open_sound_settings()
        print(f"Ton-Einstellungen geöffnet – dort unter „Ausgabe“ „{name}“ anklicken.")
    elif args.action == "mac":
        dev = macaudio.switch_to_builtin()
        print(f"Mac-Ton geht jetzt wieder an: {dev.name}")
    return 0


# --- Menüleiste --------------------------------------------------------------

def cmd_menubar(cfg, args):
    from . import menubar
    from .service import service_for
    if sys.platform != "darwin":
        raise ToolError("Das Menüleisten-Symbol gibt es nur auf dem Mac.")
    svc = service_for(menubar.spec())
    action = args.action
    if action == "run":
        menubar.run()
    elif action == "start":
        menubar.check_available()
        svc.start()
        print("Menüleisten-Symbol gestartet (erscheint oben rechts, startet ab jetzt beim Login).")
    elif action == "stop":
        svc.stop()
        print("Menüleisten-Symbol beendet (kommt beim nächsten Login wieder; dauerhaft: sonos menubar disable).")
    elif action == "restart":
        svc.restart()
        print("Menüleisten-Symbol neu gestartet.")
    elif action == "disable":
        svc.disable()
        print("Menüleisten-Symbol beendet, Autostart entfernt.")
    elif action == "status":
        st = svc.status()
        print(f"Autostart:  {'ja (beim Login)' if st.installed else 'nein  →  sonos menubar start'}")
        print(f"Läuft:      {f'ja (PID {st.pid})' if st.running else f'nein ({st.detail})'}")
        return 0 if st.running else 1
    return 0


# --- Diagnose -------------------------------------------------------------

def cmd_doctor(cfg, args):
    from . import bridge
    from .speaker import primary_ip
    problems = 0
    print(f"sonos-tool {__version__}, Python {sys.version.split()[0]}")
    print(f"Konfiguration: {paths.config_path()}")
    ip = primary_ip()
    print(f"Dieser Rechner im Netz: {ip or '— keine Netzwerkverbindung!'}")
    if not ip:
        problems += 1
    print("\n— Lautsprecher —")
    try:
        _print_status(_speaker(cfg).status())
    except ToolError as exc:
        problems += 1
        print(f"✗ {exc}")
    print("\n— AirPlay-Brücke —")
    ok, lines = bridge.status_report(cfg)
    print("\n".join(lines))
    problems += 0 if ok else 1
    print("\n— Web-Oberfläche —")
    args.action = "status"
    problems += cmd_web(cfg, args)
    print("\n" + ("✓ Alles in Ordnung." if not problems else
                  f"{problems} Bereich(e) mit Problemen – siehe oben und README → Fehlerbehebung."))
    return 0 if not problems else 1


# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="sonos",
        description="Sonos Play:1 ohne Sonos-App steuern.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version=f"sonos-tool {__version__}")
    p.add_argument("--ip", help="Lautsprecher-IP direkt angeben (überspringt die Suche)")
    sub = p.add_subparsers(dest="command", metavar="BEFEHL")

    def add(name, func, help_text, aliases=()):
        sp = sub.add_parser(name, help=help_text, aliases=list(aliases))
        sp.set_defaults(func=func)
        return sp

    add("status", cmd_status, "Zustand, Lautstärke, Titel", ["st"])
    add("now", cmd_now, "nur den aktuellen Titel")
    add("play", cmd_play, "abspielen / fortsetzen, optional Datei oder URL").add_argument(
        "target", nargs="?", help="Audiodatei oder http(s)-URL")
    add("pause", cmd_simple("pause", "pause", "⏸ pausiert"), "pausieren")
    add("stop", cmd_simple("stop", "stop", "⏹ gestoppt"), "stoppen")
    add("toggle", cmd_toggle, "Play/Pause umschalten")
    add("next", cmd_simple("next", "next", "⏭ nächster Titel"), "nächster Titel")
    add("prev", cmd_simple("prev", "previous", "⏮ vorheriger Titel"), "vorheriger Titel", ["previous"])
    add("vol", cmd_vol, "Lautstärke anzeigen/setzen: 30, +5, -5, +, -", ["volume"]).add_argument(
        "value", nargs="?", help="0–100, +N, -N, + oder -")
    add("mute", cmd_mute, "stumm schalten")
    add("unmute", cmd_unmute, "Ton wieder an")
    e = add("eq", cmd_eq, "Klang anzeigen/einstellen: bass, treble (höhen), loudness, neutral", ["klang"])
    e.add_argument("setting", nargs="?", choices=["bass", "treble", "höhen", "hoehen", "loudness", "neutral", "preset"])
    e.add_argument("value", nargs="?", help="Bass/Höhen: -10…10, + oder -; Loudness: an/aus; Preset: Name")
    add("discover", cmd_discover, "Sonos-Geräte im Netz suchen")
    add("config", cmd_config, "aktuelle Einstellungen anzeigen")
    add("doctor", cmd_doctor, "alles prüfen und Tipps geben").set_defaults(lines=30)

    add("on", cmd_on, "Tool einschalten (Brücke + Web-Oberfläche, mit Autostart)", ["an"])
    add("off", cmd_off, "Tool ausschalten (bleibt aus bis `sonos on`)", ["aus"])
    add("power", cmd_power, "Ein/Aus-Zustand anzeigen oder umschalten").add_argument(
        "action", nargs="?", choices=["status", "toggle"], default="status")

    add("mac-audio", cmd_mac_audio, "Ton des Macs: status | play1 (Ton-Einstellungen öffnen) | mac (zurück)").add_argument(
        "action", nargs="?", choices=["status", "play1", "mac"], default="status")

    m = add("menubar", cmd_menubar, "Symbol in der Menüleiste (nur Mac)")
    m.add_argument("action", choices=["start", "stop", "restart", "status", "disable", "run"])

    b = add("bridge", cmd_bridge, "AirPlay-Brücke (AirConnect) verwalten")
    b.add_argument("action", choices=["start", "stop", "restart", "status", "logs", "install", "disable", "run", "remote"])
    b.add_argument("target", nargs="?", help="bei remote: Adresse des Geräts mit der Brücke (z. B. sonospi.local) oder „aus“")
    b.add_argument("--force", action="store_true", help="bei install: auch neu laden, wenn aktuell")
    b.add_argument("-n", "--lines", type=int, default=40, help="bei logs: Anzahl Zeilen")

    w = add("web", cmd_web, "Web-Oberfläche verwalten")
    w.add_argument("action", choices=["run", "start", "stop", "restart", "status", "logs", "disable"])
    w.add_argument("-n", "--lines", type=int, default=40, help="bei logs: Anzahl Zeilen")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        cfg = config_mod.load()
        if args.ip:
            cfg.speaker.ip = args.ip
            cfg.speaker.prefer_ip = True  # direkt diese IP, ohne Suche
            config_mod.validate(cfg)
        result = args.func(cfg, args)
        return int(result or 0)
    except ToolError as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nAbgebrochen.", file=sys.stderr)
        return 130


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
