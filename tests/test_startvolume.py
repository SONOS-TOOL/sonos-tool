"""Tests für die feste AirPlay-Startlautstärke (mit echten Zeilen aus dem Brücken-Log)."""

import unittest

from sonos_tool.startvolume import GAP, WINDOW, StartVolume

ANNOUNCE = "[19:25:53.642] handle_rtsp:425 [0x11ff04440]: received ANNOUNCE"
RECORD = "[19:25:53.671] handle_rtsp:425 [0x11ff04440]: received RECORD"
SENDER = "[19:25:53.672] CtrlSetVolume:206 [0x128008000]: uPNP volume {v} (cookie 0x5)"
LOCAL = "[19:25:53.900] UPnP Volume local change 13:40 (x)"
TEARDOWN = "[19:26:51.384] handle_rtsp:425 [0x11ff04440]: received TEARDOWN"


class FakeDev:
    def __init__(self, volume):
        self.volume = volume


class StartVolumeTests(unittest.TestCase):
    def make(self, start=13, volume=40):
        self.now = 1000.0
        self.dev = FakeDev(volume)
        self.logs = []
        sv = StartVolume(lambda: self.dev, self.logs.append, start, clock=lambda: self.now, background=False)
        return sv

    def test_new_connection_sets_start_and_overrides_sender(self):
        sv = self.make()
        sv.feed(ANNOUNCE)
        self.assertEqual(self.dev.volume, 13)           # schon beim Verbinden
        sv.feed(RECORD)
        self.dev.volume = 40                             # AirConnect übernimmt Sender-Lautstärke …
        sv.feed(SENDER.format(v=40))
        self.assertEqual(self.dev.volume, 13)           # … und wird überstimmt
        sv.feed(LOCAL)                                   # eigenes Echo löst nichts aus
        self.assertEqual(self.dev.volume, 13)

    def test_later_volume_changes_pass(self):
        sv = self.make()
        sv.feed(ANNOUNCE)
        self.now += WINDOW + 0.5
        self.dev.volume = 25
        sv.feed(SENDER.format(v=25))                     # Lautstärketaste am iPhone
        self.assertEqual(self.dev.volume, 25)

    def test_quick_reconnect_keeps_volume(self):
        sv = self.make()
        sv.feed(ANNOUNCE)
        self.now += 120
        sv.feed(TEARDOWN)
        self.dev.volume = 22                             # Nutzer hatte inzwischen 22 gewählt
        self.now += 5                                    # nächster Titel: sofort neue Verbindung
        sv.feed(ANNOUNCE)
        self.dev.volume = 22
        sv.feed(SENDER.format(v=30))
        self.assertEqual(self.dev.volume, 22)            # nicht zurückgesetzt …
        self.now += GAP + 1
        sv.feed(TEARDOWN)
        self.now += GAP + 1
        sv.feed(ANNOUNCE)                                # … aber nach längerer Pause schon
        self.assertEqual(self.dev.volume, 13)

    def test_off_and_errors(self):
        sv = self.make(start=0)
        sv.feed(ANNOUNCE)
        self.assertEqual(self.dev.volume, 40)
        sv = StartVolume(lambda: (_ for _ in ()).throw(OSError("weg")), self.logs.append, 13,
                         clock=lambda: 0.0, background=False)
        sv.feed(ANNOUNCE)                                # Fehler wird nur geloggt
        self.assertIn("nicht gesetzt", self.logs[-1])


if __name__ == "__main__":
    unittest.main()
