"""Spotlight-style offline File & Folder Finder with cross-platform open & reveal."""

import difflib
import logging
import os
import platform
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from assistant.core.intents import normalize
from assistant.interfaces import FollowUp, ToolResult

log = logging.getLogger(__name__)

SKIP_DIRS = frozenset({
    "node_modules", ".git", ".hg", ".svn", ".venv", "venv", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "target", "dist", "build",
    ".next", ".nuxt", ".cache", "Caches", "AppData", "Library", "$RECYCLE.BIN",
    "System Volume Information",
})

_EXT_HINTS: dict[str, set[str]] = {
    "pdf": {".pdf"},
    "doc": {".doc", ".docx", ".odt", ".rtf"},
    "docx": {".docx", ".doc"},
    "word": {".docx", ".doc", ".odt"},
    "txt": {".txt"},
    "text": {".txt", ".md"},
    "md": {".md", ".markdown"},
    "markdown": {".md", ".markdown"},
    "csv": {".csv"},
    "xlsx": {".xlsx", ".xls", ".ods", ".csv"},
    "xls": {".xls", ".xlsx"},
    "excel": {".xlsx", ".xls", ".csv"},
    "spreadsheet": {".xlsx", ".xls", ".ods", ".csv"},
    "ppt": {".ppt", ".pptx", ".odp"},
    "pptx": {".pptx", ".ppt"},
    "presentation": {".pptx", ".ppt", ".odp", ".key"},
    "png": {".png"},
    "jpg": {".jpg", ".jpeg"},
    "jpeg": {".jpg", ".jpeg"},
    "webp": {".webp"},
    "gif": {".gif"},
    "svg": {".svg"},
    "image": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".heic"},
    "images": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".heic"},
    "photo": {".png", ".jpg", ".jpeg", ".webp", ".heic"},
    "photos": {".png", ".jpg", ".jpeg", ".webp", ".heic"},
    "picture": {".png", ".jpg", ".jpeg", ".webp", ".heic"},
    "pictures": {".png", ".jpg", ".jpeg", ".webp", ".heic"},
    "screenshot": {".png", ".jpg", ".jpeg", ".webp"},
    "video": {".mp4", ".mkv", ".mov", ".webm", ".avi"},
    "mp4": {".mp4"},
    "mp3": {".mp3"},
    "wav": {".wav"},
    "audio": {".mp3", ".wav", ".flac", ".ogg", ".m4a"},
    "zip": {".zip", ".tar", ".gz", ".7z", ".rar"},
    "archive": {".zip", ".tar", ".gz", ".tgz", ".7z", ".rar"},
    "py": {".py"},
    "python": {".py"},
    "js": {".js", ".mjs", ".cjs"},
    "ts": {".ts"},
    "json": {".json"},
    "yaml": {".yaml", ".yml"},
    "yml": {".yml", ".yaml"},
    "html": {".html", ".htm"},
    "ics": {".ics"},
}

_FOLDER_WORDS = frozenset({"folder", "folders", "directory", "dir"})
_FILE_FILLER = frozenset({"file", "files", "document", "documents", "named", "called", "my", "the", "a", "an", "for"})

_KNOWN_FOLDER_ALIASES: dict[str, tuple[str, ...]] = {
    "home": (),
    "desktop": ("Desktop",),
    "documents": ("Documents",),
    "docs": ("Documents",),
    "downloads": ("Downloads",),
    "download": ("Downloads",),
    "pictures": ("Pictures",),
    "photos": ("Pictures",),
    "images": ("Pictures",),
    "music": ("Music",),
    "videos": ("Videos",),
    "movies": ("Movies", "Videos"),
}


def default_search_roots() -> list[Path]:
    home = Path.home()
    return [
        home / "Desktop",
        home / "Documents",
        home / "Downloads",
        home / "Pictures",
        home / "Music",
        home / "Videos",
    ]


@dataclass(frozen=True)
class FileMatch:
    name: str
    path: Path
    display_path: str
    is_dir: bool
    ext: str
    size_label: str
    modified_label: str
    score: float


def _format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.0f} KB"
    if num_bytes < 1024 * 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f} MB"
    return f"{num_bytes / (1024 * 1024 * 1024):.1f} GB"


def _format_mtime(ts: float, now: datetime) -> str:
    dt = datetime.fromtimestamp(ts)
    if dt.date() == now.date():
        hour12 = dt.hour % 12 or 12
        suffix = "AM" if dt.hour < 12 else "PM"
        return f"Today · {hour12}:{dt.minute:02d} {suffix}"
    if dt.year == now.year:
        return f"{dt:%b} {dt.day}"
    return f"{dt:%b} {dt.day}, {dt.year}"


def _display_path(path: Path) -> str:
    try:
        rel = path.resolve().relative_to(Path.home().resolve())
        return f"~/{rel.as_posix()}"
    except ValueError:
        return str(path)


def _clean_subprocess_env() -> dict[str, str]:
    env = dict(os.environ)
    if getattr(sys, "_MEIPASS", None):
        orig = env.get("LD_LIBRARY_PATH_ORIG")
        if orig:
            env["LD_LIBRARY_PATH"] = orig
        else:
            env.pop("LD_LIBRARY_PATH", None)
    return env


def is_path_allowed(target: Path, roots: list[Path]) -> bool:
    """Confirm target resides inside the user's home directory or a configured search root."""
    try:
        resolved = target.expanduser().resolve()
    except OSError:
        return False
    allowed_bases = [Path.home().resolve()]
    for root in roots:
        try:
            allowed_bases.append(root.expanduser().resolve())
        except OSError:
            continue
    for base in allowed_bases:
        if resolved == base or base in resolved.parents:
            return True
    return False


def open_path_in_os(target: Path, *, reveal: bool = False) -> tuple[bool, str]:
    """Open a file/folder or reveal it in the OS file manager, cleanly detached."""
    path = target.expanduser()
    if not path.exists():
        return False, f"Path not found: {path}"

    system = platform.system()
    try:
        if system == "Linux":
            opener = shutil.which("xdg-open")
            if not opener:
                return False, "xdg-open is not installed on this system."
            dest = path.parent if (reveal and path.is_file()) else path
            subprocess.Popen(
                [opener, str(dest)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                env=_clean_subprocess_env(),
            )
            return True, f"Opened {dest.name}."

        if system == "Darwin":
            cmd = ["open", "-R", str(path)] if reveal else ["open", str(path)]
            subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True, f"{'Revealed' if reveal else 'Opened'} {path.name}."

        if system == "Windows":
            creationflags = (
                getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "DETACHED_PROCESS", 0)
            )
            if reveal and path.is_file():
                subprocess.Popen(
                    ["explorer.exe", f"/select,{path}"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=creationflags,
                )
                return True, f"Revealed {path.name}."
            env = dict(os.environ, PURAL_OPEN_TARGET=str(path))
            subprocess.Popen(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    "Start-Process -FilePath $env:PURAL_OPEN_TARGET",
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
                creationflags=creationflags,
            )
            return True, f"Opened {path.name}."
    except OSError as e:
        log.warning("could not open path %s: %s", path, e)
        return False, f"Could not open {path.name}: {e}"

    return False, f"Opening files is not supported on {system}."


def _parse_query(raw: str) -> tuple[list[str], set[str], bool]:
    """Extract (name_tokens, wanted_extensions, want_dirs_only) from a user query."""
    # Preserve dots in tokens like "report.pdf" while stripping noisy punctuation
    tokens = [t.strip(".,!?;:\"'()[]{}") for t in raw.lower().split()]
    tokens = [t for t in tokens if t]

    want_dirs = False
    wanted_exts: set[str] = set()
    name_tokens: list[str] = []

    for tok in tokens:
        if tok in _FOLDER_WORDS:
            want_dirs = True
            continue
        if "." in tok and not tok.startswith("."):
            stem, ext = tok.rsplit(".", 1)
            if ext and ext.isalnum() and len(ext) <= 6:
                wanted_exts.add(f".{ext}")
                if stem:
                    name_tokens.append(stem)
                continue
        if tok in _EXT_HINTS:
            wanted_exts.update(_EXT_HINTS[tok])
            # Keep words like "screenshot" as a name token too if nothing else matches
            if tok == "screenshot":
                name_tokens.append(tok)
            continue
        if tok in _FILE_FILLER:
            continue
        name_tokens.append(tok)

    return name_tokens, wanted_exts, want_dirs


def _score_entry(
    name: str,
    is_dir: bool,
    ext: str,
    mtime: float,
    name_tokens: list[str],
    wanted_exts: set[str],
    want_dirs: bool,
    now_ts: float,
) -> float:
    if want_dirs and not is_dir:
        return 0.0
    if wanted_exts and is_dir:
        return 0.0
    if wanted_exts and ext not in wanted_exts:
        return 0.0

    low_name = name.lower()
    stem = low_name[: -len(ext)] if ext and low_name.endswith(ext) else low_name
    stem_words = [w for w in stem.replace("-", " ").replace("_", " ").split() if w]

    if not name_tokens:
        # Type-only query like "find pdf files" or "find folders": score by recency
        age_days = max(0.0, (now_ts - mtime) / 86400.0)
        return 50.0 + max(0.0, 20.0 - min(age_days, 20.0))

    joined = " ".join(name_tokens)
    score = 0.0
    if stem == joined or low_name == joined:
        score = 120.0
    elif stem.startswith(joined) or low_name.startswith(joined):
        score = 100.0
    elif joined in stem or joined in low_name:
        score = 88.0
    else:
        matched_tokens = 0
        fuzzy_bonus = 0.0
        for tok in name_tokens:
            if tok in stem:
                matched_tokens += 1
                fuzzy_bonus += 1.0
            else:
                best = max(
                    (difflib.SequenceMatcher(None, tok, w).ratio() for w in stem_words),
                    default=0.0,
                )
                if best >= 0.78:
                    matched_tokens += 1
                    fuzzy_bonus += best
        if matched_tokens < len(name_tokens):
            return 0.0
        score = 60.0 + (fuzzy_bonus / len(name_tokens)) * 22.0

    if wanted_exts and ext in wanted_exts:
        score += 12.0
    if want_dirs and is_dir:
        score += 10.0

    # Gentle recency tie-breaker (up to +5 points for files touched within last 30 days)
    age_days = max(0.0, (now_ts - mtime) / 86400.0)
    score += max(0.0, 5.0 * (1.0 - min(age_days, 30.0) / 30.0))
    return score


def _build_files_card(query: str, matches: list[FileMatch]) -> dict:
    return {
        "kind": "files",
        "query": query,
        "results": [
            {
                "name": m.name,
                "path": str(m.path),
                "display_path": m.display_path,
                "is_dir": m.is_dir,
                "ext": m.ext.lstrip(".").upper() if m.ext else ("DIR" if m.is_dir else "FILE"),
                "size_label": m.size_label,
                "modified_label": m.modified_label,
            }
            for m in matches
        ],
    }


class FileFinder:
    """Fast offline file & folder finder scoped to user directories."""

    def __init__(
        self,
        roots: list[Path] | None = None,
        *,
        max_depth: int = 4,
        max_results: int = 10,
        max_entries: int = 12_000,
        opener: Callable[..., tuple[bool, str]] = open_path_in_os,
    ) -> None:
        self._roots = [Path(r).expanduser() for r in (roots if roots is not None else default_search_roots())]
        self._max_depth = max(1, max_depth)
        self._max_results = max(1, max_results)
        self._max_entries = max(100, max_entries)
        self._opener = opener

    @property
    def roots(self) -> list[Path]:
        return list(self._roots)

    def open_target(self, raw_path: str, *, reveal: bool = False) -> tuple[bool, str]:
        target = Path(raw_path).expanduser()
        if not is_path_allowed(target, self._roots):
            return False, "Access denied: path is outside your home and configured search folders."
        return self._opener(target, reveal=reveal)

    def search(self, query: str) -> list[FileMatch]:
        name_tokens, wanted_exts, want_dirs = _parse_query(query)
        if not name_tokens and not wanted_exts and not want_dirs:
            return []

        now = datetime.now()
        now_ts = now.timestamp()
        matches: list[FileMatch] = []
        seen_paths: set[str] = set()
        scanned = 0

        existing_roots: list[Path] = []
        for r in self._roots:
            try:
                if r.is_dir():
                    existing_roots.append(r)
            except OSError:
                continue

        # Breadth-first traversal so shallower matches are always visited before hitting max_entries
        frontier: list[tuple[Path, int]] = [(r, 0) for r in existing_roots]
        idx = 0
        while idx < len(frontier) and scanned < self._max_entries:
            cur_dir, depth = frontier[idx]
            idx += 1
            try:
                with os.scandir(cur_dir) as it:
                    for entry in it:
                        if scanned >= self._max_entries:
                            break
                        name = entry.name
                        if not name or name.startswith("."):
                            continue
                        scanned += 1
                        try:
                            is_dir = entry.is_dir(follow_symlinks=False)
                        except OSError:
                            continue
                        if is_dir and name in SKIP_DIRS:
                            continue

                        entry_path = Path(entry.path)
                        key = str(entry_path)
                        if key in seen_paths:
                            continue
                        seen_paths.add(key)

                        ext = "" if is_dir else entry_path.suffix.lower()
                        try:
                            st = entry.stat(follow_symlinks=False)
                            mtime = st.st_mtime
                            size_label = "Folder" if is_dir else _format_size(st.st_size)
                        except OSError:
                            mtime = 0.0
                            size_label = "Folder" if is_dir else ""

                        score = _score_entry(
                            name,
                            is_dir,
                            ext,
                            mtime,
                            name_tokens,
                            wanted_exts,
                            want_dirs,
                            now_ts,
                        )
                        if score > 0:
                            matches.append(
                                FileMatch(
                                    name=name,
                                    path=entry_path,
                                    display_path=_display_path(entry_path),
                                    is_dir=is_dir,
                                    ext=ext,
                                    size_label=size_label,
                                    modified_label=_format_mtime(mtime, now) if mtime else "",
                                    score=score,
                                )
                            )

                        if is_dir and depth + 1 < self._max_depth:
                            frontier.append((entry_path, depth + 1))
            except OSError:
                continue

        matches.sort(key=lambda m: (-m.score, len(m.name), m.name.lower()))
        return matches[: self._max_results]

    def find_files(self, slots: dict[str, str]) -> ToolResult:
        query = slots.get("query", "").strip()
        if not query:
            return ToolResult(
                False,
                "What file or folder should I look for?",
                follow_up=FollowUp("find_files", "query"),
            )
        results = self.search(query)
        if not results:
            return ToolResult(
                True,
                f"I couldn't find any files matching {query}.",
                {"count": 0, "card": _build_files_card(query, [])},
            )
        top_names = [m.name for m in results[:3]]
        if len(results) == 1:
            msg = f"I found {results[0].name} in {results[0].path.parent.name}."
        else:
            joined = ", ".join(top_names[:-1]) + f", and {top_names[-1]}" if len(top_names) > 1 else top_names[0]
            msg = f"I found {len(results)} matches for {query}: {joined}."
        return ToolResult(
            True,
            msg,
            {"count": len(results), "card": _build_files_card(query, results)},
        )

    def _resolve_folder_alias(self, raw_folder: str) -> Path | None:
        cleaned = normalize(raw_folder)
        words = [w for w in cleaned.split() if w not in {"the", "my", "folder", "directory", "dir"}]
        key = " ".join(words).strip()
        if not key:
            return None
        if key in _KNOWN_FOLDER_ALIASES:
            home = Path.home()
            parts = _KNOWN_FOLDER_ALIASES[key]
            if not parts:
                return home
            for candidate_name in parts:
                cand = home / candidate_name
                if cand.is_dir():
                    return cand
            return home / parts[0]
        # Otherwise search for a matching directory in our roots
        dir_matches = self.search(f"{key} folder")
        if dir_matches:
            return dir_matches[0].path
        return None

    def open_folder(self, slots: dict[str, str]) -> ToolResult:
        raw = slots.get("folder", "").strip()
        if not raw:
            return ToolResult(
                False,
                "Which folder should I open?",
                follow_up=FollowUp("open_folder", "folder"),
            )
        target = self._resolve_folder_alias(raw)
        if target is None or not target.is_dir():
            return ToolResult(False, f"I couldn't find a folder named {raw}.")
        ok, msg = self._opener(target, reveal=False)
        if not ok:
            return ToolResult(False, msg)
        match = FileMatch(
            name=target.name or str(target),
            path=target,
            display_path=_display_path(target),
            is_dir=True,
            ext="",
            size_label="Folder",
            modified_label="",
            score=100.0,
        )
        return ToolResult(
            True,
            f"Opening {match.name}.",
            {"path": str(target), "card": _build_files_card(raw, [match])},
        )
