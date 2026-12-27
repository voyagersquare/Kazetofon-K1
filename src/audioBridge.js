/**
 * Unified Audio Bridge for Kazetofon-K1:
 *  - Windows Desktop (Tauri v2): drives the native Rust universal audio engine
 *    (Symphonia + FFmpeg fallback + WASAPI CPAL + 5-band Graphic EQ + Tape DSP +
 *    Mix/Mic WAV/MP3 REC + M3U/PLS playlists + Side A/B flip + 60Hz VU).
 *  - Browser Preview mode: full Web Audio API parity with 5-band EQ, L/R balance,
 *    auto-next, Side A/B 2-track analog synth demo cassette, WAV REC capture,
 *    and M3U8 export!
 */

const EQ_FREQS = [60, 250, 1000, 4000, 12000];

const VU_CURVE = [
  [-20.0, 0.000],
  [-10.0, 0.173],
  [-7.0, 0.301],
  [-5.0, 0.404],
  [-3.0, 0.519],
  [-1.0, 0.660],
  [0.0, 0.731],
  [1.5, 0.865],
  [3.0, 1.000],
];

function rmsToVuDb(rms) {
  if (rms <= 1e-5) return -20.0;
  return Math.max(-20.0, Math.min(3.0, 20.0 * Math.log10(rms) + 15.0));
}

function vuDbToNorm(db) {
  const x = Math.max(-20.0, Math.min(3.0, db));
  for (let i = 0; i < VU_CURVE.length - 1; i++) {
    const [x0, y0] = VU_CURVE[i];
    const [x1, y1] = VU_CURVE[i + 1];
    if (x >= x0 && x <= x1) {
      return y0 + ((x - x0) / (x1 - x0)) * (y1 - y0);
    }
  }
  return x <= -20 ? 0 : 1;
}

class WebVuBallistics {
  constructor() {
    this.envL = 0;
    this.envR = 0;
    this.posL = 0;
    this.posR = 0;
    this.velL = 0;
    this.velR = 0;
  }

  step(rmsL, rmsR, dt) {
    const clampedDt = Math.max(0.004, Math.min(0.05, dt));
    const aUp = 1 - Math.exp(-clampedDt / 0.11);
    const aDn = 1 - Math.exp(-clampedDt / 0.22);
    this.envL += (rmsL - this.envL) * (rmsL > this.envL ? aUp : aDn);
    this.envR += (rmsR - this.envR) * (rmsR > this.envR ? aUp : aDn);

    const dbL = rmsToVuDb(this.envL);
    const dbR = rmsToVuDb(this.envR);
    const tgtL = vuDbToNorm(dbL);
    const tgtR = vuDbToNorm(dbR);

    const omega = 22.0;
    const zeta = 0.78;
    const accL = omega * omega * (tgtL - this.posL) - 2 * zeta * omega * this.velL;
    this.velL += accL * clampedDt;
    this.posL = Math.max(0, Math.min(1.04, this.posL + this.velL * clampedDt));

    const accR = omega * omega * (tgtR - this.posR) - 2 * zeta * omega * this.velR;
    this.velR += accR * clampedDt;
    this.posR = Math.max(0, Math.min(1.04, this.posR + this.velR * clampedDt));

    return {
      left_db: dbL,
      right_db: dbR,
      left_norm: Math.max(0, Math.min(1, this.posL)),
      right_norm: Math.max(0, Math.min(1, this.posR)),
    };
  }
}

function encodeStereoWavBlob(chunksL, chunksR, sampleRate) {
  let totalFrames = 0;
  for (const c of chunksL) totalFrames += c.length;
  const bytesPerSample = 2;
  const dataBytes = totalFrames * 2 * bytesPerSample;
  const buf = new ArrayBuffer(44 + dataBytes);
  const view = new DataView(buf);
  const writeStr = (off, s) => {
    for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i));
  };
  writeStr(0, "RIFF");
  view.setUint32(4, 36 + dataBytes, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 2, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 4, true);
  view.setUint16(32, 4, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, dataBytes, true);

  let offset = 44;
  for (let i = 0; i < chunksL.length; i++) {
    const l = chunksL[i];
    const r = chunksR[i];
    for (let j = 0; j < l.length; j++) {
      const sL = Math.max(-1, Math.min(1, l[j]));
      const sR = Math.max(-1, Math.min(1, r[j]));
      view.setInt16(offset, Math.round(sL * 32767), true);
      offset += 2;
      view.setInt16(offset, Math.round(sR * 32767), true);
      offset += 2;
    }
  }
  return new Blob([buf], { type: "audio/wav" });
}

export function isTauriRuntime() {
  return typeof window !== "undefined" && Boolean(window.__TAURI_INTERNALS__ || window.__TAURI__);
}

export class AudioDeckBridge {
  constructor() {
    this.isTauri = isTauriRuntime();
    this.tauriInvoke = null;

    this.state = {
      power: true,
      transport: "stopped",
      volume: 0.72,
      balance: 0.0,
      dolby_nr: false,
      tape_type: "norm",
      eq_bands: [0, 0, 0, 0, 0],
      repeat_mode: "all",
      auto_next: true,
      cassette_side: "A",
      is_recording: false,
      record_source: "mix",
      record_format: "wav",
      record_secs: 0,
      last_recording_path: null,
      position_secs: 0.0,
      duration_secs: 0.0,
      counter_value: 0,
      door_open: false,
      vu: { left_db: -20, right_db: -20, left_norm: 0, right_norm: 0 },
      current_index: null,
      current_track: null,
      playlist: [],
      output_ready: true,
    };

    // Web Audio internals
    this.ctx = null;
    this.source = null;
    this.audioBuffer = null;
    this.webFiles = []; // { meta, file?, buffer?, blobUrl? }
    this.startOffset = 0;
    this.startCtxTime = 0;
    this.counterZeroSecs = 0;
    this.vuBallistics = new WebVuBallistics();
    this.lastPollTime = performance.now();

    // Audio graph nodes
    this.lowShelf = null;
    this.midPeak = null;
    this.highShelf = null;
    this.dolbyFilter = null;
    this.eqNodes = [];
    this.masterGain = null;
    this.panner = null;
    this.analyserL = null;
    this.analyserR = null;
    this.bufL = new Float32Array(512);
    this.bufR = new Float32Array(512);
    this.hissNode = null;
    this.hissGain = null;

    // Web Audio REC state
    this.recNode = null;
    this.recMicStream = null;
    this.recMicSource = null;
    this.recChunksL = [];
    this.recChunksR = [];
    this.recFrames = 0;
    this.lastRecordingBlobUrl = null;
  }

  async init() {
    if (this.isTauri) {
      try {
        if (window.__TAURI__?.core?.invoke) {
          this.tauriInvoke = window.__TAURI__.core.invoke;
        } else {
          const core = await import("@tauri-apps/api/core");
          this.tauriInvoke = core.invoke;
        }
        this.state = await this.tauriInvoke("get_state");
      } catch (err) {
        console.warn("Tauri bridge unavailable, switching to Web Audio engine:", err);
        this.isTauri = false;
      }
    }
    return this.state;
  }

  _ensureWebAudio() {
    if (this.ctx) {
      if (this.ctx.state === "suspended") this.ctx.resume().catch(() => {});
      return this.ctx;
    }
    const AC = window.AudioContext || window.webkitAudioContext;
    this.ctx = new AC();

    this.lowShelf = this.ctx.createBiquadFilter();
    this.lowShelf.type = "lowshelf";
    this.midPeak = this.ctx.createBiquadFilter();
    this.midPeak.type = "peaking";
    this.highShelf = this.ctx.createBiquadFilter();
    this.highShelf.type = "highshelf";
    this.dolbyFilter = this.ctx.createBiquadFilter();
    this.dolbyFilter.type = "highshelf";

    // 5-Band Graphic Equalizer chain
    this.eqNodes = EQ_FREQS.map((freq, idx) => {
      const f = this.ctx.createBiquadFilter();
      f.type = idx === 0 ? "lowshelf" : idx === 4 ? "highshelf" : "peaking";
      f.frequency.value = freq;
      f.Q.value = idx === 0 || idx === 4 ? 0.75 : 1.15;
      f.gain.value = 0;
      return f;
    });

    this.panner = this.ctx.createStereoPanner();
    this.masterGain = this.ctx.createGain();

    const splitter = this.ctx.createChannelSplitter(2);
    this.analyserL = this.ctx.createAnalyser();
    this.analyserR = this.ctx.createAnalyser();
    this.analyserL.fftSize = 512;
    this.analyserR.fftSize = 512;

    this.lowShelf.connect(this.midPeak);
    this.midPeak.connect(this.highShelf);
    this.highShelf.connect(this.dolbyFilter);
    let prev = this.dolbyFilter;
    for (const eq of this.eqNodes) {
      prev.connect(eq);
      prev = eq;
    }
    prev.connect(this.panner);
    this.panner.connect(this.masterGain);
    this.masterGain.connect(this.ctx.destination);

    this.masterGain.connect(splitter);
    splitter.connect(this.analyserL, 0);
    splitter.connect(this.analyserR, 1);

    // Subtle analog tape hiss floor
    const hissBuf = this.ctx.createBuffer(2, this.ctx.sampleRate * 2, this.ctx.sampleRate);
    for (let c = 0; c < 2; c++) {
      const ch = hissBuf.getChannelData(c);
      for (let i = 0; i < ch.length; i++) ch[i] = Math.random() * 2 - 1;
    }
    this.hissNode = this.ctx.createBufferSource();
    this.hissNode.buffer = hissBuf;
    this.hissNode.loop = true;
    const hissFilter = this.ctx.createBiquadFilter();
    hissFilter.type = "bandpass";
    hissFilter.frequency.value = 5200;
    hissFilter.Q.value = 0.6;
    this.hissGain = this.ctx.createGain();
    this.hissGain.gain.value = 0.0;
    this.hissNode.connect(hissFilter);
    hissFilter.connect(this.hissGain);
    this.hissGain.connect(this.masterGain);
    this.hissNode.start();

    this._applyWebDsp();
    return this.ctx;
  }

  _applyWebDsp() {
    if (!this.ctx) return;
    const t = this.ctx.currentTime;
    const presets = {
      norm: { lowF: 120, lowG: 1.5, midF: 1800, midG: 0.6, hiF: 9500, hiG: -2.2 },
      fecr: { lowF: 100, lowG: 1.9, midF: 3400, midG: 1.4, hiF: 10500, hiG: 0.4 },
      cro2: { lowF: 90, lowG: 0.6, midF: 2800, midG: 0.5, hiF: 8500, hiG: 2.2 },
    };
    const p = presets[this.state.tape_type] || presets.norm;
    this.lowShelf.frequency.setTargetAtTime(p.lowF, t, 0.02);
    this.lowShelf.gain.setTargetAtTime(p.lowG, t, 0.02);
    this.midPeak.frequency.setTargetAtTime(p.midF, t, 0.02);
    this.midPeak.gain.setTargetAtTime(p.midG, t, 0.02);
    this.highShelf.frequency.setTargetAtTime(p.hiF, t, 0.02);
    this.highShelf.gain.setTargetAtTime(p.hiG, t, 0.02);

    this.dolbyFilter.frequency.setTargetAtTime(4800, t, 0.02);
    this.dolbyFilter.gain.setTargetAtTime(this.state.dolby_nr ? -3.0 : 0.0, t, 0.02);

    for (let i = 0; i < this.eqNodes.length; i++) {
      this.eqNodes[i].gain.setTargetAtTime(this.state.eq_bands[i] || 0, t, 0.02);
    }

    const gain = this.state.volume <= 0.001 ? 0 : Math.pow(this.state.volume, 1.85);
    this.masterGain.gain.setTargetAtTime(this.state.power ? gain : 0, t, 0.015);
    this.panner.pan.setTargetAtTime(this.state.balance, t, 0.015);

    const hissLevel =
      this.state.power && this.state.transport === "playing"
        ? this.state.dolby_nr
          ? 0.00018
          : 0.0012
        : 0.0;
    this.hissGain.gain.setTargetAtTime(hissLevel, t, 0.04);
  }

  _stopWebSource() {
    if (this.source) {
      try {
        this.source.onended = null;
        this.source.stop();
        this.source.disconnect();
      } catch (_) {}
      this.source = null;
    }
  }

  _startWebSourceAt(offsetSecs) {
    if (!this.audioBuffer || !this.state.power) return;
    const ctx = this._ensureWebAudio();
    this._stopWebSource();

    const clamped = Math.max(0, Math.min(this.audioBuffer.duration - 0.01, offsetSecs));
    const src = ctx.createBufferSource();
    src.buffer = this.audioBuffer;
    src.connect(this.lowShelf);
    src.onended = async () => {
      if (this.source === src && this.state.transport === "playing") {
        this.source = null;
        if (this.state.repeat_mode === "one") {
          this.startOffset = 0;
          this._startWebSourceAt(0);
          return;
        }
        if (this.state.auto_next && this.webFiles.length > 1) {
          const cur = this.state.current_index ?? 0;
          if (cur + 1 < this.webFiles.length) {
            await this.loadTrackAt(cur + 1, true);
            return;
          } else if (this.state.repeat_mode === "all") {
            await this.loadTrackAt(0, true);
            return;
          }
        } else if (this.state.repeat_mode === "all" && this.webFiles.length === 1) {
          this.startOffset = 0;
          this._startWebSourceAt(0);
          return;
        }
        // Authentic AUTO SHUT OFF at tape end
        this.startOffset = this.audioBuffer.duration;
        this.state.position_secs = this.audioBuffer.duration;
        this.state.transport = "stopped";
        this._applyWebDsp();
        if (this.onAutoShutOff) this.onAutoShutOff();
      }
    };
    this.startOffset = clamped;
    this.startCtxTime = ctx.currentTime;
    src.start(0, clamped);
    this.source = src;
    this._applyWebDsp();
  }

  _synthTrack(ctx, bpm, chords, bassNotes, arpNotes, duration = 36.0) {
    const sr = ctx.sampleRate;
    const len = Math.floor(sr * duration);
    const buffer = ctx.createBuffer(2, len, sr);
    const chL = buffer.getChannelData(0);
    const chR = buffer.getChannelData(1);
    const beatDur = 60 / bpm;

    for (let i = 0; i < len; i++) {
      const t = i / sr;
      const beat = t / beatDur;
      const barIdx = Math.floor(beat / 4) % chords.length;
      const beatInBar = beat % 4;
      const barTime = beatInBar * beatDur;
      const subBeat = (beat * 2) % 1;
      const wow = 1 + 0.0012 * Math.sin(2 * Math.PI * 0.45 * t);

      const chord = chords[barIdx];
      const chordEnv = Math.exp(-barTime * 0.65) * Math.min(1, barTime * 40);
      let pad = 0;
      for (let k = 0; k < chord.length; k++) {
        const f = chord[k] * wow;
        pad +=
          (Math.sin(2 * Math.PI * f * t) * 0.55 +
            Math.sin(2 * Math.PI * f * 2 * t) * 0.18 * Math.exp(-barTime * 2.4)) /
          chord.length;
      }
      const panL = 0.58 + 0.32 * Math.sin(2 * Math.PI * 0.85 * t);
      const panR = 1.16 - panL;

      const bassT = beatInBar < 2.5 ? barTime : (beatInBar - 2.5) * beatDur;
      const bassEnv = Math.exp(-bassT * 3.1) * Math.min(1, bassT * 80);
      const bf = bassNotes[barIdx] * wow;
      const bass =
        (Math.sin(2 * Math.PI * bf * t) * 0.7 + Math.sin(2 * Math.PI * bf * 2 * t) * 0.25) *
        bassEnv *
        0.42;

      const kickPhase = (beat % 2) * beatDur;
      const kickEnv = Math.exp(-kickPhase * 13.0);
      const kickFreq = 46 + 90 * Math.exp(-kickPhase * 28.0);
      const kick = Math.sin(2 * Math.PI * kickFreq * kickPhase) * kickEnv * 0.45;

      const hatPhase = subBeat * beatDur * 0.5;
      const hatEnv = Math.exp(-hatPhase * 42.0);
      const hat = ((Math.sin(i * 12.9898) * 43758.5453) % 1) * hatEnv * 0.08;

      const stepIdx = Math.floor(beat * 2) % arpNotes.length;
      const arpT = subBeat * (beatDur * 0.5);
      const arpEnv = Math.exp(-arpT * 7.5) * Math.min(1, arpT * 120);
      const arp = Math.sin(2 * Math.PI * arpNotes[stepIdx] * wow * t) * arpEnv * 0.22;
      const arpL = stepIdx % 2 === 0 ? arp * 0.9 : arp * 0.28;
      const arpR = stepIdx % 2 === 1 ? arp * 0.9 : arp * 0.28;

      const fade = Math.min(1, t * 2.0) * Math.min(1, (duration - t) * 1.5);
      chL[i] = Math.tanh((pad * chordEnv * 0.55 * panL + bass + kick + hat + arpL) * 1.15) * fade * 0.78;
      chR[i] = Math.tanh((pad * chordEnv * 0.55 * panR + bass + kick + hat * 0.7 + arpR) * 1.15) * fade * 0.78;
    }
    return buffer;
  }

  /** Synthesize a 2-sided 1978 Stereo Demo Cassette (Side A + Side B)! */
  async loadDemoCassette(autoplay = true) {
    const ctx = this._ensureWebAudio();
    const sr = ctx.sampleRate;

    const sideABuf = this._synthTrack(
      ctx,
      92,
      [
        [174.61, 220.0, 261.63, 329.63, 392.0],
        [164.81, 196.0, 246.94, 293.66, 392.0],
        [146.83, 220.0, 261.63, 329.63, 349.23],
        [130.81, 196.0, 246.94, 293.66, 329.63],
      ],
      [87.31, 82.41, 73.42, 65.41],
      [523.25, 659.25, 587.33, 440.0, 493.88, 392.0, 440.0, 329.63],
      38.0
    );

    const sideBBuf = this._synthTrack(
      ctx,
      104,
      [
        [196.0, 246.94, 293.66, 369.99, 440.0],
        [164.81, 207.65, 246.94, 329.63, 392.0],
        [146.83, 185.0, 220.0, 277.18, 329.63],
        [130.81, 164.81, 196.0, 246.94, 293.66],
      ],
      [98.0, 82.41, 73.42, 65.41],
      [587.33, 739.99, 659.25, 493.88, 554.37, 440.0, 493.88, 392.0],
      36.0
    );

    const tracks = [
      {
        buffer: sideABuf,
        meta: {
          path: "demo://kazetofon-k1-side-a",
          title: "Midnight Tokyo 1978 (Side A)",
          artist: "Kazetofon K-1 Calibration",
          album: "Demo Cassette • Side A",
          format: "TAPE",
          sample_rate: sr,
          channels: 2,
          duration_secs: 38.0,
          decoder: "web-synth",
        },
      },
      {
        buffer: sideBBuf,
        meta: {
          path: "demo://kazetofon-k1-side-b",
          title: "Adriatic Sunset 1981 (Side B)",
          artist: "Kazetofon K-1 Calibration",
          album: "Demo Cassette • Side B",
          format: "TAPE",
          sample_rate: sr,
          channels: 2,
          duration_secs: 36.0,
          decoder: "web-synth",
        },
      },
    ];

    let firstIdx = -1;
    for (const tr of tracks) {
      const idx = this.webFiles.findIndex((f) => f.meta.path === tr.meta.path);
      if (idx === -1) {
        this.webFiles.push(tr);
        if (firstIdx === -1) firstIdx = this.webFiles.length - 1;
      } else {
        this.webFiles[idx].buffer = tr.buffer;
        if (firstIdx === -1) firstIdx = idx;
      }
    }

    this.state.playlist = this.webFiles.map((f) => f.meta);
    return this.loadTrackAt(firstIdx, autoplay);
  }

  async addWebFiles(fileList, autoplayFirst = true) {
    const files = Array.from(fileList || []);
    if (!files.length) return this.state;
    const firstNewIdx = this.webFiles.length;
    for (const file of files) {
      const ext = (file.name.split(".").pop() || "AUDIO").toUpperCase();
      if (["M3U", "M3U8", "PLS"].includes(ext)) {
        // In browser mode, show friendly note if playlist refers to local filesystem paths
        continue;
      }
      const title = file.name.replace(/\.[^/.]+$/, "");
      this.webFiles.push({
        file,
        buffer: null,
        meta: {
          path: file.name,
          title,
          artist: "Local Audio File",
          album: "",
          format: ext,
          sample_rate: 44100,
          channels: 2,
          duration_secs: 0,
          decoder: "web-audio",
        },
      });
    }
    this.state.playlist = this.webFiles.map((f) => f.meta);
    if (this.webFiles.length > firstNewIdx && (autoplayFirst || this.state.current_index === null)) {
      return this.loadTrackAt(firstNewIdx, autoplayFirst);
    }
    return this.state;
  }

  async openNativeFileDialog(playlistsOnly = false) {
    if (this.isTauri && this.tauriInvoke) {
      try {
        const filters = playlistsOnly
          ? [{ name: "Playliste (.m3u, .m3u8, .pls)", extensions: ["m3u", "m3u8", "pls"] }]
          : [
              {
                name: "Svi audio fajlovi i playliste",
                extensions: [
                  "mp3", "flac", "wav", "ogg", "opus", "aac", "m4a", "wma",
                  "aiff", "aif", "alac", "ape", "wv", "webm", "mka", "mp4",
                  "mkv", "ac3", "dts", "caf", "amr", "mp2", "m3u", "m3u8", "pls",
                ],
              },
              { name: "All Files", extensions: ["*"] },
            ];
        const selected = await this.tauriInvoke("plugin:dialog|open", {
          options: {
            multiple: !playlistsOnly,
            title: playlistsOnly
              ? "Kazetofon-K1 — Učitaj M3U / PLS playlistu"
              : "Kazetofon-K1 — Odaberi audio datoteke",
            filters,
          },
        });
        const paths = Array.isArray(selected) ? selected : selected ? [selected] : [];
        if (paths.length > 0) {
          if (playlistsOnly) {
            this.state = await this.tauriInvoke("import_playlist", {
              path: paths[0],
              autoplay: true,
            });
          } else {
            const prevLen = this.state.playlist.length;
            await this.tauriInvoke("add_paths", { paths });
            this.state = await this.tauriInvoke("load_track_at", {
              index: prevLen,
              autoplay: true,
            });
          }
          return true;
        }
      } catch (e) {
        console.warn("Native dialog failed:", e);
      }
    }
    return false;
  }

  async savePlaylistDialog() {
    if (!this.state.playlist.length) return null;
    if (this.isTauri && this.tauriInvoke) {
      const target = await this.tauriInvoke("plugin:dialog|save", {
        options: {
          title: "Spremi Kazetofon-K1 playlistu (.m3u8)",
          defaultPath: "Kazetofon-K1-Mixtape.m3u8",
          filters: [{ name: "M3U8 Playlista", extensions: ["m3u8", "m3u"] }],
        },
      });
      if (target) {
        return await this.tauriInvoke("export_playlist", { path: target });
      }
      return null;
    }

    // Browser mode: generate & download UTF-8 #EXTM3U file directly!
    let m3u = "#EXTM3U\n";
    for (const tr of this.state.playlist) {
      const dur = Math.round(tr.duration_secs || 0);
      const label = tr.artist ? `${tr.artist} - ${tr.title}` : tr.title;
      m3u += `#EXTINF:${dur},${label}\n${tr.path}\n`;
    }
    const blob = new Blob([m3u], { type: "audio/x-mpegurl;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "Kazetofon-K1-Mixtape.m3u8";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return "Kazetofon-K1-Mixtape.m3u8";
  }

  async loadTrackAt(index, autoplay = true) {
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("load_track_at", { index, autoplay });
      return this.state;
    }

    const entry = this.webFiles[index];
    if (!entry) return this.state;
    const ctx = this._ensureWebAudio();

    if (!entry.buffer && entry.file) {
      const ab = await entry.file.arrayBuffer();
      entry.buffer = await ctx.decodeAudioData(ab.slice(0));
      entry.meta.duration_secs = entry.buffer.duration;
      entry.meta.sample_rate = entry.buffer.sampleRate;
      entry.meta.channels = entry.buffer.numberOfChannels;
    }

    this._stopWebSource();
    this.audioBuffer = entry.buffer;
    this.startOffset = 0;
    this.counterZeroSecs = 0;
    this.state.current_index = index;
    this.state.current_track = entry.meta;
    this.state.duration_secs = entry.buffer ? entry.buffer.duration : 0;
    this.state.position_secs = 0;
    this.state.door_open = false;
    this.state.cassette_side =
      this.webFiles.length > 1 && index >= Math.ceil(this.webFiles.length / 2) ? "B" : "A";
    this.state.playlist = this.webFiles.map((f) => f.meta);

    if (autoplay && this.state.power) {
      this.state.transport = "playing";
      this._startWebSourceAt(0);
    } else {
      this.state.transport = "stopped";
    }
    return this.state;
  }

  async nextTrack(autoplay = true) {
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("next_track", { autoplay });
      return this.state;
    }
    if (!this.webFiles.length) return this.state;
    const cur = this.state.current_index ?? -1;
    const next = cur + 1 < this.webFiles.length ? cur + 1 : 0;
    return this.loadTrackAt(next, autoplay);
  }

  async prevTrack(autoplay = true) {
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("prev_track", { autoplay });
      return this.state;
    }
    if (!this.webFiles.length) return this.state;
    const cur = this.state.current_index ?? 0;
    const prev = cur > 0 ? cur - 1 : this.webFiles.length - 1;
    return this.loadTrackAt(prev, autoplay);
  }

  async flipSide() {
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("flip_side");
      return this.state;
    }
    const nextSide = this.state.cassette_side === "A" ? "B" : "A";
    this.state.cassette_side = nextSide;
    const wasPlaying = this.state.transport === "playing";
    if (this.webFiles.length <= 1) {
      await this.seek(0);
      return this.state;
    }
    const mid = Math.ceil(this.webFiles.length / 2);
    const idx = nextSide === "A" ? 0 : Math.min(mid, this.webFiles.length - 1);
    return this.loadTrackAt(idx, wasPlaying);
  }

  async startRecording(source = "mix", format = "wav") {
    if (!this.state.power) return this.state;
    if (this.isTauri && this.tauriInvoke) {
      let outPath = null;
      try {
        outPath = await this.tauriInvoke("plugin:dialog|save", {
          options: {
            title: "Odaberi lokaciju za REC snimku",
            defaultPath: `Kazetofon_REC.${format}`,
            filters: [
              format === "mp3"
                ? { name: "MP3 Audio (320 kbps)", extensions: ["mp3"] }
                : { name: "WAV Audio (Lossless 16-bit)", extensions: ["wav"] },
            ],
          },
        });
      } catch (_) {}
      this.state = await this.tauriInvoke("start_recording", {
        source,
        format,
        outputPath: outPath,
      });
      return this.state;
    }

    // Browser Preview REC capture (captures real stereo Mix or Microphone PCM -> WAV!)
    const ctx = this._ensureWebAudio();
    this.recChunksL = [];
    this.recChunksR = [];
    this.recFrames = 0;

    const proc = ctx.createScriptProcessor(2048, 2, 2);
    proc.onaudioprocess = (ev) => {
      if (!this.state.is_recording) return;
      const inL = ev.inputBuffer.getChannelData(0);
      const inR = ev.inputBuffer.numberOfChannels > 1 ? ev.inputBuffer.getChannelData(1) : inL;
      this.recChunksL.push(new Float32Array(inL));
      this.recChunksR.push(new Float32Array(inR));
      this.recFrames += inL.length;
      this.state.record_secs = this.recFrames / ctx.sampleRate;
    };

    if (source === "microphone" && navigator.mediaDevices?.getUserMedia) {
      try {
        this.recMicStream = await navigator.mediaDevices.getUserMedia({ audio: true });
        this.recMicSource = ctx.createMediaStreamSource(this.recMicStream);
        this.recMicSource.connect(proc);
      } catch (err) {
        console.warn("Microphone denied, falling back to stereo mix:", err);
        source = "mix";
        this.masterGain.connect(proc);
      }
    } else {
      this.masterGain.connect(proc);
    }

    // Connect processor silently to destination so Web Audio drives its callbacks
    const silent = ctx.createGain();
    silent.gain.value = 0;
    proc.connect(silent);
    silent.connect(ctx.destination);
    this.recNode = proc;

    this.state.is_recording = true;
    this.state.record_source = source;
    this.state.record_format = "wav";
    this.state.record_secs = 0;
    return this.state;
  }

  async stopRecording() {
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("stop_recording");
      return this.state;
    }
    if (!this.state.is_recording) return this.state;
    this.state.is_recording = false;

    try {
      if (this.recNode) {
        this.recNode.disconnect();
        this.recNode.onaudioprocess = null;
        this.recNode = null;
      }
      if (this.recMicSource) {
        this.recMicSource.disconnect();
        this.recMicSource = null;
      }
      if (this.recMicStream) {
        this.recMicStream.getTracks().forEach((t) => t.stop());
        this.recMicStream = null;
      }
    } catch (_) {}

    if (this.recFrames > 0 && this.ctx) {
      const wavBlob = encodeStereoWavBlob(this.recChunksL, this.recChunksR, this.ctx.sampleRate);
      if (this.lastRecordingBlobUrl) URL.revokeObjectURL(this.lastRecordingBlobUrl);
      this.lastRecordingBlobUrl = URL.createObjectURL(wavBlob);

      const dur = this.recFrames / this.ctx.sampleRate;
      const ab = await wavBlob.arrayBuffer();
      const decoded = await this.ctx.decodeAudioData(ab);
      const stamp = new Date().toTimeString().slice(0, 8).replace(/:/g, "-");
      const name = `Kazetofon_REC_${stamp}.wav`;
      const meta = {
        path: name,
        title: `REC Snimka (${stamp})`,
        artist: this.state.record_source === "microphone" ? "MIC Snimka" : "Tape Mix Snimka",
        album: "Kazetofon-K1 REC",
        format: "WAV",
        sample_rate: this.ctx.sampleRate,
        channels: 2,
        duration_secs: dur,
        decoder: "web-recorder",
      };
      this.webFiles.push({ meta, buffer: decoded, blobUrl: this.lastRecordingBlobUrl });
      this.state.playlist = this.webFiles.map((f) => f.meta);
      this.state.last_recording_path = name;
    }
    this.recChunksL = [];
    this.recChunksR = [];
    this.recFrames = 0;
    return this.state;
  }

  async setPower(on) {
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("set_power", { on });
      return this.state;
    }
    this.state.power = on;
    if (!on) {
      if (this.state.is_recording) await this.stopRecording();
      this._stopWebSource();
      this.state.transport = "stopped";
    }
    this._applyWebDsp();
    return this.state;
  }

  async play() {
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("play");
      return this.state;
    }
    if (!this.state.power) return this.state;
    if (!this.audioBuffer) {
      return this.loadDemoCassette(true);
    }
    if (this.startOffset >= this.audioBuffer.duration - 0.05) {
      this.startOffset = 0;
    }
    this.state.door_open = false;
    this.state.transport = "playing";
    this._startWebSourceAt(this.startOffset);
    return this.state;
  }

  async pause() {
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("pause");
      return this.state;
    }
    if (!this.state.power || !this.audioBuffer) return this.state;
    if (this.state.transport === "playing") {
      this.startOffset = this._currentWebPos();
      this._stopWebSource();
      this.state.transport = "paused";
      this._applyWebDsp();
    } else if (this.state.transport === "paused") {
      this.state.transport = "playing";
      this._startWebSourceAt(this.startOffset);
    }
    return this.state;
  }

  async stop() {
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("stop");
      return this.state;
    }
    if (this.state.is_recording) {
      await this.stopRecording();
    }
    if (this.state.transport === "playing") {
      this.startOffset = this._currentWebPos();
    }
    this._stopWebSource();
    this.state.transport = "stopped";
    this._applyWebDsp();
    return this.state;
  }

  async fastForward() {
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("fast_forward");
      return this.state;
    }
    if (!this.state.power || !this.audioBuffer) return this.state;
    if (this.state.transport === "fastforward") {
      this.state.transport = "playing";
      this._startWebSourceAt(this.startOffset);
    } else {
      if (this.state.transport === "playing") this.startOffset = this._currentWebPos();
      this._stopWebSource();
      this.state.door_open = false;
      this.state.transport = "fastforward";
      this._applyWebDsp();
    }
    return this.state;
  }

  async rewind() {
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("rewind");
      return this.state;
    }
    if (!this.state.power || !this.audioBuffer) return this.state;
    if (this.state.transport === "rewind") {
      this.state.transport = "playing";
      this._startWebSourceAt(this.startOffset);
    } else {
      if (this.state.transport === "playing") this.startOffset = this._currentWebPos();
      this._stopWebSource();
      this.state.door_open = false;
      this.state.transport = "rewind";
      this._applyWebDsp();
    }
    return this.state;
  }

  async eject() {
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("eject");
      return this.state;
    }
    if (this.state.transport === "playing") this.startOffset = this._currentWebPos();
    this._stopWebSource();
    this.state.transport = "stopped";
    this.state.door_open = !this.state.door_open;
    this._applyWebDsp();
    return this.state;
  }

  async seek(secs) {
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("seek", { secs });
      return this.state;
    }
    if (!this.audioBuffer) return this.state;
    const clamped = Math.max(0, Math.min(this.audioBuffer.duration, secs));
    this.startOffset = clamped;
    this.state.position_secs = clamped;
    if (this.state.transport === "playing") this._startWebSourceAt(clamped);
    return this.state;
  }

  async setVolume(volume) {
    const v = Math.max(0, Math.min(1, volume));
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("set_volume", { volume: v });
      return this.state;
    }
    this.state.volume = v;
    this._applyWebDsp();
    return this.state;
  }

  async setBalance(balance) {
    const b = Math.max(-1, Math.min(1, balance));
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("set_balance", { balance: b });
      return this.state;
    }
    this.state.balance = b;
    this._applyWebDsp();
    return this.state;
  }

  async setDolby(enabled) {
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("set_dolby", { enabled });
      return this.state;
    }
    this.state.dolby_nr = enabled;
    this._applyWebDsp();
    return this.state;
  }

  async setTapeType(tapeType) {
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("set_tape_type", { tapeType });
      return this.state;
    }
    this.state.tape_type = tapeType;
    this._applyWebDsp();
    return this.state;
  }

  async setEqBands(bands) {
    const clamped = bands.map((g) => Math.max(-12, Math.min(12, Number(g) || 0)));
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("set_eq_bands", { bands: clamped });
      return this.state;
    }
    this.state.eq_bands = clamped;
    this._applyWebDsp();
    return this.state;
  }

  async setRepeatMode(mode) {
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("set_repeat_mode", { mode });
      return this.state;
    }
    this.state.repeat_mode = mode;
    return this.state;
  }

  async resetCounter() {
    if (this.isTauri && this.tauriInvoke) {
      this.state = await this.tauriInvoke("reset_counter");
      return this.state;
    }
    this.counterZeroSecs = this._currentWebPos();
    this.state.counter_value = 0;
    return this.state;
  }

  _currentWebPos() {
    if (!this.audioBuffer) return 0;
    if (this.state.transport === "playing" && this.ctx && this.source) {
      return Math.min(
        this.audioBuffer.duration,
        this.startOffset + (this.ctx.currentTime - this.startCtxTime)
      );
    }
    return this.startOffset;
  }

  async poll() {
    const now = performance.now();
    const dt = (now - this.lastPollTime) / 1000;
    this.lastPollTime = now;

    if (this.isTauri && this.tauriInvoke) {
      try {
        this.state = await this.tauriInvoke("get_state");
      } catch (_) {}
      return this.state;
    }

    if (this.audioBuffer && this.state.power) {
      if (this.state.transport === "fastforward") {
        this.startOffset += dt * 4.5;
        if (this.startOffset >= this.audioBuffer.duration) {
          this.startOffset = this.audioBuffer.duration;
          this.state.transport = "stopped";
          if (this.onAutoShutOff) this.onAutoShutOff();
        }
      } else if (this.state.transport === "rewind") {
        this.startOffset -= dt * 4.5;
        if (this.startOffset <= 0) {
          this.startOffset = 0;
          this.state.transport = "stopped";
          if (this.onAutoShutOff) this.onAutoShutOff();
        }
      }
    }

    const pos = this._currentWebPos();
    this.state.position_secs = pos;
    const rel = Math.max(0, pos - this.counterZeroSecs);
    this.state.counter_value = Math.floor(rel * 1.65) % 1000;

    let rmsL = 0;
    let rmsR = 0;
    if (this.state.power && this.state.transport === "playing" && this.analyserL && this.analyserR) {
      this.analyserL.getFloatTimeDomainData(this.bufL);
      this.analyserR.getFloatTimeDomainData(this.bufR);
      let sL = 0;
      let sR = 0;
      for (let i = 0; i < this.bufL.length; i++) {
        sL += this.bufL[i] * this.bufL[i];
        sR += this.bufR[i] * this.bufR[i];
      }
      rmsL = Math.sqrt(sL / this.bufL.length);
      rmsR = Math.sqrt(sR / this.bufR.length);
    } else if (this.state.power && (this.state.transport === "fastforward" || this.state.transport === "rewind")) {
      rmsL = 0.03 + Math.random() * 0.04;
      rmsR = 0.03 + Math.random() * 0.04;
    }
    this.state.vu = this.state.power
      ? this.vuBallistics.step(rmsL, rmsR, dt)
      : { left_db: -20, right_db: -20, left_norm: 0, right_norm: 0 };

    return this.state;
  }
}
