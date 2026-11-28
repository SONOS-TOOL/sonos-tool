"""Tests für den Rauschschutz und die Aufsicht der Brücke (ohne Hardware)."""

import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from sonos_tool import bridge, config, guard

REAL_LINE = "Content-Range: bytes 46278955-48376108/*"   # aus dem echten Log vom 27.11.


class FakeTransport:
    def __init__(self, dev):
        self.dev = dev

    def GetMediaInfo(self, args):
        self.dev.calls.append("GetMediaInfo")
        return {"CurrentURI": self.dev.uri, "CurrentURIMetaData": "<DIDL>AirConnect</DIDL>"}

    def SetAVTransportURI(self, args):
        d = dict(args)
        self.dev.calls.append(("SetURI", d["CurrentURI"], d["CurrentURIMetaData"]))


class RescueDevice:
    def __init__(self, muted=False, uri="http://192.168.178.37:5000/stream-0.wav", fail=False):
        self._mute = muted
        self.uri = uri
        self.fail = fail
        self.calls = []
        self.mute_history = []
        self.avTransport = FakeTransport(self)

    @property
    def mute(self):
        return self._mute

    @mute.setter
    def mute(self, value):
        self.mute_history.append(value)
        self._mute = value

    def play(self):
        if self.fail:
            raise ConnectionError("simuliert")
        self.calls.append("play")

    def get_current_transport_info(self):
        return {"current_transport_state": "PLAYING"}


def wait_idle(g: guard.Guard, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        if g._busy.acquire(blocking=False):
            g._busy.release()
            return
        time.sleep(0.02)
    raise AssertionError("Rettung wurde nicht fertig")


class DetectionTests(unittest.TestCase):
    def test_real_incident_is_detected(self):
        self.assertEqual(guard.misaligned_offset(REAL_LINE), 46278955)

    def test_aligned_and_unrelated_lines(self):
        self.assertIsNone(guard.misaligned_offset("Content-Range: bytes 46278956-48376108/*"))   # durch 4 teilbar
        self.assertIsNone(guard.misaligned_offset("Content-Range: bytes 0-100/*"))
        self.assertIsNone(guard.misaligned_offset("[20:44:03.126] http_read_line: read error"))


class RescueTests(unittest.TestCase):
    def make(self, dev):
        notes = []
        return guard.Guard(lambda: dev, notes.append), notes

    def test_rescue_mutes_resets_stream_and_unmutes(self):
        dev = RescueDevice()
        g, notes = self.make(dev)
        self.assertTrue(g.feed(REAL_LINE))
        wait_idle(g)
        self.assertEqual(dev.mute_history, [True, False])         # stumm → wieder laut
        self.assertIn(("SetURI", dev.uri, "<DIDL>AirConnect</DIDL>"), dev.calls)   # dieselbe Adresse + Beschreibung
        self.assertIn("play", dev.calls)
        self.assertEqual(g.rescues, 1)
        self.assertTrue(any("spielt wieder" in n for n in notes))

    def test_already_muted_stays_muted(self):
        dev = RescueDevice(muted=True)
        g, _ = self.make(dev)
        g.feed(REAL_LINE)
        wait_idle(g)
        self.assertEqual(dev.mute_history, [])                    # nichts angefasst
        self.assertTrue(dev.mute)

    def test_failure_keeps_speaker_muted(self):
        dev = RescueDevice(fail=True)
        g, notes = self.make(dev)
        g.feed(REAL_LINE)
        wait_idle(g)
        self.assertTrue(dev.mute)                                 # Sicherheit: nicht wieder laut
        self.assertTrue(any("bleibt stumm" in n for n in notes))

    def test_disabled_guard_does_nothing(self):
        dev = RescueDevice()
        g = guard.Guard(lambda: dev, lambda m: None, enabled=False)
        self.assertFalse(g.feed(REAL_LINE))
        self.assertEqual(dev.calls, [])

    def test_only_one_rescue_at_a_time(self):
        dev = RescueDevice()
        block = threading.Event()
        g = guard.Guard(lambda: (block.wait(2), dev)[1], lambda m: None)
        self.assertTrue(g.feed(REAL_LINE))
        self.assertFalse(g.feed(REAL_LINE))                      # zweite Meldung während Rettung
        block.set()
        wait_idle(g)


class SupervisorTests(unittest.TestCase):
    def test_supervisor_logs_and_triggers_guard(self):
        dev = RescueDevice()
        fake_airupnp = [sys.executable, "-c",
                        "print('[20:44:03.100] http_thread_func: got HTTP connection 19', flush=True);"
                        f"print('{REAL_LINE}', flush=True)"]
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.dict(os.environ, {"SONOS_TOOL_HOME": tmp}), \
             mock.patch.object(bridge, "_require_binary", lambda: None), \
             mock.patch.object(bridge, "command", return_value=fake_airupnp), \
             mock.patch("sonos_tool.speaker.find", return_value=mock.Mock(device=dev)):
            Path(tmp).mkdir(exist_ok=True)
            code = bridge.run_supervised(config.Config())
            for _ in range(100):                              # Rettung läuft im Hintergrund
                if "play" in dev.calls and dev.mute_history[-1:] == [False]:
                    break
                time.sleep(0.05)
            log = (Path(tmp) / "logs" / "airupnp.log").read_text()
        self.assertEqual(code, 0)
        self.assertIn("Rauschschutz aktiv", log)
        self.assertIn(REAL_LINE, log)
        self.assertIn("Schiefes Fortsetzen erkannt (Byte 46278955)", log)
        self.assertIn("play", dev.calls)

    def test_launchd_runs_supervisor_not_airupnp(self):
        spec = bridge.spec(config.Config())
        self.assertEqual(spec.program[-3:], ["sonos_tool", "bridge", "run"])


if __name__ == "__main__":
    unittest.main()
