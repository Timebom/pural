# Pural

A local-first, privacy-preserving, Siri-like desktop & voice assistant in pure Python with a minimalist retro 80s Svelte 5 UI wrapped in a native **Tauri v2** desktop app.

Runs **100% offline** after model download. Ships with a bundled **236 KB pure-NumPy Tiny Intent CNN** for natural command paraphrases with zero GPU or PyTorch required, and optionally hooks into **Ollama** or **LM Studio** on `localhost` (or your own LAN GPU) for open-ended conversation.

<p align="center">
  <img src="docs/screenshots/home-dark.png" alt="Pural Retro Desktop Home Screen" width="760" />
</p>

---

## Showcase

| Weather Card (Animated Pixel Art) | Dictionary Card (Audio Pronunciation) |
| :---: | :---: |
| ![Weather Card](docs/screenshots/weather-card.png) | ![Dictionary Card](docs/screenshots/dictionary-card.png) |

| System Status, Live Timer & Music Cards | Single-Row Tabbed Settings Drawer |
| :---: | :---: |
| ![Rich Retro Cards](docs/screenshots/rich-cards.png) | ![Settings Drawer](docs/screenshots/settings-drawer.png) |

<p align="center">
  <strong>First-Run Welcome Guide — Built-In Voice Preview &amp; Model Picker</strong><br />
  <img src="docs/screenshots/welcome-guide.png" alt="First-Run Welcome Guide" width="720" />
</p>

---

## Highlights

- **Native Cross-Platform Desktop App (Tauri v2)**
  - All-in-one installers for **Linux** (`.deb`, `.rpm`, `.AppImage`), **macOS** (`.dmg`), and **Windows** (`.msi`, `.exe`) — embeds the backend automatically with zero separate Python installation required.
  - System tray on macOS, Windows, XFCE, and KDE; native GNOME Wayland/X11 global shortcut + single-instance toggle; unified **`Control+Shift+Space`** Show/Hide hotkey (customizable in Settings); `/` quick-focus; `Ctrl+Q` / `QUIT` to exit cleanly.
- **First-Run Welcome Guide & Tabbed Retro UI**
  - **5-step Onboarding Wizard** on first launch with **built-in native-rate voice previews** for all 4 TTS engines, approximate download sizes, recommended picks (**Kokoro** + **Whisper**), privacy controls, hotkey setup, and clickable starter commands (replayable anytime from `SETTINGS`).
  - **Single-row tabbed drawer** (`SETTINGS`, `STATUS`, `AI & INTENT`, `VOICE`, `MODELS`, `TOOLS`, `KEYS`, `QUIT`) with Light & Dark retro palettes, custom voice dropdowns, and a configurable **Models Directory** (defaults to `~/.assistant/models`) with one-click in-app model downloads.
  - **5 Rich Retro Chat Cards:** Animated pixel-art **Weather Card**, **Dictionary Card** (with backend MP3 + TTS pronunciation), interactive **Music Card**, **System Status Card**, and live countdown **Timer Card**.
- **Two Operating Modes**
  - **Mode A (Rules + Tiny Intent CNN):** Fast deterministic rules run first, followed by a bundled **236 KB pure-NumPy 1D TextCNN** (`~97.4%` blind test accuracy, `<1 ms` CPU latency, zero ONNX/PyTorch deps) paired with deterministic slot extractors and multi-turn follow-up questions.
  - **Mode B (Rules + Tiny Intent CNN + Local LLM):** Rules and the offline Intent CNN handle tool commands locally in `<1 ms`; unmatched utterances and open chat route via structured JSON output + evidence gates through **Ollama** (`:11434`) or **LM Studio** (`:1234`).
- **Five Ways to Run**
  - Native Desktop App (Tauri v2)
  - Localhost Web UI + WebSocket API (`--ui` at `http://127.0.0.1:8765`)
  - Text CLI (`python -m assistant`)
  - Push-to-talk (`--voice`)
  - Always-listening wake word (`--wake`)
- **Pluggable Offline Speech Stack**
  - **VAD:** Silero VAD (`~2.3 MB`, ONNX Runtime, no PyTorch)
  - **Wake word:** openWakeWord (`hey_jarvis` out of the box)
  - **STT:** Faster-Whisper (`whisper`, ~142 MB, *recommended*) or Moonshine Voice (`moonshine`, ~137 MB)
  - **TTS:** Kokoro 82M (`kokoro`, ~338 MB, *recommended*), Piper (`piper`, ~61 MB), Phonon 31M (`phonon`, ~65 MB), or Supertonic 3 (`supertonic`, ~383 MB)
- **15 Built-In Tools** — verified across Linux, macOS (Apple Silicon), and Windows

---

## Quick Start

### Option A: Download Prebuilt Desktop App (Recommended)

Grab the latest **`v1.5.0`** installer from [GitHub Releases](https://github.com/Timebom/pural/releases):

- **Linux (Debian / Ubuntu / MX / Mint):** `Pural_1.5.0_amd64.deb`
- **Linux (Fedora / RHEL / openSUSE):** `Pural-1.5.0-1.x86_64.rpm`
- **Linux (Portable AppImage):** `Pural_1.5.0_amd64.AppImage`
- **macOS (Apple Silicon):** `Pural_1.5.0_aarch64.dmg`
- **Windows (`x86_64`):** `Pural_1.5.0_x64-setup.exe` or `Pural_1.5.0_x64_en-US.msi`
- **Portable CLI / Web UI Archives:** `.tar.gz` (Linux / macOS) and `.zip` (Windows)

On first launch, Pural's **Welcome Guide** lets you audition all 4 voices offline, choose your Models Directory (default: `~/.assistant/models`), and download your chosen models right inside the app.

---

### Option B: Run from Source

#### 1. Prerequisites

- **Python 3.11+** and **[uv](https://docs.astral.sh/uv/)** (recommended) or `pip`
- **PortAudio** for microphone & speaker I/O:
  - **Debian / Ubuntu / MX Linux:** `sudo apt install portaudio19-dev libasound2-dev`
  - **Arch Linux:** `sudo pacman -S portaudio`
  - **macOS (Apple Silicon / Intel):** `brew install portaudio`
  - **NixOS / Nix:** `nix develop` (uses [flake.nix](flake.nix))
- **Optional (to build the Web UI / Desktop App from source):** [Bun](https://bun.sh/) (`>= 1.1`) and [Rust](https://rustup.rs/)
- **Optional (for Mode B LLM):** [Ollama](https://ollama.com/) (`ollama pull llama3.2`) or [LM Studio](https://lmstudio.ai/) with its local server enabled

#### 2. Install & Download Models

```bash
git clone https://github.com/Timebom/pural.git
cd pural

# Install Python environment
uv sync

# Build the retro Svelte 5 Web UI (needed once for --ui)
bun install --cwd ui && bun run --cwd ui build

# Download core offline models into ~/.assistant/models (Silero VAD, Piper, openWakeWord)
uv run assistant --download-models
# Or choose specific models / download everything / check what is cached:
# uv run assistant --download-models vad kokoro whisper wake
# uv run assistant --download-models all
uv run assistant --download-models list
```

#### 3. Verify Your Setup

```bash
uv run assistant --status
```

This runs read-only diagnostics across your OS, audio devices, Models Directory, VAD/STT/TTS/wake models, local LLM server, and all 15 tools.

#### 4. Run Pural

```bash
uv run assistant                         # Text CLI
uv run assistant --voice                 # Push-to-talk
uv run assistant --wake                  # Always-listening wake word
uv run assistant --ui                    # Localhost Web UI at http://127.0.0.1:8765
bun run --cwd ui tauri dev               # Native Tauri v2 desktop app (dev mode)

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
| **Timers** | `"set a timer for 5 minutes"`, `"how much time is left"`, `"cancel my timer"` | Linux, macOS, Windows *(live countdown card)* |
| **Reminders** | `"remind me to call mom tomorrow at 9"`, `"what are my reminders"` | Linux, macOS, Windows (`~/.assistant/reminders.json`) |
| **Alarms** | `"wake me up at 7 am every weekday"`, `"cancel my 7 am alarm"` | Linux, macOS, Windows (shared store + repeat) |
| **Calendar View** | `"what's on my calendar tomorrow"`, `"what's my next event"` | Linux, macOS, Windows (local `.ics` files in `~/.assistant/calendars`) |
| **Music Control** | `"play music"`, `"pause"`, `"next song"`, `"what's playing"` | Linux (`playerctl` / MPRIS), macOS (`osascript` Music/Spotify), Windows (SMTC / media keys) *(interactive music card)* |
| **System Volume** | `"set volume to 50"`, `"turn it up"`, `"quieter"`, `"mute"`, `"unmute"` | Linux (`pactl`/`amixer`), macOS (`osascript`), Windows (`pycaw`/PowerShell) |
| **System Status** | `"how's my battery"`, `"my cpu usage"`, `"system status"` | Linux, macOS, Windows (`psutil`) *(system status card)* |
| **Calculator** | `"what's 12 times 3"`, `"two to the power of ten"` | Linux, macOS, Windows (safe AST parser) |
| **Jokes** | `"tell me a joke"` | Linux, macOS, Windows |
| **Power** | `"suspend"`, `"shut down the computer"` (strict confirmation + `dry_run`) | Linux (`systemctl`/`loginctl`), macOS (`osascript`/`pmset`), Windows |
| **Weather** *(optional)* | `"weather in Mumbai"`, `"will it rain tomorrow"` | Open-Meteo — no API key *(animated pixel-art weather card; disabled when `tools.online: false`)* |
| **Dictionary** *(optional)* | `"define serendipity"`, `"meaning of love"`, `"what does ephemeral mean"` | Free Dictionary API (`dictionaryapi.dev`) *(dictionary card + audio pronunciation; disabled when `tools.online: false`)* |
| **Web Search** *(optional)* | `"search for python asyncio"` (explicit commands only) | DuckDuckGo via `ddgs` *(disabled when `tools.online: false`)* |

---

## Configuration

Pural loads `~/.assistant/config.yaml` by default (or pass `--config path/to/config.yaml`). See [src/config.yaml](src/config.yaml) for a reference file.

All settings can be edited and hot-reloaded directly from the tabbed UI drawer (`☰` → `SETTINGS` / `STATUS` / `AI & INTENT` / `VOICE` / `MODELS` / `TOOLS` / `KEYS`), including live Ollama / LM Studio model scanning, native Models Directory browsing, and in-app model downloads.

Key sections:
- `models_dir`: root folder where all relative model paths resolve (default: `~/.assistant/models`)
- `onboarding_completed`: `false` on fresh installs so the 5-step Welcome Guide runs once
- `audio`: `input_device` (`null` = system default)
- `vad`: `path`, `threshold`, `command_silence`, `answer_silence`, `wait_seconds`, `max_seconds`
- `wake`: `phrase`, `threshold`, `cooldown_seconds`
- `stt`: `engine` (`whisper` | `moonshine`), Whisper `model`/`download_root`/`device`/`compute_type`, `moonshine.model`/`download_root`
- `tts`: `engine` (`piper` | `phonon` | `supertonic` | `kokoro`), Piper `path`, plus nested engine & voice settings
- `intent_cnn`: `enabled` (`true`), `path` (`null` = bundled 236 KB int8 `.npz`), `threshold` (`0.75`), `feedback_enabled` (`false` — opt-in RAM-only session log of missed/borderline phrases for developers/testers)
- `llm`: `enabled`, `backend` (`ollama` | `lmstudio`), `host`, `model`, `temperature`, `history_turns`
- `tools`: `online`, `weather`, `search`, `reminders.path`, `calendar.path`, `power.enabled`/`dry_run`
- `shortcuts`: `toggle_window` (`Control+Shift+Space` across Linux, macOS, and Windows; leave blank to disable)

---

## Privacy Guarantees

- Core voice pipeline (VAD, wake word, STT, rules, Tiny Intent CNN, tools, TTS) makes **zero network calls** once models are downloaded.
- The local API server binds strictly to `127.0.0.1` with CORS restricted to `localhost` / `127.0.0.1` / Tauri webview origins.
- Online tools (`get_weather`, `define_word`, `web_search`) are completely switchable via `tools.online: false`, and web search is never used as an automatic fallback for unrecognized speech.
- Destructive power commands (`shutdown`, `suspend`) are strictly rules-only (excluded from both the Tiny Intent CNN and the LLM router), require explicit confirmation, warn about pending alarms/reminders, and support `tools.power.dry_run: true`.

---

## Architecture

```
Microphone -> Silero VAD -> openWakeWord (optional) -> Record until silence -> STT (Whisper / Moonshine)
    -> AssistantController -> Conversation -> ChainEngine(Rules -> TinyCNN -> Ollama / LM Studio) -> Dispatcher -> Tool
    -> Speaker (Piper / Phonon / Supertonic / Kokoro, chunked interruptible playback) -> Speakers

CLI (__main__.py)     \
Web UI (server.py)     +--> AssistantController (shared events, AudioGate, ToolRuntime)
Desktop (Tauri v2)    /       ^-- Svelte 5 + TypeScript + Tailwind CSS v4 (ui/)
```

---

## Testing, Training & Packaging

```bash
# Offline unit test suite (910 tests — no mic, models, or internet required)
uv run pytest -q

# Live LLM router scoreboard (requires running Ollama or LM Studio)
uv run pytest -m live -s
VA_LIVE_BACKEND=lmstudio uv run pytest -m live -s

# Retrain & export the <1 MB pure-NumPy Tiny Intent CNN (no PyTorch required)
uv run python training/intent_cnn/train.py --check-grads
uv run python training/intent_cnn/train.py

# Frontend type-check and production bundle
bun run --cwd ui check && bun run --cwd ui build

# Rust desktop shell tests
cargo test --manifest-path ui/src-tauri/Cargo.toml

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

Installers and portable bundles keep large model weights separate so downloads stay lean. On a fresh machine, launch the desktop app to download models via the **Welcome Guide** (or **`MODELS`** tab) into `~/.assistant/models`, or run `./pural --download-models` from the CLI. No separate Python installation is required.

---

## License

[Apache-2.0](LICENSE)
