"""Rooms from a picture whose walls run at any angle (a home on a curved street, a wedge-shaped flat, a
plan drawn at a slant). Slower and a little rougher than the square-wall reader in geometry.py, but it does
not need the walls to line up with the page.

The idea: make a solid mask of everything that is wall; close each doorway by pushing every wall end
straight on until it meets wall again; then every patch of floor that is fenced in is a room.
"""
from __future__ import annotations

import math

import cv2
import numpy as np

from . import geometry, sizes

MAX_WINDOW_M = 4.5        # glass along a wall: closed whatever its width, as long as lines are drawn across the gap
SURE_DOOR_M = 0.95        # a gap up to this wide between a wall end and any wall is taken as a doorway
MAX_DOOR_M = 1.5          # a wider gap only counts when two wall ends face each other across it


def _line(length: int, angle: float) -> np.ndarray:
    n = int(length) | 1
    k, c = np.zeros((n, n), np.uint8), n // 2
    dx, dy = math.cos(angle) * c, math.sin(angle) * c
    cv2.line(k, (int(round(c - dx)), int(round(c - dy))), (int(round(c + dx)), int(round(c + dy))), 1, 1)
    return k


def wall_mask(dark: np.ndarray, t: float, clean: bool = False) -> np.ndarray:
    """Only what is drawn about as thick as a wall, and long enough to be one. `clean` says the picture holds
    nothing but walls (a PDF's wall pen drawn alone): then every line counts, however thin."""
    if clean:
        thick, least = dark.astype(np.uint8), 2 * t
    else:
        k = max(3, int(round(0.45 * t)))
        thick = cv2.morphologyEx(dark.astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
        least = 5 * t
    n, lab, stats, _ = cv2.connectedComponentsWithStats(thick, connectivity=8)
    small = [i for i in range(1, n) if max(stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT]) < least]
    thick[np.isin(lab, small)] = 0
    return thick


def wall_angles(walls: np.ndarray, t: float, most: int = 6) -> list[float]:
    """The few directions the walls run in (radians, 0 = across the page)."""
    edge = walls - cv2.erode(walls, np.ones((3, 3), np.uint8))
    lines = cv2.HoughLinesP(edge * 255, 1, math.pi / 360, threshold=int(3 * t) + 15, minLineLength=int(4 * t), maxLineGap=int(t))
    if lines is None:
        return [0.0, math.pi / 2]
    hist = np.zeros(180)
    for x0, y0, x1, y1 in lines.reshape(-1, 4):
        a = math.degrees(math.atan2(y1 - y0, x1 - x0)) % 180
        hist[int(round(a)) % 180] += math.hypot(x1 - x0, y1 - y0)
    smooth = sum(np.roll(hist, s) * w for s, w in ((-1, 0.5), (0, 1.0), (1, 0.5)))
    picks = []
    for a in np.argsort(smooth)[::-1]:
        if smooth[a] < 0.06 * smooth.max() or len(picks) >= most:
            break
        if all(min(abs(a - p), 180 - abs(a - p)) >= 4 for p in picks):
            picks.append(int(a))
    out = []
    for a in picks:                                     # the exact angle: the length-weighted middle of the peak
        near = [(b, hist[b % 180]) for b in range(a - 1, a + 2)]
        out.append(math.radians(sum(b * w for b, w in near) / max(sum(w for _, w in near), 1e-9)))
    return out


def close_doorways(walls: np.ndarray, ink: np.ndarray, t: float, reach: int, angles: list[float], only_lined: bool = False,
                   sure: float | None = None):
    """Push the middle of each wall end straight on, up to `reach` pixels. Where it meets wall again there was
    a doorway (or a window, if lines are drawn across the gap). Returns the bridges and the doors found."""
    pad = reach + int(2 * t) + 3                         # room round the edge, so the edge never passes for a wall
    walls = cv2.copyMakeBorder(walls, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0)
    ink = cv2.copyMakeBorder(ink.astype(np.uint8), pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0) > 0
    bridges = np.zeros_like(walls)
    doors, windows = [], []
    along_len = max(5, int(round(2.5 * t)))
    fat_r = max(1, int(round(0.35 * t)))
    fat = cv2.dilate(walls, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * fat_r + 1, 2 * fat_r + 1)))
    depth = cv2.distanceTransform(walls, cv2.DIST_L2, 3)
    ridge = ((depth >= cv2.dilate(depth, np.ones((3, 3), np.uint8)) - 0.01) & (depth >= 0.15 * t) & (depth <= 1.1 * t)).astype(np.uint8)
    brush = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * fat_r + 3, 2 * fat_r + 3))
    h, w = walls.shape
    for angle in angles:
        along = cv2.morphologyEx(walls, cv2.MORPH_OPEN, _line(along_len, angle))        # walls running this way
        long_run = cv2.morphologyEx(walls, cv2.MORPH_OPEN, _line(2 * along_len, angle))    # thick walls must run further
        middle = ridge & np.where(depth <= 0.6 * t, along, long_run)
        if not middle.any():
            continue
        rays = cv2.dilate(middle, _line(2 * reach + 1, angle)) & (1 - fat)
        further = cv2.dilate(middle, _line(2 * (reach + int(2 * t)) + 1, angle)) & (1 - fat)
        n, lab, stats, cents = cv2.connectedComponentsWithStats(rays, connectivity=8)
        if n < 2:
            continue
        ys, xs = np.nonzero(lab)
        ids = lab[ys, xs]
        proj = xs * math.cos(angle) + ys * math.sin(angle)
        lo, hi = np.full(n, np.inf), np.full(n, -np.inf)
        np.minimum.at(lo, ids, proj)
        np.maximum.at(hi, ids, proj)
        touch = np.zeros(n, bool)
        near_wall = (cv2.dilate(along, brush) > 0)[ys, xs]            # ray pixels right next to a wall running this way
        touch[np.unique(ids[near_wall])] = True
        lo_c, hi_c = np.full(n, np.inf), np.full(n, -np.inf)
        np.minimum.at(lo_c, ids[near_wall], proj[near_wall])
        np.maximum.at(hi_c, ids[near_wall], proj[near_wall])
        both_ends = (hi_c - lo_c) >= 0.6 * (hi - lo)                  # such a wall at each end: two wall ends facing each other
        # Would it go on if pushed further? Then it met nothing: it is a wall end, not a doorway.
        n2, lab2 = cv2.connectedComponents(further, connectivity=8)
        ys2, xs2 = np.nonzero(lab2)
        ids2 = lab2[ys2, xs2]
        proj2 = xs2 * math.cos(angle) + ys2 * math.sin(angle)
        lo2, hi2 = np.full(n2, np.inf), np.full(n2, -np.inf)
        np.minimum.at(lo2, ids2, proj2)
        np.maximum.at(hi2, ids2, proj2)
        parent = np.zeros(n, np.int64)
        parent[ids] = lab2[ys, xs]
        grows = (hi2 - lo2)[parent] > (hi - lo) + 0.5 * t
        for k in range(1, n):
            length = hi[k] - lo[k] + 1
            if not touch[k] or grows[k]:
                continue                                 # a wall end that meets nothing
            x, y, bw, bh = (int(v) for v in stats[k][:4])
            x0, y0, x1, y1 = max(0, x - fat_r - 2), max(0, y - fat_r - 2), min(w, x + bw + fat_r + 2), min(h, y + bh + fat_r + 2)
            patch = cv2.dilate((lab[y0:y1, x0:x1] == k).astype(np.uint8), brush) & (1 - walls[y0:y1, x0:x1])
            gap = length + 2 * fat_r
            lined = gap >= 2 * t and cv2.morphologyEx((ink[y0:y1, x0:x1] & patch).astype(np.uint8), cv2.MORPH_OPEN,
                                                      _line(int(0.6 * length) | 1, angle)).any()
            if only_lined and not lined:
                continue
            if sure and gap > sure and not both_ends[k] and not lined:
                continue                                 # wide, and only one wall end: more likely a corridor than a door
            bridges[y0:y1, x0:x1] |= patch
            if gap < 2 * t:
                continue                                 # a small break in a wall, not a doorway
            spot = (float(cents[k][0]) - pad, float(cents[k][1]) - pad, float(gap), angle)
            (windows if lined else doors).append(spot)

    def unique(items):
        keep = []
        for it in sorted(items, key=lambda d: -d[2]):
            if all(math.hypot(it[0] - o[0], it[1] - o[1]) > max(1.5 * t, 0.4 * o[2]) for o in keep):
                keep.append(it)
        return keep
    return bridges[pad:-pad, pad:-pad], unique(doors), unique(windows)


def _edge_angle(ang: float, angles: list[float], within: float = math.radians(25)):
    """The wall direction a side runs in (its number in `angles`), or None if it matches none."""
    if not angles:
        return None
    diffs = [abs((ang - w + math.pi / 2) % math.pi - math.pi / 2) for w in angles]
    j = int(np.argmin(diffs))
    return j if diffs[j] <= within else None


def _dev(a: float, b: float) -> float:
    """The angle between two directions, 0 to 90 degrees, in radians."""
    return abs((a - b + math.pi / 2) % math.pi - math.pi / 2)


def straighten(rooms: list[np.ndarray], angles: list[float], t: float, shortest: float) -> list[np.ndarray]:
    """Make every room straight-sided and square. Each room is given the pair of wall directions (at right
    angles to each other) that fits it best, and every side is turned to one of the two; only a long side that
    clearly follows another wall direction keeps it. Short stray sides are dropped, sides that continue each
    other are made one, and walls shared by two rooms are put on exactly the same line. Corners are then cut
    again where the straight sides cross."""
    angles = [a % math.pi for a in angles] or [0.0]
    frames = []
    for i, a in enumerate(angles):                       # pairs of directions at right angles
        j = min(range(len(angles)), key=lambda k: abs(_dev(angles[k], a) - math.pi / 2))
        if abs(_dev(angles[j], a) - math.pi / 2) > math.radians(10):
            angles.append((a + math.pi / 2) % math.pi)
            j = len(angles) - 1
        if (j, i) not in frames:
            frames.append((i, j))
    shapes = []
    for pts in rooms:
        raw = []
        n = len(pts)
        for i in range(n):
            a, b = pts[i], pts[(i + 1) % n]
            length = float(np.hypot(*(b - a)))
            if length > 1e-6:
                raw.append((math.atan2(b[1] - a[1], b[0] - a[0]) % math.pi, length, (a + b) / 2, b))
        frame = max(frames, key=lambda f: sum(ln for ang, ln, _, _ in raw if min(_dev(ang, angles[f[0]]), _dev(ang, angles[f[1]])) < math.radians(3)))
        sides = []
        for ang, length, mid, end in raw:
            j = min(frame, key=lambda k: _dev(ang, angles[k]))
            own = _edge_angle(ang, angles)
            if (own is not None and own not in frame and length >= 3 * shortest
                    and _dev(ang, angles[own]) < math.radians(2.5) < _dev(ang, angles[j])):
                j = own                                  # a long wall that really does run another way
            th = angles[j]
            sides.append({"j": j, "th": th, "off": float(-math.sin(th) * mid[0] + math.cos(th) * mid[1]), "len": length, "end": end})
        while len(sides) > 3:
            merged = False
            for i in range(len(sides)):
                e, f = sides[i], sides[(i + 1) % len(sides)]
                if e["j"] == f["j"] and abs(e["off"] - f["off"]) < 0.8 * t:
                    total = e["len"] + f["len"]
                    e.update(off=(e["off"] * e["len"] + f["off"] * f["len"]) / total, len=total, end=f["end"])
                    sides.pop((i + 1) % len(sides))
                    merged = True
                    break
            if merged:
                continue
            i = min(range(len(sides)), key=lambda k: sides[k]["len"])
            if sides[i]["len"] >= shortest:
                break
            before, after = sides[i - 1], sides[(i + 1) % len(sides)]
            if before["j"] == after["j"]:                # a small step in a wall: make it one wall
                total = before["len"] + after["len"]
                before.update(off=(before["off"] * before["len"] + after["off"] * after["len"]) / total, len=total, end=after["end"])
                for k in sorted([i, (i + 1) % len(sides)], reverse=True):
                    sides.pop(k)
            else:
                sides[i - 1]["end"] = sides[i]["end"]
                sides.pop(i)
        shapes.append(sides)
    for j in range(len(angles)):                         # walls shared by rooms: one line for all of them
        every = sorted((s for sides in shapes for s in sides if s["j"] == j), key=lambda s: s["off"])
        group = []
        for s in every + [None]:
            if s is None or (group and s["off"] - group[-1]["off"] > 0.6 * t):
                total = sum(g["len"] for g in group) or 1.0
                line = sum(g["off"] * g["len"] for g in group) / total
                for g in group:
                    g["off"] = line
                group = []
            if s is not None:
                group.append(s)
    out = []
    for sides in shapes:
        pts = []
        for i in range(len(sides)):
            e, f = sides[i], sides[(i + 1) % len(sides)]
            n1, n2 = (-math.sin(e["th"]), math.cos(e["th"])), (-math.sin(f["th"]), math.cos(f["th"]))
            det = n1[0] * n2[1] - n1[1] * n2[0]
            if abs(det) < 0.2:                           # nearly the same direction: keep the drawn corner, on both lines
                p = np.array(e["end"], float)
                for nrm, off in ((n1, e["off"]), (n2, f["off"])):
                    p = p - (p[0] * nrm[0] + p[1] * nrm[1] - off) * np.array(nrm) / 2
                pts.append(p)
            else:
                pts.append(np.array([(e["off"] * n2[1] - f["off"] * n1[1]) / det, (n1[0] * f["off"] - n2[0] * e["off"]) / det]))
        out.append(np.array(pts) if len(pts) >= 3 else np.zeros((0, 2)))
    return out


def door_swings(arcs, ink: np.ndarray, walls: np.ndarray, t: float):
    """Doors drawn as a quarter circle. `arcs` are (centre x, centre y, radius, end 1, end 2) in pixels. The door
    hangs at the centre; one end of the arc is the tip of the open door, the other is where it shuts. The shut
    side is the one with no line drawn along it. Returns the bridges that close those doorways, and the doors."""
    bridges = np.zeros_like(walls)
    doors = []
    h, w = walls.shape
    for cx, cy, r, e1, e2 in arcs:
        drawn = []
        for ex, ey in (e1, e2):
            steps = max(int(r), 2)
            xs = np.clip(np.round(np.linspace(cx, ex, steps)).astype(int), 0, w - 1)
            ys = np.clip(np.round(np.linspace(cy, ey, steps)).astype(int), 0, h - 1)
            near = cv2.dilate(ink[max(0, ys.min() - 2):ys.max() + 3, max(0, xs.min() - 2):xs.max() + 3].astype(np.uint8), np.ones((5, 5), np.uint8))
            drawn.append(float(near[ys - max(0, ys.min() - 2), xs - max(0, xs.min() - 2)].mean()))
        ex, ey = e1 if drawn[0] <= drawn[1] else e2
        if abs(drawn[0] - drawn[1]) < 0.3:
            continue                                     # cannot tell which side it shuts on
        cv2.line(bridges, (int(round(cx)), int(round(cy))), (int(round(ex)), int(round(ey))), 1, max(3, int(round(0.7 * t))))
        doors.append(((cx + ex) / 2, (cy + ey) / 2, float(r), math.atan2(ey - cy, ex - cx)))
    return bridges & (1 - walls), doors


def glazing(glass: np.ndarray, walls: np.ndarray, t: float, px_per_m: float | None):
    """Keep the runs of glass that go from one piece of wall to another. Returns them as bridges, and as windows."""
    joined = cv2.dilate(glass, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(0.8 * t) | 1, int(0.8 * t) | 1)))
    near = cv2.dilate(walls, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(1.6 * t) | 1, int(1.6 * t) | 1)))
    n, lab = cv2.connectedComponents(joined, connectivity=8)
    m, touch, _, spots = cv2.connectedComponentsWithStats(((lab > 0) & (near > 0)).astype(np.uint8), connectivity=8)
    apart = max(3 * t, 0.5 * px_per_m if px_per_m else 0)
    where: dict[int, list] = {}
    for k in range(1, m):
        x, y = spots[k]
        where.setdefault(int(lab[touch == k][0]), []).append((float(x), float(y)))
    bridges = np.zeros_like(walls)
    windows = []
    for k, pts in where.items():
        far = max(((math.hypot(p[0] - q[0], p[1] - q[1]), p, q) for p in pts for q in pts), default=(0, None, None))
        if far[0] < apart:
            continue                                     # touches the walls in one place only: not a window
        bridges[lab == k] = 1
        (x1, y1), (x2, y2) = far[1], far[2]
        windows.append(((x1 + x2) / 2, (y1 + y2) / 2, far[0], math.atan2(y2 - y1, x2 - x1)))
    return bridges & (1 - walls), windows


def read_rooms(dark: np.ndarray, t: float, px_per_m: float | None, ink: np.ndarray | None = None, arcs=None, clean: bool = False,
               glass: np.ndarray | None = None, home: np.ndarray | None = None):
    """Rooms (as straight-sided outlines in pixels), doors and windows from a black-and-white picture of the
    plan. `dark` is the walls (plus anything else drawn, unless `ink` gives the rest separately); `arcs` are
    door swings read from a PDF's own lines, when there are any."""
    walls = wall_mask(dark, t, clean)
    angles = wall_angles(walls, t)
    reach = int(round(1.06 * MAX_DOOR_M * px_per_m)) if px_per_m else int(round(8 * t))
    ink = (dark & (walls == 0)) if ink is None else (ink & (walls == 0))
    swung = np.zeros_like(walls)
    hung = []
    if arcs:
        swung, hung = door_swings(arcs, ink, walls, t)
    # With door swings to go by, a gap is only closed when two wall ends face each other across it.
    sure = 1.0 if len(hung) >= 3 else (SURE_DOOR_M * px_per_m if px_per_m else 5 * t)
    bridges, doors, windows = close_doorways(walls | swung, ink, t, reach, angles, sure=sure)
    doors = hung + [d for d in doors if all(math.hypot(d[0] - o[0], d[1] - o[1]) > max(2 * t, 0.6 * o[2]) for o in hung)]
    far = int(round(MAX_WINDOW_M * px_per_m)) if px_per_m else int(round(22 * t))
    lined, _, more = close_doorways(walls | swung, ink, t, far, angles, only_lined=True)
    bridges |= lined | swung
    windows = windows + [w for w in more if all(math.hypot(w[0] - o[0], w[1] - o[1]) > 2 * t for o in windows)]
    if glass is not None:
        panes, more = glazing(glass, walls, t, px_per_m)
        bridges |= panes
        windows = windows + [w for w in more if all(math.hypot(w[0] - o[0], w[1] - o[1]) > 2 * t for o in windows)]
    crack = int(round(1.2 * t)) | 1                       # cracks narrower than a wall is thick are not ways through
    shut = cv2.morphologyEx(walls | bridges, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (crack, crack)))
    fence = cv2.copyMakeBorder(shut, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=0)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(1 - fence, connectivity=4)
    outside = lab[0, 0]
    grow = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(t) | 1, int(t) | 1))
    smallest = (geometry.MIN_ROOM_M2 * px_per_m ** 2) if px_per_m else (3 * t) ** 2
    rooms = []
    if home is not None:
        # The sheet tints one home. Rooms outside the tint belong to someone else; tinted floor that no wall
        # fences in (a terrace behind a railing) is still part of the home, so it is kept as a room too.
        inside = cv2.copyMakeBorder(home.astype(np.uint8), 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=0)
        share = np.bincount(lab.ravel(), weights=inside.ravel().astype(float), minlength=n) / np.maximum(stats[:, cv2.CC_STAT_AREA], 1)
        fenced = np.isin(lab, [k for k in range(1, n) if k != outside and stats[k, cv2.CC_STAT_AREA] >= smallest and share[k] >= 0.5])
        edge = int(t) | 1
        loose = (inside > 0) & ~fenced & (fence == 0)
        loose = cv2.morphologyEx(loose.astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * edge + 1, 2 * edge + 1)))
        lab[~fenced] = 0
        n2, lab2, stats2, _ = cv2.connectedComponentsWithStats(loose, connectivity=4)
        for k in range(1, n2):
            if stats2[k, cv2.CC_STAT_AREA] >= 4 * smallest:
                lab[lab2 == k] = n + k
        ids = [int(v) for v in np.unique(lab) if v]
        n, outside = max(ids, default=0) + 1, -1
        stats = np.zeros((n, 5), np.int64)
        for k in ids:
            ys, xs = np.nonzero(lab == k)
            stats[k] = (xs.min(), ys.min(), xs.max() - xs.min() + 1, ys.max() - ys.min() + 1, len(xs))
    for k in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[k])
        if k == outside or area < smallest or min(w, h) < 2.5 * t:
            continue
        pad = int(t) + 2
        part = (lab[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad] == k).astype(np.uint8)
        part = cv2.dilate(part, grow)                    # out to the middle of the walls around it
        found, _ = cv2.findContours(part, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        outline = max(found, key=cv2.contourArea)
        pts = cv2.approxPolyDP(outline, 0.4 * t, True).reshape(-1, 2).astype(float)
        rooms.append(pts + (max(0, x - pad) - 2, max(0, y - pad) - 2))
    shortest = max(2.5 * t, 0.45 * px_per_m if px_per_m else 0)
    rooms = [r for r in straighten(rooms, angles, t, shortest) if len(r) >= 3 and geometry.area_of([list(p) for p in r]) >= smallest]
    return rooms, doors, windows, walls, angles


def _on_wall(pt, rooms, reach: float):
    """Move a door onto the nearest wall line. None if no room's wall is near (it belongs to nothing we kept)."""
    best = (reach, None)
    for pts in rooms:
        for a, b in zip(pts, np.roll(pts, -1, axis=0)):
            d = b - a
            length2 = float(d @ d)
            if length2 < 1e-9:
                continue
            s = min(1.0, max(0.0, float((np.array(pt) - a) @ d) / length2))
            q = a + s * d
            dist = float(np.hypot(*(q - pt)))
            if dist < best[0]:
                best = (dist, (float(q[0]), float(q[1])))
    return best[1]


def build_map(dark: np.ndarray, t: float, labels, px_per_m: float | None = None, scale_from: str = "",
              ink: np.ndarray | None = None, arcs=None, clean: bool = False, glass: np.ndarray | None = None,
              home: np.ndarray | None = None) -> dict:
    rooms, doors, windows, walls, angles = read_rooms(dark, t, px_per_m, ink, arcs, clean, glass, home)
    check = []
    if not px_per_m:                                    # are there measurements written round the plan?
        written = sizes.from_dimensions(labels, [[list(p) for p in r] for r in rooms], wall=t)
        if written:
            px_per_m, scale_from = written[0], f"{written[1]} measurements written on the plan"
            rooms, doors, windows, walls, angles = read_rooms(dark, t, px_per_m, ink, arcs, clean, glass, home)
    if not px_per_m:                                    # guess the size from the doors
        widths = sorted(d[2] for d in doors)
        guess = widths[len(widths) // 2] / geometry.TYPICAL_DOOR_M if widths else t / 0.15
        scale_from = "a guess: doors are usually about 0.85 m wide" if widths else "a guess: no doors were found"
        check.append("The size of the home is a guess. Give one real measurement to set it.")
        px_per_m = guess
    ys, xs = np.nonzero(walls)
    x0, y0 = (float(xs.min()), float(ys.min())) if len(xs) else (0.0, 0.0)
    k = 1 / px_per_m
    # Turn the whole home so that its main wall direction runs straight across.
    main = angles[0] if angles else 0.0
    turn = -((main + math.pi / 4) % (math.pi / 2) - math.pi / 4)
    cos, sin = math.cos(turn), math.sin(turn)

    def m(x, y):
        x, y = (x - x0) * k, (y - y0) * k
        return [round(x * cos - y * sin, 2), round(x * sin + y * cos, 2)]

    out_rooms = []
    order = sorted(rooms, key=lambda p: (round(p[:, 1].min() / (8 * t)), p[:, 0].min()))
    for n, pts in enumerate(order, 1):
        outline = [[float(x), float(y)] for x, y in pts]
        names = [(tx, x, y) for tx, x, y in labels if geometry.is_name(tx) and geometry.inside((x, y), outline)]
        names.sort(key=lambda l: l[2])
        name = geometry.clean_name(" ".join(dict.fromkeys(tx.strip() for tx, _, _ in names[:3]))) if names else f"Room {n}"
        out_rooms.append({"id": n, "name": name, "kind": geometry.kind_of(name), "outline": [m(*p) for p in outline],
                          "area_m2": round(geometry.area_of(outline) * k * k, 1), "voice_spot": False})
    unnamed = sum(r["name"].startswith("Room ") for r in out_rooms)
    if unnamed:
        check.append(f"{unnamed} of {len(out_rooms)} rooms have no name yet.")
    if not out_rooms:
        check.append("No closed rooms were found.")
    reach = 0.6 / k
    doors = [(*at, w) for x, y, w, _ in doors if (at := _on_wall((x, y), rooms, reach))]
    windows = [(*at, w) for x, y, w, _ in windows if (at := _on_wall((x, y), rooms, reach))]
    return {"wall_height": 2.7, "rooms": out_rooms,
            "openings": [{"at": m(x, y), "width": round(w * k, 2), "kind": "door"} for x, y, w in doors],
            "windows": [{"at": m(x, y), "width": round(w * k, 2)} for x, y, w in windows],
            "furniture": [], "devices": [],
            "reading": {"scale_from": scale_from, "metres_per_unit": k, "origin": [x0, y0], "turned_deg": round(math.degrees(turn), 2),
                        "size_m": [round((float(xs.max()) - x0) * k, 2), round((float(ys.max()) - y0) * k, 2)] if len(xs) else [0, 0],
                        "wall_thickness_m": round(t * k, 2), "check": check}}
