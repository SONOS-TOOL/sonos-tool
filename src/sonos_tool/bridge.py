"""AirPlay-Brücke: AirConnect (airupnp) installieren, starten, überwachen.

AirConnect: https://github.com/philippe44/AirConnect (MIT-Lizenz, Philippe G.)
Es erscheint pro Sonos-Lautsprecher ein virtuelles AirPlay-Gerät; Audio vom
iPhone/Mac wird als HTTP-Stream an den Sonos weitergereicht.
"""

from __future__ import annotations

import hashlib
import json
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

from . import paths
from .config import Config
from .errors import BridgeError
from .service import ServiceSpec, rotate_log, service_for, tail

REPO = "philippe44/AirConnect"
LABEL = "local.sonos-tool.bridge"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"


def asset_name(system: str | None = None, machine: str | None = None) -> str:
    """Name der passenden airupnp-Datei im AirConnect-Zip.

    Wir nehmen die '-static'-Variante: Sie braucht kein OpenSSL/Homebrew.
    """
    system = (system or platform.system()).lower()
    machine = (machine or platform.machine()).lower()
    if system == "darwin":
        arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x86_64"}.get(machine)
        if arch:
            return f"airupnp-macos-{arch}-static"
    elif system == "linux":
        arch = {
            "aarch64": "aarch64", "arm64": "aarch64",
            "armv7l": "arm", "armv8l": "arm",
            "armv6l": "armv6",
            "x86_64": "x86_64", "amd64": "x86_64",
            "i686": "x86", "i386": "x86",
        }.get(machine)
        if arch:
            return f"airupnp-linux-{arch}-static"
    raise BridgeError(
        f"Für dieses System ({system} / {machine}) gibt es keine passende AirConnect-Version.",
        f"Siehe https://github.com/{REPO}/releases",
    )


def version_file() -> Path:
    return paths.app_dir() / "airupnp.version"


def installed_version() -> str | None:
    try:
        return version_file().read_text().strip() or None
    except OSError:
        return None


def _curl(args: list[str], what: str) -> subprocess.CompletedProcess:
    if not shutil.which("curl"):
        raise BridgeError("Das Programm 'curl' fehlt – es wird zum Herunterladen gebraucht.")
    r = subprocess.run(["curl", "-fsSL", "--retry", "2", "--connect-timeout", "15", *args],
                       capture_output=True)
    if r.returncode != 0:
        raise BridgeError(
            f"{what} fehlgeschlagen: {r.stderr.decode(errors='replace').strip() or 'Netzwerkfehler'}",
            "Besteht eine Internetverbindung? Bei 'rate limit' eine Stunde warten.",
        )
    return r


def latest_release() -> dict:
    r = _curl(["-H", "Accept: application/vnd.github+json", API_LATEST], "Abfrage der neuesten AirConnect-Version")
    try:
        data = json.loads(r.stdout)
        tag = data["tag_name"]
        asset = next(a for a in data["assets"] if a["name"].endswith(".zip"))
    except (ValueError, KeyError, StopIteration) as exc:
        raise BridgeError("Unerwartete Antwort von GitHub – AirConnect-Release nicht gefunden.") from exc
    return {
        "tag": tag,
        "url": asset["browser_download_url"],
        "sha256": (asset.get("digest") or "").removeprefix("sha256:"),
        "size": asset.get("size", 0),
    }


def install(force: bool = False, log=print) -> str:
    """Lädt die neueste AirConnect-Version und installiert airupnp. Gibt die Version zurück."""
    name = asset_name()
    rel = latest_release()
    current = installed_version()
    if current == rel["tag"] and paths.airupnp_binary().exists() and not force:
        log(f"AirConnect {current} ist bereits aktuell.")
        return current

    log(f"Lade AirConnect {rel['tag']} ({rel['size'] / 1e6:.0f} MB) von GitHub …")
    with tempfile.TemporaryDirectory(prefix="airconnect-") as tmp:
        zpath = Path(tmp) / "airconnect.zip"
        _curl(["-o", str(zpath), rel["url"]], "Download")

        if rel["sha256"]:
            digest = hashlib.sha256(zpath.read_bytes()).hexdigest()
            if digest != rel["sha256"]:
                raise BridgeError(
                    "Die heruntergeladene Datei ist beschädigt (Prüfsumme stimmt nicht).",
                    "Später erneut versuchen: sonos bridge install",
                )
            log("Prüfsumme (SHA-256) stimmt.")
        else:
            log("Hinweis: GitHub hat keine Prüfsumme geliefert – übersprungen.")

        try:
            with zipfile.ZipFile(zpath) as zf:
                data = zf.read(name)
        except KeyError:
            raise BridgeError(f"'{name}' fehlt im AirConnect-Paket {rel['tag']}.") from None
        except zipfile.BadZipFile:
            raise BridgeError("Das AirConnect-Paket ist kein gültiges Zip-Archiv.") from None

    target = paths.airupnp_binary()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_target = target.with_suffix(".new")
    tmp_target.write_bytes(data)
    tmp_target.chmod(0o755)
    if sys.platform == "darwin":
        subprocess.run(["xattr", "-d", "com.apple.quarantine", str(tmp_target)], capture_output=True)

    check = subprocess.run([str(tmp_target), "-h"], capture_output=True, text=True, timeout=15)
    if "Usage" not in (check.stdout + check.stderr):
        tmp_target.unlink(missing_ok=True)
        raise BridgeError(
            "Die heruntergeladene airupnp-Datei startet auf diesem Rechner nicht.",
            f"Ausgabe: {(check.stderr or check.stdout).strip()[:300]}",
        )
    tmp_target.replace(target)
    version_file().write_text(rel["tag"])
    log(f"AirConnect {rel['tag']} installiert: {target}")
    return rel["tag"]


def command(cfg: Config) -> list[str]:
    """Kommandozeile für airupnp."""
    cmd = [
        str(paths.airupnp_binary()),
        "-Z",                       # nicht interaktiv (sonst 100 % CPU im Hintergrund)
        "-k",                       # bei SIGTERM sofort beenden (sauberes Stoppen)
        "-l", cfg.bridge.latency,   # Puffer – für Sonos empfohlen
        "-c", cfg.bridge.codec,
        "-S", cfg.bridge.stream_type,  # wie der Sonos den Stream behandelt (Puffergröße)
        "-N", cfg.bridge.name_format,
        # relativ zum Arbeitsverzeichnis (= App-Ordner): AirConnect 1.12.4
        # stürzt bei Pfaden über ~256 Zeichen ab (getestet, SIGTRAP)
        "-x", paths.airupnp_config().name,
    ]
    if cfg.bridge.interface:
        cmd += ["-b", cfg.bridge.interface]
    return cmd


def spec(cfg: Config) -> ServiceSpec:
    return ServiceSpec(
        label=LABEL,
        description="AirPlay-Brücke (AirConnect)",
        # Nicht airupnp direkt: unsere Aufsicht startet es, liest live mit (Rauschschutz)
        program=[sys.executable, "-m", "sonos_tool", "bridge", "run"],
        log=paths.log_dir() / "bridge-supervisor.log",   # nur Fehler der Aufsicht selbst
        workdir=paths.app_dir(),
        realtime_audio=True,
    )


def _require_binary():
    if not paths.airupnp_binary().exists():
        raise BridgeError("AirConnect ist noch nicht installiert.", "Installieren mit: sonos bridge install")


def start(cfg: Config) -> None:
    _require_binary()
    write_config(cfg)
    rotate_log(paths.airupnp_log())
    service_for(spec(cfg)).start()


def stop(cfg: Config) -> None:
    service_for(spec(cfg)).stop()


def restart(cfg: Config) -> None:
    _require_binary()
    write_config(cfg)
    service_for(spec(cfg)).restart()


def disable(cfg: Config) -> None:
    service_for(spec(cfg)).disable()


def airplay_names(seconds: float = 3.0) -> list[str] | None:
    """AirPlay-Lautsprecher, die gerade per Bonjour im Netz sichtbar sind.

    None = konnte nicht geprüft werden (kein dns-sd / avahi-browse).
    """
    if shutil.which("dns-sd"):
        cmd = ["dns-sd", "-B", "_raop._tcp", "local."]
    elif shutil.which("avahi-browse"):
        cmd = ["avahi-browse", "-rpt", "_raop._tcp"]
    else:
        return None
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        try:
            out, _ = p.communicate(timeout=seconds)
        except subprocess.TimeoutExpired:
            p.kill()
            out, _ = p.communicate()
    except OSError:
        return None
    names = []
    for line in out.splitlines():
        if " Add " in line and "_raop._tcp." in line:
            full = line.split("_raop._tcp.", 1)[1].strip()
            names.append(full.split("@", 1)[-1])
        elif line.startswith("=") and ";" in line:  # avahi
            parts = line.split(";")
            if len(parts) > 3:
                names.append(parts[3].split("@", 1)[-1])
    return sorted(set(names))


def cpu_percent(pid: int) -> float | None:
    r = subprocess.run(["ps", "-o", "%cpu=", "-p", str(pid)], capture_output=True, text=True)
    try:
        return float(r.stdout.strip().replace(",", "."))
    except ValueError:
        return None


LOG_PROBLEMS = {
    "No route to host": (
        "Die Brücke darf nicht ins lokale Netz (macOS-Berechtigung „Lokales Netzwerk“). "
        "Systemeinstellungen → Datenschutz & Sicherheit → Lokales Netzwerk → „airupnp“ einschalten, "
        "dann: sonos bridge restart"
    ),
    "Address already in use": "Ein Port ist belegt – läuft AirConnect schon ein zweites Mal? `sonos bridge restart`",
    "Cannot bind": "Netzwerkkarte nicht verfügbar – ist WLAN verbunden? Ggf. [bridge] interface prüfen.",
}


def _child_pid(pid: int) -> int | None:
    """PID von airupnp unter unserer Aufsicht (für die CPU-Anzeige)."""
    r = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True)
    first = r.stdout.split()
    return int(first[0]) if first else None


def status_report(cfg: Config) -> tuple[bool, list[str]]:
    """Gibt (alles ok?, Zeilen für die Anzeige) zurück."""
    lines: list[str] = []
    ok = True
    version = installed_version()
    if not paths.airupnp_binary().exists():
        return False, ["AirConnect: nicht installiert  →  sonos bridge install"]
    lines.append(f"AirConnect:   {version or 'unbekannte Version'} ({paths.airupnp_binary()})")

    st = service_for(spec(cfg)).status()
    lines.append(f"Autostart:    {'ja (beim Login)' if st.installed else 'nein  →  sonos bridge start'}")
    if st.running:
        child = _child_pid(st.pid) if st.pid else None
        cpu = cpu_percent(child or st.pid) if st.pid else None
        cpu_txt = f", CPU {cpu:.0f} %" if cpu is not None else ""
        lines.append(f"Läuft:        ja (PID {st.pid}{cpu_txt})")
        if cpu is not None and cpu > 80:
            ok = False
            lines.append("  ⚠ Ungewöhnlich hohe CPU-Last – sonos bridge restart")
    else:
        ok = False
        lines.append(f"Läuft:        nein ({st.detail})  →  sonos bridge start")

    names = airplay_names()
    if names is None:
        lines.append("AirPlay:      (Prüfung nicht möglich)")
    elif names:
        lines.append("AirPlay-Geräte im Netz: " + ", ".join(names))
        bridged = [n for n in names if cfg.bridge.name_format.replace("%s", "") in n]
        if st.running and not bridged:
            lines.append("  ⚠ Kein Gerät der Brücke sichtbar (Sonos noch nicht gefunden? 30 s warten)")
    else:
        lines.append("AirPlay-Geräte im Netz: keine")
        if st.running:
            ok = False
            lines.append("  ⚠ Die Brücke läuft, hat aber (noch) keinen Sonos gefunden.")

    log_text = tail(paths.airupnp_log(), 200)
    for needle, hint in LOG_PROBLEMS.items():
        if needle in log_text:
            ok = False
            lines.append(f"  ⚠ Im Log: „{needle}“ – {hint}")
    lines.append(f"Log:          {paths.airupnp_log()}")
    return ok, lines


def wait_running(cfg: Config, seconds: float = 5) -> bool:
    svc = service_for(spec(cfg))
    end = time.time() + seconds
    while time.time() < end:
        if svc.status().running:
            return True
        time.sleep(0.5)
    return False


def render_config(cfg: Config) -> str:
    """Vollständige airupnp.xml im Format, das `airupnp -i` selbst erzeugt.

    Wichtig: AirConnect 1.12 stürzt ab (SIGTRAP), wenn Felder fehlen –
    deshalb immer alle Felder schreiben.
    """
    from xml.sax.saxutils import escape

    common = {
        "enabled": "1",
        "max_volume": str(cfg.volume.airplay_max),   # volle AirPlay-Lautstärke → dieser Wert
        "http_length": "-1",
        "stream_type": cfg.bridge.stream_type,
        "upnp_max": "1",
        "codec": cfg.bridge.codec,
        "metadata": "1",
        "flush": "1",
        "artwork": "",
        "latency": cfg.bridge.latency,
        "drift": "0",
    }
    globals_ = {
        "main_log": "info",
        "upnp_log": "info",
        "util_log": "warn",
        "raop_log": "info",
        "log_limit": "5",          # Log höchstens 5 MB
        "max_players": "32",
        "binding": "?",
        "ports": "0:0",
    }
    lines = ['<?xml version="1.0"?>', "<airupnp>", "<common>"]
    lines += [f"<{k}>{escape(v)}</{k}>" for k, v in common.items()]
    lines.append("</common>")
    lines += [f"<{k}>{escape(v)}</{k}>" for k, v in globals_.items()]
    lines.append("</airupnp>")
    return "\n".join(lines) + "\n"


def write_config(cfg: Config) -> None:
    """airupnp.xml aus unserer config.toml erzeugen (bei jedem Start)."""
    path = paths.airupnp_config()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_config(cfg), encoding="utf-8")


# ---------------------------------------------------------------------------
# Aufsicht: airupnp starten, Ausgabe live lesen, Log schreiben, Rauschschutz
# ---------------------------------------------------------------------------

def run_supervised(cfg: Config) -> int:
    """Läuft im Vordergrund (von launchd/systemd gestartet). Gibt den Exit-Code zurück."""
    import signal
    import threading

    from .guard import Guard
    from .startvolume import StartVolume

    _require_binary()
    write_config(cfg)
    log_path = paths.airupnp_log()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_lock = threading.Lock()
    log_file = open(log_path, "a", encoding="utf-8", errors="replace")

    def write(line: str) -> None:
        nonlocal log_file
        with log_lock:
            log_file.write(line if line.endswith("\n") else line + "\n")
            log_file.flush()
            if log_file.tell() > 5_000_000:          # Log begrenzen
                log_file.close()
                rotate_log(log_path, max_bytes=0)
                log_file = open(log_path, "a", encoding="utf-8", errors="replace")

    def note(msg: str) -> None:
        write(time.strftime("[%H:%M:%S.000] ") + "sonos-tool: " + msg)

    # Lautsprecher fürs Eingreifen (einmal suchen, bei Fehlern erneut)
    speaker_cache = {"dev": None}

    def get_device():
        dev = speaker_cache["dev"]
        if dev is None:
            from .speaker import find
            dev = find(cfg).device
            speaker_cache["dev"] = dev
        return dev

    uncompressed = cfg.bridge.codec.split(":")[0] in ("wav", "pcm")
    guard = Guard(get_device, note, enabled=cfg.bridge.guard and uncompressed)
    if guard.enabled:
        note("Rauschschutz aktiv (WAV im Modus %s)." % cfg.bridge.stream_type)
    start_volume = StartVolume(get_device, note, min(cfg.volume.airplay_start, cfg.volume.max))
    if start_volume.enabled:
        note(f"Feste Startlautstärke für AirPlay: {start_volume.start}.")
    if guard.enabled or start_volume.enabled:
        def prewarm():                     # Lautsprecher vorab suchen → Eingreifen ohne Verzögerung
            try:
                get_device()
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=prewarm, daemon=True).start()

    proc = subprocess.Popen(command(cfg), cwd=paths.app_dir(), stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=1,
                            text=True, encoding="utf-8", errors="replace")

    def forward(signum, _frame):
        if proc.poll() is None:
            proc.terminate()
    signal.signal(signal.SIGTERM, forward)
    signal.signal(signal.SIGINT, forward)

    assert proc.stdout is not None
    for line in proc.stdout:
        write(line)
        guard.feed(line)
        start_volume.feed(line)
    code = proc.wait()
    note(f"airupnp beendet (Exit-Code {code}).")
    log_file.close()
    return 0 if code in (0, -signal.SIGTERM) else 1
