/**
 * Photorealistic 60 FPS Blender-Layer Compositor for Kazetofon-K1.
 *
 * Loads the exact Blender Cycles renders + camera-projected `layout.json`
 * coordinates and composites:
 *  - Brushed aluminum base chassis + grounded floor shadow
 *  - Power switch depression + warm incandescent VU tungsten lamp crossfade
 *  - Physically damped dual analog VU needles behind subtle glass glint
 *  - Live 3D vintage cassette shell, growing/shrinking magnetic tape packs,
 *    hand-typed track label, and 60fps rotating 3D spindle hubs
 *  - Smoothly rolling 3-digit mechanical tape counter drums + reset button
 *  - 7 individually latchable mechanical piano keys
 *  - Dolby NR metal paddle switch & Tape Select 3-way lever
 *  - 25-frame radial anisotropic Blender spun-aluminum volume knob
 */

function loadImage(src) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`Failed to load image: ${src}`));
    img.src = src;
  });
}

export class DeckCanvasRenderer {
  constructor(canvas, baseUrl = "/deck/") {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.baseUrl = baseUrl;
    this.layout = null;
    this.images = {};
    this.knobImages = [];
    this.ready = false;

    // Smooth animation state
    this.lampGlow = 1.0; // warm tungsten filament fade 0..1
    this.reelAngleL = 0.0;
    this.reelAngleR = 0.0;
    this.smoothCounter = 0.0;
    this.momentaryKey = null; // 'stop' | 'eject' | 'rec' | 'reset'
    this.momentaryUntil = 0;
    this.hoveredControl = null;
    this.dragOver = false;
  }

  async loadAssets() {
    const res = await fetch(`${this.baseUrl}layout.json`);
    if (!res.ok) throw new Error("Failed to fetch deck layout.json");
    this.layout = await res.json();

    const tasks = [];
    tasks.push(
      loadImage(`${this.baseUrl}deck_base.png`).then((img) => {
        this.images.deck_base = img;
      })
    );

    for (const [key, spec] of Object.entries(this.layout.sprites)) {
      tasks.push(
        loadImage(`${this.baseUrl}${spec.file}`).then((img) => {
          this.images[key] = img;
        })
      );
    }

    this.knobImages = new Array(this.layout.knob.frames.length);
    this.layout.knob.frames.forEach((relPath, idx) => {
      tasks.push(
        loadImage(`${this.baseUrl}${relPath}`).then((img) => {
          this.knobImages[idx] = img;
        })
      );
    });

    await Promise.all(tasks);
    this.canvas.width = this.layout.width;
    this.canvas.height = this.layout.height;
    this.ready = true;
    return this.layout;
  }

  flashMomentary(keyName, ms = 190) {
    this.momentaryKey = keyName;
    this.momentaryUntil = performance.now() + ms;
  }

  /** Map client mouse/pointer coordinates to exact 1600x700 Blender canvas coordinates. */
  clientToCanvas(clientX, clientY) {
    const rect = this.canvas.getBoundingClientRect();
    return {
      x: ((clientX - rect.left) / rect.width) * this.layout.width,
      y: ((clientY - rect.top) / rect.height) * this.layout.height,
    };
  }

  hitTest(x, y) {
    if (!this.layout) return null;
    // Check dual-concentric REC LEVEL knob (inner spun cap = volume, outer collar ring = L<-C->R balance!)
    const k = this.layout.knob;
    const dx = x - k.cx;
    const dy = y - k.cy;
    const dist = Math.hypot(dx, dy);
    const innerR = Math.min(k.w, k.h) * 0.36;
    const outerR = Math.max(k.w, k.h) * 0.54;
    if (dist <= innerR) {
      return { id: "volume_knob", label: "REC LEVEL / VOLUME (Povuci gore/dolje ili scroll)" };
    }
    if (dist <= outerR) {
      return { id: "balance_ring", label: "BALANCE L ← C → R (Povuci lijevo/desno, dupli klik = C)" };
    }

    const labels = {
      power: "POWER (Uključi / Isključi)",
      key_eject: "EJECT — Otvori audio datoteke",
      key_rew: "REWIND (Premotaj unatrag)",
      key_stop: "STOP (Zaustavi reprodukciju / snimanje)",
      key_play: "PLAY (Reproduciraj)",
      key_ff: "FAST FORWARD (Premotaj unaprijed)",
      key_rec: "REC — Započni / Zaustavi snimanje (WAV / MP3)",
      key_pause: "PAUSE (Pauziraj)",
      dolby: "DOLBY NR (Redukcija šuma)",
      tape_select: "TAPE SELECT (NORM / Fe-Cr / CrO2)",
      counter_reset: "TAPE COUNTER RESET (000)",
      headphones: "HEADPHONES — Otvori ladicu (Kazete / EQ / REC)",
      mic: "MIC — Snimanje mikrofona / Zvuk tipki",
      cassette_door: "KAZETA — Klikni za otvaranje ili povuci fajlove ovdje",
    };

    // Priority order: smaller interactive switches before big cassette_door
    const order = [
      "power",
      "counter_reset",
      "key_eject",
      "key_rew",
      "key_stop",
      "key_play",
      "key_ff",
      "key_rec",
      "key_pause",
      "dolby",
      "tape_select",
      "headphones",
      "mic",
      "cassette_door",
    ];
    for (const id of order) {
      const r = this.layout.controls[id];
      if (!r) continue;
      if (x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h) {
        return { id, label: labels[id] || id, rect: r };
      }
    }
    return null;
  }

  _drawSprite(key, alpha = 1.0) {
    const img = this.images[key];
    const spec = this.layout.sprites[key];
    if (!img || !spec) return;
    const ctx = this.ctx;
    if (alpha < 0.999) {
      ctx.save();
      ctx.globalAlpha = alpha;
      ctx.drawImage(img, spec.x, spec.y, spec.w, spec.h);
      ctx.restore();
    } else {
      ctx.drawImage(img, spec.x, spec.y, spec.w, spec.h);
    }
  }

  render(state, dt) {
    if (!this.ready) return;
    const ctx = this.ctx;
    const now = performance.now();
    const clampedDt = Math.min(0.05, Math.max(0.001, dt));

    ctx.clearRect(0, 0, this.layout.width, this.layout.height);

    // 1. Base Blender Cycles Brushed-Aluminum Chassis
    ctx.drawImage(this.images.deck_base, 0, 0, this.layout.width, this.layout.height);

    // 2. Power Push-Button State + Warm Tungsten VU Backlight Crossfade
    const targetLamp = state.power ? 1.0 : 0.0;
    this.lampGlow += (targetLamp - this.lampGlow) * Math.min(1, clampedDt * 8.5);
    if (state.power) {
      this._drawSprite("power_on");
    }
    if (this.lampGlow > 0.01) {
      this._drawSprite("vu_lit", this.lampGlow);
    }

    // 3. Dual Analog Ballistic VU Meter Needles (clipped precisely inside Blender VU window!)
    this._drawVuNeedles(state);

    // 4. Cassette Bay: Animated Tape Spools, 3D Cassette Shell, Dynamic Label, Spinning Spindles
    this._updateReelPhysics(state, clampedDt);
    this._drawCassetteBay(state);

    // 5. Mechanical Rolling 3-Digit Tape Counter + Reset Button
    this._drawMechanicalCounter(state, clampedDt);
    if (this.momentaryKey === "reset" && now < this.momentaryUntil) {
      this._drawSprite("counter_reset_pressed");
    }

    // 6. Dolby NR Metal Paddle Switch & Tape Select 3-Way Lever
    if (state.dolby_nr) {
      this._drawSprite("dolby_on");
    }
    if (state.tape_type === "fecr") {
      this._drawSprite("tape_fecr");
    } else if (state.tape_type === "cro2") {
      this._drawSprite("tape_cro2");
    }

    // 7. 7 Mechanical Piano-Key Transport Levers (supports simultaneous Play + Pause + REC!)
    const activeKeys = new Set();
    if (state.transport === "playing") activeKeys.add("play");
    if (state.transport === "paused") {
      activeKeys.add("play");
      activeKeys.add("pause");
    }
    if (state.transport === "fastforward") activeKeys.add("ff");
    if (state.transport === "rewind") activeKeys.add("rew");
    if (state.door_open) activeKeys.add("eject");
    if (state.is_recording) activeKeys.add("rec");
    if (this.momentaryKey && now < this.momentaryUntil) {
      activeKeys.add(this.momentaryKey);
    }
    for (const k of ["eject", "rew", "stop", "play", "ff", "rec", "pause"]) {
      if (activeKeys.has(k)) {
        this._drawSprite(`key_${k}_pressed`);
      }
    }

    // 8. 25-Frame Blender Radial Anisotropic Spun-Aluminum REC LEVEL / Volume Knob
    const k = this.layout.knob;
    const frameIdx = Math.round(Math.max(0, Math.min(1, state.volume)) * (this.knobImages.length - 1));
    const kImg = this.knobImages[frameIdx];
    if (kImg) {
      ctx.drawImage(kImg, k.x, k.y, k.w, k.h);
    }

    // 8b. Outer Concentric Balance Ring Indicator (L <- C -> R) around the outer aluminum collar!
    this._drawBalanceRingIndicator(state.balance ?? 0);

    // 8c. Authentic Vintage Ruby-Red REC Indicator LED next to "● REC LEVEL" (1276.0, 372.8)
    if (state.power && state.is_recording) {
      this._drawRecLed(now);
    }

    // 9. Subtle Drag-and-Drop Cassette Insert Halo
    if (this.dragOver && this.layout.controls.cassette_door) {
      const dr = this.layout.controls.cassette_door;
      ctx.save();
      ctx.strokeStyle = "rgba(255, 198, 92, 0.92)";
      ctx.lineWidth = 4;
      ctx.setLineDash([12, 8]);
      ctx.strokeRect(dr.x + 8, dr.y + 8, dr.w - 16, dr.h - 16);
      ctx.fillStyle = "rgba(20, 16, 10, 0.55)";
      ctx.fillRect(dr.x + 12, dr.y + 12, dr.w - 24, dr.h - 24);
      ctx.fillStyle = "#ffe3a8";
      ctx.font = "600 22px system-ui, -apple-system, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText("UBACI KAZETU (DROP AUDIO)", dr.x + dr.w / 2, dr.y + dr.h / 2);
      ctx.restore();
    }
  }

  _updateReelPhysics(state, dt) {
    let speed = 0;
    if (state.power && !state.door_open) {
      if (state.transport === "playing") speed = 1.6;
      else if (state.transport === "fastforward") speed = 9.5;
      else if (state.transport === "rewind") speed = -9.5;
    }
    if (speed === 0) return;

    const progress =
      state.duration_secs > 0.1
        ? Math.max(0, Math.min(1, state.position_secs / state.duration_secs))
        : 0.35;
    // Real cassette reel angular physics: smaller tape pack spins faster!
    const rL = 1.0 - 0.48 * progress;
    const rR = 0.52 + 0.48 * progress;
    this.reelAngleL -= (speed / rL) * dt;
    this.reelAngleR -= (speed / rR) * dt;
  }

  _drawVuNeedles(state) {
    const vu = this.layout.vu;
    const ctx = this.ctx;
    const minRad = (vu.min_deg * Math.PI) / 180;
    const maxRad = (vu.max_deg * Math.PI) / 180;

    const normL = state.power ? state.vu?.left_norm ?? 0 : 0;
    const normR = state.power ? state.vu?.right_norm ?? 0 : 0;
    const angL = minRad + normL * (maxRad - minRad);
    const angR = minRad + normR * (maxRad - minRad);

    ctx.save();
    ctx.beginPath();
    ctx.rect(vu.clip.x, vu.clip.y, vu.clip.w, vu.clip.h);
    ctx.clip();

    const drawSingleNeedle = (pivot, angle) => {
      const tipX = pivot.x + Math.sin(angle) * vu.needle_length;
      const tipY = pivot.y - Math.cos(angle) * vu.needle_length;

      // Soft physical shadow cast onto warm ivory dial plate
      ctx.save();
      ctx.strokeStyle = "rgba(15, 12, 8, 0.24)";
      ctx.lineWidth = 3.2;
      ctx.lineCap = "round";
      ctx.beginPath();
      ctx.moveTo(pivot.x + 2.5, pivot.y + 3.0);
      ctx.lineTo(tipX + 2.5, tipY + 3.0);
      ctx.stroke();

      // Tapered precision black galvanometer needle
      ctx.strokeStyle = "#141517";
      ctx.lineWidth = 2.1;
      ctx.beginPath();
      ctx.moveTo(pivot.x, pivot.y);
      ctx.lineTo(tipX, tipY);
      ctx.stroke();

      // Subtle crimson/warm sheen near needle tip when VU lamp glows
      if (this.lampGlow > 0.2) {
        ctx.strokeStyle = `rgba(255, 215, 145, ${0.18 * this.lampGlow})`;
        ctx.lineWidth = 0.9;
        ctx.beginPath();
        ctx.moveTo(pivot.x - 0.6, pivot.y);
        ctx.lineTo(tipX - 0.6, tipY);
        ctx.stroke();
      }
      ctx.restore();
    };

    drawSingleNeedle(vu.left_pivot, angL);
    drawSingleNeedle(vu.right_pivot, angR);

    // Subtle glass specular reflection band OVER the needles so they sit behind glass!
    const grad = ctx.createLinearGradient(vu.clip.x, vu.clip.y, vu.clip.x + vu.clip.w * 0.45, vu.clip.y + vu.clip.h);
    grad.addColorStop(0.0, "rgba(255,255,255,0.09)");
    grad.addColorStop(0.35, "rgba(255,255,255,0.02)");
    grad.addColorStop(0.65, "rgba(255,255,255,0.0)");
    grad.addColorStop(1.0, "rgba(255,255,255,0.04)");
    ctx.fillStyle = grad;
    ctx.fillRect(vu.clip.x, vu.clip.y, vu.clip.w, vu.clip.h);

    ctx.restore();
  }

  _drawSpindle(cx, cy, radius, angle) {
    const img = this.images.spindle_hub;
    if (!img) return;
    const ctx = this.ctx;
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(angle);
    const size = radius * 2.18;
    ctx.drawImage(img, -size / 2, -size / 2, size, size);
    ctx.restore();
  }

  _drawCassetteBay(state) {
    const sp = this.layout.spindles;
    const ctx = this.ctx;
    const hasTape = Boolean(state.current_track);

    if (state.door_open) {
      this._drawSprite("door_open");
      return;
    }

    if (hasTape) {
      const progress =
        state.duration_secs > 0.1
          ? Math.max(0, Math.min(1, state.position_secs / state.duration_secs))
          : 0.2;

      // 1. Overlay the Blender-rendered 3D Cassette Shell matching Tape Select (NORM / Fe-Cr / CrO2)
      const cassKey = `cassette_${state.tape_type}`;
      this._drawSprite(cassKey in this.layout.sprites ? cassKey : "cassette_norm");

      // 2. Inside the exact camera-projected cassette viewing window, draw live growing/shrinking
      //    magnetic tape packs, rotating toothed cassette reels, and Blender 3D spindles!
      const cw = sp.cassette_window;
      ctx.save();
      ctx.beginPath();
      ctx.roundRect(cw.x + 1, cw.y + 1, cw.w - 2, cw.h - 2, 3);
      ctx.clip();

      // Dark tape cavity backdrop inside cassette window
      ctx.fillStyle = "#141210";
      ctx.fillRect(cw.x, cw.y, cw.w, cw.h);

      // Subtle vintage graduated scale marks along the center of the cassette window
      ctx.strokeStyle = "rgba(220, 215, 200, 0.20)";
      ctx.lineWidth = 1;
      for (let i = 1; i <= 5; i++) {
        const tx = cw.x + (cw.w * i) / 6;
        ctx.beginPath();
        ctx.moveTo(tx, cw.y + cw.h - 8);
        ctx.lineTo(tx, cw.y + cw.h - 2);
        ctx.stroke();
      }

      const minPackR = sp.radius * 1.15;
      const maxPackR = sp.radius * 2.35;
      // Left reel = supply spool (shrinks as tape plays), Right reel = take-up spool (grows)
      const rLeft = maxPackR - (maxPackR - minPackR) * progress;
      const rRight = minPackR + (maxPackR - minPackR) * progress;

      const tapeBase =
        state.tape_type === "cro2" ? "#252228" : state.tape_type === "fecr" ? "#3f2919" : "#4a2c1b";

      const drawPack = (cx, cy, outerR, angle) => {
        const g = ctx.createRadialGradient(cx, cy, sp.radius * 0.92, cx, cy, outerR);
        g.addColorStop(0.0, "#1c130e");
        g.addColorStop(0.55, tapeBase);
        g.addColorStop(0.92, "#241710");
        g.addColorStop(1.0, "#100b08");
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(cx, cy, outerR, 0, Math.PI * 2);
        ctx.fill();

        // Concentric wound tape sheen rings
        ctx.strokeStyle = "rgba(255, 225, 195, 0.07)";
        ctx.lineWidth = 1;
        for (let r = sp.radius * 1.25; r < outerR - 2; r += 3.5) {
          ctx.beginPath();
          ctx.arc(cx, cy, r, 0, Math.PI * 2);
          ctx.stroke();
        }

        // White molded cassette reel hub ring with 6 rotating drive splines
        ctx.save();
        ctx.translate(cx, cy);
        ctx.rotate(angle);
        ctx.strokeStyle = "rgba(238, 235, 226, 0.90)";
        ctx.lineWidth = 3.8;
        ctx.beginPath();
        ctx.arc(0, 0, sp.radius * 0.98, 0, Math.PI * 2);
        ctx.stroke();
        for (let i = 0; i < 6; i++) {
          const a = (i * Math.PI) / 3;
          ctx.fillStyle = "rgba(244, 242, 236, 0.96)";
          ctx.beginPath();
          ctx.arc(Math.cos(a) * sp.radius * 0.78, Math.sin(a) * sp.radius * 0.78, 2.0, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      };

      drawPack(sp.left.x, sp.left.y, rLeft, this.reelAngleL);
      drawPack(sp.right.x, sp.right.y, rRight, this.reelAngleR);

      // Draw spinning Blender 3D spindles centered inside the cassette hubs
      this._drawSpindle(sp.left.x, sp.left.y, sp.radius * 0.78, this.reelAngleL);
      this._drawSpindle(sp.right.x, sp.right.y, sp.radius * 0.78, this.reelAngleR);

      // Recessed top shadow + subtle acrylic glass highlight across cassette window
      const wSh = ctx.createLinearGradient(0, cw.y, 0, cw.y + cw.h);
      wSh.addColorStop(0.0, "rgba(0,0,0,0.48)");
      wSh.addColorStop(0.22, "rgba(255,255,255,0.06)");
      wSh.addColorStop(0.75, "rgba(0,0,0,0.0)");
      wSh.addColorStop(1.0, "rgba(0,0,0,0.35)");
      ctx.fillStyle = wSh;
      ctx.fillRect(cw.x, cw.y, cw.w, cw.h);
      ctx.restore();

      // 3. Print active track title cleanly onto the top paper label strip of the cassette!
      const bay = this.layout.sprites[cassKey] || this.layout.sprites.cassette_norm;
      if (bay && state.current_track) {
        ctx.save();
        const labelX = bay.x + bay.w * 0.5;
        const labelY = bay.y + bay.h * 0.175;
        const maxW = bay.w * 0.72;
        const rawTitle = state.current_track.title || "Untitled Tape";
        ctx.font = "700 12.5px 'Courier New', monospace";
        ctx.fillStyle = state.tape_type === "cro2" ? "rgba(235, 240, 246, 0.92)" : "rgba(24, 26, 32, 0.90)";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        let display = rawTitle;
        while (ctx.measureText(display).width > maxW && display.length > 4) {
          display = display.slice(0, -2) + "…";
        }
        ctx.fillText(display, labelX, labelY);

        // Side B authentic cassette square badge overlay (replaces printed "A" at exact pixel box!)
        if (state.cassette_side === "B") {
          const bx = bay.x + 55;
          const by = bay.y + 90;
          const bw = 22;
          const bh = 20;
          const badgeColors = {
            norm: "#b93028",
            fecr: "#9a6328",
            cro2: "#2c82a4",
          };
          ctx.fillStyle = badgeColors[state.tape_type] || badgeColors.norm;
          ctx.fillRect(bx, by, bw, bh);
          ctx.fillStyle = "#f2f0ea";
          ctx.font = "700 14px 'Liberation Sans', sans-serif";
          ctx.fillText("B", bx + bw / 2, by + bh / 2 + 1);
        }
        ctx.restore();
      }
    } else {
      // Empty cassette well — still spin the physical spindles when testing/idle!
      this._drawSpindle(sp.left.x, sp.left.y, sp.radius, this.reelAngleL);
      this._drawSpindle(sp.right.x, sp.right.y, sp.radius, this.reelAngleR);
    }
  }

  _drawBalanceRingIndicator(balance) {
    const k = this.layout.knob;
    const ctx = this.ctx;
    const rCollarIn = Math.min(k.w, k.h) * 0.39;
    const rCollarOut = Math.min(k.w, k.h) * 0.485;
    // Sweep -65 deg (Full Left) .. 0 deg (12 o'clock Center) .. +65 deg (Full Right)
    const ang = (balance * 65 * Math.PI) / 180;

    ctx.save();
    ctx.translate(k.cx, k.cy);

    // Subtle warm-amber hover highlight ring when hovering outer balance collar
    if (this.hoveredControl === "balance_ring") {
      ctx.strokeStyle = "rgba(242, 183, 92, 0.45)";
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.arc(0, 0, (rCollarIn + rCollarOut) * 0.5, -Math.PI * 0.88, -Math.PI * 0.12);
      ctx.stroke();
    }

    // Machined pointer notch on the outer concentric collar ring
    const s = Math.sin(ang);
    const c = Math.cos(ang);
    const x0 = s * rCollarIn;
    const y0 = -c * rCollarIn;
    const x1 = s * rCollarOut;
    const y1 = -c * rCollarOut;

    // Dark recessed groove + bright amber/silver tip when panned off-center
    ctx.strokeStyle = "rgba(18, 20, 24, 0.92)";
    ctx.lineWidth = 4.6;
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(x0, y0);
    ctx.lineTo(x1, y1);
    ctx.stroke();

    ctx.strokeStyle = Math.abs(balance) < 0.03 ? "rgba(230, 234, 240, 0.85)" : "#f2b75c";
    ctx.lineWidth = 2.0;
    ctx.beginPath();
    ctx.moveTo(x0 + s * 2, y0 - c * 2);
    ctx.lineTo(x1 - s * 1, y1 + c * 1);
    ctx.stroke();

    ctx.restore();
  }

  _drawRecLed(now) {
    const ctx = this.ctx;
    const lx = 1276.0;
    const ly = 372.8;
    // Gentle authentic analog power ripple pulse
    const pulse = 0.92 + 0.08 * Math.sin(now * 0.008);

    ctx.save();
    // Soft ruby-red diffuse glow onto brushed aluminum faceplate
    const halo = ctx.createRadialGradient(lx, ly, 1.5, lx, ly, 22);
    halo.addColorStop(0.0, `rgba(255, 55, 38, ${0.85 * pulse})`);
    halo.addColorStop(0.35, `rgba(235, 24, 18, ${0.42 * pulse})`);
    halo.addColorStop(1.0, "rgba(220, 10, 10, 0.0)");
    ctx.fillStyle = halo;
    ctx.beginPath();
    ctx.arc(lx, ly, 22, 0, Math.PI * 2);
    ctx.fill();

    // Jewel-like ruby LED core
    const core = ctx.createRadialGradient(lx - 1.2, ly - 1.2, 0.5, lx, ly, 5.2);
    core.addColorStop(0.0, "#ffd8c4");
    core.addColorStop(0.35, "#ff3324");
    core.addColorStop(0.85, "#b80d0a");
    core.addColorStop(1.0, "#5e0505");
    ctx.fillStyle = core;
    ctx.beginPath();
    ctx.arc(lx, ly, 4.8, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  _drawMechanicalCounter(state, dt) {
    const r = this.layout.counter;
    const ctx = this.ctx;

    // Smooth rolling target for odometer feel
    const target = state.counter_value ?? 0;
    const diff = target - this.smoothCounter;
    if (Math.abs(diff) > 25) {
      this.smoothCounter = target; // instant snap on reset/seek
    } else {
      this.smoothCounter += diff * Math.min(1, dt * 16);
    }

    const val = Math.max(0, this.smoothCounter);
    const digits = [
      Math.floor(val / 100) % 10,
      Math.floor(val / 10) % 10,
      Math.floor(val) % 10,
    ];
    const fracOnes = val - Math.floor(val);

    ctx.save();
    ctx.beginPath();
    ctx.rect(r.x + 1, r.y + 1, r.w - 2, r.h - 2);
    ctx.clip();

    // Matte black mechanical odometer backdrop
    ctx.fillStyle = "#0e0f12";
    ctx.fillRect(r.x, r.y, r.w, r.h);

    const colW = r.w / 3;
    ctx.font = `700 ${Math.round(r.h * 0.68)}px 'Liberation Mono', 'DejaVu Sans Mono', monospace`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";

    for (let i = 0; i < 3; i++) {
      const cx = r.x + colW * (i + 0.5);
      const cy = r.y + r.h * 0.54;

      // Cylindrical drum shading per wheel
      const dGrad = ctx.createLinearGradient(0, r.y, 0, r.y + r.h);
      dGrad.addColorStop(0.0, "#050507");
      dGrad.addColorStop(0.28, "#1b1d21");
      dGrad.addColorStop(0.5, "#23252a");
      dGrad.addColorStop(0.75, "#17181c");
      dGrad.addColorStop(1.0, "#040406");
      ctx.fillStyle = dGrad;
      ctx.fillRect(r.x + colW * i + 1, r.y, colW - 2, r.h);

      // Subtle rolling offset on ones digit (and carry digits)
      let roll = 0;
      if (i === 2) roll = fracOnes;
      else if (i === 1 && digits[2] === 9 && fracOnes > 0.7) roll = (fracOnes - 0.7) / 0.3;
      else if (i === 0 && digits[1] === 9 && digits[2] === 9 && fracOnes > 0.7)
        roll = (fracOnes - 0.7) / 0.3;

      const stepH = r.h * 0.92;
      ctx.fillStyle = "#eef0f2";
      ctx.fillText(String(digits[i]), cx, cy - roll * stepH);
      if (roll > 0.01) {
        ctx.fillText(String((digits[i] + 1) % 10), cx, cy + (1 - roll) * stepH);
      }

      // Thin metallic separator between drums
      if (i > 0) {
        ctx.fillStyle = "#4c5056";
        ctx.fillRect(r.x + colW * i - 0.7, r.y, 1.4, r.h);
      }
    }

    // Recessed inner window top/bottom vignette shadow
    const sh = ctx.createLinearGradient(0, r.y, 0, r.y + r.h);
    sh.addColorStop(0.0, "rgba(0,0,0,0.72)");
    sh.addColorStop(0.22, "rgba(0,0,0,0.0)");
    sh.addColorStop(0.78, "rgba(0,0,0,0.0)");
    sh.addColorStop(1.0, "rgba(0,0,0,0.78)");
    ctx.fillStyle = sh;
    ctx.fillRect(r.x, r.y, r.w, r.h);

    ctx.restore();
  }
}
