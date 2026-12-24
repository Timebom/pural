use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::Duration;

use tauri::menu::{MenuBuilder, MenuItemBuilder};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, RunEvent, WindowEvent};
use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};

const DEFAULT_PORT: u16 = 8765;

struct BackendState {
    port: u16,
    child: Mutex<Option<Child>>,
    quitting: AtomicBool,
}

impl BackendState {
    fn new(port: u16) -> Self {
        Self {
            port,
            child: Mutex::new(None),
            quitting: AtomicBool::new(false),
        }
    }

    fn stop_backend(&self) {
        self.quitting.store(true, Ordering::SeqCst);
        if let Ok(mut guard) = self.child.lock() {
            if let Some(mut child) = guard.take() {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    }
}

#[tauri::command]
fn backend_url(state: tauri::State<'_, BackendState>) -> String {
    format!("http://127.0.0.1:{}", state.port)
}

fn read_port() -> u16 {
    std::env::var("PURAL_PORT")
        .ok()
        .and_then(|v| v.parse::<u16>().ok())
        .filter(|&p| p > 0)
        .unwrap_or(DEFAULT_PORT)
}

fn is_port_open(port: u16) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    TcpStream::connect_timeout(&addr, Duration::from_millis(200)).is_ok()
}

fn find_repo_root() -> Option<PathBuf> {
    let mut candidates: Vec<PathBuf> = Vec::new();
    if let Ok(cwd) = std::env::current_dir() {
        candidates.push(cwd);
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            candidates.push(dir.to_path_buf());
        }
    }
    for start in candidates {
        let mut cur: Option<&Path> = Some(start.as_path());
        for _ in 0..6 {
            let Some(dir) = cur else { break };
            if dir.join("pyproject.toml").is_file() && dir.join("src").join("assistant").is_dir() {
                return Some(dir.to_path_buf());
            }
            cur = dir.parent();
        }
    }
    None
}

fn build_backend_command(app: &AppHandle, port: u16) -> Option<Command> {
    let port_str = port.to_string();
    let base_args = ["--ui", "--host", "127.0.0.1", "--port", port_str.as_str()];

    // 1. Explicit binary override (e.g. PURAL_BACKEND_BIN=/path/to/pural)
    if let Ok(explicit) = std::env::var("PURAL_BACKEND_BIN") {
        let trimmed = explicit.trim();
        if !trimmed.is_empty() {
            let mut cmd = Command::new(trimmed);
            cmd.args(base_args);
            return Some(cmd);
        }
    }

    let bin_name = if cfg!(target_os = "windows") {
        "pural.exe"
    } else {
        "pural"
    };

    // 2. Sibling or bundled PyInstaller binary next to the desktop executable / resources
    let mut bundle_candidates: Vec<PathBuf> = Vec::new();
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            bundle_candidates.push(dir.join("pural").join(bin_name));
            bundle_candidates.push(dir.join(bin_name));
        }
    }
    if let Ok(res_dir) = app.path().resource_dir() {
        bundle_candidates.push(res_dir.join("pural").join(bin_name));
        bundle_candidates.push(res_dir.join(bin_name));
    }
    for bin in bundle_candidates {
        if bin.is_file() {
            let mut cmd = Command::new(&bin);
            if let Some(parent) = bin.parent() {
                cmd.current_dir(parent);
            }
            cmd.args(base_args);
            return Some(cmd);
        }
    }

    // 3. Source checkout: prefer local .venv/bin/assistant (or uv run assistant)
    if let Some(repo_root) = find_repo_root() {
        let venv_bin = if cfg!(target_os = "windows") {
            repo_root.join(".venv").join("Scripts").join("assistant.exe")
        } else {
            repo_root.join(".venv").join("bin").join("assistant")
        };
        if venv_bin.is_file() {
            let mut cmd = Command::new(venv_bin);
            cmd.current_dir(&repo_root);
            cmd.args(base_args);
            return Some(cmd);
        }
        let mut cmd = Command::new("uv");
        cmd.current_dir(&repo_root);
        cmd.args(["run", "assistant"]);
        cmd.args(base_args);
        return Some(cmd);
    }

    // 4. Fallback: `pural` on PATH
    let mut cmd = Command::new(bin_name);
    cmd.args(base_args);
    Some(cmd)
}

fn ensure_backend_running(app: &AppHandle) {
    let state = app.state::<BackendState>();
    let port = state.port;
    if is_port_open(port) {
        return;
    }

    let Some(mut cmd) = build_backend_command(app, port) else {
        eprintln!("[pural-desktop] could not locate Pural backend command");
        return;
    };

    if cfg!(debug_assertions) {
        cmd.stdin(Stdio::null());
    } else {
        cmd.stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());
    }

    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }

    match cmd.spawn() {
        Ok(child) => {
            if let Ok(mut guard) = state.child.lock() {
                *guard = Some(child);
            }
        }
        Err(err) => {
            eprintln!("[pural-desktop] failed to launch Pural backend: {err}");
        }
    }
}

fn toggle_main_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let visible = window.is_visible().unwrap_or(false);
        let minimized = window.is_minimized().unwrap_or(false);
        if visible && !minimized {
            let _ = window.hide();
        } else {
            let _ = window.unminimize();
            let _ = window.show();
            let _ = window.set_focus();
        }
    }
}

fn default_toggle_shortcut() -> Shortcut {
    #[cfg(target_os = "macos")]
    {
        Shortcut::new(Some(Modifiers::SUPER | Modifiers::SHIFT), Code::Space)
    }
    #[cfg(not(target_os = "macos"))]
    {
        Shortcut::new(Some(Modifiers::CONTROL | Modifiers::SHIFT), Code::Space)
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let port = read_port();

    let app = tauri::Builder::default()
        .manage(BackendState::new(port))
        .invoke_handler(tauri::generate_handler![backend_url])
        .plugin(
            tauri_plugin_global_shortcut::Builder::new()
                .with_handler(|app, _shortcut, event| {
                    if event.state == ShortcutState::Pressed {
                        toggle_main_window(app);
                    }
                })
                .build(),
        )
        .on_window_event(|window, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                let state = window.app_handle().state::<BackendState>();
                if !state.quitting.load(Ordering::SeqCst) {
                    let _ = window.hide();
                    api.prevent_close();
                }
            }
        })
        .setup(|app| {
            ensure_backend_running(app.handle());

            let toggle_item = MenuItemBuilder::with_id("toggle", "Show / Hide Pural").build(app)?;
            let quit_item = MenuItemBuilder::with_id("quit", "Quit Pural").build(app)?;
            let tray_menu = MenuBuilder::new(app)
                .items(&[&toggle_item, &quit_item])
                .build()?;

            let mut tray_builder = TrayIconBuilder::with_id("pural-tray")
                .tooltip("Pural Voice Assistant")
                .menu(&tray_menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app_handle, event| match event.id().as_ref() {
                    "toggle" => toggle_main_window(app_handle),
                    "quit" => {
                        app_handle.state::<BackendState>().stop_backend();
                        app_handle.exit(0);
                    }
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        toggle_main_window(tray.app_handle());
                    }
                });

            if let Some(icon) = app.default_window_icon() {
                tray_builder = tray_builder.icon(icon.clone());
            }
            let _tray = tray_builder.build(app)?;

            let shortcut = default_toggle_shortcut();
            if let Err(err) = app.global_shortcut().register(shortcut) {
                eprintln!("[pural-desktop] could not register global shortcut: {err}");
            }

            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building Pural desktop app");

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            app_handle.state::<BackendState>().stop_backend();
        }
    });
}
