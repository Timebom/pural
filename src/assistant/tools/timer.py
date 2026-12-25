from collections.abc import Callable
from dataclasses import dataclass
import threading
import time

from assistant.core.intents import normalize
from assistant.core.parsing import parse_duration
from assistant.interfaces import FollowUp, ToolResult

MAX_SECONDS = 24 * 3600
_ALL = {"all", "every", "everything"}


def format_duration(seconds: int) -> str:
    """90 -> '1 minute 30 seconds'"""
    seconds = max(1, seconds)
    parts = []
    for unit, size in (("hour", 3600), ("minute", 60), ("second", 1)):
        count, seconds = divmod(seconds, size)
        if count:
            parts.append(f"{count} {unit}{'s' if count != 1 else ''}")
    return " ".join(parts)


@dataclass
class _ActiveTimer:
    timer: threading.Timer
    label: str
    total_seconds: int
    ends_at: float
    ends_at_epoch: float


class TimerManager:
    """Owns running timers. `on_fire` is how a finished timer reaches the user."""

    def __init__(self, on_fire: Callable[[str], None]) -> None:
        self._on_fire = on_fire
        self._timers: dict[threading.Timer, _ActiveTimer] = {}
        self._lock = threading.Lock()

    def set_timer(self, slots: dict[str, str]) -> ToolResult:
        raw = slots.get("duration")
        if raw is None:
            return ToolResult(False, "For how long?",
                follow_up=FollowUp("set_timer", "duration"))
        seconds = parse_duration(raw)
        if seconds is None:
            return ToolResult(False, "Sorry, I didn't catch how long. For how long?",
                follow_up=FollowUp("set_timer", "duration"))
        if seconds > MAX_SECONDS:
            return ToolResult(False, "That's longer that I can time. The limit is 24 hours.")

        label = format_duration(seconds)
        timer = threading.Timer(seconds, self._fire, args=(label,))
        timer.daemon = True
        ends_at_epoch = time.time() + seconds
        entry = _ActiveTimer(
            timer=timer,
            label=label,
            total_seconds=seconds,
            ends_at=time.monotonic() + seconds,
            ends_at_epoch=ends_at_epoch,
        )
        with self._lock:
            self._timers[timer] = entry
        timer.start()
        card = {
            "kind": "timer",
            "mode": "single",
            "timers": [
                {
                    "label": label,
                    "total_seconds": seconds,
                    "remaining_seconds": seconds,
                    "ends_at": ends_at_epoch,
                }
            ],
        }
        return ToolResult(True, f"Timer set for {label}.", {"seconds": seconds, "card": card})

    def list_timers(self, slots: dict[str, str]) -> ToolResult:
        now = time.monotonic()
        with self._lock:
            active = sorted(self._timers.values(), key=lambda e: e.ends_at)
        if not active:
            return ToolResult(True, "You have no active timers.", {"timers": []})

        items = [
            (entry, max(1, round(entry.ends_at - now)))
            for entry in active
        ]
        data = [
            {
                "label": e.label,
                "total_seconds": e.total_seconds,
                "remaining_seconds": rem,
                "ends_at": e.ends_at_epoch,
            }
            for e, rem in items
        ]
        card = {
            "kind": "timer",
            "mode": "list",
            "timers": data,
        }
        if len(items) == 1:
            e, rem = items[0]
            return ToolResult(
                True,
                f"You have {format_duration(rem)} left on your {e.label} timer.",
                {"timers": data, "card": card},
            )
        spoken = ", and ".join(
            f"{format_duration(rem)} left on your {e.label} timer" for e, rem in items[:5]
        )
        return ToolResult(
            True,
            f"You have {len(items)} active timers: {spoken}.",
            {"timers": data, "card": card},
        )

    def cancel_timer(self, slots: dict[str, str]) -> ToolResult:
        which = normalize(slots.get("which", ""))
        with self._lock:
            active = sorted(self._timers.values(), key=lambda e: e.ends_at)
            if not active:
                return ToolResult(False, "You have no active timers to cancel.")

            if which in _ALL:
                count = len(active)
                for entry in active:
                    entry.timer.cancel()
                self._timers.clear()
                if count == 1:
                    return ToolResult(True, f"Cancelled your {active[0].label} timer.")
                return ToolResult(True, f"Cancelled all {count} timers.")

            if not which:
                if len(active) == 1:
                    entry = active[0]
                    entry.timer.cancel()
                    self._timers.pop(entry.timer, None)
                    return ToolResult(True, f"Cancelled your {entry.label} timer.")
                labels = ", and ".join(e.label for e in active[:5])
                return ToolResult(
                    False,
                    f"You have {len(active)} timers: {labels}. Which one should I cancel?",
                    follow_up=FollowUp("cancel_timer", "which"),
                )

            target_seconds = parse_duration(which)
            matches = [
                e for e in active
                if (target_seconds is not None and e.total_seconds == target_seconds)
                or which in e.label.lower()
            ]
            if not matches:
                return ToolResult(False, f"I didn't find a timer for {which}.")
            entry = matches[0]
            entry.timer.cancel()
            self._timers.pop(entry.timer, None)
            return ToolResult(True, f"Cancelled your {entry.label} timer.")

    def _fire(self, label: str) -> None:
        current = threading.current_thread()
        with self._lock:
            self._timers.pop(current, None)  # type: ignore[arg-type]
        self._on_fire(f"Your timer for {label} is done.")

    def cancel_all(self) -> None:
        with self._lock:
            for t in self._timers:
                t.cancel()
            self._timers.clear()
