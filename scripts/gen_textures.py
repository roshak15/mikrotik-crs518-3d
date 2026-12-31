#!/usr/bin/env python3
"""
Procedural studio-grade PBR texture generator for MikroTik CRS518-16XS-2XQ-RM.
Reads exact port cutout coordinates and UV layouts from docs/spec.json so that
2D silkscreen graphics align 1:1 with the 3D Blender CAD geometry.

Outputs 7 PNG textures (all <= 2048px) into:
  /tmp/blender-renders/mikrotik-crs518-3d/textures/
"""

import json
import math
import os
import random
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

SPEC_PATH = Path("/home/antigravity/mikrotik-crs518-3d/docs/spec.json")
OUT_DIR = Path("/tmp/blender-renders/mikrotik-crs518-3d/textures")

FONT_SANS_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_MONO_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
FONT_MONO = "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf"
FONT_LIB_SANS_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
FONT_LIB_SANS = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"


def load_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    for candidate in (path, FONT_SANS_BOLD, FONT_SANS):
        if os.path.exists(candidate):
            return ImageFont.truetype(candidate, size=max(6, int(size)))
    return ImageFont.load_default()


def add_subtle_grain(img: Image.Image, amplitude: int = 3, seed: int = 42) -> Image.Image:
    """Fast deterministic fine powder-coat micro-grain using tiled noise."""
    rng = random.Random(seed)
    tile_size = 256
    noise_tile = Image.new("L", (tile_size, tile_size))
    vals = [128 + rng.randint(-amplitude, amplitude) for _ in range(tile_size * tile_size)]
    noise_tile.putdata(vals)
    # Tile seamlessly to target image size
    w, h = img.size
    noise = Image.new("L", (w, h))
    for y in range(0, h, tile_size):
        for x in range(0, w, tile_size):
            noise.paste(noise_tile, (x, y))
    noise_rgb = Image.merge("RGB", (noise, noise, noise))
    # Soft overlay: (img + noise - 128)
    return ImageChops.add(img, noise_rgb, scale=1.0, offset=-128)


def heightmap_to_normal(height_img: Image.Image, strength: float = 2.0, blur_radius: float = 0.7) -> Image.Image:
    """Convert grayscale heightmap (L) into an OpenGL tangent-space RGB normal map."""
    h = height_img.convert("L")
    if blur_radius > 0:
        h = h.filter(ImageFilter.GaussianBlur(radius=blur_radius))

    scale = max(0.5, 4.0 / strength)
    # OpenGL tangent-space: +X right (R>128 when slope falls to right), +Y up (G>128 when slope rises downward in PIL)
    kx = (1, 0, -1, 2, 0, -2, 1, 0, -1)
    ky = (-1, -2, -1, 0, 0, 0, 1, 2, 1)
    rx = h.filter(ImageFilter.Kernel((3, 3), kx, scale=scale, offset=128))
    gy = h.filter(ImageFilter.Kernel((3, 3), ky, scale=scale, offset=128))

    # Compute accurate B channel: nz = sqrt(max(0, 1 - nx^2 - ny^2))
    sq_lut = [min(255, int(round(((v - 128.0) / 127.5) ** 2 * 255.0))) for v in range(256)]
    r_sq = rx.point(sq_lut)
    g_sq = gy.point(sq_lut)
    rg_sq = ImageChops.add(r_sq, g_sq)
    bz_lut = [
        int(round((math.sqrt(max(0.0, 1.0 - s / 255.0)) * 0.5 + 0.5) * 255.0))
        for s in range(256)
    ]
    bz = rg_sq.point(bz_lut)
    return Image.merge("RGB", (rx, gy, bz))


def draw_centered_text(draw: ImageDraw.ImageDraw, cx: float, cy: float, text: str, font, fill):
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text((cx - tw / 2.0 - bbox[0], cy - th / 2.0 - bbox[1]), text, font=font, fill=fill)


def draw_barcode(draw: ImageDraw.ImageDraw, x0: int, y0: int, x1: int, y1: int, seed: int = 1, fg=(20, 22, 26)):
    rng = random.Random(seed)
    x = x0
    while x < x1 - 3:
        bw = rng.choice([2, 2, 3, 4, 5])
        if x + bw > x1:
            break
        draw.rectangle([x, y0, x + bw - 1, y1], fill=fg)
        x += bw + rng.choice([2, 3, 4])


def draw_datamatrix(draw: ImageDraw.ImageDraw, x0: int, y0: int, size: int, cells: int = 12, seed: int = 7, fg=(210, 214, 220)):
    rng = random.Random(seed)
    cell = size / float(cells)
    for r in range(cells):
        for c in range(cells):
            filled = (
                c == 0
                or r == cells - 1
                or (r == 0 and c % 2 == 0)
                or (c == cells - 1 and r % 2 == 1)
                or (0 < r < cells - 1 and 0 < c < cells - 1 and rng.random() < 0.5)
            )
            if filled:
                draw.rectangle(
                    [x0 + c * cell, y0 + r * cell, x0 + (c + 1) * cell - 1, y0 + (r + 1) * cell - 1],
                    fill=fg,
                )


def gen_front_faceplate(spec: dict) -> Path:
    """Generate 2048x256 supersampled front faceplate albedo aligned 1:1 with docs/spec.json."""
    fp = spec["front_panel_layout"]
    w_mm = fp["uv_mapping"]["width_mm"]
    h_mm = fp["uv_mapping"]["height_mm"]

    # 2x supersampling for razor-sharp typography and fine chevron edges
    ss = 2
    W, H = 2048 * ss, 256 * ss
    img = Image.new("RGB", (W, H), (228, 230, 234))  # #E4E6EA MikroTik light-gray
    draw = ImageDraw.Draw(img)

    def x_px(x_from_left_mm: float) -> float:
        return (x_from_left_mm / w_mm) * W

    def y_px(z_mm: float) -> float:
        return (1.0 - (z_mm / h_mm)) * H

    # Subtle satin brushed/powder-coat top/bottom edge bevel shading
    for y in range(0, 14):
        shade = 236 - y
        draw.line([(0, y), (W, y)], fill=(shade, shade + 2, shade + 5))
    for y in range(H - 12, H):
        shade = 212 - (y - (H - 12)) * 2
        draw.line([(0, y), (W, y)], fill=(shade, shade + 2, shade + 4))

    ink_dark = (36, 40, 46)
    ink_mid = (72, 78, 88)
    ink_accent = (48, 54, 62)
    cutout_bg = (24, 27, 32)
    cutout_rim = (145, 152, 162)

    # 1. Signature MikroTik V / Lambda chevron ventilation perforations along top lip
    vent = fp["chevron_vent_band"]
    vx0, vx1 = vent["x_from_left_mm"]
    vz0, vz1 = vent["z_mm"]
    pitch_mm = 4.6
    half_w_mm = 1.75
    cx_mm = vx0 + 2.5
    idx = 0
    while cx_mm < vx1 - 2.5:
        if idx % 2 == 0:
            # Upright Lambda (apex at top)
            pts = [
                (x_px(cx_mm), y_px(vz1)),
                (x_px(cx_mm - half_w_mm), y_px(vz0)),
                (x_px(cx_mm + half_w_mm), y_px(vz0)),
            ]
        else:
            # Inverted V (apex at bottom)
            pts = [
                (x_px(cx_mm - half_w_mm), y_px(vz1)),
                (x_px(cx_mm + half_w_mm), y_px(vz1)),
                (x_px(cx_mm), y_px(vz0)),
            ]
        # Outer shadow lip + dark cavity
        draw.polygon(pts, fill=(28, 32, 38), outline=(112, 118, 128))
        # Inner highlight edge on bottom stroke
        if idx % 2 == 0:
            draw.line([pts[1], pts[2]], fill=(208, 212, 218), width=2)
        cx_mm += pitch_mm
        idx += 1

    # Fonts (scaled by ss)
    f_hdr = load_font(FONT_SANS_BOLD, 14 * ss)
    f_num = load_font(FONT_SANS_BOLD, 13 * ss)
    f_lbl = load_font(FONT_SANS_BOLD, 12 * ss)
    f_led = load_font(FONT_SANS_BOLD, 13 * ss)
    f_brand = load_font(FONT_SANS_BOLD, 42 * ss)
    f_model = load_font(FONT_SANS_BOLD, 18 * ss)

    # 2. 2x 100G QSFP28 Section
    qsfps = fp["qsfp28_ports"]
    qx_left = qsfps[0]["x_from_left_mm"][0]
    qx_right = qsfps[-1]["x_from_left_mm"][1]
    q_mid = 0.5 * (qx_left + qx_right)

    # Bracketed header: [--- 100G QSFP28 ---]
    by = y_px(33.6)
    draw.line([(x_px(qx_left), by + 6), (x_px(qx_left), by), (x_px(q_mid - 15.5), by)], fill=ink_mid, width=3)
    draw.line([(x_px(q_mid + 15.5), by), (x_px(qx_right), by), (x_px(qx_right), by + 6)], fill=ink_mid, width=3)
    draw_centered_text(draw, x_px(q_mid), by, "100G QSFP28", f_hdr, ink_dark)

    for q in qsfps:
        x0, x1 = q["x_from_left_mm"]
        z0, z1 = q["z_mm"]
        cx = 0.5 * (x0 + x1)
        # Cutout backing & stainless flange rim
        draw.rectangle([x_px(x0) - 4, y_px(z1) - 4, x_px(x1) + 4, y_px(z0) + 4], fill=cutout_rim)
        draw.rectangle([x_px(x0), y_px(z1), x_px(x1), y_px(z0)], fill=cutout_bg)
        # Port number above
        draw_centered_text(draw, x_px(cx), y_px(27.8), q["label"], f_num, ink_dark)
        # Dual LED bezels above port
        for lx_world, lz in q["led_positions_mm"]:
            lx = lx_world + 221.5
            r = 1.15 * (W / w_mm)
            draw.ellipse([x_px(lx) - r - 2, y_px(lz) - r - 2, x_px(lx) + r + 2, y_px(lz) + r + 2], fill=(140, 146, 156))
            draw.ellipse([x_px(lx) - r, y_px(lz) - r, x_px(lx) + r, y_px(lz) + r], fill=(42, 48, 52))

    # 3. 16x 25G SFP28 Section (8 stacked columns in 2 blocks)
    sfps = fp["sfp28_columns"]
    sx_left = sfps[0]["x_from_left_mm"][0]
    sx_right = sfps[-1]["x_from_left_mm"][1]
    s_mid = 0.5 * (sx_left + sx_right)

    # Bracketed header: [------- 25G SFP28 -------]
    sby = y_px(35.3)
    draw.line([(x_px(sx_left), sby + 6), (x_px(sx_left), sby), (x_px(s_mid - 16.0), sby)], fill=ink_mid, width=3)
    draw.line([(x_px(s_mid + 16.0), sby), (x_px(sx_right), sby), (x_px(sx_right), sby + 6)], fill=ink_mid, width=3)
    draw_centered_text(draw, x_px(s_mid), sby, "25G SFP28", f_hdr, ink_dark)

    for col in sfps:
        x0, x1 = col["x_from_left_mm"]
        cx = 0.5 * (x0 + x1)
        tz0, tz1 = col["top_z_mm"]
        bz0, bz1 = col["bottom_z_mm"]
        top_num = col["top_port"].split("-")[1]
        bot_num = col["bottom_port"].split("-")[1]

        # Stacked cage outer metallic surround & dark cutouts
        draw.rectangle([x_px(x0) - 3, y_px(tz1) - 3, x_px(x1) + 3, y_px(bz0) + 3], fill=cutout_rim)
        draw.rectangle([x_px(x0), y_px(tz1), x_px(x1), y_px(tz0)], fill=cutout_bg)
        draw.rectangle([x_px(x0), y_px(bz1), x_px(x1), y_px(bz0)], fill=cutout_bg)
        # Middle metallic septum between stacked ports
        draw.rectangle([x_px(x0), y_px(tz0), x_px(x1), y_px(bz1)], fill=(176, 182, 190))

        # Top odd label + upward arrow + per-port LED bezel (z = 32.7 mm)
        led_r = 0.72 * (W / w_mm)
        draw.ellipse([x_px(cx - 5.2) - led_r - 2, y_px(32.7) - led_r - 2, x_px(cx - 5.2) + led_r + 2, y_px(32.7) + led_r + 2], fill=(140, 146, 156))
        draw.ellipse([x_px(cx - 5.2) - led_r, y_px(32.7) - led_r, x_px(cx - 5.2) + led_r, y_px(32.7) + led_r], fill=(42, 48, 52))
        draw_centered_text(draw, x_px(cx + 0.3), y_px(32.7), top_num, f_num, ink_dark)
        # Upward triangle ▲
        ax, ay = x_px(cx + 5.0), y_px(32.7)
        draw.polygon([(ax, ay - 7), (ax - 5, ay + 6), (ax + 5, ay + 6)], fill=ink_accent)

        # Bottom even label + downward arrow + per-port LED bezel (z = 3.6 mm)
        draw.ellipse([x_px(cx - 5.2) - led_r - 2, y_px(3.6) - led_r - 2, x_px(cx - 5.2) + led_r + 2, y_px(3.6) + led_r + 2], fill=(140, 146, 156))
        draw.ellipse([x_px(cx - 5.2) - led_r, y_px(3.6) - led_r, x_px(cx - 5.2) + led_r, y_px(3.6) + led_r], fill=(42, 48, 52))
        draw_centered_text(draw, x_px(cx + 0.3), y_px(3.6), bot_num, f_num, ink_dark)
        bx, by_t = x_px(cx + 5.0), y_px(3.6)
        draw.polygon([(bx, by_t + 7), (bx - 5, by_t - 6), (bx + 5, by_t - 6)], fill=ink_accent)

    # 4. Stacked RJ45 (CONSOLE top, MGMT/BOOT bottom)
    rj = fp["rj45_stacked"]
    rx0, rx1 = rj["x_from_left_mm"]
    rcx = 0.5 * (rx0 + rx1)
    ct0, ct1 = rj["console_top"]["z_mm"]
    mb0, mb1 = rj["mgmt_bottom"]["z_mm"]
    draw.rectangle([x_px(rx0) - 4, y_px(ct1) - 4, x_px(rx1) + 4, y_px(mb0) + 4], fill=cutout_rim)
    draw.rectangle([x_px(rx0), y_px(ct1), x_px(rx1), y_px(ct0)], fill=cutout_bg)
    draw.rectangle([x_px(rx0), y_px(mb1), x_px(rx1), y_px(mb0)], fill=cutout_bg)
    draw.rectangle([x_px(rx0), y_px(ct0), x_px(rx1), y_px(mb1)], fill=(170, 175, 184))
    draw_centered_text(draw, x_px(rcx), y_px(34.0), "CONSOLE", f_lbl, ink_dark)
    draw_centered_text(draw, x_px(rcx), y_px(3.2), "MGMT/BOOT", f_lbl, ink_dark)

    # 5. Recessed RESET pinhole
    rst = fp["reset_pinhole"]
    rst_x = rst["x_from_left_mm"]
    rst_z = rst["center_z_mm"]
    rr = (rst["diameter_mm"] * 0.5) * (W / w_mm)
    draw.ellipse([x_px(rst_x) - rr - 4, y_px(rst_z) - rr - 4, x_px(rst_x) + rr + 4, y_px(rst_z) + rr + 4], fill=(150, 156, 164))
    draw.ellipse([x_px(rst_x) - rr, y_px(rst_z) - rr, x_px(rst_x) + rr, y_px(rst_z) + rr], fill=(18, 20, 24))
    draw_centered_text(draw, x_px(rst_x), y_px(21.5), "RESET", f_lbl, ink_dark)

    # 6. Vertical USB Type-A port
    usb = fp["usb_port"]
    ux0, ux1 = usb["x_from_left_mm"]
    uz0, uz1 = usb["z_mm"]
    ucx = 0.5 * (ux0 + ux1)
    draw.rectangle([x_px(ux0) - 4, y_px(uz1) - 4, x_px(ux1) + 4, y_px(uz0) + 4], fill=cutout_rim)
    draw.rectangle([x_px(ux0), y_px(uz1), x_px(ux1), y_px(uz0)], fill=cutout_bg)
    draw_centered_text(draw, x_px(ucx), y_px(29.0), "USB", f_lbl, ink_dark)

    # 7. Vertical Status LED Column (PWR1, PWR2, FAULT, USR)
    sleds = fp["status_leds"]
    lx = sleds["x_from_left_mm"]
    lr = (sleds["diameter_mm"] * 0.5) * (W / w_mm)
    for item in sleds["items"]:
        lz = item["z_mm"]
        draw.ellipse([x_px(lx) - lr - 3, y_px(lz) - lr - 3, x_px(lx) + lr + 3, y_px(lz) + lr + 3], fill=(138, 144, 154))
        draw.ellipse([x_px(lx) - lr, y_px(lz) - lr, x_px(lx) + lr, y_px(lz) + lr], fill=(38, 42, 46))
        # Left-aligned label right beside LED
        lbl_bbox = draw.textbbox((0, 0), item["label"], font=f_led)
        th = lbl_bbox[3] - lbl_bbox[1]
        draw.text((x_px(lx + 3.4), y_px(lz) - th / 2.0 - lbl_bbox[1]), item["label"], font=f_led, fill=ink_dark)

    # 8. Right Branding Zone: MikroTik logotype + CRS518-16XS-2XQ
    brand = fp["branding_zone"]
    bx0, bx1 = brand["x_from_left_mm"]
    bcx = 0.5 * (bx0 + bx1)
    # Draw crisp MikroTik wordmark + subtle accent divider bar
    draw_centered_text(draw, x_px(bcx), y_px(24.0), "MikroTik", f_brand, (34, 38, 44))
    # Subtle thin hairline under wordmark
    draw.line([(x_px(bcx - 42.0), y_px(16.6)), (x_px(bcx + 42.0), y_px(16.6))], fill=(148, 154, 164), width=3)
    draw_centered_text(draw, x_px(bcx), y_px(11.4), "CRS518-16XS-2XQ", f_model, (58, 64, 74))

    # Downsample cleanly to 2048x256 and apply ultra-fine powder-coat grain
    out = img.resize((2048, 256), Image.Resampling.LANCZOS)
    out = add_subtle_grain(out, amplitude=2, seed=101)
    out_path = OUT_DIR / "tex_front_faceplate_albedo.png"
    out.save(out_path, optimize=True)
    return out_path


def gen_top_cover(spec: dict) -> Path:
    """Generate 2048x1280 matte white/light-silver top lid with embossed CLOUD ROUTER SWITCH text."""
    W, H = 2048, 1280
    base = (230, 232, 236)  # #E6E8EC
    img = Image.new("RGB", (W, H), base)
    draw = ImageDraw.Draw(img)

    # Subtle satin sheet-metal edge shading along perimeter flanges
    for i in range(28):
        delta = int((28 - i) * 0.45)
        c = (base[0] - delta, base[1] - delta, base[2] - delta)
        draw.rectangle([i, i, W - 1 - i, H - 1 - i], outline=c)

    # Subtle side-seam chamfer lines near top/bottom (front/rear bend lines)
    draw.line([(0, 42), (W, 42)], fill=(214, 217, 222), width=2)
    draw.line([(0, 44), (W, 44)], fill=(240, 242, 245), width=2)
    draw.line([(0, H - 42), (W, H - 42)], fill=(214, 217, 222), width=2)

    # Embossed / silkscreened wide-tracked "CLOUD ROUTER SWITCH" centered on top cover
    text = "CLOUD ROUTER SWITCH"
    font = load_font(FONT_SANS_BOLD, 66)
    # Render with wide tracking (character spacing)
    spacing = 14
    widths = [draw.textbbox((0, 0), ch, font=font)[2] - draw.textbbox((0, 0), ch, font=font)[0] for ch in text]
    # Give spaces proper width
    widths = [32 if ch == " " else w for ch, w in zip(text, widths)]
    total_w = sum(widths) + spacing * (len(text) - 1)
    start_x = (W - total_w) / 2.0
    cy = H * 0.50

    # 3-pass debossed effect: subtle shadow (-2,-2), subtle highlight (+2,+2), crisp light-gray fill
    def draw_tracked(offset_x: float, offset_y: float, color):
        x = start_x + offset_x
        for ch, cw in zip(text, widths):
            if ch != " ":
                bb = draw.textbbox((0, 0), ch, font=font)
                th = bb[3] - bb[1]
                draw.text((x - bb[0], cy - th / 2.0 - bb[1] + offset_y), ch, font=font, fill=color)
            x += cw + spacing

    draw_tracked(-2, -2, (124, 130, 140))
    draw_tracked(2, 2, (246, 248, 251))
    draw_tracked(0, 0, (148, 154, 164))

    # Subtle smaller model stamp near bottom-right corner of lid
    f_sub = load_font(FONT_SANS, 24)
    draw.text((W - 350, H - 105), "CRS518-16XS-2XQ-RM", font=f_sub, fill=(160, 166, 176))

    out = add_subtle_grain(img, amplitude=2, seed=202)
    out_path = OUT_DIR / "tex_top_cover_albedo.png"
    out.save(out_path, optimize=True)
    return out_path


def gen_ports_interior_atlas(spec: dict) -> tuple[Path, Path]:
    """Generate 1024x1024 ports interior albedo + synchronized normal map (4 quadrants)."""
    W, H = 1024, 1024
    albedo = Image.new("RGB", (W, H), (32, 36, 42))
    height = Image.new("L", (W, H), 100)
    da = ImageDraw.Draw(albedo)
    dh = ImageDraw.Draw(height)

    # ============================================================
    # QUAD 1 (Top-Left, x: 0..512, y: 0..512): QSFP28 Interior
    # ============================================================
    da.rectangle([0, 0, 511, 511], fill=(22, 25, 30))
    dh.rectangle([0, 0, 511, 511], fill=40)
    # Stainless outer frame + perimeter EMI spring fingers
    da.rectangle([8, 8, 503, 503], outline=(182, 188, 196), width=16)
    dh.rectangle([8, 8, 503, 503], outline=210, width=16)
    for x in range(28, 484, 24):
        # Top and bottom EMI spring fingers
        da.rounded_rectangle([x, 18, x + 14, 46], radius=4, fill=(195, 202, 210), outline=(110, 116, 124))
        dh.rounded_rectangle([x, 18, x + 14, 46], radius=4, fill=240)
        da.rounded_rectangle([x, 465, x + 14, 493], radius=4, fill=(195, 202, 210), outline=(110, 116, 124))
        dh.rounded_rectangle([x, 465, x + 14, 493], radius=4, fill=240)
    for y in range(60, 452, 28):
        # Left/right optical guide rails
        da.rectangle([20, y, 56, y + 18], fill=(142, 148, 156))
        dh.rectangle([20, y, 56, y + 18], fill=185)
        da.rectangle([455, y, 491, y + 18], fill=(142, 148, 156))
        dh.rectangle([455, y, 491, y + 18], fill=185)
    # Internal dark housing + horizontal PCB card-edge connector with 19+19 gold fingers
    da.rectangle([72, 170, 440, 342], fill=(14, 16, 20), outline=(65, 70, 78), width=4)
    dh.rectangle([72, 170, 440, 342], fill=25)
    # Dark PCB tongue center
    da.rectangle([86, 232, 426, 280], fill=(18, 56, 48), outline=(36, 92, 78), width=2)
    dh.rectangle([86, 232, 426, 280], fill=140)
    # 19 top + 19 bottom ENIG gold card-edge fingers
    for i in range(19):
        fx = 94 + i * 17
        da.rectangle([fx, 190, fx + 10, 232], fill=(226, 186, 72), outline=(165, 130, 40))
        dh.rectangle([fx, 190, fx + 10, 232], fill=215)
        da.rectangle([fx, 280, fx + 10, 322], fill=(226, 186, 72), outline=(165, 130, 40))
        dh.rectangle([fx, 280, fx + 10, 322], fill=215)
    # Alignment keyway slots
    da.rectangle([244, 176, 268, 336], fill=(12, 14, 18))
    dh.rectangle([244, 176, 268, 336], fill=15)

    # ============================================================
    # QUAD 2 (Top-Right, x: 512..1024, y: 0..512): SFP28 Interior
    # ============================================================
    da.rectangle([512, 0, 1023, 511], fill=(38, 42, 48))
    dh.rectangle([512, 0, 1023, 511], fill=70)
    # Brushed stainless metallic cage walls
    da.rectangle([522, 10, 1013, 501], fill=(128, 134, 142), outline=(196, 202, 210), width=14)
    dh.rectangle([522, 10, 1013, 501], fill=165, outline=235, width=14)
    # Recessed cage cavity
    da.rectangle([558, 46, 977, 465], fill=(22, 25, 30), outline=(88, 94, 104), width=5)
    dh.rectangle([558, 46, 977, 465], fill=35)
    # Side detent clips
    for y in (120, 340):
        da.rectangle([540, y, 578, y + 52], fill=(178, 184, 192))
        dh.rectangle([540, y, 578, y + 52], fill=220)
        da.rectangle([957, y, 995, y + 52], fill=(178, 184, 192))
        dh.rectangle([957, y, 995, y + 52], fill=220)
    # Rear 20-pin connector strip (upper)
    da.rectangle([600, 92, 935, 198], fill=(18, 20, 24), outline=(72, 78, 86), width=3)
    for i in range(10):
        px = 618 + i * 31
        da.rectangle([px, 108, px + 18, 146], fill=(224, 184, 68))
        dh.rectangle([px, 108, px + 18, 146], fill=225)
        da.rectangle([px, 156, px + 18, 188], fill=(224, 184, 68))
        dh.rectangle([px, 156, px + 18, 188], fill=225)
    # Duplex LC optical ferrule twin circular bores (lower sub-section for transceiver face)
    for cx in (688, 846):
        da.rectangle([cx - 64, 248, cx + 64, 412], fill=(16, 18, 22), outline=(92, 98, 108), width=4)
        dh.rectangle([cx - 64, 248, cx + 64, 412], fill=45)
        da.ellipse([cx - 42, 288, cx + 42, 372], fill=(48, 54, 62), outline=(145, 152, 162), width=4)
        dh.ellipse([cx - 42, 288, cx + 42, 372], fill=130)
        da.ellipse([cx - 24, 306, cx + 24, 354], fill=(10, 12, 16))
        dh.ellipse([cx - 24, 306, cx + 24, 354], fill=15)
        da.ellipse([cx - 8, 322, cx + 8, 338], fill=(28, 86, 118))  # subtle ceramic/glass lens glint

    # ============================================================
    # QUAD 3 (Bottom-Left, x: 0..512, y: 512..1024): RJ45 8P8C
    # ============================================================
    da.rectangle([0, 512, 511, 1023], fill=(148, 154, 162))
    dh.rectangle([0, 512, 511, 1023], fill=195)
    # Shielded metallic RJ45 outer bezel
    da.rectangle([16, 528, 495, 1007], fill=(168, 174, 182), outline=(212, 218, 226), width=8)
    dh.rectangle([16, 528, 495, 1007], fill=215)
    # Top-left Green LED and Top-right Amber LED corner lenses
    da.rectangle([38, 550, 132, 626], fill=(34, 168, 66), outline=(88, 94, 102), width=4)
    dh.rectangle([38, 550, 132, 626], fill=235)
    da.rectangle([379, 550, 473, 626], fill=(214, 146, 26), outline=(88, 94, 102), width=4)
    dh.rectangle([379, 550, 473, 626], fill=235)
    # Authentic T-shaped RJ45 8P8C dark cavity
    da.rectangle([72, 650, 440, 968], fill=(16, 18, 22), outline=(64, 70, 78), width=5)
    dh.rectangle([72, 650, 440, 968], fill=22)
    # Upper latch cutout
    da.rectangle([176, 566, 336, 656], fill=(16, 18, 22))
    dh.rectangle([176, 566, 336, 656], fill=22)
    da.rectangle([212, 540, 300, 574], fill=(16, 18, 22))
    dh.rectangle([212, 540, 300, 574], fill=22)
    # 8 angled gold spring contact pins inside dark cavity
    for i in range(8):
        px = 114 + i * 38
        # Pin groove slot
        da.rectangle([px - 4, 756, px + 20, 948], fill=(26, 28, 34))
        dh.rectangle([px - 4, 756, px + 20, 948], fill=60)
        # Bright gold spring pin
        da.rectangle([px, 772, px + 14, 934], fill=(232, 192, 74), outline=(170, 132, 38))
        dh.rectangle([px, 772, px + 14, 934], fill=230)
        # Specular highlight bar across curved pin bend
        da.rectangle([px + 2, 830, px + 12, 858], fill=(252, 228, 132))
        dh.rectangle([px + 2, 830, px + 12, 858], fill=255)

    # ============================================================
    # QUAD 4 (Bottom-Right, x: 512..1024, y: 512..1024): USB-A + IEC C14 + 12POW150
    # ============================================================
    da.rectangle([512, 512, 1023, 1023], fill=(42, 46, 52))
    dh.rectangle([512, 512, 1023, 1023], fill=135)

    # Left Sub-panel (x: 512..704, y: 512..1024): Vertical USB Type-A
    da.rectangle([528, 536, 688, 1000], fill=(176, 182, 190), outline=(218, 224, 232), width=6)
    dh.rectangle([528, 536, 688, 1000], fill=220)
    da.rectangle([546, 554, 670, 982], fill=(16, 18, 22))
    dh.rectangle([546, 554, 670, 982], fill=25)
    # Plastic USB tongue (dark charcoal/black for USB 2.0 with subtle blue tint)
    da.rectangle([558, 574, 608, 962], fill=(32, 42, 56), outline=(56, 70, 92), width=3)
    dh.rectangle([558, 574, 608, 962], fill=175)
    # 4 gold contacts along tongue edge
    for i in range(4):
        cy = 604 + i * 92
        da.rectangle([600, cy, 622, cy + 54], fill=(230, 190, 72))
        dh.rectangle([600, cy, 622, cy + 54], fill=235)

    # Right Sub-panel (x: 704..1024, y: 512..1024): IEC C14 AC Inlet + 12POW150 Rear Silkscreen
    da.rectangle([714, 528, 1010, 1008], fill=(36, 40, 46), outline=(84, 90, 98), width=4)
    dh.rectangle([714, 528, 1010, 1008], fill=145)
    # IEC 60320 C14 beveled-top polygon cavity (y: 556..772)
    iec_poly = [(774, 566), (950, 566), (986, 616), (986, 760), (738, 760), (738, 616)]
    da.polygon(iec_poly, fill=(14, 16, 20), outline=(76, 82, 90))
    dh.polygon(iec_poly, fill=20)
    # 3 Brass/Nickel IEC Prongs: Top Center (PE Ground), Bottom Left (L), Bottom Right (N)
    prongs = [
        (850, 594, 874, 668),  # PE Ground (top center)
        (776, 662, 800, 736),  # Line (left)
        (924, 662, 948, 736),  # Neutral (right)
    ]
    for px0, py0, px1, py1 in prongs:
        da.rectangle([px0, py0, px1, py1], fill=(208, 194, 142), outline=(120, 110, 78), width=2)
        dh.rectangle([px0, py0, px1, py1], fill=245)

    # 12POW150 Rear Silkscreen below IEC inlet (y: 780..996)
    f_psu_b = load_font(FONT_SANS_BOLD, 24)
    f_psu_s = load_font(FONT_SANS_BOLD, 17)
    f_psu_xs = load_font(FONT_MONO_BOLD, 15)
    draw_centered_text(da, 862, 802, "12POW150  •  150W", f_psu_b, (230, 234, 240))
    draw_centered_text(da, 862, 838, "100-240V~ 47-63Hz 2.5A", f_psu_s, (200, 206, 214))
    draw_centered_text(da, 862, 868, "OUTPUT: +12V 12.5A", f_psu_xs, (182, 188, 198))
    # Status LED indicators (OK green / FAULT amber)
    da.ellipse([748, 902, 774, 928], fill=(38, 212, 84), outline=(180, 186, 194), width=2)
    da.text((784, 904), "OK", font=f_psu_s, fill=(220, 226, 232))
    da.ellipse([860, 902, 886, 928], fill=(224, 130, 32), outline=(180, 186, 194), width=2)
    da.text((896, 904), "FAULT", font=f_psu_s, fill=(220, 226, 232))
    draw_centered_text(da, 862, 964, "PSU1 / PSU2   CE  RoHS", f_psu_xs, (164, 170, 180))

    albedo_path = OUT_DIR / "tex_ports_interior_atlas.png"
    normal_path = OUT_DIR / "tex_ports_interior_normal.png"
    albedo.save(albedo_path, optimize=True)
    normal = heightmap_to_normal(height, strength=2.6, blur_radius=0.8)
    normal.save(normal_path, optimize=True)
    return albedo_path, normal_path


def gen_pcb_mainboard(spec: dict) -> tuple[Path, Path]:
    """
    Generate 2048x1365 dark-emerald/teal MikroTik FR-4 mainboard albedo + normal map.
    UV convention matching PCB_Main_Switchboard bbox X[-214..+115], Y[-124..+68]:
      U = (X + 214.0) / 329.0  -> PIL x = U * 2048
      V = (Y + 124.0) / 192.0  -> PIL y = (1 - V) * 1365 (Bottom of image = FRONT ports, Top = REAR)
    """
    W, H = 2048, 1365
    x_min, x_max = -214.0, 115.0
    y_min, y_max = -124.0, 68.0

    def px(x_mm: float) -> float:
        return ((x_mm - x_min) / (x_max - x_min)) * W

    def py(y_mm: float) -> float:
        return (1.0 - (y_mm - y_min) / (y_max - y_min)) * H

    # Base dark emerald/teal MikroTik FR-4 soldermask
    albedo = Image.new("RGB", (W, H), (14, 74, 62))  # #0E4A3E
    height = Image.new("L", (W, H), 115)
    da = ImageDraw.Draw(albedo)
    dh = ImageDraw.Draw(height)

    copper_pour = (11, 61, 51)
    trace_light = (26, 114, 94)
    trace_diff = (34, 132, 108)
    silk = (232, 236, 238)
    gold_pad = (218, 182, 74)
    gold_ring = (174, 140, 48)
    via_dark = (18, 22, 24)

    # Copper ground-plane zones (slight tonal variation + height relief)
    zones = [
        (-208, -118, 48, 62),
        (50, -118, 110, -40),
    ]
    for zx0, zy0, zx1, zy1 in zones:
        da.rectangle([px(zx0), py(zy1), px(zx1), py(zy0)], fill=copper_pour, outline=(18, 92, 76), width=3)
        dh.rectangle([px(zx0), py(zy1), px(zx1), py(zy0)], fill=124)

    # Cutout indicator for PSU bay notch (X > 52, Y > -38) darker edge
    da.rectangle([px(54), py(68), px(115), py(-36)], fill=(8, 42, 36))

    # ============================================================
    # Differential 25G SerDes Trace Bundles fanning out from U1 98DX8525
    # Center of U1 98DX8525: X = -101 mm, Y = -1 mm
    # ============================================================
    asic_cx, asic_cy = -101.0, -1.0

    # 1) 8x 25G differential lanes (4 per QSFP28 port) to J1-J2 QSFP28 (X=-193.4, -168.4, Y=-110)
    for port_idx, qx in enumerate([-193.4, -168.4]):
        for lane in range(8):
            off = (lane - 3.5) * 1.6
            sx = asic_cx - 32.0 + port_idx * 10.0 + lane * 1.2
            sy = asic_cy - 18.0 - lane * 2.2
            mid_y = -48.0 - lane * 2.0
            tx = qx + off
            ty = -102.0
            # Draw differential pair (2 parallel traces)
            for dp in (-0.45, 0.45):
                pts = [
                    (px(sx + dp), py(sy)),
                    (px(sx + dp), py(mid_y)),
                    (px(tx + dp), py(mid_y - 24.0)),
                    (px(tx + dp), py(ty)),
                ]
                da.line(pts, fill=trace_diff, width=2)
                dh.line(pts, fill=165, width=2)

    # 2) 16x 25G differential pairs from U1 98DX8525 forward to J3-J10 SFP28 columns
    sfp_cols_x = [-138.0, -122.5, -107.0, -91.5, -72.0, -56.5, -41.0, -25.5]
    for ci, sx_port in enumerate(sfp_cols_x):
        for pair in range(4):
            off = (pair - 1.5) * 2.4
            start_x = asic_cx - 28.0 + ci * 8.0 + pair * 1.3
            start_y = asic_cy - 24.0
            bend_y = -46.0 - (ci % 4) * 3.5 - pair * 1.4
            end_x = sx_port + off
            end_y = -98.0
            # Add tiny serpentine length-matching jog on inner lanes
            pts = [
                (px(start_x), py(start_y)),
                (px(start_x), py(bend_y)),
                (px(end_x), py(bend_y - 16.0)),
                (px(end_x + 1.2), py(bend_y - 20.0)),
                (px(end_x - 1.2), py(bend_y - 24.0)),
                (px(end_x), py(bend_y - 28.0)),
                (px(end_x), py(end_y)),
            ]
            da.line(pts, fill=trace_light, width=2)
            dh.line(pts, fill=160, width=2)

    # 3) 1 Gbps MII/SGMII management bus from U1 98DX8525 right to U2 QCA9531 (X=+35, Y=-75)
    for k in range(10):
        gy = -10.0 - k * 2.4
        pts = [
            (px(asic_cx + 36.0), py(gy)),
            (px(-18.0 + k * 1.5), py(gy)),
            (px(20.0 + k * 1.5), py(-68.0 - k * 1.0)),
            (px(36.0), py(-68.0 - k * 1.0)),
        ]
        da.line(pts, fill=trace_light, width=2)
        dh.line(pts, fill=158, width=2)

    # 4) Rear FAN_BUS PWM/Tach traces from U1/U2 rear to FAN_BUS header (X=-56..+32, Y=+56 mm)
    for k in range(12):
        fx = -52.0 + k * 7.2
        pts = [
            (px(asic_cx + 10.0 + k * 2.5), py(asic_cy + 28.0)),
            (px(fx), py(42.0)),
            (px(fx), py(56.0)),
        ]
        da.line(pts, fill=trace_light, width=2)
        dh.line(pts, fill=155, width=2)

    # 5) Heavy 12V VRM power rails from PSU_12V_IN (X=+46, Y=-18..+24) to VRM bank around ASIC
    for k in range(6):
        vy = -12.0 + k * 7.5
        da.line([(px(46.0), py(vy)), (px(-42.0), py(vy))], fill=(32, 138, 112), width=6)
        dh.line([(px(46.0), py(vy)), (px(-42.0), py(vy))], fill=175, width=6)

    # ============================================================
    # Component Footprints, BGA Pad Grids, SMD Decoupling Arrays & Silkscreen
    # ============================================================
    f_silk_lg = load_font(FONT_MONO_BOLD, 26)
    f_silk_md = load_font(FONT_MONO_BOLD, 20)
    f_silk_sm = load_font(FONT_MONO_BOLD, 15)

    # U1 98DX8525 BGA Footprint + Heatsink Keepout Outline
    da.rectangle([px(-140), py(38), px(-62), py(-40)], outline=silk, width=3)
    da.rectangle([px(-120), py(18), px(-82), py(-20)], fill=(12, 54, 46), outline=silk, width=2)
    # BGA gold via/pad grid inside U1
    for r in range(11):
        for c in range(11):
            gx = -117.0 + c * 3.2
            gy = -17.0 + r * 3.2
            da.ellipse([px(gx) - 3, py(gy) - 3, px(gx) + 3, py(gy) + 3], fill=gold_pad)
            dh.ellipse([px(gx) - 3, py(gy) - 3, px(gx) + 3, py(gy) + 3], fill=190)
    # 4 heatsink spring-pin mounting holes around U1
    for hx, hy in [(-134, 32), (-68, 32), (-134, -34), (-68, -34)]:
        da.ellipse([px(hx) - 18, py(hy) - 18, px(hx) + 18, py(hy) + 18], fill=gold_pad, outline=gold_ring, width=2)
        da.ellipse([px(hx) - 8, py(hy) - 8, px(hx) + 8, py(hy) + 8], fill=via_dark)
        dh.ellipse([px(hx) - 18, py(hy) - 18, px(hx) + 18, py(hy) + 18], fill=200)
        dh.ellipse([px(hx) - 8, py(hy) - 8, px(hx) + 8, py(hy) + 8], fill=40)
    draw_centered_text(da, px(-101), py(44), "U1  98DX8525  ALDRIN2", f_silk_lg, silk)

    # J1-J2 QSFP28 footprints
    for idx, qx in enumerate([-193.4, -168.4], start=1):
        da.rectangle([px(qx - 10.2), py(-56), px(qx + 10.2), py(-122)], outline=silk, width=3)
        draw_centered_text(da, px(qx), py(-50), f"J{idx} QSFP28", f_silk_sm, silk)
        # 38-pin surface-mount pads
        for p in range(19):
            ppx = qx - 8.2 + p * 0.9
            da.rectangle([px(ppx) - 1, py(-88), px(ppx) + 1, py(-95)], fill=gold_pad)
            da.rectangle([px(ppx) - 1, py(-98), px(ppx) + 1, py(-105)], fill=gold_pad)

    # J3-J10 SFP28 footprints
    for idx, sx_port in enumerate(sfp_cols_x, start=3):
        da.rectangle([px(sx_port - 7.0), py(-72), px(sx_port + 7.0), py(-122)], outline=silk, width=2)
        draw_centered_text(da, px(sx_port), py(-66), f"J{idx}", f_silk_sm, silk)
    draw_centered_text(da, px(-82), py(-59), "J3-J10  16x 25G SFP28", f_silk_md, silk)

    # U2 QCA9531 + DDR2 + SPI Flash Management Section
    da.rectangle([px(18), py(-56), px(52), py(-90)], fill=(12, 54, 46), outline=silk, width=3)
    draw_centered_text(da, px(35), py(-50), "U2 QCA9531", f_silk_md, silk)
    # DDR2 & SPI Flash outlines
    da.rectangle([px(58), py(-58), px(82), py(-76)], outline=silk, width=2)
    draw_centered_text(da, px(70), py(-53), "U3 DDR2", f_silk_sm, silk)
    da.rectangle([px(58), py(-80), px(78), py(-94)], outline=silk, width=2)
    draw_centered_text(da, px(68), py(-99), "U4 FLASH", f_silk_sm, silk)
    # Front I/O headers (RJ45, USB, LEDs)
    da.rectangle([px(-5), py(-96), px(12), py(-122)], outline=silk, width=2)
    draw_centered_text(da, px(3.5), py(-91), "RJ45", f_silk_sm, silk)
    da.rectangle([px(33), py(-96), px(43), py(-122)], outline=silk, width=2)
    draw_centered_text(da, px(38), py(-91), "USB", f_silk_sm, silk)

    # Multi-phase VRM section (left/right/rear of ASIC)
    da.rectangle([px(-46), py(32), px(22), py(-32)], outline=silk, width=2)
    draw_centered_text(da, px(-12), py(38), "VRM 12V->1.0V / 3.3V", f_silk_md, silk)
    for k in range(5):
        vy = -22.0 + k * 11.0
        # Inductor & polymer cap footprints
        da.rectangle([px(-38), py(vy + 4), px(-24), py(vy - 4)], fill=(20, 88, 72), outline=silk, width=2)
        da.ellipse([px(-14) - 18, py(vy) - 18, px(-14) + 18, py(vy) + 18], outline=silk, width=2)
        da.rectangle([px(2), py(vy + 3.5), px(14), py(vy - 3.5)], fill=gold_pad)
        dh.rectangle([px(-38), py(vy + 4), px(-24), py(vy - 4)], fill=185)

    # PSU_12V_IN & FAN_BUS Silkscreen Headers
    da.rectangle([px(34), py(28), px(48), py(-22)], outline=silk, width=3)
    draw_centered_text(da, px(41), py(34), "PSU_12V_IN", f_silk_sm, silk)
    for p in range(6):
        py_pad = -16.0 + p * 7.5
        da.ellipse([px(41) - 12, py(py_pad) - 12, px(41) + 12, py(py_pad) + 12], fill=gold_pad)
        da.ellipse([px(41) - 5, py(py_pad) - 5, px(41) + 5, py(py_pad) + 5], fill=via_dark)

    da.rectangle([px(-58), py(63), px(34), py(53)], outline=silk, width=3)
    draw_centered_text(da, px(-12), py(47), "FAN_BUS  4x PWM/TACH", f_silk_md, silk)
    for p in range(16):
        fx = -53.0 + p * 5.5
        da.rectangle([px(fx) - 3, py(60), px(fx) + 3, py(56)], fill=gold_pad)

    # Board identity silkscreen cleanly positioned on open upper-left strip
    da.text((px(-192), py(60)), "MikroTik  CRS518-16XS-2XQ-RM  REV r2", font=f_silk_md, fill=silk)

    # Hundreds of deterministic SMD decoupling capacitors & ground stitching vias
    rng = random.Random(518)
    for _ in range(260):
        sx = rng.uniform(-204, 102)
        sy = rng.uniform(-114, 54)
        if sx > 52 and sy > -36:
            continue
        if -122 < sx < -80 and -22 < sy < 20:
            continue
        x0, y0 = px(sx), py(sy)
        # Tiny 0402 SMD pad pair
        da.rectangle([x0 - 5, y0 - 2, x0 - 2, y0 + 2], fill=gold_pad)
        da.rectangle([x0 + 2, y0 - 2, x0 + 5, y0 + 2], fill=gold_pad)
        da.rectangle([x0 - 2, y0 - 2, x0 + 2, y0 + 2], fill=(92, 68, 42))
        dh.rectangle([x0 - 5, y0 - 2, x0 + 5, y0 + 2], fill=195)

    for _ in range(420):
        vx = rng.uniform(-208, 106)
        vy = rng.uniform(-118, 60)
        if vx > 52 and vy > -36:
            continue
        x0, y0 = px(vx), py(vy)
        da.ellipse([x0 - 3, y0 - 3, x0 + 3, y0 + 3], fill=gold_ring)
        da.ellipse([x0 - 1, y0 - 1, x0 + 1, y0 + 1], fill=via_dark)
        dh.ellipse([x0 - 3, y0 - 3, x0 + 3, y0 + 3], fill=80)

    # Perimeter ENIG mounting holes (standoffs)
    mount_holes = [
        (-206, -116), (-206, 58), (-154, 44), (44, 58),
        (44, -116), (104, -116), (104, -44), (-100, -116),
    ]
    for mx, my in mount_holes:
        x0, y0 = px(mx), py(my)
        da.ellipse([x0 - 20, y0 - 20, x0 + 20, y0 + 20], fill=gold_pad, outline=gold_ring, width=2)
        for a in range(0, 360, 45):
            rad = math.radians(a)
            da.ellipse(
                [x0 + math.cos(rad) * 14 - 2, y0 + math.sin(rad) * 14 - 2,
                 x0 + math.cos(rad) * 14 + 2, y0 + math.sin(rad) * 14 + 2],
                fill=via_dark,
            )
        da.ellipse([x0 - 9, y0 - 9, x0 + 9, y0 + 9], fill=via_dark)
        dh.ellipse([x0 - 20, y0 - 20, x0 + 20, y0 + 20], fill=215)
        dh.ellipse([x0 - 9, y0 - 9, x0 + 9, y0 + 9], fill=30)

    albedo_path = OUT_DIR / "tex_pcb_mainboard_albedo.png"
    normal_path = OUT_DIR / "tex_pcb_mainboard_normal.png"
    albedo.save(albedo_path, optimize=True)
    normal = heightmap_to_normal(height, strength=2.2, blur_radius=0.6)
    normal.save(normal_path, optimize=True)
    return albedo_path, normal_path


def gen_chips_labels(spec: dict) -> Path:
    """Generate 1024x1024 atlas of laser-etched IC markings, PSU/Fan/Optic/Compliance labels."""
    W, H = 1024, 1024
    img = Image.new("RGB", (W, H), (28, 30, 34))
    d = ImageDraw.Draw(img)

    # Helper to convert UV rect [u0, v0, u1, v1] into PIL box [x0, y0, x1, y1]
    regions = spec["textures"]["files"]["chips_labels_albedo"]["regions_uv"]

    def uv_box(name: str):
        u0, v0, u1, v1 = regions[name]
        return int(round(u0 * W)), int(round((1.0 - v1) * H)), int(round(u1 * W)), int(round((1.0 - v0) * H))

    # 1. Marvell Prestera Aldrin2 98DX8525 ASIC (0..512, 0..512)
    x0, y0, x1, y1 = uv_box("asic_marvell_98dx8525")
    d.rectangle([x0, y0, x1 - 1, y1 - 1], fill=(24, 46, 40))  # green BGA substrate border
    d.rectangle([x0 + 28, y0 + 28, x1 - 28, y1 - 28], fill=(32, 35, 40), outline=(58, 62, 70), width=4)
    # Pin-1 laser triangle
    d.polygon([(x0 + 48, y0 + 48), (x0 + 82, y0 + 48), (x0 + 48, y0 + 82)], fill=(198, 204, 212))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 132, "MARVELL", load_font(FONT_SANS_BOLD, 56), (216, 222, 230))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 206, "PRESTERA", load_font(FONT_SANS_BOLD, 34), (190, 196, 206))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 266, "98DX8525", load_font(FONT_MONO_BOLD, 48), (228, 232, 238))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 322, "ALDRIN2  •  1.2 Tbps", load_font(FONT_MONO_BOLD, 24), (178, 184, 194))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 368, "B1-C2438  TAIWAN", load_font(FONT_MONO, 20), (156, 162, 172))
    draw_datamatrix(d, x0 + 382, y0 + 382, 74, cells=10, seed=98, fg=(196, 202, 210))

    # 2. Qualcomm Atheros QCA9531 (512..768, 0..256)
    x0, y0, x1, y1 = uv_box("cpu_qca9531")
    d.rectangle([x0 + 8, y0 + 8, x1 - 8, y1 - 8], fill=(30, 33, 38), outline=(72, 78, 86), width=3)
    d.ellipse([x0 + 24, y0 + 24, x0 + 40, y0 + 40], fill=(180, 186, 196))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 76, "QUALCOMM", load_font(FONT_SANS_BOLD, 28), (212, 218, 226))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 112, "ATHEROS", load_font(FONT_SANS_BOLD, 22), (186, 192, 200))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 154, "QCA9531-BL3A", load_font(FONT_MONO_BOLD, 24), (226, 230, 236))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 194, "650MHz MIPSBE", load_font(FONT_MONO, 17), (168, 174, 184))

    # 3. Micron DDR2 128MB (768..1024, 0..256)
    x0, y0, x1, y1 = uv_box("dram_micron_ddr2")
    d.rectangle([x0 + 8, y0 + 8, x1 - 8, y1 - 8], fill=(26, 29, 34), outline=(68, 72, 80), width=3)
    d.ellipse([x0 + 24, y0 + 24, x0 + 38, y0 + 38], fill=(180, 186, 196))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 80, "MICRON", load_font(FONT_SANS_BOLD, 34), (216, 222, 230))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 132, "DDR2 128MB", load_font(FONT_MONO_BOLD, 26), (206, 212, 220))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 178, "MT47H64M16HR", load_font(FONT_MONO, 18), (166, 172, 182))

    # 4. Winbond 32MB SPI Flash (512..768, 256..512)
    x0, y0, x1, y1 = uv_box("flash_winbond_32mb")
    d.rectangle([x0 + 8, y0 + 8, x1 - 8, y1 - 8], fill=(24, 27, 32), outline=(68, 74, 82), width=3)
    d.ellipse([x0 + 22, y0 + 22, x0 + 36, y0 + 36], fill=(180, 186, 196))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 82, "winbond", load_font(FONT_SANS_BOLD, 34), (214, 220, 228))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 136, "25Q256JVFQ", load_font(FONT_MONO_BOLD, 26), (208, 214, 222))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 182, "32MB SPI FLASH", load_font(FONT_MONO, 18), (170, 176, 186))

    # 5. MT-HotSwapFan Sticker (768..1024, 256..512)
    x0, y0, x1, y1 = uv_box("fan_label_mthotswap")
    d.rectangle([x0 + 6, y0 + 6, x1 - 6, y1 - 6], fill=(236, 238, 242), outline=(140, 146, 156), width=3)
    d.rectangle([x0 + 6, y0 + 6, x1 - 6, y0 + 58], fill=(34, 38, 46))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 32, "MikroTik", load_font(FONT_SANS_BOLD, 26), (242, 244, 248))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 94, "MT-HotSwapFan", load_font(FONT_SANS_BOLD, 22), (28, 32, 38))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 132, "DC 12V  0.55A", load_font(FONT_MONO_BOLD, 20), (48, 54, 64))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 166, "40x40x28 mm PWM", load_font(FONT_MONO, 17), (64, 70, 80))
    draw_centered_text(d, (x0 + x1) / 2, y0 + 206, "CE  EAC  RoHS  ▲ AIR", load_font(FONT_SANS_BOLD, 16), (38, 44, 52))

    # 6. PSU 12POW150 Top Rating Sticker (0..512, 512..768)
    x0, y0, x1, y1 = uv_box("psu_label_12pow150")
    d.rectangle([x0 + 8, y0 + 8, x1 - 8, y1 - 8], fill=(238, 240, 244), outline=(136, 142, 152), width=3)
    d.rectangle([x0 + 8, y0 + 8, x1 - 8, y0 + 62], fill=(30, 34, 42))
    d.text((x0 + 24, y0 + 20), "MikroTik  12POW150", font=load_font(FONT_SANS_BOLD, 28), fill=(244, 246, 250))
    d.text((x1 - 122, y0 + 22), "150W", font=load_font(FONT_SANS_BOLD, 26), fill=(68, 214, 108))
    d.text((x0 + 24, y0 + 78), "SWITCHING POWER SUPPLY (HOT-SWAP)", font=load_font(FONT_SANS_BOLD, 17), fill=(32, 36, 42))
    d.text((x0 + 24, y0 + 108), "INPUT:   100-240V AC  47-63Hz  2.5A", font=load_font(FONT_MONO_BOLD, 18), fill=(42, 48, 56))
    d.text((x0 + 24, y0 + 136), "OUTPUT:  +12V DC  12.5A  (150W MAX)", font=load_font(FONT_MONO_BOLD, 18), fill=(42, 48, 56))
    d.text((x0 + 24, y0 + 168), "CE   FC   EAC   RoHS   80+ GOLD", font=load_font(FONT_SANS_BOLD, 16), fill=(64, 70, 80))
    draw_barcode(d, x0 + 24, y0 + 196, x1 - 24, y1 - 20, seed=150)

    # 7. QSFP28 Transceiver Label XQ+85MP01D (512..1024, 512..768)
    x0, y0, x1, y1 = uv_box("optic_qsfp28_label")
    d.rectangle([x0 + 8, y0 + 8, x1 - 8, y1 - 8], fill=(240, 244, 246), outline=(42, 166, 182), width=4)
    d.rectangle([x0 + 8, y0 + 8, x1 - 8, y0 + 62], fill=(24, 152, 168))
    d.text((x0 + 24, y0 + 20), "MikroTik  XQ+85MP01D", font=load_font(FONT_SANS_BOLD, 28), fill=(250, 252, 254))
    d.text((x0 + 24, y0 + 78), "100GBASE-SR4  QSFP28  TRANSCEIVER", font=load_font(FONT_SANS_BOLD, 19), fill=(26, 30, 36))
    d.text((x0 + 24, y0 + 112), "850nm  MMF  MPO-12  100m  DDM", font=load_font(FONT_MONO_BOLD, 19), fill=(44, 50, 58))
    d.text((x0 + 24, y0 + 144), "CLASS 1 LASER PRODUCT  IEC 60825-1", font=load_font(FONT_SANS_BOLD, 16), fill=(72, 78, 86))
    draw_barcode(d, x0 + 24, y0 + 176, x1 - 120, y1 - 22, seed=100)
    draw_datamatrix(d, x1 - 98, y0 + 162, 76, cells=10, seed=101, fg=(24, 28, 34))

    # 8. SFP28 Transceiver Label XS+85LC01D (0..512, 768..1024)
    x0, y0, x1, y1 = uv_box("optic_sfp28_label")
    d.rectangle([x0 + 8, y0 + 8, x1 - 8, y1 - 8], fill=(242, 244, 246), outline=(146, 152, 162), width=3)
    d.rectangle([x0 + 8, y0 + 8, x1 - 8, y0 + 58], fill=(38, 44, 54))
    d.text((x0 + 24, y0 + 18), "MikroTik  XS+85LC01D", font=load_font(FONT_SANS_BOLD, 28), fill=(248, 250, 252))
    d.text((x0 + 24, y0 + 76), "25GBASE-SR  SFP28  OPTICAL MODULE", font=load_font(FONT_SANS_BOLD, 19), fill=(28, 32, 38))
    d.text((x0 + 24, y0 + 110), "850nm  Duplex LC  100m  3.3V  DDM", font=load_font(FONT_MONO_BOLD, 18), fill=(48, 54, 62))
    d.text((x0 + 24, y0 + 144), "21CFR(J) CLASS 1 LASER  •  S/N: XS25G8841", font=load_font(FONT_MONO, 16), fill=(72, 78, 86))
    draw_barcode(d, x0 + 24, y0 + 176, x1 - 24, y1 - 22, seed=25)

    # 9. Chassis Serial & Compliance Sticker (512..1024, 768..1024)
    x0, y0, x1, y1 = uv_box("chassis_serial_compliance")
    d.rectangle([x0 + 8, y0 + 8, x1 - 8, y1 - 8], fill=(242, 243, 245), outline=(126, 132, 142), width=3)
    d.text((x0 + 24, y0 + 20), "MikroTik", font=load_font(FONT_SANS_BOLD, 30), fill=(26, 30, 36))
    d.text((x0 + 188, y0 + 24), "CRS518-16XS-2XQ-RM", font=load_font(FONT_SANS_BOLD, 24), fill=(52, 58, 68))
    d.line([(x0 + 20, y0 + 62), (x1 - 20, y0 + 62)], fill=(166, 172, 182), width=2)
    d.text((x0 + 24, y0 + 74), "S/N: HFA09CRS518X/412   r2", font=load_font(FONT_MONO_BOLD, 20), fill=(32, 36, 42))
    d.text((x0 + 24, y0 + 104), "MAC: D4:01:C3:51:80:01  (19 ports)", font=load_font(FONT_MONO_BOLD, 18), fill=(46, 52, 60))
    d.text((x0 + 24, y0 + 134), "100-240V~ 47-63Hz Max 77W  Made in Latvia", font=load_font(FONT_SANS_BOLD, 16), fill=(62, 68, 78))
    d.text((x0 + 24, y0 + 162), "CE   FC   EAC   UKCA   RoHS", font=load_font(FONT_SANS_BOLD, 20), fill=(28, 32, 38))
    draw_barcode(d, x0 + 24, y0 + 194, x1 - 24, y1 - 18, seed=518)

    out_path = OUT_DIR / "tex_chips_labels_albedo.png"
    img.save(out_path, optimize=True)
    return out_path


def gen_telemetry_default(spec: dict) -> Path:
    """Generate 512x192 sleek dark anodized OLED screen texture for Status_Telemetry_Plate."""
    W, H = 512, 192
    img = Image.new("RGB", (W, H), (10, 15, 24))
    d = ImageDraw.Draw(img)

    # Subtle chamfered dark anodized outer bezel + inner hairline glow
    d.rectangle([0, 0, W - 1, H - 1], outline=(48, 58, 74), width=4)
    d.rectangle([6, 6, W - 7, H - 7], fill=(8, 13, 21), outline=(28, 74, 96), width=2)

    # Top status header bar
    d.rectangle([10, 10, W - 11, 56], fill=(14, 28, 42))
    d.line([(10, 56), (W - 11, 56)], fill=(32, 178, 206), width=2)

    f_title = load_font(FONT_SANS_BOLD, 24)
    f_badge = load_font(FONT_MONO_BOLD, 16)
    f_metric = load_font(FONT_MONO_BOLD, 22)
    f_sub = load_font(FONT_MONO_BOLD, 15)

    d.text((22, 19), "CRS518-16XS-2XQ", font=f_title, fill=(230, 244, 252))
    # Live green ONLINE pill on top right
    d.rounded_rectangle([W - 134, 18, W - 20, 46], radius=6, fill=(14, 62, 36), outline=(44, 214, 110), width=2)
    d.ellipse([W - 122, 27, W - 112, 37], fill=(56, 240, 124))
    d.text((W - 104, 23), "L3HW ON", font=f_badge, fill=(178, 250, 202))

    # Main switching capacity telemetry readout
    d.text((22, 70), "1.2 Tbps L3HW  •  600 Mpps", font=f_metric, fill=(84, 224, 246))
    d.text((22, 102), "ASIC 98DX8525  |  2x100G + 16x25G", font=f_sub, fill=(166, 188, 208))

    # Bottom status pills: PSU1/2 OK • FAN 4/4 • 36°C
    pills = [
        (22, 134, 174, 172, (14, 54, 34), (42, 206, 108), "PSU1/2 OK", (174, 248, 198)),
        (188, 134, 326, 172, (14, 42, 62), (46, 172, 218), "FAN 4/4", (176, 232, 250)),
        (340, 134, 490, 172, (24, 34, 50), (96, 138, 186), "TEMP 36°C", (210, 228, 246)),
    ]
    for x0, y0, x1, y1, bg, border, label, fg in pills:
        d.rounded_rectangle([x0, y0, x1, y1], radius=6, fill=bg, outline=border, width=2)
        draw_centered_text(d, (x0 + x1) / 2.0, (y0 + y1) / 2.0, label, f_badge, fg)

    out_path = OUT_DIR / "tex_telemetry_default.png"
    img.save(out_path, optimize=True)
    return out_path


def main():
    spec = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    outputs = []
    outputs.append(gen_front_faceplate(spec))
    outputs.append(gen_top_cover(spec))
    outputs.extend(gen_ports_interior_atlas(spec))
    outputs.extend(gen_pcb_mainboard(spec))
    outputs.append(gen_chips_labels(spec))
    outputs.append(gen_telemetry_default(spec))

    report = []
    for p in outputs:
        with Image.open(p) as im:
            w, h = im.size
            assert w <= 2048 and h <= 2048, f"{p.name} exceeds 2048px: {w}x{h}"
            size_kb = round(p.stat().st_size / 1024.0, 1)
            report.append({"file": str(p), "width": w, "height": h, "mode": im.mode, "size_kb": size_kb})

    print(json.dumps({"status": "ok", "count": len(report), "textures": report}, indent=2))


if __name__ == "__main__":
    main()
