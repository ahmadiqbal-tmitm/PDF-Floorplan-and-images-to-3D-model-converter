# PDF Floorplan and images to 3D model converter

Turn a floor plan (a PDF, a picture or a scan) into a simple map of a home: its rooms, walls and doors, in
metres. The map is plain JSON that a 3D viewer can draw.

The converter itself runs entirely on your own computer: no trained model, only ordinary image methods and the
lines a PDF already holds. The 3D home app below can also ask Claude to check and complete its reading (only if you
give it a Claude key; see "Privacy").

This is a first version. It reads some plans well and others badly; see "What works" below before you rely on it.

## The 3D home app

A web page that turns your plans and room photos into a 3D model of your home you can turn, zoom and tap:

1. **Upload** floor plans, elevations, site plans (PDF or pictures) and photos of rooms. Name each photo after
   its room (`Kitchen.jpg`) or leave it; the room is worked out from what the photo shows.
2. **Progress bar** while it builds: reading files, tracing walls, Claude reading the plans, building the model.
3. **3D model** in a clay style on a dark background: drag to turn, pinch or scroll to zoom, two fingers to move.
   Tabs switch between the whole home, a floor-plan view, the terraces and the indoor rooms.
4. **Rooms**: every room is named on the model. Tap a room (its floor or its name) to fly to it, or pick it
   from the Rooms list. Rename a room with the pencil.
5. **Devices** in each room: lights, lamps, AC, curtains and **Voice spots** (a speaker and microphone the
   resident talks to). Tap to switch on and off; open one for brightness, temperature and mode, how far the
   curtains are open, or volume and microphone. Add a device and tap where it goes; move or remove it.
   Lights glow on the model when on. The switches are on screen only for now; they do not control real devices.
6. **Fix this room**: at the bottom of each room's panel, write what is wrong ("there should be a door from here
   into the bedroom", "the windows go from floor to ceiling") and add photos if they help. Claude is shown the
   room as it is now, with every wall and opening labelled, plus the original drawing and the photos, and answers
   with exact changes: add, change or remove doors, doorways and windows, remove a wall, rename the room,
   refurnish it, add or remove devices (`app/room_fix.py`). It takes about 10 seconds. Every fix can be undone,
   from the panel or from the ⓘ page, which also lists the fixes made so far.
7. **Walk through**: tap a room to stand inside it at eye height. Drag to look around; click the floor, a doorway tag
   or the small map to walk there (arrow keys and WASD work too). The way goes through real doors and round furniture
   (`app/static/nav.js` works out where you can walk, `app/static/walk.js` moves the camera).

### Run it

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
echo "ANTHROPIC_API_KEY=your-key" > .env      # optional, but the result is much better with it
.venv/bin/python -m app
```

Then open http://localhost:8765. Phones on the same Wi-Fi can open `http://<this computer's name>.local:8765`;
in Safari, Share > Add to Home Screen makes it feel like an app.

### How the app builds the model

1. Each plan is traced by the converter (`plan_to_3d`); the drawing that reads most like a home gives the walls.
2. Claude (`app/reader_claude.py`, model `claude-opus-5-5`, set `PLAN_MODEL` to change it) is shown the traced
   rooms numbered on a metre grid, every drawing and every photo. It names each room, cuts apart rooms the tracing
   ran together (living and dining, family and kitchen, open and covered terrace), reads the true size from
   dimension strings, places the fixtures drawn on the plan and sensible furniture, suggests devices, and says
   which room each photo shows. Its answer is checked and anything that does not fit is dropped or repaired.
3. `app/pipeline.py` turns that into a scene: walls between rooms (thicker where the rooms stop short of each
   other), low walls round terraces, doors, windows and glass doors to the terraces, furniture nudged inside its
   room, and devices. Without a Claude key the tracing is used alone, with furniture and devices placed by rules
   (`app/layout.py`).
4. The page (`app/static/`) draws the scene with three.js.

Each home is kept in `app/data/homes/<id>/` (the uploaded files, `home.json`, and `state.json` with device
settings and renamed rooms). That folder is never committed.

### Privacy

With a Claude key set, the plan pictures and room photos are sent to Anthropic's API to be read. Plans often carry
names and addresses (a land department plan lists the owners), so only add a key if you are happy with that.
Without a key nothing leaves the computer.

## Use

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m plan_to_3d plan.pdf --width 12.4 -o house_map.json --preview check.png
```

`check.png` is a picture of what was found, drawn over the plan, so you can see mistakes at a glance.

From Python:

```python
from plan_to_3d import convert
house = convert("plan.pdf", width_m=12.4)
```

### Several files of the same home

```bash
.venv/bin/python -m plan_to_3d architect.pdf sales-sheet.pdf photo.jpg -o house_map.json
```

```python
from plan_to_3d import convert_many
house = convert_many(["architect.pdf", {"path": "sales-sheet.pdf", "crop": (0.1, 0.3, 0.4, 0.7)}])
```

Give every file you have; the order does not matter. Each is read on its own, then:

- the **most exact drawing gives the walls and doors** (lines kept in a PDF beat a picture);
- the **size** comes from the most trustworthy source: a measurement you give, a printed scale, or measurements
  written round a plan beat a guess, and are carried over to the best drawing;
- a **room name** read cleanly on one file replaces a missing or misread one from another;
- where files **disagree** (about the size, or how many rooms there are) the result says so and keeps the more
  exact source. Nothing is averaged.

`reading.sources` lists what each file gave. `--crop`, `--turn` and `--measure` can be given once per file, in
the same order as the files (`-` to skip one).

What extra files do not do yet: move a wall, split a room or add a door. Only the best drawing decides those.

### Photos of rooms

A photo taken inside a room is not a plan, but it has straight dark lines (door frames, windows, picture frames)
that a plan reader would take for walls. So a picture that looks like a photograph (colourful all over, with
hardly any white page) is never read for walls, doors or size, and adding one can't make the map worse.
`reading.sources` says "a photo of a room" for it. Nothing else is taken from photos yet.

The guess uses only the look of the picture. To overrule it, mark the file: `{"path": "room.jpg", "kind": "photo"}`
or `"kind": "plan"` in Python, `--kind photo` or `--kind plan` (one per file, `-` to skip one) on the command line.
Given only photos, the result has no rooms and `reading.missing` asks for a floor plan.

### The promise: more files, same home, a better map

Adding a file later must be safe. Run again on the old files plus the new one and you get one map of the same
home that knows at least as much as before, never a different home. `tests/test_convert.py` holds this to
account (`test_each_file_added_makes_the_map_no_worse`): one file, then two, then three.

Every result says what is still unknown and which kind of file would settle it, in `reading.missing`, for
example "The real size. A plan with measurements written on it, or a printed scale, would give it."

### Keeping what a person fixed by hand

When someone corrects the map and a new file arrives later, pass the corrected map back in
(`convert_many(files, earlier=corrected_map)`, or `--earlier corrected.json`). What they marked is kept:

- a room with `"by_hand": true` keeps its shape and name, in place of whatever is read there now;
- a room with `"named_by_hand": true` keeps its name;
- a door with `"by_hand": true` is kept.

If the new file changes the size of the home, their fixes are resized with it.

### Telling it the size of the home

A plan rarely states its size in a way a program can read, so give one real measurement:

- `--measure x1,y1,x2,y2,metres`: two points on the plan and the real distance between them. The points are
  fractions of the picture (0,0 is the top left, 1,1 the bottom right). An app would send this after someone
  taps the two ends of a wall and types its length. This is the most reliable way.
- `--width` or `--depth`: the full width (left to right on the page) or depth of the home, outside wall to
  outside wall.
- Nothing, if the plan is a computer-drawn PDF that prints its scale ("1:100"), or if measurements are written
  round the plan ("4.20", "3.65", ...). Written measurements are read off the picture and only trusted when
  at least three of them agree on the same scale. Expect them to be right to within about 3%.

With no measurement the size is guessed from the doors (about 0.85 m each) and marked as a guess. Expect that
guess to be up to 15% out.

### Nothing but the files is needed

Left to itself the converter:

- **finds the plan on a larger sheet**: the part tinted to mark one home, or a picture pasted into the sheet,
  whichever reads most like a home with doors; stray shapes away from the home (a parking bay, a key) are dropped;
- **notices a plan drawn sideways** from the way its words run, and turns it upright;
- **chooses the reader**: a PDF is read both as thick walls and as outlined walls, and the reading with clearly
  more rooms is kept.

Each of these is reported in `reading.check`, and so is any choice it was not sure of. The place and turn it
settled on are in `reading.crop` and `reading.turn`. The options below overrule it.

The command exits with a non-zero code when no rooms could be read (the empty map is still written).

### Picking the home out of a larger sheet by hand

`--turn 1` (or 2, 3) turns a plan that is drawn sideways on its page, a quarter turn to the left each.

`--crop left,top,right,bottom` (fractions of the page) cuts the plan out of a sheet that also holds a title
block, a site map or a neighbour's flat.

## What comes out

```json
{
 "wall_height": 2.7,
 "rooms": [{"id": 1, "name": "Kitchen", "kind": "kitchen", "outline": [[6.12, 0.12], [10.12, 0.12], [10.12, 3.12], [6.12, 3.12]], "area_m2": 12.0}],
 "openings": [{"at": [6.12, 1.63], "width": 0.9, "kind": "door"}],
 "windows": [{"at": [8.13, 0.12], "width": 1.2}],
 "reading": {"route": "the PDF's own lines", "scale_from": "the scale printed on the plan", "check": []}
}
```

Outlines run along the middle of the walls, in metres, with x across the page and y down it. `reading` says
which reader was used, where the size came from, and lists anything a person should check.

## How it works

There are four readers, tried in this order:

1. **The PDF's own lines** (`pdf_lines.py`). A PDF saved from a drawing program holds the real lines. Thick dark
   strokes and bars are walls, hairlines are windows and door swings, the words are room names. Exact and instant.
2. **A PDF whose walls are thin outlines** (`pens.py`). Architects draw each wall as two thin lines, on a pen
   (colour and line weight) of its own. Each pen is drawn alone and the one that fences in the most floor is taken
   as the walls. Doors come from the drawn door swings (quarter circles), windows from close double lines.
3. **A picture with square walls** (`picture.py`, then `geometry.py`). The page is made black-and-white,
   straightened, and whatever is drawn wall-thick and long is kept. Walls are put on their centre lines, corners
   joined, gaps classed as doors or (when lines cross the gap) windows, and every fenced-in area is a room.
4. **A picture with walls at any angle** (`freeform.py`). For homes whose walls are not at right angles. Each
   wall end is pushed straight on until it meets wall again, which closes the doorways; each closed patch of
   floor is then a room. Rougher than reader 3.

Readers 2 and 4 finish by squaring up: every side of a room is turned to one of the home's wall directions,
short stray sides are dropped, and a wall shared by two rooms is put on one line.

Walls drawn hollow (two thin lines, as architects draw them) are filled in first, then read as above.

Room names on a picture are read with the text reader built into macOS (`names.py`, `mac/readwords.swift`).
It needs Apple's free command line tools once, to build a small helper. Without it, or on another system,
rooms are numbered instead; nothing else changes.

## What works, honestly

Measured on made-up test plans (see `tests/`) and a handful of real ones:

| Kind of plan | Result |
| --- | --- |
| Computer-drawn PDF, solid walls at right angles | Rooms, doors, windows and names all right; sizes exact. |
| Clean picture, solid walls at right angles | All rooms and doors right; sizes within about 1%. |
| Rough scan (crooked, tinted, blurred, heavy JPEG) of the same | All rooms and doors right; sizes within a few %. |
| Hollow (double-line) walls at right angles | Rooms and doors right; windows are not told apart. |
| Architect's PDF with outlined walls and drawn door swings | Rooms straight and square, doors from the swings. Rooms joined by a wide opening come out as one; terraces fenced only by railings are missed. |
| A picture or scan of such a drawing, walls at odd angles | Main rooms right. Small rooms packed together (bathrooms, corridors, cupboards) are often cut into pieces, and extra "doors" appear there. |

Known limits:

- A doorway wider than about 1.5 m is left open, so the two rooms become one (often right for open-plan living).
- A door that fills the whole width of a corridor, with no wall either side, is missed.
- Curved walls are not understood. Slanted walls are only read from pictures, not from a PDF's own lines.
- Built-in wardrobes and thick parapets can be mistaken for wall.
- One floor per run. A sheet with several floors needs `--crop` for each.
- Nothing above the floor is read: no ceiling heights, stairs or furniture.

So the output is a good first draft, not a finished map. Plan for a person to check it: confirm the size,
merge or split a few rooms, add or remove a door, fix names.

## Still to do

- Use a second drawing to change walls, not only size and names: split rooms that one file shows as one
  (two terraces divided by a railing; a kitchen open to a family room; a living room, dining room and lobby
  joined by wide openings).
- Drop short stray wall pieces left by bath, door and cupboard symbols in tight areas.
- Find the plan on a scanned sheet that is one flat picture with other drawings on it (today: tinted homes and
  pasted pictures in a PDF, and the biggest drawing on a mostly empty picture).
- Slanted and curved walls from a PDF's own lines.

## Tests

```bash
.venv/bin/python -m pytest tests
```

The tests draw their own made-up plans (`tests/make_plans.py`) into a temporary folder. Do not add real
people's floor plans to this repository.

## What it depends on

| Library | Licence | Used for |
| --- | --- | --- |
| NumPy | BSD-3-Clause | arrays |
| opencv-python-headless | Apache-2.0 (its wheel bundles FFmpeg, LGPL-2.1) | image work |
| pdfplumber, pdfminer.six | MIT | reading a PDF's lines and words |
| pypdfium2 / PDFium | Apache-2.0 or BSD-3-Clause | drawing a PDF page as a picture |
| Pillow | MIT-CMU | image files |
| FastAPI, Uvicorn, python-multipart | MIT / BSD-3-Clause / Apache-2.0 | the 3D home app's web server |
| anthropic | MIT | asking Claude to read the plans (app only) |
| three.js (in `app/static/vendor`) | MIT | drawing the 3D home in the browser |

About 175 MB once installed. No model weights are downloaded. Floor-plan models found elsewhere are mostly
trained on data sets that forbid commercial use (CubiCasa5K, RPLAN, R2V and others), which is why none is used here.

## Licence

MIT. See `LICENSE`.
