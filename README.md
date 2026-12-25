# Pural

A local-first, privacy-preserving, Siri-like voice assistant in pure Python with a minimalist retro 80s Svelte 5 Web UI.

Runs **100% offline** after model download. Ships with a bundled **236 KB pure-NumPy Tiny Intent CNN** for natural command paraphrases with zero GPU or PyTorch required, and optionally hooks into **Ollama** or **LM Studio** on `localhost` (or your own LAN GPU) for open-ended conversation.

---

## Highlights

- **Two operating modes**
  - **Mode A (Rules + Tiny Intent CNN):** Fast deterministic rules run first, followed by a bundled **236 KB pure-NumPy 1D TextCNN** (`~97.4%` blind test accuracy, `<1 ms` CPU latency, zero ONNX/PyTorch deps) paired with deterministic slot extractors and multi-turn follow-up questions. Works on any CPU with zero GPU.
  - **Mode B (Rules + Tiny Intent CNN + Local LLM):** Rules and the offline Intent CNN handle tool commands locally in `<1 ms`; unmatched utterances and open chat route via structured JSON output + evidence gates through **Ollama** (`:11434`) or **LM Studio** (`:1234`).
- **Five ways to run**
  - Text CLI (`python -m assistant`)
  - Push-to-talk (`--voice`)
  - Always-listening wake word (`--wake`)
  - Localhost Web UI + WebSocket API (`--ui` at `http://127.0.0.1:8765`) with push-to-talk, wake-word toggle, interrupt/stop-speaking (`Esc` or `[■]`), `/` quick-focus shortcut, Intent CNN toggle & confidence slider, live diagnostics, and settings hot-reload
  - **Native Desktop App (Tauri v2):** system tray on macOS/Windows/XFCE/KDE, native GNOME Wayland/X11 shortcut (`Control+Shift+Space`, customizable in Settings) + single-instance toggle, and rich retro chat cards (**Weather**, **Dictionary**, **Music**, **System Status**, and **Live Timer**)
- **Pluggable offline speech stack**
  - **VAD:** Silero VAD (ONNX Runtime, no PyTorch)
  - **Wake word:** openWakeWord (`hey_jarvis` out of the box)
  - **STT:** Faster-Whisper (`whisper`) or Moonshine Voice (`moonshine`)
  - **TTS:** Piper (`piper`), Phonon 31M (`phonon`), Supertonic 3 (`supertonic`), or Kokoro 82M (`kokoro`)
- **15 built-in tools** — verified across Linux, macOS (Apple Silicon), and Windows

---

## Quick Start

### 1. Prerequisites

- **Python 3.11+** and **[uv](https://docs.astral.sh/uv/)** (recommended) or `pip`
- **PortAudio** for microphone & speaker I/O:
  - **Debian / Ubuntu / MX Linux:** `sudo apt install portaudio19-dev libasound2-dev`
  - **Arch Linux:** `sudo pacman -S portaudio`
  - **macOS (Apple Silicon / Intel):** `brew install portaudio`
  - **NixOS / Nix:** `nix develop` (uses [flake.nix](flake.nix))
- **Optional (to build the Web UI from source):** [Bun](https://bun.sh/) (`>= 1.1`)
- **Optional (for Mode B LLM):** [Ollama](https://ollama.com/) (`ollama pull llama3.2`) or [LM Studio](https://lmstudio.ai/) with its local server enabled

### 2. Install & Download Models

```bash
git clone https://github.com/Timebom/pural.git
cd pural

# Install Python environment
uv sync

# Build the retro Svelte 5 Web UI (needed once for --ui)
bun install --cwd ui && bun run --cwd ui build

# Download core offline models (Silero VAD, Piper default voice, openWakeWord)
uv run assistant --download-models
# Or choose specific models / download everything / check what is cached:
# uv run assistant --download-models vad piper wake whisper moonshine
# uv run assistant --download-models all
uv run assistant --download-models list
```

### 3. Verify Your Setup

```bash
uv run assistant --status
```

This runs read-only diagnostics across your OS, audio devices, VAD/STT/TTS/wake models, local LLM server, and all 13 tools.

### 4. Run Pural

```bash
uv run assistant                         # Text CLI
uv run assistant --voice                 # Push-to-talk
uv run assistant --wake                  # Always-listening wake word
uv run assistant --ui                    # Localhost Web UI at http://127.0.0.1:8765

# Switch engines for a single run without editing config.yaml:
uv run assistant --list-engines
uv run assistant --ui --stt moonshine --tts supertonic --verbose
uv run assistant --factory-defaults      # Force default Whisper + Piper
```

---

## Tools (15 Built-In)

| Tool | Example Commands | Platform Support |
|---|---|---|
| **App Launcher** | `"open firefox"`, `"launch vs code"`, `"open an app"` (follow-up) | Linux (XDG `.desktop` / Flatpak), macOS (`.app` bundles), Windows (Start Menu `.lnk` + Store apps) |
| **Time & Date** | `"what time is it"`, `"what's today's date"` | Linux, macOS, Windows |
| **Timers** | `"set a timer for 5 minutes"`, `"how much time is left"`, `"cancel my timer"` | Linux, macOS, Windows |
| **Reminders** | `"remind me to call mom tomorrow at 9"`, `"what are my reminders"` | Linux, macOS, Windows (`~/.assistant/reminders.json`) |
| **Alarms** | `"wake me up at 7 am every weekday"`, `"cancel my 7 am alarm"` | Linux, macOS, Windows (shared store + repeat) |
| **Calendar View** | `"what's on my calendar tomorrow"`, `"what's my next event"` | Linux, macOS, Windows (local `.ics` files in `~/.assistant/calendars`) |
| **Music Control** | `"play music"`, `"pause"`, `"next song"`, `"what's playing"` | Linux (`playerctl` or `dbus-send` MPRIS), macOS (`osascript` Music/Spotify), Windows (SMTC / media keys) |
| **System Volume** | `"set volume to 50"`, `"turn it up"`, `"quieter"`, `"mute"`, `"unmute"` | Linux (`pactl`/`amixer`), macOS (`osascript`), Windows (`pycaw`/PowerShell) |
| **System Status** | `"how's my battery"`, `"my cpu usage"`, `"system status"` | Linux, macOS, Windows (`psutil`) |
| **Calculator** | `"what's 12 times 3"`, `"two to the power of ten"` | Linux, macOS, Windows (safe AST parser) |
| **Jokes** | `"tell me a joke"` | Linux, macOS, Windows |
| **Power** | `"suspend"`, `"shut down the computer"` (strict confirmation + `dry_run`) | Linux (`systemctl`/`loginctl`), macOS (`osascript`/`pmset`), Windows |
| **Weather** *(optional)* | `"weather in Mumbai"`, `"will it rain tomorrow"` | Open-Meteo (disabled when `tools.online: false`) |
| **Web Search** *(optional)* | `"search for python asyncio"` (explicit commands only) | DuckDuckGo via `ddgs` (disabled when `tools.online: false`) |
| **Dictionary** *(optional)* | `"define serendipity"`, `"meaning of love"`, `"what does ephemeral mean"` | Free Dictionary API (`dictionaryapi.dev`, disabled when `tools.online: false`) |

---

## Configuration

Pural loads `~/.assistant/config.yaml` by default (or pass `--config path/to/config.yaml`). See [src/config.yaml](src/config.yaml) for a reference file.

You can also edit and hot-reload settings directly from the Web UI (`☰` → **Settings** → **SAVE & RELOAD**), including scanning live model IDs from Ollama or LM Studio.

Key sections:
- `audio`: `input_device` (`null` = system default)
- `vad`: `path`, `threshold`, `command_silence`, `answer_silence`, `wait_seconds`, `max_seconds`
- `wake`: `phrase`, `threshold`, `cooldown_seconds`
- `stt`: `engine` (`whisper` | `moonshine`), Whisper `model`/`download_root`/`device`/`compute_type`, `moonshine.model`/`download_root`
- `tts`: `engine` (`piper` | `phonon` | `supertonic` | `kokoro`), Piper `path`, plus nested engine settings
- `intent_cnn`: `enabled` (`true`), `path` (`null` = bundled 236 KB int8 `.npz`), `threshold` (`0.75`), `feedback_enabled` (`false` — opt-in RAM-only session log of missed/borderline phrases for developers/testers)
- `llm`: `enabled`, `backend` (`ollama` | `lmstudio`), `host`, `model`, `temperature`, `history_turns`
- `tools`: `online`, `weather`, `search`, `reminders.path`, `calendar.path`, `power.enabled`/`dry_run`
- `shortcuts`: `toggle_window` (`Control+Shift+Space` across Linux, macOS, and Windows; leave blank to disable)

---

## Privacy Guarantees

- Core voice pipeline (VAD, wake word, STT, rules, Tiny Intent CNN, tools, TTS) makes **zero network calls** once models are downloaded.
- The Web UI server binds strictly to `127.0.0.1` with CORS restricted to `localhost` / `127.0.0.1`.
- Online tools (`get_weather`, `web_search`) are completely switchable via `tools.online: false`, and web search is never used as an automatic fallback for unrecognized speech.
- Destructive power commands (`shutdown`, `suspend`) are strictly rules-only (excluded from both the Tiny Intent CNN and the LLM router), require explicit confirmation, warn about pending alarms/reminders, and support `tools.power.dry_run: true`.

---

## Architecture

```
Microphone -> Silero VAD -> openWakeWord (optional) -> Record until silence -> STT (Whisper / Moonshine)
    -> AssistantController -> Conversation -> ChainEngine(Rules -> TinyCNN -> Ollama / LM Studio) -> Dispatcher -> Tool
    -> Speaker (Piper / Phonon / Supertonic / Kokoro, chunked interruptible playback) -> Speakers

CLI (__main__.py)  \
                    +--> AssistantController (shared events, AudioGate, ToolRuntime)
Web UI (server.py) /       ^-- Svelte 5 + TypeScript + Tailwind CSS v4 (ui/)
```

---

## Testing, Training & Packaging

```bash
# Offline unit test suite (no mic, models, or internet required)
uv run pytest -q

# Live LLM router scoreboard (requires running Ollama or LM Studio)
uv run pytest -m live -s
VA_LIVE_BACKEND=lmstudio uv run pytest -m live -s

# Retrain & export the <1 MB pure-NumPy Tiny Intent CNN (no PyTorch required)
uv run python training/intent_cnn/train.py --check-grads
uv run python training/intent_cnn/train.py

# Frontend type-check and production bundle
bun run --cwd ui check && bun run --cwd ui build

# Native Desktop Tray App (Tauri v2 — system tray, close-to-tray, global hotkey Control+Shift+Space)
# Linux prerequisite (Debian/Ubuntu):
#   sudo apt install libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev patchelf
# macOS / Windows: only Rust + Bun required.
bun install --cwd ui
bun run --cwd ui tauri dev        # launches desktop window + auto-starts Pural backend
bun run --cwd ui tauri build      # builds native .deb/.rpm/.dmg/.msi/.exe installer

# Build all-in-one native desktop installers (embeds PyInstaller backend inside Tauri v2):
# Linux / macOS -> dist/desktop/*.deb, *.rpm, *.dmg (+ .sha256)
./scripts/package_desktop.sh
# Optional (Linux): repackage the built .deb into an AppImage -> dist/desktop/*.AppImage (+ .sha256)
./scripts/package_appimage.sh
# Windows (PowerShell) -> dist\desktop\*.exe, *.msi (+ .sha256)
.\scripts\package_desktop.ps1

# Or build standalone portable CLI / Web UI bundles only:
# Linux / macOS -> dist/pural-<version>-<os>-<arch>.tar.gz (+ .sha256)
./scripts/package.sh
# Windows (PowerShell) -> dist\pural-<version>-windows-<arch>.zip (+ .sha256)
.\scripts\package.ps1
```

Portable bundles keep large model weights separate — on a fresh target machine, extract the archive and run `./pural --download-models` (or `./pural --download-models all`) once. No separate Python installation is required.

---

## License

[Apache-2.0](LICENSE)
