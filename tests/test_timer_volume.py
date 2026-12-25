import importlib.util
import platform
import shutil
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

from assistant.tools.timer import TimerManager, format_duration
from assistant.tools.volume import (
    PowerShellVolumeBackend,
    PycawVolumeBackend,
    VolumeControl,
    get_backend,
)


@pytest.fixture
def fired():
    return []


@pytest.fixture
def timers(fired):
    manager = TimerManager(on_fire=fired.append)
    yield manager
    manager.cancel_all()                       # never leave timers running between tests


@pytest.mark.parametrize("seconds, spoken", [
    (5, "5 seconds"), (90, "1 minute 30 seconds"), (3600, "1 hour"),
    (3661, "1 hour 1 minute 1 second"),
])
def test_format_duration(seconds, spoken):
    assert format_duration(seconds) == spoken


def test_timer_confirms(timers):
    result = timers.set_timer({"duration": "5 minutes"})
    assert result.ok and result.message == "Timer set for 5 minutes."
    assert result.data["seconds"] == 300 and result.data["card"]["kind"] == "timer"
    assert timers.set_timer({"duration": "two and a half hours"}).message == "Timer set for 2 hours 30 minutes."


@pytest.mark.parametrize("slots", [{}, {"duration": "soon"}])
def test_timer_asks_again(timers, slots):
    result = timers.set_timer(slots)
    assert not result.ok and result.follow_up.slot == "duration"


def test_timer_rejects_more_than_a_day(timers):
    result = timers.set_timer({"duration": "25 hours"})
    assert not result.ok and "24 hours" in result.message


def test_timer_fires(timers, fired):
    done = threading.Event()
    timers._on_fire = lambda message: (fired.append(message), done.set())
    timers.set_timer({"duration": "1 second"})
    assert done.wait(timeout=4)
    assert fired == ["Your timer for 1 second is done."]


def test_cancelled_timer_stays_silent(timers, fired):
    timers.set_timer({"duration": "1 second"})
    timers.cancel_all()
    threading.Event().wait(1.4)
    assert fired == []


def test_list_and_cancel_timers(timers):
    assert timers.list_timers({}).message == "You have no active timers."
    assert not timers.cancel_timer({}).ok

    timers.set_timer({"duration": "5 minutes"})
    listed = timers.list_timers({})
    assert listed.ok and "5 minutes timer" in listed.message and "left" in listed.message

    # Single active timer cancels directly without asking
    cancelled = timers.cancel_timer({})
    assert cancelled.ok and cancelled.message == "Cancelled your 5 minutes timer."
    assert timers.list_timers({}).message == "You have no active timers."

    # Multiple timers: asks which one, cancels by duration, refuses unknown, cancels all
    timers.set_timer({"duration": "5 minutes"})
    timers.set_timer({"duration": "10 minutes"})
    ask = timers.cancel_timer({})
    assert not ask.ok and ask.follow_up.slot == "which"
    assert not timers.cancel_timer({"which": "99 minutes"}).ok
    assert timers.cancel_timer({"which": "5 minutes"}).message == "Cancelled your 5 minutes timer."

    timers.set_timer({"duration": "2 minutes"})
    assert timers.cancel_timer({"which": "all"}).message == "Cancelled all 2 timers."
    assert timers.list_timers({}).message == "You have no active timers."


class FakeVolume:
    def __init__(self, level: int = 50) -> None:
        self.level = level

    def get(self) -> int:
        return self.level

    def set(self, level: int) -> None:
        self.level = level


class BrokenVolume(FakeVolume):
    def get(self) -> int:
        raise RuntimeError("no mixer")


def test_volume_up_and_down():
    backend = FakeVolume(50)
    volume = VolumeControl(backend)
    assert volume.volume_up({}).message == "Volume 60 percent."
    assert volume.volume_down({}).message == "Volume 50 percent."
    assert backend.level == 50


@pytest.mark.parametrize("level, spoken", [
    ("40", "40"), ("forty five", "45"), ("zero", "0"), ("500", "100"), ("fifty percent", "50"),
])
def test_set_volume(level, spoken):
    backend = FakeVolume()
    assert VolumeControl(backend).set_volume({"level": level}).message == f"Volume {spoken} percent."
    assert backend.level == int(spoken)


def test_volume_is_clamped_at_zero():
    backend = FakeVolume(5)
    VolumeControl(backend).volume_down({})
    assert backend.level == 0


@pytest.mark.parametrize("slots", [{}, {"level": "max"}])
def test_set_volume_asks_for_a_level(slots):
    result = VolumeControl(FakeVolume()).set_volume(slots)
    assert not result.ok and result.follow_up.slot == "level"


def test_volume_without_a_backend_or_with_a_broken_one():
    assert "can't control the volume" in VolumeControl(None).volume_up({}).message
    assert VolumeControl(BrokenVolume()).volume_up({}).message == "Sorry, I couldn't change the volume."


def test_mute_and_unmute_volume():
    backend = FakeVolume(65)
    vol = VolumeControl(backend)
    assert vol.mute_volume({}).message == "Volume muted."
    assert backend.level == 0
    assert vol.mute_volume({"action": "unmute"}).message == "Volume unmuted to 65 percent."
    assert backend.level == 65
    # Unmuting without prior saved level defaults cleanly to 50
    fresh = FakeVolume(0)
    assert VolumeControl(fresh).mute_volume({"action": "unmute"}).message == "Volume unmuted to 50 percent."
    assert fresh.level == 50
    assert "can't control the volume" in VolumeControl(None).mute_volume({}).message


def test_windows_volume_backend_selection(monkeypatch):
    monkeypatch.setattr(platform, "system", lambda: "Windows")
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object() if name == "pycaw" else None)
    assert isinstance(get_backend(), PycawVolumeBackend)

    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(shutil, "which", lambda name: "C:\\Windows\\powershell.exe" if name == "powershell" else None)
    assert isinstance(get_backend(), PowerShellVolumeBackend)

    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert get_backend() is None


def test_pycaw_volume_backend_initializes_com_and_scales(monkeypatch):
    events: list = []

    class FakeEndpoint:
        def __init__(self) -> None:
            self.scalar = 0.42

        def GetMasterVolumeLevelScalar(self) -> float:
            return self.scalar

        def SetMasterVolumeLevelScalar(self, val: float, ctx) -> None:
            self.scalar = val
            events.append(("set", val))

    ep = FakeEndpoint()
    fake_comtypes = SimpleNamespace(
        CLSCTX_ALL=23,
        CoInitialize=lambda: events.append("init"),
        CoUninitialize=lambda: events.append("uninit"),
    )
    fake_pycaw_mod = SimpleNamespace(
        AudioUtilities=SimpleNamespace(GetSpeakers=lambda: SimpleNamespace(EndpointVolume=ep)),
        IAudioEndpointVolume=SimpleNamespace(_iid_="iid"),
    )
    monkeypatch.setitem(sys.modules, "comtypes", fake_comtypes)
    monkeypatch.setitem(sys.modules, "pycaw", SimpleNamespace(pycaw=fake_pycaw_mod))
    monkeypatch.setitem(sys.modules, "pycaw.pycaw", fake_pycaw_mod)

    backend = PycawVolumeBackend()
    assert backend.get() == 42
    backend.set(75)
    assert ep.scalar == pytest.approx(0.75)
    assert events == ["init", "uninit", "init", ("set", 0.75), "uninit"]


def test_powershell_volume_backend_get_and_set(monkeypatch):
    seen: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="65\r\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    backend = PowerShellVolumeBackend("powershell")
    assert backend.get() == 65
    backend.set(30)
    assert "[PuralAudio]::Get()" in seen[0][-1]
    assert "[PuralAudio]::Set(0.3000f)" in seen[1][-1]
