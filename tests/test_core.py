"""Tests für Konfiguration, Lautsprecher-Logik, Suche und CLI (ohne Hardware).

Ausführen:  python -m unittest discover -s tests -v
"""

import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fakes import FakeDevice  # noqa: E402

from sonos_tool import cli, config, speaker  # noqa: E402
from sonos_tool.errors import ConfigError, SpeakerError, SpeakerUnreachable, ToolError  # noqa: E402


class TempHome(unittest.TestCase):
    """Jeder Test bekommt ein eigenes, leeres Datenverzeichnis."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"SONOS_TOOL_HOME": self.tmp.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def write_config(self, text: str) -> Path:
        p = Path(self.tmp.name) / "config.toml"
        p.write_text(text, encoding="utf-8")
        return p


class ConfigTests(TempHome):
    def test_defaults_without_file(self):
        cfg = config.load()
        self.assertEqual(cfg.web.port, 8080)
        self.assertEqual(cfg.volume.max, 70)
        self.assertIsNone(cfg.path)

    def test_example_file_is_valid(self):
        example = Path(__file__).resolve().parent.parent / "config.example.toml"
        cfg = config.load(example)
        self.assertEqual(cfg.bridge.latency, "500:300")
        self.assertEqual(cfg.bridge.stream_type, "track")
        self.assertTrue(cfg.bridge.guard)

    def test_values_are_read(self):
        self.write_config('[speaker]\nip = "192.168.1.9"\n[volume]\nmax = 40\n')
        cfg = config.load()
        self.assertEqual(cfg.speaker.ip, "192.168.1.9")
        self.assertEqual(cfg.volume.max, 40)

    def test_syntax_error_is_explained(self):
        self.write_config('[speaker]\nip = 192.168.1.9\n')
        with self.assertRaises(ConfigError) as ctx:
            config.load()
        self.assertIn("fehlerhaft", str(ctx.exception))

    def test_unknown_key(self):
        self.write_config('[speaker]\nipp = "1.2.3.4"\n')
        with self.assertRaises(ConfigError) as ctx:
            config.load()
        self.assertIn("Unbekannte Einstellung 'ipp'", str(ctx.exception))

    def test_wrong_type(self):
        self.write_config('[web]\nport = "8080"\n')
        with self.assertRaisesRegex(ConfigError, "ganze Zahl"):
            config.load()

    def test_invalid_ip(self):
        self.write_config('[speaker]\nip = "192.168.1"\n')
        with self.assertRaisesRegex(ConfigError, "keine gültige IP"):
            config.load()

    def test_prefer_ip_needs_ip(self):
        self.write_config('[speaker]\nprefer_ip = true\n')
        with self.assertRaisesRegex(ConfigError, "braucht auch eine ip"):
            config.load()

    def test_stream_type(self):
        self.write_config('[bridge]\nstream_type = "track"\ncodec = "mp3:320"\n')
        self.assertEqual(config.load().bridge.stream_type, "track")
        self.write_config('[bridge]\nstream_type = "schnell"\n')
        with self.assertRaisesRegex(ConfigError, "stream_type"):
            config.load()

    def test_track_with_wav_needs_guard(self):
        self.write_config('[bridge]\nstream_type = "track"\ncodec = "wav"\nguard = false\n')
        with self.assertRaisesRegex(ConfigError, "gefährlich"):
            config.load()
        self.write_config('[bridge]\nstream_type = "track"\ncodec = "wav"\nguard = true\n')
        self.assertTrue(config.load().bridge.guard)
        self.write_config('[bridge]\nstream_type = "track"\ncodec = "aac:256"\n')
        self.assertEqual(config.load().bridge.codec, "aac:256")   # komprimiert ist ok

    def test_bad_codec_and_latency(self):
        self.write_config('[bridge]\ncodec = "ogg"\n')
        with self.assertRaisesRegex(ConfigError, "codec"):
            config.load()
        self.write_config('[bridge]\nlatency = "viel"\n')
        with self.assertRaisesRegex(ConfigError, "latency"):
            config.load()


class SpeakerTests(TempHome):
    def make(self, **kw):
        cfg = config.Config()
        dev = FakeDevice(**kw)
        return speaker.Speaker(dev, cfg), dev

    def test_status(self):
        sp, dev = self.make()
        with mock.patch.object(speaker, "local_ips", return_value=set()):
            st = sp.status()
        self.assertEqual(st.name, "Wohnzimmer")
        self.assertEqual(st.model, "Sonos Play:1")
        self.assertEqual(st.state_label, "pausiert")
        self.assertEqual(st.title, "Testlied")
        self.assertEqual(st.source, "Sonos-Warteschlange")
        self.assertTrue(st.can_skip)

    def test_airconnect_placeholder_title(self):
        sp, dev = self.make(uri="http://192.168.178.37:51234/stream-0.wav")
        dev.get_current_track_info = lambda: {"title": "Streaming from AirConnect", "artist": "",
                                              "uri": dev.uri}
        with mock.patch.object(speaker, "local_ips", return_value={"192.168.178.37"}), \
             mock.patch("sonos_tool.airplay_meta.session", return_value=None):
            st = sp.status()
        self.assertEqual(st.title, "Musik über AirPlay")
        self.assertEqual(st.source, "AirPlay")

    def test_volume_is_clamped_to_max(self):
        sp, dev = self.make()
        self.assertEqual(sp.set_volume(95), 70)
        self.assertEqual(dev.volume, 70)
        self.assertEqual(sp.set_volume(-3), 0)
        dev.volume = 68
        self.assertEqual(sp.change_volume(+5), 70)
        self.assertEqual(sp.change_volume(-10), 60)

    def test_toggle(self):
        sp, dev = self.make()
        self.assertEqual(sp.toggle(), "spielt")
        self.assertEqual(sp.toggle(), "pausiert")
        self.assertEqual(dev.calls, ["play", "pause"])

    def test_mute(self):
        sp, dev = self.make()
        self.assertTrue(sp.toggle_mute())
        self.assertTrue(dev.mute)
        sp.set_mute(False)
        self.assertFalse(dev.mute)

    def test_skip_on_stream_gives_friendly_error(self):
        sp, _ = self.make(uri="x-rincon-mp3radio://radio.example/stream")
        with self.assertRaises(SpeakerError) as ctx:
            sp.next()
        self.assertIn("geht mit der aktuellen Quelle nicht", str(ctx.exception))
        self.assertIn("AirPlay", ctx.exception.hint)

    def test_unreachable(self):
        sp, dev = self.make()
        dev.unreachable = True
        with self.assertRaises(SpeakerUnreachable) as ctx:
            sp.play()
        self.assertIn("192.168.178.50 antwortet nicht", str(ctx.exception))

    def test_classify_source(self):
        self.assertEqual(speaker.classify_source("http://192.168.178.37:49152/stream.flac", {"192.168.178.37"}),
                         ("AirPlay-Brücke / dieser Rechner", True))
        self.assertEqual(speaker.classify_source("x-rincon-mp3radio://x"), ("Radio", False))
        self.assertEqual(speaker.classify_source("https://cdn.example/a.mp3"), ("Stream", False))
        self.assertEqual(speaker.classify_source(""), ("keine", False))
        self.assertEqual(speaker.classify_source(
            "x-sonos-vli:RINCON_B8E93751BC9201400:2,spotify:db4f630dca35"), ("Spotify Connect", True))


class DiscoveryTests(TempHome):
    def test_discovery_picks_by_name(self):
        devs = {FakeDevice("Küche", "10.0.0.2"), FakeDevice("Wohnzimmer", "10.0.0.3")}
        cfg = config.Config()
        cfg.speaker.name = "wohnzimmer"
        with mock.patch("soco.discover", return_value=devs):
            sp = speaker.find(cfg)
        self.assertEqual(sp.ip, "10.0.0.3")
        # gefundene IP wird gemerkt
        self.assertEqual(speaker._load_last_ip(), "10.0.0.3")

    def test_unknown_name_lists_found_devices(self):
        cfg = config.Config()
        cfg.speaker.name = "Bad"
        with mock.patch("soco.discover", return_value={FakeDevice("Küche", "10.0.0.2")}):
            with self.assertRaisesRegex(SpeakerError, "Gefunden wurden: „Küche“"):
                speaker.find(cfg)

    def test_fallback_to_config_ip(self):
        cfg = config.Config()
        cfg.speaker.ip = "192.168.178.50"
        with mock.patch("soco.discover", return_value=None), \
             mock.patch.object(speaker, "_probe", return_value=FakeDevice()) as probe:
            sp = speaker.find(cfg)
        probe.assert_called_with("192.168.178.50")
        self.assertEqual(sp.ip, "192.168.178.50")

    def test_prefer_ip_skips_discovery(self):
        cfg = config.Config()
        cfg.speaker.ip = "192.168.178.50"
        cfg.speaker.prefer_ip = True
        with mock.patch("soco.discover") as disc, \
             mock.patch.object(speaker, "_probe", return_value=FakeDevice()):
            speaker.find(cfg)
        disc.assert_not_called()

    def test_nothing_found_gives_helpful_hint(self):
        cfg = config.Config()
        with mock.patch("soco.discover", return_value=None):
            with self.assertRaises(SpeakerError) as ctx:
                speaker.find(cfg)
        self.assertIn("Kein Sonos-Lautsprecher gefunden", str(ctx.exception))
        self.assertIn("Lokales Netzwerk", ctx.exception.hint)
        self.assertIn("[speaker] ip", ctx.exception.hint)

    def test_cache_rediscovers_after_unreachable(self):
        first, second = FakeDevice(ip="10.0.0.5"), FakeDevice(ip="10.0.0.6")
        first.unreachable = True
        cfg = config.Config()
        found = iter([speaker.Speaker(first, cfg), speaker.Speaker(second, cfg)])
        cache = speaker.SpeakerCache(cfg, finder=lambda c: next(found))
        cache.run(lambda s: s.play())
        self.assertEqual(second.calls, ["play"])


class CliTests(TempHome):
    def run_cli(self, *argv, device=None):
        device = device or FakeDevice()
        sp = speaker.Speaker(device, config.Config())
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "_speaker", return_value=sp), \
             mock.patch.object(speaker, "local_ips", return_value=set()), \
             redirect_stdout(out), redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue(), device

    def test_parse_volume(self):
        self.assertEqual(cli.parse_volume("30", 5), ("set", 30))
        self.assertEqual(cli.parse_volume("+5", 5), ("delta", 5))
        self.assertEqual(cli.parse_volume("-12", 5), ("delta", -12))
        self.assertEqual(cli.parse_volume("+", 4), ("delta", 4))
        self.assertEqual(cli.parse_volume("-", 4), ("delta", -4))
        for bad in ("abc", "101", "3.5", ""):
            with self.assertRaises(ToolError):
                cli.parse_volume(bad, 5)

    def test_status(self):
        code, out, _, _ = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertIn("Wohnzimmer", out)
        self.assertIn("Lautstärke:  20", out)
        self.assertIn("Testband – Testlied", out)

    def test_vol_set(self):
        code, out, _, dev = self.run_cli("vol", "30")
        self.assertEqual((code, dev.volume), (0, 30))
        self.assertIn("Lautstärke: 30", out)

    def test_vol_negative_delta(self):
        code, out, _, dev = self.run_cli("vol", "-5")
        self.assertEqual((code, dev.volume), (0, 15))

    def test_vol_above_max_is_capped_with_notice(self):
        code, out, _, dev = self.run_cli("vol", "90")
        self.assertEqual(dev.volume, 70)
        self.assertIn("begrenzt auf das Maximum 70", out)

    def test_vol_invalid(self):
        code, _, err, _ = self.run_cli("vol", "laut")
        self.assertEqual(code, 1)
        self.assertIn("Fehler: „laut“ ist keine gültige Lautstärke", err)

    def test_pause_play_mute(self):
        _, _, _, dev = self.run_cli("play")
        self.assertEqual(dev.state, "PLAYING")
        _, out, _, dev = self.run_cli("pause", device=dev)
        self.assertEqual(dev.state, "PAUSED_PLAYBACK")
        self.run_cli("mute", device=dev)
        self.assertTrue(dev.mute)
        self.run_cli("unmute", device=dev)
        self.assertFalse(dev.mute)

    def test_next_on_radio_exit_code(self):
        code, _, err, _ = self.run_cli("next", device=FakeDevice(uri="x-rincon-mp3radio://r"))
        self.assertEqual(code, 1)
        self.assertIn("geht mit der aktuellen Quelle nicht", err)

    def test_play_url(self):
        _, out, _, dev = self.run_cli("play", "https://radio.example/live")
        self.assertEqual(dev.calls[-1], ("play_uri", "https://radio.example/live", True))
        _, out, _, dev = self.run_cli("play", "https://cdn.example/song.mp3")
        self.assertEqual(dev.calls[-1], ("play_uri", "https://cdn.example/song.mp3", False))

    def test_play_unsupported_file(self):
        f = Path(self.tmp.name) / "notiz.txt"
        f.write_text("x")
        code, _, err, _ = self.run_cli("play", str(f))
        self.assertEqual(code, 1)
        self.assertIn("kann der Play:1 nicht abspielen", err)

    def test_broken_config_is_reported(self):
        self.write_config("[speaker\n")
        code, _, err, _ = self.run_cli("status")
        self.assertEqual(code, 1)
        self.assertIn("Konfigurationsdatei ist fehlerhaft", err)

    def test_eq_show(self):
        code, out, _, _ = self.run_cli("eq")
        self.assertEqual(code, 0)
        self.assertIn("Klang: Benutzerdefiniert – Bass +3 · Höhen +1 · Loudness an", out)

    def test_eq_set_values(self):
        _, out, _, dev = self.run_cli("eq", "bass", "-2")
        self.assertEqual(dev.bass, -2)
        self.assertIn("Bass -2", out)
        _, _, _, dev = self.run_cli("eq", "höhen", "4", device=dev)
        self.assertEqual(dev.treble, 4)
        _, _, _, dev = self.run_cli("eq", "bass", "+", device=dev)
        self.assertEqual(dev.bass, -1)
        _, _, _, dev = self.run_cli("eq", "treble", "-", device=dev)
        self.assertEqual(dev.treble, 3)
        _, _, _, dev = self.run_cli("klang", "loudness", "aus", device=dev)
        self.assertFalse(dev.loudness)

    def test_eq_neutral(self):
        _, out, _, dev = self.run_cli("eq", "neutral")
        self.assertEqual((dev.bass, dev.treble, dev.loudness), (0, 0, True))
        self.assertIn("Bass 0 · Höhen 0 · Loudness an", out)

    def test_eq_presets(self):
        code, out, _, dev = self.run_cli("eq", "preset", "rock")
        self.assertEqual((code, dev.bass, dev.treble, dev.loudness), (0, 4, 3, True))   # Loudness bleibt
        self.assertIn("Klang: Rock – Bass +4 · Höhen +3", out)
        _, _, _, dev = self.run_cli("eq", "preset", "Sprache", device=dev)
        self.assertEqual((dev.bass, dev.treble), (-3, 3))
        _, out, _, _ = self.run_cli("eq", "preset", device=dev)
        self.assertIn("sprache", out)
        self.assertIn("← aktuell", out)
        code, _, err, _ = self.run_cli("eq", "preset", "techno")
        self.assertEqual(code, 1)
        self.assertIn("gibt es nicht", err)

    def test_preset_detection(self):
        from sonos_tool.speaker import EQ_PRESETS, find_preset, preset_for
        self.assertEqual(preset_for({"bass": 6, "treble": 1}), "hiphop")
        self.assertIsNone(preset_for({"bass": 4, "treble": 1}))
        self.assertEqual(find_preset("Hip-Hop"), "hiphop")
        self.assertEqual(find_preset("bass-boost"), "bassboost")
        pairs = [(b, t) for _, b, t in EQ_PRESETS.values()]
        self.assertEqual(len(pairs), len(set(pairs)))      # eindeutig erkennbar

    def test_eq_limits_and_errors(self):
        code, _, err, dev = self.run_cli("eq", "bass", "11")
        self.assertEqual(code, 1)
        self.assertIn("-10 bis +10", err)
        self.assertEqual(dev.bass, 3)  # unverändert
        code, _, err, _ = self.run_cli("eq", "loudness", "vielleicht")
        self.assertEqual(code, 1)
        code, _, err, _ = self.run_cli("eq", "bass")
        self.assertIn("Wert fehlt", err)
        dev = FakeDevice(); dev.bass = 10
        _, _, _, dev = self.run_cli("eq", "bass", "+", device=dev)
        self.assertEqual(dev.bass, 10)  # am Maximum geklemmt

    def test_no_command_shows_help(self):
        code, out, _, _ = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIn("Beispiele", out)


if __name__ == "__main__":
    unittest.main()
