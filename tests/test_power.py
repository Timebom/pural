import platform
import shutil
import subprocess

import pytest
from fakes import FakeBackend

from assistant.core.chain import ChainEngine
from assistant.core.conversation import Conversation
from assistant.core.dispatcher import Dispatcher
from assistant.core.llm_engine import LLMEngine
from assistant.core.rules import build_default_engine
from assistant.interfaces import FollowUp
from assistant.tools.power import (
    LinuxPower,
    MacPower,
    PowerControl,
    PowerError,
    WindowsPower,
    _run_first_working,
    get_backend,
    is_yes,
)


class FakePowerBackend:
    def __init__(self, fail_with: Exception | None = None) -> None:
        self.calls: list[str] = []
        self._fail_with = fail_with

    def shutdown(self) -> None:
        self.calls.append("shutdown")
        if self._fail_with is not None:
            raise self._fail_with

    def suspend(self) -> None:
        self.calls.append("suspend")
        if self._fail_with is not None:
            raise self._fail_with


@pytest.mark.parametrize("phrase", [
    "yes",
    "Yes, please.",
    "yeah",
    "yep",
    "yup",
    "sure",
    "confirm",
    "affirmative",
    "absolutely",
    "do it",
    "go ahead",
    "Please do it.",
    "Go ahead!",
    "yes, go ahead",
])
def test_is_yes_accepts_clear_confirmation(phrase):
    assert is_yes(phrase) is True


@pytest.mark.parametrize("phrase", [
    "no",
    "nope",
    "nah",
    "cancel",
    "wait",
    "stop",
    "maybe",
    "not sure",
    "I guess so",
    "",
    "   ",
    "yes but wait",
    "yes, don't do it",
    "sure, never mind",
    "sure, cancel",
    "do it not",
    "definitely",
])
def test_is_yes_rejects_doubt_and_negation(phrase):
    assert is_yes(phrase) is False


@pytest.mark.parametrize("system_name, expected_cls", [
    ("Linux", LinuxPower),
    ("Darwin", MacPower),
    ("Windows", WindowsPower),
    ("FreeBSD", None),
])
def test_get_backend_picks_os_implementation(monkeypatch, system_name, expected_cls):
    monkeypatch.setattr(platform, "system", lambda: system_name)
    backend = get_backend()
    if expected_cls is None:
        assert backend is None
    else:
        assert isinstance(backend, expected_cls)


def test_run_first_working_skips_missing_and_falls_back(monkeypatch):
    attempted: list[list[str]] = []

    monkeypatch.setattr(shutil, "which", lambda exe: None if exe == "missing" else f"/usr/bin/{exe}")

    def fake_run(cmd, **kwargs):
        attempted.append(cmd)
        if cmd[0] == "broken":
            raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(subprocess, "run", fake_run)

    _run_first_working([["missing", "arg"], ["broken", "arg"], ["good", "arg"], ["unused"]])
    assert attempted == [["broken", "arg"], ["good", "arg"]]


def test_run_first_working_raises_when_nothing_installed(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda exe: None)
    with pytest.raises(PowerError, match="no supported power command found"):
        _run_first_working([["systemctl", "poweroff"], ["loginctl", "poweroff"]])


def test_run_first_working_raises_with_errors_when_all_fail(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda exe: f"/usr/bin/{exe}")

    def fail(cmd, **kwargs):
        raise OSError("permission denied")

    monkeypatch.setattr(subprocess, "run", fail)
    with pytest.raises(PowerError, match="systemctl.*loginctl"):
        _run_first_working([["systemctl", "poweroff"], ["loginctl", "poweroff"]])


@pytest.mark.parametrize("action, label", [
    ("shutdown", "shut down the computer"),
    ("suspend", "put the computer to sleep"),
])
def test_first_call_asks_for_confirmation_without_acting(action, label):
    backend = FakePowerBackend()
    power = PowerControl(backend)
    result = getattr(power, action)({})
    assert not result.ok
    assert result.message == f"Are you sure you want to {label}?"
    assert result.follow_up == FollowUp(action, "confirm")
    assert result.after is None
    assert backend.calls == []


def test_confirmation_includes_pending_warning_only_when_present():
    power_with_warning = PowerControl(FakePowerBackend(), warning=lambda: "2 alarms")
    res = power_with_warning.shutdown({})
    assert res.message == (
        "Are you sure you want to shut down the computer? You have 2 alarms that won't go off."
    )

    power_without_warning = PowerControl(FakePowerBackend(), warning=lambda: "")
    res_empty = power_without_warning.shutdown({})
    assert res_empty.message == "Are you sure you want to shut down the computer?"


@pytest.mark.parametrize("action, confirm, spoken", [
    ("shutdown", "yes", "Shutting down now."),
    ("shutdown", "do it", "Shutting down now."),
    ("suspend", "go ahead", "Going to sleep now."),
])
def test_confirmed_action_defers_execution_to_after_hook(action, confirm, spoken):
    backend = FakePowerBackend()
    power = PowerControl(backend)
    result = getattr(power, action)({"confirm": confirm})
    assert result.ok
    assert result.message == spoken
    assert result.follow_up is None
    assert result.after is not None
    assert backend.calls == []                      # must not execute before TTS finishes

    result.after()
    assert backend.calls == [action]


@pytest.mark.parametrize("action, confirm, declined", [
    ("shutdown", "no", "Okay, I won't shut down."),
    ("shutdown", "yes but wait", "Okay, I won't shut down."),
    ("suspend", "maybe", "Okay, staying awake."),
])
def test_declined_or_unclear_answer_never_acts(action, confirm, declined):
    backend = FakePowerBackend()
    power = PowerControl(backend)
    result = getattr(power, action)({"confirm": confirm})
    assert result.ok
    assert result.message == declined
    assert result.follow_up is None
    assert result.after is None
    assert backend.calls == []


def test_disabled_setting_blocks_power_commands():
    backend = FakePowerBackend()
    power = PowerControl(backend, enabled=False)
    for action in ("shutdown", "suspend"):
        result = getattr(power, action)({})
        assert not result.ok
        assert result.message == "Power commands are turned off in my settings."
        assert result.follow_up is None
        assert result.after is None
    assert backend.calls == []


def test_unsupported_system_reports_cleanly():
    power = PowerControl(backend=None)
    result = power.shutdown({})
    assert not result.ok
    assert result.message == "I can't control power on this system yet."
    assert result.follow_up is None
    assert result.after is None


@pytest.mark.parametrize("action, label", [
    ("shutdown", "shut down the computer"),
    ("suspend", "put the computer to sleep"),
])
def test_dry_run_completes_conversation_without_touching_backend(action, label):
    backend = FakePowerBackend()
    power = PowerControl(backend, dry_run=True)

    ask = getattr(power, action)({})
    assert ask.follow_up == FollowUp(action, "confirm")

    confirm = getattr(power, action)({"confirm": "yes"})
    assert confirm.ok
    assert confirm.message == f"This is a dry run, so I'm not going to {label}."
    assert confirm.after is None
    assert backend.calls == []


def test_dry_run_works_even_without_os_backend():
    power = PowerControl(backend=None, dry_run=True)
    assert power.suspend({}).follow_up == FollowUp("suspend", "confirm")
    res = power.suspend({"confirm": "go ahead"})
    assert res.ok and res.after is None
    assert res.message == "This is a dry run, so I'm not going to put the computer to sleep."


@pytest.mark.parametrize("exc", [
    PowerError("no supported power command found"),
    subprocess.CalledProcessError(1, ["systemctl"]),
    OSError("permission denied"),
])
@pytest.mark.parametrize("action, label", [
    ("shutdown", "shut down the computer"),
    ("suspend", "put the computer to sleep"),
])
def test_execution_failure_notifies_and_never_raises(action, label, exc):
    notes: list[str] = []
    backend = FakePowerBackend(fail_with=exc)
    power = PowerControl(backend, notify=notes.append)

    result = getattr(power, action)({"confirm": "yes"})
    assert result.after is not None
    result.after()                                  # must not raise
    assert notes == [f"Sorry, I couldn't {label}."]


def test_power_confirmation_flow_in_conversation_never_hits_llm():
    backend = FakePowerBackend()
    llm_backend = FakeBackend()
    rules = build_default_engine()
    dispatcher = Dispatcher()
    power = PowerControl(backend, warning=lambda: "1 reminder")
    dispatcher.register("shutdown", power.shutdown)
    dispatcher.register("suspend", power.suspend)
    convo = Conversation(ChainEngine(rules, LLMEngine(llm_backend)), dispatcher, command_engine=rules)

    ask = convo.respond("shut down the computer")
    assert ask.awaiting_answer is True
    assert "1 reminder" in ask.text
    assert ask.after is None

    reply = convo.respond("go ahead")
    assert reply.text == "Shutting down now."
    assert reply.awaiting_answer is False
    assert reply.after is not None
    assert backend.calls == []
    reply.after()
    assert backend.calls == ["shutdown"]
    assert llm_backend.calls == []


def test_power_conversation_can_be_cancelled_or_declined():
    backend = FakePowerBackend()
    dispatcher = Dispatcher()
    power = PowerControl(backend)
    dispatcher.register("suspend", power.suspend)
    convo = Conversation(build_default_engine(), dispatcher)

    assert convo.respond("put the laptop to sleep").awaiting_answer is True
    assert convo.respond("cancel").text == "Okay, never mind."

    assert convo.respond("put the laptop to sleep").awaiting_answer is True
    assert convo.respond("yes but wait").text == "Okay, staying awake."
    assert backend.calls == []
