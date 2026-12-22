import threading

import pytest

from assistant.tools.timer import TimerManager, format_duration
from assistant.tools.volume import VolumeControl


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
    assert result.ok and result.message == "Timer set for 5 minutes." and result.data == {"seconds": 300}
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
