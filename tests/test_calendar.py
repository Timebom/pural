from datetime import datetime, timedelta, timezone

import pytest

from assistant.tools.calendar import (
    CalendarView,
    parse_calendar_query,
    parse_ics,
)

NOW = datetime(2026, 10, 29, 15, 30)  # Thursday, October 29, 2026
IST = timezone(timedelta(hours=5, minutes=30))

SAMPLE_ICS = """BEGIN:VCALENDAR\r
VERSION:2.0\r
BEGIN:VEVENT\r
DTSTART:20261029T093000\r
DTEND:20261029T100000\r
SUMMARY:Morning Standup\r
BEGIN:VALARM\r
ACTION:DISPLAY\r
SUMMARY:Alarm should be ignored\r
TRIGGER:-PT10M\r
END:VALARM\r
END:VEVENT\r
BEGIN:VEVENT\r
DTSTART:20261029T163000\r
DURATION:PT45M\r
SUMMARY:Design Review\\, Part\r
  2\r
LOCATION:Room 4B\r
END:VEVENT\r
BEGIN:VEVENT\r
DTSTART:20261029T180000\r
DTEND:20261029T190000\r
STATUS:CANCELLED\r
SUMMARY:Cancelled Sync\r
END:VEVENT\r
BEGIN:VEVENT\r
DTSTART;VALUE=DATE:20261030\r
DTEND;VALUE=DATE:20261031\r
SUMMARY:Hack Day\r
END:VEVENT\r
BEGIN:VEVENT\r
DTSTART:20261030T100000\r
DTEND:20261030T110000\r
SUMMARY:Dentist\r
LOCATION:City Clinic\r
END:VEVENT\r
END:VCALENDAR\r
"""


def test_parse_ics_handles_folding_escaping_valarm_cancelled_and_duration():
    events = parse_ics(SAMPLE_ICS, datetime(2026, 10, 29, 0, 0), datetime(2026, 10, 30, 0, 0), IST)
    assert [(e.title, e.start, e.end, e.location) for e in events] == [
        ("Morning Standup", datetime(2026, 10, 29, 9, 30), datetime(2026, 10, 29, 10, 0), ""),
        ("Design Review, Part 2", datetime(2026, 10, 29, 16, 30), datetime(2026, 10, 29, 17, 15), "Room 4B"),
    ]
    # Also survive Windows-doubled CRCRLF line endings on folded lines
    doubled = SAMPLE_ICS.replace("\r\n", "\r\r\n")
    events_doubled = parse_ics(doubled, datetime(2026, 10, 29, 0, 0), datetime(2026, 10, 30, 0, 0), IST)
    assert [e.title for e in events_doubled] == ["Morning Standup", "Design Review, Part 2"]


def test_parse_ics_timezones_and_unknown_tzid_fallback():
    ics = """BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART:20261029T110000Z
DTEND:20261029T120000Z
SUMMARY:UTC Call
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=America/New_York:20261029T090000
DTEND;TZID=America/New_York:20261029T100000
SUMMARY:NYC Call
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=Mars/Olympus:20261029T200000
DTEND;TZID=Mars/Olympus:20261029T210000
SUMMARY:Fallback Call
END:VEVENT
END:VCALENDAR
"""
    events = parse_ics(ics, datetime(2026, 10, 29, 0, 0), datetime(2026, 10, 30, 0, 0), IST)
    # 11:00 UTC -> 16:30 IST; 09:00 EDT (UTC-4) -> 18:30 IST; unknown TZID stays 20:00 local
    assert [(e.title, e.start.hour, e.start.minute) for e in events] == [
        ("UTC Call", 16, 30),
        ("NYC Call", 18, 30),
        ("Fallback Call", 20, 0),
    ]


def test_parse_ics_multiday_all_day_event_overlaps_each_day():
    ics = """BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261029
DTEND;VALUE=DATE:20261031
SUMMARY:Offsite
END:VEVENT
END:VCALENDAR
"""
    assert len(parse_ics(ics, datetime(2026, 10, 29), datetime(2026, 10, 30), IST)) == 1
    assert len(parse_ics(ics, datetime(2026, 10, 30), datetime(2026, 10, 31), IST)) == 1
    assert len(parse_ics(ics, datetime(2026, 10, 31), datetime(2026, 11, 1), IST)) == 0


def test_parse_ics_recurrence_weekly_byday_with_exdate_and_monthly_clamp():
    ics = """BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART:20261019T090000
DTEND:20261019T093000
RRULE:FREQ=WEEKLY;BYDAY=MO,TH
EXDATE:20261029T090000
SUMMARY:Team Sync
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20260131
DTEND;VALUE=DATE:20260201
RRULE:FREQ=MONTHLY;COUNT=3
SUMMARY:Month End
END:VEVENT
END:VCALENDAR
"""
    # Oct 29 (Thu) is excluded by EXDATE, so only Nov 2 (Mon) appears in Oct 29..Nov 5
    syncs = parse_ics(ics, datetime(2026, 10, 29), datetime(2026, 11, 5), IST)
    assert [(e.title, e.start) for e in syncs] == [("Team Sync", datetime(2026, 11, 2, 9, 0))]

    # Jan 31 + 1 month clamps cleanly to Feb 28 (2026 is not a leap year)
    feb = parse_ics(ics, datetime(2026, 2, 1), datetime(2026, 3, 1), IST)
    assert [(e.title, e.start) for e in feb] == [("Month End", datetime(2026, 2, 28, 0, 0))]


@pytest.mark.parametrize("phrase, mode, start, end, label", [
    ("", "day", datetime(2026, 10, 29), datetime(2026, 10, 30), "today"),
    ("today", "day", datetime(2026, 10, 29), datetime(2026, 10, 30), "today"),
    ("tomorrow", "day", datetime(2026, 10, 30), datetime(2026, 10, 31), "tomorrow"),
    ("this week", "range", datetime(2026, 10, 29), datetime(2026, 11, 5), "this week"),
    ("next week", "range", datetime(2026, 11, 2), datetime(2026, 11, 9), "next week"),
    ("friday", "day", datetime(2026, 10, 30), datetime(2026, 10, 31), "tomorrow"),
    ("monday", "day", datetime(2026, 11, 2), datetime(2026, 11, 3), "on Monday"),
    ("thursday", "day", datetime(2026, 10, 29), datetime(2026, 10, 30), "today"),
    ("next thursday", "day", datetime(2026, 11, 5), datetime(2026, 11, 6), "on Thursday"),
    ("december 25", "day", datetime(2026, 12, 25), datetime(2026, 12, 26), "on December 25"),
    ("january 5", "day", datetime(2027, 1, 5), datetime(2027, 1, 6), "on January 5"),
    ("next", "next", NOW, NOW + timedelta(days=30), "upcoming"),
])
def test_parse_calendar_query(phrase, mode, start, end, label):
    assert parse_calendar_query(phrase, NOW) == (mode, start, end, label)


def test_parse_calendar_query_rejects_unknown():
    assert parse_calendar_query("banana", NOW) is None


def test_calendar_view_missing_or_empty_folder(tmp_path):
    assert "No calendar files found" in CalendarView(tmp_path / "nope", now=lambda: NOW).get_calendar({}).message
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    assert "No calendar files found" in CalendarView(empty_dir, now=lambda: NOW).get_calendar({}).message


def test_calendar_view_today_tomorrow_week_and_next(tmp_path):
    cal_file = tmp_path / "personal.ics"
    cal_file.write_text(SAMPLE_ICS, encoding="utf-8", newline="")
    cal = CalendarView(cal_file, now=lambda: NOW, local_tz=IST)

    today = cal.get_calendar({})
    assert today.ok
    assert today.message == (
        "You have 2 events today: Morning Standup at 9:30 AM, and Design Review, Part 2 at 4:30 PM."
    )

    tomorrow = cal.get_calendar({"when": "tomorrow"})
    assert tomorrow.ok
    assert tomorrow.message == (
        "You have 2 events tomorrow: Hack Day all day, and Dentist at 10 AM."
    )

    week = cal.get_calendar({"when": "this week"})
    assert week.ok
    assert "Morning Standup today at 9:30 AM" in week.message
    assert "Hack Day tomorrow all day" in week.message
    assert "Dentist tomorrow at 10 AM" in week.message

    # At 15:30, Morning Standup (9:30) is past; next event is Design Review at 4:30 PM
    nxt = cal.get_calendar({"when": "next"})
    assert nxt.ok
    assert nxt.message == "Your next event is Design Review, Part 2 at Room 4B today at 4:30 PM."

    # Empty day
    empty = cal.get_calendar({"when": "monday"})
    assert empty.ok and empty.message == "You have nothing on your calendar on Monday."


def test_calendar_view_reads_multiple_ics_files_and_caps_spoken_list(tmp_path):
    cal_dir = tmp_path / "cals"
    cal_dir.mkdir()
    events_a = "\n".join(
        f"BEGIN:VEVENT\nDTSTART:20261029T{9 + i:02d}0000\nSUMMARY:Event {i + 1}\nEND:VEVENT"
        for i in range(4)
    )
    events_b = "\n".join(
        f"BEGIN:VEVENT\nDTSTART:20261029T{14 + i:02d}0000\nSUMMARY:Event {i + 5}\nEND:VEVENT"
        for i in range(3)
    )
    (cal_dir / "work.ics").write_text(f"BEGIN:VCALENDAR\n{events_a}\nEND:VCALENDAR\n", encoding="utf-8")
    (cal_dir / "home.ics").write_text(f"BEGIN:VCALENDAR\n{events_b}\nEND:VCALENDAR\n", encoding="utf-8")

    res = CalendarView(cal_dir, now=lambda: NOW, local_tz=IST).get_calendar({})
    assert res.ok
    assert res.message.startswith("You have 7 events today: Event 1 at 9 AM")
    assert res.message.endswith(", and 2 more.")
    assert len(res.data["events"]) == 7


def test_calendar_view_no_upcoming_events(tmp_path):
    ics = "BEGIN:VCALENDAR\nBEGIN:VEVENT\nDTSTART:20261020T090000\nSUMMARY:Old\nEND:VEVENT\nEND:VCALENDAR\n"
    f = tmp_path / "old.ics"
    f.write_text(ics, encoding="utf-8")
    res = CalendarView(f, now=lambda: NOW, local_tz=IST).get_calendar({"when": "next"})
    assert res.ok and res.message == "You have no upcoming events on your calendar."
