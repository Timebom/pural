use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::Duration;

use tauri::menu::{MenuBuilder, MenuItemBuilder};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Manager, RunEvent, WindowEvent};
use tauri_plugin_global_shortcut::{GlobalShortcutExt, Shortcut, ShortcutState};

const DEFAULT_PORT: u16 = 8765;
const DEFAULT_TOGGLE_SHORTCUT: &str = "Control+Shift+Space";
#[cfg(target_os = "linux")]
const GNOME_CUSTOM_SCHEMA: &str = "org.gnome.settings-daemon.plugins.media-keys";
#[cfg(target_os = "linux")]
const GNOME_BINDING_PATH: &str =
    "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/pural-toggle/";

struct BackendState {
    port: u16,
    child: Mutex<Option<Child>>,
    quitting: AtomicBool,
    hide_on_close: AtomicBool,
    current_shortcut: Mutex<Option<Shortcut>>,
}

impl BackendState {
    fn new(port: u16) -> Self {
        Self {
            port,
            child: Mutex::new(None),
            quitting: AtomicBool::new(false),
            hide_on_close: AtomicBool::new(false),
            current_shortcut: Mutex::new(None),
        }
    }

    fn set_hide_on_close(&self, enabled: bool) {
        self.hide_on_close.store(enabled, Ordering::SeqCst);
    }

    fn should_hide_on_close(&self) -> bool {
        self.hide_on_close.load(Ordering::SeqCst) && !self.quitting.load(Ordering::SeqCst)
    }

    fn stop_backend(&self) {
        self.quitting.store(true, Ordering::SeqCst);
        #[cfg(unix)]
        cleanup_ipc_socket();
        if let Ok(mut guard) = self.child.lock() {
            if let Some(mut child) = guard.take() {
                terminate_process_tree(&mut child);
            }
        }
    }
}

// ---- Single-instance Unix IPC (--toggle / --show / --quit) ------------------

#[cfg(unix)]
fn ipc_socket_path() -> PathBuf {
    if let Some(runtime_dir) = std::env::var_os("XDG_RUNTIME_DIR") {
        let dir = PathBuf::from(runtime_dir);
        if dir.is_dir() {
            return dir.join("pural-desktop.sock");
        }
    }
    let user = std::env::var("USER").unwrap_or_else(|_| "user".to_string());
    std::env::temp_dir().join(format!("pural-desktop-{user}.sock"))
}

#[cfg(unix)]
fn cleanup_ipc_socket() {
    let _ = std::fs::remove_file(ipc_socket_path());
}

#[cfg(unix)]
fn send_ipc_command(cmd: &str) -> bool {
    use std::io::Write;
    use std::os::unix::net::UnixStream;

    let path = ipc_socket_path();
    if let Ok(mut stream) = UnixStream::connect(&path) {
        let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));
        if writeln!(stream, "{cmd}").is_ok() {
            return true;
        }
    }
    false
}

fn is_minimized_launch() -> bool {
    std::env::args()
        .skip(1)
        .any(|a| a == "--minimized" || a == "--hidden")
}

/// Handle fast CLI IPC flags (`--toggle`, `--show`, `--quit`, `--minimized`) and single-instance
/// focus before initializing GTK/WebKit. Returns `true` if the command was handled and the process
/// should exit immediately.
pub fn handle_cli_ipc() -> bool {
    #[cfg(unix)]
    {
        let args: Vec<String> = std::env::args().skip(1).collect();
        if args.iter().any(|a| a == "--quit") {
            let _ = send_ipc_command("quit");
            return true;
        }
        if args.iter().any(|a| a == "--toggle") {
            if send_ipc_command("toggle") {
                return true;
            }
            // No running instance yet — fall through and launch Pural normally.
            return false;
        }
        if args.iter().any(|a| a == "--show") {
            if send_ipc_command("show") {
                return true;
            }
            return false;
        }
        if args.iter().any(|a| a == "--minimized" || a == "--hidden") {
            // Already running in background? Exit silently without popping up the window.
            if send_ipc_command("noop") {
                return true;
            }
            return false;
        }
        // Normal launch (e.g. clicking Pural icon in GNOME Activities): if already running
        // in the background, summon its window instead of starting a duplicate instance.
        if send_ipc_command("show") {
            return true;
        }
    }
    false
}

#[cfg(unix)]
fn start_ipc_listener(app: AppHandle) {
    use std::io::{BufRead, BufReader};
    use std::os::unix::net::{UnixListener, UnixStream};

    let path = ipc_socket_path();
    if path.exists() {
        // Only remove if stale (no live listener).
        if UnixStream::connect(&path).is_err() {
            let _ = std::fs::remove_file(&path);
        }
    }

    let listener = match UnixListener::bind(&path) {
        Ok(l) => l,
        Err(err) => {
            eprintln!("[pural-desktop] IPC socket bind failed ({}): {err}", path.display());
            return;
        }
    };

    std::thread::spawn(move || {
        for stream in listener.incoming().flatten() {
            let mut reader = BufReader::new(stream);
            let mut line = String::new();
            if reader.read_line(&mut line).is_ok() {
                match line.trim() {
                    "toggle" => toggle_main_window(&app),
                    "show" => show_main_window(&app),
                    "hide" => hide_main_window(&app),
                    "quit" => {
                        app.state::<BackendState>().stop_backend();
                        app.exit(0);
                        break;
                    }
                    _ => {}
                }
            }
        }
    });
}

// ---- GNOME native global shortcut (gsettings — works on Wayland & X11!) -----

#[cfg(target_os = "linux")]
fn is_gnome_desktop() -> bool {
    let desktop = std::env::var("XDG_CURRENT_DESKTOP")
        .or_else(|_| std::env::var("DESKTOP_SESSION"))
        .unwrap_or_default()
        .to_ascii_lowercase();
    desktop.contains("gnome") || desktop.contains("ubuntu")
}

#[cfg(target_os = "linux")]
fn to_gnome_accel(raw: &str) -> Option<String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Some(String::new());
    }
    let parts: Vec<&str> = trimmed
        .split('+')
        .map(str::trim)
        .filter(|p| !p.is_empty())
        .collect();
    if parts.is_empty() {
        return None;
    }

    let mut accel = String::new();
    let mut key_sym: Option<String> = None;

    for (idx, part) in parts.iter().enumerate() {
        let low = part.to_ascii_lowercase();
        let is_last = idx + 1 == parts.len();
        if !is_last {
            match low.as_str() {
                "control" | "ctrl" | "primary" => accel.push_str("<Primary>"),
                "shift" => accel.push_str("<Shift>"),
                "alt" => accel.push_str("<Alt>"),
                "super" | "meta" | "cmd" | "command" => accel.push_str("<Super>"),
                _ => return None,
            }
        } else {
            let mapped = match low.as_str() {
                "space" => "space".to_string(),
                "enter" | "return" => "Return".to_string(),
                "tab" => "Tab".to_string(),
                "escape" | "esc" => "Escape".to_string(),
                "backspace" => "BackSpace".to_string(),
                "slash" => "slash".to_string(),
                "backquote" | "grave" => "grave".to_string(),
                "minus" => "minus".to_string(),
                "equal" => "equal".to_string(),
                s if s.len() == 4 && s.starts_with("key") => s[3..].to_string(),
                s if s.len() == 6 && s.starts_with("digit") => s[5..].to_string(),
                s if s.len() == 1 && s.chars().all(|c| c.is_ascii_alphanumeric()) => s.to_string(),
                s if s.starts_with('f') && s[1..].parse::<u8>().is_ok() => s.to_ascii_uppercase(),
                _ => part.to_string(),
            };
            key_sym = Some(mapped);
        }
    }

    key_sym.map(|k| format!("{accel}{k}"))
}

#[cfg(target_os = "linux")]
fn parse_gsettings_str_list(raw: &str) -> Vec<String> {
    let mut items = Vec::new();
    let mut chars = raw.chars().peekable();
    while let Some(ch) = chars.next() {
        if ch == '\'' || ch == '"' {
            let quote = ch;
            let mut val = String::new();
            for next in chars.by_ref() {
                if next == quote {
                    break;
                }
                val.push(next);
            }
            if !val.is_empty() {
                items.push(val);
            }
        }
    }
    items
}

#[cfg(target_os = "linux")]
fn format_gsettings_str_list(items: &[String]) -> String {
    if items.is_empty() {
        return "@as []".to_string();
    }
    let inner: Vec<String> = items.iter().map(|s| format!("'{s}'")).collect();
    format!("[{}]", inner.join(", "))
}

#[cfg(target_os = "linux")]
fn sync_gnome_shortcut(raw_shortcut: &str) -> Result<bool, String> {
    if !is_gnome_desktop() {
        return Ok(false);
    }

    let accel = to_gnome_accel(raw_shortcut)
        .ok_or_else(|| format!("invalid GNOME shortcut '{raw_shortcut}'"))?;

    let get_out = Command::new("gsettings")
        .args(["get", GNOME_CUSTOM_SCHEMA, "custom-keybindings"])
        .stdin(Stdio::null())
        .stderr(Stdio::null())
        .output()
        .map_err(|e| format!("gsettings unavailable: {e}"))?;
    if !get_out.status.success() {
        return Ok(false);
    }

    let mut list = parse_gsettings_str_list(&String::from_utf8_lossy(&get_out.stdout));
    if !list.iter().any(|p| p == GNOME_BINDING_PATH) {
        list.push(GNOME_BINDING_PATH.to_string());
        let formatted = format_gsettings_str_list(&list);
        let status = Command::new("gsettings")
            .args(["set", GNOME_CUSTOM_SCHEMA, "custom-keybindings", &formatted])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .map_err(|e| format!("failed to update GNOME custom-keybindings: {e}"))?;
        if !status.success() {
            return Err("gsettings failed to update custom-keybindings".to_string());
        }
    }

    let entry_schema = format!("{GNOME_CUSTOM_SCHEMA}.custom-keybinding:{GNOME_BINDING_PATH}");
    let exe = std::env::current_exe()
        .map(|p| p.to_string_lossy().into_owned())
        .unwrap_or_else(|_| "pural-desktop".to_string());
    let command_str = if exe.contains(' ') {
        format!("\"{exe}\" --toggle")
    } else {
        format!("{exe} --toggle")
    };

    for (key, val) in [
        ("name", "Toggle Pural"),
        ("command", command_str.as_str()),
        ("binding", accel.as_str()),
    ] {
        let status = Command::new("gsettings")
            .args(["set", &entry_schema, key, val])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .map_err(|e| format!("gsettings set {key} failed: {e}"))?;
        if !status.success() {
            return Err(format!("gsettings rejected {key}={val}"));
        }
    }

    Ok(!accel.is_empty())
}

// ---- Process tree cleanup & backend lifecycle -------------------------------

fn terminate_process_tree(child: &mut Child) {
    #[cfg(unix)]
    {
        let pgid = format!("-{}", child.id());
        let _ = Command::new("kill")
            .args(["-TERM", &pgid])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();

        for _ in 0..15 {
            if let Ok(Some(_)) = child.try_wait() {
                return;
            }
            std::thread::sleep(Duration::from_millis(20));
        }

        let _ = Command::new("kill")
            .args(["-KILL", &pgid])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    }

    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        let pid = child.id().to_string();
        let _ = Command::new("taskkill")
            .args(["/PID", &pid, "/T", "/F"])
            .creation_flags(0x0800_0000) // CREATE_NO_WINDOW
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    }

    let _ = child.kill();
    let _ = child.wait();
}

#[tauri::command]
fn backend_url(state: tauri::State<'_, BackendState>) -> String {
    format!("http://127.0.0.1:{}", state.port)
}

#[tauri::command]
fn update_toggle_shortcut(
    app: AppHandle,
    state: tauri::State<'_, BackendState>,
    shortcut: String,
) -> Result<String, String> {
    apply_toggle_shortcut(&app, &state, &shortcut)
}

// ---- Cross-platform Start on Login (--minimized) ----------------------------

fn autostart_launch_exe() -> Result<String, String> {
    #[cfg(target_os = "linux")]
    if let Ok(appimage) = std::env::var("APPIMAGE") {
        let trimmed = appimage.trim();
        if !trimmed.is_empty() {
            return Ok(trimmed.to_string());
        }
    }
    std::env::current_exe()
        .map(|p| p.to_string_lossy().into_owned())
        .map_err(|e| format!("could not locate Pural executable: {e}"))
}

#[allow(dead_code)]
fn format_linux_autostart_desktop(exe: &str) -> String {
    let exec_line = if exe.contains(' ') {
        format!("\"{exe}\" --minimized")
    } else {
        format!("{exe} --minimized")
    };
    format!(
        "[Desktop Entry]\n\
         Type=Application\n\
         Name=Pural\n\
         Comment=Local-first desktop voice assistant\n\
         Exec={exec_line}\n\
         Icon=pural-desktop\n\
         Terminal=false\n\
         X-GNOME-Autostart-enabled=true\n\
         Hidden=false\n"
    )
}

#[allow(dead_code)]
fn format_macos_launch_agent_plist(exe: &str) -> String {
    let escaped = exe
        .replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;");
    format!(
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n\
         <!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">\n\
         <plist version=\"1.0\">\n\
         <dict>\n\
           <key>Label</key>\n\
           <string>com.timebom.pural</string>\n\
           <key>ProgramArguments</key>\n\
           <array>\n\
             <string>{escaped}</string>\n\
             <string>--minimized</string>\n\
           </array>\n\
           <key>RunAtLoad</key>\n\
           <true/>\n\
         </dict>\n\
         </plist>\n"
    )
}

#[cfg(target_os = "linux")]
fn linux_autostart_file() -> Option<PathBuf> {
    if let Some(xdg) = std::env::var_os("XDG_CONFIG_HOME") {
        let dir = PathBuf::from(xdg);
        if !dir.as_os_str().is_empty() {
            return Some(dir.join("autostart").join("pural.desktop"));
        }
    }
    let home = std::env::var_os("HOME")?;
    Some(PathBuf::from(home).join(".config").join("autostart").join("pural.desktop"))
}

#[cfg(target_os = "macos")]
fn macos_launch_agent_file() -> Option<PathBuf> {
    let home = std::env::var_os("HOME")?;
    Some(
        PathBuf::from(home)
            .join("Library")
            .join("LaunchAgents")
            .join("com.timebom.pural.plist"),
    )
}

#[tauri::command]
fn get_autostart() -> bool {
    #[cfg(target_os = "linux")]
    {
        linux_autostart_file().map(|p| p.is_file()).unwrap_or(false)
    }
    #[cfg(target_os = "macos")]
    {
        macos_launch_agent_file().map(|p| p.is_file()).unwrap_or(false)
    }
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        Command::new("reg")
            .args([
                "query",
                r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run",
                "/v",
                "Pural",
            ])
            .creation_flags(0x0800_0000)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .map(|s| s.success())
            .unwrap_or(false)
    }
    #[cfg(not(any(target_os = "linux", target_os = "macos", target_os = "windows")))]
    {
        false
    }
}

#[tauri::command]
fn set_autostart(enabled: bool) -> Result<bool, String> {
    #[cfg(target_os = "linux")]
    {
        let path = linux_autostart_file()
            .ok_or_else(|| "could not resolve ~/.config/autostart directory".to_string())?;
        if enabled {
            let exe = autostart_launch_exe()?;
            if let Some(parent) = path.parent() {
                std::fs::create_dir_all(parent)
                    .map_err(|e| format!("failed to create autostart dir: {e}"))?;
            }
            std::fs::write(&path, format_linux_autostart_desktop(&exe))
                .map_err(|e| format!("failed to write {}: {e}", path.display()))?;
            Ok(true)
        } else {
            if path.exists() {
                std::fs::remove_file(&path)
                    .map_err(|e| format!("failed to remove {}: {e}", path.display()))?;
            }
            Ok(false)
        }
    }
    #[cfg(target_os = "macos")]
    {
        let path = macos_launch_agent_file()
            .ok_or_else(|| "could not resolve ~/Library/LaunchAgents".to_string())?;
        if enabled {
            let exe = autostart_launch_exe()?;
            if let Some(parent) = path.parent() {
                std::fs::create_dir_all(parent)
                    .map_err(|e| format!("failed to create LaunchAgents dir: {e}"))?;
            }
            std::fs::write(&path, format_macos_launch_agent_plist(&exe))
                .map_err(|e| format!("failed to write {}: {e}", path.display()))?;
            Ok(true)
        } else {
            if path.exists() {
                std::fs::remove_file(&path)
                    .map_err(|e| format!("failed to remove {}: {e}", path.display()))?;
            }
            Ok(false)
        }
    }
    #[cfg(target_os = "windows")]
    {
        use std::os::windows::process::CommandExt;
        if enabled {
            let exe = autostart_launch_exe()?;
            let val = format!("\"{exe}\" --minimized");
            let status = Command::new("reg")
                .args([
                    "add",
                    r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run",
                    "/v",
                    "Pural",
                    "/t",
                    "REG_SZ",
                    "/d",
                    &val,
                    "/f",
                ])
                .creation_flags(0x0800_0000)
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status()
                .map_err(|e| format!("reg add failed: {e}"))?;
            if !status.success() {
                return Err("failed to register Windows login startup entry".to_string());
            }
            Ok(true)
        } else {
            let _ = Command::new("reg")
                .args([
                    "delete",
                    r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run",
                    "/v",
                    "Pural",
                    "/f",
                ])
                .creation_flags(0x0800_0000)
                .stdin(Stdio::null())
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status();
            Ok(false)
        }
    }
    #[cfg(not(any(target_os = "linux", target_os = "macos", target_os = "windows")))]
    {
        let _ = enabled;
        Err("Start on login is not supported on this platform".to_string())
    }
}

#[tauri::command]
fn quit_app(app: AppHandle, state: tauri::State<'_, BackendState>) {
    state.stop_backend();
    app.exit(0);
}

fn parse_toggle_shortcut_from_yaml(yaml: &str) -> Option<String> {
    let mut in_shortcuts = false;
    for raw in yaml.lines() {
        let stripped = raw.split('#').next().unwrap_or("");
        let trimmed = stripped.trim();
        if trimmed.is_empty() {
            continue;
        }
        let indent = raw.len() - raw.trim_start().len();
        if indent == 0 {
            in_shortcuts = trimmed == "shortcuts:";
            continue;
        }
        if in_shortcuts {
            if let Some(rest) = trimmed.strip_prefix("toggle_window:") {
                let val = rest.trim().trim_matches('"').trim_matches('\'').trim();
                return Some(val.to_string());
            }
        }
    }
    None
}

fn config_yaml_path() -> Option<PathBuf> {
    if let Ok(explicit) = std::env::var("PURAL_CONFIG") {
        let trimmed = explicit.trim();
        if !trimmed.is_empty() {
            return Some(PathBuf::from(trimmed));
        }
    }
    let home = std::env::var_os("HOME").or_else(|| std::env::var_os("USERPROFILE"))?;
    Some(PathBuf::from(home).join(".assistant").join("config.yaml"))
}

fn load_configured_toggle_shortcut() -> String {
    if let Some(path) = config_yaml_path() {
        if let Ok(content) = std::fs::read_to_string(path) {
            if let Some(configured) = parse_toggle_shortcut_from_yaml(&content) {
                return configured;
            }
        }
    }
    DEFAULT_TOGGLE_SHORTCUT.to_string()
}

fn apply_toggle_shortcut(
    app: &AppHandle,
    state: &BackendState,
    raw: &str,
) -> Result<String, String> {
    let trimmed = raw.trim();

    // On GNOME (Wayland & X11), register via GNOME's native custom-keybindings gsettings
    // so the global hotkey works reliably even when Pural is hidden on Wayland.
    #[cfg(target_os = "linux")]
    if is_gnome_desktop() {
        match sync_gnome_shortcut(trimmed) {
            Ok(active) => {
                // Keep hide_on_close active whenever GNOME shortcut or tray is available.
                if active {
                    state.set_hide_on_close(true);
                }
                return Ok(trimmed.to_string());
            }
            Err(err) => {
                eprintln!("[pural-desktop] GNOME gsettings shortcut fallback: {err}");
            }
        }
    }

    let mut guard = state
        .current_shortcut
        .lock()
        .map_err(|_| "shortcut lock poisoned".to_string())?;

    if trimmed.is_empty() {
        if let Some(prev) = guard.take() {
            let _ = app.global_shortcut().unregister(prev);
        }
        return Ok(String::new());
    }

    let next: Shortcut = trimmed
        .parse()
        .map_err(|err| format!("invalid shortcut '{trimmed}': {err}"))?;

    if let Some(prev) = *guard {
        if prev == next {
            return Ok(trimmed.to_string());
        }
        let _ = app.global_shortcut().unregister(prev);
    }

    if let Err(err) = app.global_shortcut().register(next) {
        if let Some(prev) = *guard {
            let _ = app.global_shortcut().register(prev);
        }
        return Err(format!("could not register '{trimmed}': {err}"));
    }

    *guard = Some(next);
    Ok(trimmed.to_string())
}

fn read_port() -> u16 {
    std::env::var("PURAL_PORT")
        .ok()
        .and_then(|v| v.parse::<u16>().ok())
        .filter(|&p| p > 0)
        .unwrap_or(DEFAULT_PORT)
}

fn env_close_to_tray_override() -> Option<bool> {
    std::env::var("PURAL_CLOSE_TO_TRAY").ok().and_then(|raw| {
        match raw.trim().to_ascii_lowercase().as_str() {
            "1" | "true" | "yes" | "on" => Some(true),
            "0" | "false" | "no" | "off" => Some(false),
            _ => None,
        }
    })
}

#[cfg(target_os = "linux")]
fn linux_has_status_notifier_tray() -> bool {
    let output = Command::new("dbus-send")
        .args([
            "--session",
            "--dest=org.freedesktop.DBus",
            "--type=method_call",
            "--print-reply",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus.NameHasOwner",
            "string:org.kde.StatusNotifierWatcher",
        ])
        .stdin(Stdio::null())
        .stderr(Stdio::null())
        .output();

    match output {
        Ok(out) if out.status.success() => {
            String::from_utf8_lossy(&out.stdout).contains("boolean true")
        }
        _ => false,
    }
}

fn platform_has_system_tray() -> bool {
    #[cfg(target_os = "linux")]
    {
        linux_has_status_notifier_tray()
    }
    #[cfg(not(target_os = "linux"))]
    {
        true
    }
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

fn user_assistant_dir() -> Option<PathBuf> {
    let home = std::env::var_os("HOME").or_else(|| std::env::var_os("USERPROFILE"))?;
    let dir = PathBuf::from(home).join(".assistant");
    let _ = std::fs::create_dir_all(&dir);
    Some(dir)
}

fn build_backend_command(app: &AppHandle, port: u16) -> Option<Command> {
    let port_str = port.to_string();
    let base_args = ["--ui", "--host", "127.0.0.1", "--port", port_str.as_str()];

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
                // Portable extracts keep models/ beside the binary; installed apps (.deb/.dmg/.msi)
                // live in read-only system dirs so use writable ~/.assistant instead.
                if parent.join("models").is_dir() {
                    cmd.current_dir(parent);
                } else if let Some(data_dir) = user_assistant_dir() {
                    cmd.current_dir(data_dir);
                } else {
                    cmd.current_dir(parent);
                }
            }
            cmd.args(base_args);
            return Some(cmd);
        }
    }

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

    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        cmd.process_group(0);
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

fn show_main_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

fn hide_main_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.hide();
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

fn setup_tray(app: &tauri::App) -> bool {
    let Ok(toggle_item) = MenuItemBuilder::with_id("toggle", "Show / Hide Pural").build(app) else {
        return false;
    };
    let Ok(quit_item) = MenuItemBuilder::with_id("quit", "Quit Pural").build(app) else {
        return false;
    };
    let Ok(tray_menu) = MenuBuilder::new(app)
        .items(&[&toggle_item, &quit_item])
        .build()
    else {
        return false;
    };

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

    match tray_builder.build(app) {
        Ok(_tray) => true,
        Err(err) => {
            eprintln!("[pural-desktop] system tray unavailable: {err}");
            false
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let port = read_port();

    let app = tauri::Builder::default()
        .manage(BackendState::new(port))
        .invoke_handler(tauri::generate_handler![
            backend_url,
            update_toggle_shortcut,
            get_autostart,
            set_autostart,
            quit_app
        ])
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
                if state.should_hide_on_close() {
                    let _ = window.hide();
                    api.prevent_close();
                } else {
                    state.stop_backend();
                }
            }
        })
        .setup(|app| {
            ensure_backend_running(app.handle());
            #[cfg(unix)]
            start_ipc_listener(app.handle().clone());

            let tray_available = platform_has_system_tray() && setup_tray(app);

            let configured_shortcut = load_configured_toggle_shortcut();
            let state = app.state::<BackendState>();
            let mut shortcut_active = false;
            match apply_toggle_shortcut(app.handle(), &state, &configured_shortcut) {
                Ok(bound) => shortcut_active = !bound.is_empty(),
                Err(err) => {
                    eprintln!("[pural-desktop] {err}");
                    if configured_shortcut != DEFAULT_TOGGLE_SHORTCUT {
                        if let Ok(bound) =
                            apply_toggle_shortcut(app.handle(), &state, DEFAULT_TOGGLE_SHORTCUT)
                        {
                            shortcut_active = !bound.is_empty();
                        }
                    }
                }
            }

            // Hide to background on close whenever the user can summon Pural back
            // (either via a visible system tray OR via an active global shortcut, such as
            // GNOME's native custom-keybinding + single-instance Activities launcher).
            let default_hide = tray_available || shortcut_active || is_minimized_launch();
            let hide_on_close = env_close_to_tray_override().unwrap_or(default_hide);
            state.set_hide_on_close(hide_on_close);

            if is_minimized_launch() {
                hide_main_window(app.handle());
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_toggle_shortcut_from_yaml() {
        let yaml = "llm:\n  enabled: false\nshortcuts:\n  toggle_window: Control+Alt+P # custom\ntools:\n  online: true\n";
        assert_eq!(
            parse_toggle_shortcut_from_yaml(yaml).as_deref(),
            Some("Control+Alt+P")
        );
        assert_eq!(parse_toggle_shortcut_from_yaml("llm:\n  enabled: true\n"), None);
    }

    #[test]
    fn default_shortcut_parses_uniformly() {
        use tauri_plugin_global_shortcut::{Code, Modifiers};
        let parsed: Shortcut = DEFAULT_TOGGLE_SHORTCUT.parse().expect("valid default shortcut");
        assert_eq!(
            parsed,
            Shortcut::new(Some(Modifiers::CONTROL | Modifiers::SHIFT), Code::Space)
        );
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn converts_shortcuts_to_gnome_accelerators() {
        assert_eq!(
            to_gnome_accel("Control+Shift+Space").as_deref(),
            Some("<Primary><Shift>space")
        );
        assert_eq!(
            to_gnome_accel("Control+Alt+P").as_deref(),
            Some("<Primary><Alt>p")
        );
        assert_eq!(
            to_gnome_accel("Super+Shift+F5").as_deref(),
            Some("<Super><Shift>F5")
        );
        assert_eq!(to_gnome_accel("").as_deref(), Some(""));
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn parses_and_formats_gsettings_lists_without_clobbering() {
        let raw = "['/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom0/']";
        let mut list = parse_gsettings_str_list(raw);
        assert_eq!(list.len(), 1);
        list.push(GNOME_BINDING_PATH.to_string());
        let formatted = format_gsettings_str_list(&list);
        assert!(formatted.contains("custom0/"));
        assert!(formatted.contains("pural-toggle/"));
        assert_eq!(parse_gsettings_str_list("@as []"), Vec::<String>::new());
    }

    #[test]
    fn formats_autostart_entries_with_minimized_flag() {
        let desktop = format_linux_autostart_desktop("/usr/bin/pural-desktop");
        assert!(desktop.contains("Exec=/usr/bin/pural-desktop --minimized"));
        assert!(desktop.contains("X-GNOME-Autostart-enabled=true"));

        let spaced = format_linux_autostart_desktop("/opt/My Apps/Pural.AppImage");
        assert!(spaced.contains("Exec=\"/opt/My Apps/Pural.AppImage\" --minimized"));

        let plist = format_macos_launch_agent_plist(
            "/Applications/Pural.app/Contents/MacOS/pural-desktop",
        );
        assert!(plist.contains("<string>com.timebom.pural</string>"));
        assert!(plist.contains("<string>--minimized</string>"));
        assert!(plist.contains("<key>RunAtLoad</key>"));
    }
}
