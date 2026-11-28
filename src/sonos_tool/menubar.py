"""Symbol in der macOS-Menüleiste mit Fenster im Stil des Kontrollzentrums.

Symbol: gefüllte Lautsprecher-Box = an, nur Umriss = aus.
Klick: Das Fenster (popover_ui.PopoverUI) zoomt sofort auf. Sind die Daten älter
als ein paar Sekunden, stehen kurz Platzhalter da, die dann weich einblenden.

Abfragen:
  * Fenster zu:  den Lautsprecher gar nicht – nur alle 60 s lokal, ob die Brücke
                 läuft (fürs Symbol, kein Netzwerk).
  * Beim Öffnen: sofort alles (Titel/Cover zuerst, Klang/Mac-Ton direkt danach).
  * Fenster auf: alle 3 s.

Alles, was dauern kann, läuft in Hintergrund-Threads; angezeigt wird nur im
Haupt-Thread (AppHelper.callAfter, funktioniert auch bei offenem Fenster).
"""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from importlib import resources

from . import config as config_mod
from . import paths, power
from .errors import ToolError
from .service import ServiceSpec

LABEL = "local.sonos-tool.menubar"
REFRESH_OPEN = 3         # Sekunden zwischen Abfragen, solange das Fenster offen ist
POWER_CHECK_CLOSED = 60  # Fenster zu: nur lokal prüfen, ob die Brücke läuft
FRESH_SECONDS = 4        # so alt dürfen Daten sein, um sie ohne Platzhalter zu zeigen


def spec() -> ServiceSpec:
    return ServiceSpec(
        label=LABEL,
        description="Menüleisten-Symbol",
        program=[sys.executable, "-m", "sonos_tool", "menubar", "run"],
        log=paths.log_dir() / "menubar.log",
        workdir=paths.app_dir(),
    )


def check_available() -> None:
    try:
        import rumps  # noqa: F401
    except ImportError:
        raise ToolError(
            "Für das Menüleisten-Symbol fehlt die Bibliothek 'rumps'.",
            "install.sh erneut ausführen.",
        ) from None


def _icon(name: str) -> str:
    return str(resources.files("sonos_tool").joinpath("static", f"menubar-{name}.png"))


class Snapshot:
    """Ergebnis einer Abfrage im Hintergrund (wird im Haupt-Thread angezeigt)."""

    def __init__(self, part: str = "status"):
        # "power": nur Ein/Aus · "status": Ein/Aus + Titel/Cover · "extras": Klang + Mac-Ton
        self.part = part
        self.power: power.PowerState | None = None
        self.status: dict | None = None       # speaker.Status als dict
        self.speaker_error: tuple[str, str] | None = None
        self.eq: dict | None = None
        self.mac_output = None                # macaudio.OutputDevice
        self.cover: tuple[str | None, bytes | None] = (None, None)
        self.volume_max = 100
        self.alert = ""


def run() -> None:
    check_available()
    import rumps
    from AppKit import (NSApplication, NSEventMaskLeftMouseDown, NSEventMaskRightMouseDown, NSMenu,
                        NSMenuItem, NSPopover, NSViewController)
    from Foundation import NSRunLoop, NSRunLoopCommonModes
    from PyObjCTools import AppHelper

    from . import menubar_views as mv
    from .popover_ui import HEIGHT, WIDTH, PopoverUI, popover_delegate

    NSApplication.sharedApplication().setActivationPolicy_(1)  # kein Dock-Symbol

    def common_timer(callback, interval):
        """rumps-Timer, der auch läuft, während das Fenster offen ist."""
        timer = rumps.Timer(callback, interval)
        timer.start()
        NSRunLoop.currentRunLoop().addTimer_forMode_(timer._nstimer, NSRunLoopCommonModes)
        return timer

    class MenuBarApp(rumps.App):
        def __init__(self):
            super().__init__("Sonos-Tool", icon=_icon("off"), template=True, quit_button=None)
            self.cfg = config_mod.load()
            self.actions = mv.Actions()

            self.ui = PopoverUI({
                "prev": lambda: self._speaker_action(lambda s: s.previous()),
                "toggle": lambda: self._speaker_action(lambda s: s.toggle()),
                "next": lambda: self._speaker_action(lambda s: s.next()),
                "volume": self.on_volume,
                "eq": self.on_eq,
                "loudness": lambda on: self._eq_action(lambda s: s.set_eq(loudness=on)),
                "preset": self.on_preset,
                "mac_to_sonos": self.on_mac_to_sonos,
                "mac_to_builtin": self.on_mac_to_builtin,
                "power": self.on_power,
                "open_web": self.on_open_web,
                "copy_tv": self.on_copy_tv,
                "logs": self.on_logs,
                "more": self.on_more,
            })
            controller = NSViewController.alloc().init()
            controller.setView_(self.ui.view)
            self.popover = NSPopover.alloc().init()
            self.popover.setContentViewController_(controller)
            self.popover.setContentSize_((WIDTH, HEIGHT))
            self.popover.setBehavior_(1)          # NSPopoverBehaviorTransient: Klick daneben schließt
            self.popover.setAnimates_(True)       # die macOS-Zoom-Animation beim Öffnen
            self._popover_delegate = popover_delegate(self._on_shown, self._on_closed)
            self.popover.setDelegate_(self._popover_delegate)

            # Zustand
            self._lock = threading.Lock()
            self._worker: threading.Thread | None = None
            self._queue: list = []                # fertige Ergebnisse für den Haupt-Thread
            self._want_full = False
            self._cache = None                    # SpeakerCache (lazy)
            self._last_speaker_try = 0.0
            self._speaker_ok = False
            self._last_error: tuple[str, str] = ("Lautsprecher wird gesucht …", "")
            self._cover: tuple[str | None, bytes | None] = (None, None)
            self._room = ""
            self._last_full = 0.0                 # wann zuletzt Titel/Cover angezeigt wurden
            self._open = False
            self._next_refresh = time.time() + POWER_CHECK_CLOSED
            self._status_item = None
            self._icon_path = None
            self._power_busy = False
            # Regler: gewünschte Werte, die noch zum Lautsprecher müssen
            self._pending: dict = {}
            self._writer: threading.Thread | None = None
            self._hold_until = {"volume": 0.0, "eq": 0.0}

            common_timer(self._tick, 1)
            self._start_refresh(mode="power")     # beim Start nur Ein/Aus fürs Symbol

        # ==================================================================
        # Klick aufs Symbol → Fenster
        # ==================================================================
        def _setup_click(self):
            nsapp = getattr(self, "_nsapp", None)
            item = getattr(nsapp, "nsstatusitem", None) if nsapp is not None else None
            if item is None:
                return                             # Statusleiste noch nicht bereit
            self._status_item = item
            item.setMenu_(None)
            button = item.button()
            self.actions.bind(button, self.on_icon_click)
            button.sendActionOn_(NSEventMaskLeftMouseDown | NSEventMaskRightMouseDown)

        def on_icon_click(self, _sender):
            if self.popover.isShown():
                self.popover.performClose_(None)
                return
            self._show_popover()

        def _show_popover(self):
            if self.popover.isShown() or self._status_item is None:
                return
            if time.time() - self._last_full > FRESH_SECONDS:
                self.ui.show_loading()             # lieber Platzhalter als veraltete Daten
            NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            button = self._status_item.button()
            self.popover.showRelativeToRect_ofView_preferredEdge_(button.bounds(), button, 1)  # unter dem Symbol
            if self._start_refresh(mode="all"):
                self._next_refresh = time.time() + REFRESH_OPEN
            else:
                self._want_full = True

        def _on_shown(self):
            self._open = True

        def _on_closed(self):
            self._open = False
            self._next_refresh = time.time() + POWER_CHECK_CLOSED

        # ==================================================================
        # Hintergrund-Abfragen
        # ==================================================================
        def _start_refresh(self, action=None, mode: str = "all") -> bool:
            """mode="all": alles abfragen; "power": nur lokal Ein/Aus (kein Netzwerk)."""
            if self._worker and self._worker.is_alive():
                return False
            self._worker = threading.Thread(target=self._refresh, args=(action, mode), daemon=True)
            self._worker.start()
            return True

        def _run_soon(self, action):
            """Aktion im Hintergrund ausführen – falls gerade eine Abfrage läuft, kurz danach."""
            if self._start_refresh(action):
                return

            def later(timer):
                if self._start_refresh(action):
                    timer.stop()
            common_timer(later, 0.25)

        def _deliver(self, snap: Snapshot):
            with self._lock:
                self._queue.append(snap)
            AppHelper.callAfter(self._drain)

        def _drain(self):
            with self._lock:
                queued, self._queue = self._queue, []
            for snap in queued:
                self._apply(snap)

        def _refresh(self, action=None, mode: str = "all"):
            try:
                self._refresh_inner(action, mode)
            finally:
                if self._want_full:
                    AppHelper.callAfter(self._start_wanted)

        def _start_wanted(self):
            if self._want_full and self._start_refresh(mode="all"):
                self._want_full = False

        def _refresh_inner(self, action, mode):
            snap = Snapshot("power" if mode == "power" and action is None else "status")
            try:
                if action is not None:
                    self.cfg = config_mod.load()
                    action(self.cfg)
            except ToolError as exc:
                snap.alert = str(exc)
            try:
                snap.power = power.state(self.cfg)
            except Exception:  # noqa: BLE001
                pass
            snap.volume_max = self.cfg.volume.max
            if snap.part == "power":
                self._deliver(snap)
                return
            # 1. Titel, Zustand, Lautstärke, Cover → sofort anzeigen
            self._fill_speaker(snap)
            self._deliver(snap)
            # 2. Klang und Mac-Ton → gleich danach
            extras = Snapshot("extras")
            extras.power = snap.power
            if self._speaker_ok and self._cache is not None:
                try:
                    extras.eq = self._cache.run(lambda s: s.eq())
                except ToolError:
                    extras.eq = None
            try:
                from . import macaudio
                extras.mac_output = macaudio.current_output()
            except Exception:  # noqa: BLE001 - nur Zusatzinfo
                extras.mac_output = None
            self._deliver(extras)

        def _fill_speaker(self, snap: Snapshot):
            # Nach einem Fehlschlag nur alle 30 s neu suchen (Suche kostet Netzwerk)
            if not self._speaker_ok and self._cache and time.time() - self._last_speaker_try < 30:
                snap.speaker_error = self._last_error
                return
            self._last_speaker_try = time.time()
            from .speaker import SpeakerCache
            if self._cache is None:
                self._cache = SpeakerCache(self.cfg)
            try:
                st = self._cache.run(lambda s: s.status())
                snap.status = st.to_dict()
                snap.cover = (self._load_local_cover(st.cover_path, st.cover_key) if st.cover_path
                              else self._load_cover(st.album_art))
                self._speaker_ok = True
            except ToolError as exc:
                self._speaker_ok = False
                self._last_error = (exc.message.rstrip("."), "Ist er an und im selben WLAN?")
                snap.speaker_error = self._last_error

        def _load_local_cover(self, path: str, key: str):
            """Cover vom Mac (Datei); nur bei neuem Titel neu einlesen."""
            ident = f"file:{key}"
            if ident != self._cover[0]:
                try:
                    with open(path, "rb") as f:
                        self._cover = (ident, f.read(3_000_000))
                except OSError:
                    self._cover = (ident, None)
            return self._cover

        def _load_cover(self, url: str):
            """Cover nur bei neuer Adresse laden (Ergebnis wird gemerkt)."""
            if not url:
                self._cover = (None, None)
            elif url != self._cover[0]:
                try:
                    import requests  # eigene Zertifikate (certifi) – urllib scheitert bei HTTPS
                    r = requests.get(url, timeout=3)
                    data = r.content[:3_000_000] if r.ok else None
                except Exception:  # noqa: BLE001 - dann eben Platzhalter
                    data = None
                self._cover = (url, data)
            return self._cover

        # ==================================================================
        # Haupt-Thread: Takt und Anzeige
        # ==================================================================
        def _tick(self, _timer):
            self._drain()
            if self._status_item is None:
                self._setup_click()
            now = time.time()
            if now < self._next_refresh:
                return
            if self._open:
                if self._start_refresh(mode="all"):
                    self._next_refresh = now + REFRESH_OPEN
            elif self._start_refresh(mode="power"):
                self._next_refresh = now + POWER_CHECK_CLOSED

        def _apply(self, snap: Snapshot):
            now = time.time()
            if snap.power is not None:
                icon = _icon("on" if snap.power.on else "off")
                if icon != self._icon_path:        # nur bei Änderung neu setzen
                    self.icon = icon
                    self._icon_path = icon
                if snap.part != "extras":
                    self._power_busy = False
                    self.ui.show_power(snap.power.on)
            if snap.part == "status":
                if snap.status is not None:
                    self._room = snap.status["name"]
                    hold = now < self._hold_until["volume"] or "volume" in self._pending
                    self.ui.show_status(snap.status, snap.volume_max, hold_volume=hold)
                    self.ui.show_cover(*snap.cover)
                    self._last_full = now
                elif snap.speaker_error is not None:
                    self.ui.show_error(*snap.speaker_error)
            elif snap.part == "extras":
                hold = now < self._hold_until["eq"] or any(k in self._pending for k in ("bass", "treble"))
                self.ui.show_eq(snap.eq, hold)
                from . import macaudio
                out = snap.mac_output
                self.ui.show_mac_audio(macaudio.describe(out), out is None or out.is_builtin,
                                       bool(snap.power and snap.power.bridge))
            if snap.alert:
                rumps.alert("Sonos-Tool", snap.alert)

        # ==================================================================
        # Regler: immer nur den neuesten Wert senden
        # ==================================================================
        def _queue_write(self, key: str, value):
            with self._lock:
                self._pending[key] = value
            if not (self._writer and self._writer.is_alive()):
                self._writer = threading.Thread(target=self._write_loop, daemon=True)
                self._writer.start()

        def _write_loop(self):
            while True:
                with self._lock:
                    pending, self._pending = self._pending, {}
                if not pending or self._cache is None:
                    return
                eq = {k: v for k, v in pending.items() if k in ("bass", "treble")}
                try:
                    if "volume" in pending:
                        self._cache.run(lambda s: s.set_volume(pending["volume"]))
                        self._hold_until["volume"] = time.time() + 2
                    if eq:
                        self._cache.run(lambda s: s.set_eq(**eq))
                        self._hold_until["eq"] = time.time() + 2
                except ToolError:
                    pass                          # nächste Abfrage zeigt den echten Stand

        def on_volume(self, value: int):
            self._hold_until["volume"] = time.time() + 4
            self._queue_write("volume", value)

        def on_eq(self, which: str, value: int):
            self._hold_until["eq"] = time.time() + 4
            self._queue_write(which, value)

        def on_preset(self, key: str):
            from .speaker import EQ_PRESETS
            _name, bass, treble = EQ_PRESETS[key]
            self._hold_until["eq"] = time.time() + 4     # Regler nicht zurückspringen lassen
            self._queue_write("bass", bass)
            self._queue_write("treble", treble)

        def _eq_action(self, fn):
            def action(_cfg):
                if self._cache is None:
                    raise ToolError("Lautsprecher noch nicht gefunden – kurz warten.")
                self._cache.run(fn)
            self._hold_until["eq"] = 0
            self._run_soon(action)

        # ==================================================================
        # Klicks im Fenster
        # ==================================================================
        def _speaker_action(self, fn):
            def action(_cfg):
                if self._cache is None:
                    raise ToolError("Lautsprecher noch nicht gefunden – kurz warten.")
                self._cache.run(fn)
            self._run_soon(action)

        def on_power(self, turn_on: bool):
            self._power_busy = True
            self.ui.show_power(None, busy=True)
            self._run_soon(power.turn_on if turn_on else power.turn_off)

        def on_mac_to_sonos(self):
            """Ton-Einstellungen öffnen – dort „SONOS (AirPlay)“ anklicken.

            macOS lässt fremde Programme kein AirPlay-Ziel als Ausgabe wählen (siehe macaudio.py)."""
            from . import macaudio
            self.popover.performClose_(None)
            try:
                macaudio.open_sound_settings()
            except ToolError as exc:
                rumps.alert("Sonos-Tool", str(exc))

        def on_mac_to_builtin(self):
            from . import macaudio
            try:
                dev = macaudio.switch_to_builtin()
                self.ui.show_mac_audio(dev.name, True, True)
            except ToolError as exc:
                rumps.alert("Sonos-Tool", str(exc))

        def on_open_web(self):
            from .web import urls
            addrs = urls(self.cfg)
            if addrs:
                self.popover.performClose_(None)
                subprocess.run(["open", addrs[0]])

        def on_copy_tv(self):
            from .web import urls
            addrs = urls(self.cfg)
            if addrs:
                subprocess.run(["pbcopy"], input=f"{addrs[0]}/tv".encode())
                self.ui.flash_footer("copy_tv", f"Kopiert: {addrs[0]}/tv")
                self.ui.header.setStringValue_("Fire-TV-Adresse kopiert ✓")

        def on_logs(self):
            self.popover.performClose_(None)
            subprocess.run(["open", str(paths.log_dir())])

        def on_more(self, sender):
            menu = NSMenu.alloc().init()
            item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("Symbol ausblenden", None, "")
            self.actions.bind(item, lambda _i: self.on_hide())
            menu.addItem_(item)
            self._more_menu = menu                  # festhalten
            menu.popUpMenuPositioningItem_atLocation_inView_(None, (0, sender.frame().size.height + 4), sender)

        def on_hide(self):
            rumps.quit_application()

    MenuBarApp().run()
