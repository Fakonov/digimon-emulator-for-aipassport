# -*- coding: utf-8 -*-
"""Regenerate dg_backdrop.h (RETAIL glass backdrop) as I8 + 256-entry palette.

Why this exists: tools/gen_backdrop.py is the pre-R2 version and still writes the
old RGB565 array (70,272 B).  The header in the tree is I8 now (35,136 B indices
+ 512 B palette), so running the old script silently reverts the format and the
firmware then reads RGB565 words as palette indices -> garbage on the glass.

Pipeline (same one that produced the checked-in image):
    source PNG -> fit to 192x183 -> flatten alpha -> blend film
               -> RGB565 quantise -> <=256 distinct values -> I8 header

--fit decides how a non-192x183 source lands on the glass:

    cover     (default) scale up until it covers 192x183, centre-crop the rest.
              Keeps the aspect ratio; for a 96x96 source that is a clean 2x
              upscale to 192x192 with 9 rows cropped -- no squeeze.
    stretch   resize straight to 192x183 (a 96x96 source gets x2.0 / y1.906,
              i.e. a 5 % vertical squeeze -- invisible on scenery, wrong on
              circles).
    tile      integer-multiple repeat (96x96 -> 2x2 = 192x192, bottom 9 rows
              cropped).  Only sane for seamless patterns; a picture shows its
              seams at 96 px.

--bg flattens the alpha channel (the reference sprites are RGBA).  Default is
the glass tone #93A06B so a transparent margin reads as glass, not black.

Usage:
    python tools/gen_backdrop_i8.py                                    # dry run
    python tools/gen_backdrop_i8.py --src IMG --fit cover --preview p.png
    python tools/gen_backdrop_i8.py --src IMG --fit tile --resample nearest
    python tools/gen_backdrop_i8.py --src IMG --apply                  # overwrite

Hard constraints enforced here:
  * 192 x 183 exactly -- dgp_fill() indexes the array as w*h, and dgp_cell()
    reads backdrop[y*w + c*pitch]; a different size reads out of bounds.
  * <=256 colours.  A photo has far more; anything above the palette is
    median-cut quantised (no dither, so the dots stay crisp).
"""
import argparse
import io
import os
import sys

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SRC = (r'<home>\Desktop\dsh sth\aip-dgm\研究资料'
               r'\multivpet_assets\shells_named\background_322x321_0028.png')
MAIN_HDR = os.path.join(ROOT, 'firmware', 'digimon-passport', 'main', 'dg_backdrop.h')
TMP_HDR = os.path.join(ROOT, '_tmp', 'dg_backdrop.h')
GW, GH = 192, 183
GLASS_RGB = (0x93, 0xA0, 0x6B)      # GLASS_TONE[1][0], alpha flatten default

RESAMPLE = {
    'nearest': Image.NEAREST,
    'box': Image.BOX,
    'bilinear': Image.BILINEAR,
    'bicubic': Image.BICUBIC,
    'lanczos': Image.LANCZOS,
}


def parse_hex(s, what):
    s = s.lstrip('#')
    if len(s) != 6:
        sys.exit('%s needs RRGGBB, got %r' % (what, s))
    return tuple(int(s[i:i + 2], 16) for i in (0, 2, 4))


def parse_film(s):
    """'RRGGBB/0.30' -> ((r,g,b), 0.30)"""
    color, _, alpha = s.partition('/')
    rgb = parse_hex(color, '--film')
    return rgb, float(alpha) if alpha else 0.30


def flatten(im, bg):
    """RGBA/palette -> RGB.

    bg is None by default: the alpha channel is simply dropped, exactly like the
    old pipeline did (the checked-in source is binary-alpha, and its transparent
    areas still carry the scenery in RGB, so dropping alpha keeps the picture
    whole).  Pass a colour when the transparent areas hold garbage and you want
    them filled -- a 96x96 sprite sheet usually needs that.
    """
    if bg is None:
        return im.convert('RGB')
    if im.mode in ('RGBA', 'LA', 'P'):
        im = im.convert('RGBA')
        base = Image.new('RGB', im.size, bg)
        base.paste(im, (0, 0), im)
        return base
    return im.convert('RGB')


def fit(im, mode, resample):
    """Land an arbitrary source on the 192x183 glass."""
    w, h = im.size
    if (w, h) == (GW, GH):
        return im
    if mode == 'stretch':
        return im.resize((GW, GH), resample)
    if mode == 'cover':
        scale = max(GW / w, GH / h)
        nw, nh = max(GW, round(w * scale)), max(GH, round(h * scale))
        im = im.resize((nw, nh), resample)
        left = (nw - GW) // 2
        top = (nh - GH) // 2
        return im.crop((left, top, left + GW, top + GH))
    if mode == 'tile':
        kx = max(1, -(-GW // w))          # ceil
        ky = max(1, -(-GH // h))
        tile = im.resize((w, h), resample) if (w, h) != im.size else im
        canvas = Image.new('RGB', (w * kx, h * ky))
        for y in range(ky):
            for x in range(kx):
                canvas.paste(tile, (x * w, y * h))
        return canvas.crop((0, 0, GW, GH))
    sys.exit('unknown --fit %r' % mode)


def to565(im):
    out = []
    for r, g, b in im.getdata():
        out.append(((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3))
    return out


def quantise(words, limit=256):
    """Exact dedupe when the source already fits the palette."""
    uniq = {}
    for w in words:
        uniq[w] = uniq.get(w, 0) + 1
    if len(uniq) <= limit:
        order = sorted(uniq, key=lambda v: -uniq[v])
        pos = {v: i for i, v in enumerate(order)}
        return [pos[w] for w in words], order, True
    return None, None, False


def rgb565_to_rgb(v):
    """565 -> 888 with the simulator's rounding (round(c*255/max)), so a
    generated preview diffs pixel-exactly against a dg_sim screenshot."""
    r = (v >> 11) & 0x1F
    g = (v >> 5) & 0x3F
    b = v & 0x1F
    return ((r * 255 + 15) // 31, (g * 255 + 31) // 63, (b * 255 + 15) // 31)


def quantise_mediancut(im, limit=256):
    """Photo path: PIL median cut, dither off, then back to RGB565."""
    q = im.quantize(colors=limit, method=Image.MEDIANCUT, dither=Image.Dither.NONE).convert('RGB')
    words = to565(q)
    uniq = {}
    for w in words:
        uniq[w] = uniq.get(w, 0) + 1
    assert len(uniq) <= limit, len(uniq)
    order = sorted(uniq, key=lambda v: -uniq[v])
    pos = {v: i for i, v in enumerate(order)}
    return [pos[w] for w in words], order, False


def arr(name, ctype, data, per_line):
    out = ['static const %s %s[%d] = {' % (ctype, name, len(data))]
    for i in range(0, len(data), per_line):
        out.append('    ' + ', '.join(data[i:i + per_line]) + ',')
    out.append('};')
    return '\n'.join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', default=DEFAULT_SRC)
    ap.add_argument('--fit', default='stretch', choices=['cover', 'stretch', 'tile'])
    ap.add_argument('--resample', default='lanczos', choices=sorted(RESAMPLE))
    ap.add_argument('--bg', default='none',
                    help="flatten alpha over RRGGBB, or 'none' to drop alpha (default, matches the shipped image)")
    ap.add_argument('--film', default='96B08A/0.30', help='RRGGBB/ALPHA, 0 to disable')
    ap.add_argument('--out', default=TMP_HDR)
    ap.add_argument('--preview', default=os.path.join(ROOT, '_tmp', 'backdrop_preview.png'))
    ap.add_argument('--apply', action='store_true', help='overwrite main/dg_backdrop.h')
    a = ap.parse_args()

    if not os.path.exists(a.src):
        sys.exit('source image missing: %s' % a.src)

    film_rgb, film_a = parse_film(a.film)
    bg = None if a.bg.lower() == 'none' else parse_hex(a.bg, '--bg')

    src = Image.open(a.src)
    src_desc = '%s (%dx%d %s)' % (os.path.basename(a.src), src.size[0], src.size[1], src.mode)
    im = flatten(src, bg)
    im = fit(im, a.fit, RESAMPLE[a.resample])
    if film_a > 0:
        im = Image.blend(im, Image.new('RGB', (GW, GH), film_rgb), film_a)

    words = to565(im)
    idx, pal, exact = quantise(words)
    if idx is None:
        idx, pal, exact = quantise_mediancut(im)
    pal = list(pal[:256]) + [0] * (256 - len(pal[:256]))

    out_im = Image.new('RGB', (GW, GH))
    out_im.putdata([rgb565_to_rgb(pal[i]) for i in idx])
    if a.preview:
        out_im.save(a.preview)
        out_im.resize((GW * 3, GH * 3), Image.NEAREST).save(
            os.path.splitext(a.preview)[0] + '_3x.png')

    used = len(set(idx))
    lum = sum((0.299 * r + 0.587 * g + 0.114 * b) for r, g, b in out_im.getdata()) / (GW * GH)

    body = []
    body.append('/* dg_backdrop.h -- full-resolution %dx%d backdrop for style C, I8.' % (GW, GH))
    body.append(' *')
    body.append(' * Generated by tools/gen_backdrop_i8.py from')
    body.append(' * %s' % src_desc)
    body.append(' * fit %s / %s%s' % (a.fit, a.resample,
                                       '' if bg is None else ' / alpha over #%02X%02X%02X' % bg))
    body.append(' * film %.0f %% (#%02X%02X%02X).' % (film_a * 100, film_rgb[0], film_rgb[1], film_rgb[2]))
    body.append(' *')
    body.append(' * %d distinct RGB565 colours (%s).  %d B indices + 512 B palette' %
                (used, 'exact, no quantisation' if exact else 'median-cut', GW * GH))
    body.append(' * live in flash and are decoded into the glass canvas on a full repaint.')
    body.append(' */')
    body.append('#ifndef DG_BACKDROP_H_INCLUDED')
    body.append('#define DG_BACKDROP_H_INCLUDED')
    body.append('')
    body.append('#include <stdint.h>')
    body.append('')
    body.append('#define DG_BACKDROP_W %d' % GW)
    body.append('#define DG_BACKDROP_H %d' % GH)
    body.append('#define DG_BACKDROP_N %d' % (GW * GH))
    body.append('')
    body.append('/* palette: first %d entries are used */' % used)
    body.append(arr('dg_backdrop_pal', 'uint16_t', ['0x%04X' % v for v in pal], 12))
    body.append('')
    body.append('/* indices into dg_backdrop_pal */')
    body.append(arr('dg_backdrop', 'uint8_t', ['%d' % v for v in idx], 32))
    body.append('')
    body.append('#endif /* DG_BACKDROP_H_INCLUDED */')
    body.append('')

    # the dots are painted at #2E382C (luma ~52): keep the picture bright enough
    # that the lit cells still read as ink on paper
    dst = MAIN_HDR if a.apply else a.out
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    io.open(dst, 'w', encoding='utf-8', newline='\n').write('\n'.join(body) + '\n')

    print('fit         : %s / %s' % (a.fit, a.resample))
    print('source      : %s' % src_desc)
    print('film        : #%02X%02X%02X @ %.0f%%' % (film_rgb[0], film_rgb[1], film_rgb[2], film_a * 100))
    print('colours     : %d (%s of 256)' % (used, 'exact' if exact else 'median-cut'))
    print('mean luma   : %.1f/255  (ink is ~52; below ~110 the dots stop reading)' % lum)
    print('flash cost  : %d B' % (GW * GH + 512))
    if a.preview:
        print('preview     : %s' % a.preview)
    print('not written (dry run) -- pass --apply to overwrite %s' % MAIN_HDR if not a.apply
          else 'wrote       : %s' % dst)


if __name__ == '__main__':
    main()
