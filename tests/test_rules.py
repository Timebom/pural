import pytest

CASES = [
    # (utterance, intent, slots)
    ("What time is it?", "get_time", {}),
    ("What's the date today?", "get_date", {}),
    ("Set a timer for five minutes", "set_timer", {"duration": "five minutes"}),
    ("Set a 10 minute timer", "set_timer", {"duration": "10 minute"}),
    ("Set a timer", "set_timer", {}),
    ("Set timer.", "set_timer", {}),
    ("Set the volume to 40", "set_volume", {"level": "40"}),
    ("Set the volume", "set_volume", {}),
    ("Turn it up", "volume_up", {}),
    ("Make it quieter", "volume_down", {}),
    ("What's 12 times 3?", "calculate", {"expression": "12 times 3"}),
    ("What's 2+2", "calculate", {"expression": "2+2"}),
    ("Tell me a joke", "tell_joke", {}),
    # weather
    ("What's the weather in Mumbai", "get_weather", {"location": "mumbai"}),
    ("weather tomorrow", "get_weather", {"day": "tomorrow"}),
    ("what's the weather like today", "get_weather", {}),
    ("tomorrow's weather", "get_weather", {"day": "tomorrow"}),
    ("weather forecast for Paris tomorrow", "get_weather", {"location": "paris tomorrow"}),
    # web search
    ("search for python asyncio", "web_search", {"query": "python asyncio"}),
    ("Search the web for best pizza", "web_search", {"query": "best pizza"}),
    ("look up the tallest mountain", "web_search", {"query": "the tallest mountain"}),
    ("google cats", "web_search", {"query": "cats"}),
    ("search", "web_search", {}),
    ("search for weather in paris", "web_search", {"query": "weather in paris"}),
    # reminders
    ("remind me to call mom tomorrow at nine", "set_reminder", {"text": "call mom tomorrow at nine"}),
    ("remind me in 5 minutes", "set_reminder", {"text": "in 5 minutes"}),
    ("remind me", "set_reminder", {}),
    ("set a reminder to buy milk at 6 pm", "set_reminder", {"text": "buy milk at 6 pm"}),
    ("set a reminder", "set_reminder", {}),
    ("what are my reminders", "list_reminders", {}),
    ("do I have any reminders", "list_reminders", {}),
    ("cancel my reminder about the dentist", "delete_reminder", {"task": "the dentist"}),
    ("delete the dentist reminder", "delete_reminder", {"task": "dentist"}),
    ("clear all my reminders", "delete_reminder", {"task": "all"}),
    ("delete my reminders", "delete_reminder", {"task": "my"}),
    # rule ORDER: a command that merely contains another command's words
    ("remind me to search for flights at 9 pm", "set_reminder",
     {"text": "search for flights at 9 pm"}),
    ("remind me to look up the recipe tomorrow at nine", "set_reminder",
     {"text": "look up the recipe tomorrow at nine"}),
    # alarms
    ("set an alarm for 7 am", "set_alarm", {"when": "7 am"}),
    ("set an alarm for tomorrow at 6:30", "set_alarm", {"when": "tomorrow at 6:30"}),
    ("set alarm at seven thirty", "set_alarm", {"when": "seven thirty"}),
    ("set an alarm", "set_alarm", {}),
    ("alarm for 7 am", "set_alarm", {"when": "7 am"}),
    ("wake me up at 6 am", "set_alarm", {"when": "at 6 am"}),
    ("wake me up in five minutes", "set_alarm", {"when": "in five minutes"}),
    ("wake me up", "set_alarm", {}),
    ("what alarms do I have", "list_alarms", {}),
    ("cancel my alarm", "cancel_alarm", {}),
    ("cancel the 7 am alarm", "cancel_alarm", {"which": "7 am"}),
    ("cancel the alarm for 7 am", "cancel_alarm", {"which": "7 am"}),
    ("delete all my alarms", "cancel_alarm", {"which": "all"}),
    # rule order: alarm words inside other commands
    ("remind me to set an alarm for 7 am", "set_reminder", {"text": "set an alarm for 7 am"}),
    ("search for alarm clock reviews", "web_search", {"query": "alarm clock reviews"}),
    # system status
    ("how's my battery", "system_status", {"what": "battery"}),
    ("what's the battery level", "system_status", {"what": "battery"}),
    ("what's my cpu usage", "system_status", {"what": "cpu"}),
    ("how much disk space do I have", "system_status", {"what": "disk"}),
    ("how much memory is free", "system_status", {"what": "memory"}),
    ("what is my memory usage", "system_status", {"what": "memory"}),
    ("system status", "system_status", {}),
    ("how is my computer doing", "system_status", {}),
    # alarms with a repeat
    ("set an alarm for 7 am every weekday", "set_alarm", {"when": "7 am every weekday"}),
    ("set a daily alarm for 7 am", "set_alarm", {"repeat": "daily", "when": "7 am"}),
    ("set a daily alarm", "set_alarm", {"repeat": "daily"}),
    ("wake me up at 6 on weekdays", "set_alarm", {"when": "at 6 on weekdays"}),
    # status: more anchored forms
    ("how much battery do I have left", "system_status", {"what": "battery"}),
    ("check my laptop battery", "system_status", {"what": "battery"}),
    ("how much memory does this computer have", "system_status", {"what": "memory"}),
    ("what's the battery level on my laptop", "system_status", {"what": "battery"}),
    ("how much free storage do I have", "system_status", {"what": "storage"}),
    # power
    ("shut down", "shutdown", {}),
    ("Shut down the computer.", "shutdown", {}),
    ("shutdown", "shutdown", {}),
    ("power off my laptop", "shutdown", {}),
    ("turn off the computer", "shutdown", {}),
    ("turn the computer off", "shutdown", {}),
    ("can you shut down", "shutdown", {}),
    ("please shut down my mac", "shutdown", {}),
    ("suspend", "suspend", {}),
    ("hibernate my laptop", "suspend", {}),
    ("put the computer to sleep", "suspend", {}),
    ("could you put my laptop to sleep", "suspend", {}),
    # a command that merely contains other commands' words
    ("remind me to shut down the computer at 9 pm", "set_reminder",
     {"text": "shut down the computer at 9 pm"}),
    ("search for how to shut down a mac", "web_search", {"query": "how to shut down a mac"}),
    # music control
    ("play music", "play_music", {}),
    ("resume the music", "play_music", {}),
    ("unpause", "play_music", {}),
    ("play", "play_music", {}),
    ("pause", "pause_music", {}),
    ("pause the music", "pause_music", {}),
    ("stop the music", "pause_music", {}),
    ("stop playing", "pause_music", {}),
    ("turn off the music", "pause_music", {}),
    ("next song", "next_track", {}),
    ("skip", "next_track", {}),
    ("skip this track", "next_track", {}),
    ("can you play the next song", "next_track", {}),
    ("previous song", "previous_track", {}),
    ("last track", "previous_track", {}),
    ("go back a song", "previous_track", {}),
    ("what's playing", "now_playing", {}),
    ("what song is this", "now_playing", {}),
    ("who sings this", "now_playing", {}),
    # rule order: music words inside other commands
    ("remind me to pause the music at 9 pm", "set_reminder",
     {"text": "pause the music at 9 pm"}),
    ("search for next song by coldplay", "web_search", {"query": "next song by coldplay"}),
    # calendar view
    ("what's on my calendar", "get_calendar", {}),
    ("what's on my calendar today", "get_calendar", {"when": "today"}),
    ("what's on my calendar tomorrow", "get_calendar", {"when": "tomorrow"}),
    ("what's on my calendar this week", "get_calendar", {"when": "this week"}),
    ("show my schedule for next week", "get_calendar", {"when": "next week"}),
    ("do I have any meetings on Friday", "get_calendar", {"when": "friday"}),
    ("tomorrow's schedule", "get_calendar", {"when": "tomorrow"}),
    ("what's my next event", "get_calendar", {"when": "next"}),
    ("when is my next meeting", "get_calendar", {"when": "next"}),
    ("check my calendar for December 25", "get_calendar", {"when": "december 25"}),
    # rule order: calendar words inside other commands
    ("remind me to check my calendar tomorrow at 9", "set_reminder",
     {"text": "check my calendar tomorrow at 9"}),
    ("search for calendar apps", "web_search", {"query": "calendar apps"}),
    # timers: list, cancel, and natural set phrasings
    ("how much time is left on my timer", "list_timers", {}),
    ("what timers do I have", "list_timers", {}),
    ("cancel my timer", "cancel_timer", {}),
    ("stop the timer", "cancel_timer", {}),
    ("cancel the 5 minute timer", "cancel_timer", {"which": "5 minute"}),
    ("cancel all my timers", "cancel_timer", {"which": "all"}),
    ("5 minute timer", "set_timer", {"duration": "5 minute"}),
    ("countdown for 10 seconds", "set_timer", {"duration": "10 seconds"}),
    # volume mute & natural phrasings
    ("mute", "mute_volume", {}),
    ("mute the volume", "mute_volume", {}),
    ("unmute", "mute_volume", {"action": "unmute"}),
    ("volume 50", "set_volume", {"level": "50"}),
    ("too loud", "volume_down", {}),
    ("too quiet", "volume_up", {}),
    ("can't hear", "volume_up", {}),
    # hardened natural phrasings
    ("got the time", "get_time", {}),
    ("time please", "get_time", {}),
    ("what day of the week is it", "get_date", {}),
    ("what year is it", "get_date", {}),
    ("15 times 4", "calculate", {"expression": "15 times 4"}),
    ("2 + 2", "calculate", {"expression": "2 + 2"}),
    ("will it rain tomorrow", "get_weather", {"day": "tomorrow"}),
    ("do I need an umbrella", "get_weather", {}),
    ("am I busy tomorrow", "get_calendar", {"when": "tomorrow"}),
    ("don't let me forget to buy milk", "set_reminder", {"text": "buy milk"}),
    ("say something funny", "tell_joke", {}),
    ("got a pun", "tell_joke", {}),
    # open apps (must stay below specific tools like timers/music)
    ("open firefox", "open_app", {"app": "firefox"}),
    ("can you launch vs code", "open_app", {"app": "vs code"}),
    ("start spotify", "open_app", {"app": "spotify"}),
    ("open an app", "open_app", {}),
    ("start a 5 minute timer", "set_timer", {"duration": "5 minute"}),
    ("start the music", "play_music", {}),
    # dictionary (explicit definitions; multi-word "what does shut down mean" stays unmatched)
    ("define love", "define_word", {"word": "love"}),
    ("can you define serendipity", "define_word", {"word": "serendipity"}),
    ("what's the meaning of ephemeral", "define_word", {"word": "ephemeral"}),
    ("definition of empathy", "define_word", {"word": "empathy"}),
    ("what does ephemeral mean", "define_word", {"word": "ephemeral"}),
    ("look up love in the dictionary", "define_word", {"word": "love"}),
    ("define a word", "define_word", {}),
]
NOT_MATCHED = [
    # questions about OTHER things must not get this computer's numbers
    "how much storage does an iPhone have", "how much memory does the human brain have",
    "what is computer memory", "what's my phone battery at", "call ram",
    "what's the battery life of the iphone 17", "what is the population of india in 2020",
    "how to reduce memory usage in python", "how do I check my battery",
    "my memory is terrible",
    # power: only clear, whole-sentence commands count
    "shut down the server", "turn off the lights", "go to sleep",
    "what does shut down mean", "yes shut down", "don't shut down",
    # music: non-playback phrases must stay unmatched
    "play chess", "play Taylor Swift", "skip breakfast",
    "what's playing in theaters", "stop",
    # calendar: general questions / trivia must stay unmatched
    "what is the Gregorian calendar", "historical events on Monday",
    "major events today in history", "what happened on Friday",
    # hardened trivia / how-to guards (previously leaked into tools!)
    "why do people use reminders", "how do reminders work", "what are reminders",
    "how do fire alarms work", "what is a smoke alarm",
    "how does google work", "what is google",
    "what causes bad weather", "how does weather forecasting work",
    "what is a knock knock joke", "explain that joke",
    "how do timers work",
]


@pytest.mark.parametrize("text, name, slots", CASES)
def test_rule_table(rules, text, name, slots):
    intent = rules.parse(text)
    assert intent is not None, f"no rule matched {text!r}"
    assert (intent.name, intent.slots) == (name, slots)


@pytest.mark.parametrize("text", ["Sing me a song", "", "   ", "banana", "five minutes", "forty"])
def test_unmatched_text_returns_none(rules, text):
    assert rules.parse(text) is None


@pytest.mark.parametrize("text", NOT_MATCHED)
def test_looks_similar_but_is_not_a_command(rules, text):
    assert rules.parse(text) is None


def test_no_rule_can_fill_the_confirmation_slot(rules):
    for rule in rules._rules:                          # deliberately peeks inside
        assert "confirm" not in rule.pattern.groupindex, rule.name
