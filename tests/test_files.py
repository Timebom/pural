"""Tests for the offline Spotlight-style File & Folder Finder."""

from pathlib import Path
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from assistant.config import Settings
from assistant.controller import AssistantController
from assistant.core.rules import build_default_engine
from assistant.diagnostics import Probes
from assistant.runtime import build_runtime
from assistant.server import create_app
from assistant.tools import files as files_mod
from assistant.tools.files import FileFinder, is_path_allowed, open_path_in_os


def _build_fixture_tree(tmp_path: Path) -> Path:
    docs = tmp_path / "Documents"
    downloads = tmp_path / "Downloads"
    pics = tmp_path / "Pictures"
    screenshots = pics / "Screenshots"
    nested = docs / "2026" / "taxes" / "deep" / "too_deep"
    hidden = docs / ".secret"
    node_mods = docs / "project" / "node_modules"

    for d in (docs, downloads, pics, screenshots, nested, hidden, node_mods):
        d.mkdir(parents=True, exist_ok=True)

    (docs / "resume.pdf").write_bytes(b"%PDF-1.4" * 200)
    (docs / "resume_old.docx").write_text("old resume", encoding="utf-8")
    (docs / "budget_2026.xlsx").write_text("budget", encoding="utf-8")
    (downloads / "invoice_march.pdf").write_bytes(b"%PDF-1.4" * 50)
    (screenshots / "screenshot_pural.png").write_bytes(b"\x89PNG" * 100)
    (nested / "buried_report.pdf").write_bytes(b"%PDF")
    (hidden / "resume_hidden.pdf").write_bytes(b"%PDF")
    (node_mods / "resume_pkg.pdf").write_bytes(b"%PDF")
    return tmp_path


def test_search_matches_exact_extension_and_fuzzy(tmp_path: Path):
    root = _build_fixture_tree(tmp_path)
    finder = FileFinder(
        roots=[root / "Documents", root / "Downloads", root / "Pictures"],
        max_depth=3,
    )

    # Exact + extension hint ("resume pdf") prioritizes resume.pdf and filters out .docx
    pdf_matches = finder.search("resume pdf")
    assert [m.name for m in pdf_matches] == ["resume.pdf"]
    assert pdf_matches[0].ext == ".pdf"

    # Explicit dotted filename query
    dotted = finder.search("budget_2026.xlsx")
    assert [m.name for m in dotted] == ["budget_2026.xlsx"]

    # Fuzzy typo tolerance ("invoce pdf" -> invoice_march.pdf)
    fuzzy = finder.search("invoce pdf")
    assert [m.name for m in fuzzy] == ["invoice_march.pdf"]

    # Extension-only query ("find pdf files")
    all_pdfs = finder.search("pdf files")
    names = {m.name for m in all_pdfs}
    assert "resume.pdf" in names
    assert "invoice_march.pdf" in names
    # Hidden dirs, node_modules, and files deeper than max_depth must be excluded
    assert "resume_hidden.pdf" not in names
    assert "resume_pkg.pdf" not in names
    assert "buried_report.pdf" not in names


def test_search_folders_only(tmp_path: Path):
    root = _build_fixture_tree(tmp_path)
    finder = FileFinder(roots=[root / "Documents", root / "Pictures"])

    matches = finder.search("screenshots folder")
    assert len(matches) == 1
    assert matches[0].name == "Screenshots"
    assert matches[0].is_dir is True


def test_find_files_tool_results_and_card_payload(tmp_path: Path):
    root = _build_fixture_tree(tmp_path)
    finder = FileFinder(roots=[root / "Documents", root / "Downloads"])

    empty = finder.find_files({})
    assert not empty.ok
    assert empty.follow_up is not None
    assert empty.follow_up.intent == "find_files"
    assert empty.follow_up.slot == "query"

    none_found = finder.find_files({"query": "nonexistent_zebra_999"})
    assert none_found.ok
    assert none_found.data["count"] == 0
    assert none_found.data["card"]["kind"] == "files"
    assert none_found.data["card"]["results"] == []

    found = finder.find_files({"query": "resume"})
    assert found.ok
    assert found.data["count"] == 2
    card = found.data["card"]
    assert card["kind"] == "files"
    assert card["query"] == "resume"
    assert card["results"][0]["name"] == "resume.pdf"
    assert card["results"][0]["ext"] == "PDF"
    assert card["results"][0]["is_dir"] is False
    assert "KB" in card["results"][0]["size_label"]


def test_open_folder_alias_and_named_subfolder(tmp_path: Path, monkeypatch):
    root = _build_fixture_tree(tmp_path)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: root))

    opened: list[tuple[Path, bool]] = []

    def fake_open(path: Path, *, reveal: bool = False):
        opened.append((path, reveal))
        return True, f"Opened {path.name}."

    finder = FileFinder(
        roots=[root / "Documents", root / "Downloads", root / "Pictures"],
        opener=fake_open,
    )

    missing_slot = finder.open_folder({})
    assert not missing_slot.ok
    assert missing_slot.follow_up is not None
    assert missing_slot.follow_up.intent == "open_folder"

    dl = finder.open_folder({"folder": "downloads"})
    assert dl.ok
    assert opened[-1] == (root / "Downloads", False)
    assert dl.data["card"]["kind"] == "files"
    assert dl.data["card"]["results"][0]["ext"] == "DIR"

    sub = finder.open_folder({"folder": "screenshots"})
    assert sub.ok
    assert opened[-1] == (root / "Pictures" / "Screenshots", False)

    unknown = finder.open_folder({"folder": "definitely_missing_dir_xyz"})
    assert not unknown.ok


def test_is_path_allowed_enforces_home_and_roots_boundary(tmp_path: Path, monkeypatch):
    fake_home = tmp_path / "home"
    extra_root = tmp_path / "extra_drive"
    outside = tmp_path / "outside"
    for d in (fake_home, extra_root, outside):
        d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    in_home = fake_home / "doc.txt"
    in_extra = extra_root / "notes.md"
    out_file = outside / "secret.txt"
    for f in (in_home, in_extra, out_file):
        f.write_text("x", encoding="utf-8")

    assert is_path_allowed(in_home, [extra_root]) is True
    assert is_path_allowed(in_extra, [extra_root]) is True
    assert is_path_allowed(out_file, [extra_root]) is False


def test_open_path_in_os_cross_platform(tmp_path: Path, monkeypatch):
    sample = tmp_path / "report.pdf"
    sample.write_bytes(b"%PDF")

    # Missing file
    ok, msg = open_path_in_os(tmp_path / "missing.pdf")
    assert not ok
    assert "not found" in msg.lower()

    # Linux: xdg-open + PyInstaller LD_LIBRARY_PATH cleanup + reveal opens parent
    popen_mock = MagicMock()
    monkeypatch.setattr(files_mod.platform, "system", lambda: "Linux")
    monkeypatch.setattr(files_mod.shutil, "which", lambda name: "/usr/bin/xdg-open" if name == "xdg-open" else None)
    monkeypatch.setattr(files_mod.subprocess, "Popen", popen_mock)
    monkeypatch.setattr(files_mod.sys, "_MEIPASS", "/tmp/_MEI123", raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/_MEI123/lib")
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)

    ok, _ = open_path_in_os(sample, reveal=False)
    assert ok
    args, kwargs = popen_mock.call_args
    assert args[0] == ["/usr/bin/xdg-open", str(sample)]
    assert "LD_LIBRARY_PATH" not in kwargs["env"]

    ok, _ = open_path_in_os(sample, reveal=True)
    assert ok
    assert popen_mock.call_args[0][0] == ["/usr/bin/xdg-open", str(tmp_path)]

    # macOS: open / open -R
    popen_mock.reset_mock()
    monkeypatch.setattr(files_mod.platform, "system", lambda: "Darwin")
    ok, _ = open_path_in_os(sample, reveal=False)
    assert ok
    assert popen_mock.call_args[0][0] == ["open", str(sample)]
    ok, _ = open_path_in_os(sample, reveal=True)
    assert ok
    assert popen_mock.call_args[0][0] == ["open", "-R", str(sample)]

    # Windows: detached PowerShell Start-Process / explorer.exe /select,
    popen_mock.reset_mock()
    monkeypatch.setattr(files_mod.platform, "system", lambda: "Windows")
    ok, _ = open_path_in_os(sample, reveal=False)
    assert ok
    win_cmd = popen_mock.call_args[0][0]
    assert win_cmd[0] == "powershell"
    assert popen_mock.call_args[1]["env"]["PURAL_OPEN_TARGET"] == str(sample)

    ok, _ = open_path_in_os(sample, reveal=True)
    assert ok
    assert popen_mock.call_args[0][0] == ["explorer.exe", f"/select,{sample}"]


def test_rules_route_file_finder_without_breaking_web_search_or_open_app():
    rules = build_default_engine()

    r1 = rules.parse("find my resume pdf")
    assert r1 is not None and r1.name == "find_files" and r1.slots["query"] == "resume pdf"

    r2 = rules.parse("search my files for budget 2026")
    assert r2 is not None and r2.name == "find_files" and r2.slots["query"] == "budget 2026"

    r3 = rules.parse("where is my invoice pdf")
    assert r3 is not None and r3.name == "find_files" and "invoice" in r3.slots["query"]

    r4 = rules.parse("open downloads")
    assert r4 is not None and r4.name == "open_folder" and r4.slots["folder"] == "downloads"

    r5 = rules.parse("open screenshots folder")
    assert r5 is not None and r5.name == "open_folder" and r5.slots["folder"] == "screenshots"

    # Must NOT collide with open_app, web_search, or general knowledge questions
    app_r = rules.parse("open firefox")
    assert app_r is not None and app_r.name == "open_app"

    web_r = rules.parse("search the web for python tutorials")
    assert web_r is not None and web_r.name == "web_search"

    web_r2 = rules.parse("find resume pdf online")
    assert web_r2 is not None and web_r2.name == "web_search"

    geo_r = rules.parse("where is paris")
    assert geo_r is None or geo_r.name != "find_files"


def test_server_files_open_endpoint_and_config_patch(tmp_path: Path, monkeypatch):
    root = _build_fixture_tree(tmp_path)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: root))

    opened: list[tuple[Path, bool]] = []

    def fake_open(path: Path, *, reveal: bool = False):
        opened.append((path, reveal))
        return True, f"{'Revealed' if reveal else 'Opened'} {path.name}."

    monkeypatch.setattr(files_mod, "open_path_in_os", fake_open)

    cfg = Settings()
    cfg.llm.enabled = False
    cfg.intent_cnn.enabled = False
    cfg.tools.reminders.path = tmp_path / "reminders.json"
    cfg.tools.calendar.path = tmp_path / "cal.ics"
    cfg.tools.notes.path = tmp_path / "notes"
    cfg.tools.files.roots = [str(root / "Documents"), str(root / "Downloads")]

    def controller_factory(settings: Settings) -> AssistantController:
        def runtime_factory(notify, s):
            rt = build_runtime(notify, s.tools)
            assert rt.files is not None
            rt.files._opener = fake_open
            return rt

        return AssistantController(settings, runtime_factory=runtime_factory)

    probes = Probes(
        volume_backend=object,
        music_backend=object,
        power_backend=object,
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
        diagnostic_probes=probes,
    )

    with TestClient(app) as client:
        target = root / "Documents" / "resume.pdf"
        res = client.post("/api/files/open", json={"path": str(target), "action": "open"})
        assert res.status_code == 200
        assert res.json()["ok"] is True
        assert opened[-1] == (target, False)

        rev = client.post("/api/files/open", json={"path": str(target), "action": "reveal"})
        assert rev.status_code == 200
        assert rev.json()["ok"] is True
        assert opened[-1] == (target, True)

        # Outside home & configured roots -> rejected safely
        outside = Path("/etc/passwd")
        denied = client.post("/api/files/open", json={"path": str(outside), "action": "open"})
        assert denied.status_code == 200
        assert denied.json()["ok"] is False
        assert "access denied" in denied.json()["message"].lower()

        # Invalid action -> 422
        bad = client.post("/api/files/open", json={"path": str(target), "action": "delete"})
        assert bad.status_code == 422

        # PATCH config updates tools.files.roots cleanly
        patch = client.patch(
            "/api/config",
            json={"tools": {"files": {"roots": [str(root / "Documents")]}}},
        )
        assert patch.status_code == 200
        assert patch.json()["config"]["tools"]["files"]["roots"] == [str(root / "Documents")]

        # Diagnostics includes File Finder
        status = client.get("/api/status")
        assert status.status_code == 200
        names = [c["name"] for c in status.json()["checks"]]
        assert "File Finder" in names
