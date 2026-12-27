use crate::decoder::{
    decode_audio_file, is_supported_audio_path, probe_metadata, DecodedAudio, TrackMetadata,
};
use crate::dsp::{TapeDsp, TapeType, VuBallistics, VuSnapshot};
use crate::playlist::{is_playlist_path, parse_playlist_file, write_m3u_playlist};
use crate::recorder::{RecordFormat, RecordSource, TapeRecorder};
use serde::{Deserialize, Serialize};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum TransportState {
    Stopped,
    Playing,
    Paused,
    FastForward,
    Rewind,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum RepeatMode {
    Off,
    All,
    One,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum CassetteSide {
    A,
    B,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DeckStateSnapshot {
    pub power: bool,
    pub transport: TransportState,
    pub volume: f32,
    pub balance: f32,
    pub dolby_nr: bool,
    pub tape_type: TapeType,
    pub eq_bands: [f32; 5],
    pub repeat_mode: RepeatMode,
    pub auto_next: bool,
    pub cassette_side: CassetteSide,
    pub is_recording: bool,
    pub record_source: RecordSource,
    pub record_format: RecordFormat,
    pub record_secs: f64,
    pub last_recording_path: Option<String>,
    pub position_secs: f64,
    pub duration_secs: f64,
    pub counter_value: u32,
    pub door_open: bool,
    pub vu: VuSnapshot,
    pub current_index: Option<usize>,
    pub current_track: Option<TrackMetadata>,
    pub playlist: Vec<TrackMetadata>,
    pub output_ready: bool,
}

struct SharedPlayback {
    power: bool,
    transport: TransportState,
    volume: f32,
    balance: f32,
    dolby_nr: bool,
    tape_type: TapeType,
    eq_bands: [f32; 5],
    repeat_mode: RepeatMode,
    auto_next: bool,
    cassette_side: CassetteSide,
    door_open: bool,
    /// Current playback head position in fractional source frames.
    frame_pos: f64,
    /// Motor transport velocity (for realistic analog spin-up/spin-down & FF/REW speed).
    motor_speed: f64,
    /// Offset subtracted from playback seconds for the mechanical 000..999 tape counter.
    counter_zero_secs: f64,
    /// Set by audio callback when a track reaches EOF so controller advances seamlessly off-RT thread.
    pending_track_end: bool,
    audio: Option<Arc<DecodedAudio>>,
    current_index: Option<usize>,
    playlist: Vec<TrackMetadata>,
    dsp: TapeDsp,
    vu_engine: VuBallistics,
    vu_snapshot: VuSnapshot,
    recorder: TapeRecorder,
    last_recording_path: Option<String>,
    output_sample_rate: f32,
}

impl SharedPlayback {
    fn new(output_sample_rate: f32) -> Self {
        Self {
            power: true,
            transport: TransportState::Stopped,
            volume: 0.72,
            balance: 0.0,
            dolby_nr: false,
            tape_type: TapeType::Norm,
            eq_bands: [0.0; 5],
            repeat_mode: RepeatMode::All,
            auto_next: true,
            cassette_side: CassetteSide::A,
            door_open: false,
            frame_pos: 0.0,
            motor_speed: 0.0,
            counter_zero_secs: 0.0,
            pending_track_end: false,
            audio: None,
            current_index: None,
            playlist: Vec::new(),
            dsp: TapeDsp::new(output_sample_rate),
            vu_engine: VuBallistics::default(),
            vu_snapshot: VuSnapshot::default(),
            recorder: TapeRecorder::new(output_sample_rate as u32),
            last_recording_path: None,
            output_sample_rate,
        }
    }

    fn current_position_secs(&self) -> f64 {
        match &self.audio {
            Some(a) if a.sample_rate > 0 => self.frame_pos / a.sample_rate as f64,
            _ => 0.0,
        }
    }

    fn current_duration_secs(&self) -> f64 {
        match &self.audio {
            Some(a) => a.metadata.duration_secs,
            None => 0.0,
        }
    }

    /// Push incoming stereo microphone PCM (from WASAPI CPAL input callback) during Microphone REC.
    pub fn push_mic_block(&mut self, stereo_interleaved: &[f32], sample_rate: f32) {
        if !self.power || !self.recorder.active || self.recorder.source != RecordSource::Microphone {
            return;
        }
        // Apply REC LEVEL knob & L<-C->R balance to microphone input level!
        let gain_master = if self.volume <= 0.001 {
            0.0
        } else {
            self.volume.powf(1.4) * 1.4
        };
        let bal = self.balance.clamp(-1.0, 1.0);
        let gain_l = gain_master * (1.0 - bal.max(0.0));
        let gain_r = gain_master * (1.0 + bal.min(0.0));

        let mut scaled = Vec::with_capacity(stereo_interleaved.len());
        for ch in stereo_interleaved.chunks_exact(2) {
            scaled.push((ch[0] * gain_l).clamp(-1.0, 1.0));
            scaled.push((ch[1] * gain_r).clamp(-1.0, 1.0));
        }
        self.recorder.push_stereo(&scaled);
        // Drive live VU meters directly from incoming microphone signal when idle!
        if self.transport == TransportState::Stopped {
            self.vu_snapshot = self.vu_engine.update_block(&scaled, sample_rate);
        }
    }

    /// Render `out_interleaved` stereo f32 frames at `self.output_sample_rate`.
    pub fn render_block(&mut self, out_interleaved: &mut [f32]) {
        let frames = out_interleaved.len() / 2;
        if frames == 0 {
            return;
        }

        self.dsp.set_sample_rate(self.output_sample_rate);
        self.dsp.configure(self.tape_type, self.dolby_nr, self.eq_bands);

        let target_speed = if !self.power || self.audio.is_none() || self.door_open {
            0.0
        } else {
            match self.transport {
                TransportState::Playing => 1.0,
                TransportState::FastForward => 4.2,
                TransportState::Rewind => -4.2,
                TransportState::Paused | TransportState::Stopped => 0.0,
            }
        };

        let dt_block = frames as f32 / self.output_sample_rate.max(8000.0);

        if !self.power
            || self.audio.is_none()
            || (target_speed == 0.0 && self.motor_speed.abs() < 0.01)
        {
            self.motor_speed = 0.0;
            out_interleaved.fill(0.0);
            // Don't decay mic VU while actively recording microphone
            if !(self.recorder.active && self.recorder.source == RecordSource::Microphone) {
                self.vu_snapshot = self.vu_engine.decay(dt_block);
            }
            return;
        }

        let audio = self.audio.as_ref().unwrap().clone();
        let src_frames = audio.total_frames();
        if src_frames < 2 {
            out_interleaved.fill(0.0);
            self.vu_snapshot = self.vu_engine.decay(dt_block);
            return;
        }

        // Logarithmic human-ear volume taper + L<-C->R stereo balance
        let gain_master = if self.volume <= 0.001 {
            0.0
        } else {
            self.volume.powf(1.85)
        };
        let bal = self.balance.clamp(-1.0, 1.0);
        let gain_l = gain_master * (1.0 - bal.max(0.0));
        let gain_r = gain_master * (1.0 + bal.min(0.0));

        let scrub_atten = match self.transport {
            TransportState::FastForward | TransportState::Rewind => 0.35,
            _ => 1.0,
        };

        let ratio_base = audio.sample_rate as f64 / self.output_sample_rate as f64;
        let speed_coeff = 1.0 - (-1.0 / (self.output_sample_rate as f64 * 0.065)).exp();
        let add_hiss = matches!(self.transport, TransportState::Playing);

        let mut hit_end = false;
        let mut hit_start = false;

        for f in 0..frames {
            self.motor_speed += (target_speed - self.motor_speed) * speed_coeff;
            let idx_f = self.frame_pos;
            if idx_f < 0.0 {
                self.frame_pos = 0.0;
                hit_start = true;
                out_interleaved[f * 2] = 0.0;
                out_interleaved[f * 2 + 1] = 0.0;
                continue;
            }
            if idx_f >= (src_frames - 1) as f64 {
                self.frame_pos = (src_frames - 1) as f64;
                hit_end = true;
                out_interleaved[f * 2] = 0.0;
                out_interleaved[f * 2 + 1] = 0.0;
                continue;
            }

            let i0 = idx_f as usize;
            let frac = (idx_f - i0 as f64) as f32;
            let i1 = (i0 + 1).min(src_frames - 1);

            let sl0 = audio.samples_stereo[i0 * 2];
            let sr0 = audio.samples_stereo[i0 * 2 + 1];
            let sl1 = audio.samples_stereo[i1 * 2];
            let sr1 = audio.samples_stereo[i1 * 2 + 1];

            let raw_l = sl0 + (sl1 - sl0) * frac;
            let raw_r = sr0 + (sr1 - sr0) * frac;

            let (proc_l, proc_r) = self.dsp.process_stereo(raw_l, raw_r, add_hiss);
            out_interleaved[f * 2] = proc_l * gain_l * scrub_atten;
            out_interleaved[f * 2 + 1] = proc_r * gain_r * scrub_atten;

            self.frame_pos += self.motor_speed * ratio_base;
        }

        // Capture processed tape mix directly to recorder when REC Mix is active!
        if self.recorder.active && self.recorder.source == RecordSource::Mix {
            self.recorder.push_stereo(out_interleaved);
        }

        // Authentic AUTO SHUT OFF or auto-advance trigger at tape end
        if hit_end {
            match self.transport {
                TransportState::Playing => {
                    if self.repeat_mode == RepeatMode::One {
                        self.frame_pos = 0.0;
                    } else if self.auto_next && self.playlist.len() > 1 {
                        self.pending_track_end = true;
                        self.transport = TransportState::Stopped;
                        self.motor_speed = 0.0;
                    } else if self.repeat_mode == RepeatMode::All && self.playlist.len() == 1 {
                        self.frame_pos = 0.0;
                    } else {
                        self.transport = TransportState::Stopped;
                        self.motor_speed = 0.0;
                    }
                }
                TransportState::FastForward => {
                    self.transport = TransportState::Stopped;
                    self.motor_speed = 0.0;
                }
                _ => {}
            }
        } else if hit_start && self.transport == TransportState::Rewind {
            self.transport = TransportState::Stopped;
            self.motor_speed = 0.0;
        }

        self.vu_snapshot = self.vu_engine.update_block(out_interleaved, self.output_sample_rate);
    }

    fn snapshot(&self, output_ready: bool) -> DeckStateSnapshot {
        let pos = self.current_position_secs();
        let dur = self.current_duration_secs();
        let rel = (pos - self.counter_zero_secs).max(0.0);
        let counter_val = ((rel * 1.65).floor() as u32) % 1000;

        DeckStateSnapshot {
            power: self.power,
            transport: self.transport,
            volume: self.volume,
            balance: self.balance,
            dolby_nr: self.dolby_nr,
            tape_type: self.tape_type,
            eq_bands: self.eq_bands,
            repeat_mode: self.repeat_mode,
            auto_next: self.auto_next,
            cassette_side: self.cassette_side,
            is_recording: self.recorder.active,
            record_source: self.recorder.source,
            record_format: self.recorder.format,
            record_secs: self.recorder.recorded_secs(),
            last_recording_path: self.last_recording_path.clone(),
            position_secs: pos,
            duration_secs: dur,
            counter_value: counter_val,
            door_open: self.door_open,
            vu: if self.power {
                self.vu_snapshot
            } else {
                VuSnapshot::default()
            },
            current_index: self.current_index,
            current_track: self.audio.as_ref().map(|a| a.metadata.clone()),
            playlist: self.playlist.clone(),
            output_ready,
        }
    }
}

/// Main thread-safe Kazetofon-K1 audio engine controller.
pub struct CassetteEngine {
    shared: Arc<Mutex<SharedPlayback>>,
    output_ready: bool,
    #[cfg(feature = "audio-output")]
    _out_stream: Option<cpal::Stream>,
    #[cfg(feature = "audio-output")]
    in_stream: Mutex<Option<cpal::Stream>>,
}

unsafe impl Send for CassetteEngine {}
unsafe impl Sync for CassetteEngine {}

impl CassetteEngine {
    pub fn new() -> Self {
        #[allow(unused_mut)]
        let mut sr = 44100.0_f32;
        let shared = Arc::new(Mutex::new(SharedPlayback::new(sr)));

        #[cfg(feature = "audio-output")]
        let (stream, output_ready) = Self::init_cpal_stream(shared.clone(), &mut sr);
        #[cfg(not(feature = "audio-output"))]
        let output_ready = false;

        if let Ok(mut guard) = shared.lock() {
            guard.output_sample_rate = sr;
            guard.recorder.sample_rate = sr as u32;
        }

        Self {
            shared,
            output_ready,
            #[cfg(feature = "audio-output")]
            _out_stream: stream,
            #[cfg(feature = "audio-output")]
            in_stream: Mutex::new(None),
        }
    }

    pub fn new_offline(sample_rate: f32) -> Self {
        Self {
            shared: Arc::new(Mutex::new(SharedPlayback::new(sample_rate))),
            output_ready: false,
            #[cfg(feature = "audio-output")]
            _out_stream: None,
            #[cfg(feature = "audio-output")]
            in_stream: Mutex::new(None),
        }
    }

    #[cfg(feature = "audio-output")]
    fn init_cpal_stream(
        shared: Arc<Mutex<SharedPlayback>>,
        out_sr: &mut f32,
    ) -> (Option<cpal::Stream>, bool) {
        use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};

        let host = cpal::default_host();
        let Some(device) = host.default_output_device() else {
            return (None, false);
        };
        let Ok(default_cfg) = device.default_output_config() else {
            return (None, false);
        };
        let channels = default_cfg.channels() as usize;
        *out_sr = default_cfg.sample_rate().0 as f32;
        let cfg: cpal::StreamConfig = default_cfg.into();

        let shared_cb = shared.clone();
        let stream = device.build_output_stream(
            &cfg,
            move |data: &mut [f32], _: &cpal::OutputCallbackInfo| {
                if channels == 2 {
                    if let Ok(mut guard) = shared_cb.try_lock() {
                        guard.render_block(data);
                    } else {
                        data.fill(0.0);
                    }
                } else {
                    let frames = data.len() / channels.max(1);
                    let mut stereo = vec![0.0_f32; frames * 2];
                    if let Ok(mut guard) = shared_cb.try_lock() {
                        guard.render_block(&mut stereo);
                    }
                    for f in 0..frames {
                        for c in 0..channels {
                            data[f * channels + c] = if c == 0 {
                                stereo[f * 2]
                            } else if c == 1 {
                                stereo[f * 2 + 1]
                            } else {
                                0.0
                            };
                        }
                    }
                }
            },
            |err| {
                eprintln!("Kazetofon-K1 audio output error: {err}");
            },
            None,
        );

        match stream {
            Ok(s) => {
                if s.play().is_ok() {
                    (Some(s), true)
                } else {
                    (None, false)
                }
            }
            Err(_) => (None, false),
        }
    }

    #[cfg(feature = "audio-output")]
    fn start_mic_capture(&self) -> Result<u32, String> {
        use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};

        let host = cpal::default_host();
        let device = host
            .default_input_device()
            .ok_or_else(|| "Nema pronađenog mikrofona ili linijskog ulaza.".to_string())?;
        let default_cfg = device
            .default_input_config()
            .map_err(|e| format!("Konfiguracija mikrofona nije dostupna: {e}"))?;
        let channels = default_cfg.channels() as usize;
        let sr = default_cfg.sample_rate().0;
        let cfg: cpal::StreamConfig = default_cfg.into();

        let shared_cb = self.shared.clone();
        let stream = device
            .build_input_stream(
                &cfg,
                move |data: &[f32], _: &cpal::InputCallbackInfo| {
                    let frames = data.len() / channels.max(1);
                    let mut stereo = Vec::with_capacity(frames * 2);
                    for f in 0..frames {
                        let l = data[f * channels];
                        let r = if channels >= 2 { data[f * channels + 1] } else { l };
                        stereo.push(l);
                        stereo.push(r);
                    }
                    if let Ok(mut guard) = shared_cb.try_lock() {
                        guard.push_mic_block(&stereo, sr as f32);
                    }
                },
                |err| {
                    eprintln!("Kazetofon-K1 microphone input error: {err}");
                },
                None,
            )
            .map_err(|e| format!("Ne mogu pokrenuti snimanje mikrofona: {e}"))?;

        stream
            .play()
            .map_err(|e| format!("Ne mogu aktivirati ulazni audio stream: {e}"))?;

        if let Ok(mut guard) = self.in_stream.lock() {
            *guard = Some(stream);
        }
        Ok(sr)
    }

    #[cfg(feature = "audio-output")]
    fn stop_mic_capture(&self) {
        if let Ok(mut guard) = self.in_stream.lock() {
            *guard = None;
        }
    }

    pub fn render_offline_block(&self, out_interleaved: &mut [f32]) {
        if let Ok(mut guard) = self.shared.lock() {
            guard.render_block(out_interleaved);
        }
    }

    pub fn push_offline_mic_block(&self, stereo_interleaved: &[f32], sample_rate: f32) {
        if let Ok(mut guard) = self.shared.lock() {
            guard.push_mic_block(stereo_interleaved, sample_rate);
        }
    }

    pub fn add_paths(&self, paths: &[String]) -> Vec<TrackMetadata> {
        let mut added = Vec::new();
        for p_str in paths {
            let p = Path::new(p_str);
            if p.is_file() && is_playlist_path(p) {
                if let Ok(pl_tracks) = parse_playlist_file(p) {
                    added.extend(pl_tracks);
                }
            } else if p.is_dir() {
                if let Ok(entries) = std::fs::read_dir(p) {
                    let mut files: Vec<_> = entries
                        .filter_map(|e| e.ok().map(|x| x.path()))
                        .filter(|fp| fp.is_file() && is_supported_audio_path(fp))
                        .collect();
                    files.sort();
                    for fp in files {
                        added.push(probe_metadata(&fp));
                    }
                }
            } else if p.is_file() {
                added.push(probe_metadata(p));
            }
        }
        if let Ok(mut guard) = self.shared.lock() {
            guard.playlist.extend(added.clone());
        }
        added
    }

    /// Open one or more files/playlists/folders launched externally (Windows double-click,
    /// "Open with", second-instance forwarding, or OS drag-and-drop). Powers on the deck,
    /// appends any new tracks (reusing existing playlist entry if already queued), and
    /// immediately loads and plays the first opened track.
    pub fn open_external_paths(&self, paths: &[String]) -> Result<DeckStateSnapshot, String> {
        let mut incoming: Vec<TrackMetadata> = Vec::new();
        for p_str in paths {
            let p = Path::new(p_str);
            if p.is_file() && is_playlist_path(p) {
                if let Ok(pl_tracks) = parse_playlist_file(p) {
                    incoming.extend(pl_tracks);
                }
            } else if p.is_dir() {
                if let Ok(entries) = std::fs::read_dir(p) {
                    let mut files: Vec<_> = entries
                        .filter_map(|e| e.ok().map(|x| x.path()))
                        .filter(|fp| fp.is_file() && is_supported_audio_path(fp))
                        .collect();
                    files.sort();
                    for fp in files {
                        incoming.push(probe_metadata(&fp));
                    }
                }
            } else if p.is_file() {
                incoming.push(probe_metadata(p));
            }
        }

        if incoming.is_empty() {
            return Err("Nema valjanih audio datoteka za otvaranje.".to_string());
        }

        let target_index = {
            let mut guard = self.shared.lock().map_err(|_| "lock poisoned")?;
            guard.power = true;
            guard.door_open = false;

            let mut first_idx: Option<usize> = None;
            for item in incoming {
                if let Some(existing_pos) = guard.playlist.iter().position(|t| t.path == item.path) {
                    if first_idx.is_none() {
                        first_idx = Some(existing_pos);
                    }
                } else {
                    let idx = guard.playlist.len();
                    guard.playlist.push(item);
                    if first_idx.is_none() {
                        first_idx = Some(idx);
                    }
                }
            }
            first_idx.unwrap_or(0)
        };

        self.load_track_at(target_index, true)
    }

    pub fn import_playlist(&self, path: &str, autoplay: bool) -> Result<DeckStateSnapshot, String> {
        let tracks = parse_playlist_file(Path::new(path))?;
        if tracks.is_empty() {
            return Err("Playlista ne sadrži valjane audio datoteke.".to_string());
        }
        let start_idx = {
            let mut guard = self.shared.lock().map_err(|_| "lock poisoned")?;
            let idx = guard.playlist.len();
            guard.playlist.extend(tracks);
            idx
        };
        self.load_track_at(start_idx, autoplay)
    }

    pub fn export_playlist(&self, path: &str) -> Result<String, String> {
        let tracks = {
            let guard = self.shared.lock().map_err(|_| "lock poisoned")?;
            guard.playlist.clone()
        };
        if tracks.is_empty() {
            return Err("Popis pjesama je prazan.".to_string());
        }
        let out_p = PathBuf::from(path);
        write_m3u_playlist(&out_p, &tracks)?;
        Ok(out_p.display().to_string())
    }

    pub fn load_track_at(&self, index: usize, autoplay: bool) -> Result<DeckStateSnapshot, String> {
        let path = {
            let guard = self.shared.lock().map_err(|_| "lock poisoned")?;
            guard
                .playlist
                .get(index)
                .map(|t| t.path.clone())
                .ok_or_else(|| format!("track index {index} out of range"))?
        };
        let decoded = decode_audio_file(Path::new(&path)).map_err(|e| e.to_string())?;
        let mut guard = self.shared.lock().map_err(|_| "lock poisoned")?;
        if let Some(entry) = guard.playlist.get_mut(index) {
            *entry = decoded.metadata.clone();
        }
        let len = guard.playlist.len();
        guard.cassette_side = if len > 1 && index >= len.div_ceil(2) {
            CassetteSide::B
        } else {
            CassetteSide::A
        };
        guard.audio = Some(Arc::new(decoded));
        guard.current_index = Some(index);
        guard.frame_pos = 0.0;
        guard.counter_zero_secs = 0.0;
        guard.pending_track_end = false;
        guard.door_open = false;
        guard.transport = if autoplay && guard.power {
            TransportState::Playing
        } else {
            TransportState::Stopped
        };
        Ok(guard.snapshot(self.output_ready))
    }

    pub fn load_file_direct(&self, path: &str, autoplay: bool) -> Result<DeckStateSnapshot, String> {
        let decoded = decode_audio_file(Path::new(path)).map_err(|e| e.to_string())?;
        let mut guard = self.shared.lock().map_err(|_| "lock poisoned")?;
        let idx = if let Some(pos) = guard.playlist.iter().position(|t| t.path == path) {
            guard.playlist[pos] = decoded.metadata.clone();
            pos
        } else {
            guard.playlist.push(decoded.metadata.clone());
            guard.playlist.len() - 1
        };
        guard.audio = Some(Arc::new(decoded));
        guard.current_index = Some(idx);
        guard.frame_pos = 0.0;
        guard.counter_zero_secs = 0.0;
        guard.pending_track_end = false;
        guard.door_open = false;
        guard.transport = if autoplay && guard.power {
            TransportState::Playing
        } else {
            TransportState::Stopped
        };
        Ok(guard.snapshot(self.output_ready))
    }

    pub fn next_track(&self, autoplay: bool) -> Result<DeckStateSnapshot, String> {
        let next_idx = {
            let guard = self.shared.lock().map_err(|_| "lock poisoned")?;
            let len = guard.playlist.len();
            if len == 0 {
                return Ok(guard.snapshot(self.output_ready));
            }
            match guard.current_index {
                Some(cur) if cur + 1 < len => Some(cur + 1),
                Some(_) if guard.repeat_mode == RepeatMode::All => Some(0),
                None => Some(0),
                _ => None,
            }
        };
        if let Some(idx) = next_idx {
            self.load_track_at(idx, autoplay)
        } else {
            Ok(self.state())
        }
    }

    pub fn prev_track(&self, autoplay: bool) -> Result<DeckStateSnapshot, String> {
        let prev_idx = {
            let guard = self.shared.lock().map_err(|_| "lock poisoned")?;
            let len = guard.playlist.len();
            if len == 0 {
                return Ok(guard.snapshot(self.output_ready));
            }
            match guard.current_index {
                Some(cur) if cur > 0 => Some(cur - 1),
                Some(_) if guard.repeat_mode == RepeatMode::All => Some(len - 1),
                Some(0) => Some(0),
                None => Some(0),
                _ => None,
            }
        };
        if let Some(idx) = prev_idx {
            self.load_track_at(idx, autoplay)
        } else {
            Ok(self.state())
        }
    }

    /// Flip between Cassette Side A (first half of playlist) and Side B (second half of playlist)!
    pub fn flip_side(&self) -> Result<DeckStateSnapshot, String> {
        let (target_idx, was_playing) = {
            let mut guard = self.shared.lock().map_err(|_| "lock poisoned")?;
            let next_side = match guard.cassette_side {
                CassetteSide::A => CassetteSide::B,
                CassetteSide::B => CassetteSide::A,
            };
            guard.cassette_side = next_side;
            let playing = guard.transport == TransportState::Playing;
            let len = guard.playlist.len();
            if len <= 1 {
                guard.frame_pos = 0.0;
                guard.counter_zero_secs = 0.0;
                return Ok(guard.snapshot(self.output_ready));
            }
            let mid = len.div_ceil(2);
            let idx = if next_side == CassetteSide::A { 0 } else { mid.min(len - 1) };
            (idx, playing)
        };
        self.load_track_at(target_idx, was_playing)
    }

    pub fn start_recording(
        &self,
        source: RecordSource,
        format: RecordFormat,
        output_path: Option<String>,
    ) -> Result<DeckStateSnapshot, String> {
        let out_path = match output_path {
            Some(p) if !p.trim().is_empty() => PathBuf::from(p),
            _ => default_recording_path(format),
        };

        let sr = match source {
            RecordSource::Microphone => {
                #[cfg(feature = "audio-output")]
                {
                    self.start_mic_capture()?
                }
                #[cfg(not(feature = "audio-output"))]
                {
                    let guard = self.shared.lock().map_err(|_| "lock poisoned")?;
                    guard.output_sample_rate as u32
                }
            }
            RecordSource::Mix => {
                let guard = self.shared.lock().map_err(|_| "lock poisoned")?;
                guard.output_sample_rate as u32
            }
        };

        let mut guard = self.shared.lock().map_err(|_| "lock poisoned")?;
        if !guard.power {
            return Err("Uključi POWER prije snimanja.".to_string());
        }
        guard.door_open = false;
        guard.recorder.start(source, format, sr, out_path);
        Ok(guard.snapshot(self.output_ready))
    }

    pub fn stop_recording(&self) -> Result<DeckStateSnapshot, String> {
        #[cfg(feature = "audio-output")]
        self.stop_mic_capture();

        let saved_path = {
            let mut guard = self.shared.lock().map_err(|_| "lock poisoned")?;
            if !guard.recorder.active {
                return Ok(guard.snapshot(self.output_ready));
            }
            guard.recorder.finish()?
        };

        let meta = probe_metadata(&saved_path);
        let mut guard = self.shared.lock().map_err(|_| "lock poisoned")?;
        guard.last_recording_path = Some(saved_path.display().to_string());
        // Add freshly recorded tape directly into the playlist!
        guard.playlist.push(meta);
        Ok(guard.snapshot(self.output_ready))
    }

    pub fn set_power(&self, on: bool) -> DeckStateSnapshot {
        if !on {
            #[cfg(feature = "audio-output")]
            self.stop_mic_capture();
        }
        let mut guard = self.shared.lock().unwrap();
        guard.power = on;
        if !on {
            guard.transport = TransportState::Stopped;
            guard.motor_speed = 0.0;
            if guard.recorder.active {
                let _ = guard.recorder.finish();
            }
        }
        guard.snapshot(self.output_ready)
    }

    pub fn play(&self) -> DeckStateSnapshot {
        let mut guard = self.shared.lock().unwrap();
        if guard.power && guard.audio.is_some() {
            guard.door_open = false;
            if let Some(a) = &guard.audio {
                if guard.frame_pos >= (a.total_frames().saturating_sub(2)) as f64 {
                    guard.frame_pos = 0.0;
                }
            }
            guard.transport = TransportState::Playing;
        }
        guard.snapshot(self.output_ready)
    }

    pub fn pause(&self) -> DeckStateSnapshot {
        let mut guard = self.shared.lock().unwrap();
        if guard.power && guard.audio.is_some() {
            guard.transport = match guard.transport {
                TransportState::Paused => TransportState::Playing,
                TransportState::Playing => TransportState::Paused,
                other => other,
            };
        }
        guard.snapshot(self.output_ready)
    }

    pub fn stop(&self) -> DeckStateSnapshot {
        let was_rec = {
            let guard = self.shared.lock().unwrap();
            guard.recorder.active
        };
        if was_rec {
            let _ = self.stop_recording();
        }
        let mut guard = self.shared.lock().unwrap();
        guard.transport = TransportState::Stopped;
        guard.snapshot(self.output_ready)
    }

    pub fn fast_forward(&self) -> DeckStateSnapshot {
        let mut guard = self.shared.lock().unwrap();
        if guard.power && guard.audio.is_some() {
            guard.door_open = false;
            guard.transport = if guard.transport == TransportState::FastForward {
                TransportState::Playing
            } else {
                TransportState::FastForward
            };
        }
        guard.snapshot(self.output_ready)
    }

    pub fn rewind(&self) -> DeckStateSnapshot {
        let mut guard = self.shared.lock().unwrap();
        if guard.power && guard.audio.is_some() {
            guard.door_open = false;
            guard.transport = if guard.transport == TransportState::Rewind {
                TransportState::Playing
            } else {
                TransportState::Rewind
            };
        }
        guard.snapshot(self.output_ready)
    }

    pub fn eject(&self) -> DeckStateSnapshot {
        let mut guard = self.shared.lock().unwrap();
        guard.transport = TransportState::Stopped;
        guard.door_open = !guard.door_open;
        guard.snapshot(self.output_ready)
    }

    pub fn seek(&self, secs: f64) -> DeckStateSnapshot {
        let mut guard = self.shared.lock().unwrap();
        if let Some(a) = &guard.audio {
            let max_f = a.total_frames().saturating_sub(1) as f64;
            guard.frame_pos = (secs.max(0.0) * a.sample_rate as f64).min(max_f);
        }
        guard.snapshot(self.output_ready)
    }

    pub fn set_volume(&self, vol: f32) -> DeckStateSnapshot {
        let mut guard = self.shared.lock().unwrap();
        guard.volume = vol.clamp(0.0, 1.0);
        guard.snapshot(self.output_ready)
    }

    pub fn set_balance(&self, balance: f32) -> DeckStateSnapshot {
        let mut guard = self.shared.lock().unwrap();
        guard.balance = balance.clamp(-1.0, 1.0);
        guard.snapshot(self.output_ready)
    }

    pub fn set_dolby(&self, enabled: bool) -> DeckStateSnapshot {
        let mut guard = self.shared.lock().unwrap();
        guard.dolby_nr = enabled;
        guard.snapshot(self.output_ready)
    }

    pub fn set_tape_type(&self, tape_type: TapeType) -> DeckStateSnapshot {
        let mut guard = self.shared.lock().unwrap();
        guard.tape_type = tape_type;
        guard.snapshot(self.output_ready)
    }

    pub fn set_eq_bands(&self, bands: [f32; 5]) -> DeckStateSnapshot {
        let mut guard = self.shared.lock().unwrap();
        for i in 0..5 {
            guard.eq_bands[i] = bands[i].clamp(-12.0, 12.0);
        }
        guard.snapshot(self.output_ready)
    }

    pub fn set_repeat_mode(&self, mode: RepeatMode) -> DeckStateSnapshot {
        let mut guard = self.shared.lock().unwrap();
        guard.repeat_mode = mode;
        guard.snapshot(self.output_ready)
    }

    pub fn set_auto_next(&self, enabled: bool) -> DeckStateSnapshot {
        let mut guard = self.shared.lock().unwrap();
        guard.auto_next = enabled;
        guard.snapshot(self.output_ready)
    }

    pub fn reset_counter(&self) -> DeckStateSnapshot {
        let mut guard = self.shared.lock().unwrap();
        guard.counter_zero_secs = guard.current_position_secs();
        guard.snapshot(self.output_ready)
    }

    pub fn clear_playlist(&self) -> DeckStateSnapshot {
        let mut guard = self.shared.lock().unwrap();
        guard.transport = TransportState::Stopped;
        guard.audio = None;
        guard.current_index = None;
        guard.playlist.clear();
        guard.frame_pos = 0.0;
        guard.counter_zero_secs = 0.0;
        guard.pending_track_end = false;
        guard.cassette_side = CassetteSide::A;
        guard.snapshot(self.output_ready)
    }

    /// Poll latest deck state and seamlessly advance playlist if previous track hit EOF.
    pub fn state(&self) -> DeckStateSnapshot {
        let should_advance = {
            let mut guard = self.shared.lock().unwrap();
            if guard.pending_track_end {
                guard.pending_track_end = false;
                true
            } else {
                false
            }
        };
        if should_advance {
            if let Ok(snap) = self.next_track(true) {
                return snap;
            }
        }
        let guard = self.shared.lock().unwrap();
        guard.snapshot(self.output_ready)
    }
}

fn default_recording_path(format: RecordFormat) -> PathBuf {
    let ext = match format {
        RecordFormat::Wav => "wav",
        RecordFormat::Mp3 => "mp3",
    };
    let ts = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    let base = std::env::var_os("USERPROFILE")
        .or_else(|| std::env::var_os("HOME"))
        .map(|h| PathBuf::from(h).join("Music").join("Kazetofon-K1"))
        .unwrap_or_else(std::env::temp_dir);
    base.join(format!("Kazetofon_REC_{ts}.{ext}"))
}
