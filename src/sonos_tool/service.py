"""Hintergrunddienste verwalten: launchd (macOS) bzw. systemd --user (Linux/Pi).

Ein Dienst wird mit `start` eingerichtet (LaunchAgent bzw. Unit-Datei) und
startet ab dann automatisch beim Login. `stop` hält ihn an, bis zum nächsten
`start` bzw. Login. `disable` entfernt den Autostart vollständig.
"""

from __future__ import annotations

import os
import plistlib
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from .errors import ToolError

IS_MAC = sys.platform == "darwin"


@dataclass
class ServiceSpec:
    label: str                     # z. B. local.sonos-tool.bridge
    description: str               # für Menschen
    program: list[str]             # Programm + Argumente
    log: Path
    workdir: Path
    env: dict[str, str] = field(default_factory=dict)
    realtime_audio: bool = False   # macOS: nicht durch App Nap drosseln


@dataclass
class ServiceStatus:
    installed: bool    # Autostart eingerichtet?
    running: bool
    pid: int | None = None
    detail: str = ""   # z. B. letzter Exit-Code


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True)


# ---------------------------------------------------------------------------
# macOS / launchd
# ---------------------------------------------------------------------------

def launch_agents_dir() -> Path:
    override = os.environ.get("SONOS_TOOL_LAUNCHAGENTS")
    return Path(override) if override else Path.home() / "Library" / "LaunchAgents"


def plist_path(spec: ServiceSpec) -> Path:
    return launch_agents_dir() / f"{spec.label}.plist"


def build_plist(spec: ServiceSpec) -> bytes:
    data = {
        "Label": spec.label,
        "ProgramArguments": spec.program,
        "WorkingDirectory": str(spec.workdir),
        "RunAtLoad": True,
        # Nach Absturz neu starten, aber nicht nach sauberem Beenden
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 10,
        "StandardOutPath": str(spec.log),
        "StandardErrorPath": str(spec.log),
        "EnvironmentVariables": {"PYTHONUNBUFFERED": "1", **spec.env},
    }
    if spec.realtime_audio:
        data["ProcessType"] = "Interactive"
    return plistlib.dumps(data, sort_keys=False)


class LaunchdService:
    def __init__(self, spec: ServiceSpec):
        self.spec = spec
        self.domain = f"gui/{os.getuid()}"
        self.target = f"{self.domain}/{spec.label}"

    def _loaded(self) -> subprocess.CompletedProcess:
        return _run(["launchctl", "print", self.target])

    def install(self) -> bool:
        """Schreibt den LaunchAgent. Gibt True zurück, wenn er sich geändert hat."""
        path = plist_path(self.spec)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.spec.log.parent.mkdir(parents=True, exist_ok=True)
        new = build_plist(self.spec)
        if path.exists() and path.read_bytes() == new:
            return False
        path.write_bytes(new)
        return True

    def _is_loaded(self) -> bool:
        return self._loaded().returncode == 0

    def _wait(self, loaded: bool, timeout: float = 8.0) -> bool:
        """launchctl bootout/bootstrap arbeiten verzögert – auf den Zielzustand warten."""
        end = time.time() + timeout
        while time.time() < end:
            if self._is_loaded() == loaded:
                return True
            time.sleep(0.25)
        return self._is_loaded() == loaded

    def start(self) -> None:
        changed = self.install()
        if self._is_loaded() and changed:
            self.stop()
        _run(["launchctl", "enable", self.target])
        last_error = ""
        for _attempt in range(3):
            if self._is_loaded():
                break
            r = _run(["launchctl", "bootstrap", self.domain, str(plist_path(self.spec))])
            last_error = r.stderr.strip()
            if self._wait(loaded=True, timeout=3):
                break
        else:
            raise ToolError(
                f"{self.spec.description} konnte nicht gestartet werden"
                + (f": {last_error}" if last_error else "."),
                f"Erneut versuchen mit dem gleichen Befehl. Details im Log: {self.spec.log}",
            )
        _run(["launchctl", "kickstart", self.target])

    def stop(self) -> None:
        if self._is_loaded():
            _run(["launchctl", "bootout", self.target])
            if not self._wait(loaded=False):
                raise ToolError(f"{self.spec.description} ließ sich nicht stoppen (launchd reagiert nicht).")

    def restart(self) -> None:
        if self._loaded().returncode == 0 and not self.install():
            _run(["launchctl", "kickstart", "-k", self.target])
        else:
            self.stop()
            self.start()

    def disable(self) -> None:
        self.stop()
        plist_path(self.spec).unlink(missing_ok=True)

    def status(self) -> ServiceStatus:
        installed = plist_path(self.spec).exists()
        r = self._loaded()
        if r.returncode != 0:
            return ServiceStatus(installed, False, detail="nicht geladen")
        out = r.stdout
        state = re.search(r"^\s*state = (\S+)", out, re.M)
        pid = re.search(r"^\s*pid = (\d+)", out, re.M)
        code = re.search(r"last exit code = (.+)", out)
        running = bool(state and state.group(1) == "running")
        detail = f"letzter Exit-Code: {code.group(1).strip()}" if code and not running else ""
        return ServiceStatus(installed, running, int(pid.group(1)) if pid else None, detail)


# ---------------------------------------------------------------------------
# Linux / systemd --user  (Raspberry Pi)
# ---------------------------------------------------------------------------

def systemd_user_dir() -> Path:
    override = os.environ.get("SONOS_TOOL_SYSTEMD_DIR")
    return Path(override) if override else Path.home() / ".config" / "systemd" / "user"


def build_unit(spec: ServiceSpec) -> str:
    import shlex

    env = "".join(f"Environment={k}={v}\n" for k, v in {"PYTHONUNBUFFERED": "1", **spec.env}.items())
    return (
        "[Unit]\n"
        f"Description={spec.description}\n"
        "Wants=network-online.target\n"
        "After=network-online.target\n\n"
        "[Service]\n"
        f"ExecStart={shlex.join(spec.program)}\n"
        f"WorkingDirectory={spec.workdir}\n"
        f"{env}"
        "Restart=on-failure\n"
        "RestartSec=10\n"
        f"StandardOutput=append:{spec.log}\n"
        f"StandardError=append:{spec.log}\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


class SystemdService:
    def __init__(self, spec: ServiceSpec):
        self.spec = spec
        self.unit = f"{spec.label}.service"
        if not shutil.which("systemctl"):
            raise ToolError("systemd wurde nicht gefunden – Hintergrunddienste werden hier nicht unterstützt.")

    def _ctl(self, *args) -> subprocess.CompletedProcess:
        return _run(["systemctl", "--user", *args])

    def install(self) -> bool:
        path = systemd_user_dir() / self.unit
        path.parent.mkdir(parents=True, exist_ok=True)
        self.spec.log.parent.mkdir(parents=True, exist_ok=True)
        new = build_unit(self.spec)
        if path.exists() and path.read_text() == new:
            return False
        path.write_text(new)
        self._ctl("daemon-reload")
        return True

    def start(self) -> None:
        self.install()
        r = self._ctl("enable", "--now", self.unit)
        if r.returncode != 0:
            raise ToolError(f"{self.spec.description} konnte nicht gestartet werden: {r.stderr.strip()}")

    def stop(self) -> None:
        self._ctl("stop", self.unit)

    def restart(self) -> None:
        self.install()
        self._ctl("restart", self.unit)

    def disable(self) -> None:
        self._ctl("disable", "--now", self.unit)
        (systemd_user_dir() / self.unit).unlink(missing_ok=True)
        self._ctl("daemon-reload")

    def status(self) -> ServiceStatus:
        installed = (systemd_user_dir() / self.unit).exists()
        r = self._ctl("show", self.unit, "--property=ActiveState,MainPID,Result")
        props = dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)
        running = props.get("ActiveState") == "active"
        pid = int(props.get("MainPID", "0") or 0) or None
        detail = "" if running else f"Ergebnis: {props.get('Result', '?')}"
        return ServiceStatus(installed, running, pid, detail)


def service_for(spec: ServiceSpec):
    return LaunchdService(spec) if IS_MAC else SystemdService(spec)


def tail(path: Path, lines: int = 30) -> str:
    try:
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 64_000))
            data = f.read().decode("utf-8", errors="replace")
        return "\n".join(data.splitlines()[-lines:])
    except OSError:
        return ""


def rotate_log(path: Path, max_bytes: int = 5_000_000) -> None:
    """Logs nicht endlos wachsen lassen: bei > max_bytes eine Kopie .1 anlegen."""
    try:
        if path.exists() and path.stat().st_size > max_bytes:
            path.replace(path.with_suffix(path.suffix + ".1"))
    except OSError:
        pass
