"""Furniture and smart-home devices for a room, when Claude has not placed them (or as the only source when no
Claude key is set). Simple rules by room kind; every item is checked to sit inside the room and clear of doors."""
from __future__ import annotations

import math
import re

from . import geometry2d as g2

# standard sizes (width, depth) in metres
SIZES = {
    "bed_double": (1.7, 2.1), "bed_single": (1.0, 2.0), "nightstand": (0.5, 0.42), "wardrobe": (1.8, 0.6),
    "dresser": (1.2, 0.5), "sofa": (2.3, 0.95), "armchair": (0.85, 0.85), "coffee_table": (1.1, 0.6),
    "tv_unit": (1.8, 0.45), "rug": (2.4, 1.7), "dining_table": (1.8, 0.95), "chair": (0.48, 0.5), "desk": (1.3, 0.65),
    "bookshelf": (1.0, 0.35), "kitchen_counter": (2.4, 0.62), "kitchen_island": (2.0, 0.95), "fridge": (0.8, 0.7),
    "cooker": (0.8, 0.62), "toilet": (0.42, 0.68), "sink": (0.7, 0.5), "bathtub": (1.7, 0.78), "shower": (0.95, 0.95),
    "washing_machine": (0.62, 0.62), "plant": (0.5, 0.5), "outdoor_lounger": (0.75, 1.95), "outdoor_table": (1.6, 0.9),
    "outdoor_sofa": (2.2, 0.9), "shelves": (1.2, 0.45), "column": (0.35, 0.35), "bench": (1.6, 0.45),
    "open_shelves": (1.8, 0.25), "booth": (2.4, 1.2),
}
NAME_KINDS = [("master", "master_bedroom"), ("bed", "bedroom"), ("living", "living"), ("dining", "dining"),
              ("family", "family"), ("kitchen", "kitchen"), ("bath", "bathroom"), ("w.c", "toilet"), ("wc", "toilet"),
              ("toilet", "toilet"), ("powder", "toilet"), ("dress", "dressing"), ("corridor", "corridor"),
              ("hall", "corridor"), ("lobby", "entrance"), ("entr", "entrance"), ("laundry", "laundry"),
              ("maid", "maid_room"), ("store", "store"), ("closet", "store"), ("office", "office"), ("study", "office"),
              ("terrace", "terrace"), ("balcony", "balcony"), ("garden", "garden"), ("garage", "garage"),
              ("stair", "stairs"), ("shaft", "shaft"), ("duct", "shaft")]
OUTDOOR_KINDS = {"terrace", "balcony", "garden"}


def kind_from_name(name: str) -> str:
    low = name.lower()
    return next((k for w, k in NAME_KINDS if w in low), "other")


def nice_name(name: str) -> str:
    name = re.sub(r"\s*-\s*(\d)", r" \1", name.strip())
    name = re.sub(r"\bBed Room\b", "Bedroom", name, flags=re.I)
    return name[:1].upper() + name[1:].lower() if name.isupper() or name.istitle() else name


# --- shapes ----------------------------------------------------------------------------------------------------

def corners(item):
    w, d = item["width"], item["depth"]
    a = math.radians(item["rotation"])
    c, s = math.cos(a), math.sin(a)
    out = []
    for lx, ly in ((-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)):
        out.append((item["x"] + lx * c - ly * s, item["y"] + lx * s + ly * c))
    return out


def _overlap(p, q):
    """Do two convex 4-gons overlap (separating axis)?"""
    for poly in (p, q):
        for i in range(4):
            a, b = poly[i], poly[(i + 1) % 4]
            nx, ny = b[1] - a[1], a[0] - b[0]
            pa = [nx * x + ny * y for x, y in p]
            qa = [nx * x + ny * y for x, y in q]
            if max(pa) <= min(qa) + 1e-3 or max(qa) <= min(pa) + 1e-3:
                return False
    return True


def fits(item, outline, placed, doors, flat=("rug",)):
    cs = corners(item)
    shrink = [(item["x"] + (x - item["x"]) * 0.97, item["y"] + (y - item["y"]) * 0.97) for x, y in cs]
    if not all(g2.inside(p, outline) for p in shrink):
        return False
    if item["type"] not in flat:
        for d in doors:
            if g2.inside(d, cs) or min(math.hypot(d[0] - x, d[1] - y) for x, y in cs) < 0.45 or \
                    min(g2._dist_to_seg(d, cs[i], cs[(i + 1) % 4]) for i in range(4)) < 0.5:
                return False
        for o in placed:
            if o["type"] in flat:
                continue
            if _overlap(cs, corners(o)):
                return False
    return True


def nudge_inside(item, outline, max_move=0.9):
    """Slide an item that pokes through a wall back into its room (or turn it a quarter, if that fits better).
    Returns the moved item, or None if it cannot be made to fit."""
    def ok(it):
        cs = corners(it)
        return all(g2.inside((it["x"] + (x - it["x"]) * 0.96, it["y"] + (y - it["y"]) * 0.96), outline) for x, y in cs)
    if ok(item):
        return item
    cx, cy = g2.label_point(outline)
    d = math.hypot(cx - item["x"], cy - item["y"]) or 1.0
    dirs = [((cx - item["x"]) / d, (cy - item["y"]) / d), (1, 0), (-1, 0), (0, 1), (0, -1)]
    for turn in (0, 90):
        base = dict(item, rotation=(item["rotation"] + turn) % 360) if turn else item
        step = 0.05
        while step <= max_move + 1e-9:
            for ux, uy in dirs:
                cand = dict(base, x=base["x"] + ux * step, y=base["y"] + uy * step)
                if ok(cand):
                    return cand
            step += 0.05
    return None


# --- placing along a room's sides --------------------------------------------------------------------------

SIDE_ROT = {"top": 0, "right": 90, "bottom": 180, "left": 270}


class Room:
    def __init__(self, room, doors, windows):
        self.r = room
        self.outline = room["outline"]
        self.x0, self.y0, self.x1, self.y1 = g2.bbox(self.outline)
        self.inset = 0.08
        near = lambda p: min(g2._dist_to_seg(p, a, b) for a, b in zip(self.outline, self.outline[1:] + self.outline[:1])) < 0.4
        self.doors = [tuple(d) for d in doors if near(d)]
        self.windows = [tuple(w) for w in windows if near(w)]

    @property
    def w(self):
        return self.x1 - self.x0

    @property
    def h(self):
        return self.y1 - self.y0

    def side_len(self, side):
        return self.w if side in ("top", "bottom") else self.h

    def on_side(self, p, side, tol=0.45):
        return {"top": abs(p[1] - self.y0), "bottom": abs(p[1] - self.y1),
                "left": abs(p[0] - self.x0), "right": abs(p[0] - self.x1)}[side] < tol

    def free_sides(self, avoid_windows=False):
        order = sorted(SIDE_ROT, key=lambda s: -self.side_len(s))
        good = [s for s in order if not any(self.on_side(d, s) for d in self.doors)]
        if avoid_windows:
            calm = [s for s in good if not any(self.on_side(w, s) for w in self.windows)]
            good = calm + [s for s in good if s not in calm]
        return good or order

    def against(self, side, typ, w=None, d=None, along=0.5, gap=0.0):
        """An item with its back to one side of the room, `along` = 0..1 position along that side."""
        W, D = SIZES[typ]
        w, d = w or W, d or D
        off = self.inset + gap + d / 2
        if side == "top":
            x, y = self.x0 + self.w * along, self.y0 + off
        elif side == "bottom":
            x, y = self.x1 - self.w * along, self.y1 - off
        elif side == "left":
            x, y = self.x0 + off, self.y1 - self.h * along
        else:
            x, y = self.x1 - off, self.y0 + self.h * along
        return {"type": typ, "x": x, "y": y, "rotation": SIDE_ROT[side], "width": w, "depth": d}

    def facing(self, side, dist):
        """Unit vector pointing into the room from a side, and the side across."""
        return {"top": ((0, 1), "bottom"), "bottom": ((0, -1), "top"), "left": ((1, 0), "right"), "right": ((-1, 0), "left")}[side]


def _shift(item, v, dist):
    return dict(item, x=item["x"] + v[0] * dist, y=item["y"] + v[1] * dist)


def furnish(room, doors, windows):
    R = Room(room, doors, windows)
    kind = room["kind"]
    placed = []

    def add(item):
        if item and fits(item, R.outline, placed, R.doors):
            placed.append(item)
            return True
        return False

    def try_sides(make, sides):
        """Try each side, then slide along it and step in from it, for rooms that are not plain boxes."""
        for s in sides:
            first = make(s)
            if first is None:
                continue
            v, _ = R.facing(s, 0)
            ux, uy = -v[1], v[0]
            for gap in (0.0, 0.3, 0.7, 1.2):
                for slide in (0.0, -0.15, 0.15, -0.3, 0.3):
                    L = R.side_len(s)
                    item = dict(first, x=first["x"] + v[0] * gap + ux * slide * L, y=first["y"] + v[1] * gap + uy * slide * L)
                    if add(item):
                        return s
        return None

    area = abs(g2.area(R.outline))
    if kind in ("bedroom", "master_bedroom", "maid_room"):
        typ = "bed_single" if kind == "maid_room" or min(R.w, R.h) < 2.6 else "bed_double"
        bw = 1.8 if kind == "master_bedroom" else None
        side = try_sides(lambda s: R.against(s, typ, w=bw), R.free_sides(avoid_windows=True))
        if side:
            bed = placed[-1]
            v, across = R.facing(side, 0)
            if typ == "bed_double":
                ux, uy = -v[1], v[0]
                half = bed["width"] / 2 + 0.32
                for sgn in (1, -1):
                    ns = R.against(side, "nightstand")
                    ns.update(x=bed["x"] + ux * half * sgn, y=bed["y"] + uy * half * sgn)
                    add(ns)
            if kind != "maid_room":
                try_sides(lambda s_: R.against(s_, "wardrobe", w=min(2.4, R.side_len(s_) * 0.55)), [across] + R.free_sides())
                rug = dict(bed, type="rug", width=bed["width"] + 1.0, depth=1.6)
                add(_shift(rug, v, bed["depth"] * 0.25))
            else:
                add(R.against(across, "wardrobe", w=1.0))
        for s in ("top", "bottom"):
            if add(dict(R.against(s, "plant"), x=R.x0 + 0.4)):
                break
    elif kind in ("living", "family"):
        side = try_sides(lambda s: R.against(s, "sofa", w=min(2.6, R.side_len(s) * 0.6)), R.free_sides(avoid_windows=True))
        if side:
            sofa = placed[-1]
            v, across = R.facing(side, 0)
            gap = sofa["depth"] / 2 + 0.45 + SIZES["coffee_table"][1] / 2
            add(dict(R.against(side, "coffee_table"), x=sofa["x"] + v[0] * gap, y=sofa["y"] + v[1] * gap))
            try_sides(lambda s_: R.against(s_, "tv_unit"), [across])
            rug = dict(sofa, type="rug", width=min(3.0, sofa["width"] + 0.6), depth=2.0)
            add(_shift(rug, v, 1.1))
            ux, uy = -v[1], v[0]
            arm = dict(R.against(side, "armchair"))
            arm.update(x=sofa["x"] + ux * (sofa["width"] / 2 + 0.7) + v[0] * 0.9, y=sofa["y"] + uy * (sofa["width"] / 2 + 0.7) + v[1] * 0.9,
                       rotation=(SIDE_ROT[side] + 270) % 360)
            add(arm)
        for along in (0.06, 0.94):
            if add(R.against("top", "plant", along=along)) or add(R.against("bottom", "plant", along=along)):
                break
    elif kind == "dining":
        long_x = R.w >= R.h
        tw = 2.0 if max(R.w, R.h) > 4.2 else 1.5
        add({"type": "dining_table", "x": (R.x0 + R.x1) / 2, "y": (R.y0 + R.y1) / 2, "rotation": 0 if long_x else 90,
             "width": tw, "depth": 0.95})
        if not placed:
            try_sides(lambda s_: {"type": "dining_table", "x": (R.x0 + R.x1) / 2, "y": (R.y0 + R.y1) / 2,
                                  "rotation": 0 if long_x else 90, "width": tw, "depth": 0.95}, ["top", "bottom", "left", "right"])
    elif kind == "kitchen":
        sides = R.free_sides()
        s1 = try_sides(lambda s_: R.against(s_, "kitchen_counter", w=R.side_len(s_) - 0.4), sides)
        if s1:
            # a second run on the side across, if the room is wide enough for a walkway
            v, across = R.facing(s1, 0)
            depth_across = R.h if s1 in ("top", "bottom") else R.w
            if depth_across > 2.4:
                add(R.against(across, "kitchen_counter", w=max(1.2, R.side_len(across) - 1.4), along=0.42))
                add(R.against(across, "fridge", along=0.92 if s1 in ("top", "right") else 0.08))
            cook = R.against(s1, "cooker", along=0.5)
            cook["y"] += 0
            placed.append(cook)                       # sits on the counter
            if min(R.w, R.h) > 3.8:
                add({"type": "kitchen_island", "x": (R.x0 + R.x1) / 2, "y": (R.y0 + R.y1) / 2,
                     "rotation": SIDE_ROT[s1], "width": 2.0, "depth": 0.95})
    elif kind in ("bathroom", "toilet"):
        sides = R.free_sides()
        try_sides(lambda s: R.against(s, "toilet", along=0.2), sides) or try_sides(lambda s: R.against(s, "toilet", along=0.8), sides)
        try_sides(lambda s: R.against(s, "sink", along=0.6), sides) or try_sides(lambda s: R.against(s, "sink", along=0.4), sides)
        if kind == "bathroom":
            if area > 5.5 and max(R.w, R.h) >= 1.8:
                long_sides = [s for s in sides if R.side_len(s) >= 1.8]
                for s in long_sides:
                    for along in (0.5, 0.25, 0.75):
                        if add(R.against(s, "bathtub", along=along)):
                            break
                    else:
                        continue
                    break
            else:
                for s in sides:
                    if any(add(R.against(s, "shower", along=a)) for a in (0.15, 0.85)):
                        break
    elif kind == "dressing":
        for s in sorted(R.free_sides(), key=lambda s: -R.side_len(s))[:2]:
            add(R.against(s, "wardrobe", w=R.side_len(s) - 0.3))
    elif kind == "laundry":
        s = R.free_sides()[0]
        add(R.against(s, "washing_machine", along=0.25))
        add(R.against(s, "washing_machine", along=0.6))
    elif kind == "office":
        s = try_sides(lambda s: R.against(s, "desk"), R.free_sides())
        if s:
            v, _ = R.facing(s, 0)
            add({"type": "chair", "x": placed[-1]["x"] + v[0] * 0.65, "y": placed[-1]["y"] + v[1] * 0.65,
                 "rotation": (SIDE_ROT[s] + 180) % 360, "width": 0.5, "depth": 0.5})
        try_sides(lambda s: R.against(s, "bookshelf", w=1.2), R.free_sides())
    elif kind == "store":
        try_sides(lambda s: R.against(s, "shelves", w=max(0.8, R.side_len(s) - 0.3), d=0.4), R.free_sides())
    elif kind in OUTDOOR_KINDS:
        cx, cy = g2.label_point(R.outline)
        if area > 12:
            add({"type": "outdoor_table", "x": cx, "y": cy, "rotation": 0 if R.w >= R.h else 90, "width": 1.6, "depth": 0.9})
            for k, along in enumerate((0.2, 0.32, 0.68, 0.8)):
                if k >= 2 and area < 40:
                    break
                add(R.against("top", "outdoor_lounger", along=along) | {"rotation": 0})
            if area > 30:
                add(R.against("bottom", "outdoor_sofa", along=0.5))
        for along in (0.03, 0.97):
            add(R.against("top", "plant", along=along))
            add(R.against("bottom", "plant", along=along))
    elif kind == "entrance":
        add(R.against(R.free_sides()[0], "plant", along=0.1))
    for p in placed:
        p["room"] = room["key"]
        p["auto"] = True
    return placed


# --- devices ---------------------------------------------------------------------------------------------------

DEFAULT_STATE = {
    "light": {"on": False, "brightness": 80},
    "lamp": {"on": False, "brightness": 60},
    "ac": {"on": False, "temp": 23, "mode": "cool"},
    "curtain": {"open": 100},
    "voice_spot": {"on": True, "volume": 50, "mic": True},
}
HEIGHT = {"light": 2.5, "lamp": 1.0, "ac": 2.3, "curtain": 1.6, "voice_spot": 1.2}
HABITABLE = {"bedroom", "master_bedroom", "living", "dining", "family", "office", "maid_room"}
VOICE = {"living", "kitchen", "master_bedroom", "family"}


def default_devices(room, furniture, doors, windows):
    if room["kind"] in ("shaft", "stairs"):
        return []
    R = Room(room, doors, windows)
    out = []
    area = abs(g2.area(R.outline))
    outdoor = room.get("outdoor")
    n = 1 if area < 20 else 2 if area < 45 else 3
    long_x = R.w >= R.h
    for i in range(n):
        f = (i + 0.5) / n
        p = (R.x0 + R.w * f, (R.y0 + R.y1) / 2) if long_x else ((R.x0 + R.x1) / 2, R.y0 + R.h * f)
        if not g2.inside(p, R.outline):
            p = g2.label_point(R.outline)
        out.append(("light", "Terrace light" if outdoor else "Ceiling light", p))
    if not outdoor:
        _indoor_devices(room, R, furniture, out)
    return [{"room": room["key"], "category": cat, "name": name, "x": p[0], "y": p[1]} for cat, name, p in out]


def _indoor_devices(room, R, furniture, out):
    if room["kind"] in ("bedroom", "master_bedroom", "maid_room"):
        stands = [f for f in furniture if f["type"] == "nightstand"]
        if stands:
            out.append(("lamp", "Bedside lamp", (stands[0]["x"], stands[0]["y"])))
    if room["kind"] in ("living", "family"):
        sofa = next((f for f in furniture if f["type"] == "sofa"), None)
        if sofa:
            c = corners(sofa)
            out.append(("lamp", "Floor lamp", ((c[0][0] + c[3][0]) / 2, (c[0][1] + c[3][1]) / 2)))
    if room["kind"] in HABITABLE:
        for w in R.windows[:2]:
            out.append(("curtain", "Window curtain", w))
    if room["kind"] in VOICE:
        c = g2.label_point(R.outline)
        out.append(("voice_spot", "Voice spot", (c[0] + 0.6, c[1] + 0.4) if g2.inside((c[0] + 0.6, c[1] + 0.4), R.outline) else c))
