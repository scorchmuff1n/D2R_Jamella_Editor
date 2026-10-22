"""D2R .sprite decoder -> PNG (pure Python, read-only, display only).

Layout (community documentation: SpriteEdit by eezstreet, d2r-sprites by dzik87; both read
the same header and RGBA order):
  0x00 'SpA1'           magic
  0x04 u16 version      31 = uncompressed RGBA, 61 = DXT5 blocks
  0x06 u16 frame width  width of one frame
  0x08 u32 width        total width (frames side by side)
  0x0C u32 height
  0x14 u32 frames
  0x20 u32 data length
  0x28 ...              pixel data (row-major RGBA for v31; DXT5 4x4 blocks for v61)
v0.3.5, checked against real D2R 3.3 files (skill icon sheets, portrait frames; all v31):
  the frames sit in cells of width // frames pixels (132 for the skill icons) while the u16 at
  0x06 is the visible frame width (130) - the last 2 columns of a cell are a dark divider.
  Frame i therefore starts at i * (width // frames). Pixel order is R, G, B, A.
  v61 (DXT5) was not present in the real sample and remains checked on synthetic data only.
"""
from __future__ import annotations

import struct
import zlib

MAGIC = (b"SpA1", b"SPa1")
HEADER = 0x28
MAX_DIM = 8192


class SpriteError(ValueError):
    pass


def header(data: bytes) -> dict:
    if len(data) < HEADER or data[:4] not in MAGIC:
        raise SpriteError("not a D2R sprite (no SpA1 header)")
    version, fw = struct.unpack_from("<HH", data, 4)
    w, h = struct.unpack_from("<II", data, 8)
    frames = struct.unpack_from("<I", data, 0x14)[0] or 1
    if not (0 < w <= MAX_DIM and 0 < h <= MAX_DIM):
        raise SpriteError(f"bad sprite size {w}x{h}")
    if not fw or fw > w:
        fw = w // frames if frames else w
    stride = w // frames if frames and w // frames >= fw else fw
    return {"version": version, "frame_w": fw, "width": w, "height": h, "frames": frames, "stride": stride}


def count(hd: dict) -> int:
    """Number of whole frames in the sheet."""
    st = hd.get("stride") or hd["frame_w"]
    return max(1, min(hd.get("frames") or 1, (hd["width"] - hd["frame_w"]) // st + 1))


def _rgb565(c: int) -> tuple[int, int, int]:
    r, g, b = (c >> 11) & 31, (c >> 5) & 63, c & 31
    return (r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)


def dxt5(src: bytes, w: int, h: int, off: int = 0) -> bytearray:
    """Decode DXT5 (BC3) blocks to RGBA."""
    out = bytearray(w * h * 4)
    bw, bh = (w + 3) // 4, (h + 3) // 4
    need = off + bw * bh * 16
    if len(src) < need:
        raise SpriteError("DXT5 data shorter than the image")
    p = off
    for by in range(bh):
        for bx in range(bw):
            a0, a1 = src[p], src[p + 1]
            abits = int.from_bytes(src[p + 2:p + 8], "little")
            if a0 > a1:
                al = [a0, a1] + [((7 - i) * a0 + i * a1) // 7 for i in range(1, 7)]
            else:
                al = [a0, a1] + [((5 - i) * a0 + i * a1) // 5 for i in range(1, 5)] + [0, 255]
            c0, c1 = struct.unpack_from("<HH", src, p + 8)
            r0, r1 = _rgb565(c0), _rgb565(c1)
            cols = [r0, r1, tuple((2 * x + y) // 3 for x, y in zip(r0, r1)),
                    tuple((x + 2 * y) // 3 for x, y in zip(r0, r1))]
            cbits = struct.unpack_from("<I", src, p + 12)[0]
            for py in range(4):
                y = by * 4 + py
                if y >= h:
                    break
                for px in range(4):
                    x = bx * 4 + px
                    if x >= w:
                        continue
                    i = py * 4 + px
                    r, g, b = cols[(cbits >> (2 * i)) & 3]
                    q = (y * w + x) * 4
                    out[q:q + 4] = bytes((r, g, b, al[(abits >> (3 * i)) & 7]))
            p += 16
    return out


def decode(data: bytes) -> tuple[dict, bytearray]:
    """(header, RGBA of the whole sprite sheet)."""
    hd = header(data)
    w, h = hd["width"], hd["height"]
    if hd["version"] == 31:
        n = w * h * 4
        if len(data) < HEADER + n:
            raise SpriteError("RGBA data shorter than the image")
        return hd, bytearray(data[HEADER:HEADER + n])
    if hd["version"] == 61:
        return hd, dxt5(data, w, h, HEADER)
    raise SpriteError(f"unsupported sprite version {hd['version']}")


def frame(hd: dict, rgba: bytes, i: int) -> tuple[int, int, bytearray]:
    """Frame i (frames are laid out left to right)."""
    fw, w, h = hd["frame_w"], hd["width"], hd["height"]
    st = hd.get("stride") or fw
    if not 0 <= i < count(hd):
        raise SpriteError(f"frame {i} out of range")
    out = bytearray()
    for y in range(h):
        s = (y * w + i * st) * 4
        out += rgba[s:s + fw * 4]
    return fw, h, out


def shrink(w: int, h: int, rgba: bytes, factor: int) -> tuple[int, int, bytearray]:
    """Box-filter downscale by an integer factor (alpha-weighted colour)."""
    if factor <= 1:
        return w, h, bytearray(rgba)
    nw, nh = max(1, w // factor), max(1, h // factor)
    out = bytearray(nw * nh * 4)
    for y in range(nh):
        for x in range(nw):
            r = g = b = a = 0
            for dy in range(factor):
                row = ((y * factor + dy) * w + x * factor) * 4
                for dx in range(factor):
                    q = row + dx * 4
                    al = rgba[q + 3]
                    r += rgba[q] * al
                    g += rgba[q + 1] * al
                    b += rgba[q + 2] * al
                    a += al
            q = (y * nw + x) * 4
            n = factor * factor
            out[q:q + 4] = bytes((r // a, g // a, b // a, a // n)) if a else b"\0\0\0\0"
    return nw, nh, out


def png(w: int, h: int, rgba: bytes) -> bytes:
    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    raw = b"".join(b"\0" + bytes(rgba[y * w * 4:(y + 1) * w * 4]) for y in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def build(frames: list[tuple[int, int, bytes]], version: int = 31, gap: int = 0) -> bytes:
    """Make a v31 sprite from same-size RGBA frames (tests / synthetic fixtures only).
    gap = divider columns after each frame (the real skill icon sheets use 2)."""
    fw, h = frames[0][0], frames[0][1]
    w = (fw + gap) * len(frames)
    rows = bytearray()
    for y in range(h):
        for f in frames:
            rows += f[2][y * fw * 4:(y + 1) * fw * 4] + b"\x0a\x09\x09\xff" * gap
    hd = bytearray(HEADER)
    hd[0:4] = b"SpA1"
    struct.pack_into("<HHII", hd, 4, version, fw, w, h)
    struct.pack_into("<I", hd, 0x14, len(frames))
    struct.pack_into("<I", hd, 0x20, len(rows))
    return bytes(hd) + bytes(rows)
