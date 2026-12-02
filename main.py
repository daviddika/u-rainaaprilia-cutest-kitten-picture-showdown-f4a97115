#!/usr/bin/env python3
"""Cutest Kitten Picture Showdown — program/v1 entry.

Draws one charming kitten portrait entirely in code: a hand-built
software rasterizer paints a ginger kitten face (big amber eyes, pink
nose, whiskers, blush), a yarn ball, flowers and a butterfly on a warm
peach background, then encodes the picture as a deterministic PNG with
only the Python standard library. No network, no external assets, no
randomness: the same bytes come out of every run.

Output: /output/entry.png  (800 x 800, RGB, well under the 1 MiB cap)
"""

import math
import os
import struct
import zlib

W = 800
H = 800
OUT = os.path.join(os.environ.get("OUTPUT_DIR", "/output"), "entry.png")


# ---------------------------------------------------------------------------
# Pixel buffer and drawing helpers
# ---------------------------------------------------------------------------

class Canvas:
    """An 800x800 RGB canvas with soft-edged shape drawing."""

    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.buf = bytearray(w * h * 3)

    def _blend(self, x, y, r, g, b, a):
        if a <= 0.0 or x < 0 or y < 0 or x >= self.w or y >= self.h:
            return
        i = (y * self.w + x) * 3
        if a >= 1.0:
            self.buf[i] = r
            self.buf[i + 1] = g
            self.buf[i + 2] = b
            return
        ia = 1.0 - a
        self.buf[i] = int(self.buf[i] * ia + r * a + 0.5)
        self.buf[i + 1] = int(self.buf[i + 1] * ia + g * a + 0.5)
        self.buf[i + 2] = int(self.buf[i + 2] * ia + b * a + 0.5)

    @staticmethod
    def _edge_alpha(dist, radius, soft):
        """1 inside, 0 outside, smooth ramp across the soft band."""
        d = radius - dist
        if d >= soft:
            return 1.0
        if d <= -soft:
            return 0.0
        return (d + soft) / (2.0 * soft)

    def disc(self, cx, cy, rad, color, alpha=1.0, soft=2.0):
        r, g, b = color
        x0 = max(0, int(cx - rad - soft - 1))
        x1 = min(self.w - 1, int(cx + rad + soft + 1))
        y0 = max(0, int(cy - rad - soft - 1))
        y1 = min(self.h - 1, int(cy + rad + soft + 1))
        rr = rad + soft
        rr2 = rr * rr
        for y in range(y0, y1 + 1):
            dy = y - cy
            dy2 = dy * dy
            if dy2 > rr2:
                continue
            for x in range(x0, x1 + 1):
                dx = x - cx
                d2 = dx * dx + dy2
                if d2 > rr2:
                    continue
                a = alpha * self._edge_alpha(math.sqrt(d2), rad, soft)
                if a > 0.0:
                    self._blend(x, y, r, g, b, a)

    def ellipse(self, cx, cy, rx, ry, color, alpha=1.0, soft=2.0):
        r, g, b = color
        x0 = max(0, int(cx - rx - soft - 1))
        x1 = min(self.w - 1, int(cx + rx + soft + 1))
        y0 = max(0, int(cy - ry - soft - 1))
        y1 = min(self.h - 1, int(cy + ry + soft + 1))
        for y in range(y0, y1 + 1):
            ny = (y - cy) / ry
            for x in range(x0, x1 + 1):
                nx = (x - cx) / rx
                d = math.sqrt(nx * nx + ny * ny)
                a = alpha * self._edge_alpha(d, 1.0, soft / max(rx, ry))
                if a > 0.0:
                    self._blend(x, y, r, g, b, a)

    def triangle(self, p1, p2, p3, color, alpha=1.0, soft=2.0):
        r, g, b = color
        xs = [p1[0], p2[0], p3[0]]
        ys = [p1[1], p2[1], p3[1]]
        x0 = max(0, int(min(xs) - soft - 1))
        x1 = min(self.w - 1, int(max(xs) + soft + 1))
        y0 = max(0, int(min(ys) - soft - 1))
        y1 = min(self.h - 1, int(max(ys) + soft + 1))

        def edge(ax, ay, bx, by, px, py):
            return (px - ax) * (by - ay) - (py - ay) * (bx - ax)

        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                d1 = edge(p1[0], p1[1], p2[0], p2[1], x, y)
                d2 = edge(p2[0], p2[1], p3[0], p3[1], x, y)
                d3 = edge(p3[0], p3[1], p1[0], p1[1], x, y)
                if (d1 >= 0 and d2 >= 0 and d3 >= 0) or \
                   (d1 <= 0 and d2 <= 0 and d3 <= 0):
                    # distance to the nearest edge, for a soft rim
                    m = min(abs(d1), abs(d2), abs(d3))
                    per = max(
                        math.hypot(p2[0] - p1[0], p2[1] - p1[1]),
                        math.hypot(p3[0] - p2[0], p3[1] - p2[1]),
                        math.hypot(p1[0] - p3[0], p1[1] - p3[1]),
                    )
                    a = alpha * self._edge_alpha(-m / per, 0.0, soft / per)
                    if a > 0.0:
                        self._blend(x, y, r, g, b, a)

    def thick_line(self, x1, y1, x2, y2, width, color, alpha=1.0, soft=1.5):
        r, g, b = color
        half = width / 2.0
        ext = half + soft
        x0 = max(0, int(min(x1, x2) - ext - 1))
        x1b = min(self.w - 1, int(max(x1, x2) + ext + 1))
        y0 = max(0, int(min(y1, y2) - ext - 1))
        y1b = min(self.h - 1, int(max(y1, y2) + ext + 1))
        dx = x2 - x1
        dy = y2 - y1
        seg2 = dx * dx + dy * dy or 1.0
        for y in range(y0, y1b + 1):
            for x in range(x0, x1b + 1):
                t = ((x - x1) * dx + (y - y1) * dy) / seg2
                t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
                px = x1 + t * dx
                py = y1 + t * dy
                d = math.hypot(x - px, y - py)
                a = alpha * self._edge_alpha(d, half, soft)
                if a > 0.0:
                    self._blend(x, y, r, g, b, a)

    def polyline(self, points, width, color, alpha=1.0):
        for i in range(len(points) - 1):
            self.thick_line(points[i][0], points[i][1],
                            points[i + 1][0], points[i + 1][1],
                            width, color, alpha)

    def bezier(self, p0, p1, p2, width, color, alpha=1.0, steps=24):
        pts = []
        for i in range(steps + 1):
            t = i / steps
            u = 1.0 - t
            x = u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0]
            y = u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]
            pts.append((x, y))
        self.polyline(pts, width, color, alpha)


# ---------------------------------------------------------------------------
# Deterministic PNG encoder (stdlib only)
# ---------------------------------------------------------------------------

def _chunk(kind, data):
    out = struct.pack(">I", len(data)) + kind + data
    out += struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return out


def write_png(canvas, path):
    raw = bytearray()
    stride = canvas.w * 3
    for y in range(canvas.h):
        raw.append(0)  # filter: none
        raw += canvas.buf[y * stride:(y + 1) * stride]
    ihdr = struct.pack(">IIBBBBB", canvas.w, canvas.h, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n"
    png += _chunk(b"IHDR", ihdr)
    png += _chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += _chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


# ---------------------------------------------------------------------------
# Colours
# ---------------------------------------------------------------------------

CREAM_TOP = (255, 233, 201)
PEACH_BOT = (255, 198, 143)
GLOW = (255, 248, 232)
GINGER = (247, 169, 94)
GINGER_DARK = (222, 127, 51)
GINGER_OUTLINE = (214, 116, 43)
CREAM_FACE = (253, 235, 210)
PINK_INNER_EAR = (249, 168, 184)
PINK_NOSE = (232, 106, 122)
BLUSH = (247, 141, 141)
EYE_AMBER = (206, 122, 24)
EYE_DARK = (43, 26, 16)
BROWN_LINE = (138, 75, 42)
WHISKER = (122, 74, 38)
WHITE = (255, 253, 248)
YARN = (232, 93, 117)
YARN_DARK = (194, 58, 85)
LEAF = (120, 180, 110)
PETAL_WHITE = (255, 255, 255)
PETAL_PINK = (255, 182, 193)
FLOWER_CORE = (255, 196, 66)
WING = (183, 156, 255)
HEART = (244, 114, 140)


# ---------------------------------------------------------------------------
# Scene
# ---------------------------------------------------------------------------

def draw_background(cv):
    # Warm vertical gradient, peach at the bottom, cream at the top.
    for y in range(H):
        t = y / (H - 1)
        r = int(CREAM_TOP[0] + (PEACH_BOT[0] - CREAM_TOP[0]) * t)
        g = int(CREAM_TOP[1] + (PEACH_BOT[1] - CREAM_TOP[1]) * t)
        b = int(CREAM_TOP[2] + (PEACH_BOT[2] - CREAM_TOP[2]) * t)
        base = y * W * 3
        for x in range(W):
            i = base + x * 3
            cv.buf[i] = r
            cv.buf[i + 1] = g
            cv.buf[i + 2] = b
    # Soft sun glow, top centre-left.
    cv.disc(300, 130, 260, GLOW, alpha=0.55, soft=90)
    cv.disc(300, 130, 130, GLOW, alpha=0.45, soft=60)
    # Gentle bokeh dots, fixed positions so the picture is deterministic.
    for (x, y, rad, a) in [
        (120, 180, 14, 0.35), (690, 120, 18, 0.30), (740, 330, 11, 0.35),
        (70, 430, 12, 0.30), (720, 520, 14, 0.28), (150, 620, 10, 0.30),
        (660, 640, 9, 0.30), (95, 95, 9, 0.35),
    ]:
        cv.disc(x, y, rad, WHITE, alpha=a, soft=6)


def draw_flower(cv, cx, cy, petal, core, size=16):
    for k in range(5):
        ang = -math.pi / 2 + k * 2 * math.pi / 5
        px = cx + math.cos(ang) * size * 0.62
        py = cy + math.sin(ang) * size * 0.62
        cv.disc(px, py, size * 0.52, petal, alpha=0.95, soft=2)
    cv.disc(cx, cy, size * 0.34, core, alpha=1.0, soft=1.5)


def draw_heart(cv, cx, cy, size, color, alpha=0.9):
    cv.disc(cx - size * 0.36, cy - size * 0.18, size * 0.42, color,
            alpha=alpha, soft=2)
    cv.disc(cx + size * 0.36, cy - size * 0.18, size * 0.42, color,
            alpha=alpha, soft=2)
    cv.triangle((cx - size * 0.72, cy - size * 0.05),
                (cx + size * 0.72, cy - size * 0.05),
                (cx, cy + size * 0.85), color, alpha=alpha, soft=2)


def draw_butterfly(cv, cx, cy):
    # Two upper wings, two lower wings, a slim body, tiny antennae.
    cv.ellipse(cx - 26, cy - 14, 26, 18, WING, alpha=0.95, soft=3)
    cv.ellipse(cx + 26, cy - 14, 26, 18, WING, alpha=0.95, soft=3)
    cv.ellipse(cx - 18, cy + 16, 16, 11, (206, 182, 255), alpha=0.95, soft=3)
    cv.ellipse(cx + 18, cy + 16, 16, 11, (206, 182, 255), alpha=0.95, soft=3)
    cv.disc(cx - 10, cy - 8, 6, WHITE, alpha=0.8, soft=2)
    cv.disc(cx + 12, cy + 2, 5, WHITE, alpha=0.8, soft=2)
    cv.thick_line(cx, cy - 26, cx, cy + 26, 7, (90, 70, 110), alpha=1.0)
    cv.bezier((cx - 3, cy - 26), (cx - 10, cy - 38), (cx - 16, cy - 40),
              3, (90, 70, 110))
    cv.bezier((cx + 3, cy - 26), (cx + 10, cy - 38), (cx + 16, cy - 40),
              3, (90, 70, 110))


def draw_yarn_ball(cv, cx, cy, rad):
    cv.disc(cx, cy, rad, YARN, alpha=1.0, soft=3)
    # Curved strands wrapped around the ball.
    for k, (dy, sweep) in enumerate([(-34, 46), (-12, 52), (10, 50), (32, 40)]):
        cv.bezier((cx - rad + 8, cy + dy - 14),
                  (cx - 6, cy + dy + sweep - 30),
                  (cx + rad - 10, cy + dy + 6),
                  6, YARN_DARK, alpha=0.75)
    cv.disc(cx - 18, cy - 22, 10, (255, 150, 170), alpha=0.8, soft=4)
    # A loose thread curling away from the ball toward the kitten's paw.
    cv.bezier((cx - rad + 4, cy + 30), (cx - 150, cy + 78),
              (cx - 300, cy + 52), 5, YARN_DARK, alpha=0.85)
    cv.bezier((cx - 300, cy + 52), (cx - 340, cy + 40),
              (cx - 352, cy + 18), 5, YARN_DARK, alpha=0.85)


def draw_eye(cv, cx, cy):
    # Big round eye: white rim, amber iris, tall dark pupil, sparkle.
    cv.disc(cx, cy, 56, WHITE, alpha=1.0, soft=3)
    cv.disc(cx, cy, 47, EYE_AMBER, alpha=1.0, soft=2)
    cv.disc(cx, cy, 36, (232, 154, 52), alpha=1.0, soft=2)
    cv.ellipse(cx, cy, 13, 30, EYE_DARK, alpha=1.0, soft=2)
    cv.disc(cx - 15, cy - 16, 11, WHITE, alpha=1.0, soft=2)
    cv.disc(cx + 13, cy + 13, 5, WHITE, alpha=0.9, soft=2)
    # Upper lid line, so the eye sits in the face.
    cv.bezier((cx - 52, cy - 30), (cx, cy - 62), (cx + 52, cy - 30),
              6, GINGER_DARK, alpha=0.9)


def draw_kitten(cv):
    # Soft ground shadow, then two little paws peeking in at the bottom.
    cv.ellipse(400, 700, 250, 42, (190, 110, 50), alpha=0.16, soft=14)
    for px in (296, 504):
        cv.ellipse(px, 748, 74, 42, GINGER, alpha=1.0, soft=4)
        cv.ellipse(px, 742, 66, 34, (250, 184, 116), alpha=1.0, soft=4)
        for tx in (-24, 0, 24):
            cv.thick_line(px + tx, 726, px + tx, 748, 4, GINGER_DARK,
                          alpha=0.55)

    # Ears first so the head overlaps their bases.
    cv.triangle((246, 176), (300, 340), (404, 258), GINGER_OUTLINE, soft=4)
    cv.triangle((554, 176), (500, 340), (396, 258), GINGER_OUTLINE, soft=4)
    cv.triangle((254, 186), (302, 332), (398, 262), GINGER, soft=4)
    cv.triangle((546, 186), (498, 332), (402, 262), GINGER, soft=4)
    cv.triangle((276, 216), (310, 314), (374, 268), PINK_INNER_EAR, soft=3)
    cv.triangle((524, 216), (490, 314), (426, 268), PINK_INNER_EAR, soft=3)

    # Head: warm outline, ginger face.
    cv.disc(400, 432, 218, GINGER_OUTLINE, alpha=1.0, soft=3)
    cv.disc(400, 432, 210, GINGER, alpha=1.0, soft=3)

    # Forehead tabby stripes.
    for (x1, y1, x2, y2) in [
        (400, 236, 400, 288), (356, 244, 372, 292), (444, 244, 428, 292),
        (318, 262, 342, 302), (482, 262, 458, 302),
    ]:
        cv.thick_line(x1, y1, x2, y2, 13, GINGER_DARK, alpha=0.85)
    # Cheek stripes.
    for (x1, y1, x2, y2) in [
        (206, 470, 252, 482), (214, 512, 256, 514),
        (594, 470, 548, 482), (586, 512, 544, 514),
    ]:
        cv.thick_line(x1, y1, x2, y2, 10, GINGER_DARK, alpha=0.6)

    # Cream muzzle patch and blush.
    cv.ellipse(400, 500, 148, 118, CREAM_FACE, alpha=0.95, soft=8)
    cv.disc(284, 512, 34, BLUSH, alpha=0.45, soft=10)
    cv.disc(516, 512, 34, BLUSH, alpha=0.45, soft=10)

    # Eyes, nose, mouth.
    draw_eye(cv, 318, 420)
    draw_eye(cv, 482, 420)
    cv.triangle((376, 494), (424, 494), (400, 524), PINK_NOSE, soft=3)
    cv.disc(400, 500, 9, (244, 130, 146), alpha=0.7, soft=2)
    cv.bezier((400, 522), (382, 548), (356, 550), 5, BROWN_LINE)
    cv.bezier((400, 522), (418, 548), (444, 550), 5, BROWN_LINE)

    # Whiskers, three a side.
    for (x1, y1, x2, y2) in [
        (300, 500, 176, 470), (302, 522, 182, 512), (304, 544, 192, 556),
        (500, 500, 624, 470), (498, 522, 618, 512), (496, 544, 608, 556),
    ]:
        cv.thick_line(x1, y1, x2, y2, 3, WHISKER, alpha=0.75)


def main():
    cv = Canvas(W, H)
    draw_background(cv)
    # Flowers bottom-left, butterfly top-right, hearts floating by the ears.
    cv.thick_line(96, 700, 88, 742, 6, LEAF, alpha=0.9)
    cv.thick_line(140, 712, 148, 748, 6, LEAF, alpha=0.9)
    cv.thick_line(62, 690, 54, 726, 6, LEAF, alpha=0.9)
    draw_flower(cv, 96, 692, PETAL_WHITE, FLOWER_CORE, 17)
    draw_flower(cv, 142, 706, PETAL_PINK, FLOWER_CORE, 15)
    draw_flower(cv, 60, 682, PETAL_WHITE, (255, 150, 170), 13)
    draw_butterfly(cv, 664, 176)
    draw_heart(cv, 176, 296, 26, HEART, alpha=0.85)
    draw_heart(cv, 628, 300, 20, HEART, alpha=0.8)
    draw_kitten(cv)
    draw_yarn_ball(cv, 648, 668, 60)

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    size = write_png(cv, OUT)
    print(f"wrote {OUT} ({W}x{H}, {size} bytes)")


if __name__ == "__main__":
    main()
