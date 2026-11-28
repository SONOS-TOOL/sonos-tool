"""Tests für Ein/Aus (sonos on/off/power) und das Menüleisten-Symbol (ohne echte Dienste)."""

import io
import os
import plistlib
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from sonos_tool import cli, config, menubar, power, service


class FakeService:
    """Ersetzt launchd: merkt sich nur, ob der Dienst läuft."""

    registry: dict = {}

    def __init__(self, spec):
        self.label = spec.label

    def status(self):
        running = self.registry.get(self.label, False)
        return service.ServiceStatus(installed=running, running=running, pid=123 if running else None)

    def start(self):
        self.registry[self.label] = True

    def disable(self):
        self.registry[self.label] = False

    stop = disable


class PowerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"SONOS_TOOL_HOME": self.tmp.name})
        self.env.start()
        FakeService.registry = {}
        self.patches = [
            mock.patch.object(power, "service_for", FakeService),
            mock.patch.object(power.bridge, "service_for", FakeService),
            mock.patch.object(power.bridge, "_require_binary", lambda: None),
        ]
        for p in self.patches:
            p.start()
        self.cfg = config.Config()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.env.stop()
        self.tmp.cleanup()

    def test_labels(self):
        self.assertEqual(power.PowerState(True, True).label, "an")
        self.assertEqual(power.PowerState(False, False).label, "aus")
        self.assertEqual(power.PowerState(True, False).label, "teilweise an (Brücke)")

    def test_on_off_toggle(self):
        self.assertTrue(power.state(self.cfg).off)
        power.turn_on(self.cfg)
        self.assertTrue(power.state(self.cfg).on)
        self.assertFalse(power.toggle(self.cfg))
        self.assertTrue(power.state(self.cfg).off)
        self.assertTrue(power.toggle(self.cfg))
        self.assertTrue(power.state(self.cfg).on)

    def test_partial_state_toggle_turns_on(self):
        FakeService.registry = {"local.sonos-tool.bridge": True}
        self.assertTrue(power.toggle(self.cfg))
        self.assertTrue(power.state(self.cfg).on)

    def test_cli_commands(self):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(power.bridge, "wait_running", return_value=True):
            self.assertEqual(cli.main(["on"]), 0)
            self.assertEqual(cli.main(["power"]), 0)
            self.assertEqual(cli.main(["aus"]), 0)
            self.assertEqual(cli.main(["power"]), 1)  # aus → Exit-Code 1 (praktisch für Skripte)
            self.assertEqual(cli.main(["power", "toggle"]), 0)
        text = out.getvalue()
        self.assertIn("Sonos-Tool ist an", text)
        self.assertIn("Sonos-Tool: aus", text)
        self.assertIn("Sonos-Tool ist jetzt an.", text)


class MenuBarTests(unittest.TestCase):
    def test_icons_exist_and_are_rgba_png(self):
        for name in ("on", "off"):
            data = Path(menubar._icon(name)).read_bytes()
            self.assertTrue(data.startswith(b"\x89PNG"))
            self.assertEqual(data[25], 6, "Template-Icon braucht Alphakanal (RGBA)")

    def test_launch_agent(self):
        spec = menubar.spec()
        data = plistlib.loads(service.build_plist(spec))
        self.assertEqual(data["Label"], "local.sonos-tool.menubar")
        self.assertEqual(data["ProgramArguments"][-2:], ["menubar", "run"])
        # „Symbol ausblenden“ beendet sauber → launchd startet es nicht sofort neu
        self.assertEqual(data["KeepAlive"], {"SuccessfulExit": False})

    @unittest.skipUnless(sys.platform == "darwin", "nur auf dem Mac")
    def test_rumps_available(self):
        menubar.check_available()


@unittest.skipUnless(sys.platform == "darwin", "nur auf dem Mac")
class PopoverTests(unittest.TestCase):
    """Baut das Fenster wirklich auf (ohne Bildschirm) und schaltet alle Zustände durch."""

    @classmethod
    def setUpClass(cls):
        import AppKit
        AppKit.NSApplication.sharedApplication()
        from sonos_tool import popover_ui
        cls.pu = popover_ui

    def make(self):
        calls = []
        keys = ("prev", "toggle", "next", "volume", "eq", "loudness", "preset", "mac_to_sonos",
                "mac_to_builtin", "power", "open_web", "copy_tv", "logs", "more")
        cb = {k: (lambda *a, k=k: calls.append((k,) + a)) for k in keys}
        return self.pu.PopoverUI(cb), calls

    STATUS = {"name": "SONOS", "state": "PLAYING", "state_label": "spielt", "title": "Lied", "artist": "Band",
              "album": "", "source": "Stream", "can_skip": False, "volume": 9, "muted": False}

    def test_status_and_hold(self):
        ui, _ = self.make()
        self.assertEqual(ui.skeleton.alphaValue(), 1.0)            # anfangs Platzhalter
        ui.show_status(self.STATUS, 70, hold_volume=False)
        self.assertEqual(ui.title.stringValue(), "Lied")
        self.assertEqual(ui.header.stringValue(), "SONOS · spielt")
        self.assertEqual((ui.volume.intValue(), ui.volume.maxValue()), (9, 70))
        self.assertFalse(ui.next.isEnabled())                     # Stream: kein Weiter
        ui.show_status({**self.STATUS, "volume": 30}, 70, hold_volume=True)
        self.assertEqual(ui.volume.intValue(), 9)                 # Nutzer schiebt gerade
        ui.show_error("Lautsprecher nicht erreichbar", "Hinweis")
        self.assertFalse(ui.play.isEnabled())

    def test_cover_and_gradient(self):
        import AppKit
        ui, _ = self.make()
        ui.show_cover("x", b"kein bild")                          # ungültig → Platzhalter, neutral
        self.assertIs(ui.cover.image(), ui.placeholder)
        self.assertTrue(all(g.colors is None for g in ui.bgs))
        img = AppKit.NSImage.alloc().initWithSize_((4, 4))
        img.lockFocus(); AppKit.NSColor.systemPurpleColor().set(); AppKit.NSRectFill(((0, 0), (4, 4))); img.unlockFocus()
        png = AppKit.NSBitmapImageRep.imageRepWithData_(img.TIFFRepresentation()).representationUsingType_properties_(
            AppKit.NSBitmapImageFileTypePNG, {})
        ui.show_cover("y", bytes(png))
        colored = [g for g in ui.bgs if g.colors]
        self.assertEqual(len(colored), 1)                         # Verlauf aus dem Cover gesetzt
        self.assertEqual(len(colored[0].colors), 3)

    def test_controls_call_back(self):
        ui, calls = self.make()
        ui.show_status({**self.STATUS, "can_skip": True}, 70, False)
        ui.play.performClick_(None)
        ui.toggle.mouseDown_(None)                                # AirPlay-Schalter
        ui.show_eq({"bass": 4, "treble": 1, "loudness": True}, False)
        self.assertEqual(ui.eq_labels["bass"].stringValue(), "+4")
        ui.loudness.mouseDown_(None)                              # Loudness aus
        ui.show_mac_audio("AirPlay", False, True)
        ui.mac_button.performClick_(None)                         # → zurück zum MacBook
        ui.show_mac_audio("MacBook Pro-Lautsprecher", True, True)
        self.assertEqual(ui.mac_label.stringValue(), "MacBook Pro")
        ui.mac_button.performClick_(None)                         # → Ton-Einstellungen
        self.assertEqual([c[0] for c in calls], ["toggle", "power", "loudness", "mac_to_builtin", "mac_to_sonos"])
        self.assertEqual(calls[1], ("power", True))
        self.assertEqual(calls[2], ("loudness", False))

    def test_presets_in_window(self):
        ui, calls = self.make()
        ui.show_eq({"bass": 4, "treble": 1, "loudness": True}, False)
        self.assertEqual(ui.preset.titleOfSelectedItem(), "Benutzerdefiniert")   # passt zu keinem Preset
        ui.show_eq({"bass": 6, "treble": 1, "loudness": True}, False)
        self.assertEqual(ui.preset.titleOfSelectedItem(), "Hip-Hop")
        ui.preset.selectItemAtIndex_(ui.preset.indexOfItemWithRepresentedObject_("rock"))
        ui._on_preset(ui.preset)                                  # wie Auswahl im Menü
        self.assertEqual(calls[-1], ("preset", "rock"))
        self.assertEqual(ui.eq_labels["bass"].stringValue(), "+4")
        self.assertEqual(ui.eq_labels["treble"].stringValue(), "+3")
        ui.eq_sliders["bass"].setIntValue_(2)
        ui._on_eq("bass", ui.eq_sliders["bass"])                  # selbst geschoben
        self.assertEqual(ui.preset.titleOfSelectedItem(), "Benutzerdefiniert")
        self.assertEqual(calls[-1], ("eq", "bass", 2))
        ui.preset.selectItem_(ui._custom_item)
        ui._on_preset(ui.preset)                                  # „Benutzerdefiniert“ wählen → nichts
        self.assertEqual(calls[-1], ("eq", "bass", 2))

    def test_mac_button_disabled_without_bridge(self):
        ui, _ = self.make()
        ui.show_mac_audio("MacBook Pro-Lautsprecher", True, bridge_on=False)
        self.assertFalse(ui.mac_button.isEnabled())

    def test_popover_delegate(self):
        events = []
        d = self.pu.popover_delegate(lambda: events.append("auf"), lambda: events.append("zu"))
        d.popoverDidShow_(None)
        d.popoverDidClose_(None)
        self.assertEqual(events, ["auf", "zu"])


@unittest.skipUnless(sys.platform == "darwin", "nur auf dem Mac")
class MacAudioTests(unittest.TestCase):
    def test_reads_current_output(self):
        from sonos_tool import macaudio
        devices = macaudio.output_devices()
        self.assertTrue(devices, "mindestens ein Ausgabegerät erwartet")
        cur = macaudio.current_output()
        self.assertIsNotNone(cur)
        self.assertIn(cur.id, [d.id for d in devices])

    def test_describe(self):
        from sonos_tool import macaudio
        self.assertEqual(macaudio.describe(None), "unbekannt")
        dev = macaudio.OutputDevice(5, "AirPlay", macaudio.TRANSPORT_AIRPLAY)
        self.assertTrue(dev.is_airplay)
        self.assertIn("AirPlay", macaudio.describe(dev, "SONOS (AirPlay)"))

    def test_cli_play1_opens_settings(self):
        from sonos_tool import macaudio
        sp = mock.Mock(); sp.name = "SONOS"
        with mock.patch.object(cli, "_speaker", return_value=sp), \
             mock.patch.object(macaudio, "open_sound_settings") as settings, \
             redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["mac-audio", "play1"]), 0)
        settings.assert_called_once()
        self.assertIn("SONOS (AirPlay)", out.getvalue())


if __name__ == "__main__":
    unittest.main()
