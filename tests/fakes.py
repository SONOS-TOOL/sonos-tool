"""Simulierter Sonos-Lautsprecher für Tests ohne Hardware."""

from soco.exceptions import SoCoUPnPException


class FakeDevice:
    def __init__(self, name="Wohnzimmer", ip="192.168.178.50", uri="x-rincon-queue:RINCON_1#0"):
        self.player_name = name
        self.ip_address = ip
        self.volume = 20
        self.mute = False
        self.bass = 3
        self.treble = 1
        self.loudness = True
        self.state = "PAUSED_PLAYBACK"
        self.uri = uri
        self.group = None
        self.calls = []
        self.unreachable = False

    def _net(self):
        if self.unreachable:
            raise ConnectionError("simuliert: keine Verbindung")

    def get_speaker_info(self):
        self._net()
        return {"model_name": "Sonos Play:1"}

    def get_current_transport_info(self):
        self._net()
        return {"current_transport_state": self.state}

    def get_current_track_info(self):
        self._net()
        return {"title": "Testlied", "artist": "Testband", "album": "Album", "album_art": "",
                "position": "0:01:00", "duration": "0:03:00", "uri": self.uri}

    def play(self):
        self._net(); self.calls.append("play"); self.state = "PLAYING"

    def pause(self):
        self._net(); self.calls.append("pause"); self.state = "PAUSED_PLAYBACK"

    def stop(self):
        self._net(); self.calls.append("stop"); self.state = "STOPPED"

    def next(self):
        self._net()
        if not self.uri.startswith("x-rincon-queue"):
            raise SoCoUPnPException("Transition not available", "701", "<xml/>")
        self.calls.append("next")

    def previous(self):
        self.next()

    def play_uri(self, uri, title="", force_radio=False):
        self._net(); self.calls.append(("play_uri", uri, force_radio)); self.uri = uri; self.state = "PLAYING"
