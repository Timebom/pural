import subprocess
import sys
import threading
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from assistant.config import (
    NotesSettings,
    NotificationsSettings,
    RemindersSettings,
    Settings,
    ToolsSettings,
)
from assistant.controller import AssistantController
from assistant.core.rules import build_default_engine
from assistant.notifier import notification_title_for, send_notification
from assistant.server import create_app
from assistant.tools.calendar import CalendarView
from assistant.tools.notes import NotesStore
from assistant.tools.reminders import ReminderService


def test_notification_titles_and_cross_platform_send(monkeypatch):
    assert notification_title_for("Your 5 minute timer is up!") == "Pural · Timer"
    assert notification_title_for("Alarm. It's 7 AM.") == "Pural · Alarm"
    assert notification_title_for("Reminder: call mom.") == "Pural · Reminder"
    assert notification_title_for("Hello") == "Pural"

    seen: list[tuple[list[str], dict | None]] = []

    def fake_run(cmd, *, env=None, **_kw):
        seen.append((list(cmd), env))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("assistant.notifier.subprocess.run", fake_run)

    # Linux with PyInstaller LD_LIBRARY_PATH cleanup
    monkeypatch.setattr("assistant.notifier.platform.system", lambda: "Linux")
    monkeypatch.setattr("assistant.notifier.shutil.which", lambda name: "/usr/bin/notify-send" if name == "notify-send" else None)
    monkeypatch.setattr(sys, "_MEIPASS", "/opt/pural/_internal", raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/pural/_internal")
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
    assert send_notification("Pural · Timer", "Time is up!") is True
    assert seen[-1][0][0] == "notify-send"
    assert seen[-1][1] is not None and "LD_LIBRARY_PATH" not in seen[-1][1]

    # macOS uses osascript argv passing
    monkeypatch.setattr("assistant.notifier.platform.system", lambda: "Darwin")
    assert send_notification("Pural · Alarm", "Wake up") is True
    assert seen[-1][0][0] == "osascript"
    assert seen[-1][0][-2:] == ["Pural · Alarm", "Wake up"]

    # Windows uses hidden PowerShell with env vars
    monkeypatch.setattr("assistant.notifier.platform.system", lambda: "Windows")
    assert send_notification("Pural · Reminder", "Drink water") is True
    assert seen[-1][0][0] == "powershell"
    assert seen[-1][1]["PURAL_NOTIF_TITLE"] == "Pural · Reminder"
    assert seen[-1][1]["PURAL_NOTIF_BODY"] == "Drink water"


def test_controller_fires_desktop_notification_even_when_muted(tmp_path):
    fired = threading.Event()
    captured: list[tuple[str, str]] = []

    def fake_notifier(title: str, body: str) -> bool:
        captured.append((title, body))
        fired.set()
        return True

    cfg = Settings(
        notifications=NotificationsSettings(enabled=True),
        tools=ToolsSettings(
            reminders=RemindersSettings(path=tmp_path / "r.json"),
            notes=NotesSettings(path=tmp_path / "notes"),
        ),
    )
    ctrl = AssistantController(cfg, speaker=None, notifier=fake_notifier)
    try:
        assert ctrl.muted is True
        ctrl._speak_announcement("Your 2 minute timer is up!")
        assert fired.wait(timeout=2.0)
        assert captured == [("Pural · Timer", "Your 2 minute timer is up!")]
    finally:
        ctrl.close()

    # Disabled notifications do not fire
    captured.clear()
    cfg_off = Settings(
        notifications=NotificationsSettings(enabled=False),
        tools=ToolsSettings(
            reminders=RemindersSettings(path=tmp_path / "r2.json"),
            notes=NotesSettings(path=tmp_path / "notes2"),
        ),
    )
    ctrl_off = AssistantController(cfg_off, speaker=None, notifier=fake_notifier)
    try:
        ctrl_off._speak_announcement("Reminder: stretch.")
        assert captured == []
    finally:
        ctrl_off.close()


def test_notes_store_markdown_crud_and_rules(tmp_path):
    store = NotesStore(tmp_path / "notes")

    # Empty follow-up
    empty = store.take_note({})
    assert not empty.ok and empty.follow_up is not None

    # Save two notes -> writes real .md files + returns card payload
    r1 = store.take_note({"text": "buy oat milk and coffee"})
    assert r1.ok and r1.data["card"]["kind"] == "notes"
    assert len(list((tmp_path / "notes").glob("*.md"))) == 1

    r2 = store.take_note({"text": "prepare v1.6 release demo"})
    assert r2.ok and len(list((tmp_path / "notes").glob("*.md"))) == 2

    listed = store.list_notes({})
    assert listed.ok and listed.data["count"] == 2
    assert listed.data["card"]["kind"] == "notes"
    assert len(listed.data["card"]["notes"]) == 2

    # Fuzzy delete by query
    d1 = store.delete_note({"query": "oat milk"})
    assert d1.ok and store.list_notes({}).data["count"] == 1

    # Delete by ID
    remaining_id = store.list_notes({}).data["card"]["notes"][0]["id"]
    d2 = store.delete_by_id(remaining_id)
    assert d2.ok and store.list_notes({}).data["count"] == 0

    # Rule routing checks
    engine = build_default_engine()
    assert engine.parse("take a note: buy bread").name == "take_note"
    assert engine.parse("take a note: buy bread").slots["text"] == "buy bread"
    assert engine.parse("note down call the dentist").name == "take_note"
    assert engine.parse("show my notes").name == "list_notes"
    assert engine.parse("delete my last note").name == "delete_note"
    assert engine.parse("open notes").name == "open_app"  # does not steal app launcher


def test_calendar_and_reminders_emit_retro_cards(tmp_path):
    # Calendar card
    cal_file = tmp_path / "work.ics"
    cal_file.write_text(
        "BEGIN:VCALENDAR\n"
        "BEGIN:VEVENT\n"
        "DTSTART:20261227T100000\n"
        "DTEND:20261227T110000\n"
        "SUMMARY:Design Sync\n"
        "LOCATION:Room 4\n"
        "END:VEVENT\n"
        "END:VCALENDAR\n",
        encoding="utf-8",
    )
    cal = CalendarView(cal_file, now=lambda: datetime(2026, 12, 27, 8, 0))
    res = cal.get_calendar({"when": "today"})
    assert res.ok
    card = res.data["card"]
    assert card["kind"] == "calendar" and card["mode"] == "day"
    assert card["events"][0]["title"] == "Design Sync"
    assert card["events"][0]["location"] == "Room 4"

    # Reminders & Alarms cards + delete_by_id
    svc = ReminderService(tmp_path / "rem.json", on_fire=lambda _m: None)
    future_label = (datetime.now() + timedelta(hours=2)).strftime("%I:%M %p")
    rem_res = svc.set_reminder({"task": "stretch", "when": future_label})
    assert rem_res.ok and rem_res.data["card"]["kind"] == "reminders"
    assert rem_res.data["card"]["mode"] == "reminders"
    rem_id = rem_res.data["id"]

    list_res = svc.list_reminders({})
    assert list_res.data["card"]["items"][0]["id"] == rem_id
    assert svc.delete_by_id(rem_id).ok
    assert svc.list_reminders({}).data["count"] == 0

    alarm_res = svc.set_alarm({"when": "7 am every weekday"})
    assert alarm_res.ok and alarm_res.data["card"]["kind"] == "reminders"
    assert alarm_res.data["card"]["mode"] == "alarms"
    assert alarm_res.data["card"]["items"][0]["repeat"] == "every weekday"
    assert svc.delete_by_id(alarm_res.data["id"]).ok


def test_server_card_delete_and_notification_endpoints(tmp_path, monkeypatch):
    monkeypatch.setattr("assistant.notifier.send_notification", lambda title, body: True)

    cfg = Settings(
        tools=ToolsSettings(
            reminders=RemindersSettings(path=tmp_path / "rem.json"),
            notes=NotesSettings(path=tmp_path / "notes"),
        )
    )
    app = create_app(
        cfg,
        config_path=tmp_path / "config.yaml",
        controller_factory=lambda c: AssistantController(c, speaker=None),
        enable_default_voice=False,
    )

    with TestClient(app) as client:
        # Save a note via chat, then delete quietly via /api/notes/delete
        chat_note = client.post("/api/chat", json={"text": "take a note: ship v1.6", "speak": False}).json()
        assert chat_note["card"]["kind"] == "notes"
        note_id = chat_note["card"]["notes"][0]["id"]
        del_note = client.post("/api/notes/delete", json={"id": note_id}).json()
        assert del_note["ok"] is True

        # Save a reminder via chat, then delete quietly via /api/reminders/delete
        chat_rem = client.post(
            "/api/chat", json={"text": "remind me to drink water in 10 minutes", "speak": False}
        ).json()
        assert chat_rem["card"]["kind"] == "reminders"
        rem_id = chat_rem["card"]["items"][0]["id"]
        del_rem = client.post("/api/reminders/delete", json={"id": rem_id}).json()
        assert del_rem["ok"] is True

        # Test notification endpoint
        notif = client.post("/api/notifications/test")
        assert notif.status_code == 200 and notif.json() == {"sent": True}
