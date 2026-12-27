#!/usr/bin/env python3
"""
Generate high-resolution 4K silkscreen, VU meter, brushed-metal grain, and
cassette label textures for the Kazetofon-K1 Blender 3D model.

Run with system python3 (requires Pillow and NumPy):
    /usr/bin/python3 blender/generate_textures.py [--brand kazetofon|sony]
"""

import argparse
import math
import os
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
TEX_DIR = os.path.join(SCRIPT_DIR, "textures")
os.makedirs(TEX_DIR, exist_ok=True)

FONT_SANS_REG = "/usr/share/fonts/opentype/urw-base35/NimbusSans-Regular.otf"
FONT_SANS_BOLD = "/usr/share/fonts/opentype/urw-base35/NimbusSans-Bold.otf"
FONT_SANS_NARROW = "/usr/share/fonts/opentype/urw-base35/NimbusSansNarrow-Bold.otf"
FONT_SERIF_BOLD = "/usr/share/fonts/opentype/urw-base35/C059-Bold.otf"


def load_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def draw_centered_text(draw: ImageDraw.ImageDraw, cx: float, cy: float, text: str,
                       font: ImageFont.FreeTypeFont, fill, tracking: float = 0.0):
    if tracking == 0.0:
        bbox = draw.textbbox((0, 0), text, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        draw.text((cx - tw / 2 - bbox[0], cy - th / 2 - bbox[1]), text, font=font, fill=fill)
        return
    # Tracked letter spacing
    widths = []
    for ch in text:
        b = draw.textbbox((0, 0), ch, font=font)
        widths.append(b[2] - b[0])
    total_w = sum(widths) + tracking * max(0, len(text) - 1)
    b0 = draw.textbbox((0, 0), "Ag", font=font)
    th = b0[3] - b0[1]
    x = cx - total_w / 2
    y = cy - th / 2 - b0[1]
    for i, ch in enumerate(text):
        b = draw.textbbox((0, 0), ch, font=font)
        draw.text((x - b[0], y), ch, font=font, fill=fill)
        x += widths[i] + tracking


def draw_right_text(draw: ImageDraw.ImageDraw, rx: float, cy: float, text: str,
                    font: ImageFont.FreeTypeFont, fill):
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text((rx - tw - bbox[0], cy - th / 2 - bbox[1]), text, font=font, fill=fill)


def generate_faceplate_silkscreen(brand: str = "kazetofon"):
    """
    4300 x 1720 RGBA silkscreen matching exact measured percentages of the
    430 mm x 172 mm faceplate (10 pixels = 1 mm).
    """
    W, H = 4300, 1720
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    ink = (12, 13, 15, 255)
    ink_soft = (22, 23, 26, 255)

    def px(u_pct: float) -> float:
        return (u_pct / 100.0) * W

    def py(v_pct: float) -> float:
        return (v_pct / 100.0) * H

    f_label = load_font(FONT_SANS_BOLD, 38)
    f_label_sm = load_font(FONT_SANS_BOLD, 34)
    f_micro = load_font(FONT_SANS_BOLD, 28)
    f_dial = load_font(FONT_SANS_BOLD, 36)
    f_model_bold = load_font(FONT_SANS_BOLD, 64)
    f_model_sub = load_font(FONT_SANS_BOLD, 38)

    # 1. POWER label and ON / OFF legend
    draw_centered_text(draw, px(6.3), py(19.0), "POWER", f_label, ink, tracking=1.5)
    # Miniature tactile push-button icons beside ON and OFF
    oy = py(39.3)
    # Left icon (raised triangle-cap symbol) + ON
    ox_l = px(4.0)
    draw.polygon([(ox_l - 8, oy + 7), (ox_l + 8, oy + 7), (ox_l + 5, oy - 7), (ox_l - 5, oy - 7)],
                 outline=ink, width=2)
    draw_centered_text(draw, px(5.4), oy, "ON", f_micro, ink)
    # Right icon (depressed symbol) + OFF
    ox_r = px(6.85)
    draw.polygon([(ox_r - 8, oy - 7), (ox_r + 8, oy - 7), (ox_r + 5, oy + 7), (ox_r - 5, oy + 7)],
                 outline=ink, width=2)
    draw.line([(ox_r - 9, oy + 9), (ox_r + 9, oy + 9)], fill=ink, width=2)
    draw_centered_text(draw, px(8.25), oy, "OFF", f_micro, ink)

    # 2. HEADPHONES label
    draw_centered_text(draw, px(6.3), py(68.2), "HEADPHONES", f_label_sm, ink, tracking=1.0)

    # 3. 7 Transport icons above the piano keys (v = 74.0%)
    iy = py(74.0)
    # Key 1: EJECT (u = 13.7%)
    ex = px(13.7)
    draw.polygon([(ex, iy - 16), (ex - 18, iy + 5), (ex + 18, iy + 5)], fill=ink)
    draw.rectangle([ex - 18, iy + 10, ex + 18, iy + 16], fill=ink)

    # Key 2: REW << (u = 18.8%)
    rx = px(18.8)
    draw.polygon([(rx - 28, iy), (rx - 2, iy - 14), (rx - 2, iy + 14)], fill=ink)
    draw.polygon([(rx + 2, iy), (rx + 28, iy - 14), (rx + 28, iy + 14)], fill=ink)

    # Key 3: STOP ■ (u = 24.0%)
    sx = px(24.0)
    draw.rectangle([sx - 14, iy - 14, sx + 14, iy + 14], fill=ink)

    # Key 4: PLAY > (u = 29.1%)
    plx = px(29.1)
    draw.polygon([(plx - 14, iy - 15), (plx - 14, iy + 15), (plx + 17, iy)], fill=ink)

    # Key 5: FF >> (u = 34.2%)
    fx = px(34.2)
    draw.polygon([(fx - 28, iy - 14), (fx - 28, iy + 14), (fx - 2, iy)], fill=ink)
    draw.polygon([(fx + 2, iy - 14), (fx + 2, iy + 14), (fx + 28, iy)], fill=ink)

    # Key 6: REC ● (u = 39.0%)
    rcx = px(39.0)
    draw.ellipse([rcx - 14, iy - 14, rcx + 14, iy + 14], fill=ink)

    # Key 7: PAUSE || (u = 43.4%)
    psx = px(43.4)
    draw.rectangle([psx - 13, iy - 14, psx - 4, iy + 14], fill=ink)
    draw.rectangle([psx + 4, iy - 14, psx + 13, iy + 14], fill=ink)

    # 4. Bottom-left Model Designation
    model_code = "TC-U2" if brand == "sony" else "K-1"
    model_x = px(7.4)
    y_model = py(93.8)
    b_mod = draw.textbbox((0, 0), model_code, font=f_model_bold)
    draw.text((model_x, y_model - (b_mod[3] - b_mod[1]) / 2 - b_mod[1]),
              model_code, font=f_model_bold, fill=ink)
    sub_x = model_x + (b_mod[2] - b_mod[0]) + 42
    b_sub = draw.textbbox((0, 0), "STEREO CASSETTE DECK", font=f_model_sub)
    # Draw tracked subtitle
    cur_x = sub_x
    sub_y = y_model - (b_sub[3] - b_sub[1]) / 2 - b_sub[1] + 5
    for ch in "STEREO CASSETTE DECK":
        bc = draw.textbbox((0, 0), ch, font=f_model_sub)
        draw.text((cur_x - bc[0], sub_y), ch, font=f_model_sub, fill=ink_soft)
        cur_x += (bc[2] - bc[0]) + 4

    # 5. TAPE COUNTER label
    draw_centered_text(draw, px(50.0), py(15.9), "TAPE COUNTER", f_label_sm, ink, tracking=1.0)

    # 6. DOLBY NR & TAPE SELECT labels and position legends
    draw_centered_text(draw, px(57.7), py(56.4), "DOLBY NR", f_label_sm, ink, tracking=0.8)
    draw_right_text(draw, px(55.6), py(73.1), "ON", f_micro, ink)
    draw.line([(px(55.85), py(73.1)), (px(56.35), py(73.1))], fill=ink, width=3)
    draw_right_text(draw, px(55.6), py(81.1), "OFF", f_micro, ink)
    draw.line([(px(55.85), py(81.1)), (px(56.35), py(81.1))], fill=ink, width=3)

    draw_centered_text(draw, px(63.8), py(56.4), "TAPE SELECT", f_label_sm, ink, tracking=0.8)
    draw_right_text(draw, px(61.9), py(66.2), "NORM", f_micro, ink)
    draw.line([(px(62.1), py(66.2)), (px(62.6), py(66.2))], fill=ink, width=3)
    draw_right_text(draw, px(61.9), py(73.8), "Fe-Cr", f_micro, ink)
    draw.line([(px(62.1), py(73.8)), (px(62.6), py(73.8))], fill=ink, width=3)
    draw_right_text(draw, px(61.9), py(81.2), "CrO2", f_micro, ink)
    draw.line([(px(62.1), py(81.2)), (px(62.6), py(81.2))], fill=ink, width=3)

    # 7. REC LEVEL / MASTER VOLUME Dial Scale around (76.6%, 74.0%)
    kx, ky = px(76.6), py(74.0)
    r_inner_tick = 278
    r_major_out = 300
    r_minor_out = 290
    r_num = 332

    # 0 at 215 deg (approx 7 o'clock) clockwise to 10 at -35 deg (approx 5 o'clock)
    # In screen coords (y down): angle 0 = +X (3 o'clock), -90 = 12 o'clock, +90 = 6 o'clock
    # Wait: 5 is at -90 deg (12 o'clock), span = 270 deg -> 0 is at -225 deg (+135 deg, 7:30 o'clock),
    # 10 is at +45 deg (4:30 o'clock).
    start_deg = -225.0
    end_deg = 45.0
    for step in range(41):  # 0 to 10 in 0.25 steps
        val = step / 4.0
        deg = start_deg + (end_deg - start_deg) * (val / 10.0)
        rad = math.radians(deg)
        c, s = math.cos(rad), math.sin(rad)
        is_major = (step % 4 == 0)
        is_half = (step % 2 == 0) and not is_major
        if is_major:
            draw.line([(kx + c * r_inner_tick, ky + s * r_inner_tick),
                       (kx + c * r_major_out, ky + s * r_major_out)], fill=ink, width=5)
            num_str = str(int(val))
            draw_centered_text(draw, kx + c * r_num, ky + s * r_num, num_str, f_dial, ink)
        elif is_half:
            draw.line([(kx + c * r_inner_tick, ky + s * r_inner_tick),
                       (kx + c * r_minor_out, ky + s * r_minor_out)], fill=ink, width=3)
        else:
            # Fine vintage scale dot
            dx, dy = kx + c * (r_inner_tick + 7), ky + s * (r_inner_tick + 7)
            draw.ellipse([dx - 2.5, dy - 2.5, dx + 2.5, dy + 2.5], fill=ink)

    # ● REC LEVEL and L<-C->R legend (top-right of knob)
    rl_x = px(85.2)
    rl_y = py(56.5)
    # Indicator dot to the left of REC LEVEL
    dot_x = px(81.5)
    draw.ellipse([dot_x - 13, rl_y - 13, dot_x + 13, rl_y + 13], fill=ink)
    draw_centered_text(draw, rl_x, rl_y, "REC LEVEL", f_label_sm, ink, tracking=0.8)

    lcr_y = py(60.0)
    lcr_cx = px(84.8)
    draw_centered_text(draw, lcr_cx - 60, lcr_y, "L", f_micro, ink)
    draw_centered_text(draw, lcr_cx + 60, lcr_y, "R", f_micro, ink)
    # Left arrow <-
    draw.line([(lcr_cx - 46, lcr_y), (lcr_cx - 18, lcr_y)], fill=ink, width=3)
    draw.polygon([(lcr_cx - 48, lcr_y), (lcr_cx - 38, lcr_y - 6), (lcr_cx - 38, lcr_y + 6)], fill=ink)
    # Right arrow ->
    draw.line([(lcr_cx + 18, lcr_y), (lcr_cx + 46, lcr_y)], fill=ink, width=3)
    draw.polygon([(lcr_cx + 48, lcr_y), (lcr_cx + 38, lcr_y - 6), (lcr_cx + 38, lcr_y + 6)], fill=ink)
    # Circled C (punch transparent cutout so brushed aluminum gleams through!)
    draw.ellipse([lcr_cx - 16, lcr_y - 16, lcr_cx + 16, lcr_y + 16], fill=ink)
    draw_centered_text(draw, lcr_cx, lcr_y, "C", f_micro, (0, 0, 0, 0))

    # 8. MIC L / R with top bracket
    mic_y = py(63.4)
    mic_l = px(89.2)
    mic_r = px(93.7)
    mic_mid = (mic_l + mic_r) / 2.0
    draw_centered_text(draw, mic_mid, mic_y, "MIC", f_label_sm, ink, tracking=1.0)
    draw.line([(mic_l, mic_y + 38), (mic_l, mic_y), (mic_mid - 42, mic_y)], fill=ink, width=4)
    draw.line([(mic_r, mic_y + 38), (mic_r, mic_y), (mic_mid + 42, mic_y)], fill=ink, width=4)
    draw_centered_text(draw, mic_l, py(67.4), "L", f_micro, ink)
    draw_centered_text(draw, mic_r, py(67.4), "R", f_micro, ink)

    # 9. DOLBY SYSTEM double-D logo box (bottom right) with transparent aluminum cutouts!
    dx0, dy0 = px(90.3), py(90.4)
    dx1, dy1 = px(97.7), py(93.8)
    box_h = dy1 - dy0
    dd_w = box_h * 1.28
    draw.rectangle([dx0, dy0, dx0 + dd_w, dy1], fill=ink)
    pad = 8
    mid_dd = dx0 + dd_w / 2.0
    # Left D (facing right) and Right D (facing left) punched out transparently
    draw.pieslice([dx0 + pad - (dd_w / 2 - pad), dy0 + pad, mid_dd - 3, dy1 - pad],
                  start=-90, end=90, fill=(0, 0, 0, 0))
    draw.pieslice([mid_dd + 3, dy0 + pad, dx0 + dd_w - pad + (dd_w / 2 - pad), dy1 - pad],
                  start=90, end=270, fill=(0, 0, 0, 0))
    draw.rectangle([dx0, dy0, dx0 + pad, dy1], fill=ink)
    draw.rectangle([dx0 + dd_w - pad, dy0, dx0 + dd_w, dy1], fill=ink)
    draw.rectangle([dx0 + dd_w + 5, dy0, dx1, dy1], outline=ink, width=4)
    f_dolby = load_font(FONT_SANS_NARROW, 30)
    draw_centered_text(draw, (dx0 + dd_w + 5 + dx1) / 2.0, (dy0 + dy1) / 2.0,
                       "DOLBY SYSTEM", f_dolby, ink, tracking=0.5)

    out_path = os.path.join(TEX_DIR, "faceplate_silkscreen.png")
    img.save(out_path)
    print(f"Saved {out_path} ({W}x{H})")


def generate_door_silkscreen():
    """Crisp AUTO SHUT OFF silkscreen for the lower brushed aluminum cassette door lip."""
    W, H = 1600, 340
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    f_door = load_font(FONT_SANS_BOLD, 52)
    draw_centered_text(draw, W / 2.0, H / 2.0, "AUTO SHUT OFF", f_door, (14, 15, 18, 255), tracking=3.5)
    out_path = os.path.join(TEX_DIR, "door_silkscreen.png")
    img.save(out_path)
    print(f"Saved {out_path} ({W}x{H})")


def generate_vu_scale_plate():
    """
    2600 x 880 dual analog VU meter dial plate with authentic vintage
    warm-ivory card finish, crisp radial scales, -20..+3 dB markings,
    crimson red overload arc, and % 0..100 lower markings.
    """
    W, H = 2600, 880
    # Warm vintage ivory/parchment meter card with subtle paper grain
    rng = np.random.default_rng(42)
    base = np.full((H, W, 3), [204, 199, 186], dtype=np.float32)
    noise = rng.normal(0, 2.0, (H, W, 1)).astype(np.float32)
    grad = np.linspace(-10.0, 6.0, H, dtype=np.float32)[:, None, None]
    arr = np.clip(base + noise + grad, 0, 255).astype(np.uint8)
    img = Image.fromarray(arr, mode="RGB")
    draw = ImageDraw.Draw(img)

    ink = (12, 13, 15)
    red = (172, 24, 20)

    f_hdr = load_font(FONT_SANS_BOLD, 58)
    f_vu = load_font(FONT_SANS_BOLD, 62)
    f_db = load_font(FONT_SANS_BOLD, 48)
    f_pct = load_font(FONT_SANS_BOLD, 34)

    # Top labels: LEFT   VU   RIGHT
    draw_centered_text(draw, W * 0.255, H * 0.22, "LEFT", f_hdr, ink, tracking=3.5)
    draw_centered_text(draw, W * 0.500, H * 0.22, "VU", f_vu, ink, tracking=3.5)
    draw_centered_text(draw, W * 0.745, H * 0.22, "RIGHT", f_hdr, ink, tracking=3.5)

    # Exact meter geometry (pivots below the bottom edge of the visible plate,
    # matching real Sony analog galvanometer needles!)
    pivots_x = [W * 0.255, W * 0.745]
    pivot_y = H * 1.22
    r_arc = H * 0.71
    r_tick_in = r_arc - 26
    r_tick_out = r_arc + 54
    r_minor_out = r_arc + 32
    r_db_label = r_arc + 104
    r_pct_label = r_arc - 76

    db_marks = [
        (-20, -39.0, "20", False),
        (-10, -25.5, "10", False),
        (-7,  -15.5, "7",  False),
        (-5,  -7.5,  "5",  False),
        (-3,  1.5,   "3",  False),
        (-2,  7.0,   "2",  False),
        (-1,  12.5,  "1",  False),
        (0,   18.0,  "0",  False),
        (1,   25.0,  "1",  True),
        (2,   32.0,  "2",  True),
        (3,   39.0,  "3",  True),
    ]

    pct_marks = [
        (-39.0, "0"),
        (-27.0, "20"),
        (-16.0, "40"),
        (-5.5,  "60"),
        (6.0,   "80"),
        (18.0,  "100"),
    ]

    for px_c in pivots_x:
        bbox_arc = [px_c - r_arc, pivot_y - r_arc, px_c + r_arc, pivot_y + r_arc]
        draw.arc(bbox_arc, start=-90 - 39, end=-90 + 18, fill=ink, width=6)
        for dr in range(-5, 16):
            rb = r_arc + dr
            draw.arc([px_c - rb, pivot_y - rb, px_c + rb, pivot_y + rb],
                     start=-90 + 18, end=-90 + 39, fill=red, width=2)

        minor_angles = np.linspace(-39.0, 39.0, 35)
        for ang in minor_angles:
            rad = math.radians(-90.0 + ang)
            c, s = math.cos(rad), math.sin(rad)
            col = red if ang >= 18.0 else ink
            draw.line([(px_c + c * (r_arc - 8), pivot_y + s * (r_arc - 8)),
                       (px_c + c * r_minor_out, pivot_y + s * r_minor_out)],
                      fill=col, width=4)

        for db_val, ang, label, is_red in db_marks:
            rad = math.radians(-90.0 + ang)
            c, s = math.cos(rad), math.sin(rad)
            tick_col = red if is_red else ink
            draw.line([(px_c + c * r_tick_in, pivot_y + s * r_tick_in),
                       (px_c + c * r_tick_out, pivot_y + s * r_tick_out)],
                      fill=tick_col, width=7)
            if db_val in (-20, -10, -7, -5, -3, -1, 0, 3):
                draw_centered_text(draw, px_c + c * r_db_label, pivot_y + s * r_db_label,
                                   label, f_db, red if is_red else ink)

        rad_m = math.radians(-90.0 - 44.5)
        draw_centered_text(draw, px_c + math.cos(rad_m) * r_db_label,
                           pivot_y + math.sin(rad_m) * r_db_label, "−", f_db, ink)
        rad_p = math.radians(-90.0 + 44.0)
        draw_centered_text(draw, px_c + math.cos(rad_p) * r_db_label,
                           pivot_y + math.sin(rad_p) * r_db_label, "+", f_db, red)

        rad_pct = math.radians(-90.0 - 45.0)
        draw_centered_text(draw, px_c + math.cos(rad_pct) * r_pct_label,
                           pivot_y + math.sin(rad_pct) * r_pct_label, "%", f_pct, ink)
        for ang, plab in pct_marks:
            rad = math.radians(-90.0 + ang)
            c, s = math.cos(rad), math.sin(rad)
            draw.line([(px_c + c * (r_arc - 26), pivot_y + s * (r_arc - 26)),
                       (px_c + c * r_arc, pivot_y + s * r_arc)], fill=ink, width=4)
            draw_centered_text(draw, px_c + c * r_pct_label, pivot_y + s * r_pct_label,
                               plab, f_pct, ink)

    out_path = os.path.join(TEX_DIR, "vu_scale_plate.png")
    img.save(out_path)
    print(f"Saved {out_path} ({W}x{H})")


def generate_brushed_metal_maps():
    """
    Generate realistic seamless horizontal brushed-aluminum micro-grain maps
    (roughness + bump) using directional stretched noise in NumPy.
    """
    W, H = 2048, 2048
    rng = np.random.default_rng(1337)

    # Fine hairline streaks: high vertical resolution, long horizontal correlation
    fine_raw = rng.normal(0.5, 0.18, (H, 64)).astype(np.float32)
    fine_img = Image.fromarray(np.clip(fine_raw * 255, 0, 255).astype(np.uint8), mode="L")
    fine_stretched = fine_img.resize((W, H), resample=Image.Resampling.BICUBIC)

    # Medium streaks
    med_raw = rng.normal(0.5, 0.14, (H // 2, 16)).astype(np.float32)
    med_img = Image.fromarray(np.clip(med_raw * 255, 0, 255).astype(np.uint8), mode="L")
    med_stretched = med_img.resize((W, H), resample=Image.Resampling.BICUBIC)

    # Ultra-fine row-by-row micro scratches
    rows = rng.normal(0.5, 0.08, (H, 1)).astype(np.float32)
    rows_arr = np.repeat(rows, W, axis=1)

    combined = (
        0.52 * (np.array(fine_stretched, dtype=np.float32) / 255.0)
        + 0.28 * (np.array(med_stretched, dtype=np.float32) / 255.0)
        + 0.20 * rows_arr
    )
    combined = np.clip((combined - 0.5) * 1.45 + 0.5, 0.0, 1.0)
    out_img = Image.fromarray((combined * 255).astype(np.uint8), mode="L")
    out_path = os.path.join(TEX_DIR, "brushed_metal_horiz.png")
    out_img.save(out_path)
    print(f"Saved {out_path} ({W}x{H})")


def generate_cassette_labels():
    """Generate authentic 1978 vintage cassette tape label textures for NORM / Fe-Cr / CrO2."""
    specs = {
        "norm": {
            "bg": (235, 228, 210),
            "band1": (196, 46, 38),
            "band2": (45, 45, 48),
            "title": "HF 60",
            "sub": "HIGH FIDELITY  •  NORMAL BIAS 120μs EQ",
            "fg": (28, 28, 30),
        },
        "fecr": {
            "bg": (222, 206, 178),
            "band1": (158, 102, 42),
            "band2": (35, 32, 30),
            "title": "Fe-Cr 60",
            "sub": "FERRI-CHROME DUAL LAYER  •  70μs EQ",
            "fg": (30, 26, 22),
        },
        "cro2": {
            "bg": (38, 42, 48),
            "band1": (44, 134, 168),
            "band2": (185, 192, 198),
            "title": "UX-S CrO2 90",
            "sub": "HIGH BIAS CHROME POSITION  •  70μs EQ",
            "fg": (235, 238, 242),
        },
    }
    W, H = 1200, 720
    f_big = load_font(FONT_SANS_BOLD, 64)
    f_sm = load_font(FONT_SANS_REG, 28)
    f_side = load_font(FONT_SANS_BOLD, 56)

    for key, s in specs.items():
        img = Image.new("RGB", (W, H), s["bg"])
        draw = ImageDraw.Draw(img)
        # Top writing area lines
        draw.rectangle([30, 30, W - 30, 175], fill=(244, 241, 232) if key != "cro2" else (52, 57, 65))
        for ly in (85, 135):
            draw.line([(55, ly), (W - 55, ly)], fill=(170, 168, 160), width=2)
        # Signature vintage accent stripes
        draw.rectangle([0, 185, W, 240], fill=s["band1"])
        draw.rectangle([0, 240, W, 262], fill=s["band2"])
        # Side A badge on left
        draw.rectangle([48, 295, 130, 375], fill=s["band1"])
        draw_centered_text(draw, 89, 335, "A", f_side, (245, 245, 245))
        # Bottom stripe and badge
        draw.rectangle([0, H - 155, W, H - 140], fill=s["band1"])
        draw_centered_text(draw, W * 0.28, H - 82, s["title"], f_big, s["fg"])
        draw_centered_text(draw, W * 0.68, H - 82, s["sub"], f_sm, s["fg"])
        # Noise reduction / Index markers
        draw.rectangle([W - 145, 295, W - 48, 375], outline=s["fg"], width=3)
        draw_centered_text(draw, W - 96, 335, "NR", load_font(FONT_SANS_BOLD, 38), s["fg"])

        out_path = os.path.join(TEX_DIR, f"cassette_label_{key}.png")
        img.save(out_path)
        print(f"Saved {out_path}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--brand", choices=["kazetofon", "sony"], default="kazetofon")
    args = parser.parse_args()

    generate_faceplate_silkscreen(args.brand)
    generate_door_silkscreen()
    generate_vu_scale_plate()
    generate_brushed_metal_maps()
    generate_cassette_labels()


if __name__ == "__main__":
    main()
