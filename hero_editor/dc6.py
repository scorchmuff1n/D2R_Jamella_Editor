"""Classic Diablo II .dc6 decoder + .dat palette -> RGBA (pure Python, read-only, display only).

Layout (classic D2 format; checked during development against real files from a D2R 3.3 install,
data/global/ui/frontend/*.dc6 and data/global/ui/spells/*skillicon.dc6):
  header   i32 version (6), i32 flags (1), i32 encoding (0), 4 bytes termination,
           u32 directions, u32 frames per direction
  u32 frame pointer[directions * frames]
  frame    u32 flip, u32 width, u32 height, i32 offset x, i32 offset y, u32 unknown,
           u32 next block, u32 length, length bytes of RLE data
  RLE      0x80 = end of row; b & 0x80 = skip (b & 0x7F) transparent pixels;
           otherwise copy the next b palette indices. Rows run bottom-up unless flip != 0.
Palette: data/global/palette/*.dat = 256 x (B, G, R) bytes; index 0 is transparent.
"""
from __future__ import annotations

import struct

MAX_DIM = 4096
MAX_FRAMES = 4096


class DC6Error(ValueError):
    pass


def palette(data: bytes) -> list[tuple[int, int, int]]:
    if len(data) < 768:
        raise DC6Error("palette shorter than 768 bytes")
    return [(data[i * 3 + 2], data[i * 3 + 1], data[i * 3]) for i in range(256)]


def header(data: bytes) -> dict:
    if len(data) < 24:
        raise DC6Error("not a DC6 file (too short)")
    ver, flags, enc, _term, dirs, fpd = struct.unpack_from("<iii4sII", data, 0)
    if ver != 6:
        raise DC6Error(f"not a DC6 file (version {ver})")
    n = dirs * fpd
    if not 0 < n <= MAX_FRAMES or len(data) < 24 + 4 * n:
        raise DC6Error(f"bad DC6 frame count {dirs} x {fpd}")
    ptrs = list(struct.unpack_from(f"<{n}I", data, 24))
    return {"directions": dirs, "frames": fpd, "pointers": ptrs, "flags": flags, "encoding": enc}


def frame_info(data: bytes, hd: dict, i: int) -> dict:
    if not 0 <= i < len(hd["pointers"]):
        raise DC6Error(f"frame {i} out of range")
    p = hd["pointers"][i]
    if p + 32 > len(data):
        raise DC6Error(f"frame {i} pointer outside the file")
    flip, w, h, ox, oy, _u, _nxt, ln = struct.unpack_from("<IIIiiIII", data, p)
    if w > MAX_DIM or h > MAX_DIM or p + 32 + ln > len(data):
        raise DC6Error(f"frame {i} has a bad size")
    return {"flip": flip, "w": w, "h": h, "ox": ox, "oy": oy, "data": p + 32, "len": ln}


def indices(data: bytes, fi: dict) -> bytearray:
    """Palette indices (w*h, top row first); 0 = transparent."""
    w, h = fi["w"], fi["h"]
    out = bytearray(w * h)
    x, y = 0, (0 if fi["flip"] else h - 1)
    step = 1 if fi["flip"] else -1
    p, end = fi["data"], fi["data"] + fi["len"]
    while p < end and 0 <= y < h:
        b = data[p]
        p += 1
        if b == 0x80:
            x, y = 0, y + step
        elif b & 0x80:
            x += b & 0x7F
        else:
            run = data[p:p + b]
            p += b
            if x < w:
                k = min(b, w - x)
                q = y * w + x
                out[q:q + k] = run[:k]
            x += b
    return out


def frame_rgba(data: bytes, hd: dict, i: int, pal) -> tuple[dict, bytearray]:
    fi = frame_info(data, hd, i)
    idx = indices(data, fi)
    out = bytearray(len(idx) * 4)
    for q, c in enumerate(idx):
        if c:
            r, g, b = pal[c]
            out[q * 4:q * 4 + 4] = bytes((r, g, b, 255))
    return fi, out


def compose(layers, pad: int = 0) -> tuple[int, int, bytearray]:
    """layers = [(frame info, rgba, mode)], mode 'normal' or 'add' (lighten, for glow overlays).
    Frames are placed by their offsets (offset y = bottom edge), like the game draws them."""
    if not layers:
        raise DC6Error("nothing to compose")
    x0 = min(f["ox"] for f, _p, _m in layers) - pad
    y0 = min(f["oy"] - f["h"] for f, _p, _m in layers) - pad
    x1 = max(f["ox"] + f["w"] for f, _p, _m in layers) + pad
    y1 = max(f["oy"] for f, _p, _m in layers) + pad
    W, H = x1 - x0, y1 - y0
    if not (0 < W <= MAX_DIM and 0 < H <= MAX_DIM):
        raise DC6Error("composed image too large")
    out = bytearray(W * H * 4)
    for f, px, mode in layers:
        bx, by = f["ox"] - x0, f["oy"] - f["h"] - y0
        for y in range(f["h"]):
            for x in range(f["w"]):
                s = (y * f["w"] + x) * 4
                if not px[s + 3]:
                    continue
                q = ((by + y) * W + bx + x) * 4
                if mode == "add" and out[q + 3]:
                    out[q:q + 3] = bytes(min(255, out[q + k] + px[s + k]) for k in range(3))
                elif mode == "add":
                    # glow on empty background: keep it, alpha from its brightness
                    m = max(px[s:s + 3])
                    out[q:q + 4] = bytes((px[s], px[s + 1], px[s + 2], m))
                else:
                    out[q:q + 4] = px[s:s + 4]
    return W, H, out


def crop(w: int, h: int, rgba: bytes, pad: int = 2) -> tuple[int, int, bytearray]:
    """Crop to the opaque bounding box (+pad)."""
    xs = [x for y in range(h) for x in range(w) if rgba[(y * w + x) * 4 + 3]]
    if not xs:
        return w, h, bytearray(rgba)
    ys = [y for y in range(h) if any(rgba[(y * w + x) * 4 + 3] for x in range(w))]
    x0, x1 = max(0, min(xs) - pad), min(w, max(xs) + 1 + pad)
    y0, y1 = max(0, ys[0] - pad), min(h, ys[-1] + 1 + pad)
    out = bytearray()
    for y in range(y0, y1):
        out += rgba[(y * w + x0) * 4:(y * w + x1) * 4]
    return x1 - x0, y1 - y0, out


def build(frames, version: int = 6) -> bytes:
    """Make a 1-direction DC6 from [(w, h, ox, oy, indices top row first)] (tests only)."""
    blobs = []
    for w, h, ox, oy, idx in frames:
        rle = bytearray()
        for y in range(h - 1, -1, -1):          # bottom-up
            row = idx[y * w:(y + 1) * w]
            x = 0
            while x < w:
                if row[x] == 0:
                    n = 0
                    while x < w and row[x] == 0 and n < 0x7F:
                        n += 1
                        x += 1
                    rle.append(0x80 | n)
                else:
                    s = x
                    while x < w and row[x] != 0 and x - s < 0x7F:
                        x += 1
                    rle.append(x - s)
                    rle += row[s:x]
            rle.append(0x80)
        blobs.append((w, h, ox, oy, bytes(rle)))
    n = len(blobs)
    out = bytearray(struct.pack("<iii4sII", version, 1, 0, b"\xee" * 4, 1, n))
    base = len(out) + 4 * n
    ptrs, body = [], bytearray()
    for w, h, ox, oy, rle in blobs:
        ptrs.append(base + len(body))
        body += struct.pack("<IIIiiIII", 0, w, h, ox, oy, 0, 0, len(rle)) + rle + b"\xee\xee\xee"
    return bytes(out) + struct.pack(f"<{n}I", *ptrs) + bytes(body)
