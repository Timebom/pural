"""Tests for the cross-platform native OS Clipboard Assistant."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from assistant.config import Settings
from assistant.controller import AssistantController, _make_clipboard_transform
from assistant.core.rules import build_default_engine
from assistant.diagnostics import Probes, run_diagnostics
from assistant.llm.base import LLMResponse
from assistant.runtime import build_runtime
from assistant.server import create_app
from assistant.tools import clipboard as clip_mod
from assistant.tools.clipboard import (
    ClipboardTool,
    LinuxCommandClipboard,
    MacOSClipboard,
    get_backend,
)
from assistant.tools.notes import NotesStore


class _MemoryClipboard:
    name = "Memory Test Clipboard"

    def __init__(self, initial: str = "") -> None:
        self.value = initial

    def read(self) -> str:
        return self.value

    def write(self, text: str) -> None:
        self.value = text

    def clear(self) -> None:
        self.value = ""


def test_get_backend_detects_platform_tools(monkeypatch):
    # macOS with pbcopy/pbpaste
    monkeypatch.setattr(clip_mod.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(clip_mod.shutil, "which", lambda cmd: f"/usr/bin/{cmd}" if cmd in ("pbpaste", "pbcopy") else None)
    be = get_backend()
    assert isinstance(be, MacOSClipboard)

    # Linux Wayland prefers wl-clipboard
    monkeypatch.setattr(clip_mod.platform, "system", lambda: "Linux")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(
        clip_mod.shutil,
        "which",
        lambda cmd: f"/usr/bin/{cmd}" if cmd in ("wl-paste", "wl-copy", "xclip") else None,
    )
    be = get_backend()
    assert isinstance(be, LinuxCommandClipboard)
    assert "Wayland" in be.name

    # Linux X11 uses xclip when Wayland is absent
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    be = get_backend()
    assert isinstance(be, LinuxCommandClipboard)
    assert "xclip" in be.name

    # Linux X11 falls back to xsel
    monkeypatch.setattr(clip_mod.shutil, "which", lambda cmd: "/usr/bin/xsel" if cmd == "xsel" else None)
    be = get_backend()
    assert isinstance(be, LinuxCommandClipboard)
    assert "xsel" in be.name

    # Linux headless (no display session) returns None cleanly
    monkeypatch.delenv("DISPLAY", raising=False)
    assert get_backend() is None


def test_linux_clipboard_cleans_pyinstaller_env_and_handles_empty(monkeypatch):
    run_mock = MagicMock(return_value=SimpleNamespace(returncode=1, stdout="", stderr="Nothing is copied"))
    monkeypatch.setattr(clip_mod.subprocess, "run", run_mock)
    monkeypatch.setattr(clip_mod.sys, "_MEIPASS", "/tmp/_MEI999", raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/_MEI999/lib")
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)

    backend = LinuxCommandClipboard(
        name="Linux Wayland (wl-clipboard)",
        read_cmd=("wl-paste", "--no-newline"),
        write_cmd=("wl-copy",),
        clear_cmd=("wl-copy", "--clear"),
    )

    assert backend.read() == ""
    assert "LD_LIBRARY_PATH" not in run_mock.call_args.kwargs["env"]

    run_mock.reset_mock()
    run_mock.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
    backend.write("hello pural")
    assert run_mock.call_args.kwargs["input"] == "hello pural"
    assert run_mock.call_args.kwargs["stdout"] == clip_mod.subprocess.DEVNULL
    assert run_mock.call_args.kwargs["stderr"] == clip_mod.subprocess.DEVNULL

    run_mock.reset_mock()
    backend.clear()
    assert run_mock.call_args.args[0] == ["wl-copy", "--clear"]


def test_clipboard_tool_read_copy_clear_and_classification():
    mem = _MemoryClipboard("https://example.com/docs")
    tool = ClipboardTool(mem)

    r_url = tool.read_clipboard({})
    assert r_url.ok
    assert "example.com" in r_url.message
    assert r_url.data["card"]["kind"] == "clipboard"
    assert r_url.data["card"]["content_kind"] == "url"

    # Code detection
    mem.value = "def greet(name):\n    return f'hi {name}'"
    r_code = tool.read_clipboard({})
    assert r_code.ok
    assert r_code.data["card"]["content_kind"] == "code"

    # Empty follow-up on copy_text
    r_ask = tool.copy_text({})
    assert not r_ask.ok
    assert r_ask.follow_up is not None
    assert r_ask.follow_up.intent == "copy_text"

    # Copy text
    r_copy = tool.copy_text({"text": "Pural retro 1984"})
    assert r_copy.ok
    assert mem.value == "Pural retro 1984"
    assert r_copy.data["card"]["mode"] == "copied"

    # Clear clipboard
    r_clear = tool.clear_clipboard({})
    assert r_clear.ok
    assert mem.value == ""
    assert r_clear.data["card"]["mode"] == "cleared"
    assert r_clear.data["card"]["content_kind"] == "empty"

    # Unavailable backend fails gracefully without raising
    unavail = ClipboardTool(None)
    assert not unavail.read_clipboard({}).ok
    assert not unavail.copy_text({"text": "abc"}).ok
    assert not unavail.clear_clipboard({}).ok


def test_clipboard_actions_save_note_offline_and_llm_transform(tmp_path: Path):
    notes = NotesStore(tmp_path / "notes")
    mem = _MemoryClipboard("Remember to update the v1.6 release checklist before Friday.")

    # Save to note works 100% offline (no LLM needed)
    offline_tool = ClipboardTool(mem, notes=notes, llm_transform=None)
    saved = offline_tool.clipboard_action({"action": "save"})
    assert saved.ok
    assert saved.data["card"]["kind"] == "notes"
    assert len(list((tmp_path / "notes").glob("*.md"))) == 1

    # Summarize without LLM returns helpful hint + still attaches clipboard card
    no_llm = offline_tool.clipboard_action({"action": "summarize"})
    assert not no_llm.ok
    assert "local AI" in no_llm.message
    assert no_llm.data["card"]["kind"] == "clipboard"

    # With local LLM transform
    calls: list[tuple[str, str]] = []

    def fake_llm(instruction: str, clip_text: str) -> str:
        calls.append((instruction, clip_text))
        return "Update the v1.6 release checklist before Friday."

    ai_tool = ClipboardTool(mem, notes=notes, llm_transform=fake_llm)
    summary = ai_tool.clipboard_action({"action": "summarize"})
    assert summary.ok
    assert summary.message == "Update the v1.6 release checklist before Friday."
    card = summary.data["card"]
    assert card["kind"] == "clipboard"
    assert card["mode"] == "transform"
    assert card["action_label"] == "SUMMARY"
    assert card["result"] == "Update the v1.6 release checklist before Friday."
    assert calls and "Summarize" in calls[0][0]

    # Verify _make_clipboard_transform extracts .text from LLMResponse
    class _FakeLLMBackend:
        def chat(self, messages):
            return LLMResponse(text="  Cleaned summary from LLMResponse.  ")

    transform = _make_clipboard_transform(_FakeLLMBackend())
    wrapped_tool = ClipboardTool(
        _MemoryClipboard("some messy text"),
        notes=notes,
        llm_transform=transform,
    )
    fixed = wrapped_tool.clipboard_action({"action": "fix grammar"})
    assert fixed.ok
    assert fixed.message == "Cleaned summary from LLMResponse."
    assert fixed.data["card"]["action_label"] == "PROOFREAD"

    # Empty clipboard fails cleanly
    mem.value = "   "
    empty_act = ai_tool.clipboard_action({"action": "explain"})
    assert not empty_act.ok
    assert "empty" in empty_act.message.lower()


def test_rules_route_clipboard_without_collisions():
    rules = build_default_engine()

    assert rules.parse("what's on my clipboard").name == "read_clipboard"
    assert rules.parse("read my clipboard").name == "read_clipboard"
    assert rules.parse("what did I just copy").name == "read_clipboard"

    c1 = rules.parse("copy hello world to my clipboard")
    assert c1 is not None and c1.name == "copy_text" and c1.slots["text"] == "hello world"

    c2 = rules.parse("copy this: retro 80s theme")
    assert c2 is not None and c2.name == "copy_text" and c2.slots["text"] == "retro 80s theme"

    assert rules.parse("clear my clipboard").name == "clear_clipboard"

    a1 = rules.parse("summarize my clipboard")
    assert a1 is not None and a1.name == "clipboard_action" and "summarize" in a1.slots["action"]

    a2 = rules.parse("save my clipboard as a note")
    assert a2 is not None and a2.name == "clipboard_action" and "save" in a2.slots["action"]

    a3 = rules.parse("translate my clipboard to spanish")
    assert a3 is not None and a3.name == "clipboard_action" and "spanish" in a3.slots["action"]

    a4 = rules.parse("turn my clipboard into bullet points")
    assert a4 is not None and a4.name == "clipboard_action" and "bullet" in a4.slots["action"]

    # Non-clipboard commands must remain intact
    assert rules.parse("take a note buy milk").name == "take_note"
    assert rules.parse("open firefox").name == "open_app"


def test_server_clipboard_endpoints_and_diagnostics(tmp_path: Path):
    mem = _MemoryClipboard("Initial copied text")
    cfg = Settings()
    cfg.llm.enabled = False
    cfg.intent_cnn.enabled = False
    cfg.tools.reminders.path = tmp_path / "reminders.json"
    cfg.tools.calendar.path = tmp_path / "cal.ics"
    cfg.tools.notes.path = tmp_path / "notes"

    def controller_factory(settings: Settings) -> AssistantController:
        def runtime_factory(notify, s):
            rt = build_runtime(notify, s.tools)
            rt.clipboard = ClipboardTool(mem, notes=rt.notes)
            rt.dispatcher.register("read_clipboard", rt.clipboard.read_clipboard)
            rt.dispatcher.register("copy_text", rt.clipboard.copy_text)
            rt.dispatcher.register("clear_clipboard", rt.clipboard.clear_clipboard)
            rt.dispatcher.register("clipboard_action", rt.clipboard.clipboard_action)
            return rt

        return AssistantController(settings, runtime_factory=runtime_factory)

    probes_ok = Probes(
        volume_backend=object,
        music_backend=object,
        power_backend=object,
        clipboard_backend=lambda: mem,
        llm_check=lambda c: (None, c.model),
        audio_devices=lambda: [],
        has_module=lambda name: True,
        battery_present=lambda: True,
    )
    app = create_app(
        cfg,
        config_path=tmp_path / "config.yaml",
        controller_factory=controller_factory,
        enable_default_voice=False,
        diagnostic_probes=probes_ok,
    )

    with TestClient(app) as client:
        snap = client.get("/api/clipboard")
        assert snap.status_code == 200
        body = snap.json()
        assert body["available"] is True
        assert body["card"]["text"] == "Initial copied text"

        copied = client.post("/api/clipboard", json={"action": "copy", "text": "Updated clip"})
        assert copied.status_code == 200
        assert copied.json()["ok"] is True
        assert mem.value == "Updated clip"

        saved = client.post("/api/clipboard", json={"action": "save_note", "text": "Updated clip"})
        assert saved.status_code == 200
        assert saved.json()["ok"] is True
        assert saved.json()["card"]["kind"] == "notes"

        cleared = client.post("/api/clipboard", json={"action": "clear"})
        assert cleared.status_code == 200
        assert cleared.json()["ok"] is True
        assert mem.value == ""

        invalid = client.post("/api/clipboard", json={"action": "explode"})
        assert invalid.status_code == 422

        status = client.get("/api/status")
        assert status.status_code == 200
        clip_checks = [c for c in status.json()["checks"] if c["name"] == "Clipboard"]
        assert len(clip_checks) == 1
        assert clip_checks[0]["status"] == "ok"
        assert clip_checks[0]["detail"] == "Memory Test Clipboard"

    # Diagnostics warns cleanly when no clipboard backend is installed
    probes_missing = Probes(
        volume_backend=object,
        music_backend=object,
        power_backend=object,
        clipboard_backend=lambda: None,
        llm_check=lambda c: (None, c.model),
        audio_devices=lambda: [],
        has_module=lambda name: True,
        battery_present=lambda: True,
    )
    checks = run_diagnostics(cfg, probes=probes_missing)
    warn_checks = [c for c in checks if c.name == "Clipboard"]
    assert len(warn_checks) == 1
    assert warn_checks[0].status == "warn"
