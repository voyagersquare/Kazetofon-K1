use serde::{Deserialize, Serialize};
use std::f32::consts::PI;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum TapeType {
    Norm,
    FeCr,
    CrO2,
}

impl Default for TapeType {
    fn default() -> Self {
        Self::Norm
    }
}

/// Standard second-order IIR biquad filter (Direct Form II Transposed).
#[derive(Debug, Clone, Copy)]
pub struct Biquad {
    b0: f32,
    b1: f32,
    b2: f32,
    a1: f32,
    a2: f32,
    z1: f32,
    z2: f32,
}

impl Default for Biquad {
    fn default() -> Self {
        Self::bypass()
    }
}

impl Biquad {
    pub fn bypass() -> Self {
        Self {
            b0: 1.0,
            b1: 0.0,
            b2: 0.0,
            a1: 0.0,
            a2: 0.0,
            z1: 0.0,
            z2: 0.0,
        }
    }

    pub fn low_shelf(sample_rate: f32, freq: f32, gain_db: f32, q: f32) -> Self {
        let a = 10.0_f32.powf(gain_db / 40.0);
        let w0 = 2.0 * PI * (freq.clamp(20.0, sample_rate * 0.45)) / sample_rate;
        let cos_w0 = w0.cos();
        let alpha = w0.sin() / (2.0 * q.max(0.1));
        let two_sqrt_a_alpha = 2.0 * a.sqrt() * alpha;

        let b0 = a * ((a + 1.0) - (a - 1.0) * cos_w0 + two_sqrt_a_alpha);
        let b1 = 2.0 * a * ((a - 1.0) - (a + 1.0) * cos_w0);
        let b2 = a * ((a + 1.0) - (a - 1.0) * cos_w0 - two_sqrt_a_alpha);
        let a0 = (a + 1.0) + (a - 1.0) * cos_w0 + two_sqrt_a_alpha;
        let a1 = -2.0 * ((a - 1.0) + (a + 1.0) * cos_w0);
        let a2 = (a + 1.0) + (a - 1.0) * cos_w0 - two_sqrt_a_alpha;

        Self {
            b0: b0 / a0,
            b1: b1 / a0,
            b2: b2 / a0,
            a1: a1 / a0,
            a2: a2 / a0,
            z1: 0.0,
            z2: 0.0,
        }
    }

    pub fn high_shelf(sample_rate: f32, freq: f32, gain_db: f32, q: f32) -> Self {
        let a = 10.0_f32.powf(gain_db / 40.0);
        let w0 = 2.0 * PI * (freq.clamp(20.0, sample_rate * 0.45)) / sample_rate;
        let cos_w0 = w0.cos();
        let alpha = w0.sin() / (2.0 * q.max(0.1));
        let two_sqrt_a_alpha = 2.0 * a.sqrt() * alpha;

        let b0 = a * ((a + 1.0) + (a - 1.0) * cos_w0 + two_sqrt_a_alpha);
        let b1 = -2.0 * a * ((a - 1.0) + (a + 1.0) * cos_w0);
        let b2 = a * ((a + 1.0) + (a - 1.0) * cos_w0 - two_sqrt_a_alpha);
        let a0 = (a + 1.0) - (a - 1.0) * cos_w0 + two_sqrt_a_alpha;
        let a1 = 2.0 * ((a - 1.0) - (a + 1.0) * cos_w0);
        let a2 = (a + 1.0) - (a - 1.0) * cos_w0 - two_sqrt_a_alpha;

        Self {
            b0: b0 / a0,
            b1: b1 / a0,
            b2: b2 / a0,
            a1: a1 / a0,
            a2: a2 / a0,
            z1: 0.0,
            z2: 0.0,
        }
    }

    pub fn peaking(sample_rate: f32, freq: f32, gain_db: f32, q: f32) -> Self {
        let a = 10.0_f32.powf(gain_db / 40.0);
        let w0 = 2.0 * PI * (freq.clamp(20.0, sample_rate * 0.45)) / sample_rate;
        let cos_w0 = w0.cos();
        let alpha = w0.sin() / (2.0 * q.max(0.1));

        let b0 = 1.0 + alpha * a;
        let b1 = -2.0 * cos_w0;
        let b2 = 1.0 - alpha * a;
        let a0 = 1.0 + alpha / a;
        let a1 = -2.0 * cos_w0;
        let a2 = 1.0 - alpha / a;

        Self {
            b0: b0 / a0,
            b1: b1 / a0,
            b2: b2 / a0,
            a1: a1 / a0,
            a2: a2 / a0,
            z1: 0.0,
            z2: 0.0,
        }
    }

    #[inline]
    pub fn process(&mut self, x: f32) -> f32 {
        let y = self.b0 * x + self.z1;
        self.z1 = self.b1 * x - self.a1 * y + self.z2;
        self.z2 = self.b2 * x - self.a2 * y;
        y
    }

    pub fn reset(&mut self) {
        self.z1 = 0.0;
        self.z2 = 0.0;
    }
}

/// Real-time stereo analog cassette tape EQ (NORM / Fe-Cr / CrO2) + Dolby NR + 5-band Graphic EQ.
pub const EQ_FREQS: [f32; 5] = [60.0, 250.0, 1000.0, 4000.0, 12000.0];

pub struct TapeDsp {
    sample_rate: f32,
    tape_type: TapeType,
    dolby_nr: bool,
    eq_gains_db: [f32; 5],
    low_l: Biquad,
    low_r: Biquad,
    mid_l: Biquad,
    mid_r: Biquad,
    high_l: Biquad,
    high_r: Biquad,
    dolby_l: Biquad,
    dolby_r: Biquad,
    eq_l: [Biquad; 5],
    eq_r: [Biquad; 5],
    rng_state: u32,
}

impl TapeDsp {
    pub fn new(sample_rate: f32) -> Self {
        let mut dsp = Self {
            sample_rate: sample_rate.max(8000.0),
            tape_type: TapeType::Norm,
            dolby_nr: false,
            eq_gains_db: [0.0; 5],
            low_l: Biquad::bypass(),
            low_r: Biquad::bypass(),
            mid_l: Biquad::bypass(),
            mid_r: Biquad::bypass(),
            high_l: Biquad::bypass(),
            high_r: Biquad::bypass(),
            dolby_l: Biquad::bypass(),
            dolby_r: Biquad::bypass(),
            eq_l: [Biquad::bypass(); 5],
            eq_r: [Biquad::bypass(); 5],
            rng_state: 0x1357_9BDF,
        };
        dsp.recompute_filters();
        dsp
    }

    pub fn set_sample_rate(&mut self, sr: f32) {
        if (self.sample_rate - sr).abs() > 1.0 {
            self.sample_rate = sr.max(8000.0);
            self.recompute_filters();
        }
    }

    pub fn configure(&mut self, tape_type: TapeType, dolby_nr: bool, eq_gains_db: [f32; 5]) {
        let eq_changed = self
            .eq_gains_db
            .iter()
            .zip(eq_gains_db.iter())
            .any(|(a, b)| (a - b).abs() > 0.05);
        if self.tape_type != tape_type || self.dolby_nr != dolby_nr || eq_changed {
            self.tape_type = tape_type;
            self.dolby_nr = dolby_nr;
            for i in 0..5 {
                self.eq_gains_db[i] = eq_gains_db[i].clamp(-12.0, 12.0);
            }
            self.recompute_filters();
        }
    }

    fn recompute_filters(&mut self) {
        let sr = self.sample_rate;
        let (low, mid, high) = match self.tape_type {
            TapeType::Norm => (
                Biquad::low_shelf(sr, 120.0, 1.4, 0.707),
                Biquad::peaking(sr, 1800.0, 0.6, 0.9),
                Biquad::high_shelf(sr, 9500.0, -2.0, 0.707),
            ),
            TapeType::FeCr => (
                Biquad::low_shelf(sr, 100.0, 1.8, 0.707),
                Biquad::peaking(sr, 3400.0, 1.3, 1.0),
                Biquad::high_shelf(sr, 10500.0, 0.4, 0.707),
            ),
            TapeType::CrO2 => (
                Biquad::low_shelf(sr, 90.0, 0.6, 0.707),
                Biquad::peaking(sr, 2800.0, 0.5, 0.9),
                Biquad::high_shelf(sr, 8500.0, 2.0, 0.707),
            ),
        };
        self.low_l = low;
        self.low_r = low;
        self.mid_l = mid;
        self.mid_r = mid;
        self.high_l = high;
        self.high_r = high;

        let dolby = if self.dolby_nr {
            Biquad::high_shelf(sr, 4800.0, -2.8, 0.65)
        } else {
            Biquad::bypass()
        };
        self.dolby_l = dolby;
        self.dolby_r = dolby;

        // 5-band Graphic Equalizer (low shelf, 3 peaking mids, high shelf)
        for i in 0..5 {
            let g = self.eq_gains_db[i];
            let flt = if g.abs() < 0.05 {
                Biquad::bypass()
            } else if i == 0 {
                Biquad::low_shelf(sr, EQ_FREQS[i], g, 0.75)
            } else if i == 4 {
                Biquad::high_shelf(sr, EQ_FREQS[i], g, 0.75)
            } else {
                Biquad::peaking(sr, EQ_FREQS[i], g, 1.15)
            };
            self.eq_l[i] = flt;
            self.eq_r[i] = flt;
        }
    }

    #[inline]
    fn next_noise(&mut self) -> f32 {
        let mut x = self.rng_state;
        x ^= x << 13;
        x ^= x >> 17;
        x ^= x << 5;
        self.rng_state = x;
        ((x as f32) / (u32::MAX as f32)) * 2.0 - 1.0
    }

    /// Process a stereo sample pair through Tape EQ, 5-Band Graphic EQ, Dolby NR, and tape warmth.
    #[inline]
    pub fn process_stereo(&mut self, l: f32, r: f32, add_hiss: bool) -> (f32, f32) {
        let mut xl = self.low_l.process(l);
        xl = self.mid_l.process(xl);
        xl = self.high_l.process(xl);
        xl = self.dolby_l.process(xl);

        let mut xr = self.low_r.process(r);
        xr = self.mid_r.process(xr);
        xr = self.high_r.process(xr);
        xr = self.dolby_r.process(xr);

        for i in 0..5 {
            xl = self.eq_l[i].process(xl);
            xr = self.eq_r[i].process(xr);
        }

        if add_hiss {
            let hiss_amp = if self.dolby_nr { 0.00007 } else { 0.00045 };
            xl += self.next_noise() * hiss_amp;
            xr += self.next_noise() * hiss_amp;
        }

        let sat_l = (xl * 1.08).tanh() / 1.08_f32.tanh();
        let sat_r = (xr * 1.08).tanh() / 1.08_f32.tanh();
        (sat_l, sat_r)
    }
}

/// Dual-channel analog galvanometer VU meter physics (IEC 60268-17 style ballistics).
#[derive(Debug, Clone, Copy, Serialize, Deserialize)]
pub struct VuSnapshot {
    /// Left channel VU in dB (-20.0 .. +3.0)
    pub left_db: f32,
    /// Right channel VU in dB (-20.0 .. +3.0)
    pub right_db: f32,
    /// Normalized needle position [0.0 .. 1.0] mapped to dial arc (-39 deg .. +39 deg)
    pub left_norm: f32,
    pub right_norm: f32,
}

impl Default for VuSnapshot {
    fn default() -> Self {
        Self {
            left_db: -20.0,
            right_db: -20.0,
            left_norm: 0.0,
            right_norm: 0.0,
        }
    }
}

#[derive(Debug, Clone)]
pub struct VuBallistics {
    env_l: f32,
    env_r: f32,
    pos_l: f32,
    pos_r: f32,
    vel_l: f32,
    vel_r: f32,
}

impl Default for VuBallistics {
    fn default() -> Self {
        Self {
            env_l: 0.0,
            env_r: 0.0,
            pos_l: 0.0,
            pos_r: 0.0,
            vel_l: 0.0,
            vel_r: 0.0,
        }
    }
}

impl VuBallistics {
    /// Update meter ballistics from a block of stereo samples at `sample_rate`.
    pub fn update_block(&mut self, samples_interleaved: &[f32], sample_rate: f32) -> VuSnapshot {
        if samples_interleaved.is_empty() {
            return self.decay(1.0 / 60.0);
        }
        let frames = (samples_interleaved.len() / 2).max(1);
        let mut sum_l = 0.0_f32;
        let mut sum_r = 0.0_f32;
        for chunk in samples_interleaved.chunks_exact(2) {
            sum_l += chunk[0] * chunk[0];
            sum_r += chunk[1] * chunk[1];
        }
        let rms_l = (sum_l / frames as f32).sqrt();
        let rms_r = (sum_r / frames as f32).sqrt();
        let dt = (frames as f32 / sample_rate.max(8000.0)).clamp(0.001, 0.05);
        self.step(rms_l, rms_r, dt)
    }

    pub fn decay(&mut self, dt: f32) -> VuSnapshot {
        self.step(0.0, 0.0, dt.clamp(0.001, 0.05))
    }

    fn step(&mut self, rms_l: f32, rms_r: f32, dt: f32) -> VuSnapshot {
        // Exponential RMS integration (~140ms rise, ~240ms fall)
        let alpha_up = 1.0 - (-dt / 0.11).exp();
        let alpha_dn = 1.0 - (-dt / 0.22).exp();
        self.env_l += (rms_l - self.env_l) * if rms_l > self.env_l { alpha_up } else { alpha_dn };
        self.env_r += (rms_r - self.env_r) * if rms_r > self.env_r { alpha_up } else { alpha_dn };

        // Map RMS to classic VU dB scale where -12 dBFS RMS reads roughly 0 VU
        let db_l = rms_to_vu_db(self.env_l);
        let db_r = rms_to_vu_db(self.env_r);
        let target_l = vu_db_to_norm(db_l);
        let target_r = vu_db_to_norm(db_r);

        // Second-order spring-damper needle motion (classic analog inertia + tiny overshoot)
        let omega = 22.0_f32; // natural frequency rad/s
        let zeta = 0.78_f32;  // slightly underdamped for authentic physical needle feel
        let acc_l = omega * omega * (target_l - self.pos_l) - 2.0 * zeta * omega * self.vel_l;
        self.vel_l += acc_l * dt;
        self.pos_l = (self.pos_l + self.vel_l * dt).clamp(0.0, 1.04);

        let acc_r = omega * omega * (target_r - self.pos_r) - 2.0 * zeta * omega * self.vel_r;
        self.vel_r += acc_r * dt;
        self.pos_r = (self.pos_r + self.vel_r * dt).clamp(0.0, 1.04);

        VuSnapshot {
            left_db: db_l,
            right_db: db_r,
            left_norm: self.pos_l.clamp(0.0, 1.0),
            right_norm: self.pos_r.clamp(0.0, 1.0),
        }
    }
}

/// Convert linear RMS amplitude [0..1] to VU dB [-20..+3] (0 VU calibrated at -15 dBFS RMS).
pub fn rms_to_vu_db(rms: f32) -> f32 {
    if rms <= 1e-5 {
        return -20.0;
    }
    let dbfs = 20.0 * rms.log10();
    (dbfs + 15.0).clamp(-20.0, 3.0)
}

/// Non-linear analog VU scale mapping (-20 dB -> 0.0, 0 dB -> 0.731, +3 dB -> 1.0),
/// matching the exact printed tick angles in `blender/generate_textures.py`!
pub fn vu_db_to_norm(db: f32) -> f32 {
    const POINTS: [(f32, f32); 9] = [
        (-20.0, 0.000),
        (-10.0, 0.173),
        (-7.0,  0.301),
        (-5.0,  0.404),
        (-3.0,  0.519),
        (-1.0,  0.660),
        (0.0,   0.731),
        (1.5,   0.865),
        (3.0,   1.000),
    ];
    let x = db.clamp(-20.0, 3.0);
    for w in POINTS.windows(2) {
        if x >= w[0].0 && x <= w[1].0 {
            let t = (x - w[0].0) / (w[1].0 - w[0].0);
            return w[0].1 + t * (w[1].1 - w[0].1);
        }
    }
    if x <= -20.0 { 0.0 } else { 1.0 }
}
