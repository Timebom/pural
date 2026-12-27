import calendar as pycal
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from assistant.core.intents import normalize
from assistant.interfaces import ToolResult
from assistant.tools.reminders import clock_text, describe_time

log = logging.getLogger(__name__)

MAX_SPOKEN = 5
NEXT_LOOKAHEAD_DAYS = 30
_MAX_RRULE_STEPS = 2000

_UNESCAPE_RE = re.compile(r"\\([\\,;nN])")
_DURATION_RE = re.compile(
    r"^(?P<sign>[+-])?P(?:(?P<w>\d+)W)?(?:(?P<d>\d+)D)?"
    r"(?:T(?:(?P<h>\d+)H)?(?:(?P<m>\d+)M)?(?:(?P<s>\d+)S)?)?$"
)
_ICAL_BYDAY = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
_DAY_NAMES = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}
_MONTH_DAY_RE = re.compile(r"^(?:on\s+|for\s+)?([a-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?$")
_DAY_MONTH_RE = re.compile(r"^(?:on\s+|for\s+)?(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([a-z]+)$")


@dataclass(frozen=True)
class CalendarEvent:
    title: str
    start: datetime
    end: datetime
    all_day: bool = False
    location: str = ""


@dataclass(frozen=True)
class _RawEvent:
    title: str
    start: datetime
    end: datetime
    all_day: bool
    location: str
    rrule: str
    exdates: tuple[datetime, ...]


def _default_tz() -> tzinfo:
    return datetime.now().astimezone().tzinfo or timezone.utc


def _unfold(text: str) -> list[str]:
    """Unfold RFC 5545 continuation lines (handles LF, CRLF, CR, and Windows-doubled CRCRLF)."""
    normalized = re.sub(r"\r+\n", "\n", text).replace("\r", "\n")
    unfolded = re.sub(r"\n[ \t]", "", normalized)
    return [line for line in unfolded.split("\n") if line]


def _parse_line(line: str) -> tuple[str, dict[str, str], str] | None:
    if ":" not in line:
        return None
    head, value = line.split(":", 1)
    parts = head.split(";")
    name = parts[0].strip().upper()
    params: dict[str, str] = {}
    for part in parts[1:]:
        if "=" in part:
            k, v = part.split("=", 1)
            params[k.strip().upper()] = v.strip().strip('"')
    return name, params, value


def _unescape(text: str) -> str:
    return _UNESCAPE_RE.sub(lambda m: " " if m.group(1) in "nN" else m.group(1), text).strip()


def _parse_ical_dt(
    value: str, params: dict[str, str], local_tz: tzinfo
) -> tuple[datetime, bool] | None:
    raw = value.strip()
    if not raw:
        return None
    is_date = params.get("VALUE", "").upper() == "DATE" or (len(raw) == 8 and raw.isdigit())
    if is_date:
        try:
            d = datetime.strptime(raw[:8], "%Y%m%d").date()
            return datetime.combine(d, time.min), True
        except ValueError:
            return None
    if raw.endswith("Z"):
        try:
            dt = datetime.strptime(raw, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            return dt.astimezone(local_tz).replace(tzinfo=None), False
        except ValueError:
            return None
    try:
        dt = datetime.strptime(raw[:15], "%Y%m%dT%H%M%S")
    except ValueError:
        return None
    tzid = params.get("TZID")
    if tzid:
        try:
            dt = dt.replace(tzinfo=ZoneInfo(tzid)).astimezone(local_tz).replace(tzinfo=None)
        except (ZoneInfoNotFoundError, ValueError):
            pass  # unknown/Windows TZID: treat as local time instead of crashing
    return dt, False


def _parse_ical_duration(value: str) -> timedelta | None:
    match = _DURATION_RE.match(value.strip().upper())
    if not match:
        return None
    delta = timedelta(
        weeks=int(match["w"] or 0),
        days=int(match["d"] or 0),
        hours=int(match["h"] or 0),
        minutes=int(match["m"] or 0),
        seconds=int(match["s"] or 0),
    )
    if delta <= timedelta(0):
        return None
    return -delta if match["sign"] == "-" else delta


def _add_months(dt: datetime, months: int) -> datetime:
    total = (dt.year * 12 + (dt.month - 1)) + months
    year, month0 = divmod(total, 12)
    month = month0 + 1
    day = min(dt.day, pycal.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def _is_excluded(occ: datetime, all_day: bool, exdates: tuple[datetime, ...]) -> bool:
    if not exdates:
        return False
    if all_day:
        return any(ex.date() == occ.date() for ex in exdates)
    key = (occ.year, occ.month, occ.day, occ.hour, occ.minute)
    return any((ex.year, ex.month, ex.day, ex.hour, ex.minute) == key for ex in exdates)


def _expand_rrule(
    raw: _RawEvent,
    window_start: datetime,
    window_end: datetime,
    local_tz: tzinfo,
) -> list[CalendarEvent]:
    parts: dict[str, str] = {}
    for token in raw.rrule.split(";"):
        if "=" in token:
            k, v = token.split("=", 1)
            parts[k.strip().upper()] = v.strip().upper()

    freq = parts.get("FREQ", "")
    if freq not in {"DAILY", "WEEKLY", "MONTHLY", "YEARLY"}:
        if raw.end > window_start and raw.start < window_end:
            return [CalendarEvent(raw.title, raw.start, raw.end, raw.all_day, raw.location)]
        return []

    try:
        interval = max(1, int(parts.get("INTERVAL", "1")))
    except ValueError:
        interval = 1

    count: int | None = None
    if "COUNT" in parts:
        try:
            count = max(0, int(parts["COUNT"]))
        except ValueError:
            count = None

    until: datetime | None = None
    if "UNTIL" in parts:
        parsed_until = _parse_ical_dt(parts["UNTIL"], {}, local_tz)
        if parsed_until is not None:
            u_dt, u_all_day = parsed_until
            until = datetime.combine(u_dt.date(), time(23, 59, 59)) if u_all_day else u_dt

    duration = raw.end - raw.start
    results: list[CalendarEvent] = []
    emitted = 0

    def _consider(occ_start: datetime) -> bool:
        """Returns False when generation should stop."""
        nonlocal emitted
        if until is not None and occ_start > until:
            return False
        if occ_start >= window_end:
            return False
        emitted += 1
        if not _is_excluded(occ_start, raw.all_day, raw.exdates):
            occ_end = occ_start + duration
            if occ_end > window_start and occ_start < window_end:
                results.append(
                    CalendarEvent(raw.title, occ_start, occ_end, raw.all_day, raw.location)
                )
        if count is not None and emitted >= count:
            return False
        return True

    if freq == "DAILY":
        step = 0
        if count is None and raw.start + duration < window_start:
            step = max(0, (window_start - duration - raw.start).days // interval)
        for _ in range(_MAX_RRULE_STEPS):
            if not _consider(raw.start + timedelta(days=step * interval)):
                break
            step += 1
    elif freq == "WEEKLY":
        byday_raw = parts.get("BYDAY", "")
        weekdays = sorted({
            _ICAL_BYDAY[d[-2:]]
            for d in byday_raw.split(",")
            if len(d) >= 2 and d[-2:] in _ICAL_BYDAY
        }) or [raw.start.weekday()]
        week0 = raw.start.date() - timedelta(days=raw.start.weekday())
        week = 0
        if count is None and raw.start + duration < window_start:
            days_behind = ((window_start - duration).date() - week0).days
            week = max(0, days_behind // (7 * interval) - 1)
        stopped = False
        for _ in range(_MAX_RRULE_STEPS):
            for wd in weekdays:
                cand = datetime.combine(
                    week0 + timedelta(days=week * 7 * interval + wd), raw.start.time()
                )
                if cand < raw.start:
                    continue
                if not _consider(cand):
                    stopped = True
                    break
            if stopped:
                break
            week += 1
    elif freq == "MONTHLY":
        step = 0
        if count is None and raw.start + duration < window_start:
            months_behind = (
                (window_start.year - raw.start.year) * 12 + (window_start.month - raw.start.month)
            )
            step = max(0, months_behind // interval - 1)
        for _ in range(_MAX_RRULE_STEPS):
            if not _consider(_add_months(raw.start, step * interval)):
                break
            step += 1
    elif freq == "YEARLY":
        step = 0
        if count is None and raw.start + duration < window_start:
            step = max(0, (window_start.year - raw.start.year) // interval - 1)
        for _ in range(_MAX_RRULE_STEPS):
            if not _consider(_add_months(raw.start, step * interval * 12)):
                break
            step += 1

    return results


def parse_ics(
    text: str,
    window_start: datetime,
    window_end: datetime,
    local_tz: tzinfo | None = None,
) -> list[CalendarEvent]:
    """Parse an iCalendar (.ics) string and return events overlapping [window_start, window_end)."""
    tz = local_tz or _default_tz()
    raw_events: list[_RawEvent] = []
    in_event = False
    nested_depth = 0
    props: dict[str, tuple[dict[str, str], str]] = {}
    exdates: list[datetime] = []

    for line in _unfold(text):
        parsed = _parse_line(line)
        if parsed is None:
            continue
        name, params, value = parsed
        upper_val = value.strip().upper()
        if name == "BEGIN":
            if upper_val == "VEVENT" and not in_event:
                in_event = True
                nested_depth = 0
                props = {}
                exdates = []
            elif in_event:
                nested_depth += 1  # skip VALARM and other nested components
            continue
        if name == "END":
            if in_event and nested_depth > 0:
                nested_depth -= 1
            elif in_event and upper_val == "VEVENT":
                in_event = False
                ev = _build_raw_event(props, exdates, tz)
                if ev is not None:
                    raw_events.append(ev)
            continue
        if not in_event or nested_depth > 0:
            continue
        if name == "EXDATE":
            for item in value.split(","):
                parsed_ex = _parse_ical_dt(item, params, tz)
                if parsed_ex is not None:
                    exdates.append(parsed_ex[0])
        else:
            props[name] = (params, value)

    events: list[CalendarEvent] = []
    for raw in raw_events:
        if raw.rrule:
            events.extend(_expand_rrule(raw, window_start, window_end, tz))
        elif raw.end > window_start and raw.start < window_end:
            events.append(CalendarEvent(raw.title, raw.start, raw.end, raw.all_day, raw.location))
    return events


def _build_raw_event(
    props: dict[str, tuple[dict[str, str], str]],
    exdates: list[datetime],
    local_tz: tzinfo,
) -> _RawEvent | None:
    if "STATUS" in props and props["STATUS"][1].strip().upper() == "CANCELLED":
        return None
    if "DTSTART" not in props:
        return None
    start_parsed = _parse_ical_dt(props["DTSTART"][1], props["DTSTART"][0], local_tz)
    if start_parsed is None:
        return None
    start, all_day = start_parsed

    end: datetime | None = None
    if "DTEND" in props:
        end_parsed = _parse_ical_dt(props["DTEND"][1], props["DTEND"][0], local_tz)
        if end_parsed is not None:
            end = end_parsed[0]
    elif "DURATION" in props:
        dur = _parse_ical_duration(props["DURATION"][1])
        if dur is not None and dur > timedelta(0):
            end = start + dur

    if end is None or end <= start:
        end = start + (timedelta(days=1) if all_day else timedelta(hours=1))

    title = _unescape(props["SUMMARY"][1]) if "SUMMARY" in props else ""
    title = title or "Untitled event"
    location = _unescape(props["LOCATION"][1]) if "LOCATION" in props else ""
    rrule = props["RRULE"][1].strip() if "RRULE" in props else ""
    return _RawEvent(title, start, end, all_day, location, rrule, tuple(exdates))


def _day_window(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min)
    return start, start + timedelta(days=1)


def parse_calendar_query(
    when: str, now: datetime
) -> tuple[str, datetime, datetime, str] | None:
    """Turn a natural phrase ('today', 'tomorrow', 'this week', 'friday', 'next', 'december 25')
    into (mode, window_start, window_end, spoken_label). mode is 'day', 'range', or 'next'."""
    cleaned = normalize(when)
    if cleaned in ("", "today", "for today", "on today"):
        return ("day", *_day_window(now.date()), "today")
    if cleaned in ("next", "upcoming", "next event", "next meeting", "next appointment"):
        return ("next", now, now + timedelta(days=NEXT_LOOKAHEAD_DAYS), "upcoming")
    if cleaned in ("tomorrow", "for tomorrow", "on tomorrow"):
        return ("day", *_day_window(now.date() + timedelta(days=1)), "tomorrow")
    if cleaned in ("this week", "for this week"):
        start = datetime.combine(now.date(), time.min)
        return ("range", start, start + timedelta(days=7), "this week")
    if cleaned in ("next week", "for next week"):
        days_to_monday = 7 - now.weekday()
        start = datetime.combine(now.date() + timedelta(days=days_to_monday), time.min)
        return ("range", start, start + timedelta(days=7), "next week")

    # Weekday: "friday", "on friday", "for monday", "next monday", "this friday"
    tokens = cleaned.split()
    force_next = False
    if tokens and tokens[0] in ("on", "for", "this", "next"):
        force_next = tokens[0] == "next"
        tokens = tokens[1:]
    if len(tokens) == 1 and tokens[0] in _DAY_NAMES:
        target_wd = _DAY_NAMES.index(tokens[0])
        delta = (target_wd - now.weekday()) % 7
        if force_next and delta == 0:
            delta = 7
        target_day = now.date() + timedelta(days=delta)
        if delta == 0:
            label = "today"
        elif delta == 1:
            label = "tomorrow"
        else:
            label = f"on {target_day:%A}"
        return ("day", *_day_window(target_day), label)

    # Month + day: "december 25" or "25 december"
    m1 = _MONTH_DAY_RE.match(cleaned)
    m2 = _DAY_MONTH_RE.match(cleaned)
    if m1 or m2:
        month_word, day_str = (m1.group(1), m1.group(2)) if m1 else (m2.group(2), m2.group(1))
        month = _MONTHS.get(month_word)
        if month is not None:
            day_num = int(day_str)
            year = now.year
            try:
                candidate = date(year, month, day_num)
            except ValueError:
                return None
            if candidate < now.date():
                try:
                    candidate = date(year + 1, month, day_num)
                except ValueError:
                    return None
            return ("day", *_day_window(candidate), f"on {candidate:%B} {candidate.day}")

    return None


def _day_phrase(d: date, today: date) -> str:
    days = (d - today).days
    if days == 0:
        return "today"
    if days == 1:
        return "tomorrow"
    if 2 <= days < 7:
        return f"on {d:%A}"
    return f"on {d:%B} {d.day}"


def _format_event(event: CalendarEvent, now: datetime, include_day: bool) -> str:
    if event.all_day:
        if include_day:
            return f"{event.title} {_day_phrase(event.start.date(), now.date())} all day"
        return f"{event.title} all day"
    when = describe_time(event.start, now) if include_day else f"at {clock_text(event.start)}"
    return f"{event.title} {when}"


def _join_spoken(items: list[str]) -> str:
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + ", and " + items[-1]


def _build_calendar_card(
    mode: str, label: str, events: list[CalendarEvent], now: datetime
) -> dict:
    return {
        "kind": "calendar",
        "mode": mode,
        "label": label,
        "events": [
            {
                "title": ev.title,
                "date_label": _day_phrase(ev.start.date(), now.date()),
                "time_label": "All day" if ev.all_day else clock_text(ev.start),
                "all_day": ev.all_day,
                "location": ev.location,
            }
            for ev in events[:12]
        ],
    }


class CalendarView:
    """Read-only calendar tool backed by a local .ics file or directory of .ics files."""

    def __init__(
        self,
        path: str | Path,
        now: Callable[[], datetime] = datetime.now,
        local_tz: tzinfo | None = None,
    ) -> None:
        self._path = Path(path)
        self._now = now
        self._local_tz = local_tz

    def _ics_files(self) -> list[Path]:
        p = self._path
        if p.is_file():
            return [p]
        if p.is_dir():
            return sorted(f for f in p.glob("*.ics") if f.is_file())
        return []

    def _load_events(self, window_start: datetime, window_end: datetime) -> list[CalendarEvent]:
        events: list[CalendarEvent] = []
        for file in self._ics_files():
            try:
                content = file.read_text(encoding="utf-8", errors="replace")
            except OSError as e:
                log.warning("could not read calendar file %s: %s", file, e)
                continue
            events.extend(parse_ics(content, window_start, window_end, self._local_tz))
        events.sort(key=lambda ev: (ev.start, not ev.all_day, ev.title.lower()))
        return events

    def get_calendar(self, slots: dict[str, str]) -> ToolResult:
        if not self._ics_files():
            return ToolResult(
                False,
                "No calendar files found. Add an iCalendar file to your calendar folder.",
            )

        now = self._now()
        query = parse_calendar_query(slots.get("when", ""), now)
        if query is None:
            return ToolResult(False, "I didn't understand which date to check on your calendar.")

        mode, window_start, window_end, label = query
        events = self._load_events(window_start, window_end)

        if mode == "next":
            upcoming = [ev for ev in events if ev.start >= now]
            if not upcoming:
                return ToolResult(
                    True,
                    "You have no upcoming events on your calendar.",
                    {"events": [], "card": _build_calendar_card("next", "upcoming", [], now)},
                )
            ev = upcoming[0]
            where = f" at {ev.location}" if ev.location else ""
            if ev.all_day:
                when_text = _day_phrase(ev.start.date(), now.date())
            else:
                when_text = describe_time(ev.start, now)
            return ToolResult(
                True,
                f"Your next event is {ev.title}{where} {when_text}.",
                {"events": [ev], "card": _build_calendar_card("next", "next event", [ev], now)},
            )

        if not events:
            return ToolResult(
                True,
                f"You have nothing on your calendar {label}.",
                {"events": [], "card": _build_calendar_card(mode, label, [], now)},
            )

        include_day = mode == "range"
        spoken_items = [_format_event(ev, now, include_day) for ev in events[:MAX_SPOKEN]]
        extra = len(events) - MAX_SPOKEN
        noun = "event" if len(events) == 1 else "events"
        body = _join_spoken(spoken_items)
        tail = f", and {extra} more" if extra > 0 else ""
        return ToolResult(
            True,
            f"You have {len(events)} {noun} {label}: {body}{tail}.",
            {"events": events, "card": _build_calendar_card(mode, label, events, now)},
        )
