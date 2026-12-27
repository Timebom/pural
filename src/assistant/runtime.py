import logging
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from itertools import islice

from assistant.audio import frames
from assistant.config import ToolsSettings
from assistant.core.dispatcher import Dispatcher
from assistant.interfaces import STT, ToolResult
from assistant.tools import calculator, chat, clock, fun
from assistant.tools.apps import AppLauncher
from assistant.tools.apps import get_backend as get_app_backend
from assistant.tools.calendar import CalendarView
from assistant.tools.clipboard import ClipboardTool
from assistant.tools.clipboard import get_backend as get_clipboard_backend
from assistant.tools.dictionary import DictionaryTool
from assistant.tools.files import FileFinder
from assistant.tools.music import MusicControl
from assistant.tools.music import get_backend as get_music_backend
from assistant.tools.notes import NotesStore
from assistant.tools.power import PowerControl
from assistant.tools.power import get_backend as get_power_backend
from assistant.tools.reminders import ReminderService
from assistant.tools.search import WebSearch
from assistant.tools.system_status import SystemStatus
from assistant.tools.timer import TimerManager
from assistant.tools.volume import VolumeControl, get_backend
from assistant.tools.weather import WeatherTool
from assistant.vad import SileroVAD, record_until_silence
from assistant.wakeword import WakeWordDetector, wait_for_wakeword

SETTLE_FRAMES = 3

log = logging.getLogger(__name__)


@dataclass
class ToolRuntime:
    """Owns the dispatcher plus long-lived tool services so they can be shut down cleanly."""

    dispatcher: Dispatcher
    timers: TimerManager
    reminders: ReminderService
    notes: NotesStore | None = None
    files: FileFinder | None = None
    clipboard: ClipboardTool | None = None

    def close(self) -> None:
        self.timers.cancel_all()
        self.reminders.stop()


def build_runtime(
    notify: Callable[[str], None],
    tools_cfg: ToolsSettings | None = None,
    *,
    llm_transform: Callable[[str, str], str] | None = None,
) -> ToolRuntime:
    cfg = tools_cfg or ToolsSettings()
    d = Dispatcher()
    timers = TimerManager(on_fire=notify)
    volume = VolumeControl(get_backend())
    music = MusicControl(get_music_backend())
    apps = AppLauncher(get_app_backend())
    calendar = CalendarView(cfg.calendar.path.expanduser())
    notes = NotesStore(cfg.notes.path.expanduser())
    files = FileFinder(
        cfg.files.roots,
        max_depth=cfg.files.max_depth,
        max_results=cfg.files.max_results,
    )
    clipboard = ClipboardTool(
        get_clipboard_backend(),
        notes=notes,
        llm_transform=llm_transform,
    )
    reminders = ReminderService(cfg.reminders.path.expanduser(), on_fire=notify)
    reminders.start()
    power = PowerControl(
        get_power_backend(),
        warning=reminders.pending_summary,
        notify=notify,
        enabled=cfg.power.enabled,
        dry_run=cfg.power.dry_run
    )
    d.register("get_time", clock.get_time)
    d.register("get_date", clock.get_date)
    d.register("set_timer", timers.set_timer)
    d.register("list_timers", timers.list_timers)
    d.register("cancel_timer", timers.cancel_timer)
    d.register("calculate", calculator.calculate)
    d.register("tell_joke", fun.tell_joke)
    d.register("set_volume", volume.set_volume)
    d.register("volume_up", volume.volume_up)
    d.register("volume_down", volume.volume_down)
    d.register("mute_volume", volume.mute_volume)
    d.register("chat_reply", chat.chat_reply)
    d.register("set_reminder", reminders.set_reminder)
    d.register("list_reminders", reminders.list_reminders)
    d.register("delete_reminder", reminders.delete_reminder)
    d.register("set_alarm", reminders.set_alarm)
    d.register("list_alarms", reminders.list_alarms)
    d.register("cancel_alarm", reminders.cancel_alarm)
    d.register("system_status", SystemStatus().system_status)
    d.register("shutdown", power.shutdown)
    d.register("suspend", power.suspend)
    d.register("play_music", music.play_music)
    d.register("pause_music", music.pause_music)
    d.register("next_track", music.next_track)
    d.register("previous_track", music.previous_track)
    d.register("now_playing", music.now_playing)
    d.register("get_calendar", calendar.get_calendar)
    d.register("open_app", apps.open_app)
    d.register("take_note", notes.take_note)
    d.register("list_notes", notes.list_notes)
    d.register("delete_note", notes.delete_note)
    d.register("find_files", files.find_files)
    d.register("open_folder", files.open_folder)
    d.register("read_clipboard", clipboard.read_clipboard)
    d.register("copy_text", clipboard.copy_text)
    d.register("clear_clipboard", clipboard.clear_clipboard)
    d.register("clipboard_action", clipboard.clipboard_action)
    if cfg.online:
        weather = WeatherTool(cfg.weather.default_location, cfg.weather.timeout)
        search = WebSearch(cfg.search.region, cfg.search.backend,
            cfg.search.max_results, cfg.search.timeout)
        dictionary = DictionaryTool()
        d.register("get_weather", weather.get_weather)
        d.register("web_search", search.web_search)
        d.register("define_word", dictionary.define_word)
    else:
        def offline(slots: dict[str, str]) -> ToolResult:
            return ToolResult(False, "Online tools are turned off in my settings.")
        d.register("get_weather", offline)
        d.register("web_search", offline)
        d.register("define_word", offline)
    return ToolRuntime(
        dispatcher=d,
        timers=timers,
        reminders=reminders,
        notes=notes,
        files=files,
        clipboard=clipboard,
    )


def build_dispatcher(notify: Callable[[str], None], tools_cfg: ToolsSettings | None = None) -> Dispatcher:
    return build_runtime(notify, tools_cfg).dispatcher


def _transcribe(clip, stt: STT) -> str:
    start = time.perf_counter()
    text = stt.transcribe(clip)
    log.info("transcribed %.1f seconds of audio in %.2f seconds: %r",
        len(clip) / 16_000, time.perf_counter() - start, text)
    return text


def listen_once(vad: SileroVAD, stt: STT, device: int | None = None, **record_opts) -> str:
    """Capture one utterance now. A longer silence_seconds tolerates thinking pauses."""
    with closing(frames(device)) as source:
        clip = record_until_silence(vad, source, **record_opts)
    return "" if clip is None else _transcribe(clip, stt)


def wake_turn(
    detector: WakeWordDetector,
    vad: SileroVAD,
    stt: STT,
    on_wake: Callable[[], None],
    device: int | None = None,
    interrupt: Callable[[], bool] | None = None,
    **record_opts
) -> str:
    """Block until the wake phrase (or until interrupt() turns true), then capture one
    command on the same mic stream. Returns '' if interrupted or nobody spoke."""
    detector.reset()
    with closing(frames(device)) as source:
        if not wait_for_wakeword(detector, source, interrupt):
            return ""
        on_wake()
        for _ in islice(source, SETTLE_FRAMES): # drop chime echo + tail of the wake word
            pass
        clip = record_until_silence(vad, source, **record_opts)
    return "" if clip is None else _transcribe(clip, stt)
