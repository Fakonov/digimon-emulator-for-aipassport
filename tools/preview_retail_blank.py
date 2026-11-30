# -*- coding: utf-8 -*-
"""Render a RETAIL (style C) main-screen screenshot with no game content.

Reads the same baked headers the firmware uses, so the output is a faithful
320x240 reconstruction rather than an artist's impression:

  main/dg_brick.h             128x128 A8 stone-wall tile (tiled, recoloured)
  main/dg_backdrop.h          192x183 I8 backdrop + 256-entry RGB565 palette
  main/core/digimon_icons.h   8 slots x 2 states, 56x28 RGB565, keyed on 0x950D

Geometry comes from main/digimon_app.c (build_ui / render_lcd / render_icons):
  screen 320x240, global corner mask r=30
  glass  192x183 at (64,22), pitch 6, mat_y 43
  rim    (58,16) 204x195 r8, well (61,19) 198x189 r4
  slots  48x28, 4 per band, sprite 56x28 nearest-scaled by blit_slot()

Usage:
  python tools/preview_retail_blank.py
  -> docs/ui-retail-blank.png           (pure screenshot)
  -> docs/ui-retail-blank-annotated.png (2x + callouts)

No anti-aliasing anywhere on purpose: LVGL's software rounded rects and the
firmware's per-cell stamping are hard-edged too.
"""
import os
import re

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN = os.path.join(ROOT, "firmware", "digimon-passport", "main")
FONT = os.path.join(ROOT, "firmware", "digimon-passport", "managed_components",
                    "lvgl__lvgl", "scripts", "built_in_font", "Montserrat-Medium.ttf")

W, H = 320, 240
RADIUS = 30

# ---- layout (digimon_app.c) ----------------------------------------------
PITCH = 6
GLASS_W, GLASS_H = 192, 183
VIEW_X, VIEW_Y = 64, 22
MAT_Y = 43
BAND_H = 28
SLOT_W, SLOT_H = 48, 28          # 192/4 x 28 on screen
SPRITE_W, SPRITE_H = 56, 28

# ---- palette (SHELLS[DARKGREY] + GLASS_TONE[1], style C overrides) -------
BODY = 0x3C4143
HI = 0x5E6669
HUD_INK = 0xEDEDE6               # style C: body luma 0xC0 < 0x180 -> light ink
BRICK_INK = 0x808080             # DG_BRICK_INK
GLASS_KEY565 = 0x950D            # DG_GLASS_KEY565
ICON_INK565 = 0x29C5             # DG_ICON_INK565 (#2E382C)


def hex_rgb(v):
    return ((v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF)


def unpack565(v):
    r5, g6, b5 = (v >> 11) & 0x1F, (v >> 5) & 0x3F, v & 0x1F
    return ((r5 << 3) | (r5 >> 2), (g6 << 2) | (g6 >> 4), (b5 << 3) | (b5 >> 2))


def dim565(v, num, den):
    r5 = ((v >> 11) & 0x1F) * num // den
    g6 = ((v >> 5) & 0x3F) * num // den
    b5 = (v & 0x1F) * num // den
    return (r5 << 11) | (g6 << 5) | b5


def grab_block(path, marker, digits=None):
    """Read one C array. Values may be hex (palette / sprites) or decimal
    (the I8 backdrop indices are written as plain ints), so both are accepted."""
    txt = open(path, encoding="utf-8", errors="replace").read()
    start = txt.index(marker)
    brace = txt.index("{", start)
    end = txt.index("};", brace)
    body = txt[brace + 1:end]
    out = []
    for hexv, decv in re.findall(r"0x([0-9A-Fa-f]+)|(\d+)", body):
        out.append(int(hexv, 16) if hexv else int(decv, 10))
    return out


def main():
    backdrop = grab_block(os.path.join(MAIN, "dg_backdrop.h"),
                          "static const uint8_t dg_backdrop[")
    pal = grab_block(os.path.join(MAIN, "dg_backdrop.h"),
                     "static const uint16_t dg_backdrop_pal[")
    brick = grab_block(os.path.join(MAIN, "dg_brick.h"),
                       "static const uint8_t dg_brick_px[")
    assert len(backdrop) == GLASS_W * GLASS_H, len(backdrop)
    assert len(pal) == 256, len(pal)
    assert len(brick) == 128 * 128, len(brick)

    icons = {}
    txt = open(os.path.join(MAIN, "core", "digimon_icons.h"),
               encoding="utf-8", errors="replace").read()
    for name, kind in re.findall(r"static const uint16_t dg_slot_([a-z]+)_(off|on)\[", txt):
        vals = grab_block(os.path.join(MAIN, "core", "digimon_icons.h"),
                          "static const uint16_t dg_slot_%s_%s[" % (name, kind))
        assert len(vals) == SPRITE_W * SPRITE_H, (name, kind, len(vals))
        icons[(name, kind)] = vals

    img = Image.new("RGB", (W, H), hex_rgb(BODY))
    px = img.load()

    # 1. stone wall: A8 tile, tiled from (0,0), recoloured to mid grey
    for y in range(H):
        for x in range(W):
            a = brick[(y % 128) * 128 + (x % 128)]
            if a == 0:
                continue
            r, g, b = px[x, y]
            ir, ig, ib = hex_rgb(BRICK_INK)
            px[x, y] = ((r * (255 - a) + ir * a) // 255,
                        (g * (255 - a) + ig * a) // 255,
                        (b * (255 - a) + ib * a) // 255)

    d = ImageDraw.Draw(img)

    # 2. bezel: style C paints the rim in the body colour with a 1 px highlight
    d.rounded_rectangle([VIEW_X - 6, VIEW_Y - 6,
                         VIEW_X - 6 + GLASS_W + 12 - 1,
                         VIEW_Y - 6 + GLASS_H + 12 - 1],
                        radius=8, fill=hex_rgb(BODY), outline=hex_rgb(HI), width=1)
    # well: same colour as the body under style C (kept for parity with build_ui)
    d.rounded_rectangle([VIEW_X - 3, VIEW_Y - 3,
                         VIEW_X - 3 + GLASS_W + 6 - 1,
                         VIEW_Y - 3 + GLASS_H + 6 - 1],
                        radius=4, fill=hex_rgb(BODY))

    # 3. glass: backdrop -> closing line -> one cell per dot, none lit
    canvas = [[unpack565(pal[backdrop[y * GLASS_W + x]]) for x in range(GLASS_W)]
              for y in range(GLASS_H)]
    for x in range(GLASS_W):
        canvas[MAT_Y - 1][x] = unpack565(dim565(pal[backdrop[(MAT_Y - 1) * GLASS_W + x]], 15, 16))
    for r in range(16):
        for c in range(32):
            for dy in range(PITCH):
                for dx in range(PITCH):
                    yy = MAT_Y + r * PITCH + dy
                    xx = c * PITCH + dx
                    if dy == PITCH - 1 or dx == PITCH - 1:
                        canvas[yy][xx] = unpack565(dim565(pal[backdrop[yy * GLASS_W + xx]], 15, 16))

    # 4. the eight function segments, all unlit (no game content)
    order = ["stat", "virus", "medic", "battle", "poop", "light", "patch", "call"]
    for i, name in enumerate(order):
        col, row = i & 3, i >> 2
        sx = col * SLOT_W
        sy = 0 if row == 0 else GLASS_H - BAND_H
        sprite = icons[(name, "off")]
        for r in range(SLOT_H):
            for c in range(SLOT_W):
                sv = sprite[r * SPRITE_W + (c * SPRITE_W) // SLOT_W]
                yy, xx = sy + r, sx + c
                if sv == GLASS_KEY565:
                    # blit_slot() under style C writes the backdrop back
                    canvas[yy][xx] = unpack565(pal[backdrop[yy * GLASS_W + xx]])
                else:
                    canvas[yy][xx] = unpack565(ICON_INK565)

    for y in range(GLASS_H):
        for x in range(GLASS_W):
            px[VIEW_X + x, VIEW_Y + y] = canvas[y][x]

    # 5. HUD: play time bottom-left, ROM tag + battery bottom-right
    font = ImageFont.truetype(FONT, 14)
    ink = hex_rgb(HUD_INK)
    d.text((16, H - 4), "0:00", font=font, fill=ink, anchor="ls")
    d.text((W - 16, H - 4), "82%", font=font, fill=ink, anchor="rs")
    pct_left = d.textbbox((W - 16, H - 4), "82%", font=font, anchor="rs")[0]
    d.text((pct_left - 6, H - 4), "V1", font=font, fill=ink, anchor="rs")

    # 6. global 30 px corner mask: outside the visible span is black
    for y in range(H):
        if y < RADIUS or y >= H - RADIUS:
            edge = RADIUS - y if y < RADIUS else y - (H - 1 - RADIUS)
            inset = 0
            while (inset + 1) ** 2 + edge ** 2 <= RADIUS ** 2:
                inset += 1
            x1, x2 = RADIUS - inset, W - RADIUS + inset - 1
        else:
            x1, x2 = 0, W - 1
        for x in list(range(0, x1)) + list(range(x2 + 1, W)):
            px[x, y] = (0, 0, 0)

    out = os.path.join(ROOT, "docs", "ui-retail-blank.png")
    img.save(out)
    print("wrote", out, os.path.getsize(out), "bytes")

    # ---- annotated sheet: 2x, rulers outside the frame, no text on the art --
    scale = 2
    big = img.resize((W * scale, H * scale), Image.NEAREST)
    L, T, R, B = 250, 128, 270, 132
    sheet_w, sheet_h = L + W * scale + R, T + H * scale + B
    sheet = Image.new("RGB", (sheet_w, sheet_h), (250, 250, 247))
    sheet.paste(big, (L, T))
    sd = ImageDraw.Draw(sheet)
    label = ImageFont.truetype(FONT, 14)
    body_f = ImageFont.truetype(FONT, 12)
    tiny = ImageFont.truetype(FONT, 10)
    ink = (32, 32, 32)
    red = (200, 30, 30)
    blue = (30, 100, 190)

    def P(x, y):
        return (L + x * scale, T + y * scale)

    # rulers (screen coords, every 32 px)
    for x in range(0, W + 1, 32):
        sx, sy = P(x, 0)[0], T - 1
        sd.line([sx, sy, sx, sy - (10 if x % 64 == 0 else 5)], fill=(140, 140, 140))
        if x % 64 == 0:
            sd.text((sx, sy - 12), str(x), font=tiny, fill=(90, 90, 90), anchor="ms")
    for y in range(0, H + 1, 30):
        sx, sy = L - 1, P(0, y)[1]
        sd.line([sx, sy, sx - (10 if y % 60 == 0 else 5), sy], fill=(140, 140, 140))
        if y % 60 == 0:
            sd.text((sx - 12, sy), str(y), font=tiny, fill=(90, 90, 90), anchor="rm")

    # frame outlines: glass (red) and rim (blue)
    g0, g1 = P(VIEW_X, VIEW_Y), P(VIEW_X + GLASS_W - 1, VIEW_Y + GLASS_H - 1)
    r0, r1 = P(VIEW_X - 6, VIEW_Y - 6), P(VIEW_X + GLASS_W + 5, VIEW_Y + GLASS_H + 5)
    sd.rectangle([g0, g1], outline=red, width=1)
    sd.rectangle([r0, r1], outline=blue, width=1)

    def callout(x, y, text, tx, ty, anchor, color=ink, dot=red):
        ax, ay = P(x, y)
        sd.ellipse([ax - 2, ay - 2, ax + 2, ay + 2], fill=dot)
        w = sd.textlength(text, font=body_f)
        join = (tx + 2, ty + 7) if anchor == "ls" else (tx - w - 2, ty + 7)
        sd.line([(ax, ay), join], fill=color, width=1)
        sd.text((tx, ty), text, font=body_f, fill=color, anchor=anchor)

    callout(0, 10, "corner mask r=30", 8, T + 130, "ls")
    callout(16, H - 4, "HUD 0:00  +16/-4  (14 px)", 8, T + 400, "ls")
    callout(W - 16, H - 4, "HUD 82%  -16/-4", sheet_w - 8, T + 400, "rs")
    callout(160, VIEW_Y + GLASS_H - 1, "glass bottom y=205, panel 239", 150, sheet_h - 76, "ls")

    # legend in the right margin: red = glass, blue = rim (no long leaders)
    lx = L + W * scale + 14
    sd.rectangle([lx, 26, lx + 7, 33], outline=red, width=1)
    sd.text((lx + 13, 30), "glass 192x183 at (64,22)", font=body_f, fill=ink, anchor="lm")
    sd.rectangle([lx, 44, lx + 7, 51], outline=blue, width=1)
    sd.text((lx + 13, 48), "rim 204x195 at (58,16), r8", font=body_f, fill=blue, anchor="lm")

    # spec column in the right-hand margin
    rows = [
        "screen 320x240, ROTATED_90",
        "mask r=30, outside -> black",
        "glass 192x183 @ (64,22), pitch 6",
        "matrix 32x16 -> 192x96, mat_y 43",
        "bands 28, 4 slots x 48 px/sprites 56x28",
        "rim (58,16) 204x195 r8, 1 px #5E6669",
        "well (61,19) 198x189 r4 = body",
        "shell #3C4143, brick A8 #808080",
        "glass = I8 backdrop + 6 % mesh",
        "HUD montserrat_14 #EDEDE6",
        "no lit dots: the ROM is not running",
    ]
    ty = 80
    for row in rows:
        sd.text((lx, ty), row, font=tiny, fill=(80, 80, 80), anchor="la")
        ty += 16

    sd.text((8, sheet_h - 46), "RETAIL (style C) with no game content:",
            font=label, fill=ink)
    sd.text((8, sheet_h - 28), "the ROM is not running, so every dot is unlit.",
            font=body_f, fill=(80, 80, 80))

    out2 = os.path.join(ROOT, "docs", "ui-retail-blank-annotated.png")
    sheet.save(out2)
    print("wrote", out2, os.path.getsize(out2), "bytes")


if __name__ == "__main__":
    main()
