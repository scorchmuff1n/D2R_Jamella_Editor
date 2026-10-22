"""v0.3.4: generated 'magic writing' border for the header banner (no game art).

Wispy cursive strokes (looped trochoid 'words') and small runic ticks are traced along the
edges of a W x H rectangle, deterministically from a seed, and returned as SVG path data.
The strokes stay in a thin band around the edge so the key art is not covered."""
from __future__ import annotations

import math
import random

W, H = 398, 221


def _edges(w: float, h: float, d: float):
    # (start x, y, tangent dx, dy, outward normal nx, ny, length)
    return [(d, d, 1, 0, 0, -1, w - 2 * d), (w - d, d, 0, 1, 1, 0, h - 2 * d),
            (w - d, h - d, -1, 0, 0, 1, w - 2 * d), (d, h - d, 0, -1, -1, 0, h - 2 * d)]


def _fmt(pts) -> str:
    return "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in pts)


def magic_border(w: float = W, h: float = H, seed: int = 7, inset: float = 4.0) -> dict:
    """{'script': [path d, ...], 'runes': [path d, ...], 'w', 'h'}"""
    rng = random.Random(seed)
    script, runes = [], []
    for x0, y0, tx, ty, nx, ny, length in _edges(w, h, inset):
        s = rng.uniform(4, 14)
        while s < length - 18:
            word = min(length - s - 6, rng.uniform(34, 78))
            k = rng.uniform(0.42, 0.62)            # loop frequency
            a = rng.uniform(2.2, 3.6)              # loop size along the edge (a*k > 1 -> loops)
            b = rng.uniform(2.4, 4.2)              # height across the edge
            drift = rng.uniform(-1.2, 1.2)
            pts = []
            steps = max(12, int(word * 1.6))
            for i in range(steps + 1):
                u = i / steps
                t = s + u * word
                env = math.sin(math.pi * u) ** 0.6     # taper the stroke in and out
                along = t + a * env * math.sin(k * t * 6.0 / math.pi)
                across = env * (b * math.cos(k * t * 6.0 / math.pi) + drift * math.sin(u * math.pi * 2))
                pts.append((x0 + tx * along + nx * across, y0 + ty * along + ny * across))
            script.append(_fmt(pts))
            # a runic tick or two between words
            g = s + word + rng.uniform(4, 9)
            if g < length - 8 and rng.random() < 0.75:
                cx, cy = x0 + tx * g, y0 + ty * g
                r = rng.uniform(3, 5.5)
                kind = rng.randrange(3)
                if kind == 0:     # crossed rune
                    runes.append(_fmt([(cx - nx * r - tx * 2, cy - ny * r - ty * 2), (cx + nx * r + tx * 2, cy + ny * r + ty * 2)]))
                    runes.append(_fmt([(cx - tx * r, cy - ty * r), (cx + tx * r, cy + ty * r)]))
                elif kind == 1:   # chevron
                    runes.append(_fmt([(cx - tx * r - nx * r * .6, cy - ty * r - ny * r * .6), (cx + nx * r, cy + ny * r),
                                       (cx + tx * r - nx * r * .6, cy + ty * r - ny * r * .6)]))
                else:             # little hooked stroke
                    runes.append(_fmt([(cx - nx * r, cy - ny * r), (cx + nx * r, cy + ny * r),
                                       (cx + nx * r + tx * r * .8, cy + ny * r + ty * r * .8)]))
            s += word + rng.uniform(10, 22)
    # corner flourishes: small spirals
    for cx, cy, sx, sy in ((inset, inset, 1, 1), (w - inset, inset, -1, 1), (w - inset, h - inset, -1, -1),
                           (inset, h - inset, 1, -1)):
        pts = []
        for i in range(40):
            t = i / 39 * 3.6 * math.pi
            r = 1.2 + i * 0.22
            pts.append((cx + sx * (r * math.cos(t) * .9 + 3), cy + sy * (r * math.sin(t) * .9 + 3)))
        script.append(_fmt(pts))
    return {"script": script, "runes": runes, "w": w, "h": h}
