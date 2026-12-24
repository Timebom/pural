import importlib.util
import platform
import re
import shutil
import subprocess
from typing import Protocol

from assistant.core.parsing import parse_number
from assistant.interfaces import FollowUp, ToolResult

STEP = 10

_WIN_AUDIO_CS = """
using System;
using System.Runtime.InteropServices;

[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface PuralIAudioEndpointVolume {
    int NotImpl1();
    int NotImpl2();
    int NotImpl3();
    int NotImpl4();
    int SetMasterVolumeLevelScalar(float fLevel, Guid pguidEventContext);
    int NotImpl5();
    int GetMasterVolumeLevelScalar(out float pfLevel);
}

[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface PuralIMMDevice {
    int Activate(ref Guid id, uint clsCtx, IntPtr pActivationParams, out PuralIAudioEndpointVolume ppInterface);
}

[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface PuralIMMDeviceEnumerator {
    int NotImpl1();
    int GetDefaultAudioEndpoint(int dataFlow, int role, out PuralIMMDevice ppEndpoint);
}

public class PuralAudio {
    private static PuralIAudioEndpointVolume GetEndpoint() {
        Type t = Type.GetTypeFromCLSID(new Guid("BCDE0395-E52F-467C-8E3D-C4579291692E"));
        var enumerator = (PuralIMMDeviceEnumerator)Activator.CreateInstance(t);
        PuralIMMDevice device;
        Marshal.ThrowExceptionForHR(enumerator.GetDefaultAudioEndpoint(0, 1, out device));
        Guid iid = typeof(PuralIAudioEndpointVolume).GUID;
        PuralIAudioEndpointVolume vol;
        Marshal.ThrowExceptionForHR(device.Activate(ref iid, 23, IntPtr.Zero, out vol));
        return vol;
    }

    public static int Get() {
        float level;
        Marshal.ThrowExceptionForHR(GetEndpoint().GetMasterVolumeLevelScalar(out level));
        return (int)Math.Round(level * 100.0f);
    }

    public static void Set(float scalar) {
        Marshal.ThrowExceptionForHR(GetEndpoint().SetMasterVolumeLevelScalar(scalar, Guid.Empty));
    }
}
"""


class VolumeBackend(Protocol):
    def get(self) -> int: ...
    def set(self, level: int) -> None: ...


def _run(cmd: list[str], timeout: float = 5.0) -> str:
    kwargs: dict = {"capture_output": True, "text": True, "check": True, "timeout": timeout}
    no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if no_window:
        kwargs["creationflags"] = no_window
    return subprocess.run(cmd, **kwargs).stdout


class PactlBackend:
    """Linux with PulseAudio or PipeWire (pactl works on both)."""

    def get(self) -> int:
        out = _run(["pactl", "get-sink-volume", "@DEFAULT_SINK@"])
        match = re.search(r"(\d+)%", out)
        if not match:
            raise RuntimeError("could not read volume")
        return int(match.group(1))

    def set(self, level: int) -> None:
        _run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{level}%"])


class AmixerBackend:
    """Linux ALSA fallback."""

    def get(self) -> int:
        match = re.search(r"\[(\d+)%\]", _run(["amixer", "get", "Master"]))
        if not match:
            raise RuntimeError("could not read volume")
        return int(match.group(1))

    def set(self, level: int) -> None:
        _run(["amixer", "set", "Master", f"{level}%"])


class MacBackend:
    def get(self) -> int:
        return int(_run(["osascript", "-e", "output volume of (get volume settings)"]))

    def set(self, level: int) -> None:
        _run(["osascript", "-e", f"set volume output volume {level}"])


class PycawVolumeBackend:
    """Windows Core Audio via pycaw (fast, in-process, thread-safe COM init)."""

    @staticmethod
    def _endpoint():
        from ctypes import POINTER, cast

        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

        speakers = AudioUtilities.GetSpeakers()
        if speakers is None:
            raise RuntimeError("no default audio output device")
        if hasattr(speakers, "EndpointVolume"):
            return speakers.EndpointVolume
        interface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return cast(interface, POINTER(IAudioEndpointVolume))

    def _with_com(self, fn):
        import comtypes

        comtypes.CoInitialize()
        try:
            return fn(self._endpoint())
        finally:
            comtypes.CoUninitialize()

    def get(self) -> int:
        return self._with_com(lambda ep: round(float(ep.GetMasterVolumeLevelScalar()) * 100))

    def set(self, level: int) -> None:
        scalar = max(0.0, min(1.0, level / 100.0))
        self._with_com(lambda ep: ep.SetMasterVolumeLevelScalar(scalar, None))


class PowerShellVolumeBackend:
    """Zero-dependency Windows fallback using built-in PowerShell + Core Audio COM."""

    def __init__(self, shell: str = "powershell") -> None:
        self._shell = shell

    def _ps(self, action: str) -> str:
        script = f"Add-Type -TypeDefinition @'\n{_WIN_AUDIO_CS}\n'@\n{action}"
        return _run([self._shell, "-NoProfile", "-NonInteractive", "-Command", script], timeout=10.0)

    def get(self) -> int:
        out = self._ps("[PuralAudio]::Get()").strip()
        return int(out)

    def set(self, level: int) -> None:
        scalar = max(0.0, min(1.0, level / 100.0))
        self._ps(f"[PuralAudio]::Set({scalar:.4f}f)")


def get_backend() -> VolumeBackend | None:
    """Pick a backend for this OS, or None if nothing usable is installed."""
    system = platform.system()
    if system == "Linux":
        if shutil.which("pactl"):
            return PactlBackend()
        if shutil.which("amixer"):
            return AmixerBackend()
    elif system == "Darwin":
        return MacBackend()
    elif system == "Windows":
        if importlib.util.find_spec("pycaw") is not None:
            return PycawVolumeBackend()
        shell = shutil.which("powershell") or shutil.which("pwsh")
        if shell:
            return PowerShellVolumeBackend(shell)
    return None


class VolumeControl:
    def __init__(self, backend: VolumeBackend | None) -> None:
        self._backend = backend
        self._pre_mute_level: int | None = None

    def _change(self, compute) -> ToolResult:
        if self._backend is None:
            return ToolResult(False, "I can't control the volume on this system yet.")
        try:
            level = max(0, min(100, compute(self._backend)))
            self._backend.set(level)
        except (subprocess.SubprocessError, RuntimeError, OSError, ValueError):
            return ToolResult(False, "Sorry, I couldn't change the volume.")
        return ToolResult(True, f"Volume {level} percent.", {"level": level})

    def set_volume(self, slots: dict[str, str]) -> ToolResult:
        level = parse_number(slots.get("level", ""))
        if level is None:
            return ToolResult(False, "What volume level?",
                follow_up=FollowUp("set_volume", "level"))
        return self._change(lambda b: level)

    def volume_up(self, slots: dict[str, str]) -> ToolResult:
        return self._change(lambda b: b.get() + STEP)

    def volume_down(self, slots: dict[str, str]) -> ToolResult:
        return self._change(lambda b: b.get() - STEP)

    def mute_volume(self, slots: dict[str, str]) -> ToolResult:
        if self._backend is None:
            return ToolResult(False, "I can't control the volume on this system yet.")
        action = slots.get("action", "mute").strip().lower()
        try:
            if action == "unmute":
                target = self._pre_mute_level if self._pre_mute_level else 50
                self._backend.set(target)
                self._pre_mute_level = None
                return ToolResult(True, f"Volume unmuted to {target} percent.", {"level": target})
            current = self._backend.get()
            if current > 0:
                self._pre_mute_level = current
            self._backend.set(0)
        except (subprocess.SubprocessError, RuntimeError, OSError, ValueError):
            return ToolResult(False, "Sorry, I couldn't change the volume.")
        return ToolResult(True, "Volume muted.", {"level": 0})
