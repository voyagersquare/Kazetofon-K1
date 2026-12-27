import { AudioDeckBridge, isTauriRuntime } from "./audioBridge.js";
import { DeckCanvasRenderer } from "./deckRenderer.js";
import { MechanicalSoundEngine } from "./mechSound.js";

const TAPE_ORDER = ["norm", "fecr", "cro2"];
const TAPE_LABELS = { norm: "NORM (120μs)", fecr: "Fe-Cr (70μs)", cro2: "CrO2 Chrome (70μs)" };
const REPEAT_ORDER = ["all", "one", "off"];
const EQ_PRESETS = {
  flat: [0, 0, 0, 0, 0],
  warm: [3.5, 2.0, 0.5, -1.0, -2.0],
  rock: [4.5, 1.5, -1.5, 3.0, 4.0],
  jazz: [2.5, 1.0, 2.0, 2.5, 1.5],
  bass: [7.0, 3.5, 0.0, 0.5, 1.0],
  vocal: [-2.0, 1.5, 4.0, 3.0, 0.5],
};

function fmtTime(secs) {
  if (!Number.isFinite(secs) || secs < 0) return "00:00";
  const m = Math.floor(secs / 60);
  const s = Math.floor(secs % 60);
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function fmtBalance(bal) {
  if (Math.abs(bal) < 0.03) return "C (Centar)";
  const pct = Math.round(Math.abs(bal) * 100);
  return bal < 0 ? `L ${pct}%` : `R ${pct}%`;
}

async function bootstrap() {
  const canvas = document.getElementById("deckCanvas");
  const tooltip = document.getElementById("deckTooltip");
  const tapeRack = document.getElementById("tapeRack");
  const fileInput = document.getElementById("webFileInput");

  const btnOpenFiles = document.getElementById("btnOpenFiles");
  const btnAddMore = document.getElementById("btnAddMore");
  const btnLoadM3u = document.getElementById("btnLoadM3u");
  const btnSaveM3u = document.getElementById("btnSaveM3u");
  const btnDemoTape = document.getElementById("btnDemoTape");
  const btnToggleRack = document.getElementById("btnToggleRack");
  const btnFoley = document.getElementById("btnFoley");
  const btnMinimize = document.getElementById("btnMinimize");
  const btnClose = document.getElementById("btnClose");

  const btnPrevTrack = document.getElementById("btnPrevTrack");
  const btnNextTrack = document.getElementById("btnNextTrack");
  const btnFlipSide = document.getElementById("btnFlipSide");
  const sideBadgeBtn = document.getElementById("sideBadgeBtn");
  const btnRepeatMode = document.getElementById("btnRepeatMode");

  const formatBadge = document.getElementById("formatBadge");
  const trackTitle = document.getElementById("trackTitle");
  const trackSub = document.getElementById("trackSub");
  const timeCurrent = document.getElementById("timeCurrent");
  const timeDuration = document.getElementById("timeDuration");
  const seekBar = document.getElementById("seekBar");
  const playlistList = document.getElementById("playlistList");

  // EQ Controls
  const eqSliders = Array.from(document.querySelectorAll(".eq-slider"));
  const eqPresetBtns = Array.from(document.querySelectorAll(".eq-preset-btn"));

  // REC & Balance Controls
  const btnRecSrcMix = document.getElementById("btnRecSrcMix");
  const btnRecSrcMic = document.getElementById("btnRecSrcMic");
  const btnRecFmtWav = document.getElementById("btnRecFmtWav");
  const btnRecFmtMp3 = document.getElementById("btnRecFmtMp3");
  const btnRecToggle = document.getElementById("btnRecToggle");
  const recTimer = document.getElementById("recTimer");
  const recStatusText = document.getElementById("recStatusText");
  const recDownloadLink = document.getElementById("recDownloadLink");
  const tabBtnRec = document.getElementById("tabBtnRec");
  const balanceSlider = document.getElementById("balanceSlider");
  const btnBalanceCenter = document.getElementById("btnBalanceCenter");

  // Tabs
  const tabBtns = Array.from(document.querySelectorAll(".tab-btn"));
  const panels = {
    playlist: document.getElementById("panelPlaylist"),
    eq: document.getElementById("panelEq"),
    rec: document.getElementById("panelRec"),
  };

  function activateTab(tabId, ensureOpen = false) {
    tabBtns.forEach((b) => b.classList.toggle("active", b.dataset.tab === tabId));
    Object.entries(panels).forEach(([id, el]) => el.classList.toggle("active", id === tabId));
    if (ensureOpen && !tapeRack.classList.contains("open")) {
      tapeRack.classList.add("open");
      btnToggleRack.classList.add("active");
    }
  }
  tabBtns.forEach((btn) => btn.addEventListener("click", () => activateTab(btn.dataset.tab)));

  const inTauri = isTauriRuntime();
  if (!inTauri) {
    document.body.classList.add("browser-mode");
  } else {
    document.querySelectorAll(".win-only").forEach((el) => {
      el.style.display = "inline-flex";
    });
  }

  const audio = new AudioDeckBridge();
  const mech = new MechanicalSoundEngine();
  const deckBaseUrl = await fetch("./deck/layout.json", { method: "HEAD" })
    .then((r) => (r.ok ? "./deck/" : "./assets/deck/"))
    .catch(() => "./assets/deck/");
  const renderer = new DeckCanvasRenderer(canvas, deckBaseUrl);

  audio.onAutoShutOff = () => mech.playStopRelease();

  await Promise.all([audio.init(), renderer.loadAssets()]);

  let isSeeking = false;
  let draggingKnob = false;
  let draggingBalance = false;
  let dragStartY = 0;
  let dragStartX = 0;
  let startVol = 0.72;
  let startBal = 0.0;
  let selectedRecSource = "mix";
  let selectedRecFormat = "wav";
  let lastPlaylistSig = "";
  let lastTrackSig = "";

  async function openAudioPicker(playlistsOnly = false) {
    if (inTauri) {
      const opened = await audio.openNativeFileDialog(playlistsOnly);
      if (opened) {
        mech.playDoorEject(false);
        syncUi(audio.state);
        return;
      }
    }
    fileInput.click();
  }

  fileInput.addEventListener("change", async (e) => {
    if (e.target.files && e.target.files.length > 0) {
      mech.playDoorEject(false);
      await audio.addWebFiles(e.target.files, true);
      syncUi(audio.state);
      fileInput.value = "";
    }
  });

  // Floating bar + Rack playlist controls
  btnOpenFiles.addEventListener("click", () => openAudioPicker(false));
  btnAddMore.addEventListener("click", () => openAudioPicker(false));
  btnLoadM3u.addEventListener("click", () => openAudioPicker(true));
  btnSaveM3u.addEventListener("click", async () => {
    const saved = await audio.savePlaylistDialog();
    if (saved) {
      mech.playToggleSnick();
      showTooltip(`Playlista spremljena: ${saved}`);
      setTimeout(() => showTooltip(null), 2600);
    }
  });

  const loadDemo = async () => {
    mech.playDoorEject(false);
    await audio.loadDemoCassette(true);
    mech.playPianoKey(true);
    syncUi(audio.state);
  };
  btnDemoTape.addEventListener("click", loadDemo);

  const toggleRack = () => {
    const isOpen = tapeRack.classList.toggle("open");
    btnToggleRack.classList.toggle("active", isOpen);
  };
  btnToggleRack.addEventListener("click", toggleRack);

  btnFoley.addEventListener("click", () => {
    mech.enabled = !mech.enabled;
    btnFoley.classList.toggle("active", mech.enabled);
    if (mech.enabled) mech.playToggleSnick();
  });

  btnPrevTrack.addEventListener("click", async () => {
    mech.playPianoKey(false);
    await audio.prevTrack(true);
    syncUi(audio.state);
  });
  btnNextTrack.addEventListener("click", async () => {
    mech.playPianoKey(false);
    await audio.nextTrack(true);
    syncUi(audio.state);
  });

  const doFlipSide = async () => {
    mech.playCassetteFlip();
    await audio.flipSide();
    showTooltip(`Kazeta okrenuta — SIDE ${audio.state.cassette_side}`);
    setTimeout(() => showTooltip(null), 1800);
    syncUi(audio.state);
  };
  btnFlipSide.addEventListener("click", doFlipSide);
  sideBadgeBtn.addEventListener("click", doFlipSide);

  btnRepeatMode.addEventListener("click", async () => {
    mech.playToggleSnick();
    const cur = audio.state.repeat_mode || "all";
    const next = REPEAT_ORDER[(REPEAT_ORDER.indexOf(cur) + 1) % REPEAT_ORDER.length];
    await audio.setRepeatMode(next);
    syncUi(audio.state);
  });

  // 5-Band EQ Faders & Presets
  async function applyEqBands(bands, activePreset = null) {
    eqSliders.forEach((sl, i) => {
      sl.value = String(bands[i]);
      const lbl = document.getElementById(`eqVal${i}`);
      if (lbl) lbl.textContent = `${bands[i] >= 0 ? "+" : ""}${bands[i].toFixed(1)} dB`;
    });
    eqPresetBtns.forEach((b) => b.classList.toggle("active", b.dataset.preset === activePreset));
    await audio.setEqBands(bands);
  }

  eqSliders.forEach((sl) => {
    sl.addEventListener("input", async () => {
      const bands = eqSliders.map((s) => Number(s.value));
      await applyEqBands(bands, null);
    });
  });

  eqPresetBtns.forEach((btn) => {
    btn.addEventListener("click", async () => {
      mech.playToggleSnick();
      const preset = EQ_PRESETS[btn.dataset.preset] || EQ_PRESETS.flat;
      await applyEqBands([...preset], btn.dataset.preset);
    });
  });

  // REC Controls & Balance Slider
  btnRecSrcMix.addEventListener("click", () => {
    selectedRecSource = "mix";
    btnRecSrcMix.classList.add("active");
    btnRecSrcMic.classList.remove("active");
    mech.playToggleSnick();
  });
  btnRecSrcMic.addEventListener("click", () => {
    selectedRecSource = "microphone";
    btnRecSrcMic.classList.add("active");
    btnRecSrcMix.classList.remove("active");
    mech.playToggleSnick();
  });
  btnRecFmtWav.addEventListener("click", () => {
    selectedRecFormat = "wav";
    btnRecFmtWav.classList.add("active");
    btnRecFmtMp3.classList.remove("active");
    mech.playToggleSnick();
  });
  btnRecFmtMp3.addEventListener("click", () => {
    selectedRecFormat = "mp3";
    btnRecFmtMp3.classList.add("active");
    btnRecFmtWav.classList.remove("active");
    mech.playToggleSnick();
  });

  async function toggleRecording() {
    if (!audio.state.power) {
      showTooltip("Prvo uključi POWER za snimanje!");
      return;
    }
    if (audio.state.is_recording) {
      mech.playStopRelease();
      await audio.stopRecording();
      if (audio.state.last_recording_path) {
        recStatusText.textContent = `Snimka spremljena i dodana u kazete: ${audio.state.last_recording_path}`;
        if (audio.lastRecordingBlobUrl) {
          recDownloadLink.href = audio.lastRecordingBlobUrl;
          recDownloadLink.download = audio.state.last_recording_path;
          recDownloadLink.style.display = "inline";
        }
      }
    } else {
      mech.playPianoKey(true);
      try {
        await audio.startRecording(selectedRecSource, selectedRecFormat);
        recDownloadLink.style.display = "none";
        recStatusText.textContent =
          selectedRecSource === "microphone"
            ? "SNIMANJE MIKROFONA U TIJEKU... Pritisni STOP ili REC za spremanje."
            : "SNIMANJE STEREO MIXA (EQ + Dolby) U TIJEKU... Pritisni PLAY ako kazeta ne svira.";
      } catch (err) {
        recStatusText.textContent = `Greška snimanja: ${err}`;
      }
    }
    syncUi(audio.state);
  }
  btnRecToggle.addEventListener("click", toggleRecording);

  balanceSlider.addEventListener("input", async () => {
    await audio.setBalance(Number(balanceSlider.value));
    showTooltip(`BALANCE: ${fmtBalance(audio.state.balance)}`);
  });
  btnBalanceCenter.addEventListener("click", async () => {
    mech.playToggleSnick();
    await audio.setBalance(0);
    balanceSlider.value = "0";
    showTooltip("BALANCE: C (Centar)");
  });

  // Native Windows frameless window controls & OS file-open/drag-drop listeners (Tauri)
  let tauriWindow = null;
  if (inTauri) {
    try {
      if (window.__TAURI__?.window?.getCurrentWindow) {
        tauriWindow = window.__TAURI__.window.getCurrentWindow();
      } else {
        const wmod = await import("@tauri-apps/api/window");
        tauriWindow = wmod.getCurrentWindow();
      }
      btnMinimize.addEventListener("click", () => tauriWindow?.minimize());
      btnClose.addEventListener("click", () => tauriWindow?.close());

      const btnDefaultApp = document.getElementById("btnDefaultApp");
      if (btnDefaultApp) {
        btnDefaultApp.addEventListener("click", async () => {
          mech.playToggleSnick();
          if (audio.tauriInvoke) {
            try {
              await audio.tauriInvoke("open_default_apps_settings");
            } catch (_) {}
          }
        });
      }

      const listenFn = window.__TAURI__?.event?.listen;
      if (listenFn) {
        listenFn("kazetofon://drag-over", (ev) => {
          renderer.dragOver = Boolean(ev.payload);
        });
        listenFn("kazetofon://files-opened", (ev) => {
          mech.playDoorEject(false);
          mech.playPianoKey(true);
          if (ev.payload) {
            audio.state = ev.payload;
            syncUi(audio.state);
          }
        });
      }
    } catch (_) {}
  }

  // Timeline seek bar
  seekBar.addEventListener("input", () => {
    isSeeking = true;
    const dur = audio.state.duration_secs || 0;
    timeCurrent.textContent = fmtTime((Number(seekBar.value) / 1000) * dur);
  });
  seekBar.addEventListener("change", async () => {
    const dur = audio.state.duration_secs || 0;
    await audio.seek((Number(seekBar.value) / 1000) * dur);
    isSeeking = false;
  });

  // Drag & Drop audio files directly onto the Cassette Deck!
  const appShell = document.getElementById("appShell");
  appShell.addEventListener("dragover", (e) => {
    e.preventDefault();
    renderer.dragOver = true;
  });
  appShell.addEventListener("dragleave", (e) => {
    if (!appShell.contains(e.relatedTarget)) renderer.dragOver = false;
  });
  appShell.addEventListener("drop", async (e) => {
    e.preventDefault();
    renderer.dragOver = false;
    if (e.dataTransfer?.files?.length) {
      mech.playDoorEject(false);
      await audio.addWebFiles(e.dataTransfer.files, true);
      syncUi(audio.state);
    }
  });

  function showTooltip(text) {
    if (!text) {
      tooltip.classList.remove("visible");
      return;
    }
    tooltip.textContent = text;
    tooltip.classList.add("visible");
  }

  canvas.addEventListener("pointermove", async (e) => {
    if (draggingKnob) {
      const dy = dragStartY - e.clientY;
      const newVol = Math.max(0, Math.min(1, startVol + dy / 140));
      await audio.setVolume(newVol);
      showTooltip(`REC LEVEL / VOLUME: ${(newVol * 10).toFixed(1)}`);
      return;
    }
    if (draggingBalance) {
      const dx = e.clientX - dragStartX;
      let newBal = Math.max(-1, Math.min(1, startBal + dx / 90));
      // Gentle magnetic center detent at C
      if (Math.abs(newBal) < 0.04) newBal = 0;
      await audio.setBalance(newBal);
      balanceSlider.value = String(newBal);
      showTooltip(`BALANCE L ← C → R: ${fmtBalance(newBal)}`);
      return;
    }

    const pt = renderer.clientToCanvas(e.clientX, e.clientY);
    const hit = renderer.hitTest(pt.x, pt.y);
    renderer.hoveredControl = hit?.id || null;
    canvas.classList.toggle("grab", hit?.id === "volume_knob");
    canvas.classList.toggle("grab-ew", hit?.id === "balance_ring");
    canvas.classList.toggle(
      "pointer",
      Boolean(hit && hit.id !== "volume_knob" && hit.id !== "balance_ring")
    );
    if (hit) {
      let msg = hit.label;
      if (hit.id === "volume_knob") {
        msg = `REC LEVEL / VOLUME: ${(audio.state.volume * 10).toFixed(1)} (povuci gore/dolje ili scroll)`;
      } else if (hit.id === "balance_ring") {
        msg = `BALANCE L ← C → R: ${fmtBalance(audio.state.balance)} (povuci L/D, dupli klik = C)`;
      } else if (hit.id === "tape_select") {
        msg = `TAPE SELECT: ${TAPE_LABELS[audio.state.tape_type]}`;
      } else if (hit.id === "dolby") {
        msg = `DOLBY NR: ${audio.state.dolby_nr ? "ON" : "OFF"}`;
      } else if (hit.id === "key_rec") {
        msg = audio.state.is_recording
          ? "REC AKTIVAN — Klikni za zaustavljanje i spremanje snimke"
          : "REC — Pokreni snimanje (Tape Mix / Mikrofon -> WAV/MP3)";
      }
      showTooltip(msg);
    } else {
      showTooltip(null);
    }
  });

  canvas.addEventListener("pointerleave", () => {
    if (!draggingKnob && !draggingBalance) {
      renderer.hoveredControl = null;
      showTooltip(null);
    }
  });

  canvas.addEventListener("dblclick", async (e) => {
    const pt = renderer.clientToCanvas(e.clientX, e.clientY);
    const hit = renderer.hitTest(pt.x, pt.y);
    if (hit?.id === "balance_ring") {
      mech.playToggleSnick();
      await audio.setBalance(0);
      balanceSlider.value = "0";
      showTooltip("BALANCE L ← C → R: C (Centar)");
    }
  });

  canvas.addEventListener("pointerdown", async (e) => {
    if (e.button !== 0) return;
    const pt = renderer.clientToCanvas(e.clientX, e.clientY);
    const hit = renderer.hitTest(pt.x, pt.y);

    if (!hit) {
      if (tauriWindow) {
        try {
          await tauriWindow.startDragging();
        } catch (_) {}
      }
      return;
    }

    if (hit.id === "volume_knob") {
      draggingKnob = true;
      dragStartY = e.clientY;
      startVol = audio.state.volume;
      canvas.setPointerCapture(e.pointerId);
      return;
    }

    if (hit.id === "balance_ring") {
      draggingBalance = true;
      dragStartX = e.clientX;
      startBal = audio.state.balance;
      canvas.setPointerCapture(e.pointerId);
      return;
    }

    switch (hit.id) {
      case "power": {
        const next = !audio.state.power;
        mech.playPowerSwitch(next);
        await audio.setPower(next);
        break;
      }
      case "key_eject": {
        const willOpen = !audio.state.door_open;
        mech.playDoorEject(willOpen);
        renderer.flashMomentary("eject", 200);
        await audio.eject();
        if (willOpen) setTimeout(() => openAudioPicker(false), 220);
        break;
      }
      case "key_rew": {
        mech.playPianoKey(true);
        await audio.rewind();
        break;
      }
      case "key_stop": {
        mech.playStopRelease();
        renderer.flashMomentary("stop", 180);
        await audio.stop();
        break;
      }
      case "key_play": {
        mech.playPianoKey(true);
        await audio.play();
        break;
      }
      case "key_ff": {
        mech.playPianoKey(true);
        await audio.fastForward();
        break;
      }
      case "key_rec": {
        activateTab("rec", true);
        await toggleRecording();
        break;
      }
      case "key_pause": {
        mech.playPianoKey(false);
        await audio.pause();
        break;
      }
      case "dolby": {
        mech.playToggleSnick();
        await audio.setDolby(!audio.state.dolby_nr);
        showTooltip(`DOLBY NR: ${audio.state.dolby_nr ? "ON" : "OFF"}`);
        break;
      }
      case "tape_select": {
        mech.playToggleSnick();
        const curIdx = TAPE_ORDER.indexOf(audio.state.tape_type);
        const nextType = TAPE_ORDER[(curIdx + 1) % TAPE_ORDER.length];
        await audio.setTapeType(nextType);
        showTooltip(`TAPE SELECT: ${TAPE_LABELS[nextType]}`);
        break;
      }
      case "counter_reset": {
        mech.playCounterReset();
        renderer.flashMomentary("reset", 180);
        await audio.resetCounter();
        break;
      }
      case "headphones": {
        mech.playToggleSnick();
        toggleRack();
        break;
      }
      case "mic": {
        mech.playToggleSnick();
        selectedRecSource = "microphone";
        btnRecSrcMic.classList.add("active");
        btnRecSrcMix.classList.remove("active");
        activateTab("rec", true);
        break;
      }
      case "cassette_door": {
        await openAudioPicker(false);
        break;
      }
    }
    syncUi(audio.state);
  });

  canvas.addEventListener("pointerup", (e) => {
    if (draggingKnob || draggingBalance) {
      draggingKnob = false;
      draggingBalance = false;
      try {
        canvas.releasePointerCapture(e.pointerId);
      } catch (_) {}
    }
  });

  // Mouse wheel directly adjusts Volume (inner) OR Balance (outer ring)!
  canvas.addEventListener(
    "wheel",
    async (e) => {
      const pt = renderer.clientToCanvas(e.clientX, e.clientY);
      const hit = renderer.hitTest(pt.x, pt.y);
      if (hit?.id === "volume_knob") {
        e.preventDefault();
        const next = Math.max(0, Math.min(1, audio.state.volume + (e.deltaY < 0 ? 0.04 : -0.04)));
        await audio.setVolume(next);
        showTooltip(`REC LEVEL / VOLUME: ${(next * 10).toFixed(1)}`);
      } else if (hit?.id === "balance_ring") {
        e.preventDefault();
        let next = Math.max(-1, Math.min(1, audio.state.balance + (e.deltaY < 0 ? 0.06 : -0.06)));
        if (Math.abs(next) < 0.04) next = 0;
        await audio.setBalance(next);
        balanceSlider.value = String(next);
        showTooltip(`BALANCE L ← C → R: ${fmtBalance(next)}`);
      }
    },
    { passive: false }
  );

  // Keyboard shortcuts
  window.addEventListener("keydown", async (e) => {
    if (e.target.tagName === "INPUT") return;
    switch (e.code) {
      case "Space":
        e.preventDefault();
        if (audio.state.transport === "playing") {
          mech.playPianoKey(false);
          await audio.pause();
        } else {
          mech.playPianoKey(true);
          await audio.play();
        }
        break;
      case "KeyS":
        mech.playStopRelease();
        renderer.flashMomentary("stop", 180);
        await audio.stop();
        break;
      case "KeyE":
        mech.playDoorEject(true);
        await openAudioPicker(false);
        break;
      case "KeyD":
        mech.playToggleSnick();
        await audio.setDolby(!audio.state.dolby_nr);
        break;
      case "KeyT": {
        mech.playToggleSnick();
        const next = TAPE_ORDER[(TAPE_ORDER.indexOf(audio.state.tape_type) + 1) % TAPE_ORDER.length];
        await audio.setTapeType(next);
        break;
      }
      case "KeyF":
        await doFlipSide();
        break;
      case "KeyR":
        activateTab("rec", true);
        await toggleRecording();
        break;
      case "KeyP":
        mech.playPowerSwitch(!audio.state.power);
        await audio.setPower(!audio.state.power);
        break;
      case "KeyL":
        toggleRack();
        break;
      case "ArrowUp":
        e.preventDefault();
        await audio.setVolume(Math.min(1, audio.state.volume + 0.05));
        break;
      case "ArrowDown":
        e.preventDefault();
        await audio.setVolume(Math.max(0, audio.state.volume - 0.05));
        break;
      case "ArrowRight":
        if (e.shiftKey) {
          mech.playPianoKey(false);
          await audio.nextTrack(true);
        } else {
          mech.playPianoKey(true);
          await audio.fastForward();
        }
        break;
      case "ArrowLeft":
        if (e.shiftKey) {
          mech.playPianoKey(false);
          await audio.prevTrack(true);
        } else {
          mech.playPianoKey(true);
          await audio.rewind();
        }
        break;
    }
    syncUi(audio.state);
  });

  function syncUi(st) {
    const tr = st.current_track;
    const tSig = `${tr ? tr.path : ""}|${st.tape_type}|${st.dolby_nr}|${st.cassette_side}|${st.repeat_mode}|${st.is_recording}`;
    if (tSig !== lastTrackSig) {
      lastTrackSig = tSig;
      sideBadgeBtn.textContent = `SIDE ${st.cassette_side || "A"}`;
      btnRepeatMode.textContent = `Repeat: ${(st.repeat_mode || "all").toUpperCase()}`;
      btnRepeatMode.classList.toggle("active", st.repeat_mode !== "off");

      btnRecToggle.textContent = st.is_recording ? "■ Zaustavi i spremi" : "● Započni snimanje";
      btnRecToggle.classList.toggle("rec-active", Boolean(st.is_recording));
      tabBtnRec.classList.toggle("recording", Boolean(st.is_recording));
      recTimer.classList.toggle("live", Boolean(st.is_recording));

      if (tr) {
        formatBadge.textContent = tr.format || "AUDIO";
        trackTitle.textContent = tr.title;
        const srKhz = ((tr.sample_rate || 44100) / 1000).toFixed(1);
        const extras = [
          tr.artist || null,
          `${srKhz} kHz`,
          TAPE_LABELS[st.tape_type],
          st.dolby_nr ? "Dolby NR" : null,
          `Side ${st.cassette_side || "A"}`,
        ].filter(Boolean);
        trackSub.textContent = extras.join("  •  ");
      } else {
        formatBadge.textContent = "NO TAPE";
        trackTitle.textContent = "Umetni kazetu — klikni Eject (⏏) ili povuci audio datoteku";
        trackSub.textContent = "MP3 • FLAC • WAV • OGG • OPUS • AAC • M4A • WMA • AIFF • M3U • PLS";
      }
    }

    if (st.is_recording) {
      recTimer.textContent = fmtTime(st.record_secs || 0);
    }

    if (!isSeeking) {
      timeCurrent.textContent = fmtTime(st.position_secs);
      timeDuration.textContent = fmtTime(st.duration_secs);
      const frac = st.duration_secs > 0 ? Math.min(1, st.position_secs / st.duration_secs) : 0;
      seekBar.value = String(Math.round(frac * 1000));
    }

    const sig = `${st.current_index}|${st.playlist.map((p) => p.path).join(";")}`;
    if (sig !== lastPlaylistSig) {
      lastPlaylistSig = sig;
      playlistList.innerHTML = "";
      if (!st.playlist.length) {
        playlistList.innerHTML =
          '<li class="playlist-empty">Nema učitanih audio datoteka. Klikni <strong>+ Otvori Audio</strong>, pritisni <strong>EJECT (⏏)</strong> ili klikni <strong>Demo Kazeta</strong>.</li>';
      } else {
        const mid = Math.ceil(st.playlist.length / 2);
        st.playlist.forEach((item, idx) => {
          if (st.playlist.length > 1 && idx === 0) {
            const hdr = document.createElement("li");
            hdr.className = "playlist-divider";
            hdr.textContent = "— SIDE A —";
            playlistList.appendChild(hdr);
          } else if (st.playlist.length > 1 && idx === mid) {
            const hdr = document.createElement("li");
            hdr.className = "playlist-divider";
            hdr.textContent = "— SIDE B —";
            playlistList.appendChild(hdr);
          }

          const li = document.createElement("li");
          li.className = "playlist-item" + (idx === st.current_index ? " active" : "");
          li.innerHTML = `
            <span class="playlist-idx">${String(idx + 1).padStart(2, "0")}</span>
            <span class="playlist-name">${item.title}</span>
            <span class="playlist-fmt">${item.format || "AUDIO"}</span>
            <span class="playlist-dur">${item.duration_secs > 0 ? fmtTime(item.duration_secs) : "--:--"}</span>
          `;
          li.addEventListener("click", async () => {
            mech.playDoorEject(false);
            await audio.loadTrackAt(idx, true);
            mech.playPianoKey(true);
            syncUi(audio.state);
          });
          playlistList.appendChild(li);
        });
      }
    }
  }

  let lastFrame = performance.now();
  async function frameLoop(now) {
    const dt = (now - lastFrame) / 1000;
    lastFrame = now;

    const st = await audio.poll();
    renderer.render(st, dt);
    syncUi(st);

    requestAnimationFrame(frameLoop);
  }
  requestAnimationFrame(frameLoop);
}

bootstrap().catch((err) => {
  console.error("Kazetofon-K1 failed to start:", err);
});
