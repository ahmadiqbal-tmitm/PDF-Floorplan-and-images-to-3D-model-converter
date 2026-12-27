"""Files in, 3D home out.

  1. Read the files (render PDF pages, shrink photos)
  2. Trace walls, doors and windows with the repo's converter (plan_to_3d)
  3. Claude corrects the tracing and furnishes it (if a Claude key is set)
  4. Build the scene: rooms, walls with openings, furniture, devices

The scene is saved as home.json in the home's folder; the viewer draws it."""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import traceback
import uuid
from pathlib import Path

from plan_to_3d import convert
from plan_to_3d.find import looks_like_a_home

from . import geometry2d as g2
from . import layout, overlay

STEPS = [
    ("files", "Reading your files", 0, 8),
    ("trace", "Tracing walls, doors and windows", 8, 30),
    ("claude", "Claude is reading the plans and photos", 30, 84),
    ("build", "Building the 3D model", 84, 97),
    ("furnish", "Placing furniture and devices", 97, 100),
]
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".heic", ".webp"}


class Progress:
    def __init__(self, path: Path):
        self.path = path
        self.state = {"percent": 0.0, "step": "files", "message": "Starting", "steps": [
            {"key": k, "label": label, "status": "waiting"} for k, label, _, _ in STEPS],
            "done": False, "error": None, "started": time.time()}
        self.lock = threading.Lock()
        self.save()

    def step(self, key, message=None, fraction=0.0):
        with self.lock:
            idx = next(i for i, s in enumerate(STEPS) if s[0] == key)
            for i, s in enumerate(self.state["steps"]):
                s["status"] = "done" if i < idx else "active" if i == idx else s["status"] if s["status"] == "skipped" else "waiting"
            lo, hi = STEPS[idx][2], STEPS[idx][3]
            pct = lo + (hi - lo) * max(0.0, min(1.0, fraction))
            self.state.update(step=key, percent=round(max(self.state["percent"], pct), 1),
                              message=message or STEPS[idx][1])
        self.save()

    def skip(self, key, why):
        with self.lock:
            for s in self.state["steps"]:
                if s["key"] == key:
                    s["status"] = "skipped"
                    s["note"] = why
        self.save()

    def finish(self, home_id):
        with self.lock:
            for s in self.state["steps"]:
                if s["status"] != "skipped":
                    s["status"] = "done"
            self.state.update(percent=100.0, done=True, message="Your 3D home is ready", home_id=home_id)
        self.save()

    def fail(self, message):
        with self.lock:
            self.state.update(error=message, message=message)
        self.save()

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state))
        tmp.replace(self.path)


def new_home(data_dir: Path) -> tuple[str, Path]:
    hid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    d = data_dir / hid
    (d / "files").mkdir(parents=True)
    (d / "thumbs").mkdir()
    return hid, d


def start(home_dir: Path, files: list[dict], notes: str, home_name: str):
    """files: [{"name", "kind": "plan"|"photo", "room": str}] already saved in home_dir/files."""
    prog = Progress(home_dir / "job.json")
    t = threading.Thread(target=_run, args=(home_dir, files, notes, home_name, prog), daemon=True)
    t.start()
    return prog


def _run(home_dir, files, notes, home_name, prog):
    try:
        scene = build(home_dir, files, notes, home_name, prog)
        (home_dir / "home.json").write_text(json.dumps(scene, indent=1))
        prog.finish(home_dir.name)
    except Exception as e:  # noqa: BLE001 - shown to the person, details kept in the log
        traceback.print_exc()
        (home_dir / "error.txt").write_text(traceback.format_exc())
        prog.fail(f"Something went wrong: {e}")


# ---------------------------------------------------------------------------------------------------------------

def build(home_dir: Path, files, notes, home_name, prog):
    fdir = home_dir / "files"
    plans = [f for f in files if f["kind"] == "plan"]
    photos = [f for f in files if f["kind"] == "photo"]

    # 1. files ----------------------------------------------------------------
    prog.step("files")
    drawings = []
    for i, f in enumerate(plans):
        p = fdir / f["name"]
        if p.suffix.lower() == ".pdf":
            for n, page in enumerate(overlay.pdf_pages(str(p))):
                drawings.append((f"{f['name']}" + (f" page {n + 1}" if n else ""), page))
        else:
            drawings.append((f["name"], overlay.photo(str(p), 1800)))
        prog.step("files", f"Reading {f['name']}", (i + 1) / max(1, len(files)))
    photo_data = []
    for i, f in enumerate(photos):
        p = fdir / f["name"]
        try:
            overlay.thumbnail(str(p), str(home_dir / "thumbs" / (Path(f["name"]).stem + ".jpg")))
            photo_data.append((f["name"], f.get("room", ""), overlay.photo(str(p))))
        except Exception:  # noqa: BLE001 - an unreadable photo is skipped, not fatal
            traceback.print_exc()
        prog.step("files", f"Reading {f['name']}", (len(plans) + i + 1) / max(1, len(files)))

    # 2. trace ----------------------------------------------------------------
    best = None
    tried = []
    for i, f in enumerate(plans):
        prog.step("trace", f"Tracing {f['name']}", i / max(1, len(plans)))
        try:
            m, grey = convert(str(fdir / f["name"]), want_picture=True)
        except Exception as e:  # noqa: BLE001
            tried.append(f"{f['name']}: could not be traced ({e})")
            continue
        score = looks_like_a_home(m) * (1.3 if "PDF's own lines" in m["reading"].get("route", "") else 1.0)
        tried.append(f"{f['name']}: {len(m['rooms'])} rooms ({m['reading'].get('route', '')})")
        if m["rooms"] and (best is None or score > best[0]):
            best = (score, m, grey, f["name"])
    prog.step("trace", "Walls traced", 1.0)
    if best is None:
        raise RuntimeError("No floor plan could be read from these files. Add a PDF or a clear picture of the floor plan.")
    _, m, grey, plan_name = best

    # 3. Claude ---------------------------------------------------------------
    reading, usage, claude_note = None, None, None
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        prog.step("claude")
        from . import reader_claude
        a, b = overlay.annotated(m, grey)
        (home_dir / "traced.jpg").write_bytes(a)
        (home_dir / "plan_clean.jpg").write_bytes(b)
        rooms_text = "\n".join(f"{r['id']}: \"{r['name']}\", {r['area_m2']} m2" for r in m["rooms"])
        content = reader_claude.build_content(a, b, drawings, photo_data, rooms_text, notes)
        started = time.time()
        stop = threading.Event()
        written = [0.0]

        def tick():                                   # keep the bar moving while Claude thinks
            while not stop.wait(1.0):
                secs = time.time() - started
                think = 0.55 * (1 - math.exp(-secs / 70))
                prog.step("claude", f"Claude is studying your plans and photos ({int(secs)} s)" if written[0] == 0
                          else "Claude is writing the room layout",
                          think if written[0] == 0 else max(think, 0.55 + 0.45 * written[0]))

        def on_progress(frac, _words):
            if frac is not None:
                written[0] = frac

        ticker = threading.Thread(target=tick, daemon=True)
        ticker.start()
        try:
            reading, usage = reader_claude.read(content, on_progress)
            (home_dir / "claude_reading.json").write_text(json.dumps(reading, indent=1))
        except Exception as e:  # noqa: BLE001 - fall back to the tracing alone
            traceback.print_exc()
            claude_note = f"Claude could not be used ({e}); the model uses the tracing alone."
            prog.skip("claude", claude_note)
        finally:
            stop.set()
    else:
        claude_note = "No Claude key is set, so room names, sizes and furniture are the program's own guesses."
        prog.skip("claude", claude_note)

    # 4. build -----------------------------------------------------------------
    prog.step("build")
    scene = assemble(m, reading, photos, home_name, home_dir.name)
    scene["meta"].update(plan_file=plan_name, traced=tried, claude=usage, notes=[n for n in [claude_note] if n],
                         created=time.strftime("%Y-%m-%d %H:%M"))
    prog.step("furnish", "Placing furniture and devices", 0.5)
    return scene


# ---------------------------------------------------------------------------------------------------------------

def _key(text, used):
    k = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "room"
    base, n = k, 2
    while k in used:
        k, n = f"{base}_{n}", n + 1
    used.add(k)
    return k


def assemble(m, reading, photos, home_name, home_id):
    used: set[str] = set()
    by_id = {r["id"]: r for r in (reading or {}).get("rooms", [])}
    rooms = []
    for r in m["rooms"]:
        c = by_id.get(r["id"])
        if c is not None and not c.get("include", True):
            continue
        name = c["name"] if c else layout.nice_name(r["name"])
        kind = c["kind"] if c else layout.kind_from_name(r["name"])
        key = c["key"] if c and c["key"] not in used else _key(name, used)
        used.add(key)
        outdoor = c["outdoor"] if c else kind in layout.OUTDOOR_KINDS
        rooms.append({"key": key, "name": name, "kind": kind, "outdoor": outdoor, "group": None,
                      "outline": g2.tidy(r["outline"])})

    # cut rooms that are really two
    for s in (reading or {}).get("splits", []):
        target = next((r for r in rooms if r["key"] == s["room_key"]), None)
        if target is None or len(s["line"]) < 2 or len(s["parts"]) != 2:
            continue
        a, b = tuple(s["line"][0][:2]), tuple(s["line"][-1][:2])
        left, right = g2.split(target["outline"], a, b)
        if not left or not right or min(abs(g2.area(left)), abs(g2.area(right))) < 0.6:
            continue
        p0, p1 = s["parts"]
        if g2.inside(tuple(p0["point"][:2]), right) or g2.inside(tuple(p1["point"][:2]), left):
            left, right = right, left
        group = (target["group"] or target["key"]) if s["open"] else target["group"]
        rooms.remove(target)
        used.discard(target["key"])
        for part, shape in ((p0, left), (p1, right)):
            key = part["key"] if part["key"] not in used else _key(part["name"], used)
            used.add(key)
            rooms.append({"key": key, "name": part["name"], "kind": part["kind"], "outdoor": part["outdoor"],
                          "group": group, "outline": shape})
    for r in (reading or {}).get("added_rooms", []):
        shape = g2.tidy([tuple(p[:2]) for p in r["outline"] if len(p) >= 2])
        if len(shape) >= 3 and abs(g2.area(shape)) > 0.5:
            rooms.append({"key": _key(r["key"] or r["name"], used), "name": r["name"], "kind": r["kind"],
                          "outdoor": r["outdoor"], "group": None, "outline": shape})

    openings = [{"at": tuple(o["at"]), "width": o["width"], "kind": "door"} for o in m["openings"]]
    openings += [{"at": tuple(o["at"]), "width": o["width"], "kind": "window"} for o in m.get("windows", [])]
    openings += [{"at": (o["x"], o["y"]), "width": o["width"], "kind": o["kind"]} for o in (reading or {}).get("added_openings", [])]

    # true size
    scale_note = m["reading"].get("scale_from", "")
    f = 1.0
    sc = (reading or {}).get("scale") or {}
    thick = m["reading"].get("wall_thickness_m", 0.22)
    if sc.get("method") in ("width", "depth", "indoor_area") and sc.get("value", 0) > 0:
        pts = [p for r in rooms for p in r["outline"]]
        x0, y0, x1, y1 = g2.bbox(pts)
        if sc["method"] == "width":
            f = sc["value"] / (x1 - x0 + thick)
        elif sc["method"] == "depth":
            f = sc["value"] / (y1 - y0 + thick)
        else:
            f = math.sqrt(sc["value"] / max(1.0, sum(abs(g2.area(r["outline"])) for r in rooms if not r["outdoor"])))
        if 0.5 < f < 2.0:
            scale_note = sc.get("source") or "Claude, from the drawings"
        else:
            f, scale_note = 1.0, scale_note + " (Claude's size looked wrong and was not used)"

    pts = [p for r in rooms for p in r["outline"]]
    x0, y0, x1, y1 = g2.bbox(pts)
    cx, cy = (x0 + x1) / 2 * f, (y0 + y1) / 2 * f

    def T(p):
        return (round(p[0] * f - cx, 3), round(p[1] * f - cy, 3))

    for r in rooms:
        r["outline"] = [T(p) for p in r["outline"]]
    for o in openings:
        o["at"] = T(o["at"])
        o["width"] = o["width"] * (f if o["kind"] != "door" else min(f, 1.15))

    # which doors open to the outside
    def near_rooms(p):
        return [r for r in rooms if min(g2._dist_to_seg(p, a, b) for a, b in zip(r["outline"], r["outline"][1:] + r["outline"][:1])) < 0.4]
    for o in openings:
        nr = near_rooms(o["at"])
        o["to_outside"] = any(r["outdoor"] for r in nr) and any(not r["outdoor"] for r in nr)
        if o["kind"] == "window" and o["to_outside"]:
            o["kind"] = "full_window"            # glass onto a terrace usually runs floor to ceiling

    height = (reading or {}).get("wall_height_m") or 2.8
    height = max(2.4, min(4.0, height))
    walls = g2.walls_from_rooms(rooms, height=height, outer=max(0.18, min(0.32, thick * f)))
    g2.place_openings(walls, openings)

    doors = [o["at"] for o in openings if o["kind"] == "door"]
    windows = [o["at"] for o in openings if o["kind"] == "window"]

    # furniture: Claude's where it gave some for a room, otherwise the rules
    furniture = []
    claude_items: dict[str, list] = {}
    for it in (reading or {}).get("furniture", []):
        room = next((r for r in rooms if r["key"] == it["room_key"]), None)
        if room is None or it["type"] not in layout.SIZES:
            continue
        w, d = layout.SIZES[it["type"]]
        x, y = T((it["x"], it["y"]))
        item = {"type": it["type"], "x": x, "y": y, "rotation": round(it["rotation"] / 90) * 90 % 360 if abs(it["rotation"] / 90 - round(it["rotation"] / 90)) < 0.1 else it["rotation"] % 360,
                "width": it["width"] if 0.2 < it["width"] < 6 else w, "depth": it["depth"] if 0.2 < it["depth"] < 6 else d,
                "room": room["key"]}
        # anything whose middle is in the room stays; Claude reads fixtures off the drawing better than rules
        owner = next((r for r in rooms if g2.inside((x, y), r["outline"])), None)
        if owner is not None:
            item["room"] = owner["key"]
            fixed = item if item["type"] == "rug" else layout.nudge_inside(item, owner["outline"])
            if fixed is not None:
                claude_items.setdefault(owner["key"], []).append(fixed)
    for r in rooms:
        if r["key"] in claude_items:
            furniture += claude_items[r["key"]]
        else:
            furniture += layout.furnish(r, doors, windows)

    # devices
    devices = []
    claude_dev: dict[str, list] = {}
    for d in (reading or {}).get("devices", []):
        x, y = T((d["x"], d["y"]))
        owner = next((r for r in rooms if g2.inside((x, y), r["outline"])), None) or \
            next((r for r in rooms if r["key"] == d["room_key"]), None)
        if owner is None:
            continue
        if not g2.inside((x, y), owner["outline"]):
            x, y = g2.label_point(owner["outline"])
        claude_dev.setdefault(owner["key"], []).append({"room": owner["key"], "category": d["category"],
                                                       "name": d["name"] or d["category"], "x": x, "y": y})
    for r in rooms:
        items = [f_ for f_ in furniture if f_["room"] == r["key"]]
        devices += claude_dev.get(r["key"]) or layout.default_devices(r, items, doors, windows)
    for i, d in enumerate(devices):
        d["id"] = f"d{i + 1}"
        d["z"] = layout.HEIGHT[d["category"]]
        d["state"] = dict(layout.DEFAULT_STATE[d["category"]])
        d["x"], d["y"] = round(d["x"], 3), round(d["y"], 3)

    # photos to rooms
    photo_room = {p["file"]: p["room_key"] for p in (reading or {}).get("photos", [])}
    out_rooms = []
    for r in rooms:
        a = abs(g2.area(r["outline"]))
        lp = g2.label_point(r["outline"])
        out_rooms.append({"key": r["key"], "name": r["name"], "kind": r["kind"], "outdoor": r["outdoor"],
                          "group": r["group"], "outline": r["outline"], "area_m2": round(a, 1),
                          "label": [round(lp[0], 3), round(lp[1], 3)], "photos": []})
    for p in photos:
        key = photo_room.get(p["name"]) or _match_room(p.get("room") or Path(p["name"]).stem, out_rooms)
        room = next((r for r in out_rooms if r["key"] == key), None)
        if room:
            room["photos"].append(f"/api/homes/{home_id}/thumbs/{Path(p['name']).stem}.jpg")

    for w in walls:
        w["a"] = [round(v, 3) for v in w["a"]]
        w["b"] = [round(v, 3) for v in w["b"]]
        w["thickness"] = round(w["thickness"], 3)
    for it in furniture:
        for k in ("x", "y", "width", "depth"):
            it[k] = round(it[k], 3)
        it.pop("auto", None)

    pts = [p for r in out_rooms for p in r["outline"]]
    bx0, by0, bx1, by1 = g2.bbox(pts)
    indoor = sum(r["area_m2"] for r in out_rooms if not r["outdoor"])
    outdoor = sum(r["area_m2"] for r in out_rooms if r["outdoor"])
    return {
        "id": home_id,
        "name": home_name or (reading or {}).get("home_name") or "Home",
        "summary": (reading or {}).get("summary", ""),
        "wall_height": height,
        "bounds": [round(bx0, 2), round(by0, 2), round(bx1, 2), round(by1, 2)],
        "indoor_m2": round(indoor, 1), "outdoor_m2": round(outdoor, 1),
        "rooms": out_rooms, "walls": walls, "furniture": furniture, "devices": devices,
        "meta": {"scale_from": scale_note, "things_to_check": (reading or {}).get("things_to_check", [])},
    }


def _match_room(text, rooms):
    words = set(re.findall(r"[a-z]+", text.lower())) - {"room", "img", "photo", "image", "jpg", "the"}
    best, best_s = None, 0.0
    for r in rooms:
        rw = set(re.findall(r"[a-z]+", (r["name"] + " " + r["kind"].replace("_", " ")).lower()))
        s = len(words & rw) / (len(words) or 1)
        if "master" in words and r["kind"] == "master_bedroom":
            s += 0.5
        if s > best_s:
            best, best_s = r["key"], s
    return best if best_s >= 0.5 else None
