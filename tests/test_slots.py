from datetime import datetime

import pytest

from assistant.core.intents import CLASSIFIER_INTENTS, RULES_ONLY_INTENTS, UNKNOWN_INTENT
from assistant.core.slots import EXTRACTORS, build_intent, extract_slots
from assistant.tools.calculator import calculate

NOW = datetime(2026, 10, 29, 15, 30)  # Thursday, October 29, 2026


def test_every_classifier_intent_has_an_extractor_and_power_is_excluded():
    assert set(EXTRACTORS) == set(CLASSIFIER_INTENTS)
    assert set(RULES_ONLY_INTENTS).isdisjoint(EXTRACTORS)
    assert build_intent(UNKNOWN_INTENT, "hello there") is None
    for blocked in RULES_ONLY_INTENTS:
        assert build_intent(blocked, "shut down the computer") is None


@pytest.mark.parametrize("intent_name, text, expected", [
    # set_timer
    ("set_timer", "give me a countdown of five minutes", {"duration": "five minutes"}),
    ("set_timer", "remind me in two and a half hours", {"duration": "two and a half hours"}),
    ("set_timer", "start a countdown", {}),
    # cancel_timer
    ("cancel_timer", "stop the 5 minute countdown", {"which": "5 minute"}),
    ("cancel_timer", "clear every active timer", {"which": "all"}),
    ("cancel_timer", "kill the timer", {}),
    # set_alarm
    ("set_alarm", "I need an alarm for seven in the morning", {"when": "seven am"}),
    ("set_alarm", "get me up at 6:30 every weekday", {"when": "at 6:30 every weekday"}),
    ("set_alarm", "wake me tomorrow at eight in the evening", {"when": "tomorrow at eight pm"}),
    ("set_alarm", "add a daily alarm", {"repeat": "every day"}),
    ("set_alarm", "set an alarm please", {}),
    # cancel_alarm
    ("cancel_alarm", "turn off my 7 am alarm", {"which": "7 am"}),
    ("cancel_alarm", "clear all alarms", {"which": "all"}),
    ("cancel_alarm", "turn off the alarm", {}),
    # set_reminder
    ("set_reminder", "don't let me forget to call mom at 6 pm", {"text": "call mom at 6 pm"}),
    ("set_reminder", "remember to buy groceries tomorrow", {"text": "buy groceries tomorrow"}),
    ("set_reminder", "note to self stretch at 5", {"text": "stretch at 5"}),
    ("set_reminder", "remind me", {}),
    # delete_reminder
    ("delete_reminder", "forget my dentist reminder", {"task": "dentist"}),
    ("delete_reminder", "drop all my reminders", {"task": "all"}),
    ("delete_reminder", "delete my reminder", {}),
    # get_weather
    ("get_weather", "how's it looking in Delhi right now", {"location": "delhi"}),
    ("get_weather", "will it rain in Mumbai tomorrow", {"location": "mumbai", "day": "tomorrow"}),
    ("get_weather", "do I need an umbrella tomorrow", {"day": "tomorrow"}),
    ("get_weather", "how hot is it outside", {}),
    # web_search
    ("web_search", "could you google latest python release", {"query": "latest python release"}),
    ("web_search", "find best espresso beans online", {"query": "best espresso beans"}),
    ("web_search", "search the web", {}),
    # get_calendar
    ("get_calendar", "am I free tomorrow afternoon", {"when": "tomorrow"}),
    ("get_calendar", "what meetings do I have lined up this week", {"when": "this week"}),
    ("get_calendar", "when is my next appointment", {"when": "next"}),
    ("get_calendar", "do I have plans on December 25", {"when": "december 25"}),
    ("get_calendar", "what's on my schedule", {}),
    # set_volume & mute_volume
    ("set_volume", "put the sound around forty five percent", {"level": "45"}),
    ("set_volume", "change the volume", {}),
    ("mute_volume", "silence the speakers", {}),
    ("mute_volume", "unmute audio please", {"action": "unmute"}),
    # calculate
    ("calculate", "what do you get if you multiply seven by eight", {"expression": "seven times eight"}),
    ("calculate", "divide 100 by 4", {"expression": "100 divided by 4"}),
    ("calculate", "subtract 14 from 50", {"expression": "50 minus 14"}),
    ("calculate", "solve 12 plus 30", {"expression": "12 plus 30"}),
    ("calculate", "do some math", {}),
    # system_status
    ("system_status", "how much battery is left", {"what": "battery"}),
    ("system_status", "is my computer running slow", {"what": "cpu"}),
    ("system_status", "what's using all my memory", {"what": "memory"}),
    ("system_status", "how full is my hard drive", {"what": "disk"}),
    ("system_status", "how's my laptop doing", {}),
    # no-slot intents stay empty
    ("get_time", "do you know what time it is", {}),
    ("volume_up", "it's too quiet in here", {}),
    ("play_music", "put the tunes back on", {}),
    ("tell_joke", "make me laugh", {}),
    # open_app
    ("open_app", "fire up visual studio code for me", {"app": "visual studio code"}),
    ("open_app", "boot up the firefox app", {"app": "firefox"}),
    ("open_app", "launch an app", {}),
    # define_word
    ("define_word", "what's the meaning behind ephemeral", {"word": "ephemeral"}),
    ("define_word", "check the dictionary for serendipity", {"word": "serendipity"}),
    ("define_word", "what does the word candid mean", {"word": "candid"}),
    ("define_word", "define a word", {}),
    # take_note / list_notes / delete_note
    ("take_note", "jot a quick note buy oat milk", {"text": "buy oat milk"}),
    ("take_note", "log a note saying update resume links", {"text": "update resume links"}),
    ("take_note", "take a note", {}),
    ("list_notes", "show me all my saved quick notes", {}),
    ("delete_note", "discard my newest note", {"query": "last"}),
    ("delete_note", "wipe every saved note i have", {"query": "all"}),
    ("delete_note", "trash the note about groceries", {"query": "groceries"}),
    # find_files / open_folder
    ("find_files", "hunt for my tax return pdf on this laptop", {"query": "tax return pdf"}),
    ("find_files", "find the backups folder on my pc", {"query": "backups folder"}),
    ("find_files", "find a file", {}),
    ("open_folder", "take me to the downloads directory", {"folder": "downloads"}),
    ("open_folder", "pop open my screenshots folder", {"folder": "screenshots"}),
    # clipboard intents
    ("read_clipboard", "peek at my clipboard text", {}),
    ("copy_text", "place hello retro world on my clipboard", {"text": "hello retro world"}),
    ("copy_text", "copy to clipboard", {}),
    ("clear_clipboard", "flush my clipboard clean", {}),
    ("clipboard_action", "convert my clipboard into a quick note", {"action": "save_note"}),
    ("clipboard_action", "correct spelling and grammar in my clipboard", {"action": "fix grammar"}),
    ("clipboard_action", "translate my clipboard into german", {"action": "translate my clipboard into german"}),
    ("clipboard_action", "make bullet points out of my clipboard", {"action": "bullet points"}),
    ("clipboard_action", "shorten what's on my clipboard", {"action": "summarize"}),
])
def test_extract_slots_for_paraphrases(intent_name, text, expected):
    assert extract_slots(intent_name, text, now=NOW) == expected


def test_build_intent_produces_executable_math_and_preserves_confidence():
    intent = build_intent("calculate", "what do you get if you multiply seven by eight", confidence=0.91, now=NOW)
    assert intent is not None
    assert intent.name == "calculate" and intent.confidence == 0.91
    assert calculate(intent.slots).message == "The answer is 56."
