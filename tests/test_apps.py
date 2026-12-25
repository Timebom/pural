import os
import platform
import shutil
import subprocess

import pytest

from assistant.tools.apps import (
    AppEntry,
    AppLauncher,
    AppLaunchError,
    LinuxAppBackend,
    MacAppBackend,
    WindowsAppBackend,
    _clean_desktop_exec,
    _parse_start_apps,
    get_backend,
    match_app,
    normalize_app_query,
    parse_desktop_file,
)


class FakeAppBackend:
    def __init__(self, apps: list[AppEntry], fail: bool = False) -> None:
        self._apps = apps
        self._fail = fail
        self.launched: list[AppEntry] = []

    def discover(self) -> list[AppEntry]:
        return list(self._apps)

    def launch(self, entry: AppEntry) -> None:
        if self._fail:
            raise AppLaunchError("boom")
        self.launched.append(entry)


def test_normalize_and_match_app_aliases_and_fuzzy():
    assert normalize_app_query("  the VS Code app ") == "vs code"
    apps = [
        AppEntry("Visual Studio Code", "/usr/bin/code", "desktop", ("code",)),
        AppEntry("Firefox", "/usr/bin/firefox", "desktop"),
        AppEntry("Firefox Private Browsing", "/usr/bin/firefox --private", "desktop"),
        AppEntry("Spotify", "/usr/bin/spotify", "desktop"),
        AppEntry("GNOME Calculator", "/usr/bin/gnome-calculator", "desktop"),
    ]
    assert match_app("vs code", apps).name == "Visual Studio Code"
    assert match_app("firefox", apps).name == "Firefox"
    assert match_app("calc", apps).name == "GNOME Calculator"
    assert match_app("spotfy", apps).name == "Spotify"  # fuzzy STT typo
    assert match_app("totally nonexistent app", apps) is None


def test_parse_desktop_file_and_clean_exec(tmp_path):
    good = tmp_path / "code.desktop"
    good.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Visual Studio Code\n"
        "Exec=/usr/share/code/code --unity-launch %F\n"
        "StartupWMClass=Code\n",
        encoding="utf-8",
    )
    entry = parse_desktop_file(good)
    assert entry is not None
    assert entry.name == "Visual Studio Code"
    assert "code" in entry.aliases
    assert _clean_desktop_exec(entry.target) == ["/usr/share/code/code", "--unity-launch"]

    hidden = tmp_path / "hidden.desktop"
    hidden.write_text("[Desktop Entry]\nType=Application\nName=Secret\nExec=secret\nNoDisplay=true\n")
    assert parse_desktop_file(hidden) is None


def test_linux_backend_discovers_and_launches_detached(tmp_path, monkeypatch):
    (tmp_path / "firefox.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Firefox\nExec=firefox %u\n",
        encoding="utf-8",
    )
    spawned: list[tuple[list[str], dict]] = []
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **kw: spawned.append((argv, kw)))

    backend = LinuxAppBackend(desktop_dirs=[tmp_path])
    apps = backend.discover()
    assert [a.name for a in apps] == ["Firefox"]

    backend.launch(apps[0])
    assert spawned[0][0] == ["firefox"]
    assert "shell" not in spawned[0][1]


def test_mac_backend_discovers_app_bundles_and_launches_with_open(tmp_path, monkeypatch):
    (tmp_path / "Spotify.app").mkdir()
    (tmp_path / "Visual Studio Code.app").mkdir()
    spawned: list[list[str]] = []
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **kw: spawned.append(argv))

    backend = MacAppBackend(app_dirs=[tmp_path])
    apps = backend.discover()
    assert [a.name for a in apps] == ["Spotify", "Visual Studio Code"]

    backend.launch(apps[0])
    assert spawned == [["open", "-a", str(tmp_path / "Spotify.app")]]


def test_windows_backend_discovers_shortcuts_and_uwp_and_launches(tmp_path, monkeypatch):
    (tmp_path / "Spotify.lnk").write_bytes(b"lnk")
    (tmp_path / "Uninstall Foo.lnk").write_bytes(b"lnk")

    def fake_run(cmd, **kw):
        return subprocess.CompletedProcess(
            cmd,
            0,
            stdout="Calculator\tMicrosoft.WindowsCalculator_8wekyb3d8bbwe!App\n"
                   "Uninstall Bar\tFoo.Bar\n",
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    backend = WindowsAppBackend(start_menu_dirs=[tmp_path], shell="powershell")
    apps = backend.discover()
    assert [(a.name, a.kind) for a in apps] == [("Spotify", "shortcut"), ("Calculator", "uwp")]

    spawned: list[tuple[list[str], dict]] = []
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **kw: spawned.append((argv, kw)))

    # Shortcut (.lnk) launches through hidden PowerShell Start-Process trampoline (breaks parent-PID link)
    backend.launch(apps[0])
    assert spawned[0][0][:5] == [
        "powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden"
    ]
    assert "Start-Process -FilePath $env:PURAL_LAUNCH_TARGET" in spawned[0][0][-1]
    assert spawned[0][1]["env"]["PURAL_LAUNCH_TARGET"] == str(tmp_path / "Spotify.lnk")
    assert spawned[0][1]["close_fds"] is True

    # UWP Store app launches via explorer.exe shell:AppsFolder
    backend.launch(apps[1])
    assert spawned[1][0] == ["explorer.exe", "shell:AppsFolder\\Microsoft.WindowsCalculator_8wekyb3d8bbwe!App"]

    # Shell-less fallback still uses os.startfile for .lnk shortcuts
    started: list[str] = []
    monkeypatch.setattr(os, "startfile", lambda p: started.append(p), raising=False)
    WindowsAppBackend(start_menu_dirs=[tmp_path], shell="").launch(apps[0])
    assert started == [str(tmp_path / "Spotify.lnk")]

    assert _parse_start_apps("BadLine\nNotes\tApp.Id\n") == [AppEntry("Notes", "App.Id", "uwp")]


@pytest.mark.parametrize("system_name, bins, expected_cls", [
    ("Linux", set(), LinuxAppBackend),
    ("Darwin", {"open"}, MacAppBackend),
    ("Darwin", set(), None),
    ("Windows", set(), WindowsAppBackend),
    ("FreeBSD", set(), None),
])
def test_get_backend_selection(monkeypatch, system_name, bins, expected_cls):
    monkeypatch.setattr(platform, "system", lambda: system_name)
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}" if name in bins else None)
    b = get_backend()
    if expected_cls is None:
        assert b is None
    else:
        assert isinstance(b, expected_cls)


def test_app_launcher_tool_followup_launch_and_errors():
    apps = [AppEntry("Spotify", "/usr/bin/spotify", "desktop")]
    backend = FakeAppBackend(apps)
    launcher = AppLauncher(backend)

    # Empty / generic app name asks a follow-up question
    ask = launcher.open_app({})
    assert not ask.ok and ask.follow_up is not None and ask.follow_up.slot == "app"

    ask2 = launcher.open_app({"app": "an app"})
    assert not ask2.ok and ask2.follow_up is not None

    ok = launcher.open_app({"app": "Spotify"})
    assert ok.ok and ok.message == "Opening Spotify."
    assert [e.name for e in backend.launched] == ["Spotify"]

    missing = launcher.open_app({"app": "nonexistent_app_xyz_999"})
    assert not missing.ok and "couldn't find" in missing.message.lower()

    failing = AppLauncher(FakeAppBackend(apps, fail=True))
    err = failing.open_app({"app": "Spotify"})
    assert not err.ok and "couldn't open Spotify" in err.message

    unsupported = AppLauncher(None)
    assert not unsupported.open_app({"app": "Spotify"}).ok
