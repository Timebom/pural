from pathlib import Path

import pytest

from assistant.config import (
    ConfigError,
    RemindersSettings,
    ToolsSettings,
    load_settings,
)
from assistant.core.intents import (
    ALL_TOOL_INTENTS,
    CNN_LABELS,
    RULES_ONLY_INTENTS,
    UNKNOWN_INTENT,
)
from assistant.core.llm_engine import INTENT_SLOTS
from assistant.core.rules import build_default_engine
from assistant.runtime import build_dispatcher


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Point ~ at a temp dir so no real ~/.assistant/config.yaml can leak in."""
    monkeypatch.setenv("HOME", str(tmp_path))
    # pathlib caches home(); clear it so Path.home() sees the new HOME
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

@pytest.fixture(autouse=True)
def empty_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)                      # no stray config.yaml can leak in


def test_defaults():
    cfg = load_settings()
    assert (cfg.vad.command_silence, cfg.vad.answer_silence) == (0.8, 1.2)
    assert cfg.wake.phrase == "hey_jarvis" and cfg.tools.online is True
    assert cfg.tools.power.enabled is True and cfg.tools.power.dry_run is False
    assert cfg.shortcuts.toggle_window == "Control+Shift+Space"


def test_a_yaml_file_overrides_only_what_it_mentions(tmp_path):
    config = tmp_path / ".assistant" / "config.yaml"
    config.parent.mkdir(parents=True)
    config.write_text("vad:\n  answer_silence: 2.0\n")
    cfg = load_settings()
    assert cfg.vad.answer_silence == 2.0 and cfg.vad.command_silence == 0.8


def test_an_empty_file_means_defaults(tmp_path):
    config = tmp_path / ".assistant" / "config.yaml"
    config.parent.mkdir(parents=True)
    config.write_text("")
    assert load_settings().wake.phrase == "hey_jarvis"


@pytest.mark.parametrize("content", [
    "wake:\n  treshold: 0.6\n",                      # typo in a key
    "wake:\n  threshold: 7\n",                       # out of range
    "vad: [\n",                                      # not valid YAML
])
def test_bad_settings_are_a_readable_error(tmp_path, content):
    config = tmp_path / ".assistant" / "config.yaml"
    config.parent.mkdir(parents=True)
    config.write_text(content)
    with pytest.raises(ConfigError):
        load_settings()


def test_lmstudio_yaml_applies_backend_defaults(tmp_path):
    config = tmp_path / ".assistant" / "config.yaml"
    config.parent.mkdir(parents=True)
    config.write_text("llm:\n  enabled: true\n  backend: lmstudio\n")
    cfg = load_settings()
    assert (cfg.llm.enabled, cfg.llm.backend, cfg.llm.host, cfg.llm.model) == (
        True, "lmstudio", "http://localhost:1234", ""
    )


def test_a_missing_explicit_file_is_an_error(tmp_path):
    with pytest.raises(ConfigError):
        load_settings(tmp_path / "nope.yaml")


@pytest.fixture
def registered(tmp_path):
    cfg = ToolsSettings(reminders=RemindersSettings(path=tmp_path / "reminders.json"))
    return set(build_dispatcher(lambda message: None, cfg)._tools)   # deliberately peeks inside


def test_every_rule_has_a_tool(registered):
    names = {rule.name for rule in build_default_engine()._rules}    # deliberately peeks inside
    assert names <= registered, f"rules with no registered tool: {names - registered}"


def test_every_router_intent_has_a_tool(registered):
    assert (set(INTENT_SLOTS) | {"chat_reply"}) <= registered


def test_frozen_intent_taxonomy_matches_registered_tools_and_excludes_power(registered):
    assert ALL_TOOL_INTENTS == (registered - {"chat_reply"})
    assert set(RULES_ONLY_INTENTS).isdisjoint(CNN_LABELS)
    assert CNN_LABELS[-1] == UNKNOWN_INTENT
    assert len(CNN_LABELS) == len(set(CNN_LABELS))


def test_offline_mode_still_registers_the_online_intents(tmp_path):
    cfg = ToolsSettings(online=False, reminders=RemindersSettings(path=tmp_path / "r.json"))
    dispatcher = build_dispatcher(lambda message: None, cfg)
    assert {"get_weather", "web_search", "define_word"} <= set(dispatcher._tools)
