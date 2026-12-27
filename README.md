# Kazetofon-K1 — Stereo Cassette Deck Audio Player za Windows

Fotorealistični Windows audio player za **sve audio formate**, vjerno modeliran i renderiran u **Blenderu 4.0 (Cycles)** po uzoru na legendarni aluminijski stereo kazetofon (Sony TC-U2 industrijski dizajn).

![Kazetofon-K1 Front Render](renders/deck_hero.png)

## Značajke

- **3D Blender sučelje (Cycles PBR)**:
  - Kompletni 3D model u realnim dimenzijama (`430 × 172 mm`) spremljen u [`blender/kazetofon_k1.blend`](blender/kazetofon_k1.blend) i potpuno reproducibilan putem [`blender/build_deck.py`](blender/build_deck.py).
  - Horizontalno četkani aluminij, vertikalno četkani VU stupovi i tipka POWER, radijalno anizotropni tokareni aluminijski gumb (`REC LEVEL`), 7 mehaničkih klavirskih tipki s plavom (`STOP`) i žutom (`PAUSE`) trakom, dvostruki analogni VU metri s toplim volframovim pozadinskim osvjetljenjem i 3D kromiranim natpisom.
  - Svi interaktivni dijelovi (tipke, prekidači, 25 okvira rotacije aluminijskog gumba, kazete `NORM`/`Fe-Cr`/`CrO2`, otvorena vrata kazete, zupčanici) renderirani su iz istog Blender kadra s automatski projiciranim koordinatama u `src/assets/deck/layout.json`.
- **Univerzalni Rust audio engine (`crates/kazetofon-audio`) za sve audio fajlove**:
  - **Nativno dekodiranje (Symphonia)**: `MP3`, `FLAC`, `WAV`, `OGG/Vorbis`, `AAC`, `M4A`, `MP4`, `ALAC`, `AIFF`, `ADPCM`, `PCM`, `MKV/WebM`, `CAF`.
  - **Automatski FFmpeg fallback**: `WMA`, `OPUS`, `APE`, `WavPack (.wv)`, `AC3`, `DTS`, `AMR` i audio trake iz video datoteka.
  - **WASAPI / CPAL** niskolatencijski izlaz na Windowsu.
- **Autentična fizika kazetofona**:
  - Real-time dvokanalni analogni **VU metri** (IEC 60268-17 balistika igala s inercijom i mekom sjenom ispod stakla).
  - **TAPE SELECT EQ** (`NORM` 120μs / `Fe-Cr` 70μs / `CrO2` 70μs), **DOLBY NR** i **5-pojasni grafički ekvilajzer** (`60 Hz`, `250 Hz`, `1 kHz`, `4 kHz`, `12 kHz`) sa 6 preseta.
  - Dvostruki koncentrični **REC LEVEL / L←C→R** aluminijski gumb: unutarnji dio kontrolira glasnoću, a vanjski prsten stereo balans (`L ← C → R`).
  - Pravo **REC snimanje** (tipka `REC` + svijetleća crvena LED lampica): snimanje obrađenog stereo miksa ili mikrofona (`MIC L/R`) u **WAV (16-bit)** ili **MP3 (320 kbps)**.
  - Mehanički 3-znamenkasti **TAPE COUNTER** (`000`–`999`) s fizičkom **Reset** tipkom.
  - Animirane kazete (`NORM`, `Fe-Cr`, `CrO2`) s dinamičkim namotavanjem trake, okretanjem **Strane A / Strane B**, automatskim prijelazom na sljedeću pjesmu (`Repeat: ALL / ONE / OFF`) i podrškom za **`.m3u` / `.m3u8` / `.pls`** playliste.
  - **AUTO SHUT OFF** na kraju trake, realistični mehanički zvukovi tipki i vrata te **Drag & Drop** audio datoteka izravno na prozor kazete.

![Kazetofon-K1 3/4 Perspective Render](renders/deck_perspective.png)

## Struktura projekta

```text
Kazetofon-K1/
├── blender/
│   ├── generate_textures.py   # 4K silkscreen, VU skala, brushed metal i naljepnice kazeta
│   ├── build_deck.py          # Proceduralni Blender 4.0 3D model + Cycles asset renderer
│   └── kazetofon_k1.blend     # Spremljeni Blender projekt (sa zapakiranim teksturama)
├── crates/
│   └── kazetofon-audio/       # Rust univerzalni audio dekoder (Symphonia + FFmpeg) i Tape DSP
├── src-tauri/                 # Tauri v2 Windows desktop aplikacija (.exe / .msi / NSIS)
├── src/                       # 60fps Blender layer Canvas UI + Web Audio preview fallback
├── renders/                   # Studijski hero renderi iz Blendera
├── build_windows.bat          # Skripta za lokalni Windows build
└── .github/workflows/
    └── build-windows.yml      # Automatski Windows .exe/.msi build na GitHub Actions
```

## Pokretanje i izgradnja na Windowsu

### 1. Preduvjeti na Windowsu
- [Node.js 20+](https://nodejs.org)
- [Rust toolchain](https://rustup.rs) (s MSVC Build Tools)
- *(Opcionalno, za WMA/APE/OPUS/AC3)* `ffmpeg.exe` u `PATH`-u ili pored `kazetofon-k1.exe`

### 2. Izgradnja Windows `.exe` / `.msi` instalatora
Pokreni `build_windows.bat` ili u terminalu:
```powershell
npm install
npx tauri build
```
Gotova izvršna datoteka bit će u `src-tauri\target\release\kazetofon-k1.exe`, a instalatori u `src-tauri\target\release\bundle\`.

### 3. Re-renderiranje UI sučelja u Blenderu
Možeš otvoriti `blender/kazetofon_k1.blend` izravno u Blenderu 4.0+ ili ponovno generirati sve teksture i slojeve:
```bash
python3 blender/generate_textures.py --brand kazetofon   # ili --brand sony
blender --background --python blender/build_deck.py -- --mode all --brand kazetofon --samples 48
```

## Tipkovničke prečice

| Tipka | Funkcija |
|-------|----------|
| `Space` | Play / Pause |
| `S` | Stop |
| `E` | Eject / Otvori audio datoteke |
| `←` / `→` | Rewind / Fast Forward |
| `↑` / `↓` | REC LEVEL / Glasnoća |
| `D` | Dolby NR On / Off |
| `T` | Tape Select (`NORM` → `Fe-Cr` → `CrO2`) |
| `P` | Power On / Off |
| `L` | Prikaži / Sakrij ladicu s popisom pjesama |