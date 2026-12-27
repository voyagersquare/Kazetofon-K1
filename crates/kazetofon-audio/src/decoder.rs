use serde::{Deserialize, Serialize};
use std::fs::File;
use std::path::{Path, PathBuf};
use std::process::Command;
use symphonia::core::audio::SampleBuffer;
use symphonia::core::codecs::{DecoderOptions, CODEC_TYPE_NULL};
use symphonia::core::errors::Error as SymphoniaError;
use symphonia::core::formats::FormatOptions;
use symphonia::core::io::MediaSourceStream;
use symphonia::core::meta::{MetadataOptions, StandardTagKey};
use symphonia::core::probe::Hint;
use thiserror::Error;

/// Broad list of supported audio (and audio-track) extensions handled natively
/// via Symphonia or transparently via FFmpeg fallback.
pub const SUPPORTED_EXTENSIONS: &[&str] = &[
    "mp3", "flac", "wav", "ogg", "oga", "opus", "aac", "m4a", "mp4", "wma",
    "aiff", "aif", "aifc", "alac", "ape", "wv", "webm", "mka", "mkv", "ac3",
    "dts", "caf", "amr", "mp2", "mp1", "spx", "tak", "tta", "mpc", "ofr",
];

#[derive(Debug, Error)]
pub enum DecodeError {
    #[error("Failed to open audio file '{0}': {1}")]
    Io(String, std::io::Error),
    #[error("No playable audio track found in '{0}'")]
    NoAudioTrack(String),
    #[error("Could not decode '{path}' with native Symphonia ({symphonia_err}) or FFmpeg fallback ({ffmpeg_err})")]
    UnsupportedFormat {
        path: String,
        symphonia_err: String,
        ffmpeg_err: String,
    },
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TrackMetadata {
    pub path: String,
    pub title: String,
    pub artist: String,
    pub album: String,
    pub format: String,
    pub sample_rate: u32,
    pub channels: u16,
    pub duration_secs: f64,
    pub decoder: String,
}

#[derive(Debug, Clone)]
pub struct DecodedAudio {
    pub metadata: TrackMetadata,
    /// Interleaved stereo PCM samples (L, R, L, R, ...) normalized in [-1.0, 1.0].
    pub samples_stereo: Vec<f32>,
    pub sample_rate: u32,
}

impl DecodedAudio {
    pub fn total_frames(&self) -> usize {
        self.samples_stereo.len() / 2
    }
}

pub fn is_supported_audio_path(path: &Path) -> bool {
    path.extension()
        .and_then(|e| e.to_str())
        .map(|ext| {
            let lower = ext.to_ascii_lowercase();
            SUPPORTED_EXTENSIONS.contains(&lower.as_str())
        })
        .unwrap_or(false)
}

/// Decode ANY audio file into stereo f32 PCM.
/// 1) Tries native in-process Symphonia first (MP3, FLAC, WAV, OGG/Vorbis, AAC, M4A, ALAC, AIFF, MKV/WebM).
/// 2) Automatically falls back to FFmpeg for WMA, OPUS, APE, WavPack, AC3, DTS, AMR, etc.
pub fn decode_audio_file(path: &Path) -> Result<DecodedAudio, DecodeError> {
    match decode_with_symphonia(path) {
        Ok(decoded) => Ok(decoded),
        Err(symphonia_err) => match decode_with_ffmpeg(path) {
            Ok(decoded) => Ok(decoded),
            Err(ffmpeg_err) => Err(DecodeError::UnsupportedFormat {
                path: path.display().to_string(),
                symphonia_err,
                ffmpeg_err,
            }),
        },
    }
}

/// Fast metadata probe without decoding the full waveform (used for building playlists quickly).
pub fn probe_metadata(path: &Path) -> TrackMetadata {
    let fallback_title = path
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or("Untitled Tape")
        .to_string();
    let format = path
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("AUDIO")
        .to_ascii_uppercase();

    let mut meta = TrackMetadata {
        path: path.display().to_string(),
        title: fallback_title,
        artist: String::new(),
        album: String::new(),
        format,
        sample_rate: 44100,
        channels: 2,
        duration_secs: 0.0,
        decoder: "symphonia".to_string(),
    };

    if let Ok(file) = File::open(path) {
        let mss = MediaSourceStream::new(Box::new(file), Default::default());
        let mut hint = Hint::new();
        if let Some(ext) = path.extension().and_then(|e| e.to_str()) {
            hint.with_extension(ext);
        }
        if let Ok(mut probed) = symphonia::default::get_probe().format(
            &hint,
            mss,
            &FormatOptions::default(),
            &MetadataOptions::default(),
        ) {
            extract_symphonia_tags(&mut probed, &mut meta);
            if let Some(track) = probed
                .format
                .tracks()
                .iter()
                .find(|t| t.codec_params.codec != CODEC_TYPE_NULL)
            {
                if let Some(sr) = track.codec_params.sample_rate {
                    meta.sample_rate = sr;
                }
                if let Some(ch) = track.codec_params.channels {
                    meta.channels = ch.count() as u16;
                }
                if let (Some(n_frames), Some(sr)) =
                    (track.codec_params.n_frames, track.codec_params.sample_rate)
                {
                    if sr > 0 {
                        meta.duration_secs = n_frames as f64 / sr as f64;
                    }
                }
            }
            return meta;
        }
    }

    // Fallback quick ffprobe duration/tag check for exotic formats (WMA, OPUS, APE, etc.)
    if let Some((dur, title, artist, sr)) = probe_with_ffprobe(path) {
        if dur > 0.0 {
            meta.duration_secs = dur;
        }
        if !title.is_empty() {
            meta.title = title;
        }
        if !artist.is_empty() {
            meta.artist = artist;
        }
        if sr > 0 {
            meta.sample_rate = sr;
        }
        meta.decoder = "ffmpeg".to_string();
    }
    meta
}

fn extract_symphonia_tags(
    probed: &mut symphonia::core::probe::ProbeResult,
    meta: &mut TrackMetadata,
) {
    let mut read_rev = |rev: &symphonia::core::meta::MetadataRevision| {
        for tag in rev.tags() {
            match tag.std_key {
                Some(StandardTagKey::TrackTitle) => {
                    let s = tag.value.to_string();
                    if !s.trim().is_empty() {
                        meta.title = s;
                    }
                }
                Some(StandardTagKey::Artist) | Some(StandardTagKey::AlbumArtist) => {
                    let s = tag.value.to_string();
                    if meta.artist.is_empty() && !s.trim().is_empty() {
                        meta.artist = s;
                    }
                }
                Some(StandardTagKey::Album) => {
                    let s = tag.value.to_string();
                    if !s.trim().is_empty() {
                        meta.album = s;
                    }
                }
                _ => {}
            }
        }
    };

    if let Some(m) = probed.metadata.get() {
        if let Some(rev) = m.current() {
            read_rev(rev);
        }
    }
    if let Some(rev) = probed.format.metadata().current() {
        read_rev(rev);
    }
}

fn decode_with_symphonia(path: &Path) -> Result<DecodedAudio, String> {
    let file = File::open(path).map_err(|e| format!("io: {e}"))?;
    let mss = MediaSourceStream::new(Box::new(file), Default::default());
    let mut hint = Hint::new();
    if let Some(ext) = path.extension().and_then(|e| e.to_str()) {
        hint.with_extension(ext);
    }

    let mut probed = symphonia::default::get_probe()
        .format(
            &hint,
            mss,
            &FormatOptions::default(),
            &MetadataOptions::default(),
        )
        .map_err(|e| format!("probe: {e}"))?;

    let fallback_title = path
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or("Untitled Tape")
        .to_string();
    let format_str = path
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("AUDIO")
        .to_ascii_uppercase();

    let mut meta = TrackMetadata {
        path: path.display().to_string(),
        title: fallback_title,
        artist: String::new(),
        album: String::new(),
        format: format_str,
        sample_rate: 44100,
        channels: 2,
        duration_secs: 0.0,
        decoder: "symphonia".to_string(),
    };
    extract_symphonia_tags(&mut probed, &mut meta);

    let (track_id, codec_params) = {
        let track = probed
            .format
            .tracks()
            .iter()
            .find(|t| t.codec_params.codec != CODEC_TYPE_NULL)
            .ok_or_else(|| "no audio track".to_string())?;
        (track.id, track.codec_params.clone())
    };

    let mut decoder = symphonia::default::get_codecs()
        .make(&codec_params, &DecoderOptions::default())
        .map_err(|e| format!("codec: {e}"))?;

    let mut sample_rate = codec_params.sample_rate.unwrap_or(44100);
    let mut orig_channels = codec_params.channels.map(|c| c.count()).unwrap_or(2);
    let mut samples_stereo: Vec<f32> = Vec::new();
    let mut sample_buf: Option<SampleBuffer<f32>> = None;

    loop {
        let packet = match probed.format.next_packet() {
            Ok(p) => p,
            Err(SymphoniaError::IoError(ref e))
                if e.kind() == std::io::ErrorKind::UnexpectedEof =>
            {
                break;
            }
            Err(SymphoniaError::ResetRequired) => {
                decoder.reset();
                continue;
            }
            Err(e) => {
                if !samples_stereo.is_empty() {
                    break;
                }
                return Err(format!("packet: {e}"));
            }
        };

        if packet.track_id() != track_id {
            continue;
        }

        match decoder.decode(&packet) {
            Ok(decoded) => {
                let spec = *decoded.spec();
                sample_rate = spec.rate;
                let ch = spec.channels.count().max(1);
                orig_channels = ch;

                let needed = decoded.capacity() as u64;
                let need_realloc = sample_buf
                    .as_ref()
                    .map(|b| (b.capacity() as u64) < needed)
                    .unwrap_or(true);
                if need_realloc {
                    sample_buf = Some(SampleBuffer::<f32>::new(needed, spec));
                }
                let buf = sample_buf.as_mut().unwrap();
                buf.copy_interleaved_ref(decoded);
                let slice = buf.samples();

                match ch {
                    1 => {
                        samples_stereo.reserve(slice.len() * 2);
                        for &s in slice {
                            samples_stereo.push(s);
                            samples_stereo.push(s);
                        }
                    }
                    2 => {
                        samples_stereo.extend_from_slice(slice);
                    }
                    n => {
                        // Clean stereo fold-down for multichannel surround files (5.1/7.1)
                        let frames = slice.len() / n;
                        samples_stereo.reserve(frames * 2);
                        for frame in slice.chunks_exact(n) {
                            let l = frame[0];
                            let r = frame[1];
                            let c = if n >= 3 { frame[2] * 0.707 } else { 0.0 };
                            samples_stereo.push((l + c).clamp(-1.0, 1.0));
                            samples_stereo.push((r + c).clamp(-1.0, 1.0));
                        }
                    }
                }
            }
            Err(SymphoniaError::DecodeError(_)) => continue,
            Err(SymphoniaError::IoError(_)) => break,
            Err(e) => {
                if !samples_stereo.is_empty() {
                    break;
                }
                return Err(format!("decode: {e}"));
            }
        }
    }

    if samples_stereo.is_empty() {
        return Err("decoded zero samples".to_string());
    }

    meta.sample_rate = sample_rate;
    meta.channels = orig_channels as u16;
    meta.duration_secs = (samples_stereo.len() / 2) as f64 / sample_rate as f64;

    Ok(DecodedAudio {
        metadata: meta,
        samples_stereo,
        sample_rate,
    })
}

fn find_ffmpeg_binary(name: &str) -> PathBuf {
    // Check next to executable first (supports bundled portable Windows ffmpeg.exe!)
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let candidate = dir.join(if cfg!(windows) {
                format!("{name}.exe")
            } else {
                name.to_string()
            });
            if candidate.exists() {
                return candidate;
            }
        }
    }
    PathBuf::from(name)
}

fn probe_with_ffprobe(path: &Path) -> Option<(f64, String, String, u32)> {
    let bin = find_ffmpeg_binary("ffprobe");
    let out = Command::new(bin)
        .args([
            "-v",
            "error",
            "-show_entries",
            "format=duration:format_tags=title,artist:stream=sample_rate",
            "-of",
            "default=noprint_wrappers=1",
        ])
        .arg(path)
        .output()
        .ok()?;
    if !out.status.success() {
        return None;
    }
    let text = String::from_utf8_lossy(&out.stdout);
    let mut dur = 0.0_f64;
    let mut title = String::new();
    let mut artist = String::new();
    let mut sr = 44100_u32;
    for line in text.lines() {
        if let Some((k, v)) = line.split_once('=') {
            match k.trim().to_ascii_lowercase().as_str() {
                "duration" => dur = v.trim().parse().unwrap_or(0.0),
                "tag:title" => title = v.trim().to_string(),
                "tag:artist" => artist = v.trim().to_string(),
                "sample_rate" => sr = v.trim().parse().unwrap_or(44100),
                _ => {}
            }
        }
    }
    Some((dur, title, artist, sr))
}

fn decode_with_ffmpeg(path: &Path) -> Result<DecodedAudio, String> {
    let bin = find_ffmpeg_binary("ffmpeg");
    let target_sr = 44100_u32;
    let output = Command::new(bin)
        .args([
            "-v",
            "error",
            "-i",
        ])
        .arg(path)
        .args([
            "-vn",
            "-sn",
            "-dn",
            "-f",
            "f32le",
            "-acodec",
            "pcm_f32le",
            "-ac",
            "2",
            "-ar",
            "44100",
            "pipe:1",
        ])
        .output()
        .map_err(|e| format!("spawn ffmpeg: {e}"))?;

    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        return Err(format!("ffmpeg exited with error: {}", stderr.trim()));
    }

    let bytes = output.stdout;
    if bytes.len() < 8 {
        return Err("ffmpeg returned empty audio stream".to_string());
    }

    let num_samples = bytes.len() / 4;
    let mut samples_stereo = Vec::with_capacity(num_samples);
    for chunk in bytes.chunks_exact(4) {
        samples_stereo.push(f32::from_le_bytes([chunk[0], chunk[1], chunk[2], chunk[3]]));
    }
    if samples_stereo.len() % 2 != 0 {
        samples_stereo.pop();
    }

    let mut meta = probe_metadata(path);
    meta.sample_rate = target_sr;
    meta.channels = 2;
    meta.duration_secs = (samples_stereo.len() / 2) as f64 / target_sr as f64;
    meta.decoder = "ffmpeg".to_string();

    Ok(DecodedAudio {
        metadata: meta,
        samples_stereo,
        sample_rate: target_sr,
    })
}
