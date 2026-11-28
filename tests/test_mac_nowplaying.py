"""Tests: Was spielt auf dem Mac? (AppleScript wird simuliert)"""

import os
import tempfile
import unittest
from unittest import mock

from sonos_tool import mac_nowplaying as mn

SEP = mn.SEP


def line(app, state, title, artist="A", album="B", art="", tid="1"):
    return SEP.join([app, state, title, artist, album, art, tid])


class NowPlayingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"SONOS_TOOL_HOME": self.tmp.name})
        self.env.start()
        mn._cache = (0.0, None)
        mn._spotify_cover_url = ""

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def run_with(self, spotify="", music=""):
        def fake(script, *args):
            return (spotify if "spotify" in script else music), ""
        with mock.patch.object(mn, "_osascript", side_effect=fake), \
             mock.patch.object(mn, "_query_system", return_value=mn._UNAVAILABLE), \
             mock.patch.object(mn.sys, "platform", "darwin"):
            return mn._query()        # Rückfall-Weg (macOS-Abfrage nicht verfügbar)

    def test_paused_spotify_is_ignored(self):
        # Spotify pausiert, Ton kommt z. B. aus Safari → nicht Spotify anzeigen
        self.assertIsNone(self.run_with(spotify=line("spotify", "paused", "Creep")))

    def test_playing_app_wins_over_paused(self):
        info = self.run_with(spotify=line("spotify", "paused", "Creep"),
                             music=line("music", "playing", "Yellow", tid="ABC"))
        self.assertEqual((info["app_label"], info["title"]), ("Musik", "Yellow"))

    def test_nothing_running(self):
        self.assertIsNone(self.run_with())

    def test_spotify_cover_download(self):
        resp = mock.Mock(ok=True, content=b"\xff\xd8 jpeg", headers={"Content-Type": "image/jpeg"})
        resp.raise_for_status = lambda: None
        with mock.patch("requests.get", return_value=resp) as get:
            info = self.run_with(spotify=line("spotify", "playing", "Creep", art="https://i.scdn.co/image/abc"))
        get.assert_called_once()
        self.assertTrue(info["cover_path"].endswith("mac-spotify.jpg"))
        self.assertTrue(info["cover_key"])
        with open(info["cover_path"], "rb") as f:
            self.assertEqual(f.read(), b"\xff\xd8 jpeg")

    def test_cover_failure_means_no_cover(self):
        with mock.patch("requests.get", side_effect=OSError("kein Netz")):
            info = self.run_with(spotify=line("spotify", "playing", "Creep", art="https://i.scdn.co/image/abc"))
        self.assertEqual(info["title"], "Creep")
        self.assertEqual(info["cover_path"], "")

    def test_permission_hint(self):
        def denied(script, *args):
            return "", "execution error: Not authorized to send Apple events to Spotify. (-1743)"
        mn._permission_problem = ""
        with mock.patch.object(mn, "_osascript", side_effect=denied), \
             mock.patch.object(mn, "_query_system", return_value=mn._UNAVAILABLE), \
             mock.patch.object(mn.sys, "platform", "darwin"):
            self.assertIsNone(mn._query())
        self.assertIn("Automation", mn.permission_hint())


class SystemNowPlayingTests(unittest.TestCase):
    """Weg über „Läuft gerade“ von macOS (Perl-Hilfsskript wird simuliert)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"SONOS_TOOL_HOME": self.tmp.name})
        self.env.start()
        mn._cache = (0.0, None)
        mn._spotify_cover_url = ""
        mn._system_cover_id = ""
        mn._app_cover_cache.clear()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def system(self, bundle, app, title, art_url="", cover=""):
        return {"app": bundle, "app_label": app, "state": "playing", "title": title, "artist": "X",
                "album": "", "art_url": art_url, "cover_path": cover, "id": f"{bundle}|{title}|X"}

    def query(self, system, osascript=lambda s, *a: ("", "")):
        with mock.patch.object(mn, "_query_system", return_value=system), \
             mock.patch.object(mn, "_osascript", side_effect=osascript), \
             mock.patch.object(mn.sys, "platform", "darwin"):
            return mn._query()

    def test_safari_with_artwork_url(self):
        resp = mock.Mock(content=b"\xff\xd8 thumb", headers={"Content-Type": "image/jpeg"})
        resp.raise_for_status = lambda: None
        with mock.patch("requests.get", return_value=resp):
            info = self.query(self.system("com.apple.Safari", "Safari", "Video-Titel",
                                          art_url="https://i.ytimg.com/vi/abc/hq.jpg"))
        self.assertEqual((info["app_label"], info["title"]), ("Safari", "Video-Titel"))
        self.assertTrue(info["cover_path"].endswith("mac-system-url.img"))
        self.assertTrue(info["cover_key"])

    def test_browser_without_artwork(self):
        info = self.query(self.system("com.google.Chrome", "Google Chrome", "Irgendwas"))
        self.assertEqual(info["title"], "Irgendwas")
        self.assertEqual(info["cover_path"], "")

    def test_spotify_cover_comes_from_app(self):
        art = "https://i.scdn.co/image/xyz"
        line = SEP.join(["spotify", "playing", "Hallelujah", "Jeff Buckley", "Grace", art, "id1"])
        resp = mock.Mock(content=b"\xff\xd8 cover", headers={"Content-Type": "image/jpeg"})
        resp.raise_for_status = lambda: None
        with mock.patch("requests.get", return_value=resp) as get:
            info = self.query(self.system("com.spotify.client", "Spotify", "Hallelujah"),
                              osascript=lambda s, *a: (line if "spotify" in s else "", ""))
        get.assert_called_once_with(art, timeout=4)
        self.assertTrue(info["cover_path"].endswith("mac-spotify.jpg"))

    def test_app_cover_only_on_track_change(self):
        mn._app_cover_cache.clear()
        calls = []
        sys1 = self.system("com.spotify.client", "Spotify", "Song A")
        with mock.patch.object(mn, "_app_cover", side_effect=lambda b: calls.append(b) or "/x/cover.jpg"):
            for _ in range(3):
                mn._cache = (0.0, None)
                info = self.query(dict(sys1))
            self.assertEqual(len(calls), 1)               # gleicher Titel → kein AppleScript mehr
            self.assertEqual(info["cover_path"], "/x/cover.jpg")
            mn._cache = (0.0, None)
            self.query(self.system("com.spotify.client", "Spotify", "Song B"))
            self.assertEqual(len(calls), 2)               # neuer Titel → einmal neu holen

    def test_nothing_playing_asks_no_app(self):
        calls = []
        info = self.query(None, osascript=lambda s, *a: calls.append(s) or ("", ""))
        self.assertIsNone(info)
        self.assertEqual(calls, [])                   # keine AppleScript-Abfrage nötig

    @unittest.skipUnless(mn.sys.platform == "darwin", "nur auf dem Mac")
    def test_real_helper_runs(self):
        result = mn._query_system()                   # echte Abfrage, nur lesend
        self.assertTrue(result is None or result is mn._UNAVAILABLE or "title" in result)


class ControlTests(unittest.TestCase):
    """Befehle an Spotify/Musik, wenn der Mac per AirPlay sendet."""

    def setUp(self):
        mn._cache = (0.0, None)

    def with_app(self, app):
        mn._cache = (9e12, {"app": app, "state": "playing", "title": "X", "artist": "Y", "album": "", "id": "1"})

    def test_spotify_next(self):
        self.with_app("com.spotify.client")
        with mock.patch.object(mn, "_osascript", return_value=("", "")) as osa:
            self.assertTrue(mn.control("next"))
        osa.assert_called_once_with('tell application id "com.spotify.client" to next track')

    def test_music_pause(self):
        self.with_app("com.apple.Music")
        with mock.patch.object(mn, "_osascript", return_value=("", "")) as osa:
            self.assertTrue(mn.control("pause"))
        self.assertIn('application id "com.apple.Music" to pause', osa.call_args[0][0])

    def test_browser_not_controllable(self):
        self.with_app("com.apple.Safari")
        with mock.patch.object(mn, "_osascript") as osa:
            self.assertFalse(mn.control("next"))
        osa.assert_not_called()

    def test_permission_error_falls_back(self):
        self.with_app("com.spotify.client")
        with mock.patch.object(mn, "_osascript", return_value=("", "Not authorized (-1743)")):
            self.assertFalse(mn.control("next"))


if __name__ == "__main__":
    unittest.main()
