"""Several files for one home, one map out. The more files, the better the map.

Every file is read on its own. The most exact drawing gives the walls and doors: lines kept in a PDF beat a
picture, a picture with square walls beats a slanted one. The other files then add what they are good for:

  the size     a real measurement, a printed scale or measurements written on a plan beat a guess
  room names   a name read cleanly on one file replaces a missing or misread name from another
  a check      where two files disagree (size, number of rooms) the result says so, and keeps the more
               exact source; nothing is averaged
  a photo      a photo of a room (not a plan) is never read for walls, doors or size, so it can't make the map
               worse; for now nothing else is taken from it

The result's "reading" says what each file gave. With a single file this is the same as convert().
"""
from __future__ import annotations

import math
import re
from pathlib import Path

from . import geometry, picture
from .convert import convert

ROOM_WORDS = set("""bed bedroom room bath bathroom kitchen living dining family store storage corridor lobby entrance service
laundry maid dressing terrace wc hall hallway study office balcony garage master covered open utility toilet lounge guest
closet pantry shower nursery den porch patio garden stairs landing cloakroom ensuite playroom""".split())
RANK = (("the PDF's own lines", 3), ("square walls", 2), ("any angle", 1))


def _rank(m) -> int:
    return next((r for key, r in RANK if key in m["reading"].get("route", "")), 0)


def _trust(m) -> int:
    how = m["reading"].get("scale_from", "")
    return 0 if how.startswith("a guess") or not how else 2 if how.startswith("the width") or how.startswith("the depth") else 3


def _middle(outline):
    a = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(outline, outline[1:] + outline[:1]):
        k = x1 * y2 - x2 * y1
        a, cx, cy = a + k, cx + (x1 + x2) * k, cy + (y1 + y2) * k
    return [cx / (3 * a), cy / (3 * a)] if abs(a) > 1e-9 else list(outline[0])


def _box(m):
    pts = [p for r in m["rooms"] for p in r["outline"]]
    return min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)


def _same_named(a, b):
    """Rooms whose name appears exactly once in each map: pairs of (room in a, room in b)."""
    def once(m):
        seen: dict[str, list] = {}
        for r in m["rooms"]:
            seen.setdefault(r["name"].lower(), []).append(r)
        return {k: v[0] for k, v in seen.items() if len(v) == 1 and not k.startswith("room ")}
    one, two = once(a), once(b)
    return [(one[k], two[k]) for k in one if k in two]


def _onto(other, base):
    """A way to carry a point on `other` over to `base`. From rooms with the same name when there are at least
    three (turn, size and shift, fitted to their middles); otherwise by laying one outline box over the other."""
    pairs = _same_named(other, base)
    if len(pairs) >= 3:
        src = [complex(*_middle(o["outline"])) for o, _ in pairs]
        dst = [complex(*_middle(b["outline"])) for _, b in pairs]
        ms, md = sum(src) / len(src), sum(dst) / len(dst)
        spread = sum(abs(s - ms) ** 2 for s in src)
        if spread > 1e-9:
            turn = sum((d - md) * (s - ms).conjugate() for s, d in zip(src, dst)) / spread
            return lambda p: ((z := (complex(*p) - ms) * turn + md).real, z.imag)
    ox0, oy0, ox1, oy1 = _box(other)
    bx0, by0, bx1, by1 = _box(base)
    return lambda p: (bx0 + (p[0] - ox0) / max(ox1 - ox0, 1e-9) * (bx1 - bx0), by0 + (p[1] - oy0) / max(oy1 - oy0, 1e-9) * (by1 - by0))


def _quality(name: str, seen_twice: set) -> float:
    words = [w for w in re.findall(r"[a-z]+", name.lower()) if len(w) > 1]
    if not words or name.lower().startswith("room "):
        return 0.0
    return sum(w in ROOM_WORDS or w in seen_twice for w in words) / len(words)


def _resize(m, factor: float) -> None:
    for r in m["rooms"]:
        r["outline"] = [[round(x * factor, 2), round(y * factor, 2)] for x, y in r["outline"]]
        r["area_m2"] = round(r["area_m2"] * factor * factor, 1)
    for o in m["openings"] + m.get("windows", []):
        o["at"] = [round(o["at"][0] * factor, 2), round(o["at"][1] * factor, 2)]
        o["width"] = round(o["width"] * factor, 2)
    rd = m["reading"]
    rd["size_m"] = [round(v * factor, 2) for v in rd["size_m"]]
    rd["wall_thickness_m"] = round(rd["wall_thickness_m"] * factor, 2)
    rd["metres_per_unit"] *= factor


def _size_ratio(other, base):
    """How much bigger the home is on `other` than on `base`, and how it was compared."""
    pairs = _same_named(other, base)
    if len(pairs) >= 3:
        # Leave out rooms the two files plainly read differently (one cut up, or joined to its neighbour).
        shares = sorted(math.sqrt(o["area_m2"] / b_["area_m2"]) for o, b_ in pairs if o["area_m2"] > 0 and b_["area_m2"] > 0)
        usual = shares[len(shares) // 2] if shares else 1.0
        alike = [(o, b_) for o, b_ in pairs if b_["area_m2"] > 0 and abs(math.sqrt(o["area_m2"] / b_["area_m2"]) / usual - 1) <= 0.15]
        pairs = alike if len(alike) >= 3 else pairs
        # How far apart the same rooms are on each file. (Room areas are not used: one drawing may count a
        # wardrobe as part of a bedroom where the other does not.)
        mids = [(_middle(o["outline"]), _middle(b_["outline"])) for o, b_ in pairs]
        bx0, by0, bx1, by1 = _box(base)
        far = 0.2 * max(bx1 - bx0, by1 - by0)
        ratios = sorted(math.dist(o1, o2) / math.dist(b1, b2) for i, (o1, b1) in enumerate(mids) for o2, b2 in mids[i + 1:] if math.dist(b1, b2) > far)
        if len(ratios) >= 2:
            return ratios[len(ratios) // 2], f"how far apart {len(pairs)} rooms found on both are"
    ox0, oy0, ox1, oy1 = _box(other)
    bx0, by0, bx1, by1 = _box(base)
    return max(ox1 - ox0, oy1 - oy0) / max(bx1 - bx0, by1 - by0, 1e-9), "the outline of the whole home"


def _keep_hand_work(new, old, notes) -> None:
    """Carry over what a person fixed on an earlier map: a room marked "by_hand" is kept exactly as they left it
    (shape and name) in place of whatever is read there now; a room marked "named_by_hand" keeps its name; a door
    marked "by_hand" is kept. The earlier map is laid over the new one first, in case the size has changed."""
    if not new["rooms"] or not old.get("rooms"):
        return
    same = old["reading"].get("walls_from") == new["reading"].get("walls_from")
    k = old["reading"]["metres_per_unit"] and new["reading"]["metres_per_unit"] / old["reading"]["metres_per_unit"]
    carry = (lambda p: (p[0] * k, p[1] * k)) if same and k else _onto(old, new)
    kept = named = 0
    for r in old["rooms"]:
        at = carry(_middle(r["outline"]))
        if r.get("by_hand"):
            outline = [[round(v, 2) for v in carry(p)] for p in r["outline"]]
            new["rooms"] = [b for b in new["rooms"] if b.get("by_hand") or not (geometry.inside(_middle(b["outline"]), outline) or geometry.inside(at, b["outline"]))]
            new["rooms"].append(dict(r, outline=outline, area_m2=round(geometry.area_of(outline), 1)))
            kept += 1
        elif r.get("named_by_hand"):
            home = next((b for b in new["rooms"] if not b.get("by_hand") and geometry.inside(at, b["outline"])), None)
            if home is not None:
                home.update(name=r["name"], kind=r.get("kind", geometry.kind_of(r["name"])), named_by_hand=True)
                named += 1
    doors = [dict(o, at=[round(v, 2) for v in carry(o["at"])]) for o in old.get("openings", []) if o.get("by_hand")]
    new["openings"] = [o for o in new["openings"] if all(math.dist(o["at"], d["at"]) > 0.5 for d in doors)] + doors
    for n, r in enumerate(new["rooms"], 1):
        r["id"] = r.get("id") if r.get("by_hand") and r.get("id") else n
    if kept or named or doors:
        notes.append(f"Kept from your earlier fixes: {kept} room shape{'s' if kept != 1 else ''}, {named} room name{'s' if named != 1 else ''}, {len(doors)} door{'s' if len(doors) != 1 else ''}.")


PHOTO_GAVE = ("nothing yet: it looks like a photo of a room, not a plan. Photos are kept out of the walls, doors and "
              "size, so they can't make the map worse.")


def _is_photo(source: dict) -> bool:
    """A source marked "kind": "photo" is a photo of a room; "kind": "plan" is always read as a plan. Unmarked,
    a picture (not a PDF) that looks like a photograph is taken as one."""
    kind = source.get("kind")
    if kind in ("photo", "plan"):
        return kind == "photo"
    with open(source["path"], "rb") as f:
        if f.read(5).startswith(b"%PDF"):
            return False
    return picture.looks_like_a_photo(source["path"])


def _no_plan(sources) -> dict:
    """The map when every file is a photo of a room: no rooms yet, and what would give them."""
    return {"wall_height": 2.7, "rooms": [], "openings": [], "windows": [],
            "reading": {"route": "", "scale_from": "", "size_m": [0, 0], "seconds": 0, "walls_from": None, "check": [],
                        "missing": ["A floor plan. Photos of rooms alone can't give the walls and doors: add a plan as a PDF, a picture or a scan."],
                        "sources": [{"file": Path(s["path"]).name, "read_from": "a photo of a room", "rooms": 0, "gave": [PHOTO_GAVE]}
                                    for s in sources]}}


def convert_many(sources, read_names: bool = True, earlier: dict | None = None) -> dict:
    """sources: file paths, or dicts with "path" and any of crop, turn, measure, width_m, depth_m, page, kind for that file.
    kind is "plan" or "photo" (a photo of a room); left out, a picture that looks like a photograph counts as one.
    earlier: the map made last time, if a person has since fixed things on it (see _keep_hand_work).
    Returns one map. Its "reading" has "sources" (what each file gave), "check" (what to look at) and "missing"
    (what is still unknown, and the kind of file that would settle it)."""
    sources = [{"path": str(s)} if isinstance(s, (str, Path)) else dict(s) for s in sources]
    maps, photos = [], set()
    for i, s in enumerate(sources):
        if _is_photo(s):                        # a photo of a room: never read as a plan, so it can't spoil the map
            photos.add(i)
            maps.append({"rooms": [], "openings": [], "windows": [],
                         "reading": {"route": "a photo of a room", "scale_from": "", "check": []}})
            continue
        opts = {k: s[k] for k in ("crop", "turn", "measure", "width_m", "depth_m", "page") if s.get(k) is not None}
        m = convert(s["path"], read_names=read_names, **opts)
        maps.append(m)
    if len(photos) == len(maps):                # only photos: there is no plan to read yet
        return _no_plan(sources)
    order = sorted(range(len(maps)), key=lambda i: (bool(maps[i]["rooms"]), _rank(maps[i]), _trust(maps[i]), len(maps[i]["rooms"])), reverse=True)
    base_i = order[0]
    base = maps[base_i]
    names = [Path(s["path"]).name for s in sources]
    gave = {i: [] for i in range(len(maps))}
    check = list(base["reading"]["check"])
    if base["rooms"]:
        gave[base_i].append(f"the walls and doors ({len(base['rooms'])} rooms, {len(base['openings'])} doors), read from {base['reading']['route']}")
    others = [i for i in order[1:] if maps[i]["rooms"]]

    # The size: the most trusted source wins. Sources that also know the size are compared with it.
    sized = max([base_i] + others, key=lambda i: (_trust(maps[i]), i == base_i))
    if base["rooms"] and sized != base_i and _trust(maps[sized]) > _trust(base):
        ratio, how = _size_ratio(maps[sized], base)
        # Read the best drawing once more now its size is known: doors and small rooms are judged in metres.
        s0 = sources[base_i]
        again = convert(s0["path"], read_names=read_names, crop=base["reading"].get("crop") or s0.get("crop"),
                        turn=base["reading"].get("turn", s0.get("turn")), page=s0.get("page"), metres_per_unit=base["reading"]["metres_per_unit"] * ratio)
        if again["rooms"]:
            base = maps[base_i] = again
            check = list(base["reading"]["check"])
            gave[base_i] = [f"the walls and doors ({len(base['rooms'])} rooms, {len(base['openings'])} doors), read from {base['reading']['route']}"]
        else:
            _resize(base, ratio)
        base["reading"]["scale_from"] = f"{names[sized]}: {maps[sized]['reading']['scale_from']} (compared by {how})"
        gave[sized].append(f"the size of the home, from {maps[sized]['reading']['scale_from']}")
        check = [c for c in check if "guess" not in c]
    elif _trust(base):
        gave[base_i].append(f"the size of the home, from {base['reading']['scale_from']}")
    for i in others:
        if i != sized and _trust(maps[i]) and _trust(base if sized == base_i else maps[sized]):
            ratio, how = _size_ratio(maps[i], base)
            if abs(ratio - 1) > 0.04:
                check.append(f"{names[i]} makes the home {abs(ratio - 1) * 100:.0f}% {'bigger' if ratio > 1 else 'smaller'} than {names[sized]} does "
                             f"(compared by {how}). {names[sized]} was kept: its size comes from {base['reading']['scale_from'].split(': ')[-1]}.")
            else:
                gave[i].append("a second opinion on the size: it agrees")

    # Room names: a clean name from any file replaces a missing or misread one.
    words: dict[str, set] = {}
    for i, m in enumerate(maps):
        for r in m["rooms"]:
            for w in re.findall(r"[a-z]+", r["name"].lower()):
                words.setdefault(w, set()).add(i)
    twice = {w for w, who in words.items() if len(who) >= 2}
    for i in others:
        carry = _onto(maps[i], base)
        inside: dict[int, list] = {}
        for r in maps[i]["rooms"]:
            if r["name"].lower().startswith("room "):
                continue
            at = carry(_middle(r["outline"]))
            home = next((b for b in base["rooms"] if geometry.inside(at, b["outline"])), None)
            if home is not None:
                inside.setdefault(home["id"], []).append((at[1], at[0], r["name"]))
        fixed = 0
        for b in base["rooms"]:
            theirs = " ".join(dict.fromkeys(n for _, _, n in sorted(inside.get(b["id"], []))))
            if theirs and not b["name"].lower().startswith("room "):
                # keep the words of our own name that read cleanly, add theirs, and let the misread ones go
                good = [w for w in b["name"].split() if (k := re.sub(r"[^a-z]", "", w.lower())) in ROOM_WORDS or k in twice or not k]
                theirs = " ".join(dict.fromkeys(good + theirs.split()))
            if theirs and _quality(theirs, twice) > _quality(b["name"], twice):
                b["name"], b["kind"] = theirs, geometry.kind_of(theirs)
                fixed += 1
        if fixed:
            gave[i].append(f"{fixed} room name{'s' if fixed > 1 else ''}")
        if abs(len(maps[i]["rooms"]) - len(base["rooms"])) > max(2, 0.25 * len(base["rooms"])):
            check.append(f"{names[i]} shows {len(maps[i]['rooms'])} rooms where {names[base_i]} shows {len(base['rooms'])}. "
                         f"{names[base_i]} was kept because it is the more exact drawing; look at the small rooms.")
    base["reading"]["walls_from"] = names[base_i]
    if earlier:
        _keep_hand_work(base, earlier, check)
    unnamed = sum(r["name"].startswith("Room ") for r in base["rooms"])
    check = [c for c in check if "have no name yet" not in c]
    if unnamed:
        check.append(f"{unnamed} of {len(base['rooms'])} rooms have no name yet.")
    if base["reading"]["scale_from"].startswith("a guess"):
        check = [c for c in check if "guess" not in c]
        check.append("The size of the home is a guess: no file shows measurements. Add one that does, or give one real measurement.")
    missing = []
    if not base["rooms"]:
        missing.append("No rooms could be read. A clearer plan would help: best a PDF saved from the drawing program, or a sharp, straight scan.")
    else:
        if base["reading"]["scale_from"].startswith("a guess"):
            missing.append("The real size. A plan with measurements written on it, or a printed scale, would give it; so would the length of one wall.")
        if unnamed:
            missing.append(f"The names of {unnamed} rooms. A plan with the room names printed on it would give them.")
        if _rank(base) < 3:
            missing.append("Exact walls. These were traced from a picture; a PDF saved from the drawing program would give exact, straight walls.")
    base["reading"]["missing"] = missing
    base["reading"]["check"] = check
    base["reading"]["sources"] = [{"file": names[i], "read_from": maps[i]["reading"].get("route", ""), "rooms": len(maps[i]["rooms"]),
                                   "gave": gave[i] or [PHOTO_GAVE if i in photos else "nothing new" if maps[i]["rooms"] else "nothing: no rooms could be read from it"]}
                                  for i in range(len(maps))]
    return base
