"""Claude looks at the plans, the converter's first reading and the room photos, and returns what a person
would fix by hand: room names, rooms the converter ran together, the true size, furniture and devices.

It is sent the pictures only; nothing is stored by this program anywhere but this computer."""
from __future__ import annotations

import base64
import json
import os
import time

ROOM_KINDS = ["living", "dining", "family", "kitchen", "bedroom", "master_bedroom", "bathroom", "toilet", "dressing",
              "corridor", "entrance", "laundry", "maid_room", "store", "office", "terrace", "balcony", "garden",
              "garage", "stairs", "shaft", "other"]
FURNITURE = ["bed_double", "bed_single", "nightstand", "wardrobe", "dresser", "sofa", "armchair", "coffee_table",
             "tv_unit", "rug", "dining_table", "chair", "desk", "bookshelf", "kitchen_counter", "kitchen_island",
             "fridge", "cooker", "toilet", "sink", "bathtub", "shower", "washing_machine", "plant",
             "outdoor_lounger", "outdoor_table", "outdoor_sofa", "shelves", "column", "bench", "open_shelves", "booth"]
DEVICES = ["light", "lamp", "ac", "curtain", "voice_spot"]
OPENING_KINDS = ["door", "opening", "arch", "window", "full_window", "glass_door"]

TEMPLATE = """{
  "home_name": "Flat 12",
  "summary": "One sentence.",
  "things_to_check": ["..."],
  "scale": {"method": "width", "value": 21.5, "source": "dimension strings on the site plan"},
  "wall_height_m": 2.8,
  "rooms": [{"id": 1, "key": "living", "name": "Living room", "kind": "living", "outdoor": false, "include": true}],
  "splits": [{"room_key": "living", "line": [[10.2, 3.0], [10.2, 9.5]], "open": true,
              "parts": [{"key": "dining", "name": "Dining", "kind": "dining", "outdoor": false, "point": [8.0, 6.0]},
                        {"key": "living_area", "name": "Living room", "kind": "living", "outdoor": false, "point": [12.5, 6.0]}]}],
  "added_rooms": [{"key": "...", "name": "...", "kind": "...", "outdoor": false, "outline": [[0, 0], [3, 0], [3, 2], [0, 2]]}],
  "added_openings": [{"x": 4.1, "y": 2.0, "width": 0.9, "kind": "door"}],
  "furniture": [{"room_key": "master_bed", "type": "bed_double", "x": 3.1, "y": 6.2, "rotation": 270, "width": 1.8, "depth": 2.1}],
  "devices": [{"room_key": "master_bed", "category": "light", "name": "Ceiling light", "x": 3.5, "y": 6.0}],
  "photos": [{"file": "IMG_0042.jpg", "room_key": "kitchen"}]
}"""


SYSTEM = """You turn a home's floor plans into an accurate, furnished 3D model. A program has already traced the \
walls from the drawing; you correct and complete its reading, the way a careful architect would by hand.

Coordinates. "Image A" shows the traced rooms as coloured outlines, each with a number in a circle, over the plan, \
with a grid labelled in "plan units" (one grid square = one unit; x grows to the right, y grows downwards). Orange \
dots are doors it found, blue dots windows. Every x, y you return is in these plan units, read off that grid. \
"Image B" is the same view without the drawing on top, for reading small print and fixtures.

Rotation of furniture: which way the item's back faces. 0 = back towards the top of Image A, 90 = back towards the \
right, 180 = back towards the bottom, 270 = back towards the left. The back is the headboard of a bed, the cistern \
of a toilet, the back of a sofa, the wall side of a counter, wardrobe, desk or TV unit.

What to return:
- rooms: one entry for EVERY numbered room. A short unique key (like "master_bed"), a natural name as people say \
it ("Master bedroom", "Guest bath", "Kitchen") taken from the plan's labels, the kind, outdoor (true for terraces, \
balconies, gardens), include (false only for something that is not part of this home, e.g. a neighbour's space). \
Small spaces with no label: work out what they are from the fixtures and doors (shower, WC, duct, cupboard). A \
duct or shaft is kind "shaft".
- splits: where one traced room is really two or more labelled spaces (e.g. "Living" and "Dining" in one outline, \
"Family" and "Kitchen", an "Open terrace" and a "Covered terrace"), cut it with a straight line (two points, in plan \
units, crossing the room fully). Give exactly two parts, each with a point clearly inside it, so the cut piece can \
be told apart. "open": true when the drawing shows no wall along the cut. To cut a room into three, cut it, then \
cut one of the parts (refer to the part's key). Only cut where the plan clearly shows separate labelled zones.
- added_rooms: only for rooms the tracing clearly missed. Usually empty.
- added_openings: the tracing often misses doors. Check every room: each must have the doors and doorways the \
plan shows (a door swing, a gap in the wall, or an archway), and every indoor room must be reachable. Add each \
missing one at its middle (x, y on the wall line), with its width. Use "door" for a door, "opening" for a doorway \
or archway with no door (for example between an entrance lobby and a living room), "full_window" for \
floor-to-ceiling glass and "glass_door" for sliding glass doors to a terrace. Where you cut a room with a split \
that is not open, add the door or doorway on the cut that the plan shows.
- scale: the tracing's size is a guess. Find the true size from the drawings: dimension strings on any plan \
(sum them where needed), a printed scale bar, or a stated area. "width" = the home's full extent along Image A's \
x axis in metres, outside wall to outside wall, including terraces if the traced outline includes them; "depth" \
the same along y; "indoor_area" = total indoor floor area in m2 (use only if no length is available). Say where \
you found it. Use "keep" only if nothing gives the size. Watch for drawings turned relative to Image A.
- wall_height_m: from sections or elevations if given, else 2.8 (3.0 for generous apartments with tall glazing).
- furniture: place every fixture drawn on the plan (WCs, basins, baths, showers, kitchen counters, hob, fridge \
spaces, wardrobes) where it is drawn, then sensible furniture for each room (beds with nightstands, sofas, dining \
table with chairs, TV units, desks, rugs, plants, terrace loungers and tables). If a room photo is given, furnish \
that room to match what the photo shows (number of seats, bed size, where things stand relative to windows). Keep \
items inside their room and clear of doors. width and depth in metres (the item's own width and depth before \
rotation); 0 means a standard size. Chairs around a table are placed automatically; do not list them.
- devices: smart-home points for the resident to control. A ceiling "light" in every indoor room (two or three \
in large rooms, spread out), "lamp" beside beds and sofas, no AC points, "curtain" at each main window of bedrooms and living spaces (at the window), and a \
"voice_spot" (a speaker with a microphone the resident talks to) in the living room, kitchen, master bedroom and \
any other main room. Short clear names ("Ceiling light", "Bedside lamp", "Window curtain", "Voice spot"). \
Terraces get lights too.
- photos: which room each photo shows. Use its file name, any text in it, and what it shows.
- home_name: a short name (the unit or flat number if given, e.g. "Flat 12"), summary: one sentence about the \
home, things_to_check: anything you were unsure of, in plain words for a non-technical person (at most 5).

Allowed values (use exactly these words):
- room kind: """ + ", ".join(ROOM_KINDS) + """
- furniture type: """ + ", ".join(FURNITURE) + """
- device category: """ + ", ".join(DEVICES) + """
- scale method: width, depth, indoor_area, keep
- added opening kind: door, opening, arch (an open archway with a curved top), window, full_window, glass_door

Answer with one JSON object only (no other text, no code fences), shaped like this example; every key must be present (use empty lists where there is nothing):
""" + TEMPLATE


def _image(data: bytes) -> dict:
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.standard_b64encode(data).decode()}}


def build_content(overlay_a, overlay_b, drawings, photos, rooms_text, notes):
    """drawings: [(label, jpeg)], photos: [(file name, room name given, jpeg)]."""
    c = [{"type": "text", "text": "Image A: the traced rooms with numbers and the plan-unit grid."}, _image(overlay_a),
         {"type": "text", "text": "Image B: the same view, drawing only."}, _image(overlay_b)]
    for label, data in drawings:
        c += [{"type": "text", "text": f"Drawing: {label}"}, _image(data)]
    for name, given, data in photos:
        c += [{"type": "text", "text": f"Room photo, file \"{name}\"" + (f", said to be: {given}" if given else "")}, _image(data)]
    c.append({"type": "text", "text": "The tracing found these rooms (names read by machine, often wrong; sizes "
              "from the guessed scale):\n" + rooms_text + ("\n\nFrom the resident: " + notes if notes else "") +
              "\n\nReturn the corrected, furnished reading."})
    return c


def read(content, on_progress=None, model=None):
    """Ask Claude to read the plans. on_progress(fraction 0..1 or None, words) is called as the answer streams in."""
    return ask_json(SYSTEM, content, clean, on_progress, expected=24000, model=model)


def ask_json(system, content, check, on_progress=None, expected=8000, model=None, effort="high"):
    """Send one request, read one JSON object back and pass it through check(); asks once more if it is not valid."""
    import anthropic
    client = anthropic.Anthropic(max_retries=3, timeout=900)
    model = model or os.environ.get("PLAN_MODEL") or "claude-opus-5-5"
    started = time.time()
    messages = [{"role": "user", "content": content}]
    for attempt in range(2):
        final = _ask(client, model, system, messages, on_progress, started, expected, effort)
        if final.stop_reason == "refusal":
            raise RuntimeError("Claude declined to read these files.")
        text = "".join(b.text for b in final.content if b.type == "text")
        try:
            return check(_json(text)), _usage(final, started)
        except (ValueError, KeyError, TypeError) as e:
            if attempt:
                raise RuntimeError(f"Claude's answer could not be read ({e}).")
            messages = messages + [{"role": "assistant", "content": final.content},
                                   {"role": "user", "content": f"That was not valid JSON ({e}). Send the whole JSON object again, nothing else."}]
    raise RuntimeError("unreachable")


def _ask(client, model, system, messages, on_progress, started, expected, effort):
    got = 0
    with client.beta.messages.stream(
        model=model,
        max_tokens=64000,
        system=system,
        thinking={"type": "adaptive"},
        output_config={"effort": effort},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=messages,
    ) as stream:
        for event in stream:
            if event.type == "content_block_delta" and getattr(event.delta, "type", "") == "text_delta":
                got += len(event.delta.text)
                if on_progress:
                    on_progress(min(1.0, got / expected), "Writing")
            elif on_progress and got == 0:
                on_progress(None, f"Thinking ({int(time.time() - started)} s)")
        return stream.get_final_message()


def _json(text):
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b < a:
        raise ValueError("no JSON object in the answer")
    return json.loads(text[a:b + 1])


def _usage(final, started):
    u = final.usage
    return {"model": final.model, "input_tokens": u.input_tokens, "output_tokens": u.output_tokens,
            "seconds": round(time.time() - started, 1)}


def _num(v, default=0.0):
    try:
        f = float(v)
        return f if f == f and abs(f) < 1e6 else default
    except (TypeError, ValueError):
        return default


def _pt(v):
    if isinstance(v, (list, tuple)) and len(v) >= 2:
        return [_num(v[0]), _num(v[1])]
    if isinstance(v, dict):
        return [_num(v.get("x")), _num(v.get("y"))]
    return None


def clean(r):
    """Check every part of Claude's answer and drop or repair what does not fit, so the builder can trust it."""
    if not isinstance(r, dict):
        raise ValueError("the answer is not a JSON object")
    kinds = set(ROOM_KINDS)
    lst = lambda k: [x for x in (r.get(k) or []) if isinstance(x, dict)]
    kind = lambda k: k if k in kinds else "other"
    out = {"home_name": str(r.get("home_name") or "")[:60], "summary": str(r.get("summary") or "")[:300],
           "things_to_check": [str(t)[:300] for t in (r.get("things_to_check") or [])][:6],
           "wall_height_m": _num(r.get("wall_height_m"), 2.8) or 2.8}
    sc = r.get("scale") if isinstance(r.get("scale"), dict) else {}
    out["scale"] = {"method": sc.get("method") if sc.get("method") in ("width", "depth", "indoor_area", "keep") else "keep",
                    "value": _num(sc.get("value")), "source": str(sc.get("source") or "")[:200]}
    out["rooms"] = [{"id": int(_num(x.get("id"), -1)), "key": str(x.get("key") or f"room_{x.get('id')}"),
                     "name": str(x.get("name") or "Room")[:50], "kind": kind(x.get("kind")),
                     "outdoor": bool(x.get("outdoor")), "include": x.get("include", True) is not False} for x in lst("rooms")]
    out["splits"] = []
    for x in lst("splits"):
        line = [p for p in map(_pt, x.get("line") or []) if p]
        parts = [p for p in (x.get("parts") or []) if isinstance(p, dict) and _pt(p.get("point"))]
        if len(line) >= 2 and len(parts) == 2:
            out["splits"].append({"room_key": str(x.get("room_key")), "line": line, "open": bool(x.get("open")),
                                  "parts": [{"key": str(p.get("key") or p.get("name")), "name": str(p.get("name") or "Room")[:50],
                                             "kind": kind(p.get("kind")), "outdoor": bool(p.get("outdoor")),
                                             "point": _pt(p.get("point"))} for p in parts]})
    out["added_rooms"] = [{"key": str(x.get("key") or x.get("name")), "name": str(x.get("name") or "Room")[:50],
                           "kind": kind(x.get("kind")), "outdoor": bool(x.get("outdoor")),
                           "outline": [p for p in map(_pt, x.get("outline") or []) if p]} for x in lst("added_rooms")]
    out["added_openings"] = [{"x": _num(x.get("x")), "y": _num(x.get("y")), "width": _num(x.get("width"), 0.9) or 0.9,
                              "kind": x.get("kind")} for x in lst("added_openings") if x.get("kind") in OPENING_KINDS]
    out["furniture"] = [{"room_key": str(x.get("room_key")), "type": x["type"], "x": _num(x.get("x")), "y": _num(x.get("y")),
                         "rotation": _num(x.get("rotation")), "width": _num(x.get("width")), "depth": _num(x.get("depth"))}
                        for x in lst("furniture") if x.get("type") in FURNITURE]
    out["devices"] = [{"room_key": str(x.get("room_key")), "category": x["category"], "name": str(x.get("name") or "")[:40],
                       "x": _num(x.get("x")), "y": _num(x.get("y"))} for x in lst("devices") if x.get("category") in DEVICES]
    out["photos"] = [{"file": str(x.get("file")), "room_key": str(x.get("room_key"))} for x in lst("photos")]
    if not out["rooms"]:
        raise ValueError("the answer has no rooms")
    return out
