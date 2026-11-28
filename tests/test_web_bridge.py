"""Tests für Web-Server, Datei-Server und Brücken-/Dienst-Konfiguration (ohne Hardware)."""

import http.client
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fakes import FakeDevice  # noqa: E402

from sonos_tool import bridge, config, media, service, speaker, web  # noqa: E402


class FakeSystem:
    """Ersatz für die Brücke (keine echten Dienste im Test)."""

    def __init__(self):
        self.bridge = True

    def bridge_on(self, forwarded=False):
        return self.bridge

    def set_bridge(self, on, forwarded=False):
        self.bridge = on


class WebServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.device = FakeDevice()
        cls.system = FakeSystem()
        cfg = config.Config()
        cfg.web.host = "127.0.0.1"
        cfg.web.port = 0  # freien Port nehmen (nur im Test erlaubt)
        cache = speaker.SpeakerCache(cfg, finder=lambda c: speaker.Speaker(cls.device, c))
        cls.server = web.create_server(cfg, web.App(cfg, cache, cls.system), log=lambda m: None)
        cls.port = cls.server.server_address[1]
        cls.patch = mock.patch.object(speaker, "local_ips", return_value=set())
        cls.patch.start()
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.patch.stop()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        hdrs = {"Host": f"127.0.0.1:{self.port}"}
        hdrs.update(headers or {})
        data = json.dumps(body).encode() if body is not None else None
        if data is not None:
            hdrs["Content-Type"] = "application/json"
        conn.request(method, path, body=data, headers=hdrs)
        res = conn.getresponse()
        raw = res.read()
        conn.close()
        return res, raw

    def post(self, path, body=None, **kw):
        headers = {"X-Sonos-Tool": "1", **kw.get("headers", {})}
        res, raw = self.request("POST", path, body if body is not None else {}, headers)
        return res.status, json.loads(raw)

    def test_slow_clients_are_dropped_and_capped(self):
        """Slowloris: halbe Anfragen laufen in ein Zeitlimit, zu viele Verbindungen werden abgewiesen."""
        import socket
        import time
        cfg = config.Config()
        cfg.web.host, cfg.web.port = "127.0.0.1", 0
        cache = speaker.SpeakerCache(cfg, finder=lambda c: speaker.Speaker(self.device, c))
        with mock.patch.object(web, "REQUEST_TIMEOUT", 0.5), mock.patch.object(web, "MAX_CONNECTIONS", 3):
            srv = web.create_server(cfg, web.App(cfg, cache), log=lambda m: None)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        addr = srv.server_address
        try:
            slow = [socket.create_connection(addr, timeout=3) for _ in range(3)]
            for c in slow:
                c.sendall(b"GET / HTTP/1.1\r\n")              # Anfrage nie fertig
            time.sleep(0.2)
            extra = socket.create_connection(addr, timeout=3)  # vierte: sofort zu
            self.assertEqual(extra.recv(10), b"")
            extra.close()
            t = time.time()
            self.assertEqual(slow[0].recv(10), b"")           # Zeitlimit schließt die halbe Anfrage
            self.assertLess(time.time() - t, 2.5)
            for c in slow:
                c.close()
            time.sleep(0.2)
            conn = http.client.HTTPConnection(*addr, timeout=3)  # danach wieder normal erreichbar
            conn.request("GET", "/api/health", headers={"Host": "127.0.0.1"})
            self.assertEqual(conn.getresponse().status, 200)
            conn.close()
        finally:
            srv.shutdown()
            srv.server_close()

    def test_index_page(self):
        res, raw = self.request("GET", "/")
        self.assertEqual(res.status, 200)
        self.assertIn(b"apple-mobile-web-app-capable", raw)
        self.assertIn("frame-ancestors 'none'", res.getheader("Content-Security-Policy"))

    def test_tv_page(self):
        for path in ("/tv", "/tv/"):
            res, raw = self.request("GET", path)
            self.assertEqual(res.status, 200)
            self.assertIn(b"MediaPlayPause", raw)   # Fernbedienungstasten
            self.assertIn(b"X-Sonos-Tool", raw)     # nutzt dieselbe geschützte API

    def test_manifest_and_icons(self):
        res, raw = self.request("GET", "/manifest.webmanifest")
        self.assertEqual(json.loads(raw)["display"], "standalone")
        for icon in ("/apple-touch-icon.png", "/icon-192.png", "/icon-512.png"):
            res, raw = self.request("GET", icon)
            self.assertEqual(res.status, 200)
            self.assertTrue(raw.startswith(b"\x89PNG"))

    def test_status(self):
        res, raw = self.request("GET", "/api/status")
        data = json.loads(raw)
        self.assertTrue(data["ok"])
        self.assertEqual(data["status"]["name"], "Wohnzimmer")
        self.assertEqual(data["volume_max"], 70)

    def test_commands(self):
        self.device.uri = "x-rincon-queue:RINCON_1#0"
        code, data = self.post("/api/toggle")
        self.assertEqual(code, 200)
        self.assertEqual(data["status"]["state"], "PLAYING")
        code, data = self.post("/api/volume", {"value": 33})
        self.assertEqual(data["status"]["volume"], 33)
        code, data = self.post("/api/volume", {"delta": -3})
        self.assertEqual(data["status"]["volume"], 30)
        code, data = self.post("/api/volume", {"value": 100})
        self.assertEqual(data["status"]["volume"], 70)  # Maximum
        code, data = self.post("/api/mute")
        self.assertTrue(data["status"]["muted"])
        self.post("/api/mute")

    def test_status_has_sound_and_bridge(self):
        _, raw = self.request("GET", "/api/status")
        data = json.loads(raw)
        self.assertEqual(set(data["eq"]), {"bass", "treble", "loudness"})
        self.assertIs(data["bridge"], True)
        self.assertNotIn("mac", data)                # Mac-Ton gibt es nur im Mac-Fenster

    def test_eq_and_presets(self):
        code, data = self.post("/api/eq", {"bass": 5})
        self.assertEqual((code, data["eq"]["bass"]), (200, 5))
        code, data = self.post("/api/eq", {"treble": 25, "loudness": False})
        self.assertEqual((data["eq"]["treble"], data["eq"]["loudness"]), (10, False))  # auf +10 begrenzt
        code, data = self.post("/api/preset", {"key": "rock"})
        self.assertEqual((data["eq"]["bass"], data["eq"]["treble"]), (4, 3))
        self.assertEqual(self.post("/api/preset", {"key": "metal"})[0], 400)
        self.assertEqual(self.post("/api/eq", {})[0], 400)
        self.assertEqual(self.post("/api/eq", {"loudness": "ja"})[0], 400)
        self.assertEqual(self.post("/api/eq", {"bass": "viel"})[0], 400)
        self.post("/api/eq", {"bass": 3, "treble": 1, "loudness": True})

    def test_bridge_switch(self):
        code, data = self.post("/api/bridge", {"on": False})
        self.assertEqual((code, data["bridge"]), (200, False))
        code, data = self.post("/api/bridge", {"on": True})
        self.assertIs(data["bridge"], True)
        self.assertEqual(self.post("/api/bridge", {"on": "aus"})[0], 400)
        self.assertEqual(self.post("/api/mac_audio", {"target": "builtin"})[0], 404)

    def test_skip_rejected_on_radio(self):
        self.device.uri = "x-rincon-mp3radio://r"
        code, data = self.post("/api/next")
        self.assertEqual(code, 409)
        self.assertIn("aktuellen Quelle", data["error"])
        self.device.uri = "x-rincon-queue:RINCON_1#0"

    def test_bad_input(self):
        self.assertEqual(self.post("/api/volume", {"value": "laut"})[0], 400)
        self.assertEqual(self.post("/api/volume", {})[0], 400)
        self.assertEqual(self.post("/api/explode")[0], 404)

    def test_cover_endpoint(self):
        import os
        from sonos_tool import mac_nowplaying
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"SONOS_TOOL_HOME": tmp}):
            cover = mac_nowplaying.cover_dir() / "mac-spotify.jpg"
            cover.write_bytes(b"\xff\xd8\xff fake jpeg")
            with mock.patch.object(mac_nowplaying, "now_playing", return_value={"cover_path": str(cover)}):
                res, raw = self.request("GET", "/api/cover?k=1")
            self.assertEqual((res.status, res.getheader("Content-Type")), (200, "image/jpeg"))
            self.assertTrue(raw.startswith(b"\xff\xd8"))
            # Dateien außerhalb des Cover-Ordners werden nie ausgeliefert
            with mock.patch.object(mac_nowplaying, "now_playing", return_value={"cover_path": "/etc/hosts"}):
                res, _ = self.request("GET", "/api/cover")
            self.assertEqual(res.status, 404)

    def test_post_without_header_is_rejected(self):
        res, raw = self.request("POST", "/api/pause", {})
        self.assertEqual(res.status, 403)

    def test_foreign_host_header_is_rejected(self):
        res, _ = self.request("GET", "/api/status", headers={"Host": "evil.example.com"})
        self.assertEqual(res.status, 403)

    def test_unreachable_speaker_gives_503(self):
        self.device.unreachable = True
        try:
            res, raw = self.request("GET", "/api/status")
            self.assertEqual(res.status, 503)
            self.assertIn("antwortet nicht", json.loads(raw)["error"])
        finally:
            self.device.unreachable = False


class AccessRuleTests(unittest.TestCase):
    def test_local_clients(self):
        for ip in ("192.168.178.20", "10.1.2.3", "172.16.0.9", "127.0.0.1", "169.254.1.1",
                   "::1", "fe80::1", "::ffff:192.168.1.5"):
            self.assertTrue(web.is_local_client(ip), ip)
        for ip in ("8.8.8.8", "100.64.1.1", "2a00:1450:4001::1", "::ffff:8.8.8.8", "kaputt"):
            self.assertFalse(web.is_local_client(ip), ip)

    def test_hosts(self):
        for h in ("192.168.178.37:8080", "localhost:8080", "macbook.local:8080", "[fe80::1]:8080", "",
                  "mac.fritz.box:8080", "raspberrypi.lan"):
            self.assertTrue(web.is_allowed_host(h), h)
        for h in ("evil.example.com", "rebind.attacker.net:8080"):
            self.assertFalse(web.is_allowed_host(h), h)

    def test_auto_binds_ipv4_only(self):
        self.assertEqual(web.bind_host(config.Config()), "0.0.0.0")


class FileServerTests(unittest.TestCase):
    def test_serves_file_with_ranges(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "Lied Nr 1.mp3"
            f.write_bytes(bytes(range(256)) * 40)  # 10240 Bytes
            with media.FileServer(f, host="127.0.0.1") as srv:
                self.assertIn("Lied%20Nr%201.mp3", srv.url)
                conn = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=5)
                conn.request("GET", srv.url_path)
                r = conn.getresponse()
                self.assertEqual((r.status, len(r.read())), (200, 10240))
                self.assertEqual(r.getheader("Content-Type"), "audio/mpeg")
                conn.request("GET", srv.url_path, headers={"Range": "bytes=100-199"})
                r = conn.getresponse()
                body = r.read()
                self.assertEqual(r.status, 206)
                self.assertEqual(body, f.read_bytes()[100:200])
                self.assertEqual(r.getheader("Content-Range"), "bytes 100-199/10240")
                conn.request("GET", "/falsch/Lied.mp3")
                r = conn.getresponse(); r.read()
                self.assertEqual(r.status, 404)
                conn.close()

    def test_radio_detection(self):
        self.assertTrue(media.looks_like_radio("http://stream.example/live"))
        self.assertFalse(media.looks_like_radio("http://cdn.example/a.MP3?x=1"))


class BridgeTests(unittest.TestCase):
    def test_asset_names(self):
        self.assertEqual(bridge.asset_name("Darwin", "arm64"), "airupnp-macos-arm64-static")
        self.assertEqual(bridge.asset_name("Darwin", "x86_64"), "airupnp-macos-x86_64-static")
        self.assertEqual(bridge.asset_name("Linux", "aarch64"), "airupnp-linux-aarch64-static")
        self.assertEqual(bridge.asset_name("Linux", "armv7l"), "airupnp-linux-arm-static")
        self.assertEqual(bridge.asset_name("Linux", "armv6l"), "airupnp-linux-armv6-static")
        with self.assertRaises(bridge.BridgeError):
            bridge.asset_name("Windows", "AMD64")

    def test_command_line(self):
        cfg = config.Config()
        cfg.bridge.interface = "en0"
        cmd = bridge.command(cfg)
        self.assertIn("-Z", cmd)
        self.assertEqual(cmd[cmd.index("-l") + 1], "500:300")
        self.assertEqual(cmd[cmd.index("-c") + 1], "wav")  # FLAC: Play:1 puffert >10 s
        self.assertEqual(cmd[cmd.index("-b") + 1], "en0")
        self.assertEqual(cmd[cmd.index("-S") + 1], "track")
        self.assertEqual(cmd[cmd.index("-x") + 1], "airupnp.xml")  # relativ, s. bridge.command
        self.assertEqual(bridge.spec(cfg).workdir.name, bridge.paths.app_dir().name)

    def test_launchd_plist_is_valid(self):
        spec = bridge.spec(config.Config())
        data = service.build_plist(spec)
        parsed = plistlib.loads(data)
        self.assertEqual(parsed["Label"], "local.sonos-tool.bridge")
        self.assertTrue(parsed["RunAtLoad"])
        self.assertEqual(parsed["ProcessType"], "Interactive")
        if shutil.which("plutil"):
            with tempfile.NamedTemporaryFile(suffix=".plist") as f:
                f.write(data); f.flush()
                r = subprocess.run(["plutil", "-lint", f.name], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_airupnp_config_has_all_fields(self):
        import xml.etree.ElementTree as ET
        cfg = config.Config()
        cfg.bridge.codec = "mp3:320"
        root = ET.fromstring(bridge.render_config(cfg))
        common = root.find("common")
        for field in ("enabled", "max_volume", "http_length", "stream_type", "upnp_max", "codec",
                      "metadata", "flush", "artwork", "latency", "drift"):
            self.assertIsNotNone(common.find(field), field)
        self.assertEqual(common.findtext("codec"), "mp3:320")
        self.assertEqual(common.findtext("latency"), "500:300")
        self.assertEqual(root.findtext("log_limit"), "5")
        self.assertEqual(common.findtext("max_volume"), "100")      # Standard: keine Umrechnung
        cfg.volume.airplay_max = 35
        self.assertEqual(ET.fromstring(bridge.render_config(cfg)).find("common").findtext("max_volume"), "35")

    def test_airplay_max_validated(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
            f.write("[volume]\nairplay_max = 0\n")
        try:
            with self.assertRaises(config.ConfigError):
                config.load(Path(f.name))
        finally:
            os.unlink(f.name)

    def test_systemd_unit(self):
        spec = bridge.spec(config.Config())
        unit = service.build_unit(spec)
        self.assertIn("Restart=on-failure", unit)
        self.assertIn("-m sonos_tool bridge run", unit)
        self.assertIn("WantedBy=default.target", unit)

    def test_launchd_install_writes_once(self):
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.dict(os.environ, {"SONOS_TOOL_LAUNCHAGENTS": tmp, "SONOS_TOOL_HOME": tmp}):
            svc = service.LaunchdService(bridge.spec(config.Config()))
            self.assertTrue(svc.install())
            self.assertFalse(svc.install())  # unverändert → nichts neu schreiben
            self.assertTrue((Path(tmp) / "local.sonos-tool.bridge.plist").exists())

    def test_log_problem_detection(self):
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.dict(os.environ, {"SONOS_TOOL_HOME": tmp}):
            from sonos_tool import paths
            paths.airupnp_binary().parent.mkdir(parents=True)
            paths.airupnp_binary().write_text("")
            paths.log_dir().mkdir(parents=True)
            paths.airupnp_log().write_text("[12:00] upnp: connect failed: No route to host\n")
            fake = service.ServiceStatus(installed=True, running=True, pid=None)
            with mock.patch.object(bridge, "service_for") as sf, \
                 mock.patch.object(bridge, "airplay_names", return_value=["Wohnzimmer (AirPlay)"]):
                sf.return_value.status.return_value = fake
                ok, lines = bridge.status_report(config.Config())
            self.assertFalse(ok)
            self.assertTrue(any("Lokales Netzwerk" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
