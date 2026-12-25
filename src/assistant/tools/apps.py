"""Cross-platform application launcher (Linux, macOS, Windows) with zero extra dependencies.

Security boundary:
- Never executes user input through a shell (always ``shell=False``).
- Resolves spoken names against discovered installed applications (XDG ``.desktop`` entries
  on Linux, ``.app`` bundles on macOS, Start Menu ``.lnk`` + UWP StartApps on Windows), with
  a safe single-executable ``shutil.which`` fallback.
- Launches apps detached so they stay running if Pural exits.
"""

from __future__ import annotations

import difflib
import os
import platform
import re
import shlex
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from assistant.interfaces import FollowUp, ToolResult

AppKind = Literal["desktop", "binary", "mac_app", "shortcut", "uwp"]

_SAFE_BIN_RE = re.compile(r"^[a-z0-9][a-z0-9._+-]{0,63}$")
_FIELD_CODES = frozenset({"%f", "%F", "%u", "%U", "%d", "%D", "%n", "%N", "%i", "%c", "%k", "%v", "%m"})
_LEADING_NOISE = re.compile(r"^(?:the|my|an?)\s+")
_TRAILING_NOISE = re.compile(r"\s+(?:app|application|program)$")
_NON_ALNUM = re.compile(r"[^a-z0-9\s]+")
_SPACES = re.compile(r"\s+")

# Common spoken aliases -> normalized candidate names to check in priority order.
_APP_ALIASES: dict[str, tuple[str, ...]] = {
    "vs code": ("visual studio code", "code"),
    "vscode": ("visual studio code", "code"),
    "code": ("visual studio code", "code"),
    "chrome": ("google chrome", "chromium", "chromium browser"),
    "google chrome": ("google chrome", "chromium"),
    "edge": ("microsoft edge", "msedge"),
    "firefox": ("firefox", "mozilla firefox", "firefox esr"),
    "brave": ("brave browser", "brave"),
    "files": ("finder", "file explorer", "files", "nautilus", "thunar", "dolphin", "nemo", "pcmanfm"),
    "file manager": ("finder", "file explorer", "files", "nautilus", "thunar", "dolphin", "nemo"),
    "explorer": ("file explorer", "explorer", "finder", "files"),
    "finder": ("finder", "files", "file explorer"),
    "terminal": (
        "terminal", "windows terminal", "command prompt", "gnome terminal",
        "xfce terminal", "konsole", "kitty", "alacritty", "wezterm", "iterm",
    ),
    "console": ("terminal", "windows terminal", "konsole", "gnome terminal"),
    "calc": ("calculator", "gnome calculator", "kcalc", "galculator"),
    "calculator": ("calculator", "gnome calculator", "kcalc", "galculator"),
    "settings": ("system settings", "system preferences", "settings", "gnome control center"),
    "preferences": ("system settings", "system preferences", "settings"),
    "notes": ("notes", "notepad", "mousepad", "gedit", "kate", "textedit"),
    "notepad": ("notepad", "notepad++", "mousepad", "gedit", "kate", "textedit"),
    "mail": ("mail", "thunderbird", "outlook"),
    "email": ("mail", "thunderbird", "outlook"),
}


class AppLaunchError(Exception):
    """Launching a discovered application failed."""


@dataclass(frozen=True)
class AppEntry:
    name: str
    target: str
    kind: AppKind
    aliases: tuple[str, ...] = ()


class AppLauncherBackend(Protocol):
    def discover(self) -> list[AppEntry]: ...
    def launch(self, entry: AppEntry) -> None: ...


def normalize_app_query(text: str) -> str:
    """Clean spoken app names like 'the VS Code app' -> 'vs code'."""
    cleaned = text.strip().lower()
    cleaned = _LEADING_NOISE.sub("", cleaned)
    cleaned = _TRAILING_NOISE.sub("", cleaned)
    cleaned = _NON_ALNUM.sub(" ", cleaned)
    return _SPACES.sub(" ", cleaned).strip()


def _entry_keys(entry: AppEntry) -> list[str]:
    keys = [normalize_app_query(entry.name)]
    for alias in entry.aliases:
        norm = normalize_app_query(alias)
        if norm and norm not in keys:
            keys.append(norm)
    return [k for k in keys if k]


def match_app(query: str, apps: list[AppEntry]) -> AppEntry | None:
    """Resolve a spoken app name against discovered apps using exact, alias, prefix, and fuzzy matching."""
    norm = normalize_app_query(query)
    if not norm or not apps:
        return None

    candidates = [norm]
    for alias in _APP_ALIASES.get(norm, ()):
        if alias not in candidates:
            candidates.append(alias)

    indexed: list[tuple[AppEntry, list[str]]] = [(entry, _entry_keys(entry)) for entry in apps]

    # 1. Exact match on name or alias
    for cand in candidates:
        for entry, keys in indexed:
            if cand in keys:
                return entry

    # 2. Whole-word or prefix match (prefer shortest display name)
    for cand in candidates:
        prefix_hits = [
            entry
            for entry, keys in indexed
            if any(k.startswith(cand) or cand in k.split() for k in keys)
        ]
        if prefix_hits:
            prefix_hits.sort(key=lambda e: len(e.name))
            return prefix_hits[0]

    # 3. Substring match (prefer shortest display name)
    for cand in candidates:
        if len(cand) < 3:
            continue
        sub_hits = [entry for entry, keys in indexed if any(cand in k for k in keys)]
        if sub_hits:
            sub_hits.sort(key=lambda e: len(e.name))
            return sub_hits[0]

    # 4. Fuzzy match for minor STT typos (e.g. "spotfy" -> "Spotify")
    key_to_entry: dict[str, AppEntry] = {}
    for entry, keys in indexed:
        for k in keys:
            key_to_entry.setdefault(k, entry)
    for cand in candidates:
        if len(cand) < 4:
            continue
        close = difflib.get_close_matches(cand, list(key_to_entry.keys()), n=1, cutoff=0.78)
        if close:
            return key_to_entry[close[0]]

    return None


def parse_desktop_file(path: Path) -> AppEntry | None:
    """Parse an XDG .desktop file's [Desktop Entry] section into an AppEntry."""
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return None

    in_entry = False
    fields: dict[str, str] = {}
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            if in_entry:
                break
            in_entry = line == "[Desktop Entry]"
            continue
        if not in_entry or "=" not in line:
            continue
        key, value = line.split("=", 1)
        fields.setdefault(key.strip(), value.strip())

    if fields.get("Type") != "Application":
        return None
    if fields.get("NoDisplay", "").lower() == "true" or fields.get("Hidden", "").lower() == "true":
        return None

    name = fields.get("Name", "").strip()
    exec_cmd = fields.get("Exec", "").strip()
    if not name or not exec_cmd:
        return None

    aliases: list[str] = [path.stem]
    wm_class = fields.get("StartupWMClass", "").strip()
    if wm_class:
        aliases.append(wm_class)
    generic = fields.get("GenericName", "").strip()
    if generic:
        aliases.append(generic)
    return AppEntry(name=name, target=exec_cmd, kind="desktop", aliases=tuple(aliases))


def _clean_desktop_exec(exec_cmd: str) -> list[str]:
    """Split an XDG Exec= line safely and strip freedesktop %u/%f field codes."""
    try:
        parts = shlex.split(exec_cmd)
    except ValueError as e:
        raise AppLaunchError(f"invalid Exec entry: {e}") from e
    cleaned = [tok for tok in parts if tok not in _FIELD_CODES and not (len(tok) == 2 and tok.startswith("%"))]
    if not cleaned:
        raise AppLaunchError("empty Exec command")
    return cleaned


def _spawn_detached(
    argv: list[str],
    *,
    env: dict[str, str] | None = None,
    no_window: bool = False,
) -> None:
    kwargs: dict = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if env is not None:
        kwargs["env"] = env
    if platform.system() == "Windows":
        new_group = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        if no_window:
            # CREATE_NO_WINDOW suppresses console flashes for helper tools (e.g. powershell.exe).
            flag = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        else:
            flag = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        kwargs["creationflags"] = flag | new_group
    else:
        kwargs["start_new_session"] = True
    try:
        subprocess.Popen(argv, **kwargs)
    except OSError as e:
        raise AppLaunchError(str(e)) from e


class LinuxAppBackend:
    """Linux app discovery & launching via XDG .desktop entries + safe PATH fallback."""

    def __init__(self, desktop_dirs: list[Path] | None = None) -> None:
        self._desktop_dirs = desktop_dirs or [
            Path("/usr/share/applications"),
            Path("/usr/local/share/applications"),
            Path.home() / ".local" / "share" / "applications",
            Path("/var/lib/flatpak/exports/share/applications"),
            Path.home() / ".local" / "share" / "flatpak" / "exports" / "share" / "applications",
        ]

    def discover(self) -> list[AppEntry]:
        seen: set[str] = set()
        entries: list[AppEntry] = []
        for directory in self._desktop_dirs:
            if not directory.is_dir():
                continue
            for desktop_file in sorted(directory.glob("*.desktop")):
                entry = parse_desktop_file(desktop_file)
                if entry is None:
                    continue
                key = entry.name.lower()
                if key not in seen:
                    seen.add(key)
                    entries.append(entry)
        return entries

    def launch(self, entry: AppEntry) -> None:
        if entry.kind == "desktop":
            argv = _clean_desktop_exec(entry.target)
            _spawn_detached(argv)
            return
        if entry.kind == "binary":
            _spawn_detached([entry.target])
            return
        raise AppLaunchError(f"unsupported Linux app kind: {entry.kind}")


class MacAppBackend:
    """macOS app discovery (.app bundles) & launching via `open -a`."""

    def __init__(self, app_dirs: list[Path] | None = None) -> None:
        self._app_dirs = app_dirs or [
            Path("/Applications"),
            Path("/System/Applications"),
            Path("/System/Applications/Utilities"),
            Path.home() / "Applications",
        ]

    def discover(self) -> list[AppEntry]:
        seen: set[str] = set()
        entries: list[AppEntry] = []
        for directory in self._app_dirs:
            if not directory.is_dir():
                continue
            for item in sorted(directory.glob("*.app")):
                name = item.stem
                key = name.lower()
                if key not in seen:
                    seen.add(key)
                    entries.append(AppEntry(name=name, target=str(item), kind="mac_app"))
        return entries

    def launch(self, entry: AppEntry) -> None:
        _spawn_detached(["open", "-a", entry.target])


def _parse_start_apps(output: str) -> list[AppEntry]:
    entries: list[AppEntry] = []
    seen: set[str] = set()
    for line in output.splitlines():
        if "\t" not in line:
            continue
        name, app_id = line.split("\t", 1)
        name, app_id = name.strip(), app_id.strip()
        if not name or not app_id:
            continue
        low = name.lower()
        if "uninstall" in low or low in seen:
            continue
        seen.add(low)
        entries.append(AppEntry(name=name, target=app_id, kind="uwp"))
    return entries


class WindowsAppBackend:
    """Windows app discovery (Start Menu .lnk + Store/UWP Get-StartApps) & detached launch."""

    def __init__(
        self,
        start_menu_dirs: list[Path] | None = None,
        shell: str | None = None,
    ) -> None:
        if start_menu_dirs is not None:
            self._start_menu_dirs = start_menu_dirs
        else:
            dirs: list[Path] = []
            for env_var in ("ProgramData", "APPDATA"):
                base = os.environ.get(env_var)
                if base:
                    dirs.append(Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs")
            self._start_menu_dirs = dirs
        self._shell = shell if shell is not None else (shutil.which("powershell") or shutil.which("pwsh"))

    def _discover_uwp(self) -> list[AppEntry]:
        if not self._shell:
            return []
        script = 'Get-StartApps | ForEach-Object { "$($_.Name)`t$($_.AppID)" }'
        run_kwargs: dict = {
            "capture_output": True,
            "text": True,
            "timeout": 8.0,
        }
        if platform.system() == "Windows":
            run_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            res = subprocess.run(
                [self._shell, "-NoProfile", "-NonInteractive", "-Command", script],
                **run_kwargs,
            )
        except (subprocess.SubprocessError, OSError):
            return []
        if res.returncode != 0:
            return []
        return _parse_start_apps(res.stdout)

    def discover(self) -> list[AppEntry]:
        seen: set[str] = set()
        entries: list[AppEntry] = []

        for directory in self._start_menu_dirs:
            if not directory.is_dir():
                continue
            for lnk in sorted(directory.rglob("*.lnk")):
                name = lnk.stem.strip()
                low = name.lower()
                if not name or "uninstall" in low or low in seen:
                    continue
                seen.add(low)
                entries.append(AppEntry(name=name, target=str(lnk), kind="shortcut"))

        for entry in self._discover_uwp():
            low = entry.name.lower()
            if low not in seen:
                seen.add(low)
                entries.append(entry)

        return entries

    def _launch_via_shell_trampoline(self, target: str) -> None:
        """Launch via a short-lived hidden PowerShell trampoline so the opened app is NOT
        a direct child of Pural's backend and survives `taskkill /T` when Pural exits."""
        assert self._shell is not None
        env = {**os.environ, "PURAL_LAUNCH_TARGET": target}
        _spawn_detached(
            [
                self._shell,
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-Command",
                "Start-Process -FilePath $env:PURAL_LAUNCH_TARGET",
            ],
            env=env,
            no_window=True,
        )

    def launch(self, entry: AppEntry) -> None:
        if entry.kind in ("shortcut", "binary"):
            if self._shell:
                self._launch_via_shell_trampoline(entry.target)
                return
            if entry.kind == "shortcut":
                startfile = getattr(os, "startfile", None)
                if startfile is None:
                    raise AppLaunchError("os.startfile unavailable on this platform")
                try:
                    startfile(entry.target)
                except OSError as e:
                    raise AppLaunchError(str(e)) from e
                return
            _spawn_detached([entry.target])
            return
        if entry.kind == "uwp":
            _spawn_detached(["explorer.exe", f"shell:AppsFolder\\{entry.target}"], no_window=True)
            return
        raise AppLaunchError(f"unsupported Windows app kind: {entry.kind}")


def get_backend() -> AppLauncherBackend | None:
    """Pick the app launcher backend for this OS."""
    system = platform.system()
    if system == "Linux":
        return LinuxAppBackend()
    if system == "Darwin":
        if shutil.which("open"):
            return MacAppBackend()
        return None
    if system == "Windows":
        return WindowsAppBackend()
    return None


class AppLauncher:
    """Tool handler for `open_app` with cached discovery and safe PATH fallback."""

    def __init__(self, backend: AppLauncherBackend | None, cache_ttl: float = 60.0) -> None:
        self._backend = backend
        self._cache_ttl = cache_ttl
        self._cache: list[AppEntry] = []
        self._cache_time: float = 0.0

    def _apps(self, force_refresh: bool = False) -> list[AppEntry]:
        if self._backend is None:
            return []
        now = time.monotonic()
        if force_refresh or not self._cache or (now - self._cache_time) > self._cache_ttl:
            self._cache = self._backend.discover()
            self._cache_time = now
        return self._cache

    def _path_fallback(self, query: str) -> AppEntry | None:
        norm = normalize_app_query(query)
        candidates = [norm.replace(" ", "-"), norm.replace(" ", "")]
        for alias in _APP_ALIASES.get(norm, ()):
            candidates.append(alias.replace(" ", "-"))
            candidates.append(alias.replace(" ", ""))
        for name in candidates:
            if not _SAFE_BIN_RE.match(name):
                continue
            found = shutil.which(name)
            if found:
                return AppEntry(name=query.strip() or name, target=found, kind="binary")
        return None

    def open_app(self, slots: dict[str, str]) -> ToolResult:
        if self._backend is None:
            return ToolResult(False, "I can't open apps on this system yet.")

        raw_app = (slots.get("app") or "").strip()
        if not raw_app or normalize_app_query(raw_app) in ("", "app", "application", "program"):
            return ToolResult(
                False,
                "Which app would you like me to open?",
                follow_up=FollowUp("open_app", "app"),
            )

        entry = match_app(raw_app, self._apps())
        if entry is None:
            entry = match_app(raw_app, self._apps(force_refresh=True))
        if entry is None and platform.system() != "Darwin":
            entry = self._path_fallback(raw_app)
        if entry is None:
            return ToolResult(False, f"I couldn't find an app called {raw_app}.")

        try:
            self._backend.launch(entry)
        except (AppLaunchError, OSError):
            return ToolResult(False, f"Sorry, I couldn't open {entry.name}.")

        return ToolResult(True, f"Opening {entry.name}.", {"app": entry.name})
