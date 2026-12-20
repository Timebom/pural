import platform
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from assistant.interfaces import ToolResult

_MPRIS_PREFIX = "org.mpris.MediaPlayer2."
_MPRIS_PATH = "/org/mpris/MediaPlayer2"
_MPRIS_PLAYER = "org.mpris.MediaPlayer2.Player"

_MPRIS_NAME_RE = re.compile(r'"(org\.mpris\.MediaPlayer2\.[^"]+)"')
_DBUS_STRING_RE = re.compile(r'string\s+"([^"]*)"')
_MPRIS_TITLE_RE = re.compile(r'string\s+"xesam:title"\s+variant\s+string\s+"([^"]*)"')
_MPRIS_ARTIST_RE = re.compile(
    r'string\s+"xesam:artist"\s+variant\s+array\s*\[\s*string\s+"([^"]*)"'
)


class NoPlayerError(Exception):
    """No media player is currently active."""


class MusicError(Exception):
    """A media control command failed."""


@dataclass(frozen=True)
class TrackInfo:
    title: str
    artist: str = ""
    status: str = ""  # e.g. "Playing", "Paused", "Stopped"


class MusicBackend(Protocol):
    def play(self) -> None: ...
    def pause(self) -> None: ...
    def next_track(self) -> None: ...
    def previous_track(self) -> None: ...
    def now_playing(self) -> TrackInfo | None: ...


def _run(cmd: list[str], timeout: float = 5.0) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (subprocess.SubprocessError, OSError) as e:
        raise MusicError(str(e)) from e


def _parse_mpris_players(output: str) -> list[str]:
    return _MPRIS_NAME_RE.findall(output)


def _parse_mpris_status(output: str) -> str:
    match = _DBUS_STRING_RE.search(output)
    return match.group(1) if match else ""


def _parse_mpris_metadata(output: str) -> tuple[str, str]:
    title_match = _MPRIS_TITLE_RE.search(output)
    artist_match = _MPRIS_ARTIST_RE.search(output)
    title = title_match.group(1).strip() if title_match else ""
    artist = artist_match.group(1).strip() if artist_match else ""
    return title, artist


class PlayerctlBackend:
    """Linux media control via playerctl (MPRIS)."""

    def _call(self, *args: str) -> str:
        res = _run(["playerctl", *args])
        if res.returncode != 0:
            err = res.stderr.strip()
            low = err.lower()
            if "no players found" in low or "no player could handle" in low:
                raise NoPlayerError(err or "no players found")
            raise MusicError(err or f"playerctl exited with {res.returncode}")
        return res.stdout.strip()

    def play(self) -> None:
        self._call("play")

    def pause(self) -> None:
        self._call("pause")

    def next_track(self) -> None:
        self._call("next")

    def previous_track(self) -> None:
        self._call("previous")

    def now_playing(self) -> TrackInfo | None:
        status = self._call("status")
        if status.lower() == "stopped":
            return None
        try:
            raw = self._call("metadata", "--format", "{{title}}\t{{artist}}")
        except MusicError:
            return None
        parts = raw.split("\t", 1)
        title = parts[0].strip()
        artist = parts[1].strip() if len(parts) > 1 else ""
        return TrackInfo(title, artist, status) if title else None


class DbusMprisBackend:
    """Linux fallback via dbus-send talking directly to MPRIS2 on the session bus."""

    def _dbus(self, *args: str) -> str:
        res = _run(["dbus-send", "--session", "--print-reply", *args])
        if res.returncode != 0:
            raise MusicError(res.stderr.strip() or f"dbus-send exited with {res.returncode}")
        return res.stdout

    def _players(self) -> list[str]:
        out = self._dbus(
            "--dest=org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus.ListNames",
        )
        return _parse_mpris_players(out)

    def _playback_status(self, dest: str) -> str:
        try:
            out = self._dbus(
                f"--dest={dest}",
                _MPRIS_PATH,
                "org.freedesktop.DBus.Properties.Get",
                f"string:{_MPRIS_PLAYER}",
                "string:PlaybackStatus",
            )
            return _parse_mpris_status(out)
        except MusicError:
            return ""

    def _pick_player(self) -> tuple[str, str]:
        players = self._players()
        if not players:
            raise NoPlayerError("no MPRIS players running")
        first_status = ""
        for index, dest in enumerate(players):
            status = self._playback_status(dest)
            if index == 0:
                first_status = status
            if status.lower() == "playing":
                return dest, status
        return players[0], first_status

    def _method(self, name: str) -> None:
        dest, _ = self._pick_player()
        self._dbus(f"--dest={dest}", _MPRIS_PATH, f"{_MPRIS_PLAYER}.{name}")

    def play(self) -> None:
        self._method("Play")

    def pause(self) -> None:
        self._method("Pause")

    def next_track(self) -> None:
        self._method("Next")

    def previous_track(self) -> None:
        self._method("Previous")

    def now_playing(self) -> TrackInfo | None:
        dest, status = self._pick_player()
        if status.lower() == "stopped":
            return None
        out = self._dbus(
            f"--dest={dest}",
            _MPRIS_PATH,
            "org.freedesktop.DBus.Properties.Get",
            f"string:{_MPRIS_PLAYER}",
            "string:Metadata",
        )
        title, artist = _parse_mpris_metadata(out)
        return TrackInfo(title, artist, status) if title else None


class MacMusicBackend:
    """macOS media control via osascript (Spotify and Apple Music) without launching closed apps."""

    _APPS = ("Spotify", "Music")

    def _osascript(self, script: str) -> str:
        res = _run(["osascript", "-e", script])
        if res.returncode != 0:
            raise MusicError(res.stderr.strip() or f"osascript exited with {res.returncode}")
        return res.stdout.strip()

    def _running_apps(self) -> list[str]:
        out = self._osascript('tell application "System Events" to get name of every process')
        running = {name.strip() for name in out.split(",") if name.strip()}
        return [app for app in self._APPS if app in running]

    def _player_state(self, app: str) -> str:
        try:
            return self._osascript(f'tell application "{app}" to get player state').lower()
        except MusicError:
            return ""

    def _pick_app(self) -> tuple[str, str]:
        apps = self._running_apps()
        if not apps:
            raise NoPlayerError("neither Spotify nor Music is running")
        if len(apps) == 1:
            return apps[0], self._player_state(apps[0])
        first_state = ""
        for index, app in enumerate(apps):
            state = self._player_state(app)
            if index == 0:
                first_state = state
            if state == "playing":
                return app, state
        return apps[0], first_state

    def _tell(self, command: str) -> None:
        app, _ = self._pick_app()
        self._osascript(f'tell application "{app}" to {command}')

    def play(self) -> None:
        self._tell("play")

    def pause(self) -> None:
        self._tell("pause")

    def next_track(self) -> None:
        self._tell("next track")

    def previous_track(self) -> None:
        self._tell("previous track")

    def now_playing(self) -> TrackInfo | None:
        app, state = self._pick_app()
        if state == "stopped":
            return None
        try:
            raw = self._osascript(
                f'tell application "{app}" to return '
                '(name of current track) & tab & (artist of current track)'
            )
        except MusicError:
            return None
        parts = raw.split("\t", 1)
        title = parts[0].strip()
        artist = parts[1].strip() if len(parts) > 1 else ""
        return TrackInfo(title, artist, state) if title else None


def get_backend() -> MusicBackend | None:
    """Pick a media control backend for this OS, or None if nothing usable is installed."""
    system = platform.system()
    if system == "Linux":
        if shutil.which("playerctl"):
            return PlayerctlBackend()
        if shutil.which("dbus-send"):
            return DbusMprisBackend()
    elif system == "Darwin":
        if shutil.which("osascript"):
            return MacMusicBackend()
    return None


class MusicControl:
    def __init__(self, backend: MusicBackend | None) -> None:
        self._backend = backend

    def _run_action(self, action: Callable[[MusicBackend], None], spoken: str) -> ToolResult:
        if self._backend is None:
            return ToolResult(False, "I can't control music on this system yet.")
        try:
            action(self._backend)
        except NoPlayerError:
            return ToolResult(False, "No music player is currently open.")
        except (MusicError, subprocess.SubprocessError, OSError):
            return ToolResult(False, "Sorry, I couldn't control the music.")
        return ToolResult(True, spoken)

    def play_music(self, slots: dict[str, str]) -> ToolResult:
        return self._run_action(lambda b: b.play(), "Playing music.")

    def pause_music(self, slots: dict[str, str]) -> ToolResult:
        return self._run_action(lambda b: b.pause(), "Paused.")

    def next_track(self, slots: dict[str, str]) -> ToolResult:
        return self._run_action(lambda b: b.next_track(), "Skipped to the next track.")

    def previous_track(self, slots: dict[str, str]) -> ToolResult:
        return self._run_action(lambda b: b.previous_track(), "Back to the previous track.")

    def now_playing(self, slots: dict[str, str]) -> ToolResult:
        if self._backend is None:
            return ToolResult(False, "I can't control music on this system yet.")
        try:
            info = self._backend.now_playing()
        except NoPlayerError:
            return ToolResult(False, "No music player is currently open.")
        except (MusicError, subprocess.SubprocessError, OSError):
            return ToolResult(False, "Sorry, I couldn't check what's playing.")
        if info is None or not info.title:
            return ToolResult(True, "Nothing is playing right now.")
        prefix = "Paused on" if info.status.lower() == "paused" else "Now playing"
        if info.artist:
            message = f"{prefix} {info.title} by {info.artist}."
        else:
            message = f"{prefix} {info.title}."
        return ToolResult(True, message, {"title": info.title, "artist": info.artist, "status": info.status})
