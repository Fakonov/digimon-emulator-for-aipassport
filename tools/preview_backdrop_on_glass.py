# -*- coding: utf-8 -*-
"""Composite a candidate backdrop under the real glass, pixel-accurately.

The firmware paints the RETAIL glass in a fixed order (dg_glass_paint.h):

    fill 192x183 from the backdrop  ->  top closing line at mat_y-1  ->
    one cell per dot (lit: ink + grid gaps, unlit: backdrop + shaded grid)

so a candidate backdrop can be previewed without flashing: take a real retail
screenshot, read which of the 512 cells were lit, and repaint the glass with the
new backdrop using exactly those rules.  The icon bands are handled by mask:
pixels that differ from the *old* backdrop prediction are sprite (ink or plate)
and get copied through; everything else is glass and takes the new picture.

    python tools/preview_backdrop_on_glass.py --hdr _tmp/bd_sprite_177.h
    python tools/preview_backdrop_on_glass.py --hdr _tmp/x.h --shot shot.png --out p.png

Geometry comes from the firmware: glass at (64,22) on a 320x240 panel, pitch 6,
mat_y 43, bands 0..27 and 155..182, 32x16 cells.
"""
import argparse
import io
import os
import re

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SHOT = os.path.join(ROOT, 'docs', 'ui-retail-check', 'retail_main.png')
OLD_HDR = os.path.join(ROOT, 'firmware', 'digimon-passport', 'main', 'dg_backdrop.h')

SCREEN_W, SCREEN_H = 320, 240
GX, GY = 64, 22                 # s_view_x / s_view_y
GW, GH = 192, 183
PITCH = 6
MAT_Y = 43                      # DG_BAND_H 28 + DG_GAP_TOP 15
COLS, ROWS = 32, 16
BAND_T = 28                     # top icon band 0..27
BAND_B = 155                    # bottom band starts here

LIT565 = 0x29C5                 # GLASS_TONE[1][2]
GAP565 = 0xA56F                 # GLASS_TONE[1][1]
BASE565 = 0x950D                # GLASS_TONE[1][0]


def load_hdr(path):
    t = io.open(path, encoding='utf-8').read()
    mp = re.search(r'dg_backdrop_pal\[\d+\]\s*=\s*\{(.*?)\};', t, re.S)
    mi = re.search(r'dg_backdrop\[\d+\]\s*=\s*\{(.*?)\};', t, re.S)
    pal = [int(x, 16) for x in re.findall(r'0x([0-9A-Fa-f]{4})', mp.group(1))]
    idx = [int(x) for x in re.findall(r'\b(\d+)\b', mi.group(1))]
    assert len(idx) == GW * GH, (path, len(idx))
    return pal, idx


def to_rgb(v):
    """RGB565 -> RGB888 the way the simulator's ST7789 model does it
    (round(c * 255 / max), see public/wasm/st7789.js).

    Matching the emulator matters: any other expansion (bit replication, floor
    division) shifts channels by 1 and buries the real differences in noise when
    a preview is diffed against a screenshot.
    """
    r = (v >> 11) & 0x1F
    g = (v >> 5) & 0x3F
    b = v & 0x1F
    return ((r * 255 + 15) // 31, (g * 255 + 31) // 63, (b * 255 + 15) // 31)


def to565(rgb):
    r, g, b = rgb
    return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)


def dim565(v, num, den):
    r = ((v >> 11) & 0x1F) * num // den
    g = ((v >> 5) & 0x3F) * num // den
    b = (v & 0x1F) * num // den
    return (r << 11) | (g << 5) | b


def decode(pal, idx):
    """Header -> list of RGB565 words, row-major."""
    return [pal[i] for i in idx]


def predict_old(words):
    """What the glass looked like with no dots at all (fill + closing line)."""
    out = list(words)
    for x in range(GW):
        i = (MAT_Y - 1) * GW + x
        out[i] = dim565(out[i], 15, 16)
    return out


def lit_cells(shot):
    """Which cells were lit in the screenshot (centre pixel is the dot body)."""
    px = shot.load()
    lit = [[False] * COLS for _ in range(ROWS)]
    for r in range(ROWS):
        for c in range(COLS):
            x = GX + c * PITCH + PITCH // 2
            y = GY + MAT_Y + r * PITCH + PITCH // 2
            lit[r][c] = to565(px[x, y]) == LIT565 or sum(px[x, y]) < 200
    return lit


def paint(words, lit):
    """Repaint the glass with `words` as the backdrop and `lit` as the dot map."""
    buf = [to_rgb(w) for w in words]
    for x in range(GW):
        i = (MAT_Y - 1) * GW + x
        buf[i] = to_rgb(dim565(words[i], 15, 16))
    for r in range(ROWS):
        for c in range(COLS):
            for dy in range(PITCH):
                y = MAT_Y + r * PITCH + dy
                row = y * GW
                for dx in range(PITCH):
                    i = row + c * PITCH + dx
                    edge = (dy == PITCH - 1) or (dx == PITCH - 1)
                    if lit[r][c]:
                        buf[i] = to_rgb(GAP565 if edge else dim565(LIT565, 15, 16))
                    elif edge:
                        buf[i] = to_rgb(dim565(words[i], 15, 16))
    return buf


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--hdr', required=True, help='candidate backdrop header')
    ap.add_argument('--shot', default=DEFAULT_SHOT)
    ap.add_argument('--old-hdr', default=None,
                    help='header the screenshot was actually taken with (default: the tree header, '
                         'which is only right when --shot came from the current build)')
    ap.add_argument('--out', default=None)
    a = ap.parse_args()

    shot = Image.open(a.shot).convert('RGB')
    assert shot.size == (SCREEN_W, SCREEN_H), shot.size

    old_pal, old_idx = load_hdr(a.old_hdr or OLD_HDR)
    new_pal, new_idx = load_hdr(a.hdr)
    old_words = decode(old_pal, old_idx)
    new_words = decode(new_pal, new_idx)
    old_pred = predict_old(old_words)

    lit = lit_cells(shot)
    new_glass = paint(new_words, lit)

    # --- icon bands: pixels that differ from the old prediction are sprite ---
    body = [row[:] for row in new_glass]
    sp = shot.load()
    kept = 0
    for y in range(GH):
        if BAND_T <= y < BAND_B:
            continue
        for x in range(GW):
            sx, sy = GX + x, GY + y
            if to565(sp[sx, sy]) != old_pred[y * GW + x]:
                body[y * GW + x] = sp[sx, sy]
                kept += 1

    # --- paste the glass back into the screenshot ---
    out = shot.copy()
    op = out.load()
    for y in range(GH):
        for x in range(GW):
            op[GX + x, GY + y] = body[y * GW + x]

    dst = a.out or os.path.splitext(a.hdr)[0].replace('bd_', 'glass_') + '.png'
    out.save(dst)
    lit_n = sum(sum(1 for v in row if v) for row in lit)
    print('cells lit   : %d / %d' % (lit_n, ROWS * COLS))
    print('sprite px   : %d (copied from the shot)' % kept)
    print('wrote       : %s' % dst)


if __name__ == '__main__':
    main()
