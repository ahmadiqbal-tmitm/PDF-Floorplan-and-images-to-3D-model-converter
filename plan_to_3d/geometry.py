"""From wall rectangles to a house map.

Both readers (the PDF one and the picture one) hand over the same simple things, in their own units with y
running down the page:

  walls   rectangles (x0, y0, x1, y1) that are solid wall
  thin    thin straight lines (x0, y0, x1, y1): window lines, door leaves, furniture
  labels  words on the plan (text, x, y)

Everything here is plain geometry: put each wall on its centre line, join the corners, find the gaps (a door,
or a window when thin lines run across the gap), close the gaps, and whatever is fenced in is a room.
Only walls that run straight across or straight up the page are understood in this first version.
"""
from __future__ import annotations

import re
import statistics
from collections import deque
from dataclasses import dataclass, field

DOOR_M = (0.55, 3.2)        # a gap in a wall this wide (metres) is a door or an open doorway
TYPICAL_DOOR_M = 0.85       # used only to guess the size of the home when nobody has told us
MIN_ROOM_M2 = 1.0

KINDS = (("bath", "bath"), ("shower", "bath"), ("wc", "bath"), ("toilet", "bath"), ("bed", "bed"),
         ("kitchen", "kitchen"), ("living", "living"), ("lounge", "living"), ("dining", "living"),
         ("balcony", "outdoor"), ("terrace", "outdoor"), ("garden", "outdoor"), ("patio", "outdoor"),
         ("study", "office"), ("office", "office"))


@dataclass
class Seg:
    """A wall on its centre line. `c` is the line (y for a wall across the page, x for one up the page)."""
    c: float
    a: float
    b: float
    th: float


@dataclass
class Found:
    walls_h: dict = field(default_factory=dict)     # line -> list of [a, b] with gaps closed
    walls_v: dict = field(default_factory=dict)
    doors: list = field(default_factory=list)       # (x, y, width, across?)
    windows: list = field(default_factory=list)
    thickness: float = 0.0
    notes: list = field(default_factory=list)


def _cluster(segs: list[Seg], tol: float) -> None:
    """Walls that are nearly on the same line are put on exactly the same line."""
    segs.sort(key=lambda s: s.c)
    group: list[Seg] = []

    def settle():
        total = sum(s.b - s.a for s in group) or 1.0
        c = sum(s.c * (s.b - s.a) for s in group) / total
        for s in group:
            s.c = c

    for s in segs:
        if group and s.c - group[-1].c > tol:
            settle()
            group = []
        group.append(s)
    if group:
        settle()


def _join(segs: list[Seg], others: list[Seg], t: float) -> None:
    """A wall that stops at (or just inside, or just past) a crossing wall ends on that wall's centre line."""
    for s in segs:
        for end in ("a", "b"):
            v, best = getattr(s, end), None
            for o in others:
                if o.a - o.th <= s.c <= o.b + o.th:
                    d = abs(v - o.c)
                    if d <= 0.5 * o.th + 0.7 * t and (best is None or d < best[0]):
                        best = (d, o.c)
            if best:
                setattr(s, end, best[1])


def _merge(segs: list[Seg], t: float) -> dict:
    lines: dict[float, list] = {}
    for s in sorted(segs, key=lambda s: (s.c, s.a)):
        if s.b - s.a <= 0:
            continue
        runs = lines.setdefault(s.c, [])
        if runs and s.a <= runs[-1][1] + 0.3 * t:
            runs[-1][1] = max(runs[-1][1], s.b)
            runs[-1][2] = max(runs[-1][2], s.th)
        else:
            runs.append([s.a, s.b, s.th])
    return lines


def _posts(c: float, cross: dict) -> list[float]:
    """Where crossing walls meet the line `c`."""
    return sorted(x for x, runs in cross.items() if any(a - 1e-6 <= c <= b + 1e-6 for a, b, _ in runs))


def _window(thin, across: bool, c: float, a: float, b: float, reach: float) -> bool:
    """Is there a thin line running along the wall, right across this gap? Then it is a window, not a door."""
    for x0, y0, x1, y1 in thin:
        if across:
            lo, hi, off, flat = min(x0, x1), max(x0, x1), (y0 + y1) / 2, abs(y1 - y0) <= abs(x1 - x0)
        else:
            lo, hi, off, flat = min(y0, y1), max(y0, y1), (x0 + x1) / 2, abs(x1 - x0) <= abs(y1 - y0)
        if flat and abs(off - c) <= reach and min(hi, b) - max(lo, a) >= 0.7 * (b - a):
            return True
    return False


def find_walls(walls, thin, metres_per_unit: float | None = None) -> tuple[Found, float]:
    """Centre lines, doors and windows. Returns what was found and the scale (guessed from the doors if not given)."""
    out = Found()
    if not walls:
        out.notes.append("No walls were found.")
        return out, metres_per_unit or 1.0
    ths = sorted(min(x1 - x0, y1 - y0) for x0, y0, x1, y1 in walls)
    t = out.thickness = ths[len(ths) // 2]
    hs, vs = [], []
    for x0, y0, x1, y1 in walls:
        w, h = x1 - x0, y1 - y0
        if max(w, h) < 1.5 * t:
            continue                                    # a pillar or a blob, not a wall
        (hs if w >= h else vs).append(Seg((y0 + y1) / 2, x0, x1, h) if w >= h else Seg((x0 + x1) / 2, y0, y1, w))
    _cluster(hs, 0.6 * t)
    _cluster(vs, 0.6 * t)
    before_h = [Seg(s.c, s.a, s.b, s.th) for s in hs]
    _join(hs, vs, t)
    _join(vs, before_h, t)
    lines_h, lines_v = _merge(hs, t), _merge(vs, t)

    def gaps(lines, cross, across):
        found = []
        for c, runs in lines.items():
            posts = _posts(c, cross)
            for i, (a, b, th) in enumerate(runs):
                free_end = not any(abs(b - p) < 1e-6 for p in posts)
                nxt = runs[i + 1] if i + 1 < len(runs) else None
                post = next((p for p in posts if p > b + 1e-6), None)
                if nxt and (post is None or nxt[0] <= post + 1e-6):
                    if free_end or not any(abs(nxt[0] - p) < 1e-6 for p in posts):
                        found.append((c, b, nxt[0], th, across, i, "wall"))
                elif post is not None and free_end:
                    found.append((c, b, post, th, across, i, "post"))
                if i == 0:                              # and before the first piece of wall on this line
                    first = [p for p in posts if p < a - 1e-6]
                    if first and not any(abs(a - p) < 1e-6 for p in posts):
                        found.append((c, first[-1], a, th, across, -1, "post"))
        return found

    every = gaps(lines_h, lines_v, True) + gaps(lines_v, lines_h, False)
    is_window = [_window(thin, across, c, a, b, 0.5 * th + 0.4 * t) for c, a, b, th, across, _, _ in every]
    scale = metres_per_unit
    if not scale:                                       # nobody told us the size: doors are about 0.85 m wide
        likely = [b - a for (c, a, b, *_), win in zip(every, is_window) if not win and 2.2 * t <= b - a <= 8 * t]
        scale = TYPICAL_DOOR_M / statistics.median(likely) if likely else 0.15 / t
    for (c, a, b, th, across, i, how), win in zip(every, is_window):
        width = (b - a) * scale
        runs = (lines_h if across else lines_v)[c]
        if win and width <= 6.0:
            out.windows.append(((a + b) / 2, c, b - a) if across else (c, (a + b) / 2, b - a))
        elif DOOR_M[0] <= width <= DOOR_M[1]:
            out.doors.append(((a + b) / 2, c, b - a) if across else (c, (a + b) / 2, b - a))
        else:
            continue
        runs.append([a, b, th])                         # close the gap, so the room behind it is fenced in
    for lines in (lines_h, lines_v):
        for c in lines:
            lines[c] = [r for r in _merge([Seg(c, a, b, th) for a, b, th in lines[c]], 0)[c]]
    out.walls_h, out.walls_v = lines_h, lines_v
    return out, scale


def _covered(runs, a, b) -> bool:
    return any(lo - 1e-6 <= a and b <= hi + 1e-6 for lo, hi, _ in runs)


def find_rooms(found: Found, min_area: float, min_side: float) -> list[list[list[float]]]:
    """Lay a grid through every wall line and wall end; the boxes not reachable from outside are rooms."""
    def ticks(own, cross):
        vals = sorted(set(own) | {v for runs in cross.values() for a, b, _ in runs for v in (a, b)})
        keep = []
        for v in vals:
            if not keep or v - keep[-1] > 1e-6:
                keep.append(v)
        return keep

    xs, ys = ticks(found.walls_v, found.walls_h), ticks(found.walls_h, found.walls_v)
    if len(xs) < 2 or len(ys) < 2:
        return []
    pad = 10 * max(found.thickness, 1e-6)
    xs, ys = [xs[0] - pad] + xs + [xs[-1] + pad], [ys[0] - pad] + ys + [ys[-1] + pad]
    nx, ny = len(xs) - 1, len(ys) - 1
    hrun = {round(c, 6): r for c, r in found.walls_h.items()}
    vrun = {round(c, 6): r for c, r in found.walls_v.items()}
    wall_above = [[_covered(hrun.get(round(ys[j], 6), ()), xs[i], xs[i + 1]) for i in range(nx)] for j in range(ny + 1)]
    wall_left = [[_covered(vrun.get(round(xs[i], 6), ()), ys[j], ys[j + 1]) for j in range(ny)] for i in range(nx + 1)]
    part = [[-1] * nx for _ in range(ny)]
    count = 0
    for j0 in range(ny):
        for i0 in range(nx):
            if part[j0][i0] >= 0:
                continue
            part[j0][i0] = count
            todo = deque([(i0, j0)])
            while todo:
                i, j = todo.popleft()
                for di, dj, blocked in ((1, 0, wall_left[i + 1][j]), (-1, 0, wall_left[i][j]),
                                        (0, 1, wall_above[j + 1][i]), (0, -1, wall_above[j][i])):
                    p, q = i + di, j + dj
                    if not blocked and 0 <= p < nx and 0 <= q < ny and part[q][p] < 0:
                        part[q][p] = count
                        todo.append((p, q))
            count += 1
    outside = part[0][0]
    rooms = []
    for k in range(count):
        if k == outside:
            continue
        cells = [(i, j) for j in range(ny) for i in range(nx) if part[j][i] == k]
        area = sum((xs[i + 1] - xs[i]) * (ys[j + 1] - ys[j]) for i, j in cells)
        wide = max(xs[i + 1] for i, _ in cells) - min(xs[i] for i, _ in cells)
        tall = max(ys[j + 1] for _, j in cells) - min(ys[j] for _, j in cells)
        if area < min_area or min(wide, tall) < min_side:
            continue
        rooms.append(_outline(set(cells), xs, ys))
    return rooms


def _outline(cells: set, xs, ys) -> list[list[float]]:
    """Walk round the outside edge of a group of grid boxes."""
    nxt: dict = {}
    for i, j in cells:
        for a, b, other in (((i, j), (i + 1, j), (i, j - 1)), ((i + 1, j), (i + 1, j + 1), (i + 1, j)),
                            ((i + 1, j + 1), (i, j + 1), (i, j + 1)), ((i, j + 1), (i, j), (i - 1, j))):
            if other not in cells:
                nxt.setdefault(a, []).append(b)
    loops = []
    while nxt:
        start = next(iter(nxt))
        loop, at = [start], start
        while True:
            ends = nxt[at]
            to = ends.pop()
            if not ends:
                del nxt[at]
            if to == start:
                break
            loop.append(to)
            at = to
        loops.append(loop)

    def area(loop):
        return abs(sum(xs[a[0]] * ys[b[1]] - xs[b[0]] * ys[a[1]] for a, b in zip(loop, loop[1:] + loop[:1]))) / 2

    loop = max(loops, key=area)
    pts = []
    for k, p in enumerate(loop):                        # drop points in the middle of a straight side
        a, b = loop[k - 1], loop[(k + 1) % len(loop)]
        if (a[0] == p[0] == b[0]) or (a[1] == p[1] == b[1]):
            continue
        pts.append([xs[p[0]], ys[p[1]]])
    return pts


def inside(pt, outline) -> bool:
    x, y = pt
    hit = False
    for (x1, y1), (x2, y2) in zip(outline, outline[1:] + outline[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def area_of(outline) -> float:
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(outline, outline[1:] + outline[:1]))) / 2


def kind_of(name: str) -> str:
    low = name.lower()
    return next((kind for word, kind in KINDS if word in low), "hall" if "hall" in low or "corridor" in low else "room")


def clean_name(text: str) -> str:
    return re.sub(r"^[^A-Za-z0-9]+|[^A-Za-z0-9.)]+$", "", " ".join(text.split())).title()


def is_name(text: str) -> bool:
    """A room name, not a measurement, a scale or a title."""
    text = text.strip()
    return bool(re.search(r"[A-Za-z]{3,}", text)) and not re.search(r"\d\s*(m|mm|cm|ft)\b|1\s*:\s*\d|m2|m²|scale|plan", text, re.I)


def build_map(walls, thin, labels, metres_per_unit: float | None = None, scale_from: str = "") -> dict:
    """The whole step: wall rectangles in, a house map (metres, starting at 0,0) out."""
    found, scale = find_walls(walls, thin, metres_per_unit)
    t = found.thickness
    outlines = find_rooms(found, MIN_ROOM_M2 / (scale * scale), 2.5 * t) if walls else []
    if not metres_per_unit and outlines:                 # are there measurements written round the plan?
        from . import sizes
        written = sizes.from_dimensions(labels, outlines, wall=t)
        if written:
            metres_per_unit, scale_from = 1 / written[0], f"{written[1]} measurements written on the plan"
            found, scale = find_walls(walls, thin, metres_per_unit)
            outlines = find_rooms(found, MIN_ROOM_M2 / (scale * scale), 2.5 * t)
    x0 = min((x for x0, _, _, _ in walls for x in (x0,)), default=0.0)
    y0 = min((y for _, y0, _, _ in walls for y in (y0,)), default=0.0)

    def m(x, y):
        return [round((x - x0) * scale, 2), round((y - y0) * scale, 2)]

    rooms, check = [], list(found.notes)
    outlines.sort(key=lambda o: (min(p[1] for p in o), min(p[0] for p in o)))
    for n, o in enumerate(outlines, 1):
        names = [(tx, x, y) for tx, x, y in labels if is_name(tx) and inside((x, y), o)]
        cx, cy = sum(p[0] for p in o) / len(o), sum(p[1] for p in o) / len(o)
        names.sort(key=lambda l: (l[1] - cx) ** 2 + (l[2] - cy) ** 2)
        name = clean_name(names[0][0]) if names else f"Room {n}"
        rooms.append({"id": n, "name": name, "kind": kind_of(name), "outline": [m(*p) for p in o],
                      "area_m2": round(area_of(o) * scale * scale, 1), "voice_spot": False})
    if not metres_per_unit:
        scale_from = "a guess: doors are usually about 0.85 m wide" if found.doors else "a guess: no doors were found"
        check.append("The size of the home is a guess. Give one real measurement to set it.")
    unnamed = [r["name"] for r in rooms if r["name"].startswith("Room ")]
    if unnamed:
        check.append(f"{len(unnamed)} of {len(rooms)} rooms have no name yet.")
    if not rooms:
        check.append("No closed rooms were found.")
    doors = [{"at": m(x, y), "width": round(w * scale, 2), "kind": "door"} for x, y, w in found.doors]
    windows = [{"at": m(x, y), "width": round(w * scale, 2)} for x, y, w in found.windows]
    xs = [x for _, _, x, _ in walls] or [0.0]
    ys = [y for _, _, _, y in walls] or [0.0]
    return {"wall_height": 2.7, "rooms": rooms, "openings": doors, "windows": windows, "furniture": [], "devices": [],
            "reading": {"scale_from": scale_from, "metres_per_unit": scale, "origin": [x0, y0],
                        "size_m": [round((max(xs) - x0) * scale, 2), round((max(ys) - y0) * scale, 2)],
                        "wall_thickness_m": round(t * scale, 2), "check": check}}
