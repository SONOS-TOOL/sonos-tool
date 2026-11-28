"""Das ganze Tool ein- und ausschalten (AirPlay-Brücke + Web-Oberfläche).

„Aus“ stoppt beide Dienste und entfernt ihren Autostart: Sie bleiben auch nach
einem Neustart aus, bis man wieder einschaltet. Der Befehl `sonos` im Terminal
und Spotify Connect funktionieren unabhängig davon immer.

Läuft die Brücke auf einem anderen Gerät (``[bridge] remote``, z. B. Raspberry Pi),
bedeutet „an/aus“ die Brücke dort; die Web-Oberfläche hier bleibt unberührt.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass

from . import bridge, paths
from .config import Config
from .service import ServiceSpec, rotate_log, service_for


def web_spec(cfg: Config) -> ServiceSpec:
    return ServiceSpec(
        label="local.sonos-tool.web",
        description="Sonos-Web-Oberfläche",
        program=[sys.executable, "-m", "sonos_tool", "web", "run"],
        log=paths.web_log(),
        workdir=paths.app_dir(),
    )


@dataclass
class PowerState:
    bridge: bool
    web: bool
    remote: str = ""          # Brücke läuft auf diesem Gerät (leer = hier)
    reachable: bool = True    # nur bei remote: antwortet das Gerät?

    @property
    def on(self) -> bool:
        if self.remote:
            return self.bridge
        return self.bridge and self.web

    @property
    def off(self) -> bool:
        if self.remote:
            return not self.bridge
        return not self.bridge and not self.web

    @property
    def label(self) -> str:
        if self.remote:
            if not self.reachable:
                return f"{self.remote} nicht erreichbar"
            return f"{'an' if self.bridge else 'aus'} (Brücke auf {self.remote})"
        if self.on:
            return "an"
        if self.off:
            return "aus"
        teile = [name for name, running in (("Brücke", self.bridge), ("Web", self.web)) if running]
        return f"teilweise an ({', '.join(teile)})"


def state(cfg: Config) -> PowerState:
    web_running = service_for(web_spec(cfg)).status().running
    if cfg.bridge.remote:
        from . import remote
        from .errors import ToolError
        try:
            return PowerState(remote.bridge_on(cfg.bridge.remote), web_running, cfg.bridge.remote)
        except ToolError:
            return PowerState(False, web_running, cfg.bridge.remote, reachable=False)
    return PowerState(bridge=service_for(bridge.spec(cfg)).status().running, web=web_running)


def bridge_running(cfg: Config) -> bool | None:
    """Läuft die Brücke (hier oder auf dem anderen Gerät)? None = unbekannt."""
    try:
        if cfg.bridge.remote:
            from . import remote
            return remote.bridge_on(cfg.bridge.remote)
        return service_for(bridge.spec(cfg)).status().running
    except Exception:  # noqa: BLE001 - reine Zusatzinfo
        return None


def set_bridge(cfg: Config, on: bool) -> None:
    """Nur die Brücke schalten (hier oder auf dem anderen Gerät)."""
    if cfg.bridge.remote:
        from . import remote
        remote.set_bridge(cfg.bridge.remote, on)
    elif on:
        bridge.start(cfg)
    else:
        bridge.disable(cfg)


def turn_on(cfg: Config) -> None:
    if cfg.bridge.remote:
        set_bridge(cfg, True)
        return
    bridge.start(cfg)  # schreibt airupnp.xml, prüft ob AirConnect installiert ist
    rotate_log(paths.web_log())
    service_for(web_spec(cfg)).start()


def turn_off(cfg: Config) -> None:
    if cfg.bridge.remote:
        set_bridge(cfg, False)
        return
    bridge.disable(cfg)
    service_for(web_spec(cfg)).disable()


def toggle(cfg: Config) -> bool:
    """Schaltet um. Gibt True zurück, wenn das Tool danach an ist."""
    if state(cfg).on:
        turn_off(cfg)
        return False
    turn_on(cfg)
    return True
