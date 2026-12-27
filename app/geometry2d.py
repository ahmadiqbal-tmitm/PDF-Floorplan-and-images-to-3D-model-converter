"""Flat (2D) shape work for the 3D home: tidying room outlines, cutting a room in two, straightening the
whole plan, and working out where walls stand from the room outlines.

Everything is in metres, x across the plan and y down it (the same as the converter's map)."""
from __future__ import annotations

import math

Point = tuple[float, float]


# --- basic shapes --------------------------------------------------------------------------------------------

def area(poly) -> float:
    s = 0.0
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        s += x1 * y2 - x2 * y1
    return s / 2


def centroid(poly) -> Point:
    a = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        k = x1 * y2 - x2 * y1
        a, cx, cy = a + k, cx + (x1 + x2) * k, cy + (y1 + y2) * k
    if abs(a) < 1e-9:
        xs, ys = zip(*poly)
        return sum(xs) / len(xs), sum(ys) / len(ys)
    return cx / (3 * a), cy / (3 * a)


def inside(pt, poly) -> bool:
    x, y = pt
    hit = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y):
            if x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
                hit = not hit
    return hit


def bbox(poly):
    xs, ys = zip(*poly)
    return min(xs), min(ys), max(xs), max(ys)


def label_point(poly) -> Point:
    """A point well inside the shape (the centroid, unless the shape is bent so that it falls outside)."""
    c = centroid(poly)
    if inside(c, poly):
        return c
    x0, y0, x1, y1 = bbox(poly)
    best, best_d = c, -1.0
    for i in range(1, 12):
        for j in range(1, 12):
            p = (x0 + (x1 - x0) * i / 12, y0 + (y1 - y0) * j / 12)
            if inside(p, poly):
                d = min(_dist_to_seg(p, a, b) for a, b in zip(poly, poly[1:] + poly[:1]))
                if d > best_d:
                    best, best_d = p, d
    return best


def _dist_to_seg(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    if L2 < 1e-12:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    s = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    return math.hypot(p[0] - a[0] - s * dx, p[1] - a[1] - s * dy)


def tidy(poly, tol=0.02):
    """Drop repeated points and points that sit on a straight run; make the outline run clockwise on screen."""
    pts = [tuple(map(float, p)) for p in poly]
    out = []
    for p in pts:
        if not out or math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > tol:
            out.append(p)
    if len(out) > 1 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= tol:
        out.pop()
    changed = True
    while changed and len(out) > 3:
        changed = False
        for i in range(len(out)):
            a, b, c = out[i - 1], out[i], out[(i + 1) % len(out)]
            if _dist_to_seg(b, a, c) < tol * 0.75:
                out.pop(i)
                changed = True
                break
    if len(out) >= 3 and area(out) < 0:
        out.reverse()
    return out


# --- cutting a room in two ------------------------------------------------------------------------------------

def _clip_half(poly, a, b, keep_left: bool):
    """Keep the part of the shape on one side of the endless line through a and b (Sutherland-Hodgman)."""
    def side(p):
        s = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
        return s if keep_left else -s

    out = []
    n = len(poly)
    for i in range(n):
        p, q = poly[i], poly[(i + 1) % n]
        sp, sq = side(p), side(q)
        if sp >= 0:
            out.append(p)
        if (sp >= 0) != (sq >= 0):
            t = sp / (sp - sq)
            out.append((p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])))
    return out


def split(poly, a, b):
    """The two pieces of a shape cut by the line through a and b: (left piece, right piece)."""
    left, right = _clip_half(poly, a, b, True), _clip_half(poly, a, b, False)
    return (tidy(left) if len(left) >= 3 else []), (tidy(right) if len(right) >= 3 else [])


# --- turning and scaling the whole plan -------------------------------------------------------------------

def main_direction(polys) -> float:
    """The angle (radians) the home's walls mostly run at, folded into -45..45 degrees."""
    sx = sy = 0.0
    for poly in polys:
        for a, b in zip(poly, poly[1:] + poly[:1]):
            dx, dy = b[0] - a[0], b[1] - a[1]
            L = math.hypot(dx, dy)
            if L < 0.3:
                continue
            ang = math.atan2(dy, dx) * 4
            sx += L * math.cos(ang)
            sy += L * math.sin(ang)
    if sx == sy == 0:
        return 0.0
    return math.atan2(sy, sx) / 4


def rotate(pt, ang, about=(0.0, 0.0)) -> Point:
    c, s = math.cos(ang), math.sin(ang)
    x, y = pt[0] - about[0], pt[1] - about[1]
    return about[0] + x * c - y * s, about[1] + x * s + y * c


# --- walls from room outlines ---------------------------------------------------------------------------------

def walls_from_rooms(rooms, height=2.8, outer=0.25, inner=0.12, parapet=1.1, line_tol=0.42, ang_tol_deg=4.0):
    """rooms: [{"key", "outline", "outdoor", "group"}]. Room outlines run along the middle of the walls, so two
    rooms side by side share an edge; that edge is one wall.

    Returns walls: [{"a", "b", "thickness", "height", "kind"}] where kind is
      "interior"  between two indoor rooms,
      "exterior"  with indoor on one side and outdoors or nothing on the other,
      "parapet"   a low wall at the edge of a terrace,
    and edges between two rooms of the same open-plan group, or two outdoor areas, get no wall."""
    segs = []
    for r in rooms:
        o = r["outline"]
        for a, b in zip(o, o[1:] + o[:1]):
            if math.hypot(b[0] - a[0], b[1] - a[1]) > 0.04:
                segs.append((a, b, r))
    n = len(segs)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def unit(s):
        (ax, ay), (bx, by) = s[0], s[1]
        L = math.hypot(bx - ax, by - ay)
        return (bx - ax) / L, (by - ay) / L

    dirs = [unit(s) for s in segs]
    cos_tol = math.cos(math.radians(ang_tol_deg))
    for i in range(n):
        ui = dirs[i]
        ai = segs[i][0]
        ti = [(p[0] - ai[0]) * ui[0] + (p[1] - ai[1]) * ui[1] for p in segs[i][:2]]
        for j in range(i + 1, n):
            uj = dirs[j]
            if abs(ui[0] * uj[0] + ui[1] * uj[1]) < cos_tol:
                continue
            # both ends of j close to i's line, and the two overlap along it
            d = max(abs((p[0] - ai[0]) * ui[1] - (p[1] - ai[1]) * ui[0]) for p in segs[j][:2])
            if d > line_tol:
                continue
            tj = [(p[0] - ai[0]) * ui[0] + (p[1] - ai[1]) * ui[1] for p in segs[j][:2]]
            if min(max(ti), max(tj)) - max(min(ti), min(tj)) < -0.03:
                continue
            parent[find(i)] = find(j)

    clusters: dict[int, list[int]] = {}
    for i in range(n):
        clusters.setdefault(find(i), []).append(i)

    walls = []
    for members in clusters.values():
        # one direction and one line for the whole group, weighted by length
        u0 = dirs[members[0]]
        ux = uy = mx = my = tot = 0.0
        for i in members:
            a, b, _ = segs[i]
            L = math.hypot(b[0] - a[0], b[1] - a[1])
            u = dirs[i]
            sgn = 1 if u[0] * u0[0] + u[1] * u0[1] >= 0 else -1
            ux, uy = ux + sgn * u[0] * L, uy + sgn * u[1] * L
            mx, my, tot = mx + (a[0] + b[0]) / 2 * L, my + (a[1] + b[1]) / 2 * L, tot + L
        Lu = math.hypot(ux, uy)
        u = (ux / Lu, uy / Lu)
        o = (mx / tot, my / tot)
        spans = []
        for i in members:
            a, b, r = segs[i]
            t1 = (a[0] - o[0]) * u[0] + (a[1] - o[1]) * u[1]
            t2 = (b[0] - o[0]) * u[0] + (b[1] - o[1]) * u[1]
            off = ((a[0] + b[0]) / 2 - o[0]) * u[1] - ((a[1] + b[1]) / 2 - o[1]) * u[0]
            spans.append((min(t1, t2), max(t1, t2), r, off))
        cuts = sorted({round(t, 3) for s in spans for t in s[:2]})
        merged = []
        for t in cuts:
            if not merged or t - merged[-1] > 0.03:
                merged.append(t)
            else:
                merged[-1] = (merged[-1] + t) / 2
        pieces = []
        for t0, t1 in zip(merged, merged[1:]):
            mid = (t0 + t1) / 2
            here = [s for s in spans if s[0] - 0.02 <= mid <= s[1] + 0.02]
            kind = _wall_kind([s[2] for s in here])
            offs = [s[3] for s in here] or [0.0]
            lo, hi = min(offs), max(offs)
            if pieces and pieces[-1][2] == kind and abs(pieces[-1][3] - lo) < 0.04 and abs(pieces[-1][4] - hi) < 0.04:
                pieces[-1][1] = t1
            else:
                pieces.append([t0, t1, kind, lo, hi])
        for t0, t1, kind, lo, hi in pieces:
            if kind is None or t1 - t0 < 0.05:
                continue
            th = {"interior": inner, "exterior": outer, "parapet": 0.15}[kind]
            spread = hi - lo
            if kind != "parapet" and spread > 0.06:        # the rooms either side stop short: the wall fills the gap
                th = min(0.48, max(th, spread + 0.08))
            mo = (lo + hi) / 2
            oo = (o[0] + u[1] * mo, o[1] - u[0] * mo)
            h = parapet if kind == "parapet" else height
            walls.append({"a": [oo[0] + u[0] * t0, oo[1] + u[1] * t0], "b": [oo[0] + u[0] * t1, oo[1] + u[1] * t1],
                          "thickness": th, "height": h, "kind": kind, "openings": []})
    return walls


def _wall_kind(rooms_here):
    indoor = [r for r in rooms_here if not r.get("outdoor")]
    outdoor = [r for r in rooms_here if r.get("outdoor")]
    if len(indoor) >= 2:
        groups = {r.get("group") or r["key"] for r in indoor}
        return None if len(groups) == 1 else "interior"
    if len(indoor) == 1:
        return "exterior"
    if len(outdoor) == 1:
        return "parapet"
    return None


def place_openings(walls, openings, max_off=0.45):
    """Cut doors and windows into the walls they sit on. openings: [{"at": [x, y], "width", "kind"}]."""
    for op in openings:
        best = None
        for w in walls:
            a, b = w["a"], w["b"]
            dx, dy = b[0] - a[0], b[1] - a[1]
            L = math.hypot(dx, dy)
            if L < 0.3:
                continue
            ux, uy = dx / L, dy / L
            t = (op["at"][0] - a[0]) * ux + (op["at"][1] - a[1]) * uy
            off = abs((op["at"][0] - a[0]) * uy - (op["at"][1] - a[1]) * ux)
            if off > max_off or t < -0.2 or t > L + 0.2:
                continue
            score = off + (0.3 if w["kind"] == "parapet" else 0)
            if best is None or score < best[0]:
                best = (score, w, t, L)
        if best is None:
            continue
        _, w, t, L = best
        kind = op.get("kind", "door")
        if kind in ("window", "full_window") and w["kind"] == "interior":
            continue                     # a "window" between two rooms is a misreading
        if w["kind"] == "parapet":
            continue
        if kind == "door" and w["kind"] == "exterior" and op.get("to_outside"):
            kind = "glass_door"
        width = op.get("width", 0.9)
        if kind == "full_window":
            width = max(width, 1.4)
        half = max(0.35, min(width, L - 0.1)) / 2
        t0, t1 = max(0.05, t - half), min(L - 0.05, t + half)
        if t1 - t0 < 0.3:
            continue
        if any(not (t1 <= o["t0"] or t0 >= o["t1"]) for o in w["openings"]):
            continue
        w["openings"].append({"t0": round(t0, 3), "t1": round(t1, 3), "kind": kind})
    for w in walls:
        w["openings"].sort(key=lambda o: o["t0"])
    return walls
