"""Tests: Titelinfos der AirPlay-Sitzung aus dem Log der Brücke lesen und bereinigen."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fakes import FakeDevice  # noqa: E402

from sonos_tool import airplay_meta, config, speaker  # noqa: E402

SESSION = """\
[20:26:18.192] handle_rtsp:425 [0x1]: received ANNOUNCE
[20:26:18.199] handle_rtsp:425 [0x1]: received RECORD
[20:26:18.768] HandleRAOP:324 [0x2]: uPNP setURI http://192.168.178.37:57344/stream-0.wav (cookie 0x2)
[20:26:19.004] handle_rtsp:611 [0x1]: received metadata
\tartist: Du hörst auf folgendem Gerät: SONOS
\talbum:
\ttitle:  Yellow • Coldplay • Video verfügbar
[20:26:19.005] handle_rtsp:638 [0x1]: responding:
RTSP/1.0 200 OK
"""
NEXT_SONG = """\
[20:29:40.100] handle_rtsp:611 [0x1]: received metadata
\tartist: Led Zeppelin
\talbum:  Led Zeppelin II (1994 Remaster)
\ttitle:  Whole Lotta Love - 1990 Remaster
"""
EMPTY_META = """\
[20:30:00.000] handle_rtsp:611 [0x1]: received metadata
\tartist:
\talbum:
\ttitle:
"""
TEARDOWN = "[20:31:02.100] handle_rtsp:425 [0x1]: received TEARDOWN\n"
RESTART = "[20:40:00.000] main:1407 Starting airupnp version: v1.12.4\n"


class AirPlayMetaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = Path(self.tmp.name) / "airupnp.log"

    def tearDown(self):
        self.tmp.cleanup()

    def current(self, text):
        self.log.write_text(text, encoding="utf-8")
        return airplay_meta.current(self.log)

    def test_spotify_noise_is_cleaned(self):
        meta = self.current(SESSION)
        self.assertEqual((meta["title"], meta["artist"], meta["album"]), ("Yellow", "Coldplay", ""))
        self.assertEqual(meta["since"], "20:26:19")

    def test_latest_song_wins(self):
        meta = self.current(SESSION + NEXT_SONG)
        self.assertEqual(meta["title"], "Whole Lotta Love - 1990 Remaster")
        self.assertEqual(meta["album"], "Led Zeppelin II (1994 Remaster)")

    def test_empty_metadata_keeps_previous(self):
        self.assertEqual(self.current(SESSION + EMPTY_META)["title"], "Yellow")

    def test_teardown_and_restart_clear(self):
        self.assertIsNone(self.current(SESSION + TEARDOWN))
        self.assertIsNone(self.current(SESSION + RESTART))

    def test_new_session_forgets_old_song(self):
        new = SESSION.replace("20:26", "20:50").split("[20:50:19.004]")[0]   # nur ANNOUNCE/RECORD
        self.assertIsNone(self.current(SESSION + TEARDOWN + new))

    def test_log_is_only_parsed_when_changed(self):
        self.log.write_text(SESSION, encoding="utf-8")
        with mock.patch.object(airplay_meta, "_parse_session", wraps=airplay_meta._parse_session) as parse:
            first = airplay_meta.session(self.log)
            second = airplay_meta.session(self.log)
            self.assertEqual(parse.call_count, 1)          # unverändert → aus dem Zwischenspeicher
            self.assertEqual(first, second)
            with self.log.open("a", encoding="utf-8") as f:
                f.write(NEXT_SONG)
            third = airplay_meta.session(self.log)
            self.assertEqual(parse.call_count, 2)          # gewachsen → neu ausgewertet
        self.assertEqual(third["meta"]["title"], "Whole Lotta Love - 1990 Remaster")

    def test_missing_log(self):
        self.assertIsNone(airplay_meta.current(Path(self.tmp.name) / "fehlt.log"))

    def test_clean_variants(self):
        c = airplay_meta.clean
        self.assertEqual(c({"artist": "Extreme • Video verfügbar", "title": "More Than Words"})["artist"], "Extreme")
        self.assertEqual(c({"artist": "Du hörst auf folgendem Gerät: iPhone",
                            "title": "Nothing Else Matters - Remastered 2021 • Metallica"}),
                         {"title": "Nothing Else Matters - Remastered 2021", "artist": "Metallica", "album": ""})
        self.assertEqual(c({"artist": "AC/DC", "title": "T.N.T.", "album": "High Voltage"})["artist"], "AC/DC")


class SenderTests(unittest.TestCase):
    def test_sender_ip_is_read(self):
        log = SESSION.replace("[20:26:18.768] HandleRAOP",
                              "[20:26:18.800] search_remote_cb:683 [0x1]: found ActiveRemote for AB12 at 192.168.178.36:49619\n"
                              "[20:26:18.768] HandleRAOP")
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "airupnp.log"
            f.write_text(log, encoding="utf-8")
            s = airplay_meta.session(f)
        self.assertEqual(s["sender"], "192.168.178.36")
        self.assertEqual(s["meta"]["title"], "Yellow")


def _status_for(session, mac=None, device="iphonevonanna"):
    dev = FakeDevice(uri="http://192.168.178.37:57344/stream-0.wav")
    dev.get_current_track_info = lambda: {"title": "Streaming from AirConnect", "artist": "", "uri": dev.uri}
    sp = speaker.Speaker(dev, config.Config())
    with mock.patch.object(speaker, "local_ips", return_value={"192.168.178.37"}), \
         mock.patch("sonos_tool.airplay_meta.session", return_value=session), \
         mock.patch("sonos_tool.airplay_meta.device_name", return_value=device), \
         mock.patch("sonos_tool.mac_nowplaying.now_playing", return_value=mac):
        return sp.status()


class StatusWithAirPlayTests(unittest.TestCase):
    META = {"title": "Yellow", "artist": "Coldplay", "album": "Parachutes", "since": "20:26:19"}

    def test_no_session(self):
        st = _status_for(None)
        self.assertEqual((st.title, st.source), ("Musik über AirPlay", "AirPlay"))

    def test_iphone_with_metadata(self):
        st = _status_for({"sender": "192.168.178.36", "meta": self.META})
        self.assertEqual((st.title, st.artist, st.album), ("Yellow", "Coldplay", "Parachutes"))
        self.assertEqual(st.source, "AirPlay · vom iPhone")
        self.assertEqual(st.cover_path, "")

    def test_iphone_without_metadata(self):
        st = _status_for({"sender": "192.168.178.36", "meta": None})
        self.assertEqual(st.title, "Wiedergabe vom iPhone")

    def test_unknown_device(self):
        st = _status_for({"sender": "192.168.178.99", "meta": None}, device="")
        self.assertEqual(st.title, "Wiedergabe über AirPlay")

    def test_mac_with_spotify(self):
        mac = {"app": "spotify", "app_label": "Spotify", "state": "playing", "title": "Creep",
               "artist": "Radiohead", "album": "Pablo Honey", "cover_path": "/tmp/x.jpg", "cover_key": "abc"}
        st = _status_for({"sender": "192.168.178.37", "meta": None}, mac=mac)
        self.assertEqual((st.title, st.artist, st.album), ("Creep", "Radiohead", "Pablo Honey"))
        self.assertEqual(st.source, "AirPlay · Spotify auf dem Mac")
        self.assertEqual((st.cover_path, st.cover_key), ("/tmp/x.jpg", "abc"))

    def test_mac_safari_cannot_skip(self):
        mac = {"app": "com.apple.Safari", "app_label": "Safari", "state": "playing", "title": "Video",
               "artist": "Kanal", "album": "", "cover_path": "", "cover_key": ""}
        st = _status_for({"sender": "192.168.178.37", "meta": None}, mac=mac)
        self.assertEqual(st.title, "Video")
        self.assertFalse(st.can_skip)                     # Safari lässt sich nicht fernsteuern

    def test_mac_spotify_can_skip(self):
        mac = {"app": "com.spotify.client", "app_label": "Spotify", "state": "playing", "title": "Song",
               "artist": "A", "album": "", "cover_path": "", "cover_key": ""}
        self.assertTrue(_status_for({"sender": "192.168.178.37", "meta": None}, mac=mac).can_skip)

    def test_commands_go_to_mac_app(self):
        dev = FakeDevice(uri="http://192.168.178.37:57344/stream-0.wav")
        sp = speaker.Speaker(dev, config.Config())
        with mock.patch.object(speaker, "local_ips", return_value={"192.168.178.37"}), \
             mock.patch("sonos_tool.airplay_meta.session", return_value={"sender": "192.168.178.37", "meta": None}), \
             mock.patch("sonos_tool.mac_nowplaying.control", return_value=True) as control:
            sp.next(); sp.previous(); sp.toggle()
        self.assertEqual([c.args[0] for c in control.call_args_list], ["next", "previous", "playpause"])
        self.assertEqual(dev.calls, [])                   # nichts an den Sonos geschickt

    def test_iphone_commands_go_to_sonos(self):
        dev = FakeDevice()                                # Sonos-Warteschlange: Weiter erlaubt
        sp = speaker.Speaker(dev, config.Config())
        with mock.patch.object(speaker, "local_ips", return_value={"192.168.178.37"}), \
             mock.patch("sonos_tool.airplay_meta.session", return_value={"sender": "192.168.178.36", "meta": None}), \
             mock.patch("sonos_tool.mac_nowplaying.control") as control:
            sp.next()
        control.assert_not_called()
        self.assertEqual(dev.calls, ["next"])

    def test_mac_without_music_app(self):
        st = _status_for({"sender": "192.168.178.37", "meta": None}, mac=None)
        self.assertEqual(st.title, "Wiedergabe vom Mac")


if __name__ == "__main__":
    unittest.main()
