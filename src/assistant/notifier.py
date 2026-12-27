"""Zero-dependency cross-platform native OS desktop notifications for Pural."""

import logging
import os
import platform
import shutil
import subprocess
import sys

log = logging.getLogger(__name__)


def _clean_subprocess_env() -> dict[str, str]:
    """Restore original LD_LIBRARY_PATH in PyInstaller bundles for system CLI tools."""
    env = dict(os.environ)
    if getattr(sys, "_MEIPASS", None):
        orig = env.get("LD_LIBRARY_PATH_ORIG")
        if orig:
            env["LD_LIBRARY_PATH"] = orig
        else:
            env.pop("LD_LIBRARY_PATH", None)
    return env


def notification_title_for(message: str) -> str:
    """Pick a concise notification title matching the announcement kind."""
    low = message.strip().lower()
    if "timer" in low:
        return "Pural · Timer"
    if "alarm" in low:
        return "Pural · Alarm"
    if "reminder" in low:
        return "Pural · Reminder"
    return "Pural"


def send_notification(title: str, message: str) -> bool:
    """Send a native OS desktop notification. Never raises; returns True on success."""
    clean_title = (title or "Pural").strip()
    clean_body = (message or "").strip()
    if not clean_body:
        return False

    system = platform.system()
    try:
        if system == "Linux":
            if not shutil.which("notify-send"):
                log.debug("notify-send not available on Linux; skipping OS notification")
                return False
            proc = subprocess.run(
                [
                    "notify-send",
                    "-a",
                    "Pural",
                    "-u",
                    "normal",
                    clean_title,
                    clean_body,
                ],
                capture_output=True,
                text=True,
                timeout=5,
                env=_clean_subprocess_env(),
                check=False,
            )
            return proc.returncode == 0

        if system == "Darwin":
            script = (
                "on run argv\n"
                "  display notification (item 2 of argv) with title (item 1 of argv)\n"
                "end run"
            )
            proc = subprocess.run(
                ["osascript", "-e", script, clean_title, clean_body],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            return proc.returncode == 0

        if system == "Windows":
            ps_script = (
                "$title = $env:PURAL_NOTIF_TITLE; "
                "$body = $env:PURAL_NOTIF_BODY; "
                "try { "
                "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null; "
                "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null; "
                "$xml = [Windows.Data.Xml.Dom.XmlDocument]::new(); "
                "$escT = [System.Security.SecurityElement]::Escape($title); "
                "$escB = [System.Security.SecurityElement]::Escape($body); "
                "$xml.LoadXml(\"<toast><visual><binding template='ToastText02'><text id='1'>$escT</text><text id='2'>$escB</text></binding></visual></toast>\"); "
                "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml); "
                "$appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'; "
                "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast); "
                "exit 0 "
                "} catch { "
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$n = New-Object System.Windows.Forms.NotifyIcon; "
                "$n.Icon = [System.Drawing.SystemIcons]::Information; "
                "$n.Visible = $true; "
                "$n.ShowBalloonTip(5000, $title, $body, [System.Windows.Forms.ToolTipIcon]::Info); "
                "Start-Sleep -Milliseconds 300; "
                "$n.Dispose(); "
                "exit 0 "
                "}"
            )
            env = dict(os.environ, PURAL_NOTIF_TITLE=clean_title, PURAL_NOTIF_BODY=clean_body)
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=8,
                env=env,
                creationflags=creationflags,
                check=False,
            )
            return proc.returncode == 0
    except Exception as e:
        log.debug("desktop notification failed: %s", e)
        return False

    return False
