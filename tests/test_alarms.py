import json
import time
from datetime import datetime, timedelta

import pytest

from assistant.tools.reminders import ReminderService, clock_text


@pytest.fixture
def heard():
    return []


@pytest.fixture
def svc(tmp_path, heard):
    return ReminderService(tmp_path / "reminders.json", on_fire=heard.append)


def due_of(svc, index=0) -> datetime:
    return datetime.fromtimestamp(svc._items[index]["due"])     # deliberately peeks inside


def test_set_alarm_confirms(svc):
    result = svc.set_alarm({"when": "tomorrow at 7 am"})
    assert result.ok and result.message == "Okay, alarm set for tomorrow at 7 AM."


def test_set_alarm_asks_for_a_time(svc):
    result = svc.set_alarm({})
    assert result.message == "What time should I set the alarm for?"
    assert (result.follow_up.intent, result.follow_up.slot) == ("set_alarm", "when")


def test_alarm_rejects_bad_and_past_times(svc):
    bad = svc.set_alarm({"when": "next friday"})
    assert not bad.ok and "didn't catch when" in bad.message
    assert bad.follow_up.slot == "when" and bad.follow_up.intent == "set_alarm"
    past = svc.set_alarm({"when": "today at midnight"})
    assert not past.ok and "already passed" in past.message


def test_alarms_and_reminders_are_separate(svc):
    svc.set_alarm({"when": "tomorrow at 7 am"})
    svc.set_reminder({"task": "buy milk", "when": "in 1 hour"})
    assert svc.list_reminders({}).message.startswith("You have one reminder:")
    assert "alarm" not in svc.list_reminders({}).message
    assert svc.list_alarms({}).message == "You have one alarm, for tomorrow at 7 AM."
    svc.delete_reminder({"task": "all"})
    assert svc.list_alarms({}).message.startswith("You have one alarm")        # untouched
    svc.set_reminder({"task": "buy milk", "when": "in 1 hour"})
    svc.cancel_alarm({"which": "all"})
    assert svc.list_reminders({}).message.startswith("You have one reminder:")  # untouched


def test_list_alarms(svc):
    assert svc.list_alarms({}).message == "You have no alarms."
    svc.set_alarm({"when": "tomorrow at 9 am"})
    svc.set_alarm({"when": "tomorrow at 6:30 am"})
    assert svc.list_alarms({}).message == (
        "You have 2 alarms: tomorrow at 6:30 AM, and tomorrow at 9 AM.")


def test_alarm_rings_on_time(svc, heard):
    svc.set_alarm({"when": "in 1 minute"})
    assert svc.fire_due(now=time.time() + 61) == 1
    assert heard == [f"Alarm. It's {clock_text(due_of(svc))}."]
    assert svc.fire_due(now=time.time() + 61) == 0                  # at most once


def test_missed_alarms(svc, heard):
    svc.set_alarm({"when": "in 1 minute"})
    svc.fire_due(now=time.time() + 3600)
    assert heard == [f"You missed your {clock_text(due_of(svc))} alarm."]


def test_several_missed_alarms_are_grouped(svc, heard):
    svc.set_alarm({"when": "in 1 minute"})
    svc.set_alarm({"when": "in 2 minutes"})
    svc.fire_due(now=time.time() + 3600)
    assert heard == ["You missed 2 alarms."]


def test_alarm_comes_before_reminders_in_one_batch(svc, heard):
    svc.set_reminder({"task": "stretch", "when": "in 1 minute"})
    svc.set_alarm({"when": "in 1 minute"})
    svc.fire_due(now=time.time() + 61)
    assert len(heard) == 2 and heard[0].startswith("Alarm.") and heard[1] == "Reminder: stretch."


def test_fire_messages_for_a_mixed_batch():
    messages = ReminderService._fire_messages(
        [{"task": "alarm", "kind": "alarm", "due": 1000.0},
         {"task": "stretch", "due": 1000.0}], now=1010.0)
    assert messages == [f"Alarm. It's {clock_text(datetime.fromtimestamp(1000.0))}.",
                        "Reminder: stretch."]


def test_cancel_when_there_are_none(svc):
    assert svc.cancel_alarm({}).message == "You have no alarms."


def test_cancel_the_only_alarm(svc):
    svc.set_alarm({"when": "tomorrow at 7 am"})
    result = svc.cancel_alarm({})
    assert result.ok and result.message == "Okay, I cancelled the alarm for tomorrow at 7 AM."
    assert svc.list_alarms({}).message == "You have no alarms."


def test_cancel_by_time(svc):
    svc.set_alarm({"when": "tomorrow at 7 am"})
    svc.set_alarm({"when": "tomorrow at 9 am"})
    result = svc.cancel_alarm({"which": "7 am"})
    assert result.ok and "7 AM" in result.message
    remaining = svc.list_alarms({}).message
    assert "9 AM" in remaining and "7 AM" not in remaining


def test_cancel_asks_when_ambiguous(svc):
    svc.set_alarm({"when": "tomorrow at 7 am"})
    svc.set_alarm({"when": "tomorrow at 9 am"})
    result = svc.cancel_alarm({})
    assert not result.ok and result.message.startswith("Which alarm?")
    assert (result.follow_up.intent, result.follow_up.slot) == ("cancel_alarm", "which")
    assert svc.list_alarms({}).message.startswith("You have 2 alarms")      # nothing deleted


def test_cancel_unknown_time_never_claims_success(svc):
    svc.set_alarm({"when": "tomorrow at 7 am"})
    result = svc.cancel_alarm({"which": "8 am"})
    assert not result.ok and "couldn't find an alarm for 8 am" in result.message
    assert result.follow_up.slot == "which"
    assert svc.list_alarms({}).message.startswith("You have one alarm")


def test_cancel_all(svc):
    svc.set_alarm({"when": "tomorrow at 7 am"})
    svc.set_alarm({"when": "tomorrow at 9 am"})
    assert svc.cancel_alarm({"which": "all"}).message == "Okay, I cleared 2 alarms."


def test_alarms_survive_a_restart(tmp_path, svc):
    svc.set_alarm({"when": "tomorrow at 7 am"})
    restarted = ReminderService(tmp_path / "reminders.json", on_fire=lambda m: None)
    assert restarted.list_alarms({}).message == "You have one alarm, for tomorrow at 7 AM."


def test_files_from_before_alarms_still_load(tmp_path):
    path = tmp_path / "reminders.json"
    path.write_text(json.dumps([{"id": "abc12345", "task": "buy milk",
                                 "due": time.time() + 600, "status": "pending"}]))
    service = ReminderService(path, on_fire=lambda m: None)
    assert service.list_reminders({}).message.startswith("You have one reminder:")
    assert service.list_alarms({}).message == "You have no alarms."


def test_a_repeating_alarm_says_so(svc):
    assert svc.set_alarm({"when": "7 am every weekday"}).message == \
        "Okay, alarm set for 7 AM every weekday."
    assert svc.list_alarms({}).message == "You have one alarm, for 7 AM every weekday."


def test_the_repeat_can_come_from_its_own_slot(svc):
    result = svc.set_alarm({"repeat": "daily", "when": "7 am"})
    assert result.message == "Okay, alarm set for 7 AM every day."
    assert result.data["repeat"] == [0, 1, 2, 3, 4, 5, 6]


def test_a_repeating_alarm_asks_for_a_time_and_remembers_the_repeat(svc):
    result = svc.set_alarm({"repeat": "daily"})
    assert result.message == "What time should I set the alarm for?"
    assert result.follow_up.slots == {"repeat": "every day"}
    answered = svc.set_alarm({**result.follow_up.slots, "when": "7 am"})   # what Conversation does
    assert answered.message == "Okay, alarm set for 7 AM every day."


def test_a_repeating_alarm_needs_a_clock_time(svc):
    result = svc.set_alarm({"when": "in 5 minutes every day"})
    assert not result.ok and result.message.startswith("A repeating alarm needs a clock time")
    assert result.follow_up.slots == {"repeat": "every day"}


def test_a_repeating_alarm_rings_and_moves_to_the_next_day(svc, heard):
    svc.set_alarm({"when": "7 am every day"})
    first = svc._items[0]["due"]
    assert svc.fire_due(now=first + 5) == 1
    assert heard == ["Alarm. It's 7 AM."]
    item = svc._items[0]
    assert item["status"] == "pending"                                   # still scheduled
    assert datetime.fromtimestamp(item["due"]).date() == \
        (datetime.fromtimestamp(first) + timedelta(days=1)).date()
    assert svc.fire_due(now=first + 5) == 0                              # not again today


def test_a_weekday_alarm_skips_the_weekend(svc, heard):
    svc.set_alarm({"when": "7 am every weekday"})
    first = svc._items[0]["due"]
    svc.fire_due(now=first + 5)
    assert datetime.fromtimestamp(svc._items[0]["due"]).weekday() in (0, 1, 2, 3, 4)


def test_after_a_long_absence_a_repeating_alarm_is_missed_once(svc, heard):
    svc.set_alarm({"when": "7 am every day"})
    first = svc._items[0]["due"]
    later = first + 10 * 86400
    svc.fire_due(now=later)
    assert heard == ["You missed your 7 AM alarm."]
    assert svc._items[0]["due"] > later and svc._items[0]["status"] == "pending"
    assert svc.fire_due(now=later) == 0


def test_cancelling_a_repeating_alarm_removes_the_series(svc):
    svc.set_alarm({"when": "7 am every weekday"})
    assert svc.cancel_alarm({"which": "7 am"}).message == \
        "Okay, I cancelled the alarm for 7 AM every weekday."
    assert svc.list_alarms({}).message == "You have no alarms."


def test_repeating_alarms_survive_a_restart(tmp_path, svc):
    svc.set_alarm({"when": "7 am every monday and thursday"})
    restarted = ReminderService(tmp_path / "reminders.json", on_fire=lambda m: None)
    assert restarted.list_alarms({}).message == \
        "You have one alarm, for 7 AM every Monday and Thursday."


def test_a_damaged_repeat_field_is_ignored(tmp_path):
    path = tmp_path / "reminders.json"
    path.write_text(json.dumps([{"id": "a1", "task": "alarm", "kind": "alarm", "status": "pending",
                                 "due": time.time() + 600, "repeat": "banana"}]))
    service = ReminderService(path, on_fire=lambda m: None)
    assert "every" not in service.list_alarms({}).message


def test_pending_summary(svc):
    assert svc.pending_summary() == ""
    svc.set_alarm({"when": "tomorrow at 7 am"})
    assert svc.pending_summary() == "1 alarm"
    svc.set_reminder({"task": "a", "when": "in 1 hour"})
    svc.set_reminder({"task": "b", "when": "in 2 hours"})
    assert svc.pending_summary() == "1 alarm and 2 reminders"
