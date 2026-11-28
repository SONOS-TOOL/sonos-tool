"""Brücke auf einem anderen Gerät (z. B. Raspberry Pi): Einstellung, Fernsteuerung, Schleifenschutz.

Der „Pi“ ist hier ein echter Web-Server im Test (mit simulierter Brücke), der „Mac“ spricht
über HTTP mit ihm – genau wie im echten Betrieb.
"""

import io
import json
import os
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fakes import FakeDevice  # noqa: E402

from sonos_tool import cli, config, power, remote, speaker, web  # noqa: E402
from sonos_tool.errors import ConfigError, ToolError  # noqa: E402


class FakeBridge:
    def __init__(self):
        self.bridge = True
        self.calls = []

    def bridge_on(self, forwarded=False):
        return self.bridge

    def set_bridge(self, on, forwarded=False):
        self.calls.append(on)
        self.bridge = on


class _Running:
    running = True


class _FakeService:
    def __init__(self, spec):
        pass

    def status(self):
        return _Running()


def start_server(cfg, device, system):
    cache = speaker.SpeakerCache(cfg, finder=lambda c: speaker.Speaker(device, c))
    srv = web.create_server(cfg, web.App(cfg, cache, system), log=lambda m: None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def server_cfg():
    cfg = config.Config()
    cfg.web.host = "127.0.0.1"
    cfg.web.port = 0
    return cfg


class RemoteBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ips = mock.patch.object(speaker, "local_ips", return_value=set())
        cls.ips.start()
        cls.device = FakeDevice()
        cls.pi = FakeBridge()
        cls.server = start_server(server_cfg(), cls.device, cls.pi)
        cls.addr = f"127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.ips.stop()

    def mac_cfg(self):
        cfg = config.Config()
        cfg.bridge.remote = self.addr
        return cfg

    def setUp(self):
        self.pi.bridge = True
        self.pi.calls.clear()

    def test_mac_reads_and_switches_the_pi_bridge(self):
        cfg = self.mac_cfg()
        self.assertIs(power.bridge_running(cfg), True)
        power.set_bridge(cfg, False)
        self.assertEqual(self.pi.calls, [False])
        self.assertIs(power.bridge_running(cfg), False)

    def test_power_state_and_on_off_follow_the_pi(self):
        cfg = self.mac_cfg()
        with mock.patch.object(power, "service_for", _FakeService):
            st = power.state(cfg)
            self.assertTrue(st.on)                       # Symbol „an“, obwohl hier keine Brücke läuft
            self.assertEqual(st.label, f"an (Brücke auf {self.addr})")
            power.turn_off(cfg)                          # wie der AirPlay-Schalter in der Menüleiste
            self.assertFalse(power.state(cfg).on)
            power.turn_on(cfg)
            self.assertTrue(power.state(cfg).on)
        self.assertEqual(self.pi.calls, [False, True])

    def test_bridge_state_works_without_speaker(self):
        self.device.unreachable = True
        try:
            self.assertIs(remote.bridge_on(self.addr), True)
            self.assertFalse(remote.set_bridge(self.addr, False))
        finally:
            self.device.unreachable = False

    def test_unreachable_pi(self):
        cfg = config.Config()
        cfg.bridge.remote = "127.0.0.1:9"            # dort lauscht niemand
        self.assertIsNone(power.bridge_running(cfg))
        with mock.patch.object(power, "service_for", _FakeService):
            st = power.state(cfg)
        self.assertFalse(st.on)
        self.assertIn("nicht erreichbar", st.label)
        with self.assertRaises(ToolError):
            power.set_bridge(cfg, True)

    def test_no_forwarding_loops(self):
        """Ein Gerät, das selbst weiterleitet, reicht weitergeleitete Anfragen nicht weiter."""
        cfg = server_cfg()
        cfg.bridge.remote = "127.0.0.1:9"
        srv = start_server(cfg, FakeDevice(), web.System(cfg))
        try:
            addr = f"127.0.0.1:{srv.server_address[1]}"
            with self.assertRaises(ToolError):
                remote.bridge_on(addr)                   # meldet keinen Zustand statt im Kreis zu fragen
            with self.assertRaises(ToolError) as ctx:
                remote.set_bridge(addr, True)
            self.assertIn("leitet selbst", str(ctx.exception))
        finally:
            srv.shutdown()
            srv.server_close()


class RemoteSetupTests(unittest.TestCase):
    """`sonos bridge remote …` schreibt die Einstellung und schaltet die Brücke hier ab."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "config.toml"
        self.path.write_text('[speaker]\nname = "Wohnzimmer"\n\n[bridge]\n# Kommentar bleibt\ncodec = "wav"\n')
        self.env = mock.patch.dict(os.environ, {"SONOS_TOOL_CONFIG": str(self.path)})
        self.env.start()
        self.ips = mock.patch.object(speaker, "local_ips", return_value=set())
        self.ips.start()
        self.pi = FakeBridge()
        self.server = start_server(server_cfg(), FakeDevice(), self.pi)
        self.addr = f"127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.ips.stop()
        self.env.stop()
        self.tmp.cleanup()

    def run_cli(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch("sonos_tool.bridge.disable") as disable, \
                mock.patch("sonos_tool.bridge.start") as start, \
                mock.patch.object(cli, "_restart_if_running", return_value=False):
            code = cli.main(list(argv))
        return code, out.getvalue(), disable, start

    def test_set_and_unset(self):
        code, out, disable, _ = self.run_cli("bridge", "remote", self.addr)
        self.assertEqual(code, 0)
        self.assertIn(f"Brücke auf {self.addr} ist an", out)
        self.assertTrue(disable.called)                  # keine zweite Brücke hier
        text = self.path.read_text()
        self.assertIn(f'remote = "{self.addr}"', text)
        self.assertIn("# Kommentar bleibt", text)
        self.assertEqual(config.load(self.path).bridge.remote, self.addr)

        # Neustart der Brücke hier (z. B. durch den Installer) startet keine zweite Brücke
        code, out, _, start = self.run_cli("bridge", "start")
        self.assertEqual(code, 0)
        self.assertFalse(start.called)
        self.assertIn("keine zweite Brücke", out)

        # `sonos off` schaltet die Brücke auf dem Pi
        code, out, _, _ = self.run_cli("off")
        self.assertEqual((code, self.pi.bridge), (0, False))

        code, out, _, _ = self.run_cli("bridge", "remote", "aus")
        self.assertEqual(code, 0)
        self.assertEqual(config.load(self.path).bridge.remote, "")

    def test_unreachable_address_changes_nothing(self):
        before = self.path.read_text()
        code, _, disable, _ = self.run_cli("bridge", "remote", "127.0.0.1:9")
        self.assertEqual(code, 1)
        self.assertFalse(disable.called)
        self.assertEqual(self.path.read_text(), before)


class SetValueTests(unittest.TestCase):
    def test_insert_replace_remove_and_new_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "config.toml"
            p.write_text('[bridge]\ncodec = "wav"\n\n[web]\nport = 8080\n')
            config.set_value("bridge", "remote", "sonospi.local", p)
            self.assertEqual(config.load(p).bridge.remote, "sonospi.local")
            self.assertLess(p.read_text().index("remote"), p.read_text().index("[web]"))
            config.set_value("bridge", "remote", "192.168.178.60:8081", p)
            self.assertEqual(p.read_text().count("remote ="), 1)
            config.set_value("bridge", "remote", None, p)
            self.assertNotIn("remote", p.read_text())
            config.set_value("volume", "step", None, p)            # nichts zu entfernen
            p2 = Path(tmp) / "neu.toml"
            config.set_value("bridge", "remote", "pi.local", p2)   # Datei gibt es noch nicht
            self.assertEqual(config.load(p2).bridge.remote, "pi.local")

    def test_invalid_value_leaves_file_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "config.toml"
            p.write_text('[bridge]\ncodec = "wav"\n')
            with self.assertRaises(ConfigError):
                config.set_value("bridge", "remote", "http://kaputt/", p)
            self.assertEqual(p.read_text(), '[bridge]\ncodec = "wav"\n')
            self.assertEqual([f.name for f in Path(tmp).iterdir()], ["config.toml"])

    def test_example_config_has_remote(self):
        example = Path(__file__).resolve().parent.parent / "config.example.toml"
        self.assertEqual(config.load(example).bridge.remote, "")


if __name__ == "__main__":
    unittest.main()
