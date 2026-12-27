pub mod decoder;
pub mod dsp;
pub mod engine;
pub mod playlist;
pub mod recorder;

pub use decoder::{
    decode_audio_file, is_supported_audio_path, probe_metadata, DecodedAudio, TrackMetadata,
    SUPPORTED_EXTENSIONS,
};
pub use dsp::{TapeDsp, TapeType, VuBallistics, VuSnapshot, EQ_FREQS};
pub use engine::{CassetteEngine, CassetteSide, DeckStateSnapshot, RepeatMode, TransportState};
pub use playlist::{is_playlist_path, parse_playlist_file, write_m3u_playlist};
pub use recorder::{RecordFormat, RecordSource, TapeRecorder};

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;
    use std::process::Command;

    fn generate_test_file(name: &str, ext: &str, freq: u32, codec_args: &[&str]) -> Option<PathBuf> {
        let path = std::env::temp_dir().join(format!("kazetofon_{name}.{ext}"));
        let status = Command::new("ffmpeg")
            .args([
                "-y",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                &format!("sine=frequency={freq}:duration=0.45"),
                "-af",
                "volume=4.0",
            ])
            .args(codec_args)
            .arg(&path)
            .status()
            .ok()?;
        if status.success() && path.exists() {
            Some(path)
        } else {
            None
        }
    }

    #[test]
    fn test_vu_scale_monotonic_and_calibrated() {
        assert!((dsp::vu_db_to_norm(-20.0) - 0.0).abs() < 1e-4);
        assert!((dsp::vu_db_to_norm(0.0) - 0.731).abs() < 1e-3);
        assert!((dsp::vu_db_to_norm(3.0) - 1.0).abs() < 1e-4);
        let mut prev = -1.0;
        for db in -20..=3 {
            let n = dsp::vu_db_to_norm(db as f32);
            assert!(n > prev, "VU norm must be strictly monotonic at {db} dB");
            prev = n;
        }
    }

    #[test]
    fn test_tape_dsp_presets_dolby_and_5band_eq() {
        let mut dsp = TapeDsp::new(44100.0);
        let eq_curves = [[0.0; 5], [6.0, 2.0, -1.0, 3.0, 5.0], [-4.0, 0.0, 4.0, 0.0, -3.0]];
        for t in [TapeType::Norm, TapeType::FeCr, TapeType::CrO2] {
            for dolby in [false, true] {
                for eq in eq_curves {
                    dsp.configure(t, dolby, eq);
                    let mut peak = 0.0_f32;
                    for i in 0..2205 {
                        let s = (2.0 * std::f32::consts::PI * 1000.0 * i as f32 / 44100.0).sin() * 0.4;
                        let (l, r) = dsp.process_stereo(s, s, true);
                        assert!(l.is_finite() && r.is_finite());
                        peak = peak.max(l.abs()).max(r.abs());
                    }
                    assert!(peak > 0.15 && peak <= 1.05, "Unexpected DSP peak {peak}");
                }
            }
        }
    }

    #[test]
    fn test_universal_formats_and_playback_engine() {
        let cases: &[(&str, &[&str])] = &[
            ("wav", &["-ac", "2", "-ar", "44100"]),
            ("flac", &["-ac", "2", "-ar", "44100"]),
            ("mp3", &["-ac", "2", "-ar", "44100", "-b:a", "192k"]),
            ("ogg", &["-ac", "2", "-ar", "44100", "-c:a", "libvorbis"]),
            ("opus", &["-ac", "2", "-ar", "48000", "-c:a", "libopus"]),
            ("wma", &["-ac", "2", "-ar", "44100", "-c:a", "wmav2"]),
        ];

        for (ext, args) in cases {
            let Some(path) = generate_test_file("fmt", ext, 440, args) else {
                continue;
            };
            let decoded = decode_audio_file(&path)
                .unwrap_or_else(|e| panic!("Failed to decode {ext}: {e}"));
            assert!(decoded.total_frames() > 8_000, "{ext} decoded too few frames");

            let engine = CassetteEngine::new_offline(44100.0);
            let snap = engine
                .load_file_direct(&path.display().to_string(), true)
                .expect("load_file_direct failed");
            assert_eq!(snap.transport, TransportState::Playing);

            let mut block = vec![0.0_f32; 2048 * 2];
            for _ in 0..6 {
                engine.render_offline_block(&mut block);
            }
            let after = engine.state();
            assert!(after.position_secs > 0.1, "{ext} playback did not advance");
            assert!(after.vu.left_norm > 0.1 && after.vu.right_norm > 0.1);

            let _ = std::fs::remove_file(&path);
        }
    }

    #[test]
    fn test_m3u_playlist_side_flip_auto_next_and_rec_wav_mp3() {
        let Some(t1) = generate_test_file("side_a", "wav", 440, &["-ac", "2", "-ar", "44100"]) else {
            return;
        };
        let Some(t2) = generate_test_file("side_b", "wav", 660, &["-ac", "2", "-ar", "44100"]) else {
            return;
        };

        // 1. Export & import M3U8 playlist
        let engine = CassetteEngine::new_offline(44100.0);
        engine.add_paths(&[t1.display().to_string(), t2.display().to_string()]);
        let m3u_path = std::env::temp_dir().join("kazetofon_test_playlist.m3u8");
        engine
            .export_playlist(&m3u_path.display().to_string())
            .expect("export_playlist failed");

        let engine2 = CassetteEngine::new_offline(44100.0);
        let snap = engine2
            .import_playlist(&m3u_path.display().to_string(), true)
            .expect("import_playlist failed");
        assert_eq!(snap.playlist.len(), 2);
        assert_eq!(snap.cassette_side, CassetteSide::A);
        assert_eq!(snap.current_index, Some(0));

        // 2. Flip Side A -> Side B switches to second half of playlist
        let flipped = engine2.flip_side().expect("flip_side failed");
        assert_eq!(flipped.cassette_side, CassetteSide::B);
        assert_eq!(flipped.current_index, Some(1));

        // 3. Flip back to Side A and test REC stereo mix capture to WAV & MP3
        let back_a = engine2.flip_side().expect("flip back failed");
        assert_eq!(back_a.cassette_side, CassetteSide::A);
        engine2.set_eq_bands([4.0, 1.0, 0.0, 2.0, 3.0]);
        engine2.set_balance(-0.35);

        let rec_wav = std::env::temp_dir().join("kazetofon_test_rec.wav");
        engine2
            .start_recording(RecordSource::Mix, RecordFormat::Wav, Some(rec_wav.display().to_string()))
            .expect("start_recording wav failed");
        let mut block = vec![0.0_f32; 2048 * 2];
        for _ in 0..14 {
            engine2.render_offline_block(&mut block);
        }
        let stopped = engine2.stop_recording().expect("stop_recording wav failed");
        assert!(!stopped.is_recording);
        assert!(rec_wav.exists(), "Recorded WAV file must exist");
        let rec_decoded = decode_audio_file(&rec_wav).expect("Recorded WAV must be playable");
        assert!(rec_decoded.total_frames() > 8000);

        // 4. Test auto-advance when Side A reaches end of track -> moves automatically to track 1
        // Playlist now has 3 tracks (2 original + 1 newly recorded WAV): [0, 1] on Side A, [2] on Side B!
        let st_after_eof = engine2.state();
        assert_eq!(st_after_eof.playlist.len(), 3);
        assert_eq!(st_after_eof.current_index, Some(1));
        assert_eq!(st_after_eof.cassette_side, CassetteSide::A);

        // 5. Test MP3 recording transcode
        let rec_mp3 = std::env::temp_dir().join("kazetofon_test_rec.mp3");
        engine2
            .start_recording(RecordSource::Microphone, RecordFormat::Mp3, Some(rec_mp3.display().to_string()))
            .expect("start_recording mic mp3 failed");
        let fake_mic: Vec<f32> = (0..8820 * 2).map(|i| ((i as f32) * 0.05).sin() * 0.3).collect();
        engine2.push_offline_mic_block(&fake_mic, 44100.0);
        let mp3_done = engine2.stop_recording().expect("stop_recording mp3 failed");
        let saved = PathBuf::from(mp3_done.last_recording_path.expect("missing saved recording path"));
        assert!(saved.exists(), "Saved MP3/WAV recording must exist");

        let _ = std::fs::remove_file(&t1);
        let _ = std::fs::remove_file(&t2);
        let _ = std::fs::remove_file(&m3u_path);
        let _ = std::fs::remove_file(&rec_wav);
        let _ = std::fs::remove_file(&saved);
    }

    #[test]
    fn test_open_external_paths_double_click_behavior() {
        let Some(t1) = generate_test_file("dbl_1", "mp3", 440, &["-ac", "2", "-ar", "44100", "-b:a", "128k"]) else {
            return;
        };
        let Some(t2) = generate_test_file("dbl_2", "flac", 554, &["-ac", "2", "-ar", "44100"]) else {
            let _ = std::fs::remove_file(&t1);
            return;
        };

        let engine = CassetteEngine::new_offline(44100.0);
        // Simulate double-clicking t1 while deck is powered off
        engine.set_power(false);
        let s1 = engine
            .open_external_paths(&[t1.display().to_string()])
            .expect("cold double-click open failed");
        assert!(s1.power, "Deck should automatically power on when opening a file");
        assert_eq!(s1.transport, TransportState::Playing);
        assert_eq!(s1.current_index, Some(0));
        assert_eq!(s1.playlist.len(), 1);

        // Simulate double-clicking t2 while app is already running
        let s2 = engine
            .open_external_paths(&[t2.display().to_string()])
            .expect("warm double-click open failed");
        assert_eq!(s2.transport, TransportState::Playing);
        assert_eq!(s2.current_index, Some(1));
        assert_eq!(s2.playlist.len(), 2);

        // Double-clicking t1 again should reuse existing playlist entry (no duplicate)
        let s3 = engine
            .open_external_paths(&[t1.display().to_string()])
            .expect("re-open existing file failed");
        assert_eq!(s3.playlist.len(), 2);
        assert_eq!(s3.current_index, Some(0));
        assert_eq!(s3.transport, TransportState::Playing);

        let _ = std::fs::remove_file(&t1);
        let _ = std::fs::remove_file(&t2);
    }
}
