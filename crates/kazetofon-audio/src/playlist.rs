use crate::decoder::{is_supported_audio_path, probe_metadata, TrackMetadata};
use std::fs;
use std::path::{Path, PathBuf};

/// Check whether a path is a supported playlist file (.m3u, .m3u8, .pls).
pub fn is_playlist_path(path: &Path) -> bool {
    path.extension()
        .and_then(|e| e.to_str())
        .map(|ext| matches!(ext.to_ascii_lowercase().as_str(), "m3u" | "m3u8" | "pls"))
        .unwrap_or(false)
}

/// Resolve a playlist entry relative to the playlist's directory.
fn resolve_entry_path(base_dir: &Path, raw: &str) -> PathBuf {
    let trimmed = raw.trim().trim_matches('"');
    // Strip file:// URI prefix if present
    let cleaned = trimmed
        .strip_prefix("file:///")
        .or_else(|| trimmed.strip_prefix("file://"))
        .unwrap_or(trimmed);
    let candidate = PathBuf::from(cleaned);
    if candidate.is_absolute() {
        candidate
    } else {
        base_dir.join(candidate)
    }
}

/// Parse an `.m3u`, `.m3u8`, or `.pls` playlist file into probed `TrackMetadata` items.
pub fn parse_playlist_file(playlist_path: &Path) -> Result<Vec<TrackMetadata>, String> {
    let content = fs::read_to_string(playlist_path)
        .map_err(|e| format!("Ne mogu pročitati playlistu '{}': {e}", playlist_path.display()))?;
    let base_dir = playlist_path.parent().unwrap_or_else(|| Path::new("."));
    let ext = playlist_path
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();

    if ext == "pls" {
        parse_pls(&content, base_dir)
    } else {
        parse_m3u(&content, base_dir)
    }
}

fn parse_m3u(content: &str, base_dir: &Path) -> Result<Vec<TrackMetadata>, String> {
    let mut tracks = Vec::new();
    let mut pending_title: Option<String> = None;
    let mut pending_dur: Option<f64> = None;

    for raw_line in content.lines() {
        let line = raw_line.trim().trim_start_matches('\u{feff}');
        if line.is_empty() {
            continue;
        }
        if let Some(rest) = line.strip_prefix("#EXTINF:") {
            if let Some((dur_s, title_s)) = rest.split_once(',') {
                if let Ok(d) = dur_s.trim().parse::<f64>() {
                    if d > 0.0 {
                        pending_dur = Some(d);
                    }
                }
                let t = title_s.trim();
                if !t.is_empty() {
                    pending_title = Some(t.to_string());
                }
            }
            continue;
        }
        if line.starts_with('#') {
            continue;
        }

        let resolved = resolve_entry_path(base_dir, line);
        if resolved.is_file() && (is_supported_audio_path(&resolved) || resolved.extension().is_some()) {
            let mut meta = probe_metadata(&resolved);
            if let Some(t) = pending_title.take() {
                if let Some((artist, title)) = t.split_once(" - ") {
                    if meta.artist.is_empty() {
                        meta.artist = artist.trim().to_string();
                    }
                    meta.title = title.trim().to_string();
                } else {
                    meta.title = t;
                }
            }
            if let Some(d) = pending_dur.take() {
                if meta.duration_secs <= 0.0 {
                    meta.duration_secs = d;
                }
            }
            tracks.push(meta);
        } else {
            pending_title = None;
            pending_dur = None;
        }
    }

    Ok(tracks)
}

fn parse_pls(content: &str, base_dir: &Path) -> Result<Vec<TrackMetadata>, String> {
    use std::collections::BTreeMap;
    let mut files: BTreeMap<usize, String> = BTreeMap::new();
    let mut titles: BTreeMap<usize, String> = BTreeMap::new();
    let mut lengths: BTreeMap<usize, f64> = BTreeMap::new();

    for raw_line in content.lines() {
        let line = raw_line.trim();
        let Some((k, v)) = line.split_once('=') else {
            continue;
        };
        let kl = k.trim().to_ascii_lowercase();
        let val = v.trim();
        if let Some(n) = kl.strip_prefix("file").and_then(|s| s.parse::<usize>().ok()) {
            files.insert(n, val.to_string());
        } else if let Some(n) = kl.strip_prefix("title").and_then(|s| s.parse::<usize>().ok()) {
            titles.insert(n, val.to_string());
        } else if let Some(n) = kl.strip_prefix("length").and_then(|s| s.parse::<usize>().ok()) {
            if let Ok(d) = val.parse::<f64>() {
                if d > 0.0 {
                    lengths.insert(n, d);
                }
            }
        }
    }

    let mut tracks = Vec::new();
    for (idx, path_str) in files {
        let resolved = resolve_entry_path(base_dir, &path_str);
        if resolved.is_file() {
            let mut meta = probe_metadata(&resolved);
            if let Some(t) = titles.get(&idx) {
                if !t.is_empty() {
                    meta.title = t.clone();
                }
            }
            if let Some(&d) = lengths.get(&idx) {
                if meta.duration_secs <= 0.0 {
                    meta.duration_secs = d;
                }
            }
            tracks.push(meta);
        }
    }
    Ok(tracks)
}

/// Write a standard UTF-8 `#EXTM3U` (`.m3u8` / `.m3u`) playlist file.
pub fn write_m3u_playlist(out_path: &Path, tracks: &[TrackMetadata]) -> Result<(), String> {
    let mut out = String::from("#EXTM3U\n");
    for tr in tracks {
        let dur = tr.duration_secs.round() as i64;
        let label = if tr.artist.is_empty() {
            tr.title.clone()
        } else {
            format!("{} - {}", tr.artist, tr.title)
        };
        out.push_str(&format!("#EXTINF:{dur},{label}\n{}\n", tr.path));
    }
    fs::write(out_path, out)
        .map_err(|e| format!("Ne mogu spremiti playlistu '{}': {e}", out_path.display()))
}
