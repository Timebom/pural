// Prevents additional console window on Windows in release, DO NOT REMOVE!!
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    if pural_desktop_lib::handle_cli_ipc() {
        return;
    }
    pural_desktop_lib::run()
}
