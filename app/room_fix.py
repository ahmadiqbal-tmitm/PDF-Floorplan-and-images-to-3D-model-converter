"""Fix one room from the resident's words and photos.

Claude is shown the model as it is now (the whole home, and a close-up of the room with every wall and opening
labelled), the original drawing, the photos, and what the resident wrote. It answers with a short list of changes
(add a door, make a window floor to ceiling, remove a wall, rename, refurnish...). Each change is checked before it
is applied, and the home as it was is kept so the change can be undone."""
from __future__ import annotations

import json
import math
import shutil
import threading
import time
import traceback
from pathlib import Path

import cv2
import numpy as np

from . import geometry2d as g2
from . import layout, overlay
from .reader_claude import DEVICES, FURNITURE, OPENING_KINDS, ROOM_KINDS, _num, _pt, ask_json

OPEN_COLOURS = {"door": (0, 140, 255), "opening": (0, 200, 120), "arch": (0, 200, 120), "window": (230, 160, 40),
                "full_window": (220, 200, 0), "glass_door": (200, 120, 0)}
WALL_COLOURS = {"interior": (95, 85, 100), "exterior": (40, 30, 45), "parapet": (60, 150, 60)}


# --- the home as it is now --------------------------------------------------------------------------------

def load(home_dir: Path):
    scene = json.loads((home_dir / "home.json").read_text())
    st = home_dir / "state.json"
    if st.is_file():
        s = json.loads(st.read_text())
        scene["devices"] = s.get("devices", scene["devices"])
        for r in scene["rooms"]:
            r["name"] = s.get("names", {}).get(r["key"], r["name"])
    return scene


def save(home_dir: Path, scene):
    (home_dir / "home.json").write_text(json.dumps(scene, indent=1))
    names = {r["key"]: r["name"] for r in scene["rooms"]}
    (home_dir / "state.json").write_text(json.dumps({"devices": scene["devices"], "names": names}))


def _wall_geo(w):
    (ax, ay), (bx, by) = w["a"], w["b"]
    L = math.hypot(bx - ax, by - ay) or 1e-6
    return ax, ay, (bx - ax) / L, (by - ay) / L, L


def touching_walls(scene, room):
    """Indexes of the walls that run along this room's edge."""
    out = []
    edges = list(zip(room["outline"], room["outline"][1:] + room["outline"][:1]))
    for i, w in enumerate(scene["walls"]):
        ax, ay, ux, uy, L = _wall_geo(w)
        n = max(2, int(L / 0.25))
        hits = 0
        for k in range(n + 1):
            p = (ax + ux * L * k / n, ay + uy * L * k / n)
            if min(g2._dist_to_seg(p, a, b) for a, b in edges) < w["thickness"] / 2 + 0.25:
                hits += 1
        if hits >= max(2, 0.3 * (n + 1)):
            out.append(i)
    return out


def render(scene, room_key):
    """(whole home picture, close-up picture with labels, wall indexes labelled) as JPEG bytes."""
    room = next(r for r in scene["rooms"] if r["key"] == room_key)
    ids = touching_walls(scene, room)
    font = cv2.FONT_HERSHEY_SIMPLEX

    def draw(box, k, labels):
        x0, y0, x1, y1 = box
        W, H = int((x1 - x0) * k), int((y1 - y0) * k)
        img = np.full((H, W, 3), 255, np.uint8)
        P = lambda p: (int(round((p[0] - x0) * k)), int(round((p[1] - y0) * k)))
        for gx in range(math.floor(x0), math.ceil(x1) + 1):
            cv2.line(img, P((gx, y0)), P((gx, y1)), (240, 222, 200) if gx % 5 else (215, 180, 140), 1)
            if labels or gx % 2 == 0:
                cv2.putText(img, str(gx), P((gx + 0.05, y0 + 12 / k)), font, 0.4, (160, 100, 40), 1, cv2.LINE_AA)
        for gy in range(math.floor(y0), math.ceil(y1) + 1):
            cv2.line(img, P((x0, gy)), P((x1, gy)), (240, 222, 200) if gy % 5 else (215, 180, 140), 1)
            if labels or gy % 2 == 0:
                cv2.putText(img, str(gy), P((x0 + 2 / k, gy - 3 / k)), font, 0.4, (160, 100, 40), 1, cv2.LINE_AA)
        for r in scene["rooms"]:
            col = (150, 235, 250) if r["key"] == room_key else (205, 235, 205) if r["outdoor"] else (238, 232, 242)
            cv2.fillPoly(img, [np.array([P(q) for q in r["outline"]], np.int32)], col)
        for f in scene["furniture"]:
            cs = layout.corners(f)
            cv2.polylines(img, [np.array([P(c) for c in cs], np.int32)], True, (170, 120, 200), 1, cv2.LINE_AA)
            if labels:
                c = np.mean(cs, axis=0)
                cv2.putText(img, f["type"].replace("_", " "), P((c[0] - 0.4, c[1])), font, 0.33, (140, 90, 170), 1, cv2.LINE_AA)
        for i, w in enumerate(scene["walls"]):
            ax, ay, ux, uy, L = _wall_geo(w)
            th = max(2, int(w["thickness"] * k))
            t = 0.0
            spans = []
            for o in w["openings"]:
                spans.append((t, o["t0"]))
                t = o["t1"]
            spans.append((t, L))
            for s0, s1 in spans:
                if s1 > s0:
                    cv2.line(img, P((ax + ux * s0, ay + uy * s0)), P((ax + ux * s1, ay + uy * s1)), WALL_COLOURS[w["kind"]], th)
            for j, o in enumerate(w["openings"]):
                a = (ax + ux * o["t0"], ay + uy * o["t0"])
                b = (ax + ux * o["t1"], ay + uy * o["t1"])
                cv2.line(img, P(a), P(b), OPEN_COLOURS.get(o["kind"], (0, 0, 255)), max(3, th // 2 + 2))
                if labels and i in ids:
                    m = ((a[0] + b[0]) / 2 + uy * 0.35, (a[1] + b[1]) / 2 - ux * 0.35)
                    cv2.putText(img, f"O{i}.{j + 1}", P(m), font, 0.45, OPEN_COLOURS.get(o["kind"], (0, 0, 255)), 2, cv2.LINE_AA)
            if labels and i in ids:
                m = (ax + ux * L / 2 - uy * 0.3, ay + uy * L / 2 + ux * 0.3)
                (tw, tht), _ = cv2.getTextSize(f"W{i}", font, 0.5, 2)
                x, y = P(m)
                cv2.rectangle(img, (x - 3, y - tht - 3), (x + tw + 3, y + 4), (255, 255, 255), -1)
                cv2.putText(img, f"W{i}", (x, y), font, 0.5, (30, 30, 200), 2, cv2.LINE_AA)
        for r in scene["rooms"]:
            if labels and not any(g2.inside(tuple(p), [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]) for p in [r["label"]]):
                continue
            x, y = P(r["label"])
            (tw, _), _ = cv2.getTextSize(r["name"], font, 0.5, 1)
            cv2.putText(img, r["name"], (x - tw // 2, y), font, 0.5, (20, 20, 20), 1, cv2.LINE_AA)
        return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()

    bx0, by0, bx1, by1 = scene["bounds"]
    whole = draw((bx0 - 1, by0 - 1, bx1 + 1, by1 + 1), 1500 / max(bx1 - bx0 + 2, by1 - by0 + 2), False)
    rx0, ry0, rx1, ry1 = g2.bbox(room["outline"])
    box = (rx0 - 2, ry0 - 2, rx1 + 2, ry1 + 2)
    close = draw(box, min(170, 1400 / max(box[2] - box[0], box[3] - box[1])), True)
    return whole, close, ids


# --- asking Claude ---------------------------------------------------------------------------------------

SYSTEM = """You correct one room of a home's 3D model, the way an architect would, from what the resident tells \
you and the photos they send. The resident knows their home; trust them over the drawing.

You see: "Whole home" (the model from above; the room being fixed is yellow), "Close-up" (the room with every \
wall labelled W<number> in a white box and every opening on those walls labelled O<wall>.<n>), the original \
drawing, any photos, and the room's details as text. Coordinates are metres on the grid shown (x to the right, \
y downwards).

Colours in the pictures: dark grey = walls (black outside walls, green low terrace walls), orange = door, \
green = doorway with no door, light blue = window, cyan = floor-to-ceiling glass, darker blue = glass sliding \
door, purple outlines = furniture.

Opening kinds: "door" (a door), "opening" (a square doorway with no door), "arch" (an open archway with a curved top, no door), "window" (a normal window with a \
sill), "full_window" (glass from floor to ceiling), "glass_door" (sliding glass door, e.g. to a terrace).

Make only the changes the resident asked for, plus what they clearly imply (a door between two rooms goes in the \
wall the two rooms share). Prefer changing openings to moving walls. Put a door near where the photo or drawing \
shows it; a normal door is 0.8 to 0.9 m wide, a double door or doorway 1.2 to 1.8 m. Don't put an opening where \
it would cross a wall corner.

Answer with one JSON object only, no other text, with every key present (empty lists or null when unused):
{
  "summary": "One or two plain sentences saying what you changed, for a non-technical person.",
  "questions": ["Only if something is unclear and you could not do it."],
  "openings_add": [{"wall": "W12", "x": 3.4, "y": 1.2, "width": 0.9, "kind": "door"}],
  "openings_change": [{"id": "O12.1", "kind": "full_window", "width": 0}],
  "openings_remove": ["O7.2"],
  "walls_remove": ["W5"],
  "rename": {"name": "Guest bedroom", "kind": "bedroom"},
  "furniture": null,
  "devices_add": [{"category": "light", "name": "Ceiling light", "x": 2.0, "y": 3.0}],
  "devices_remove": ["d12"]
}
- openings_add: x, y is the middle of the new opening, on or next to the named wall.
- openings_change: width 0 keeps the width; a new width stays centred on the old middle.
- walls_remove: only when the resident says two spaces are open to each other with no wall.
- rename: null to keep the name. Room kinds: """ + ", ".join(ROOM_KINDS) + """.
- furniture: null to keep it, or the complete new list for this room: [{"type", "x", "y", "rotation", "width", \
"depth"}], rotation = which way the item's back faces (0 top, 90 right, 180 bottom, 270 left), width/depth in \
metres, 0 for a standard size. Types: """ + ", ".join(FURNITURE) + """.
- devices: categories """ + ", ".join(DEVICES) + """."""


def room_text(scene, room, ids):
    lines = [f"Room being fixed: {room['name']} (key {room['key']}, kind {room['kind']}, {room['area_m2']} m2, "
             f"{'outdoor' if room['outdoor'] else 'indoor'}). Outline: {room['outline']}"]
    others = []
    for r in scene["rooms"]:
        if r["key"] != room["key"]:
            others.append(f"{r['name']} at {r['label']}")
    lines.append("Other rooms (name at middle): " + "; ".join(others))
    lines.append("Walls along this room:")
    for i in ids:
        w = scene["walls"][i]
        ax, ay, ux, uy, L = _wall_geo(w)
        ops = ", ".join(f"O{i}.{j + 1} {o['kind']} {o['t1'] - o['t0']:.2f} m wide, middle at "
                        f"({ax + ux * (o['t0'] + o['t1']) / 2:.2f}, {ay + uy * (o['t0'] + o['t1']) / 2:.2f})"
                        for j, o in enumerate(w["openings"])) or "no openings"
        lines.append(f"  W{i}: {w['kind']} from ({w['a'][0]:.2f}, {w['a'][1]:.2f}) to ({w['b'][0]:.2f}, {w['b'][1]:.2f}), "
                     f"{L:.2f} m long; {ops}")
    items = [f for f in scene["furniture"] if f["room"] == room["key"]]
    lines.append("Furniture in this room: " + (json.dumps([{k: f[k] for k in ("type", "x", "y", "rotation", "width", "depth")} for f in items]) or "none"))
    devs = [d for d in scene["devices"] if d["room"] == room["key"]]
    lines.append("Devices in this room: " + ("; ".join(f"{d['id']} {d['category']} '{d['name']}' at ({d['x']:.2f}, {d['y']:.2f})" for d in devs) or "none"))
    return "\n".join(lines)


def check(r):
    if not isinstance(r, dict):
        raise ValueError("not a JSON object")
    lst = lambda k: [x for x in (r.get(k) or []) if isinstance(x, dict)]
    out = {"summary": str(r.get("summary") or "")[:500], "questions": [str(q)[:300] for q in (r.get("questions") or [])][:3]}
    out["openings_add"] = [{"wall": str(x.get("wall", "")), "x": _num(x.get("x")), "y": _num(x.get("y")),
                            "width": _num(x.get("width"), 0.9), "kind": x.get("kind")}
                           for x in lst("openings_add") if x.get("kind") in OPENING_KINDS]
    out["openings_change"] = [{"id": str(x.get("id", "")), "kind": x.get("kind"), "width": _num(x.get("width"))}
                              for x in lst("openings_change") if x.get("kind") in OPENING_KINDS]
    out["openings_remove"] = [str(x) for x in (r.get("openings_remove") or [])]
    out["walls_remove"] = [str(x) for x in (r.get("walls_remove") or [])]
    rn = r.get("rename") if isinstance(r.get("rename"), dict) else None
    out["rename"] = {"name": str(rn.get("name") or "")[:40], "kind": rn.get("kind") if rn.get("kind") in ROOM_KINDS else None} if rn else None
    fur = r.get("furniture")
    out["furniture"] = None if not isinstance(fur, list) else [
        {"type": f["type"], "x": _num(f.get("x")), "y": _num(f.get("y")), "rotation": _num(f.get("rotation")),
         "width": _num(f.get("width")), "depth": _num(f.get("depth"))}
        for f in fur if isinstance(f, dict) and f.get("type") in FURNITURE]
    out["devices_add"] = [{"category": d["category"], "name": str(d.get("name") or d["category"])[:40],
                           "x": _num(d.get("x")), "y": _num(d.get("y"))} for d in lst("devices_add") if d.get("category") in DEVICES]
    out["devices_remove"] = [str(x) for x in (r.get("devices_remove") or [])]
    return out


# --- applying the changes -----------------------------------------------------------------------------------

def _wall_index(ref):
    try:
        return int(str(ref).lstrip("Ww"))
    except ValueError:
        return None


def _opening_ref(ref):
    try:
        w, j = str(ref).lstrip("Oo").split(".")
        return int(w), int(j) - 1
    except ValueError:
        return None


def apply(scene, room_key, ch, allowed):
    """Apply Claude's changes; returns a list of plain notes about anything that could not be done."""
    walls = scene["walls"]
    room = next(r for r in scene["rooms"] if r["key"] == room_key)
    skipped = []
    # change and remove first (they refer to openings as they are now)
    removed = set()
    for ref in ch["openings_remove"]:
        wo = _opening_ref(ref)
        if wo and 0 <= wo[0] < len(walls) and 0 <= wo[1] < len(walls[wo[0]]["openings"]):
            removed.add(wo)
        else:
            skipped.append(f"could not find opening {ref}")
    for c in ch["openings_change"]:
        wo = _opening_ref(c["id"])
        if not wo or not (0 <= wo[0] < len(walls)) or not (0 <= wo[1] < len(walls[wo[0]]["openings"])):
            skipped.append(f"could not find opening {c['id']}")
            continue
        w = walls[wo[0]]
        o = w["openings"][wo[1]]
        o["kind"] = c["kind"]
        if c["width"] > 0.3:
            _, _, _, _, L = _wall_geo(w)
            mid = (o["t0"] + o["t1"]) / 2
            o["t0"], o["t1"] = round(max(0.05, mid - c["width"] / 2), 3), round(min(L - 0.05, mid + c["width"] / 2), 3)
    for i, w in enumerate(walls):
        w["openings"] = [o for j, o in enumerate(w["openings"]) if (i, j) not in removed]
    # add
    for a in ch["openings_add"]:
        i = _wall_index(a["wall"])
        if i is None or not (0 <= i < len(walls)):
            # fall back to the nearest wall
            i = min(range(len(walls)), key=lambda k: _dist_to_wall((a["x"], a["y"]), walls[k]))
        w = walls[i]
        if _dist_to_wall((a["x"], a["y"]), w) > 0.8:
            skipped.append(f"a {a['kind'].replace('_', ' ')} was too far from wall W{i}")
            continue
        ax, ay, ux, uy, L = _wall_geo(w)
        t = (a["x"] - ax) * ux + (a["y"] - ay) * uy
        width = min(max(0.5, a["width"] or 0.9), L - 0.1)
        t0, t1 = max(0.05, t - width / 2), min(L - 0.05, t + width / 2)
        if t1 - t0 < 0.4:
            skipped.append(f"wall W{i} is too short for a {a['kind'].replace('_', ' ')}")
            continue
        if w["kind"] == "parapet":
            w["kind"] = "exterior"
        w["openings"] = [o for o in w["openings"] if o["t1"] <= t0 or o["t0"] >= t1]   # the new one replaces any it covers
        w["openings"].append({"t0": round(t0, 3), "t1": round(t1, 3), "kind": a["kind"]})
        w["openings"].sort(key=lambda o: o["t0"])
    # walls
    gone = sorted({i for i in (_wall_index(x) for x in ch["walls_remove"]) if i is not None and 0 <= i < len(walls) and i in allowed}, reverse=True)
    for i in gone:
        walls.pop(i)
    if len(gone) < len(ch["walls_remove"]):
        skipped.append("some walls it wanted to remove are not along this room, so they were left")
    # name
    if ch["rename"] and ch["rename"]["name"]:
        room["name"] = ch["rename"]["name"]
        if ch["rename"]["kind"]:
            room["kind"] = ch["rename"]["kind"]
    # furniture
    if ch["furniture"] is not None:
        keep = [f for f in scene["furniture"] if f["room"] != room_key]
        new = []
        for f in ch["furniture"]:
            w0, d0 = layout.SIZES[f["type"]]
            item = {"type": f["type"], "x": f["x"], "y": f["y"], "rotation": f["rotation"] % 360,
                    "width": f["width"] if 0.2 < f["width"] < 6 else w0, "depth": f["depth"] if 0.2 < f["depth"] < 6 else d0,
                    "room": room_key}
            fixed = item if f["type"] == "rug" else layout.nudge_inside(item, room["outline"])
            if fixed:
                new.append({k: (round(v, 3) if isinstance(v, float) else v) for k, v in fixed.items()})
            else:
                skipped.append(f"a {f['type'].replace('_', ' ')} did not fit in the room")
        scene["furniture"] = keep + new
    # devices
    drop = set(ch["devices_remove"])
    scene["devices"] = [d for d in scene["devices"] if not (d["id"] in drop and d["room"] == room_key)]
    n = max([int(d["id"][1:]) for d in scene["devices"] if d["id"][1:].isdigit()] or [0])
    for d in ch["devices_add"]:
        x, y = d["x"], d["y"]
        if not g2.inside((x, y), room["outline"]):
            x, y = g2.label_point(room["outline"])
        n += 1
        scene["devices"].append({"id": f"d{n}", "room": room_key, "category": d["category"], "name": d["name"],
                                 "x": round(x, 3), "y": round(y, 3), "z": layout.HEIGHT[d["category"]],
                                 "state": dict(layout.DEFAULT_STATE[d["category"]])})
    return skipped


def _dist_to_wall(p, w):
    return g2._dist_to_seg(p, tuple(w["a"]), tuple(w["b"]))


# --- the job ----------------------------------------------------------------------------------------------

class FixJob:
    def __init__(self, path: Path):
        self.path = path
        self.state = {"percent": 2, "message": "Starting", "done": False, "error": None, "started": time.time()}
        self.write()

    def update(self, **kw):
        self.state.update(kw)
        self.write()

    def write(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state))
        tmp.replace(self.path)


def running(home_dir: Path) -> bool:
    p = home_dir / "fix_job.json"
    if not p.is_file():
        return False
    s = json.loads(p.read_text())
    return not s.get("done") and not s.get("error") and time.time() - s.get("started", 0) < 900


def start(home_dir: Path, room_key: str, text: str, photos: list[str]):
    job = FixJob(home_dir / "fix_job.json")
    threading.Thread(target=_run, args=(home_dir, room_key, text, photos, job), daemon=True).start()


def _run(home_dir, room_key, text, photos, job):
    try:
        scene = load(home_dir)
        room = next(r for r in scene["rooms"] if r["key"] == room_key)
        job.update(percent=8, message="Drawing the room as it is now")
        whole, close, ids = render(scene, room_key)
        (home_dir / "fix_closeup.jpg").write_bytes(close)
        content = [{"type": "text", "text": "Whole home:"}, _img(whole), {"type": "text", "text": "Close-up:"}, _img(close)]
        plan = home_dir / "plan_clean.jpg"
        plan = plan if plan.is_file() else home_dir / "traced.jpg"
        if plan.is_file():
            content += [{"type": "text", "text": "The original drawing (its numbers and grid are not the model's):"}, _img(plan.read_bytes())]
        for name in photos:
            content += [{"type": "text", "text": f"Photo from the resident: {name}"}, _img(overlay.photo(str(home_dir / "files" / name)))]
        content.append({"type": "text", "text": room_text(scene, room, ids) + f"\n\nThe resident says: {text or '(no words; see the photos)'}"})
        started = time.time()
        stop = threading.Event()

        def tick():
            while not stop.wait(1.0):
                secs = time.time() - started
                job.update(percent=round(12 + 70 * (1 - math.exp(-secs / 40)), 1),
                           message=f"Claude is looking at {room['name']} ({int(secs)} s)")
        threading.Thread(target=tick, daemon=True).start()
        try:
            ch, usage = ask_json(SYSTEM, content, check, expected=3000)
        finally:
            stop.set()
        job.update(percent=88, message="Updating the model")
        # keep the home as it was, for undo
        hist = home_dir / "history"
        hist.mkdir(exist_ok=True)
        snap = hist / time.strftime("%Y%m%d-%H%M%S")
        snap.mkdir()
        for f in ("home.json", "state.json"):
            if (home_dir / f).is_file():
                shutil.copy(home_dir / f, snap / f)
        (snap / "note.json").write_text(json.dumps({"room": room_key, "text": text, "summary": ch["summary"]}))
        skipped = apply(scene, room_key, ch, set(ids))
        room = next(r for r in scene["rooms"] if r["key"] == room_key)
        for name in photos:                                  # the photos now belong to this room
            thumb = Path(name).stem + ".jpg"
            overlay.thumbnail(str(home_dir / "files" / name), str(home_dir / "thumbs" / thumb))
            url = f"/api/homes/{home_dir.name}/thumbs/{thumb}"
            if url not in room["photos"]:
                room["photos"].append(url)
        scene.setdefault("meta", {}).setdefault("fixes", []).append(
            {"room": room_key, "text": text, "summary": ch["summary"], "when": time.strftime("%Y-%m-%d %H:%M"), "claude": usage})
        save(home_dir, scene)
        job.update(percent=100, done=True, message="Done", summary=ch["summary"], questions=ch["questions"], skipped=skipped)
    except Exception as e:  # noqa: BLE001 - shown to the person
        traceback.print_exc()
        job.update(error=f"That didn't work: {e}")


def undo(home_dir: Path):
    hist = home_dir / "history"
    snaps = sorted(p for p in hist.iterdir() if p.is_dir()) if hist.is_dir() else []
    if not snaps:
        return None
    last = snaps[-1]
    note = json.loads((last / "note.json").read_text()) if (last / "note.json").is_file() else {}
    for f in ("home.json", "state.json"):
        if (last / f).is_file():
            shutil.copy(last / f, home_dir / f)
    shutil.rmtree(last)
    return note


def history_count(home_dir: Path) -> int:
    hist = home_dir / "history"
    return len([p for p in hist.iterdir() if p.is_dir()]) if hist.is_dir() else 0


def _img(data):
    import base64
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.standard_b64encode(data).decode()}}
