"""Find the plan without being told: where it sits on a larger sheet, and which way up it is.

A family only uploads files. So before a file is read properly, the likely places for the plan are worked out
(the part of the sheet tinted to mark one home; each picture pasted into the sheet; the whole page), each is
read quickly, and the one that looks most like a home with doors wins. Which way up it is comes from the words
on it: typed words in a PDF say so directly, and otherwise the words are read at each quarter turn.
"""
from __future__ import annotations

import re

import numpy as np

WORDS = set("""bed bedroom room bath bathroom kitchen living dining family store storage corridor lobby entrance service
laundry maid dressing terrace wc hall hallway study office balcony garage master covered open utility toilet lounge guest
closet pantry shower nursery den porch patio garden stairs landing cloakroom ensuite playroom""".split())


def places(path: str) -> list:
    """Where on a PDF page the plan may be: (crop or None, why), likeliest first. Crops are fractions of the page."""
    from . import pens
    got = pens.parsed(path)
    pw, ph = got["size"]
    out = []
    pts = [p for shape in got["tinted"] for p in shape]
    if pts:
        x0, y0 = max(0.0, min(p[0] for p in pts) / pw - 0.02), max(0.0, min(p[1] for p in pts) / ph - 0.02)
        x1, y1 = min(1.0, max(p[0] for p in pts) / pw + 0.02), min(1.0, max(p[1] for p in pts) / ph + 0.02)
        if 0.03 <= (x1 - x0) * (y1 - y0) <= 0.7:
            out.append(((x0, y0, x1, y1), "the part of the sheet tinted to mark one home"))
    out.append((None, "the whole page"))
    pictures = sorted(got["pictures"], key=lambda b: -(b[2] - b[0]) * (b[3] - b[1]))
    for b in pictures[:3]:
        if (b[2] - b[0]) * (b[3] - b[1]) >= 0.04:
            out.append((tuple(max(0.0, min(1.0, v)) for v in b), "a picture pasted into the sheet"))
    return out


def tighten(grey: np.ndarray, fills_less_than: float = 0.85):
    """Where in a picture the drawing itself is: the box round the biggest connected piece of line work (a
    plan's walls all join up, and its measurements sit close by), as fractions of the picture. None if the
    drawing already fills most of the picture (more than `fills_less_than` of it)."""
    import cv2
    from . import picture
    small = picture.shrink(grey)
    dark = picture.ink(small).astype(np.uint8)
    reach = max(5, int(0.012 * max(dark.shape))) | 1
    joined = cv2.dilate(dark, np.ones((reach, reach), np.uint8))
    n, _, stats, _ = cv2.connectedComponentsWithStats(joined, connectivity=8)
    if n < 2:
        return None
    k = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    x, y, w, h = (int(stats[k, i]) for i in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
    H, W = dark.shape
    pad = 0.03
    box = (max(0.0, x / W - pad), max(0.0, y / H - pad), min(1.0, (x + w) / W + pad), min(1.0, (y + h) / H + pad))
    return box if (box[2] - box[0]) * (box[3] - box[1]) < fills_less_than else None


def typed_turn(path: str):
    """Quarter turns to the left that set the typed words of a PDF upright, or None if they do not say."""
    from . import pens
    ways = pens.parsed(path)["ways"]
    if len(ways) < 2:
        return None
    for way, turn in (("ttb", 1), ("btt", 3), ("rtl", 2)):
        if ways.count(way) >= 0.6 * len(ways):
            return turn
    return 0 if ways.count("ltr") >= 0.6 * len(ways) and len(ways) >= 6 else None


def read_turn(grey: np.ndarray):
    """Which way the words on the picture run says which way up it is. Returns (quarter turns to the left that
    set it upright, sure). (0, True) when there is nothing to go by."""
    from . import names
    if names.helper() is None:
        return 0, True
    votes = [0.0, 0.0, 0.0, 0.0]
    for word in names.read(grey):
        letters = len(re.findall(r"[A-Za-z]", word[0]))
        if letters >= 3:
            # words running down the page want a quarter turn to the left; up the page, three; upside down, two
            votes[int(round(word.angle / 90)) % 4] += letters
    if sum(votes) < 6:
        return 0, True
    best = int(np.argmax(votes))
    return best, votes[best] >= 0.6 * sum(votes)


def looks_like_a_home(m: dict) -> float:
    """A score for choosing between readings: rooms count, but only when there are doors between them (the boxes
    of a table, or the plots on a site map, are closed shapes with no doors)."""
    rooms, doors = len(m["rooms"]), len(m["openings"])
    return rooms if doors >= max(1, rooms / 6) else 0.2 * rooms


def main_building(m: dict) -> int:
    """Keep the group of rooms that touch each other and cover the most floor; drop stray shapes elsewhere on the
    sheet (a parking bay drawn beside the plan, a key, a logo). Returns how many were dropped."""
    rooms = m["rooms"]
    if len(rooms) < 2:
        return 0
    boxes = [(min(p[0] for p in r["outline"]), min(p[1] for p in r["outline"]), max(p[0] for p in r["outline"]), max(p[1] for p in r["outline"])) for r in rooms]
    span = max(max(b[2] for b in boxes) - min(b[0] for b in boxes), max(b[3] for b in boxes) - min(b[1] for b in boxes))
    near = max(0.6, 0.02 * span)
    group = list(range(len(rooms)))

    def root(i):
        while group[i] != i:
            group[i] = group[group[i]]
            i = group[i]
        return i

    for i, a in enumerate(boxes):
        for j in range(i + 1, len(boxes)):
            b = boxes[j]
            if a[0] - near <= b[2] and b[0] - near <= a[2] and a[1] - near <= b[3] and b[1] - near <= a[3]:
                group[root(i)] = root(j)
    area: dict[int, float] = {}
    for i, r in enumerate(rooms):
        area[root(i)] = area.get(root(i), 0.0) + r["area_m2"]
    keep = max(area, key=area.get)
    kept = [r for i, r in enumerate(rooms) if root(i) == keep]
    dropped = len(rooms) - len(kept)
    if dropped:
        x0, y0 = min(b[0] for i, b in enumerate(boxes) if root(i) == keep), min(b[1] for i, b in enumerate(boxes) if root(i) == keep)
        x1, y1 = max(b[2] for i, b in enumerate(boxes) if root(i) == keep), max(b[3] for i, b in enumerate(boxes) if root(i) == keep)
        m["rooms"] = kept
        for key in ("openings", "windows"):
            m[key] = [o for o in m.get(key, []) if x0 - near <= o["at"][0] <= x1 + near and y0 - near <= o["at"][1] <= y1 + near]
        for n, r in enumerate(m["rooms"], 1):
            r["id"] = n
    return dropped
