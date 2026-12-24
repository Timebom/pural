import platform
import shutil
import subprocess

import pytest

from assistant.tools.music import (
    DbusMprisBackend,
    MacMusicBackend,
    MusicControl,
    MusicError,
    NoPlayerError,
    PlayerctlBackend,
    TrackInfo,
    WindowsMusicBackend,
    _VK_MEDIA_NEXT_TRACK,
    _VK_MEDIA_PLAY_PAUSE,
    _VK_MEDIA_PREV_TRACK,
    _parse_mpris_metadata,
    _parse_mpris_players,
    _parse_mpris_status,
    _parse_smtc_now_playing,
    get_backend,
)


class FakeMusicBackend:
    def __init__(
        self,
        track: TrackInfo | None = None,
        fail_with: Exception | None = None,
    ) -> None:
        self.calls: list[str] = []
        self._track = track
        self._fail_with = fail_with

    def _do(self, name: str) -> None:
        self.calls.append(name)
        if self._fail_with is not None:
            raise self._fail_with

    def play(self) -> None:
        self._do("play")

    def pause(self) -> None:
        self._do("pause")

    def next_track(self) -> None:
        self._do("next_track")

    def previous_track(self) -> None:
        self._do("previous_track")

    def now_playing(self) -> TrackInfo | None:
        self._do("now_playing")
        return self._track


def completed(stdout: str = "", stderr: str = "", returncode: int = 0):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


# ---- MusicControl tool behavior ---------------------------------------------

@pytest.mark.parametrize("method, backend_call, expected", [
    ("play_music", "play", "Playing music."),
    ("pause_music", "pause", "Paused."),
    ("next_track", "next_track", "Skipped to the next track."),
    ("previous_track", "previous_track", "Back to the previous track."),
])
def test_basic_playback_actions(method, backend_call, expected):
    backend = FakeMusicBackend()
    result = getattr(MusicControl(backend), method)({})
    assert result.ok and result.message == expected
    assert backend.calls == [backend_call]


@pytest.mark.parametrize("track, expected", [
    (TrackInfo("Get Lucky", "Daft Punk", "Playing"), "Now playing Get Lucky by Daft Punk."),
    (TrackInfo("Get Lucky", "", "Playing"), "Now playing Get Lucky."),
    (TrackInfo("Get Lucky", "Daft Punk", "Paused"), "Paused on Get Lucky by Daft Punk."),
    (TrackInfo("Get Lucky", "", "Paused"), "Paused on Get Lucky."),
    (None, "Nothing is playing right now."),
    (TrackInfo("", "Daft Punk", "Playing"), "Nothing is playing right now."),
])
def test_now_playing_formatting(track, expected):
    result = MusicControl(FakeMusicBackend(track=track)).now_playing({})
    assert result.ok and result.message == expected


def test_music_without_backend():
    control = MusicControl(None)
    for method in ("play_music", "pause_music", "next_track", "previous_track", "now_playing"):
        res = getattr(control, method)({})
        assert not res.ok and res.message == "I can't control music on this system yet."


def test_music_with_no_player_open():
    control = MusicControl(FakeMusicBackend(fail_with=NoPlayerError("none")))
    for method in ("play_music", "pause_music", "next_track", "previous_track", "now_playing"):
        res = getattr(control, method)({})
        assert not res.ok and res.message == "No music player is currently open."


@pytest.mark.parametrize("exc", [MusicError("boom"), OSError("missing")])
def test_music_failures_become_spoken_sentences(exc):
    control = MusicControl(FakeMusicBackend(fail_with=exc))
    assert control.play_music({}).message == "Sorry, I couldn't control the music."
    assert control.now_playing({}).message == "Sorry, I couldn't check what's playing."


# ---- OS backend selection ---------------------------------------------------

@pytest.mark.parametrize("system_name, bins, expected_cls", [
    ("Linux", {"playerctl", "dbus-send"}, PlayerctlBackend),
    ("Linux", {"dbus-send"}, DbusMprisBackend),
    ("Linux", set(), None),
    ("Darwin", {"osascript"}, MacMusicBackend),
    ("Darwin", set(), None),
    ("Windows", {"powershell"}, WindowsMusicBackend),
    ("Windows", set(), WindowsMusicBackend),
    ("FreeBSD", set(), None),
])
def test_get_backend_selection(monkeypatch, system_name, bins, expected_cls):
    monkeypatch.setattr(platform, "system", lambda: system_name)
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}" if name in bins else None)
    backend = get_backend()
    if expected_cls is None:
        assert backend is None
    else:
        assert isinstance(backend, expected_cls)


# ---- PlayerctlBackend -------------------------------------------------------

def test_playerctl_commands_and_now_playing(monkeypatch):
    seen: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        seen.append(cmd)
        if cmd == ["playerctl", "status"]:
            return completed(stdout="Playing\n")
        if cmd[1] == "metadata":
            return completed(stdout="Instant Crush\tDaft Punk\n")
        return completed()

    monkeypatch.setattr(subprocess, "run", fake_run)
    b = PlayerctlBackend()
    b.play()
    b.pause()
    b.next_track()
    b.previous_track()
    info = b.now_playing()

    assert seen[:4] == [
        ["playerctl", "play"],
        ["playerctl", "pause"],
        ["playerctl", "next"],
        ["playerctl", "previous"],
    ]
    assert info == TrackInfo("Instant Crush", "Daft Punk", "Playing")


def test_playerctl_no_players_and_stopped(monkeypatch):
    monkeypatch.setattr(
        subprocess, "run",
        lambda cmd, **kw: completed(stderr="No players found\n", returncode=1),
    )
    with pytest.raises(NoPlayerError):
        PlayerctlBackend().play()

    monkeypatch.setattr(
        subprocess, "run",
        lambda cmd, **kw: completed(stdout="Stopped\n"),
    )
    assert PlayerctlBackend().now_playing() is None


# ---- DbusMprisBackend -------------------------------------------------------

SAMPLE_LIST_NAMES = """
method return time=1.0 sender=org.freedesktop.DBus -> destination=:1.5
   array [
      string "org.freedesktop.DBus"
      string "org.mpris.MediaPlayer2.firefox.instance123"
      string "org.mpris.MediaPlayer2.spotify"
   ]
"""

SAMPLE_METADATA = """
method return time=1.0
   variant       array [
         dict entry(
            string "xesam:artist"
            variant                array [
                  string "Daft Punk"
               ]
         )
         dict entry(
            string "xesam:title"
            variant                string "Get Lucky"
         )
      ]
"""


def test_mpris_parsers():
    assert _parse_mpris_players(SAMPLE_LIST_NAMES) == [
        "org.mpris.MediaPlayer2.firefox.instance123",
        "org.mpris.MediaPlayer2.spotify",
    ]
    assert _parse_mpris_status('   variant       string "Playing"\n') == "Playing"
    assert _parse_mpris_metadata(SAMPLE_METADATA) == ("Get Lucky", "Daft Punk")


def test_dbus_backend_prefers_playing_player_and_reads_metadata(monkeypatch):
    sent: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        sent.append(cmd)
        if "org.freedesktop.DBus.ListNames" in cmd:
            return completed(stdout=SAMPLE_LIST_NAMES)
        if "string:PlaybackStatus" in cmd:
            status = "Playing" if "--dest=org.mpris.MediaPlayer2.spotify" in cmd else "Paused"
            return completed(stdout=f'   variant       string "{status}"\n')
        if "string:Metadata" in cmd:
            return completed(stdout=SAMPLE_METADATA)
        return completed()

    monkeypatch.setattr(subprocess, "run", fake_run)
    b = DbusMprisBackend()
    b.pause()
    assert sent[-1][-1] == "org.mpris.MediaPlayer2.Player.Pause"
    assert "--dest=org.mpris.MediaPlayer2.spotify" in sent[-1]

    info = b.now_playing()
    assert info == TrackInfo("Get Lucky", "Daft Punk", "Playing")


def test_dbus_backend_raises_when_no_players(monkeypatch):
    monkeypatch.setattr(
        subprocess, "run",
        lambda cmd, **kw: completed(stdout='array [ string "org.freedesktop.DBus" ]\n'),
    )
    with pytest.raises(NoPlayerError):
        DbusMprisBackend().play()


# ---- MacMusicBackend --------------------------------------------------------

def test_mac_backend_never_launches_closed_apps(monkeypatch):
    monkeypatch.setattr(
        subprocess, "run",
        lambda cmd, **kw: completed(stdout="Finder, Dock, Terminal\n"),
    )
    with pytest.raises(NoPlayerError):
        MacMusicBackend().play()


def test_mac_backend_prefers_playing_app_and_reads_track(monkeypatch):
    scripts: list[str] = []

    def fake_run(cmd, **kwargs):
        script = cmd[-1]
        scripts.append(script)
        if "System Events" in script:
            return completed(stdout="Finder, Spotify, Music\n")
        if 'application "Spotify" to get player state' in script:
            return completed(stdout="paused\n")
        if 'application "Music" to get player state' in script:
            return completed(stdout="playing\n")
        if "name of current track" in script:
            return completed(stdout="Around the World\tDaft Punk\n")
        return completed()

    monkeypatch.setattr(subprocess, "run", fake_run)
    b = MacMusicBackend()
    b.next_track()
    assert scripts[-1] == 'tell application "Music" to next track'

    info = b.now_playing()
    assert info == TrackInfo("Around the World", "Daft Punk", "playing")


# ---- WindowsMusicBackend ----------------------------------------------------

def test_parse_smtc_now_playing():
    assert _parse_smtc_now_playing("Playing\tGet Lucky\tDaft Punk\n") == TrackInfo(
        "Get Lucky", "Daft Punk", "Playing"
    )
    assert _parse_smtc_now_playing("Paused\tMidnight City\t\n") == TrackInfo(
        "Midnight City", "", "Paused"
    )
    assert _parse_smtc_now_playing("Stopped\tGet Lucky\tDaft Punk\n") is None
    assert _parse_smtc_now_playing("Closed\tGet Lucky\tDaft Punk\n") is None
    assert _parse_smtc_now_playing("NO_SESSION\n") is None
    assert _parse_smtc_now_playing("") is None


def test_windows_backend_uses_smtc_for_transport_and_metadata(monkeypatch):
    scripts: list[str] = []
    keys: list[int] = []

    def fake_run(cmd, **kwargs):
        assert cmd[0] == "powershell"
        script = cmd[-1]
        scripts.append(script)
        if "TryGetMediaPropertiesAsync" in script:
            return completed(stdout="Playing\tHarder Better Faster Stronger\tDaft Punk\n")
        return completed()

    monkeypatch.setattr(subprocess, "run", fake_run)
    b = WindowsMusicBackend(shell="powershell", key_sender=keys.append)
    b.play()
    b.pause()
    b.next_track()
    b.previous_track()
    info = b.now_playing()

    assert "TryPlayAsync" in scripts[0]
    assert "TryPauseAsync" in scripts[1]
    assert "TrySkipNextAsync" in scripts[2]
    assert "TrySkipPreviousAsync" in scripts[3]
    assert info == TrackInfo("Harder Better Faster Stronger", "Daft Punk", "Playing")
    assert keys == []  # SMTC succeeded; fallback keys untouched


def test_windows_backend_no_session_raises_no_player_without_firing_keys(monkeypatch):
    keys: list[int] = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: completed(stdout="NO_SESSION\n"))
    b = WindowsMusicBackend(shell="powershell", key_sender=keys.append)

    with pytest.raises(NoPlayerError):
        b.play()
    with pytest.raises(NoPlayerError):
        b.now_playing()
    assert keys == []


def test_windows_backend_falls_back_to_win32_media_keys_when_smtc_fails(monkeypatch):
    keys: list[int] = []
    monkeypatch.setattr(
        subprocess, "run",
        lambda cmd, **kw: completed(stderr="WinRT unavailable", returncode=1),
    )
    b = WindowsMusicBackend(shell="powershell", key_sender=keys.append)
    b.play()
    b.pause()
    b.next_track()
    b.previous_track()

    assert keys == [
        _VK_MEDIA_PLAY_PAUSE,
        _VK_MEDIA_PLAY_PAUSE,
        _VK_MEDIA_NEXT_TRACK,
        _VK_MEDIA_PREV_TRACK,
    ]
    with pytest.raises(MusicError):
        b.now_playing()

    # Shell-less mode sends Win32 media keys directly and returns None for now_playing
    keys2: list[int] = []
    b_no_ps = WindowsMusicBackend(shell=None, key_sender=keys2.append)
    b_no_ps.next_track()
    assert keys2 == [_VK_MEDIA_NEXT_TRACK]
    assert b_no_ps.now_playing() is None
