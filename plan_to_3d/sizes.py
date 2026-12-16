"""Work out the size of a home from the measurements written round its plan ("4.20", "3.65", ...).

No single number is trusted. Each number written outside the plan could measure the gap between any two wall
corners it sits between, and each such guess implies a scale. When several different numbers imply the same
scale, that scale is taken; otherwise the plan is treated as having no readable measurements.
"""
from __future__ import annotations

import re

NUMBER = re.compile(r"^\d{1,2}[.,]\d{1,2}$")


def _inside(pt, outline) -> bool:
    x, y = pt
    hit = False
    for (x1, y1), (x2, y2) in zip(outline, outline[1:] + outline[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def _silhouette(outlines):
    """The corners of the outside edge of the whole home, and the points where inside walls meet that edge:
    measurements round a plan run between these."""
    import cv2
    import numpy as np
    pts = np.array([p for o in outlines for p in o], float)
    if len(pts) < 4:
        return []
    lo, span = pts.min(axis=0), max(np.ptp(pts, axis=0).max(), 1e-9)
    k = 1500 / span
    canvas = np.zeros((int(np.ptp(pts[:, 1]) * k) + 40, int(np.ptp(pts[:, 0]) * k) + 40), np.uint8)
    for o in outlines:
        cv2.fillPoly(canvas, [np.round((np.array(o, float) - lo) * k + 20).astype(np.int32)], 1)
    canvas = cv2.morphologyEx(canvas, cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))       # the walls between rooms
    found, _ = cv2.findContours(canvas, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not found:
        return []
    rim = max(found, key=cv2.contourArea)
    edge = cv2.approxPolyDP(rim, 8, True).reshape(-1, 2)
    corners = [list((q - 20) / k + lo) for q in edge]
    for p in pts:                                        # and where a wall between two rooms meets the outside edge
        q = (p - lo) * k + 20
        if abs(cv2.pointPolygonTest(rim, (float(q[0]), float(q[1])), True)) <= 14:
            corners.append(list(p))
    return corners


def from_dimensions(labels, outlines, least: int = 3, wall: float = 0.0):
    """labels: (text, x, y); outlines: room outlines along the middle of the walls, same units; wall: how thick
    the walls are (measurements run to the outside face, half a wall further at each end). Returns (units per metre, how many written
    measurements agree) or None."""
    pts = _silhouette(outlines)
    if len(pts) < 4:
        return None
    xs, ys = sorted({round(p[0], 1) for p in pts}), sorted({round(p[1], 1) for p in pts})
    x0, x1, y0, y1 = xs[0], xs[-1], ys[0], ys[-1]
    edge = 0.04 * max(x1 - x0, y1 - y0)
    votes = []
    rows: dict[tuple, float] = {}                           # measurements written in one line add up along a side
    for n, (text, x, y) in enumerate(labels):
        text = text.strip()
        if not NUMBER.match(text):
            continue
        value = float(text.replace(",", "."))
        if not 2.0 <= value <= 60:                         # short ones are too easily thrown by a wall's thickness
            continue
        if any(_inside((x, y), o) for o in outlines):
            continue                                     # written inside a room: not a measurement of the outside
        over, beside = y < y0 + edge or y > y1 - edge, x < x0 + edge or x > x1 - edge
        if over != beside:                               # clearly above, below or beside the plan
            above_below = over
        else:                                            # in a corner or a notch: go by which way it is written
            across = getattr(labels[n], "across", None)
            if across is None:
                continue
            above_below = across
        ticks, at = (xs, x) if above_below else (ys, y)
        line = (above_below, round((y if above_below else x) / (0.75 * edge)))
        rows[line] = rows.get(line, 0.0) + value
        for i, a in enumerate(ticks):
            for b in ticks[i + 1:]:
                if b - a > edge and abs((a + b) / 2 - at) <= 0.2 * (b - a):   # a measurement is written at the middle of what it measures
                    votes.append(((b - a + wall) / value, n))
    if not votes:
        return None
    # The home cannot be narrower than a line of measurements written along it: that caps the scale.
    cap = min(((x1 - x0 if across else y1 - y0) + wall) / total * 1.03 for (across, _), total in rows.items())
    votes = sorted(v for v in votes if v[0] <= cap)
    best = (0, 0.0)
    for i, (scale, _) in enumerate(votes):
        agree = {n for s, n in votes[i:] if s <= scale * 1.04}
        if len(agree) > best[0]:
            inside = [s for s, _ in votes[i:] if s <= scale * 1.04]
            best = (len(agree), inside[len(inside) // 2])
    return (best[1], best[0]) if best[0] >= least else None
