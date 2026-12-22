import pytest

from assistant.tools.system_status import SystemStatus, _gb

STATS = {"battery_percent": 82.4, "plugged_in": True, "cpu_percent": 23.4,
         "memory_percent": 61.2, "memory_free_gb": 6.24, "disk_percent": 38.4,
         "disk_free_gb": 142.3}
MEMORY = "Memory is 61 percent used, with 6.2 gigabytes free."
DISK = "The disk is 38 percent full, with 142 gigabytes free."


def status(**overrides) -> SystemStatus:
    return SystemStatus(stats=lambda: {**STATS, **overrides})


@pytest.mark.parametrize("what, message", [
    ("battery", "Your battery is at 82 percent and plugged in."),
    ("cpu", "The processor is at 23 percent."),
    ("processor", "The processor is at 23 percent."),
    ("memory", MEMORY), ("ram", MEMORY),
    ("disk", DISK), ("storage", DISK),
    ("BATTERY", "Your battery is at 82 percent and plugged in."),
])
def test_one_topic(what, message):
    result = status().system_status({"what": what})
    assert result.ok and result.message == message


def test_everything():
    assert status().system_status({}).message == (
        "Your battery is at 82 percent and plugged in. The processor is at 23 percent. "
        f"{MEMORY} {DISK}")


def test_unknown_topic_means_everything():
    assert status().system_status({"what": "weather"}).message.startswith("Your battery")


def test_battery_states():
    assert status(plugged_in=False).system_status({"what": "battery"}).message == \
        "Your battery is at 82 percent and running on battery."
    assert status(plugged_in=None).system_status({"what": "battery"}).message == \
        "Your battery is at 82 percent."


def test_a_desktop_without_a_battery():
    desktop = status(battery_percent=None, plugged_in=None)
    assert desktop.system_status({"what": "battery"}).message == \
        "This computer doesn't report a battery."
    summary = desktop.system_status({}).message
    assert summary.startswith("The processor") and "battery" not in summary


@pytest.mark.parametrize("value, spoken", [(6.24, "6.2"), (9.96, "10"), (142.3, "142"), (0.04, "0.0")])
def test_gb(value, spoken):
    assert _gb(value) == spoken


def test_failures_become_spoken_sentences():
    def missing():
        raise ImportError("no psutil")

    def broken():
        raise OSError("sensor failure")

    assert "psutil" in SystemStatus(stats=missing).system_status({}).message
    assert SystemStatus(stats=broken).system_status({}).message == \
        "I couldn't read the system status."
