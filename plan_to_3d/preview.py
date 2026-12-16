"""A picture of what was found, to check by eye: rooms tinted, walls dark, doors orange, windows blue.
When the map was read from a picture, the result is drawn on top of that picture so mistakes are easy to see."""
from __future__ import annotations

import math

import cv2
import numpy as np

TINTS = [(214, 235, 250), (220, 245, 225), (250, 232, 214), (240, 222, 245), (215, 245, 245), (245, 240, 215)]


def _middle(outline):
    a = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(outline, outline[1:] + outline[:1]):
        k = x1 * y2 - x2 * y1
        a, cx, cy = a + k, cx + (x1 + x2) * k, cy + (y1 + y2) * k
    if abs(a) < 1e-9:
        return outline[0]
    return [cx / (3 * a), cy / (3 * a)]


def _wall_direction(at, rooms):
    """The direction of the wall an opening sits on: the nearest side of any room."""
    best = (1e9, (1.0, 0.0))
    for room in rooms:
        o = room["outline"]
        for a, b in zip(o, o[1:] + o[:1]):
            dx, dy = b[0] - a[0], b[1] - a[1]
            length = math.hypot(dx, dy)
            if length < 0.05:
                continue
            s = max(0.0, min(1.0, ((at[0] - a[0]) * dx + (at[1] - a[1]) * dy) / length ** 2))
            d = math.hypot(at[0] - a[0] - s * dx, at[1] - a[1] - s * dy)
            if d < best[0]:
                best = (d, (dx / length, dy / length))
    return best[1]


def draw(m: dict, grey=None) -> np.ndarray:
    r = m["reading"]
    over = grey is not None and "metres_per_unit" in r and not r.get("route", "") == "the PDF's own lines"
    if over:
        img = cv2.cvtColor(cv2.addWeighted(grey, 0.6, np.full_like(grey, 255), 0.4, 0), cv2.COLOR_GRAY2BGR)
        k, (ox, oy) = 1 / r["metres_per_unit"], r["origin"]
    else:
        every = [q for room in m["rooms"] for q in room["outline"]] or [[0, 0], [1, 1]]
        lo = [min(q[0] for q in every), min(q[1] for q in every)]
        hi = [max(q[0] for q in every), max(q[1] for q in every)]
        k = 1000 / max(hi[0] - lo[0], hi[1] - lo[1], 1.0)
        ox, oy = 60 - lo[0] * k, 60 - lo[1] * k
        img = np.full((int((hi[1] - lo[1]) * k) + 120, int((hi[0] - lo[0]) * k) + 120, 3), 255, np.uint8)

    back = -math.radians(r.get("turned_deg", 0)) if over else 0.0

    def p(pt):
        x, y = pt[0] * math.cos(back) - pt[1] * math.sin(back), pt[0] * math.sin(back) + pt[1] * math.cos(back)
        return int(round(ox + x * k)), int(round(oy + y * k))

    for n, room in enumerate(m["rooms"]):
        cv2.fillPoly(img, [np.array([p(q) for q in room["outline"]], np.int32)], TINTS[n % len(TINTS)])
    for room in m["rooms"]:
        cv2.polylines(img, [np.array([p(q) for q in room["outline"]], np.int32)], True, (60, 50, 45), 4)
    for o in m["openings"] + m.get("windows", []):
        colour = (30, 140, 255) if o.get("kind") == "door" else (230, 150, 40)
        ux, uy = _wall_direction(o["at"], m["rooms"])
        half = o["width"] / 2
        cv2.line(img, p([o["at"][0] - ux * half, o["at"][1] - uy * half]), p([o["at"][0] + ux * half, o["at"][1] + uy * half]), colour, 7)
    for room in m["rooms"]:
        x, y = p(_middle(room["outline"]))
        for dy, text in ((0, room["name"]), (22, f"{room['area_m2']} m2")):
            (tw, _), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 2)
            cv2.putText(img, text, (x - tw // 2, y + dy), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (40, 40, 40), 2, cv2.LINE_AA)
    return img


def save(m: dict, path: str, grey=None) -> None:
    ok, data = cv2.imencode("." + str(path).rsplit(".", 1)[-1], draw(m, grey))
    data.tofile(str(path))
