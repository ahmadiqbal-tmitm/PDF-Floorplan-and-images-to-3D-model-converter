"""Read a computer-drawn PDF whose walls are drawn as thin outlines (two lines per wall), as architects draw.

Such a drawing keeps its walls on one "pen" (one colour and line weight), apart from the doors, furniture,
hatching and words. So each pen is drawn on its own, clean and sharp at any size, and the one that fences in
the most floor is taken as the walls. Door swings (quarter circles) are read straight from the other pens.
"""
from __future__ import annotations

import math
from collections import defaultdict

import cv2
import numpy as np
import pdfplumber

LONG_SIDE = 2400


def _pen(obj) -> tuple:
    colour = obj.get("stroking_color")
    if isinstance(colour, (int, float)):
        colour = (colour,)
    try:
        colour = tuple(round(float(v), 2) for v in (colour or (0,)))
    except (TypeError, ValueError):
        colour = (0.0,)
    return colour, round(float(obj.get("linewidth") or 0), 1)


def _light(colour: tuple) -> bool:
    if len(colour) == 1:
        return colour[0] > 0.8
    if len(colour) == 3:
        return min(colour) > 0.8
    return False


def _swing(pts: np.ndarray):
    """If these points lie on about a quarter of a circle, its centre, radius and two ends."""
    if len(pts) < 6:
        return None
    a = np.column_stack([pts[:, 0], pts[:, 1], np.ones(len(pts))])
    b = -(pts[:, 0] ** 2 + pts[:, 1] ** 2)
    sol, *_ = np.linalg.lstsq(a, b, rcond=None)
    cx, cy = -sol[0] / 2, -sol[1] / 2
    r2 = cx * cx + cy * cy - sol[2]
    if r2 <= 0:
        return None
    r = math.sqrt(r2)
    dist = np.hypot(pts[:, 0] - cx, pts[:, 1] - cy)
    if np.abs(dist - r).max() > 0.04 * r + 1:
        return None
    ang = np.unwrap(np.arctan2(pts[:, 1] - cy, pts[:, 0] - cx))
    sweep = abs(math.degrees(ang[-1] - ang[0]))
    if not 60 <= sweep <= 110:
        return None
    return float(cx), float(cy), float(r), (float(pts[0, 0]), float(pts[0, 1])), (float(pts[-1, 0]), float(pts[-1, 1]))


def fill_between(segs: np.ndarray, shape, px_per_m: float | None = None):
    """Walls drawn as two lines: colour in the strip between every pair of lines that run side by side, a
    wall's thickness apart. `segs` are (x0, y0, x1, y1) in pixels. Returns the filled picture and the usual
    wall thickness in pixels (0 if no pairs were found)."""
    out = np.zeros(shape, np.uint8)
    if len(segs) < 2:
        return out > 0, 0.0
    a, b = segs[:, :2], segs[:, 2:]
    d = b - a
    length = np.hypot(d[:, 0], d[:, 1])
    keep = length > 1
    a, b, d, length = a[keep], b[keep], d[keep], length[keep]
    u = d / length[:, None]
    widest = 0.45 * px_per_m if px_per_m else 0.03 * max(shape)
    pairs = []
    for i in range(len(a)):
        side = np.abs(u[i, 0] * u[:, 1] - u[i, 1] * u[:, 0]) < 0.05            # runs the same way
        off = (a[:, 0] - a[i, 0]) * -u[i, 1] + (a[:, 1] - a[i, 1]) * u[i, 0]     # how far to the side
        s0 = (a - a[i]) @ u[i]
        s1 = (b - a[i]) @ u[i]
        lo, hi = np.maximum(np.minimum(s0, s1), 0), np.minimum(np.maximum(s0, s1), length[i])
        ok = side & (np.abs(off) > 2.5) & (np.abs(off) <= widest) & (hi - lo > np.maximum(0.5 * np.abs(off), 3))
        ok[:i + 1] = False
        for j in np.nonzero(ok)[0]:
            pairs.append((abs(float(off[j])), float(hi[j] - lo[j]), i, float(lo[j]), float(hi[j]), float(off[j])))
    if not pairs:
        return out > 0, 0.0
    gaps = np.array([p[0] for p in pairs])
    weight = np.array([p[1] for p in pairs])
    if px_per_m:
        low, high = 0.07 * px_per_m, widest
    else:                                                   # the commonest gap, by length, is a wall's thickness
        counts = np.bincount(np.round(gaps).astype(int), weights=weight)
        counts = np.convolve(counts, [0.25, 0.5, 0.25], mode="same")
        usual = float(np.argmax(counts))
        low, high = 0.4 * usual, 2.2 * usual
    used = (gaps >= low) & (gaps <= high)
    for (gap, _, i, lo, hi, off), yes in zip(pairs, used):
        if not yes:
            continue
        n = np.array([-u[i, 1], u[i, 0]])
        quad = np.array([a[i] + lo * u[i], a[i] + hi * u[i], a[i] + hi * u[i] + off * n, a[i] + lo * u[i] + off * n])
        cv2.fillPoly(out, [np.round(quad).astype(np.int32)], 1)
    order = np.argsort(gaps[used])
    cum = weight[used][order].cumsum()
    return out > 0, float(gaps[used][order][np.searchsorted(cum, cum[-1] / 2)]) if used.any() else 0.0


def glass(lines, wall_pen, t: float, shape) -> np.ndarray:
    """Windows and glass doors: two or more thin lines running close together, side by side, on a pen that is
    not the wall pen. Returned as a picture of thick strokes; whether each one really spans from wall to wall
    is checked later."""
    rest = [segs for pen, segs in lines if pen != wall_pen and len(segs)]
    out = np.zeros(shape, np.uint8)
    if not rest:
        return out
    segs = np.concatenate(rest)
    a, b = segs[:, :2], segs[:, 2:]
    d = b - a
    length = np.hypot(d[:, 0], d[:, 1])
    keep = length >= 2.5 * t
    a, b, d, length = a[keep], b[keep], d[keep], length[keep]
    if len(a) < 2:
        return out
    u = d / length[:, None]
    for i in range(len(a)):
        side = np.abs(u[i, 0] * u[:, 1] - u[i, 1] * u[:, 0]) < 0.05
        off = np.abs((a[:, 0] - a[i, 0]) * -u[i, 1] + (a[:, 1] - a[i, 1]) * u[i, 0])
        s0, s1 = (a - a[i]) @ u[i], (b - a[i]) @ u[i]
        over = np.minimum(np.maximum(s0, s1), length[i]) - np.maximum(np.minimum(s0, s1), 0)
        mate = side & (off >= 1.5) & (off <= 0.7 * t) & (over >= 0.6 * np.minimum(length, length[i]))
        mate[i] = False
        if mate.any():
            cv2.line(out, (int(round(a[i, 0])), int(round(a[i, 1]))), (int(round(b[i, 0])), int(round(b[i, 1]))), 1, max(3, int(0.5 * t)))
    return out


_PARSED: dict = {}


def parsed(path: str, page_number: int = 0) -> dict:
    """Everything drawn on the page, read once and remembered: lines by pen, open chains of points, pale filled
    shapes, where pictures sit, how the typed words run, and the page size."""
    import os
    key = (os.path.abspath(path), os.path.getmtime(path), page_number)
    if key in _PARSED:
        return _PARSED[key]
    with pdfplumber.open(path) as pdf:
        page = pdf.pages[page_number]
        pw, ph = float(page.width), float(page.height)
        lines = defaultdict(list)
        chains = []
        for ln in page.lines:
            pts = ln.get("pts") or [(ln["x0"], ln["top"]), (ln["x1"], ln["bottom"])]
            lines[_pen(ln)].append((pts[0], pts[-1]))
        for r in page.rects:
            if r.get("stroke"):
                c = [(r["x0"], r["top"]), (r["x1"], r["top"]), (r["x1"], r["bottom"]), (r["x0"], r["bottom"])]
                lines[_pen(r)] += list(zip(c, c[1:] + c[:1]))
        for c in page.curves:
            pts = c.get("pts") or []
            if not c.get("stroke") or len(pts) < 2:
                continue
            closed = any(op[0] == "h" for op in (c.get("path") or []))
            lines[_pen(c)] += list(zip(pts, pts[1:])) + ([(pts[-1], pts[0])] if closed else [])
            if not closed:
                chains.append(pts)
        tinted = []                                         # pale filled shapes: how a sheet marks "this home"
        for c in list(page.curves) + list(page.rects):
            fill = c.get("non_stroking_color")
            if isinstance(fill, (int, float)):
                fill = (fill,)
            try:
                fill = tuple(float(v) for v in (fill or ()))
            except (TypeError, ValueError):
                continue
            if c.get("fill") and len(fill) in (1, 3) and 0.6 <= min(fill) and max(fill) <= 0.95 and max(fill) - min(fill) < 0.08:
                pts = c.get("pts") or [(c["x0"], c["top"]), (c["x1"], c["top"]), (c["x1"], c["bottom"]), (c["x0"], c["bottom"])]
                if len(pts) >= 3:
                    tinted.append(pts)
        pictures = [(im["x0"] / pw, im["top"] / ph, im["x1"] / pw, im["bottom"] / ph) for im in page.images]
        ways = [w.get("direction", "ltr") for w in page.extract_words()]
    _PARSED.clear()
    _PARSED[key] = {"size": (pw, ph), "lines": dict(lines), "chains": chains, "tinted": tinted, "pictures": pictures, "ways": ways}
    return _PARSED[key]


def read(path: str, crop=None, turn: int = 0, page_number: int = 0):
    """Returns None if the page has no drawn lines. Otherwise a dict with, all in pixels of one picture:
    pens   [(pen, its lines drawn alone, the lines themselves)] in order of how much they draw, likeliest walls first
    ink    everything drawn, on one picture
    arcs   door swings as (centre x, centre y, radius, end 1, end 2)
    home   the part of the sheet tinted to mark one home, when the sheet does that (else None)
    page   the page as a grey picture, for reading the words
    """
    got = parsed(path, page_number)
    pw, ph, lines, chains, tinted = got["size"][0], got["size"][1], got["lines"], got["chains"], got["tinted"]
    box = (crop[0] * pw, crop[1] * ph, crop[2] * pw, crop[3] * ph) if crop else (0.0, 0.0, pw, ph)
    k = LONG_SIDE / max(box[2] - box[0], box[3] - box[1])
    w, h = int(round((box[2] - box[0]) * k)), int(round((box[3] - box[1]) * k))
    if sum(len(v) for v in lines.values()) < 20:
        return None
    with pdfplumber.open(path) as pdf:
        page = pdf.pages[page_number]
        res = 72 * k
        shot = page.crop(box).to_image(resolution=res).original.convert("L") if crop else page.to_image(resolution=res).original.convert("L")
    q = turn % 4
    size = (h, w) if q in (1, 3) else (w, h)                 # (width, height) of the turned picture

    def place(x, y):
        x, y = (x - box[0]) * k, (y - box[1]) * k
        return ((x, y), (y, w - x), (w - x, h - y), (h - y, x))[q]

    def inside(p):
        return -50 <= p[0] <= size[0] + 50 and -50 <= p[1] <= size[1] + 50

    ink = np.zeros((size[1], size[0]), np.uint8)
    pens = []
    every = []
    for pen, segs in lines.items():
        if len(pen[0]) == 3 and min(pen[0]) > 0.97 or pen[0] == (1.0,):
            continue                                        # white lines are not drawn at all
        mask = np.zeros_like(ink)
        total, count, placed = 0.0, 0, []
        for a, b in segs:
            a, b = place(*a), place(*b)
            if not (inside(a) or inside(b)):
                continue
            placed.append((*a, *b))
            cv2.line(mask, (int(round(a[0])), int(round(a[1]))), (int(round(b[0])), int(round(b[1]))), 1, 2)
            total += math.hypot(b[0] - a[0], b[1] - a[1])
            count += 1
        if not count:
            continue
        ink |= mask
        every.append((pen, np.array(placed, float)))
        if not _light(pen[0]) and total / count >= 0.012 * LONG_SIDE:              # hatching and lettering are made of tiny strokes
            pens.append((total, pen, mask, np.array(placed, float)))
    pens.sort(key=lambda p: -p[0])
    arcs = []
    for pts in chains:
        found = _swing(np.array([place(*p) for p in pts], float))
        if found and inside((found[0], found[1])):
            arcs.append(found)
    shade = np.zeros_like(ink)
    for pts in tinted:
        cv2.fillPoly(shade, [np.round([place(*p) for p in pts]).astype(np.int32)], 1)
    share = float(shade.mean())
    grey = cv2.resize(np.rot90(np.array(shot), q), size, interpolation=cv2.INTER_AREA)
    return {"pens": [(pen, mask > 0, segs) for _, pen, mask, segs in pens[:5]], "lines": every,
            "home": (shade > 0) if 0.08 <= share <= 0.92 else None, "ink": ink > 0, "arcs": arcs, "page": np.ascontiguousarray(grey)}
