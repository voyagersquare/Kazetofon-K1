use kazetofon_audio::{
    CassetteEngine, DeckStateSnapshot, RecordFormat, RecordSource, RepeatMode, TapeType,
    TrackMetadata,
};
use std::sync::Arc;
use tauri::State;

pub struct AppAudioState {
    pub engine: Arc<CassetteEngine>,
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

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let engine = Arc::new(CassetteEngine::new());

    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .manage(AppAudioState { engine })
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
            import_playlist,
            export_playlist,
            load_track_at,
            load_file_direct,
            clear_playlist,
        ])
        .run(tauri::generate_context!())
        .expect("error while running Kazetofon-K1");
}
