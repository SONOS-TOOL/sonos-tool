"""Feste Orte für Konfiguration, Programme, Logs und Zustand.

macOS:  ~/Library/Application Support/SonosTool
Linux:  ~/.local/share/sonos-tool   (z. B. Raspberry Pi)
Konfig: ~/.config/sonos-tool/config.toml (beide Systeme)

Mit der Umgebungsvariable SONOS_TOOL_HOME lässt sich alles umlenken
(praktisch für Tests).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

IS_MAC = sys.platform == "darwin"


def app_dir() -> Path:
    override = os.environ.get("SONOS_TOOL_HOME")
    if override:
        return Path(override)
    if IS_MAC:
        return Path.home() / "Library" / "Application Support" / "SonosTool"
    return Path.home() / ".local" / "share" / "sonos-tool"


def config_path() -> Path:
    override = os.environ.get("SONOS_TOOL_CONFIG")
    if override:
        return Path(override)
    if os.environ.get("SONOS_TOOL_HOME"):
        return app_dir() / "config.toml"
    return Path.home() / ".config" / "sonos-tool" / "config.toml"


def bin_dir() -> Path:
    return app_dir() / "bin"


def log_dir() -> Path:
    if IS_MAC and not os.environ.get("SONOS_TOOL_HOME"):
        return Path.home() / "Library" / "Logs" / "SonosTool"
    return app_dir() / "logs"


def state_file() -> Path:
    """Merkt sich die zuletzt gefundene Lautsprecher-IP."""
    return app_dir() / "state.json"


def airupnp_binary() -> Path:
    return bin_dir() / "airupnp"


def airupnp_config() -> Path:
    return app_dir() / "airupnp.xml"


def airupnp_log() -> Path:
    return log_dir() / "airupnp.log"


def web_log() -> Path:
    return log_dir() / "web.log"
