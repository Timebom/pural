"""Cross-platform native OS Clipboard Assistant (zero extra dependencies)."""

from __future__ import annotations

import ctypes
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from urllib.parse import urlparse

from assistant.interfaces import FollowUp, ToolResult

log = logging.getLogger(__name__)

ClipboardError = RuntimeError
ContentKind = Literal["empty", "url", "path", "code", "text"]

_MAX_CARD_CHARS = 4000
_MAX_LLM_CHARS = 6000
_SUBPROCESS_TIMEOUT = 3.0

_URL_RE = re.compile(r"^(?:https?://|www\.)\S+$", re.IGNORECASE)
_PATH_RE = re.compile(r"^(?:~/|/|[A-Za-z]:\\)\S.*$")
_CODE_MARKERS = (
    "def ",
    "class ",
    "function ",
    "const ",
    "let ",
    "import ",
    "from ",
    "return ",
    "=>",
    "SELECT ",
    "INSERT ",
    "#!/",
    "</",
    "fn ",
    "pub fn ",
)


class ClipboardBackend(Protocol):
    name: str

    def read(self) -> str: ...
    def write(self, text: str) -> None: ...
    def clear(self) -> None: ...


def _clean_subprocess_env() -> dict[str, str]:
    env = dict(os.environ)
    if getattr(sys, "_MEIPASS", None):
        orig = env.get("LD_LIBRARY_PATH_ORIG")
        if orig:
            env["LD_LIBRARY_PATH"] = orig
        else:
            env.pop("LD_LIBRARY_PATH", None)
    return env


class MacOSClipboard:
    name = "macOS (pbcopy/pbpaste)"

    def read(self) -> str:
        proc = subprocess.run(
            ["pbpaste"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_SUBPROCESS_TIMEOUT,
            check=False,
        )
        if proc.returncode != 0:
            raise ClipboardError(proc.stderr.strip() or "pbpaste failed")
        return proc.stdout

    def write(self, text: str) -> None:
        proc = subprocess.run(
            ["pbcopy"],
            input=text,
            text=True,
            encoding="utf-8",
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=_SUBPROCESS_TIMEOUT,
            check=False,
        )
        if proc.returncode != 0:
            raise ClipboardError((proc.stderr or "").strip() or "pbcopy failed")

    def clear(self) -> None:
        self.write("")


@dataclass(frozen=True)
class LinuxCommandClipboard:
    name: str
    read_cmd: tuple[str, ...]
    write_cmd: tuple[str, ...]
    clear_cmd: tuple[str, ...] | None = None

    def read(self) -> str:
        proc = subprocess.run(
            list(self.read_cmd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_SUBPROCESS_TIMEOUT,
            env=_clean_subprocess_env(),
            check=False,
        )
        if proc.returncode != 0:
            # wl-paste and xclip return exit code 1 when the clipboard is empty or non-text
            stderr = (proc.stderr or "").lower()
            if (
                not proc.stdout
                and (
                    not stderr
                    or "nothing is copied" in stderr
                    or "no selection" in stderr
                    or "target string not available" in stderr
                    or "error: target" in stderr
                    or "clipboard" in stderr
                )
            ):
                return ""
            raise ClipboardError(proc.stderr.strip() or f"{self.read_cmd[0]} failed")
        return proc.stdout

    def write(self, text: str) -> None:
        # DEVNULL stdout/stderr prevents xclip/wl-copy background selection daemons from blocking
        proc = subprocess.run(
            list(self.write_cmd),
            input=text,
            text=True,
            encoding="utf-8",
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=_SUBPROCESS_TIMEOUT,
            env=_clean_subprocess_env(),
            check=False,
        )
        if proc.returncode != 0:
            raise ClipboardError(f"{self.write_cmd[0]} exited with status {proc.returncode}")

    def clear(self) -> None:
        if self.clear_cmd:
            proc = subprocess.run(
                list(self.clear_cmd),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=_SUBPROCESS_TIMEOUT,
                env=_clean_subprocess_env(),
                check=False,
            )
            if proc.returncode == 0:
                return
        self.write("")


class WindowsClipboard:
    """Native Win32 clipboard via ctypes (no PowerShell window flash, full Unicode)."""

    name = "Windows Win32 Clipboard"
    _CF_UNICODETEXT = 13
    _GMEM_MOVEABLE = 0x0002

    def _apis(self):
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        user32.OpenClipboard.argtypes = [ctypes.c_void_p]
        user32.OpenClipboard.restype = ctypes.c_int
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = ctypes.c_int
        user32.EmptyClipboard.argtypes = []
        user32.EmptyClipboard.restype = ctypes.c_int
        user32.IsClipboardFormatAvailable.argtypes = [ctypes.c_uint]
        user32.IsClipboardFormatAvailable.restype = ctypes.c_int
        user32.GetClipboardData.argtypes = [ctypes.c_uint]
        user32.GetClipboardData.restype = ctypes.c_void_p
        user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        user32.SetClipboardData.restype = ctypes.c_void_p

        kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.restype = ctypes.c_int
        kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
        kernel32.GlobalFree.restype = ctypes.c_void_p
        return user32, kernel32

    def _open(self, user32) -> None:
        for _ in range(4):
            if user32.OpenClipboard(None):
                return
            time.sleep(0.025)
        raise ClipboardError("Windows clipboard is currently locked by another app.")

    def read(self) -> str:
        user32, kernel32 = self._apis()
        self._open(user32)
        try:
            if not user32.IsClipboardFormatAvailable(self._CF_UNICODETEXT):
                return ""
            handle = user32.GetClipboardData(self._CF_UNICODETEXT)
            if not handle:
                return ""
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                return ctypes.wstring_at(ptr)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()

    def write(self, text: str) -> None:
        user32, kernel32 = self._apis()
        encoded = text.encode("utf-16-le") + b"\x00\x00"
        self._open(user32)
        try:
            user32.EmptyClipboard()
            hmem = kernel32.GlobalAlloc(self._GMEM_MOVEABLE, len(encoded))
            if not hmem:
                raise ClipboardError("Could not allocate clipboard memory.")
            ptr = kernel32.GlobalLock(hmem)
            if not ptr:
                kernel32.GlobalFree(hmem)
                raise ClipboardError("Could not lock clipboard memory.")
            try:
                ctypes.memmove(ptr, encoded, len(encoded))
            finally:
                kernel32.GlobalUnlock(hmem)
            if not user32.SetClipboardData(self._CF_UNICODETEXT, hmem):
                kernel32.GlobalFree(hmem)
                raise ClipboardError("SetClipboardData failed.")
        finally:
            user32.CloseClipboard()

    def clear(self) -> None:
        user32, _ = self._apis()
        self._open(user32)
        try:
            user32.EmptyClipboard()
        finally:
            user32.CloseClipboard()


def get_backend() -> ClipboardBackend | None:
    """Detect and return the native OS clipboard backend, or None if unavailable."""
    system = platform.system()
    if system == "Darwin":
        if shutil.which("pbpaste") and shutil.which("pbcopy"):
            return MacOSClipboard()
        return None

    if system == "Windows":
        if hasattr(ctypes, "windll"):
            return WindowsClipboard()
        return None

    if system == "Linux":
        wayland = bool(os.environ.get("WAYLAND_DISPLAY"))
        x11 = bool(os.environ.get("DISPLAY"))
        if not wayland and not x11:
            return None

        wl_paste, wl_copy = shutil.which("wl-paste"), shutil.which("wl-copy")
        xclip = shutil.which("xclip")
        xsel = shutil.which("xsel")

        wayland_backend = (
            LinuxCommandClipboard(
                name="Linux Wayland (wl-clipboard)",
                read_cmd=(wl_paste, "--no-newline"),
                write_cmd=(wl_copy,),
                clear_cmd=(wl_copy, "--clear"),
            )
            if wl_paste and wl_copy
            else None
        )
        xclip_backend = (
            LinuxCommandClipboard(
                name="Linux X11 (xclip)",
                read_cmd=(xclip, "-selection", "clipboard", "-o"),
                write_cmd=(xclip, "-selection", "clipboard", "-i"),
            )
            if xclip
            else None
        )
        xsel_backend = (
            LinuxCommandClipboard(
                name="Linux X11 (xsel)",
                read_cmd=(xsel, "--clipboard", "--output"),
                write_cmd=(xsel, "--clipboard", "--input"),
                clear_cmd=(xsel, "--clipboard", "--clear"),
            )
            if xsel
            else None
        )

        if wayland and wayland_backend:
            return wayland_backend
        if x11 and xclip_backend:
            return xclip_backend
        if x11 and xsel_backend:
            return xsel_backend
        return wayland_backend or xclip_backend or xsel_backend

    return None


def _classify_content(text: str) -> ContentKind:
    stripped = text.strip()
    if not stripped:
        return "empty"
    lines = stripped.splitlines()
    if len(lines) == 1:
        if _URL_RE.match(stripped):
            return "url"
        if _PATH_RE.match(stripped):
            return "path"
    if any(marker in stripped for marker in _CODE_MARKERS):
        return "code"
    if len(lines) >= 2 and ("{" in stripped and "}" in stripped):
        return "code"
    return "text"


def _build_clipboard_card(
    text: str,
    *,
    mode: Literal["read", "copied", "cleared", "transform"] = "read",
    backend_name: str = "",
    action_label: str = "",
    result: str = "",
) -> dict[str, Any]:
    raw = text or ""
    stripped = raw.strip()
    truncated = len(raw) > _MAX_CARD_CHARS
    preview = raw[:_MAX_CARD_CHARS] if truncated else raw
    words = len(stripped.split()) if stripped else 0
    lines = len(raw.splitlines()) if raw else 0
    return {
        "kind": "clipboard",
        "mode": mode,
        "content_kind": _classify_content(raw),
        "text": preview,
        "truncated": truncated,
        "char_count": len(raw),
        "word_count": words,
        "line_count": lines,
        "backend": backend_name,
        "action_label": action_label,
        "result": result,
    }


def _spoken_clipboard_summary(text: str) -> str:
    stripped = " ".join(text.split())
    if not stripped:
        return "Your clipboard is empty."
    kind = _classify_content(text)
    if kind == "url":
        parsed = urlparse(stripped if "://" in stripped else f"https://{stripped}")
        host = parsed.netloc or stripped
        return f"Your clipboard has a link to {host}."
    if len(stripped) <= 180:
        return f"Your clipboard says: {stripped}"
    words = len(stripped.split())
    snippet = stripped[:120].rsplit(" ", 1)[0]
    return f"Your clipboard has {words} words. It starts with: {snippet}..."


def _normalize_action(raw: str) -> tuple[str, str, str]:
    """Return (canonical_kind, badge_label, llm_instruction)."""
    low = raw.strip().lower()
    if any(k in low for k in ("note", "save")):
        return "save_note", "SAVED TO NOTE", ""
    if "summar" in low or "tldr" in low or "tl;dr" in low or "brief" in low:
        return (
            "summarize",
            "SUMMARY",
            "Summarize the following clipboard text clearly in 2 to 4 concise sentences in plain language.",
        )
    if "explain" in low or "what does" in low or "what is" in low:
        return (
            "explain",
            "EXPLANATION",
            "Explain the following clipboard text clearly and concisely in plain language.",
        )
    if "fix" in low or "grammar" in low or "proofread" in low or "spell" in low:
        return (
            "fix",
            "PROOFREAD",
            "Fix spelling, grammar, and clarity in the following clipboard text. Return only the corrected text.",
        )
    if "rewrite" in low or "rephrase" in low or "polish" in low or "improve" in low:
        return (
            "rewrite",
            "REWRITTEN",
            "Rewrite the following clipboard text to be clearer and more concise. Return only the rewritten text.",
        )
    if "bullet" in low or "list" in low or "key points" in low:
        return (
            "bullets",
            "KEY POINTS",
            "Extract the key points from the following clipboard text as short bullet points.",
        )
    if "translate" in low:
        return (
            "translate",
            "TRANSLATION",
            f"{raw.strip()}. Return only the translation.",
        )
    instruction = raw.strip() or "Summarize this clipboard text concisely."
    return "custom", "AI RESULT", instruction


def _unavailable_message() -> str:
    if platform.system() == "Linux":
        return "Clipboard access isn't available right now. On Linux, install wl-clipboard (Wayland) or xclip (X11)."
    return "Native clipboard access isn't available on this system."


class ClipboardTool:
    """Offline-first native clipboard tool with optional local LLM transforms."""

    def __init__(
        self,
        backend: ClipboardBackend | None,
        *,
        notes: Any = None,
        llm_transform: Callable[[str, str], str] | None = None,
    ) -> None:
        self._backend = backend
        self._notes = notes
        self._llm_transform = llm_transform

    @property
    def available(self) -> bool:
        return self._backend is not None

    @property
    def backend_name(self) -> str:
        return self._backend.name if self._backend is not None else "unavailable"

    def read_text(self) -> str:
        if self._backend is None:
            raise ClipboardError(_unavailable_message())
        return self._backend.read()

    def write_text(self, text: str) -> None:
        if self._backend is None:
            raise ClipboardError(_unavailable_message())
        self._backend.write(text)

    def clear_text(self) -> None:
        if self._backend is None:
            raise ClipboardError(_unavailable_message())
        self._backend.clear()

    def snapshot(self) -> dict[str, Any]:
        if self._backend is None:
            return {
                "available": False,
                "backend": "unavailable",
                "error": _unavailable_message(),
                "card": _build_clipboard_card("", mode="read", backend_name="unavailable"),
            }
        try:
            text = self._backend.read()
        except Exception as e:
            return {
                "available": True,
                "backend": self._backend.name,
                "error": str(e),
                "card": _build_clipboard_card("", mode="read", backend_name=self._backend.name),
            }
        return {
            "available": True,
            "backend": self._backend.name,
            "error": None,
            "card": _build_clipboard_card(text, mode="read", backend_name=self._backend.name),
        }

    def read_clipboard(self, _slots: dict[str, str]) -> ToolResult:
        if self._backend is None:
            return ToolResult(False, _unavailable_message())
        try:
            text = self._backend.read()
        except Exception as e:
            log.warning("clipboard read failed: %s", e)
            return ToolResult(False, f"I couldn't read the clipboard: {e}")

        card = _build_clipboard_card(text, mode="read", backend_name=self._backend.name)
        return ToolResult(True, _spoken_clipboard_summary(text), {"text": text, "card": card})

    def copy_text(self, slots: dict[str, str]) -> ToolResult:
        if self._backend is None:
            return ToolResult(False, _unavailable_message())
        text = slots.get("text", "").strip()
        if not text:
            return ToolResult(
                False,
                "What would you like me to copy to your clipboard?",
                follow_up=FollowUp("copy_text", "text"),
            )
        try:
            self._backend.write(text)
        except Exception as e:
            log.warning("clipboard write failed: %s", e)
            return ToolResult(False, f"I couldn't copy to the clipboard: {e}")

        card = _build_clipboard_card(text, mode="copied", backend_name=self._backend.name)
        return ToolResult(True, "Copied to your clipboard.", {"text": text, "card": card})

    def clear_clipboard(self, _slots: dict[str, str]) -> ToolResult:
        if self._backend is None:
            return ToolResult(False, _unavailable_message())
        try:
            self._backend.clear()
        except Exception as e:
            log.warning("clipboard clear failed: %s", e)
            return ToolResult(False, f"I couldn't clear the clipboard: {e}")

        card = _build_clipboard_card("", mode="cleared", backend_name=self._backend.name)
        return ToolResult(True, "Clipboard cleared.", {"card": card})

    def clipboard_action(self, slots: dict[str, str]) -> ToolResult:
        if self._backend is None:
            return ToolResult(False, _unavailable_message())
        raw_action = slots.get("action", "").strip() or "summarize"
        try:
            clip = self._backend.read()
        except Exception as e:
            log.warning("clipboard read failed: %s", e)
            return ToolResult(False, f"I couldn't read the clipboard: {e}")

        if not clip.strip():
            card = _build_clipboard_card("", mode="read", backend_name=self._backend.name)
            return ToolResult(False, "Your clipboard is empty, so there's nothing to work with.", {"card": card})

        kind, badge_label, instruction = _normalize_action(raw_action)
        if kind == "save_note":
            if self._notes is None:
                return ToolResult(False, "Quick Notes isn't available right now.")
            return self._notes.take_note({"text": clip.strip()})

        if self._llm_transform is None:
            card = _build_clipboard_card(clip, mode="read", backend_name=self._backend.name)
            return ToolResult(
                False,
                "Enable a local AI model (Ollama or LM Studio) in Settings to process clipboard text.",
                {"card": card},
            )

        trimmed = clip[:_MAX_LLM_CHARS]
        try:
            output = self._llm_transform(instruction, trimmed).strip()
        except Exception as e:
            log.warning("clipboard LLM transform failed: %s", e)
            card = _build_clipboard_card(clip, mode="read", backend_name=self._backend.name)
            return ToolResult(False, f"Couldn't process clipboard with local AI: {e}", {"card": card})

        if not output:
            return ToolResult(False, "The local AI model returned an empty response.")

        card = _build_clipboard_card(
            clip,
            mode="transform",
            backend_name=self._backend.name,
            action_label=badge_label,
            result=output,
        )
        return ToolResult(True, output, {"result": output, "card": card})
