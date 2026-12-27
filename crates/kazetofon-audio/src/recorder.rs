use serde::{Deserialize, Serialize};
use std::path::{Path, PathBuf};
use std::process::Command;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum RecordSource {
    /// Record the processed stereo output mix of the cassette deck (with EQ, Tape Bias & Dolby NR).
    Mix,
    /// Record live audio from the system default microphone / line-in (WASAPI on Windows).
    Microphone,
}

impl Default for RecordSource {
    fn default() -> Self {
        Self::Mix
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum RecordFormat {
    Wav,
    Mp3,
}

impl Default for RecordFormat {
    fn default() -> Self {
        Self::Wav
    }
}

/// Captures interleaved stereo f32 PCM audio and writes lossless WAV or 320 kbps MP3 via FFmpeg.
#[derive(Debug)]
pub struct TapeRecorder {
    pub active: bool,
    pub source: RecordSource,
    pub format: RecordFormat,
    pub sample_rate: u32,
    pub output_path: PathBuf,
    samples_stereo: Vec<f32>,
}

impl TapeRecorder {
    pub fn new(sample_rate: u32) -> Self {
        Self {
            active: false,
            source: RecordSource::Mix,
            format: RecordFormat::Wav,
            sample_rate: sample_rate.max(8000),
            output_path: PathBuf::new(),
            samples_stereo: Vec::new(),
        }
    }

    pub fn start(
        &mut self,
        source: RecordSource,
        format: RecordFormat,
        sample_rate: u32,
        output_path: PathBuf,
    ) {
        self.active = true;
        self.source = source;
        self.format = format;
        self.sample_rate = sample_rate.max(8000);
        self.output_path = output_path;
        self.samples_stereo.clear();
    }

    pub fn push_stereo(&mut self, interleaved: &[f32]) {
        if !self.active || interleaved.is_empty() {
            return;
        }
        // Cap in-memory capture at ~30 minutes stereo 44.1kHz (~630 MB max safety ceiling)
        if self.samples_stereo.len() < 44100 * 2 * 60 * 30 {
            self.samples_stereo.extend_from_slice(interleaved);
        }
    }

    pub fn recorded_secs(&self) -> f64 {
        if self.sample_rate == 0 {
            return 0.0;
        }
        (self.samples_stereo.len() / 2) as f64 / self.sample_rate as f64
    }

    /// Finalize recording, flush to WAV (or transcode to MP3 if requested & FFmpeg available).
    pub fn finish(&mut self) -> Result<PathBuf, String> {
        self.active = false;
        if self.samples_stereo.is_empty() {
            return Err("Nema snimljenog zvuka (snimka je prazna).".to_string());
        }

        if let Some(parent) = self.output_path.parent() {
            if !parent.as_os_str().is_empty() {
                let _ = std::fs::create_dir_all(parent);
            }
        }

        match self.format {
            RecordFormat::Wav => {
                let wav_path = ensure_extension(&self.output_path, "wav");
                write_wav_file(&wav_path, &self.samples_stereo, self.sample_rate)?;
                self.samples_stereo.clear();
                Ok(wav_path)
            }
            RecordFormat::Mp3 => {
                let mp3_path = ensure_extension(&self.output_path, "mp3");
                let tmp_wav = mp3_path.with_extension("tmp_rec.wav");
                write_wav_file(&tmp_wav, &self.samples_stereo, self.sample_rate)?;
                self.samples_stereo.clear();

                // Transcode lossless temp WAV -> 320 kbps MP3 via FFmpeg
                let status = Command::new(find_ffmpeg())
                    .args(["-y", "-v", "error", "-i"])
                    .arg(&tmp_wav)
                    .args(["-codec:a", "libmp3lame", "-b:a", "320k"])
                    .arg(&mp3_path)
                    .status();

                match status {
                    Ok(s) if s.success() && mp3_path.exists() => {
                        let _ = std::fs::remove_file(&tmp_wav);
                        Ok(mp3_path)
                    }
                    _ => {
                        // Graceful fallback: keep lossless WAV if ffmpeg isn't installed on Windows
                        let fallback_wav = mp3_path.with_extension("wav");
                        let _ = std::fs::rename(&tmp_wav, &fallback_wav);
                        Ok(fallback_wav)
                    }
                }
            }
        }
    }
}

fn ensure_extension(path: &Path, ext: &str) -> PathBuf {
    if path
        .extension()
        .and_then(|e| e.to_str())
        .map(|e| e.eq_ignore_ascii_case(ext))
        .unwrap_or(false)
    {
        path.to_path_buf()
    } else {
        path.with_extension(ext)
    }
}

fn find_ffmpeg() -> PathBuf {
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let local = dir.join(if cfg!(windows) { "ffmpeg.exe" } else { "ffmpeg" });
            if local.exists() {
                return local;
            }
        }
    }
    PathBuf::from("ffmpeg")
}

pub fn write_wav_file(path: &Path, samples_stereo: &[f32], sample_rate: u32) -> Result<(), String> {
    let spec = hound::WavSpec {
        channels: 2,
        sample_rate,
        bits_per_sample: 16,
        sample_format: hound::SampleFormat::Int,
    };
    let mut writer = hound::WavWriter::create(path, spec)
        .map_err(|e| format!("Ne mogu kreirati WAV datoteku '{}': {e}", path.display()))?;
    for &s in samples_stereo {
        let clamped = s.clamp(-1.0, 1.0);
        let i16_val = (clamped * 32767.0).round() as i16;
        writer
            .write_sample(i16_val)
            .map_err(|e| format!("Greška pri pisanju WAV uzorka: {e}"))?;
    }
    writer
        .finalize()
        .map_err(|e| format!("Greška pri zatvaranju WAV datoteke: {e}"))?;
    Ok(())
}
