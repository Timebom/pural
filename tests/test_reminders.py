import threading
import time
from datetime import datetime

import pytest

from assistant.tools.reminders import (
    ReminderService,
    describe_time,
    to_second_person,
)


@pytest.fixture
def fired():
    return []


@pytest.fixture
def svc(tmp_path, fired):
    return ReminderService(tmp_path / "reminders.json", on_fire=fired.append)


def add(svc, task, when="in 1 minute"):
    return svc.set_reminder({"task": task, "when": when})


def test_set_from_one_sentence(svc):
    result = svc.set_reminder({"text": "call my mom in one minute"})
    assert result.ok and "call your mom" in result.message


def test_asks_for_what_is_missing(svc):
    nothing = svc.set_reminder({})
    assert nothing.message == "What should I remind you about?" and nothing.follow_up.slot == "text"
    no_time = svc.set_reminder({"task": "buy milk"})
    assert no_time.message == "When should I remind you?"
    assert (no_time.follow_up.slot, no_time.follow_up.slots) == ("when", {"task": "buy milk"})
    no_task = svc.set_reminder({"when": "in 5 minutes"})
    assert no_task.message == "Remind you to do what?"
    assert (no_task.follow_up.slot, no_task.follow_up.slots) == ("task", {"when": "in 5 minutes"})


def test_rejects_bad_and_past_times(svc):
    bad = add(svc, "x", "next friday")
    assert not bad.ok and "didn't catch when" in bad.message and bad.follow_up.slot == "when"
    past = add(svc, "x", "today at midnight")
    assert not past.ok and "already passed" in past.message


def test_persists_across_restarts(tmp_path, svc):
    add(svc, "buy milk")
    restarted = ReminderService(tmp_path / "reminders.json", on_fire=lambda m: None)
    assert restarted.list_reminders({}).message.startswith("You have one reminder:")


def test_corrupt_file_is_set_aside(tmp_path):
    path = tmp_path / "reminders.json"
    path.write_text("not json at all")
    service = ReminderService(path, on_fire=lambda m: None)
    assert service.list_reminders({}).message == "You have no reminders."
    assert path.with_suffix(".corrupt").exists()


def test_save_is_atomic(tmp_path, svc):
    add(svc, "buy milk")
    assert (tmp_path / "reminders.json").exists()
    assert not (tmp_path / "reminders.tmp").exists()


def test_on_time_reminder(svc, fired):
    add(svc, "call my mom")
    assert svc.fire_due(now=time.time() + 61) == 1
    assert fired == ["Reminder: call your mom."]
    assert svc.fire_due(now=time.time() + 61) == 0          # at most once


def test_reminders_that_came_due_together_are_grouped(svc, fired):
    add(svc, "stand up")
    add(svc, "drink water")
    svc.fire_due(now=time.time() + 61)
    assert fired == ["You have 2 reminders: stand up. drink water."]


def test_missed_reminders_are_grouped_and_capped(svc, fired):
    for task in ["call my mom", "buy milk", "take my medicine", "water the plants",
                 "pay rent", "book flights", "email my boss"]:
        add(svc, task)
    assert svc.fire_due(now=time.time() + 3600) == 5
    assert fired[-1] == ("You missed 5 reminders: call your mom. buy milk. "
                         "take your medicine. water the plants. pay rent.")
    assert svc.fire_due(now=time.time() + 3600) == 2
    assert fired[-1] == "You missed 2 reminders: book flights. email your boss."
    assert svc.fire_due(now=time.time() + 3600) == 0
    assert len(fired) == 2


def test_fire_messages_mix_on_time_and_missed():
    messages = ReminderService._fire_messages(
        [{"task": "a", "due": 1000.0}, {"task": "b", "due": 100.0}], now=1010.0)
    assert messages[0] == "Reminder: a."
    assert messages[1].startswith("You missed a reminder from") and messages[1].endswith(": b.")


def test_list(svc):
    assert svc.list_reminders({}).message == "You have no reminders."
    for i in range(6):
        add(svc, f"task {i}", f"in {i + 1} minutes")
    message = svc.list_reminders({}).message
    assert message.startswith("You have 6 reminders:") and message.endswith("And 1 more.")


def test_delete_by_fuzzy_name(svc):
    add(svc, "dentist appointment")
    result = svc.delete_reminder({"task": "dentest"})            # misheard by the transcriber
    assert result.ok and "dentist appointment" in result.message
    assert svc.list_reminders({}).message == "You have no reminders."


def test_delete_asks_when_ambiguous(svc):
    add(svc, "call mom")
    add(svc, "call dad")
    result = svc.delete_reminder({"task": "call"})
    assert not result.ok and result.message.startswith("That matches 2 reminders")
    assert result.follow_up.slot == "task"
    assert svc.list_reminders({}).message.startswith("You have 2 reminders")   # nothing deleted


def test_delete_never_claims_success_for_nothing(svc):
    add(svc, "call mom")
    assert svc.delete_reminder({"task": "cats"}).message == "I couldn't find a reminder about cats."
    assert svc.delete_reminder({"task": "my"}).message == "Which reminder?"


def test_delete_all(svc):
    add(svc, "a")
    add(svc, "b")
    assert svc.delete_reminder({"task": "all"}).message == "Okay, I cleared 2 reminders."
    assert svc.list_reminders({}).message == "You have no reminders."


def test_background_thread_fires_due_reminders(tmp_path):
    done, heard = threading.Event(), []
    service = ReminderService(tmp_path / "r.json", poll_seconds=0.05,
                              on_fire=lambda message: (heard.append(message), done.set()))
    service.set_reminder({"task": "check the oven", "when": "in 1 second"})
    service.start()
    try:
        assert done.wait(timeout=5)
    finally:
        service.stop()
    assert heard == ["Reminder: check the oven."]


NOW = datetime(2026, 10, 29, 15, 30)                              # a Thursday


@pytest.mark.parametrize("due, spoken", [
    (datetime(2026, 10, 29, 17, 0), "today at 5 PM"),
    (datetime(2026, 10, 29, 17, 5), "today at 5:05 PM"),
    (datetime(2026, 10, 30, 9, 0), "tomorrow at 9 AM"),
    (datetime(2026, 10, 28, 9, 0), "yesterday at 9 AM"),
    (datetime(2026, 11, 1, 9, 0), "on Sunday at 9 AM"),
    (datetime(2026, 11, 8, 9, 0), "on November 8 at 9 AM"),
    (datetime(2026, 10, 30, 0, 0), "tomorrow at 12 AM"),
    (datetime(2026, 10, 30, 12, 0), "tomorrow at 12 PM"),
])
def test_describe_time(due, spoken):
    assert describe_time(due, NOW) == spoken


@pytest.mark.parametrize("text, spoken", [
    ("call my mom", "call your mom"), ("i'm late", "you're late"), ("buy milk", "buy milk"),
])
def test_to_second_person(text, spoken):
    assert to_second_person(text) == spoken
