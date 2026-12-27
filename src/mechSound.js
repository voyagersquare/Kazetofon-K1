/**
 * Procedural Web Audio mechanical cassette-deck foley synthesizer.
 * Recreates tactile 1978 Sony mechanical piano-key clunks, solenoid clicks,
 * toggle switch snicks, power push-button thumps, and cassette door latches.
 */
export class MechanicalSoundEngine {
  constructor() {
    this.ctx = null;
    this.enabled = true;
  }

  _ensureCtx() {
    if (!this.enabled) return null;
    if (!this.ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      this.ctx = new AC();
    }
    if (this.ctx.state === "suspended") {
      this.ctx.resume().catch(() => {});
    }
    return this.ctx;
  }

  _noiseBurst(ctx, duration, filterFreq, q, gainVal, startTime, filterType = "bandpass") {
    const sr = ctx.sampleRate;
    const len = Math.max(1, Math.floor(sr * duration));
    const buf = ctx.createBuffer(1, len, sr);
    const data = buf.getChannelData(0);
    for (let i = 0; i < len; i++) {
      const env = Math.exp((-i / len) * 6.5);
      data[i] = (Math.random() * 2 - 1) * env;
    }
    const src = ctx.createBufferSource();
    src.buffer = buf;

    const flt = ctx.createBiquadFilter();
    flt.type = filterType;
    flt.frequency.setValueAtTime(filterFreq, startTime);
    flt.Q.setValueAtTime(q, startTime);

    const g = ctx.createGain();
    g.gain.setValueAtTime(gainVal, startTime);
    g.gain.exponentialRampToValueAtTime(0.0005, startTime + duration);

    src.connect(flt);
    flt.connect(g);
    g.connect(ctx.destination);
    src.start(startTime);
    src.stop(startTime + duration + 0.01);
  }

  _thump(ctx, freqStart, freqEnd, duration, gainVal, startTime) {
    const osc = ctx.createOscillator();
    osc.type = "triangle";
    osc.frequency.setValueAtTime(freqStart, startTime);
    osc.frequency.exponentialRampToValueAtTime(freqEnd, startTime + duration);

    const g = ctx.createGain();
    g.gain.setValueAtTime(gainVal, startTime);
    g.gain.exponentialRampToValueAtTime(0.0005, startTime + duration);

    osc.connect(g);
    g.connect(ctx.destination);
    osc.start(startTime);
    osc.stop(startTime + duration + 0.01);
  }

  playPianoKey(heavy = true) {
    const ctx = this._ensureCtx();
    if (!ctx) return;
    const t = ctx.currentTime;
    // Initial plastic/aluminum finger contact click
    this._noiseBurst(ctx, 0.022, 2400, 1.8, heavy ? 0.24 : 0.16, t);
    // Mechanical spring latch engagement 18ms later
    this._noiseBurst(ctx, 0.036, 950, 1.2, heavy ? 0.30 : 0.18, t + 0.016);
    this._thump(ctx, heavy ? 175 : 220, 52, 0.055, heavy ? 0.28 : 0.16, t + 0.012);
  }

  playStopRelease() {
    const ctx = this._ensureCtx();
    if (!ctx) return;
    const t = ctx.currentTime;
    // Sharp mechanical spring release clack!
    this._noiseBurst(ctx, 0.030, 1800, 1.4, 0.32, t);
    this._noiseBurst(ctx, 0.045, 620, 1.0, 0.26, t + 0.014);
    this._thump(ctx, 240, 68, 0.06, 0.30, t + 0.005);
  }

  playPowerSwitch(on) {
    const ctx = this._ensureCtx();
    if (!ctx) return;
    const t = ctx.currentTime;
    this._noiseBurst(ctx, 0.028, on ? 1450 : 1100, 1.5, 0.30, t);
    this._thump(ctx, on ? 150 : 120, 44, 0.07, 0.34, t + 0.006);
  }

  playToggleSnick() {
    const ctx = this._ensureCtx();
    if (!ctx) return;
    const t = ctx.currentTime;
    this._noiseBurst(ctx, 0.016, 3600, 2.4, 0.22, t);
    this._thump(ctx, 420, 140, 0.025, 0.14, t);
  }

  playDoorEject(opening) {
    const ctx = this._ensureCtx();
    if (!ctx) return;
    const t = ctx.currentTime;
    // Latch click + damped air-piston slide
    this._noiseBurst(ctx, 0.025, 2100, 1.6, 0.26, t);
    this._noiseBurst(ctx, 0.14, opening ? 780 : 540, 0.8, 0.12, t + 0.02, "lowpass");
    this._thump(ctx, opening ? 140 : 190, 48, 0.08, 0.24, t + (opening ? 0.02 : 0.06));
  }

  playCounterReset() {
    const ctx = this._ensureCtx();
    if (!ctx) return;
    const t = ctx.currentTime;
    for (let i = 0; i < 3; i++) {
      this._noiseBurst(ctx, 0.012, 2900 + i * 350, 2.2, 0.14, t + i * 0.014);
    }
  }

  playCassetteFlip() {
    const ctx = this._ensureCtx();
    if (!ctx) return;
    const t = ctx.currentTime;
    // Door unlatch -> cassette flip plastic click -> firm snap shut
    this._noiseBurst(ctx, 0.024, 2000, 1.5, 0.24, t);
    this._noiseBurst(ctx, 0.032, 1300, 1.2, 0.22, t + 0.11);
    this._thump(ctx, 185, 58, 0.06, 0.24, t + 0.11);
    this._noiseBurst(ctx, 0.028, 1750, 1.6, 0.28, t + 0.23);
    this._thump(ctx, 155, 45, 0.075, 0.30, t + 0.23);
  }
}
