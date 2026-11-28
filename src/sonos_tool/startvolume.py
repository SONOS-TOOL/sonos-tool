"""Feste Startlautstärke für AirPlay.

Beim Verbinden schickt das iPhone bzw. der Mac sofort seine eigene Lautstärke, und
AirConnect stellt den Play:1 darauf ein – oft viel zu laut. Ablauf laut Brücken-Log:

    received ANNOUNCE / SETUP / RECORD       neue Verbindung
    SET PARAMETER volume -20.0               Lautstärke des Senders
    uPNP volume 33                           → Play:1 auf 33
    uPNP setURI … / uPNP play                Ton beginnt erst ca. 1–2 s später

Dieser Wächter liest dieselben Zeilen und stellt den Play:1 bei einer *neuen*
Verbindung auf die Startlautstärke – auch dann, wenn der Sender in den ersten
WINDOW Sekunden seine Lautstärke schickt. Danach regeln iPhone/Mac ganz normal.

„Neu“ heißt: Die letzte Verbindung ist länger als GAP Sekunden vorbei. Kurze Wechsel
(z. B. nächster Titel in manchen Apps) behalten die gerade eingestellte Lautstärke.
"""

from __future__ import annotations

import re
import threading
import time
from typing import Callable

SENDER_VOLUME = re.compile(r"CtrlSetVolume.*uPNP volume (\d+)")
WINDOW = 3.0     # Sekunden nach Verbindungsbeginn, in denen die Sender-Lautstärke überstimmt wird
GAP = 60.0       # so lange muss die letzte Verbindung vorbei sein, damit es als „neu“ zählt


class StartVolume:
    def __init__(self, get_device: Callable, log: Callable[[str], None], start: int,
                 clock: Callable[[], float] = time.monotonic, background: bool = True):
        self.get_device = get_device    # liefert ein soco.SoCo-Objekt (oder wirft)
        self.log = log
        self.start = start              # 0 = aus
        self.clock = clock
        self.background = background
        self._last_end: float | None = None
        self._until = 0.0               # bis wann Sender-Lautstärke überstimmt wird
        self.applied = 0

    @property
    def enabled(self) -> bool:
        return self.start > 0

    def feed(self, line: str) -> None:
        if not self.enabled:
            return
        now = self.clock()
        if "received TEARDOWN" in line:
            self._last_end = now
            self._until = 0.0
        elif "received ANNOUNCE" in line:
            if self._last_end is None or now - self._last_end > GAP:
                self._until = now + WINDOW
                self._set("neue AirPlay-Verbindung")
        elif now <= self._until:
            m = SENDER_VOLUME.search(line)
            if m and int(m.group(1)) != self.start:
                self._set(f"Sender wollte {m.group(1)}")

    def _set(self, reason: str) -> None:
        if self.background:
            threading.Thread(target=self._apply, args=(reason,), daemon=True).start()
        else:
            self._apply(reason)

    def _apply(self, reason: str) -> None:
        try:
            dev = self.get_device()
            if dev.volume != self.start:
                dev.volume = self.start
                self.applied += 1
                self.log(f"Startlautstärke {self.start} gesetzt ({reason}).")
        except Exception as exc:  # noqa: BLE001 - darf die Brücke nie stören
            self.log(f"Startlautstärke konnte nicht gesetzt werden: {exc}")
