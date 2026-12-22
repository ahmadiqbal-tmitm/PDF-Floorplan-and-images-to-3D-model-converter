"""Plan file in, house map out. Everything runs on this computer; nothing is sent anywhere.

    python -m plan_to_3d plan.pdf --width 12.4 -o house_map.json --preview check.png

The size of the home: a plan rarely says its size in a way a program can read, so one real measurement is
given along with it. Any of these will do:

  --measure x1,y1,x2,y2,metres   two points on the plan and the real distance between them. The points are
                                 fractions of the picture (0,0 top left; 1,1 bottom right). This is what an
                                 app would send after someone taps the two ends of a wall and types its length.
  --width / --depth              the full width (left to right on the page) or depth of the home in metres,
                                 outside wall to outside wall.

A computer-drawn PDF that prints its scale ("1:100") needs nothing. With no measurement the size is guessed
from the doors (about 0.85 m each) and marked as a guess.
"""
from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path

import numpy as np

from . import find, freeform, geometry, names, pdf_lines, pens, picture


def _from_picture(grey, labels, width_m, depth_m, measure, known=None):
    """Try the picture as it is, then with hollow walls filled in. Square plans go to the square-wall reader,
    anything slanted to the any-angle one. Keeps whichever reading finds rooms."""
    best = None
    small = picture.shrink(grey)
    px_per_m, scale_from = None, ""
    if measure:
        x1, y1, x2, y2, metres = measure
        px_per_m = math.hypot((x2 - x1) * small.shape[1], (y2 - y1) * small.shape[0]) / metres
        scale_from = "the measurement you gave"
    if known:
        px_per_m, scale_from = 1 / known, "another file"
    _, dark0, t0, _ = picture.prepare(small)
    # Two thin lines with a wide strip of white between them: the walls are drawn hollow.
    order = (True, False) if picture.hollow_gap(dark0) >= 2 * max(t0, 1) else (False, True)
    given = px_per_m
    for hollow in order:
        g, dark, t, notes = picture.prepare(small, hollow, given)
        if t < 3:
            continue
        px_per_m = given
        square = picture.squareness(dark, t) >= 0.9
        m = None
        if square:
            walls, thin = picture.walls_and_lines(dark, t)
            scale = 1 / px_per_m if px_per_m else None
            if walls and not scale and (width_m or depth_m):
                scale = (width_m / (max(r[2] for r in walls) - min(r[0] for r in walls)) if width_m
                         else depth_m / (max(r[3] for r in walls) - min(r[1] for r in walls)))
                scale_from = "the width you gave" if width_m else "the depth you gave"
            m = geometry.build_map(walls, thin, labels(g), scale, scale_from)
            m["reading"]["route"] = "the picture, square walls" + (", drawn hollow" if hollow else "")
        if not m or not m["rooms"]:
            if not px_per_m and (width_m or depth_m):
                ys, xs = np.nonzero(freeform.wall_mask(dark, t))
                if len(xs):
                    px_per_m = (xs.max() - xs.min()) / width_m if width_m else (ys.max() - ys.min()) / depth_m
                    scale_from = "the width you gave" if width_m else "the depth you gave"
            m = freeform.build_map(dark, t, labels(g), px_per_m, scale_from)
            m["reading"]["route"] = "the picture, walls at any angle" + (", drawn hollow" if hollow else "")
        m["reading"]["check"] = notes + m["reading"]["check"]
        if best is None or len(m["rooms"]) > len(best[0]["rooms"]):
            best = (m, g)
        if len(m["rooms"]) >= 2:
            break
    if best is None:
        m = geometry.build_map([], [], [])
        m["reading"]["route"] = "the picture"
        best = (m, picture.shrink(grey))
    return best


def _from_pens(path, crop, turn, width_m, depth_m, measure, read_names, known=None):
    """A PDF whose walls are thin outlines on a pen of their own. Each likely pen is tried as the walls; the one
    that fences in the most floor wins. Returns (map, page picture) or None."""
    found = pens.read(path, crop, turn)
    if not found or not found["pens"]:
        return None
    h, w = found["ink"].shape
    px_per_m, scale_from = None, ""
    if measure:
        x1, y1, x2, y2, metres = measure
        px_per_m, scale_from = math.hypot((x2 - x1) * w, (y2 - y1) * h) / metres, "the measurement you gave"
    if known:
        px_per_m, scale_from = 1 / known, "another file"
    best = None
    for pen, mask, segs in found["pens"]:
        filled, strip = pens.fill_between(segs, mask.shape, px_per_m)
        if not strip:
            continue
        dark, t = mask | filled, strip + 2
        ppm, how = px_per_m, scale_from
        if not ppm and (width_m or depth_m):
            ys, xs = np.nonzero(freeform.wall_mask(dark, t, True))
            if len(xs):
                ppm = (xs.max() - xs.min()) / width_m if width_m else (ys.max() - ys.min()) / depth_m
                how = "the width you gave" if width_m else "the depth you gave"
        arcs = [a for a in found["arcs"] if (0.5 * ppm <= a[2] <= 1.3 * ppm if ppm else 2.5 * t <= a[2] <= 9 * t)]
        panes = pens.glass(found["lines"], pen, t, mask.shape)
        m = freeform.build_map(dark, t, [], ppm, how, ink=found["ink"] & ~mask, arcs=arcs, clean=True, glass=panes)
        fair = [r["area_m2"] for r in m["rooms"]]
        score = sum(fair) * m["reading"]["metres_per_unit"] ** -2 if len(fair) >= 3 else 0
        if score and (best is None or score > best[0]):
            best = (score, dark, t, ppm, how, arcs, mask, panes)
    if best is None:
        return None
    _, dark, t, ppm, how, arcs, mask, panes = best
    labels = names.read(found["page"]) if read_names else []
    m = freeform.build_map(dark, t, labels, ppm, how, ink=found["ink"] & ~mask, arcs=arcs, clean=True, glass=panes, home=found["home"])
    if found["home"] is not None:
        m["reading"]["check"].insert(0, "The sheet tints one home; only the rooms in the tinted part were kept.")
    m["reading"]["route"] = "the PDF's own lines, walls drawn as outlines"
    return m, found["page"]


def _read(path, is_pdf, width_m, depth_m, measure, crop, turn, read_names, metres_per_unit):
    """Read one file at one place and one way up. Returns (map, picture it was read from)."""
    m = grey = None
    if is_pdf and not crop:
        walls, thin, pdf_labels, scale, size, notes = pdf_lines.read(path)
        if walls:
            scale_from = "the scale printed on the plan" if scale else ""
            if metres_per_unit:
                scale, scale_from = metres_per_unit, "another file"
            elif measure:
                x1, y1, x2, y2, metres = measure
                scale, scale_from = metres / math.hypot((x2 - x1) * size[0], (y2 - y1) * size[1]), "the measurement you gave"
            elif width_m or depth_m:
                scale = (width_m / (max(r[2] for r in walls) - min(r[0] for r in walls)) if width_m
                         else depth_m / (max(r[3] for r in walls) - min(r[1] for r in walls)))
                scale_from = "the width you gave" if width_m else "the depth you gave"
            m = geometry.build_map(walls, thin, pdf_labels, scale, scale_from)
            m["reading"]["route"] = "the PDF's own lines"
            m["reading"]["check"] = notes + m["reading"]["check"]
            if not m["rooms"]:
                m = None
    if is_pdf:
        # Walls drawn as outlines? Read it that way too, and keep whichever reading finds clearly more rooms.
        got = _from_pens(path, crop, turn, width_m, depth_m, measure, read_names, metres_per_unit)
        if got and got[0]["rooms"] and (m is None or len(got[0]["rooms"]) > 1.5 * len(m["rooms"])):
            if m is not None:
                got[0]["reading"]["check"].append(f"Read as outlined walls ({len(got[0]['rooms'])} rooms); reading the thick lines as walls gave only {len(m['rooms'])}.")
            m, grey = got
    if m is None:
        if is_pdf:
            grey = pdf_lines.as_picture(path, long_side=int(picture.MAX_SIDE / max(1e-3, max(crop[2] - crop[0], crop[3] - crop[1]) if crop else 1)))
        else:
            grey = picture.load(path)
        if crop:
            h, w = grey.shape
            grey = grey[int(crop[1] * h):int(crop[3] * h), int(crop[0] * w):int(crop[2] * w)]
        if turn:
            grey = np.ascontiguousarray(np.rot90(grey, turn % 4))

        def labels(g):
            return names.read(g) if read_names else []

        m, grey = _from_picture(grey, labels, width_m, depth_m, measure, metres_per_unit)
    dropped = find.main_building(m)
    if m["rooms"] and "turned_deg" in m["reading"]:      # the size of the home is the size of what was kept
        pts = [q for r in m["rooms"] for q in r["outline"]]
        thick = m["reading"]["wall_thickness_m"]
        m["reading"]["size_m"] = [round(max(q[i] for q in pts) - min(q[i] for q in pts) + thick, 2) for i in (0, 1)]
    if dropped:
        unnamed = sum(r["name"].startswith("Room ") for r in m["rooms"])
        m["reading"]["check"] = [c for c in m["reading"]["check"] if "have no name yet" not in c]
        if unnamed:
            m["reading"]["check"].append(f"{unnamed} of {len(m['rooms'])} rooms have no name yet.")
        m["reading"]["check"].append(f"{dropped} stray shape{'s' if dropped > 1 else ''} away from the home {'were' if dropped > 1 else 'was'} left out.")
    return m, grey


def _look(path, is_pdf, crop, long_side=1600):
    """The (cropped) page or picture, for a quick look."""
    if is_pdf:
        look = pdf_lines.as_picture(path, long_side=int(long_side / max(1e-3, max(crop[2] - crop[0], crop[3] - crop[1]) if crop else 1)))
    else:
        look = picture.load(path)
    if crop:
        h, w = look.shape
        look = look[int(crop[1] * h):int(crop[3] * h), int(crop[0] * w):int(crop[2] * w)]
    return look


def _zoom(path, is_pdf, crop, said):
    """Narrow the place down to the drawing itself, so it is read as large as possible."""
    box = find.tighten(_look(path, is_pdf, crop), 0.85 if crop else 0.5)
    if box is None:
        return crop
    x0, y0, x1, y1 = crop or (0.0, 0.0, 1.0, 1.0)
    if crop is None:
        said.append("The drawing fills only part of the page; the empty part was left out.")
    return (x0 + box[0] * (x1 - x0), y0 + box[1] * (y1 - y0), x0 + box[2] * (x1 - x0), y0 + box[3] * (y1 - y0))


def convert(path: str | Path, width_m: float | None = None, depth_m: float | None = None, measure=None,
            crop=None, read_names: bool = True, want_picture: bool = False, turn: int | None = None,
            metres_per_unit: float | None = None, page: int | None = None):
    """Returns the map (and, if asked, the picture it was read from). The map's "reading" part says how it went.

    Nothing but the file is needed. Left to itself the converter finds the plan on a larger sheet and works out
    which way up it is, and says in reading["check"] when it was not sure. To overrule it:

    crop     (left, top, right, bottom) as fractions of the page, to pick the home out of a larger sheet
    turn     quarter turns to the left (0, 1, 2 or 3) for a plan drawn sideways on its page
    measure  (x1, y1, x2, y2, metres), the points as fractions of the picture after cropping and turning
    metres_per_unit  the scale, when an earlier reading of this same file (same crop and turn) has settled it
    page     which page of a PDF to read, counting from 1 (left out: the first)
    """
    path, started = str(path), time.time()
    with open(path, "rb") as f:
        is_pdf = f.read(5).startswith(b"%PDF")
    if page is not None and int(page) != 1:
        if not is_pdf:
            raise ValueError(f"{path} is a picture, so it has one page only.")
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:          # read that page as a PDF of its own
            alone = pdf_lines.one_page(path, int(page), str(Path(tmp) / "page.pdf"))
            got = convert(alone, width_m, depth_m, measure, crop, read_names, want_picture, turn, metres_per_unit)
        m = got[0] if want_picture else got
        m["reading"].update(page=int(page), seconds=round(time.time() - started, 2))
        return got
    said = []
    if measure:                                             # the caller has pointed at the picture as it is: leave it be
        crop = crop or (0.0, 0.0, 1.0, 1.0)
        crop = None if tuple(crop) == (0.0, 0.0, 1.0, 1.0) else crop
        turn = turn or 0
    elif crop is None and is_pdf:                           # where on the sheet is the plan?
        best = None
        for place, why in find.places(path):
            m, _ = _read(path, True, None, None, None, place, 0, False, None)
            score = find.looks_like_a_home(m)
            # a pasted picture is read larger than the whole page, so it wins a tie with the whole page
            if best is None or score > best[0] * 1.15 or (place is not None and best[1] is None and score >= best[0] > 0):
                best = (score, place, why)
            if place is not None and score >= 5:
                break                                       # a clear home in a marked place: look no further
        crop = best[1]
        if crop is not None:
            said.append(f"The plan was found in {best[2]}; the rest of the sheet was left out.")
        if crop is not None and "picture" in best[2]:       # zoom in on the drawing itself
            crop = _zoom(path, True, crop, said)
    elif crop is None:
        crop = _zoom(path, False, None, said)
    if turn is None:                                        # which way up is it?
        turn, sure = (find.typed_turn(path), True) if is_pdf else (None, True)
        if turn is None and read_names:
            turn, sure = find.read_turn(picture.shrink(_look(path, is_pdf, crop)))
        turn = turn or 0
        if turn:
            said.append("The plan is drawn sideways on its page; it was turned upright." if turn != 2 else "The plan is drawn upside down; it was turned upright.")
        if not sure:
            said.append("Which way up the plan is was not clear from its words. Check that it is not sideways.")
    m, grey = _read(path, is_pdf, width_m, depth_m, measure, crop, turn, read_names, metres_per_unit)
    m["reading"]["check"] = said + m["reading"]["check"]
    m["reading"].update(crop=list(crop) if crop else None, turn=turn, page=1, seconds=round(time.time() - started, 2))
    return (m, grey) if want_picture else m


def _numbers(text, count):
    vals = [float(v) for v in text.split(",")]
    if len(vals) != count:
        raise argparse.ArgumentTypeError(f"needs {count} numbers separated by commas")
    return vals


def main(argv=None):
    p = argparse.ArgumentParser(prog="plan_to_3d", description="Turn floor plans (PDF, PNG or JPG) of one home into one walls-and-doors map. "
                                "Give several files of the same home and each adds what it is good for.")
    p.add_argument("plan", nargs="+")
    p.add_argument("--width", type=float, help="full width of the home in metres (left to right on the page)")
    p.add_argument("--depth", type=float, help="full depth of the home in metres (top to bottom on the page)")
    p.add_argument("--measure", action="append", help="x1,y1,x2,y2,metres: two points (fractions of the picture) and the real distance")
    p.add_argument("--crop", action="append", help="left,top,right,bottom as fractions of the page, to pick the home out of a larger sheet")
    p.add_argument("--turn", action="append", help="quarter turns to the left (1, 2 or 3) for a plan drawn sideways")
    p.add_argument("--page", action="append", help="which page of a PDF to read, counting from 1 (left out: the first)")
    p.add_argument("--kind", action="append", help="plan or photo (a photo of a room), one per file; left out, it is judged from the picture")
    p.add_argument("--no-names", action="store_true", help="do not try to read room names from a picture")
    p.add_argument("--earlier", help="the map made last time (JSON): rooms, names and doors marked as fixed by hand in it are kept")
    p.add_argument("-o", "--out", default="house_map.json")
    p.add_argument("--preview", help="also save a picture of what was found, to check by eye")
    a = p.parse_args(argv)

    def nth(values, i, count):                          # --crop, --turn, --measure, --page (and --kind): one per file, in order; "-" skips a file
        v = values[i] if values and i < len(values) else None
        return None if v in (None, "-") else (int(v) if count == 1 else _numbers(v, count))

    sources = [{"path": f, "crop": nth(a.crop, i, 4), "turn": nth(a.turn, i, 1), "measure": nth(a.measure, i, 5), "page": nth(a.page, i, 1),
                "width_m": a.width if i == 0 else None, "depth_m": a.depth if i == 0 else None} for i, f in enumerate(a.plan)]
    for i, s in enumerate(sources):
        kind = a.kind[i] if a.kind and i < len(a.kind) else None
        if kind in ("plan", "photo"):
            s["kind"] = kind
    from .combine import _is_photo
    # One file and a --preview: read it alone, to draw over its picture. Otherwise convert_many, which also says
    # what is still unknown (reading.missing) and what each file gave, even for a single file.
    if len(sources) == 1 and not a.earlier and a.preview and not _is_photo(sources[0]):
        s = sources[0]
        m, grey = convert(s["path"], s["width_m"], s["depth_m"], s["measure"], s["crop"], not a.no_names, want_picture=True, turn=s["turn"], page=s["page"])
    else:
        from .combine import convert_many
        m, grey = convert_many(sources, read_names=not a.no_names, earlier=json.loads(Path(a.earlier).read_text()) if a.earlier else None), None
    Path(a.out).write_text(json.dumps(m, indent=1, ensure_ascii=False))
    if a.preview:
        from . import preview
        if grey is None:
            m = dict(m, reading=dict(m["reading"], route="the PDF's own lines"))      # no one picture to draw over
        preview.save(m, a.preview, grey)
    r = m["reading"]
    print(f"{len(m['rooms'])} rooms, {len(m['openings'])} doors, {len(m['windows'])} windows, "
          f"{r['size_m'][0]} m by {r['size_m'][1]} m, read from {r['route']} in {r['seconds']} s.")
    print("Size from:", r["scale_from"])
    for src in r.get("sources", []):
        print(f"{src['file']} gave: " + "; ".join(src["gave"]))
    for line in r["check"]:
        print(" -", line)
    for line in r.get("missing", []):
        print("Still unknown:", line)
    if not m["rooms"]:
        raise SystemExit("No rooms could be read from these files.")


if __name__ == "__main__":
    main()
