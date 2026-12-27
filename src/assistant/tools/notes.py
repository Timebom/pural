"""Offline Quick Notes tool backed by local Markdown files in ~/.assistant/notes/."""

import difflib
import logging
import os
import re
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from assistant.core.intents import normalize
from assistant.interfaces import FollowUp, ToolResult

log = logging.getLogger(__name__)

_FILLER = {"the", "my", "a", "an", "that", "about", "note", "notes"}
_ALL = {"all", "every", "everything"}
_LAST = {"last", "latest", "recent", "newest"}
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_ID_RE = re.compile(r"^[a-f0-9]{6,16}$")


@dataclass(frozen=True)
class NoteEntry:
    id: str
    title: str
    body: str
    created_at: float
    created_label: str
    path: Path


def _format_created(ts: float, now: datetime) -> str:
    dt = datetime.fromtimestamp(ts)
    days = (now.date() - dt.date()).days
    hour12 = dt.hour % 12 or 12
    suffix = "AM" if dt.hour < 12 else "PM"
    clock = f"{hour12}:{dt.minute:02d} {suffix}"
    if days == 0:
        return f"Today · {clock}"
    if days == 1:
        return f"Yesterday · {clock}"
    return f"{dt:%b} {dt.day} · {clock}"


def _derive_title(body: str) -> str:
    first_line = body.strip().splitlines()[0].strip() if body.strip() else "Note"
    clean = first_line.lstrip("#").strip()
    if len(clean) <= 44:
        return clean or "Note"
    return clean[:41].rstrip() + "..."


def _matches_note(query: str, note: NoteEntry) -> bool:
    hay = f"{note.title} {note.body}".lower()
    if query in hay:
        return True
    words = hay.split()
    return all(
        any(difflib.SequenceMatcher(None, w, t).ratio() >= 0.8 for t in words)
        for w in query.split()
    )


def _serialize_markdown(note_id: str, title: str, body: str, created_at: float) -> str:
    iso = datetime.fromtimestamp(created_at).isoformat(timespec="seconds")
    return f"---\nid: {note_id}\ncreated: {iso}\ntitle: {title}\n---\n\n{body.strip()}\n"


def _parse_markdown(path: Path) -> NoteEntry | None:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
        stat_ts = path.stat().st_mtime
    except OSError:
        return None

    note_id = path.stem.split("-")[-1]
    title = ""
    created_at = stat_ts
    body = raw.strip()

    if raw.startswith("---\n"):
        end = raw.find("\n---\n", 4)
        if end != -1:
            header = raw[4:end]
            body = raw[end + 5 :].strip()
            for line in header.splitlines():
                if ":" not in line:
                    continue
                k, v = line.split(":", 1)
                key, val = k.strip().lower(), v.strip()
                if key == "id" and val:
                    note_id = val
                elif key == "title" and val:
                    title = val
                elif key == "created" and val:
                    try:
                        created_at = datetime.fromisoformat(val).timestamp()
                    except ValueError:
                        pass

    if not body and not title:
        return None
    if not title:
        title = _derive_title(body)
    if not body:
        body = title

    now = datetime.now()
    return NoteEntry(
        id=note_id,
        title=title,
        body=body,
        created_at=created_at,
        created_label=_format_created(created_at, now),
        path=path,
    )


def _build_notes_card(mode: str, notes: list[NoteEntry]) -> dict:
    return {
        "kind": "notes",
        "mode": mode,
        "notes": [
            {
                "id": n.id,
                "title": n.title,
                "body": n.body,
                "created_label": n.created_label,
            }
            for n in notes[:12]
        ],
    }


class NotesStore:
    """Thread-safe local Markdown notes manager storing one .md file per note."""

    def __init__(self, directory: str | Path) -> None:
        self._dir = Path(directory)
        self._lock = threading.Lock()

    @property
    def directory(self) -> Path:
        return self._dir

    def _list_entries(self) -> list[NoteEntry]:
        if not self._dir.is_dir():
            return []
        items: list[NoteEntry] = []
        for file in self._dir.glob("*.md"):
            if not file.is_file():
                continue
            parsed = _parse_markdown(file)
            if parsed is not None:
                items.append(parsed)
        items.sort(key=lambda n: n.created_at, reverse=True)
        return items

    def _save_note(self, text: str) -> NoteEntry | None:
        clean = text.strip()
        note_id = uuid.uuid4().hex[:8]
        now = datetime.now()
        ts = now.timestamp()
        title = _derive_title(clean)
        slug = _SLUG_RE.sub("-", title.lower()).strip("-")[:24] or "note"
        filename = f"{now:%Y%m%d-%H%M%S}-{slug}-{note_id}.md"
        target = self._dir / filename
        tmp = target.with_suffix(".tmp")
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            tmp.write_text(_serialize_markdown(note_id, title, clean, ts), encoding="utf-8")
            os.replace(tmp, target)
        except OSError as e:
            log.error("could not save note: %s", e)
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            return None
        return NoteEntry(
            id=note_id,
            title=title,
            body=clean,
            created_at=ts,
            created_label=_format_created(ts, now),
            path=target,
        )

    def take_note(self, slots: dict[str, str]) -> ToolResult:
        text = slots.get("text", "").strip()
        if not text:
            return ToolResult(
                False,
                "What should I write down?",
                follow_up=FollowUp("take_note", "text"),
            )
        with self._lock:
            entry = self._save_note(text)
        if entry is None:
            return ToolResult(False, "I couldn't save that note.")
        return ToolResult(
            True,
            f"Saved your note: {entry.title}.",
            {"id": entry.id, "path": str(entry.path), "card": _build_notes_card("single", [entry])},
        )

    def list_notes(self, slots: dict[str, str]) -> ToolResult:
        with self._lock:
            entries = self._list_entries()
        if not entries:
            return ToolResult(
                True,
                "You have no saved notes.",
                {"count": 0, "card": _build_notes_card("list", [])},
            )
        spoken = [n.title for n in entries[:5]]
        intro = "You have one note: " if len(entries) == 1 else f"You have {len(entries)} notes: "
        msg = intro + ". ".join(spoken) + "."
        if len(entries) > 5:
            msg += f" And {len(entries) - 5} more."
        return ToolResult(
            True,
            msg,
            {"count": len(entries), "card": _build_notes_card("list", entries)},
        )

    def delete_note(self, slots: dict[str, str]) -> ToolResult:
        raw = slots.get("query", "").strip()
        words = [w for w in normalize(raw).split() if w not in _FILLER]
        query = " ".join(words)
        if not query:
            return ToolResult(
                False,
                "Which note should I delete?",
                follow_up=FollowUp("delete_note", "query"),
            )
        with self._lock:
            entries = self._list_entries()
            if not entries:
                return ToolResult(True, "You have no saved notes.")
            if query in _ALL:
                matches = entries
            elif query in _LAST:
                matches = [entries[0]]
            else:
                matches = [n for n in entries if _matches_note(query, n)]
            if not matches:
                return ToolResult(False, f"I couldn't find a note matching {query}.")
            if len(matches) > 1 and query not in _ALL:
                names = ", and ".join(n.title for n in matches[:3])
                return ToolResult(
                    False,
                    f"That matches {len(matches)} notes: {names}. Which one?",
                    follow_up=FollowUp("delete_note", "query"),
                )
            for item in matches:
                try:
                    item.path.unlink(missing_ok=True)
                except OSError as e:
                    log.warning("could not delete note %s: %s", item.path, e)
        if query in _ALL:
            return ToolResult(True, f"Okay, I cleared {len(matches)} notes.")
        return ToolResult(True, f"Deleted the note: {matches[0].title}.")

    def delete_by_id(self, note_id: str) -> ToolResult:
        clean_id = note_id.strip().lower()
        if not _ID_RE.match(clean_id):
            return ToolResult(False, "Invalid note ID.")
        with self._lock:
            entries = self._list_entries()
            match = next((n for n in entries if n.id.lower() == clean_id), None)
            if match is None:
                return ToolResult(False, "Note not found.")
            try:
                match.path.unlink(missing_ok=True)
            except OSError as e:
                return ToolResult(False, f"Could not delete note: {e}")
        return ToolResult(True, f"Deleted the note: {match.title}.")
