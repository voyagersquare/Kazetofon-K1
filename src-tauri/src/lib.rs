use kazetofon_audio::{
    CassetteEngine, DeckStateSnapshot, RecordFormat, RecordSource, RepeatMode, TapeType,
    TrackMetadata,
};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use tauri::{Emitter, Manager, State};

pub struct AppAudioState {
    pub engine: Arc<CassetteEngine>,
}

/// Extract valid existing file/folder/playlist paths from OS launch arguments (`argv`).
/// Skips `argv[0]` (the executable itself) and any CLI `--flags`.
fn extract_openable_paths(args: &[String], cwd: Option<&str>) -> Vec<String> {
    let base_dir = cwd
        .filter(|s| !s.trim().is_empty())
        .map(PathBuf::from)
        .or_else(|| std::env::current_dir().ok());

    let mut resolved = Vec::new();
    for raw in args.iter().skip(1) {
        let trimmed = raw.trim().trim_matches('"');
        if trimmed.is_empty() || trimmed.starts_with('-') {
            continue;
        }
        let cleaned = trimmed
            .strip_prefix("file:///")
            .or_else(|| trimmed.strip_prefix("file://"))
            .unwrap_or(trimmed);

        let candidate = PathBuf::from(cleaned);
        let full_path = if candidate.is_absolute() {
            candidate
        } else if let Some(ref dir) = base_dir {
            dir.join(candidate)
        } else {
            candidate
        };

        if Path::new(&full_path).exists() {
            resolved.push(full_path.to_string_lossy().to_string());
        }
    }
    resolved
}

fn focus_main_window(app: &tauri::AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.unminimize();
        let _ = win.show();
        let _ = win.set_focus();
    }
}

fn dispatch_external_paths(app: &tauri::AppHandle, paths: Vec<String>) {
    if paths.is_empty() {
        return;
    }
    let state = app.state::<AppAudioState>();
    let engine = state.engine.clone();
    let handle = app.clone();
    std::thread::spawn(move || {
        if let Ok(snapshot) = engine.open_external_paths(&paths) {
            let _ = handle.emit("kazetofon://files-opened", snapshot);
        }
    });
}

#[tauri::command]
fn get_state(state: State<'_, AppAudioState>) -> DeckStateSnapshot {
    state.engine.state()
}

#[tauri::command]
fn set_power(state: State<'_, AppAudioState>, on: bool) -> DeckStateSnapshot {
    state.engine.set_power(on)
}

#[tauri::command]
fn play(state: State<'_, AppAudioState>) -> DeckStateSnapshot {
    state.engine.play()
}

#[tauri::command]
fn pause(state: State<'_, AppAudioState>) -> DeckStateSnapshot {
    state.engine.pause()
}

#[tauri::command]
fn stop(state: State<'_, AppAudioState>) -> DeckStateSnapshot {
    state.engine.stop()
}

#[tauri::command]
fn fast_forward(state: State<'_, AppAudioState>) -> DeckStateSnapshot {
    state.engine.fast_forward()
}

#[tauri::command]
fn rewind(state: State<'_, AppAudioState>) -> DeckStateSnapshot {
    state.engine.rewind()
}

#[tauri::command]
fn eject(state: State<'_, AppAudioState>) -> DeckStateSnapshot {
    state.engine.eject()
}

#[tauri::command]
fn seek(state: State<'_, AppAudioState>, secs: f64) -> DeckStateSnapshot {
    state.engine.seek(secs)
}

#[tauri::command]
fn set_volume(state: State<'_, AppAudioState>, volume: f32) -> DeckStateSnapshot {
    state.engine.set_volume(volume)
}

#[tauri::command]
fn set_balance(state: State<'_, AppAudioState>, balance: f32) -> DeckStateSnapshot {
    state.engine.set_balance(balance)
}

#[tauri::command]
fn set_dolby(state: State<'_, AppAudioState>, enabled: bool) -> DeckStateSnapshot {
    state.engine.set_dolby(enabled)
}

#[tauri::command]
fn set_tape_type(state: State<'_, AppAudioState>, tape_type: TapeType) -> DeckStateSnapshot {
    state.engine.set_tape_type(tape_type)
}

#[tauri::command]
fn set_eq_bands(state: State<'_, AppAudioState>, bands: [f32; 5]) -> DeckStateSnapshot {
    state.engine.set_eq_bands(bands)
}

#[tauri::command]
fn set_repeat_mode(state: State<'_, AppAudioState>, mode: RepeatMode) -> DeckStateSnapshot {
    state.engine.set_repeat_mode(mode)
}

#[tauri::command]
fn set_auto_next(state: State<'_, AppAudioState>, enabled: bool) -> DeckStateSnapshot {
    state.engine.set_auto_next(enabled)
}

#[tauri::command]
fn next_track(state: State<'_, AppAudioState>, autoplay: bool) -> Result<DeckStateSnapshot, String> {
    state.engine.next_track(autoplay)
}

#[tauri::command]
fn prev_track(state: State<'_, AppAudioState>, autoplay: bool) -> Result<DeckStateSnapshot, String> {
    state.engine.prev_track(autoplay)
}

#[tauri::command]
fn flip_side(state: State<'_, AppAudioState>) -> Result<DeckStateSnapshot, String> {
    state.engine.flip_side()
}

#[tauri::command]
fn start_recording(
    state: State<'_, AppAudioState>,
    source: RecordSource,
    format: RecordFormat,
    output_path: Option<String>,
) -> Result<DeckStateSnapshot, String> {
    state.engine.start_recording(source, format, output_path)
}

#[tauri::command]
fn stop_recording(state: State<'_, AppAudioState>) -> Result<DeckStateSnapshot, String> {
    state.engine.stop_recording()
}

#[tauri::command]
fn reset_counter(state: State<'_, AppAudioState>) -> DeckStateSnapshot {
    state.engine.reset_counter()
}

#[tauri::command]
fn add_paths(state: State<'_, AppAudioState>, paths: Vec<String>) -> Vec<TrackMetadata> {
    state.engine.add_paths(&paths)
}

#[tauri::command]
fn open_external_paths(
    state: State<'_, AppAudioState>,
    paths: Vec<String>,
) -> Result<DeckStateSnapshot, String> {
    state.engine.open_external_paths(&paths)
}

#[tauri::command]
fn import_playlist(
    state: State<'_, AppAudioState>,
    path: String,
    autoplay: bool,
) -> Result<DeckStateSnapshot, String> {
    state.engine.import_playlist(&path, autoplay)
}

#[tauri::command]
fn export_playlist(state: State<'_, AppAudioState>, path: String) -> Result<String, String> {
    state.engine.export_playlist(&path)
}

#[tauri::command]
fn load_track_at(
    state: State<'_, AppAudioState>,
    index: usize,
    autoplay: bool,
) -> Result<DeckStateSnapshot, String> {
    state.engine.load_track_at(index, autoplay)
}

#[tauri::command]
fn load_file_direct(
    state: State<'_, AppAudioState>,
    path: String,
    autoplay: bool,
) -> Result<DeckStateSnapshot, String> {
    state.engine.load_file_direct(&path, autoplay)
}

#[tauri::command]
fn clear_playlist(state: State<'_, AppAudioState>) -> DeckStateSnapshot {
    state.engine.clear_playlist()
}

/// Open Windows 10/11 Default Apps Settings directly so user can pick Kazetofon-K1 as default player.
#[tauri::command]
fn open_default_apps_settings() -> Result<(), String> {
    #[cfg(target_os = "windows")]
    {
        std::process::Command::new("cmd")
            .args(["/C", "start", "", "ms-settings:defaultapps"])
            .spawn()
            .map_err(|e| format!("Ne mogu otvoriti Windows postavke: {e}"))?;
        Ok(())
    }
    #[cfg(not(target_os = "windows"))]
    {
        Ok(())
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let engine = Arc::new(CassetteEngine::new());

    tauri::Builder::default()
        // Single-instance MUST be registered first so double-clicking another audio file
        // forwards it directly to the already-running Kazetofon-K1 deck!
        .plugin(tauri_plugin_single_instance::init(|app, args, cwd| {
            focus_main_window(app);
            let paths = extract_openable_paths(&args, Some(&cwd));
            dispatch_external_paths(app, paths);
        }))
        .plugin(tauri_plugin_dialog::init())
        .manage(AppAudioState {
            engine: engine.clone(),
        })
        .setup(move |app| {
            // Handle cold-launch double-clicked audio files passed via Windows shell argv!
            let launch_args: Vec<String> = std::env::args().collect();
            let launch_paths = extract_openable_paths(&launch_args, None);
            if !launch_paths.is_empty() {
                dispatch_external_paths(app.handle(), launch_paths);
            }

            // Handle native Windows OS drag-and-drop directly onto the cassette deck window
            if let Some(main_win) = app.get_webview_window("main") {
                let win_handle = app.handle().clone();
                main_win.on_window_event(move |event| {
                    if let tauri::WindowEvent::DragDrop(dd) = event {
                        match dd {
                            tauri::DragDropEvent::Enter { .. } => {
                                let _ = win_handle.emit("kazetofon://drag-over", true);
                            }
                            tauri::DragDropEvent::Leave => {
                                let _ = win_handle.emit("kazetofon://drag-over", false);
                            }
                            tauri::DragDropEvent::Drop { paths, .. } => {
                                let _ = win_handle.emit("kazetofon://drag-over", false);
                                let str_paths: Vec<String> = paths
                                    .iter()
                                    .map(|p| p.to_string_lossy().to_string())
                                    .collect();
                                dispatch_external_paths(&win_handle, str_paths);
                            }
                            _ => {}
                        }
                    }
                });
            }

            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            get_state,
            set_power,
            play,
            pause,
            stop,
            fast_forward,
            rewind,
            eject,
            seek,
            set_volume,
            set_balance,
            set_dolby,
            set_tape_type,
            set_eq_bands,
            set_repeat_mode,
            set_auto_next,
            next_track,
            prev_track,
            flip_side,
            start_recording,
            stop_recording,
            reset_counter,
            add_paths,
            open_external_paths,
            import_playlist,
            export_playlist,
            load_track_at,
            load_file_direct,
            clear_playlist,
            open_default_apps_settings,
        ])
        .run(tauri::generate_context!())
        .expect("error while running Kazetofon-K1");
}
