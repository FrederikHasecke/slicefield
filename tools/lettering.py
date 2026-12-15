"""SliceField's lettering: capitals and digits laid down as toolpaths, for the video and sheets.

Every stroke is a centreline swept by a nozzle: perimeters follow the outline and wider strokes
get 45 degree infill, as the asset draws a flat top. Lengths are in line widths, so letters of
different sizes in one picture keep the same bead. Needs numpy and Pillow, no font:

    python3 tools/lettering.py TEXT OUT.png [--bead 12] [--stroke 4] [--filament PLA]
"""
import math
import os
import sys

import numpy as np
from PIL import Image, ImageFilter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from slicefield.nodes import DEFAULTS, FILAMENT_PRESETS  # noqa: E402

PERIMETERS = int(DEFAULTS["perimeters"])
CAP = 16.0  # centreline height of a capital for a 4-bead stroke; other strokes scale it
SS = 3  # supersampling
HOT = np.array((1.0, 0.32, 0.04))  # linear; the nozzle line of the video's reveal shot

# Centrelines: (width, paths). A point is (x, y) or (x, y, corner radius); "o" closes the path.
R = 3.6
GLYPHS = {
    "A": (10, [[(0, 0), (0, 16), (10, 16), (10, 0)], [(0, 6.5), (10, 6.5)]]),
    "B": (10, ["o", [(0, 0, .5), (0, 8.5, .5), (10, 8.5), (10, 0)], [(0, 8.5), (0, 16, .5), (10, 16), (10, 8.5)]]),
    "C": (10, [[(10, 11.5), (10, 16), (0, 16), (0, 0), (10, 0), (10, 4.5)]]),
    "D": (10, ["o", [(0, 0, .5), (0, 16, .5), (10, 16, 5), (10, 0, 5)]]),
    "E": (9, [[(9, 16), (0, 16, .5), (0, 0, .5), (9, 0)], [(0, 8), (7.5, 8)]]),
    "F": (9, [[(9, 16), (0, 16, .5), (0, 0)], [(0, 7.5), (7.5, 7.5)]]),
    "G": (10, [[(10, 12), (10, 16), (0, 16), (0, 0), (10, 0), (10, 7, .5), (6, 7)]]),
    "H": (10, [[(0, 0), (0, 16)], [(10, 0), (10, 16)], [(0, 8), (10, 8)]]),
    "I": (0, [[(0, 0), (0, 16)]]),
    "J": (8, [[(8, 16), (8, 0), (0, 0), (0, 4)]]),
    "K": (10, [[(0, 0), (0, 16)], [(0, 7), (2, 7), (10, 16)], [(3.8, 9), (10, 0)]]),
    "L": (8.5, [[(0, 16), (0, 0, .5), (8.5, 0)]]),
    "M": (13, [[(0, 0), (0, 16, .2), (6.5, 6, .2), (13, 16, .2), (13, 0)]]),
    "N": (10, [[(0, 0), (0, 16, .2), (10, 0, .2), (10, 16)]]),
    "O": (10, ["o", [(0, 0), (0, 16), (10, 16), (10, 0)]]),
    "P": (10, [[(0, 0), (0, 16, .5), (10, 16), (10, 6.5), (0, 6.5)]]),
    "Q": (10, ["o", [(0, 0), (0, 16), (10, 16), (10, 0)], [(6, 4), (10.5, -.5)]]),
    "R": (10, [[(0, 0), (0, 16, .5), (10, 16), (10, 7), (0, 7)], [(5, 7), (10, 0)]]),
    "S": (10, [[(10, 12), (10, 16), (0, 16), (0, 8), (10, 8), (10, 0), (0, 0), (0, 4)]]),
    "T": (10, [[(0, 16), (10, 16)], [(5, 16), (5, 0)]]),
    "U": (10, [[(0, 16), (0, 0), (10, 0), (10, 16)]]),
    "V": (11, [[(0, 16), (5.5, 0, .2), (11, 16)]]),
    "W": (16, [[(0, 16), (4, 0, .2), (8, 12, .2), (12, 0, .2), (16, 16)]]),
    "X": (10, [[(0, 0), (10, 16)], [(0, 16), (10, 0)]]),
    "Y": (11, [[(0, 16), (5.5, 7.5, .2), (11, 16)], [(5.5, 7.5), (5.5, 0)]]),
    "Z": (10, [[(0, 16), (10, 16, .2), (0, 0, .2), (10, 0)]]),
    "0": (9, ["o", [(0, 0), (0, 16), (9, 16), (9, 0)]]),
    "1": (4, [[(0, 12.5), (4, 16, .2), (4, 0)]]),
    "2": (9, [[(0, 12), (0, 16), (9, 16), (9, 9), (0, 0, .2), (9, 0)]]),
    "3": (9, [[(0, 12.5), (0, 16), (9, 16), (9, 0), (0, 0), (0, 3.5)], [(3, 8.5), (9, 8.5)]]),
    "4": (10, [[(7.5, 0), (7.5, 16, .2), (0, 4.5, .2), (11, 4.5)]]),
    "5": (9, [[(9, 16), (0, 16, .5), (0, 9, .5), (9, 9), (9, 0), (0, 0), (0, 3)]]),
    "6": (9, [[(9, 13), (9, 16), (0, 16), (0, 0), (9, 0), (9, 8.5), (0, 8.5)]]),
    "7": (9, [[(0, 16), (9, 16, .2), (3, 0)]]),
    "8": (10, ["o", [(0, 0), (0, 8.5), (10, 8.5), (10, 0)], [(0, 8.5), (0, 16), (10, 16), (10, 8.5)]]),
    "9": (9, [[(9, 7.5), (0, 7.5), (0, 16), (9, 16), (9, 0), (0, 0), (0, 3)]]),
    ".": (0, [[(0, 0), (0, .01)]]),
    "-": (6, [[(0, 7.5), (6, 7.5)]]),
}


def _round(pts, closed):
    """The path as short segments, its corners rounded."""
    P = [(np.array(p[:2], float), p[2] if len(p) > 2 else R) for p in pts]
    n, out = len(P), []
    for i, (p, r) in enumerate(P):
        if not closed and i in (0, n - 1):
            out.append(p)
            continue
        a, b = P[i - 1][0] - p, P[(i + 1) % n][0] - p
        la, lb = np.linalg.norm(a), np.linalg.norm(b)
        a, b = a / la, b / lb
        half = math.acos(np.clip(a @ b, -1, 1)) / 2
        cut = min(r / math.tan(half), la * .5, lb * .5)
        p0, p1 = p + a * cut, p + b * cut
        c = p + (a + b) / np.linalg.norm(a + b) * cut / math.cos(half)
        a0 = math.atan2(*(p0 - c)[::-1])
        sweep = (math.atan2(*(p1 - c)[::-1]) - a0 + math.pi) % (2 * math.pi) - math.pi
        rad = cut * math.tan(half)
        out += [c + rad * np.array((math.cos(a0 + sweep * k / 12), math.sin(a0 + sweep * k / 12))) for k in range(13)]
    return out + out[:1] if closed else out


def _lay_out(text, stroke, gap):
    """Segments (x0, y0, x1, y1, start length) of the text in line widths, its width and path length."""
    k = stroke / 4
    x, travel, segs = stroke / 2, 0.0, []
    for ch in text:
        if ch == " ":
            x += 7 * k
            continue
        w, paths = GLYPHS[ch]
        closed = False
        for path in paths:
            if path == "o":
                closed = True
                continue
            pts = _round(path, closed)
            closed = False
            for a, b in zip(pts, pts[1:]):
                segs.append((x + a[0] * k, a[1] * k, x + b[0] * k, b[1] * k, travel))
                travel += np.linalg.norm(b - a) * k
        x += w * k + stroke + gap * k
    return np.array(segs), x - stroke / 2 - gap * k, travel


def filament(name="PLA", color=None):
    """Linear colour and gloss of a filament, dark ones lifted so letters read on a dark picture."""
    v = FILAMENT_PRESETS[name]
    c = np.array((color or v["color"])[:3], float)
    lum = c @ (0.2126, 0.7152, 0.0722)
    if lum < 0.085:
        c = c + (0.085 - lum)
    return c, 1.0 - v["roughness"]


def srgb(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055)


class Print:
    """A line of text as a print: draw(t) is the RGBA image with the part t in 0..1 laid down.
    bead: line width in pixels. stroke: line widths across a stroke."""

    def __init__(self, text, bead=4.5, stroke=4, color=None, name="PLA", gap=2.6, shadow=True):
        self.pad = int(bead * 4)
        segs, width, self.length = _lay_out(text.upper(), stroke, gap)
        cap = CAP * stroke / 4
        self.cap = int((cap + stroke) * bead)  # height of the letters in pixels
        W, H = int(width * bead) + 2 * self.pad, self.cap + 2 * self.pad
        s = bead * SS
        yy, xx = np.mgrid[0:H * SS, 0:W * SS].astype(np.float32)
        X = (xx - self.pad * SS) / s
        Y = cap + stroke / 2 - (yy - self.pad * SS) / s
        d = np.full(X.shape, 1e9, np.float32)
        at = np.zeros_like(d)
        for x0, y0, x1, y1, t0 in segs:
            m = stroke / 2 + 2
            i0, i1 = (int((v + self.pad / bead) * s) for v in (min(x0, x1) - m, max(x0, x1) + m))
            win = (slice(None), slice(max(0, i0), max(0, i1)))
            dx, dy = x1 - x0, y1 - y0
            ll = dx * dx + dy * dy
            u = np.clip(((X[win] - x0) * dx + (Y[win] - y0) * dy) / ll, 0, 1)
            e = np.hypot(X[win] - x0 - u * dx, Y[win] - y0 - u * dy)
            near = e < d[win]
            d[win] = np.where(near, e, d[win])
            at[win] = np.where(near, t0 + u * math.sqrt(ll), at[win])
        edge = stroke / 2 - d  # line widths in from the outline
        gy, gx = np.gradient(edge)
        g = np.hypot(gx, gy) + 1e-6
        nx, ny = gx / g, gy / g
        infill = edge > PERIMETERS
        q = (X + Y) / math.sqrt(2)
        pos = np.where(infill, q, edge)
        nx, ny = np.where(infill, .7071, nx), np.where(infill, -.7071, ny)
        v = 2 * (pos - np.floor(pos)) - 1  # -1..1 across the bead
        tilt = np.sign(v) * np.abs(v) ** 1.5 * 0.95
        n = np.stack((nx * tilt, ny * tilt, np.ones_like(v)), -1)
        n /= np.linalg.norm(n, axis=-1, keepdims=True)
        light = np.array((-.50, -.62, .60))
        light /= np.linalg.norm(light)
        half = light + (0, 0, 1)
        half /= np.linalg.norm(half)
        col, gloss = filament(name, color)
        diff = np.clip(n @ light, 0, 1) * 1.25 + .16
        spec = np.clip(n @ half, 0, 1) ** (12 + 70 * gloss) * (.10 + .35 * gloss)
        crease = 1 - .45 * np.abs(v) ** 8
        self.lit = ((col * diff[..., None]) + spec[..., None]) * crease[..., None]
        self.mask, self.at, self.size, self.shadow, self.full = edge > 0, at, (W, H), shadow, None

    def draw(self, t=1.0):
        if t >= 1:
            self.full = self.full or self._draw(1.0)
            return self.full
        return self._draw(t)

    def _draw(self, t):
        lit, mask = self.lit, self.mask
        if t < 1:
            behind = t * self.length - self.at
            mask = mask & (behind > 0)
            heat = np.exp(-np.clip(behind, 0, None) / 3)[..., None]
            lit = lit * (1 - heat) + HOT * 1.5 * heat
        a = mask.astype(np.float32)
        rgb = srgb(lit) * a[..., None]
        W, H = self.size
        f = lambda m: m.reshape(H, SS, W, SS, -1).mean((1, 3))  # noqa: E731
        rgb, a = f(rgb), f(a)
        rgb = np.where(a > 0, rgb / np.maximum(a, 1e-4), 0)
        im = Image.fromarray((np.concatenate((rgb, a), -1) * 255).round().astype(np.uint8), "RGBA")
        if not self.shadow:
            return im
        out = Image.new("RGBA", im.size, (0, 0, 0, 0))
        out.putalpha(im.getchannel("A").point(lambda v: int(v * .7)).filter(ImageFilter.GaussianBlur(self.pad / 4)))
        base = Image.new("RGBA", im.size, (0, 0, 0, 0))
        base.paste(out, (self.pad // 5, self.pad // 4))
        base.alpha_composite(im)
        return base


def layers(colors, total=4, bead=4.5, rows=5, t=1.0, outline=(1, .4)):
    """The step mark: a dome in print, `rows` layers per step and a filament change between steps.
    colors: (linear colour, gloss) per step from the bed up, the last one laid down to t; a thin
    line (outline: grey level, opacity) shows the part still to print. Same bead as the letters next to it."""
    n, pad = total * rows, 10
    height = n * bead
    rad = height * 1.02
    W, H = int(2 * (rad / 1.5 + bead)) + 2 * pad, int(height) + 2 * pad
    yy, xx = np.mgrid[0:H * SS, 0:W * SS].astype(np.float32) / SS
    xx, yy = xx - W / 2, H - pad - yy
    row = np.floor(yy / bead)
    v = 2 * (yy / bead - row) - 1
    wide = lambda y: rad / 1.5 * np.sqrt(np.clip(1 - (y / rad) ** 2, 0, 1)) + bead  # noqa: E731
    half = np.where((row >= 0) & (row < n), wide((row + .5) * bead), 0)
    half = half - bead / 2 * (1 - np.sqrt(np.clip(1 - v ** 2, 0, 1)))  # each layer ends in a round bead
    done = (len(colors) - 1 + t) * rows
    head = np.where(row < np.floor(done), np.inf, np.where(row == np.floor(done), (done % 1 * 2 - 1) * half, -np.inf))
    solid = (np.abs(xx) < half) & (xx < head)
    nx = np.clip(xx / np.maximum(half, 1), -1, 1) * .8
    tilt = np.sign(v) * np.abs(v) ** 1.5 * .95
    nrm = np.stack((nx, tilt, np.sqrt(np.clip(1 - nx ** 2, .05, 1))), -1)
    nrm /= np.linalg.norm(nrm, axis=-1, keepdims=True)
    light = np.array((-.50, .62, .60)) / np.linalg.norm((-.50, .62, .60))
    step = np.clip(row // rows, 0, len(colors) - 1).astype(int)
    rgb = np.array([c for c, _ in colors])[step] * (np.clip(nrm @ light, 0, 1) * 1.25 + .16)[..., None]
    rgb *= (1 - .45 * np.abs(v) ** 8)[..., None]
    if t < 1:
        heat = np.exp(-np.clip(head - xx, 0, None) / 10)[..., None] * (row == np.floor(done))[..., None]
        rgb = rgb * (1 - heat) + HOT * 1.5 * heat
    rgb = srgb(rgb)
    ghost = (done < n) & ~solid & (yy > 0) & (np.abs(np.hypot(xx * 1.5, yy) - rad - bead) < 1.6)
    rgb[ghost] = outline[0]
    al = np.where(solid, 1, np.where(ghost, outline[1], 0))
    f = lambda m: m.reshape(H, SS, W, SS, -1).mean((1, 3))  # noqa: E731
    a = f(al)
    rgb = f(rgb * al[..., None]) / np.maximum(a, 1e-4)
    return Image.fromarray((np.clip(np.concatenate((rgb, a), -1), 0, 1) * 255).round().astype(np.uint8), "RGBA")


def strip(color, width, bead=4.5, rows=3):
    """A few layers of filament side by side: the rule under a picture with a plain caption."""
    H = round(rows * bead)
    v = 2 * (((np.arange(H * SS) + .5) / SS / bead) % 1) - 1
    tilt = np.sign(v) * np.abs(v) ** 1.5 * .95
    lit = (.78 - .62 * tilt) / np.sqrt(1 + tilt ** 2) * 1.1 * (1 - .45 * np.abs(v) ** 8)
    row = srgb(np.asarray(color[:3]) * lit[:, None]).reshape(H, SS, 3).mean(1)
    return Image.fromarray((np.repeat(row[:, None], width, 1) * 255).round().astype(np.uint8), "RGB")


if __name__ == "__main__":
    av = sys.argv
    opt = lambda k, d: av[av.index(k) + 1] if k in av else d  # noqa: E731
    Print(av[1], float(opt("--bead", 12)), int(opt("--stroke", 4)), name=opt("--filament", "PLA"), shadow=False).draw().save(av[2])
