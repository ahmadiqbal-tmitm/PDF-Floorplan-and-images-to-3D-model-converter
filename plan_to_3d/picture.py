"""Find walls in a picture of a plan (a PNG or JPG, a scan, a photo of a printout, or a PDF page drawn as a picture).

Ordinary image methods only, no trained model: make the page black-and-white, straighten it, work out how thick
the walls are drawn, keep only what is that thick and long, and hand the wall rectangles to geometry.py.
"""
from __future__ import annotations

import math

import cv2
import numpy as np

MAX_SIDE = 2400


def load(path: str) -> np.ndarray:
    data = np.fromfile(path, dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ValueError("This picture could not be opened. Use a PNG or JPG.")
    return img


def looks_like_a_photo(path: str) -> bool:
    """True for a photograph of a room rather than a drawing of a plan. A drawing is grey ink on paper, or flat
    colours with plenty of white page round them; a photo of a room is colourful all over, with hardly any white.
    Only the look of the picture is used: no trained model. A plan that is misjudged can be marked as a plan."""
    data = np.fromfile(path, dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        return False
    k = 256 / max(img.shape[:2])
    small = cv2.resize(img, (max(1, round(img.shape[1] * k)), max(1, round(img.shape[0] * k))), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    sat, val = hsv[..., 1], hsv[..., 2]
    colourful = float(((sat > 60) & (val > 40)).mean())
    white = float(((sat < 25) & (val > 225)).mean())
    return colourful > 0.2 and white < 0.15


def shrink(grey: np.ndarray) -> np.ndarray:
    side = max(grey.shape)
    if side > MAX_SIDE:
        k = MAX_SIDE / side
        grey = cv2.resize(grey, (round(grey.shape[1] * k), round(grey.shape[0] * k)), interpolation=cv2.INTER_AREA)
    return grey


def ink(grey: np.ndarray) -> np.ndarray:
    """True where the page is drawn on. Uneven light and tinted paper are evened out first."""
    k = max(31, (max(grey.shape) // 12) | 1)
    paper = cv2.medianBlur(cv2.dilate(grey, np.ones((9, 9), np.uint8)), 21)
    paper = cv2.GaussianBlur(paper, (k, k), 0)
    flat = cv2.divide(grey, paper, scale=255)
    flat = cv2.GaussianBlur(flat, (3, 3), 0)
    level, _ = cv2.threshold(flat, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return flat < min(level, 170)


def tilt(dark: np.ndarray) -> float:
    """How many degrees the page is turned, from its long straight lines. 0 for a straight page."""
    img = dark.astype(np.uint8) * 255
    lines = cv2.HoughLinesP(img, 1, math.pi / 720, threshold=120, minLineLength=max(dark.shape) // 8, maxLineGap=6)
    if lines is None:
        return 0.0
    angles, weights = [], []
    for x0, y0, x1, y1 in lines.reshape(-1, 4):
        a = math.degrees(math.atan2(y1 - y0, x1 - x0))
        a = (a + 45) % 90 - 45                           # walls up the page count the same as walls across it
        if abs(a) <= 12:
            angles.append(a)
            weights.append(math.hypot(x1 - x0, y1 - y0))
    if not angles:
        return 0.0
    order = np.argsort(angles)
    cum = np.cumsum(np.array(weights)[order])
    return float(np.array(angles)[order][np.searchsorted(cum, cum[-1] / 2)])


def turn(grey: np.ndarray, degrees: float) -> np.ndarray:
    h, w = grey.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), degrees, 1.0)
    return cv2.warpAffine(grey, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def _runs(dark: np.ndarray) -> np.ndarray:
    """For every dark pixel, the length of the unbroken dark run it sits in, along each row."""
    h, w = dark.shape
    pad = np.zeros((h, 1), bool)
    d = np.diff(np.concatenate([pad, dark, pad], axis=1).astype(np.int8), axis=1)
    out = np.zeros((h, w), np.int32)
    ys, starts = np.nonzero(d == 1)
    _, ends = np.nonzero(d == -1)
    for y, a, b in zip(ys, starts, ends):
        out[y, a:b] = b - a
    return out


def wall_thickness(dark: np.ndarray) -> float:
    """How many pixels thick the walls are drawn. Walls are the thick strokes that carry most of the ink."""
    across, down = _runs(dark), _runs(dark.T).T
    thin_way, long_way = np.minimum(across, down), np.maximum(across, down)
    part = thin_way[(long_way >= max(dark.shape) * 0.04) & (thin_way >= 3)]
    if part.size == 0:
        return 0.0
    counts = np.bincount(part, minlength=8).astype(float)
    counts = np.convolve(counts, [0.25, 0.5, 0.25], mode="same")
    best = int(np.argmax(counts))
    for t in range(len(counts) - 1, best, -1):          # a thicker kind of wall (outside walls) still counts
        if t >= 1.5 * best and counts[t] >= 0.35 * counts[best]:
            return float(t)
    return float(best)


def thin_line(dark: np.ndarray) -> float:
    """How many pixels thick the ordinary drawn lines are."""
    across, down = _runs(dark), _runs(dark.T).T
    thin_way = np.minimum(across, down)[dark]
    return float(np.argmax(np.bincount(thin_way))) if thin_way.size else 1.0


def hollow_gap(dark: np.ndarray, px_per_m: float | None = None) -> float:
    """Walls drawn as two thin lines: the widest strip of white (in pixels) that can still be the inside of a
    wall. 0 if the drawing has no such strips. With the scale known, a wall is at most 0.35 m thick."""
    if px_per_m:
        return 0.35 * px_per_m
    white = ~dark
    across, down = _runs(white), _runs(white.T).T
    thin_way, long_way = np.minimum(across, down), np.maximum(across, down)
    part = thin_way[(thin_way >= 3) & (thin_way <= max(dark.shape) * 0.025) & (long_way >= 8 * thin_way)]
    if part.size == 0:
        return 0.0
    counts = np.bincount(part).astype(float)
    counts[1:] /= np.arange(1, len(counts))             # strips counted by their length, not their area
    counts = np.convolve(counts, [0.25, 0.5, 0.25], mode="same")
    good = np.nonzero(counts >= 0.3 * counts.max())[0]
    return float(good.max()) + 1


def fill_hollow(dark: np.ndarray, widest: float):
    """Colour in the white between the two lines of each wall, so hollow walls become solid.
    Returns the new picture and how wide the strips usually are."""
    white = (~dark).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(white, connectivity=4)
    depth = cv2.distanceTransform(white, cv2.DIST_L2, 3)
    deepest = np.zeros(n)
    np.maximum.at(deepest, lab.ravel(), depth.ravel())
    long_side = np.maximum(stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT])
    fill = (deepest <= widest / 2 + 1) & (long_side >= 6 * deepest)
    fill[0] = False
    filled = fill[lab]
    if not fill.any():
        return dark, 0.0
    order = np.argsort(deepest[fill])                    # the usual strip width, by how much floor each strip covers
    areas = stats[fill, cv2.CC_STAT_AREA][order].cumsum()
    usual = 2 * deepest[fill][order][np.searchsorted(areas, areas[-1] / 2)]
    return dark | filled, float(usual)


def _boxes(mask: np.ndarray, min_long: float):
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    for k in range(1, n):
        x, y, w, h = (int(stats[k, i]) for i in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
        if max(w, h) >= min_long:
            yield x, y, x + w, y + h


def walls_and_lines(dark: np.ndarray, t: float):
    """Wall rectangles, and the thin straight lines (windows, door leaves) that are not wall."""
    k = max(3, int(round(0.3 * t)))
    thick = cv2.morphologyEx(dark.astype(np.uint8), cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(thick, connectivity=8)       # drop thick blobs that are not walls
    for i in range(1, n):
        if max(stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT]) < 5 * t:
            thick[lab == i] = 0
    length = max(3, int(round(1.5 * t)))
    walls = []
    for kernel in (np.ones((1, length), np.uint8), np.ones((length, 1), np.uint8)):
        walls += list(_boxes(cv2.morphologyEx(thick, cv2.MORPH_OPEN, kernel), length))
    near = cv2.dilate(thick, np.ones((3, 3), np.uint8))
    rest = (dark & (near == 0)).astype(np.uint8)
    reach, thin = max(5, int(round(2 * t))), []
    for flat in (True, False):
        fat = cv2.dilate(rest, np.ones((3, 1) if flat else (1, 3), np.uint8))
        lines = cv2.morphologyEx(fat, cv2.MORPH_OPEN, np.ones((1, reach) if flat else (reach, 1), np.uint8))
        for x0, y0, x1, y1 in _boxes(lines, reach):
            if min(x1 - x0, y1 - y0) <= max(3, 0.3 * t):
                thin.append((x0, (y0 + y1) / 2, x1, (y0 + y1) / 2) if flat else ((x0 + x1) / 2, y0, (x0 + x1) / 2, y1))
    return walls, thin


def prepare(grey: np.ndarray, hollow: bool = False, px_per_m: float | None = None):
    """A grey picture in; the straightened picture, its black-and-white version, the wall thickness in pixels
    and notes out."""
    grey = shrink(grey)
    dark = ink(grey)
    degrees = tilt(dark)
    notes = []
    if abs(degrees) >= 0.15:
        grey = turn(grey, degrees)
        dark = ink(grey)
        notes.append(f"The page was turned {abs(degrees):.1f} degrees to straighten it.")
    t = wall_thickness(dark)
    if hollow:
        line = thin_line(dark)
        dark, strip = fill_hollow(dark, hollow_gap(dark, px_per_m))
        notes.append("The walls are drawn as two thin lines; the space between was filled in.")
        if strip:
            t = strip + line                             # the white strip plus half of the line on each side
    if t < 3:
        notes.append("No thick wall lines were found in the picture.")
    return grey, dark, t, notes


def squareness(dark: np.ndarray, t: float) -> float:
    """How much of the wall length runs straight across or straight up the page (1.0 = all of it)."""
    k = max(3, int(round(0.3 * t)))
    thick = cv2.morphologyEx(dark.astype(np.uint8), cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    edge = thick - cv2.erode(thick, np.ones((3, 3), np.uint8))
    lines = cv2.HoughLinesP(edge * 255, 1, math.pi / 360, threshold=int(3 * t) + 15, minLineLength=int(4 * t), maxLineGap=int(t))
    if lines is None:
        return 1.0
    square = total = 0.0
    for x0, y0, x1, y1 in lines.reshape(-1, 4):
        a = (math.degrees(math.atan2(y1 - y0, x1 - x0)) + 45) % 90 - 45
        length = math.hypot(x1 - x0, y1 - y0)
        total += length
        square += length if abs(a) <= 1.6 else 0
    return square / total if total else 1.0
