"""Made-up floor plans for the tests. No real home is in here: three small invented layouts, each drawn the
way real plans arrive (a computer-drawn PDF, a clean picture, a rough scan, and an architect-style drawing
with hollow walls). Because we drew them, we know the right answer and can check the converter against it.
"""
from __future__ import annotations

import math
import zlib
from pathlib import Path
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class Plan:
    name: str
    size: tuple            # metres, width and depth
    walls: list            # centre lines (x0, y0, x1, y1, thickness) in metres
    doors: list            # (x, y, width) on a wall
    windows: list
    rooms: dict            # name -> floor area in square metres (measured to wall centre lines)


OUT, IN = 0.25, 0.12

FLAT = Plan("flat", (10, 8),
            [(0, 0, 10, 0, OUT), (10, 0, 10, 8, OUT), (0, 8, 10, 8, OUT), (0, 0, 0, 8, OUT),
             (0, 4.5, 6, 4.5, IN), (6, 0, 6, 8, IN), (6, 3, 10, 3, IN), (3.2, 4.5, 3.2, 8, IN)],
            [(6, 1.5, 0.9), (1.6, 4.5, 0.8), (4.6, 4.5, 0.8), (6, 3.8, 0.8), (2, 0, 1.0)],
            [(1.6, 8, 1.2), (10, 5.5, 1.5), (8, 0, 1.2), (0, 2, 1.6)],
            {"Living Room": 27.0, "Kitchen": 12.0, "Bedroom 1": 20.0, "Bedroom 2": 11.2, "Bathroom": 9.8})

ELL = Plan("ell", (12, 9),
           [(0, 0, 12, 0, OUT), (12, 0, 12, 5, OUT), (7, 5, 12, 5, OUT), (7, 5, 7, 9, OUT), (0, 9, 7, 9, OUT),
            (0, 0, 0, 9, OUT), (0, 5, 7, 5, IN), (4, 0, 4, 5, IN), (8, 0, 8, 5, IN), (2.5, 5, 2.5, 9, IN)],
           [(5.5, 5, 0.9), (3.2, 5, 0.8), (2.5, 7, 0.7), (8, 2.5, 1.8), (7, 7.5, 1.0)],
           [(2, 0, 1.4), (6, 0, 1.8), (10, 0, 1.2), (12, 2.5, 1.5), (0, 7, 0.8), (4.5, 9, 1.6)],
           {"Bedroom": 20.0, "Living Room": 20.0, "Kitchen": 20.0, "Bathroom": 10.0, "Hall": 18.0})

COTTAGE = Plan("cottage", (9, 7),
               [(0, 0, 9, 0, OUT), (9, 0, 9, 7, OUT), (0, 7, 9, 7, OUT), (0, 0, 0, 7, OUT),
                (5, 0, 5, 7, IN), (5, 3.5, 9, 3.5, IN), (0, 4, 5, 4, IN)],
               [(5, 2, 0.9), (2.5, 4, 0.8), (5, 5.5, 0.8), (1.5, 0, 1.0)],
               [(7, 0, 1.4), (9, 5, 1.2), (2.5, 7, 1.5)],
               {"Lounge": 20.0, "Bedroom": 15.0, "Kitchen": 14.0, "Study": 14.0})

SPOTS = {"flat": {"Living Room": (3, 2.2), "Kitchen": (8, 1.5), "Bedroom 1": (8, 5.5), "Bedroom 2": (1.6, 6.3), "Bathroom": (4.6, 6.3)},
         "ell": {"Bedroom": (2, 2.5), "Living Room": (6, 2.5), "Kitchen": (10, 2.5), "Bathroom": (1.25, 7.6), "Hall": (4.8, 7)},
         "cottage": {"Lounge": (2.5, 2.4), "Bedroom": (2.5, 5.6), "Kitchen": (7, 1.7), "Study": (7, 5.3)}}


def pieces(plan: Plan):
    """Each wall cut where its doors and windows are. Wall ends reach half a thickness further, to fill the corners."""
    solid, gaps = [], []
    for x0, y0, x1, y1, th in plan.walls:
        flat = y0 == y1
        a, b, c = (x0, x1, y0) if flat else (y0, y1, x0)
        cuts = []
        for kind, items in (("door", plan.doors), ("window", plan.windows)):
            for x, y, w in items:
                along, off = (x, y) if flat else (y, x)
                if abs(off - c) < 1e-6 and a < along < b:
                    cuts.append((along - w / 2, along + w / 2, kind))
        at = a - th / 2
        for lo, hi, kind in sorted(cuts):
            solid.append((flat, c, at, lo, th))
            gaps.append((flat, c, lo, hi, th, kind))
            at = hi
        solid.append((flat, c, at, b + th / 2, th))
    return solid, gaps


# ---------------------------------------------------------------- a picture, drawn with OpenCV

def picture(plan: Plan, px_per_m: float = 110, margin: int = 150, hollow: bool = False, sizes: bool = False) -> np.ndarray:
    w, h = (int(v * px_per_m) + 2 * margin for v in plan.size)
    img = np.full((h, w), 255, np.uint8)

    def p(x, y):
        return int(round(margin + x * px_per_m)), int(round(margin + y * px_per_m))

    solid, gaps = pieces(plan)
    for flat, c, a, b, th in solid:
        r = (p(a, c - th / 2), p(b, c + th / 2)) if flat else (p(c - th / 2, a), p(c + th / 2, b))
        cv2.rectangle(img, r[0], r[1], 0, -1)
    if hollow:                                   # architect style: only the outline of each wall is drawn
        inner = cv2.erode(255 - img, np.ones((5, 5), np.uint8))
        img = 255 - ((255 - img) - inner)
    for flat, c, a, b, th, kind in gaps:
        if kind == "window":
            for off in (-th / 2, 0, th / 2):
                cv2.line(img, p(a, c + off) if flat else p(c + off, a), p(b, c + off) if flat else p(c + off, b), 0, 2)
        else:                                    # the door leaf, open, and its swing
            hinge = p(a, c) if flat else p(c, a)
            r = int((b - a) * px_per_m)
            cv2.line(img, hinge, (hinge[0], hinge[1] + r) if flat else (hinge[0] + r, hinge[1]), 0, 2)
            cv2.ellipse(img, hinge, (r, r), 0, 0, 90, 0, 1)
    for name, (x, y) in SPOTS[plan.name].items():
        (tw, _), _ = cv2.getTextSize(name, cv2.FONT_HERSHEY_SIMPLEX, 0.7, 2)
        cv2.putText(img, name, (p(x, y)[0] - tw // 2, p(x, y)[1]), cv2.FONT_HERSHEY_SIMPLEX, 0.7, 0, 2, cv2.LINE_AA)
        bx, by = p(x, y)                         # a bit of furniture, which must not be read as wall
        cv2.rectangle(img, (bx - 40, by + 25), (bx + 40, by + 75), 0, 1)
    if sizes:                                    # measurements written round the plan, outside wall to inside wall
        w_m, d_m = plan.size
        half = OUT / 2
        for flat, at, far in ((True, 0, -0.8), (True, d_m, d_m + 1.0), (False, 0, -1.1), (False, w_m, w_m + 0.5)):
            cuts = sorted({-half, (w_m if flat else d_m) + half} | {(x0 if flat else y0) for x0, y0, x1, y1, th in plan.walls
                          if th == IN and ((flat and x0 == x1 and at in (y0, y1)) or (not flat and y0 == y1 and at in (x0, x1)))})
            for a, b in zip(cuts, cuts[1:]):
                text = f"{b - a:.2f}"
                (tw, th_), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
                if flat:
                    cv2.line(img, p(a, far), p(b, far), 0, 1)
                    cv2.putText(img, text, (p((a + b) / 2, far)[0] - tw // 2, p(0, far)[1] - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.6, 0, 2, cv2.LINE_AA)
                else:
                    cv2.line(img, p(far, a), p(far, b), 0, 1)
                    cv2.putText(img, text, (p(far, 0)[0] + (8 if far > 0 else -tw - 8), p(0, (a + b) / 2)[1] + th_ // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.6, 0, 2, cv2.LINE_AA)
        return img
    cv2.line(img, p(0, -0.9), p(plan.size[0], -0.9), 0, 1)       # a measurement line above the plan
    cv2.putText(img, f"{plan.size[0]:.1f} m", (w // 2 - 30, p(0, -1.0)[1]), cv2.FONT_HERSHEY_SIMPLEX, 0.6, 0, 1, cv2.LINE_AA)
    return img


def rough_scan(plan: Plan, seed: int = 7) -> np.ndarray:
    """The same kind of drawing after a bad afternoon: lower detail, crooked, tinted paper, uneven light, a fold
    shadow, blur, specks, and heavy JPEG saving."""
    rng = np.random.default_rng(seed)
    img = picture(plan, px_per_m=85, margin=130).astype(np.float32)
    h, w = img.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), 1.6, 1.0)
    img = cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_LINEAR, borderValue=255)
    img = cv2.GaussianBlur(img, (5, 5), 1.2)
    ys, xs = np.mgrid[0:h, 0:w]
    light = 0.72 + 0.26 * (xs / w) - 0.10 * (ys / h)                 # darker towards one corner
    fold = 1 - 0.18 * np.exp(-((xs - w * 0.56) ** 2) / (2 * 9 ** 2))   # a fold down the page
    img = 40 + (img / 255) * 195 * light * fold
    img += rng.normal(0, 9, img.shape)
    for _ in range(140):                                                 # specks
        cv2.circle(img, (int(rng.integers(0, w)), int(rng.integers(0, h))), int(rng.integers(1, 3)), float(rng.integers(30, 120)), -1)
    img = np.clip(img, 0, 255).astype(np.uint8)
    ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 32])
    return cv2.imdecode(jpg, cv2.IMREAD_GRAYSCALE)


def save_picture(img: np.ndarray, path) -> None:
    ok, data = cv2.imencode("." + str(path).rsplit(".", 1)[-1], img)
    data.tofile(str(path))


# ---------------------------------------------------------------- a computer-drawn PDF, written by hand

def pdf(plan: Plan, path, scale: int = 50, state_scale: bool = True) -> None:
    """A one-page PDF with real lines in it, as a drawing program would save it. Outside walls are filled bars,
    inside walls are thick strokes, so both ways of drawing a wall are covered."""
    pw, ph = 842.0, 595.0
    k = 72 / 0.0254 / scale                                    # points per metre
    ox, oy = (pw - plan.size[0] * k) / 2, (ph - plan.size[1] * k) / 2

    def p(x, y):
        return ox + x * k, ph - (oy + y * k)

    out = ["0 g 0 G"]
    solid, gaps = pieces(plan)
    for flat, c, a, b, th in solid:
        if th == OUT:
            (x0, y0), (x1, y1) = (p(a, c - th / 2), p(b, c + th / 2)) if flat else (p(c - th / 2, a), p(c + th / 2, b))
            out.append(f"{x0:.2f} {y0:.2f} {x1 - x0:.2f} {y1 - y0:.2f} re f")
        else:
            (x0, y0), (x1, y1) = (p(a, c), p(b, c)) if flat else (p(c, a), p(c, b))
            out.append(f"{th * k:.2f} w {x0:.2f} {y0:.2f} m {x1:.2f} {y1:.2f} l S")
    out.append("0.5 w")
    for flat, c, a, b, th, kind in gaps:
        if kind == "window":
            for off in (-th / 2, 0, th / 2):
                (x0, y0), (x1, y1) = (p(a, c + off), p(b, c + off)) if flat else (p(c + off, a), p(c + off, b))
                out.append(f"{x0:.2f} {y0:.2f} m {x1:.2f} {y1:.2f} l S")
        else:
            r = b - a
            hx, hy = (a, c) if flat else (c, a)
            tip = (hx, hy + r) if flat else (hx + r, hy)
            far = (hx + r, hy) if flat else (hx, hy + r)
            q = 0.5523 * r
            c1 = (tip[0] + q, tip[1]) if flat else (tip[0], tip[1] + q)
            c2 = (far[0], far[1] + q) if flat else (far[0] + q, far[1])
            pts = [p(*v) for v in ((hx, hy), tip, c1, c2, far)]
            out.append("{:.2f} {:.2f} m {:.2f} {:.2f} l S".format(*pts[0], *pts[1]))
            out.append("{:.2f} {:.2f} m {:.2f} {:.2f} {:.2f} {:.2f} {:.2f} {:.2f} c S".format(*pts[1], *pts[2], *pts[3], *pts[4]))
    for name, (x, y) in SPOTS[plan.name].items():
        tx, ty = p(x, y)
        out.append(f"BT /F1 10 Tf {tx - 2.6 * len(name):.2f} {ty:.2f} Td ({name}) Tj ET")
        out.append(f"{tx - 14:.2f} {ty - 30:.2f} 28 18 re S")                 # furniture
    x0, y0 = p(0, -0.8)
    x1, _ = p(plan.size[0], -0.8)
    out.append(f"{x0:.2f} {y0:.2f} m {x1:.2f} {y0:.2f} l S")
    out.append(f"BT /F1 9 Tf {(x0 + x1) / 2 - 12:.2f} {y0 + 4:.2f} Td ({plan.size[0]:.1f} m) Tj ET")
    title = f"Made-up plan   Scale 1:{scale}" if state_scale else "Made-up plan"
    out.append(f"BT /F1 9 Tf 40 30 Td ({title}) Tj ET")
    _write_pdf(path, out)


def _write_pdf(path, out, pictures=()) -> None:
    """pictures: (name, grey picture) pairs, pasted in with "/name Do" in the page's drawing."""
    stream = zlib.compress("\n".join(out).encode("latin-1"))
    extra = "".join(f" /{name} {6 + n} 0 R" for n, (name, _) in enumerate(pictures))
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> "
             "/XObject <<" + extra + " >> >> >>").encode(),
            b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for _, img in pictures:
        ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 92])
        data = jpg.tobytes()
        objs.append(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray /BitsPerComponent 8 "
                    b"/Filter /DCTDecode /Length %d >>\nstream\n" % (img.shape[1], img.shape[0], len(data)) + data + b"\nendstream")
    data, offsets = b"%PDF-1.4\n", []
    for n, body in enumerate(objs, 1):
        offsets.append(len(data))
        data += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(data)
    data += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    data += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    data += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    with open(path, "wb") as f:
        f.write(data)


def with_cover(plan_pdf, path) -> None:
    """A two-page PDF: a cover page of words only, then the plan from `plan_pdf` as page 2."""
    import pypdfium2 as pdfium
    cover = str(path) + ".cover.pdf"
    _write_pdf(cover, ["BT /F1 24 Tf 60 500 Td (Made-up house: drawings) Tj ET", "BT /F1 11 Tf 60 470 Td (Sheet 1 of 2. The plan is overleaf.) Tj ET"])
    out = pdfium.PdfDocument.new()
    for part in (cover, str(plan_pdf)):
        src = pdfium.PdfDocument(part)
        out.import_pages(src)
        src.close()
    out.save(str(path))
    out.close()
    Path(cover).unlink()


def busy_sheet(plan: Plan, path) -> None:
    """A sheet like a sales or title document: the plan is a picture in one corner, a parking bay is drawn
    beside it, and the rest is a table of details, a street map with plots and lines of words."""
    img = picture(plan, px_per_m=90, margin=90)
    h, w = img.shape
    tall = np.full((h + 260, w), 255, np.uint8)
    tall[:h] = img
    cv2.rectangle(tall, (w // 2 - 120, h + 40), (w // 2 - 10, h + 220), 0, 2)      # two parking bays under the plan
    cv2.rectangle(tall, (w // 2 - 10, h + 40), (w // 2 + 100, h + 220), 0, 2)
    rng = np.random.default_rng(3)
    plots = np.full((600, 700), 255, np.uint8)                                     # a street map: closed plots, no doors
    for gx in range(6):
        for gy in range(5):
            x, y = 30 + gx * 108 + int(rng.integers(-6, 6)), 30 + gy * 108 + int(rng.integers(-6, 6))
            cv2.rectangle(plots, (x, y), (x + 88, y + 84), 0, 2)
    out = ["0 g 0 G 0.6 w"]
    for row in range(9):                                                           # a table of details, top left
        out.append(f"40 {555 - row * 18} 340 18 re S")
        out.append(f"BT /F1 8 Tf 46 {560 - row * 18} Td (Detail {row + 1}:  made-up value {row * 37 + 11}) Tj ET")
    out.append("210 393 m 210 573 l S")
    ph = 330
    pw = ph * tall.shape[1] / tall.shape[0]
    out.append(f"q {pw:.1f} 0 0 {ph} 40 40 cm /Plan Do Q")
    out.append("q 330 0 0 283 480 290 cm /Map Do Q")
    out.append("BT /F1 9 Tf 480 250 Td (Site plan, not to scale. All made up.) Tj ET")
    _write_pdf(path, out, [("Plan", tall), ("Map", plots)])


def slanted(plan: Plan, lean: float = 0.14) -> np.ndarray:
    """The same drawing pushed over sideways, so the up-and-down walls lean: a home whose walls do not meet
    at right angles, like a flat on a curved street."""
    img = picture(plan)
    h, w = img.shape
    m = np.float32([[1, lean, 0], [0, 1, 0]])
    return cv2.warpAffine(img, m, (w + int(lean * h), h), flags=cv2.INTER_LINEAR, borderValue=255)


def pdf_outlines(plan: Plan, path, scale: int = 50, names: bool = True, boundary: bool = False) -> None:
    """A computer-drawn PDF in the architect's style: every wall is a thin red outline (two lines, hollow), the
    doors are thin black quarter circles made of short straight strokes, and the windows are pairs of thin lines."""
    pw, ph = 842.0, 595.0
    k = 72 / 0.0254 / scale
    ox, oy = (pw - plan.size[0] * k) / 2, (ph - plan.size[1] * k) / 2

    def p(x, y):
        return ox + x * k, ph - (oy + y * k)

    out = []
    if boundary:                                 # a thick black line round the whole home, as sheets use to mark a unit
        (x0, y0), (x1, y1) = p(-0.6, -0.6), p(plan.size[0] + 0.6, plan.size[1] + 0.6)
        out.append(f"0 0 0 RG 3 w {x0:.2f} {y0:.2f} m {x1:.2f} {y0:.2f} l {x1:.2f} {y1:.2f} l {x0:.2f} {y1:.2f} l h S")
        for x in (x0, x1):
            out.append(f"3 w {x:.2f} {y0:.2f} m {x:.2f} {y1:.2f} l S")
        for y in (y0, y1):
            out.append(f"3 w {x0:.2f} {y:.2f} m {x1:.2f} {y:.2f} l S")
    out.append("0.4 w 1 0 0 RG")
    solid, gaps = pieces(plan)
    for flat, c, a, b, th in solid:
        (x0, y0), (x1, y1) = (p(a, c - th / 2), p(b, c + th / 2)) if flat else (p(c - th / 2, a), p(c + th / 2, b))
        out.append(f"{x0:.2f} {y0:.2f} {x1 - x0:.2f} {y1 - y0:.2f} re S")
    out.append("0 0 0 RG")
    for flat, c, a, b, th, kind in gaps:
        if kind == "window":
            for off in (-0.03, 0.03):
                (x0, y0), (x1, y1) = (p(a, c + off), p(b, c + off)) if flat else (p(c + off, a), p(c + off, b))
                out.append(f"{x0:.2f} {y0:.2f} m {x1:.2f} {y1:.2f} l S")
        else:
            r = b - a
            hx, hy = (a, c) if flat else (c, a)
            turn = [(math.sin(t), math.cos(t)) if flat else (math.cos(t), math.sin(t)) for t in np.linspace(0, math.pi / 2, 13)]
            pts = [p(hx + r * dx, hy + r * dy) for dx, dy in turn]          # from the open door's tip round to where it shuts
            out.append("{:.2f} {:.2f} m {:.2f} {:.2f} l S".format(*p(hx, hy), *pts[0]))
            out.append("{:.2f} {:.2f} m ".format(*pts[0]) + " ".join("{:.2f} {:.2f} l".format(*q) for q in pts[1:]) + " S")
    for name, (x, y) in SPOTS[plan.name].items() if names else ():
        tx, ty = p(x, y)
        out.append(f"BT /F1 10 Tf {tx - 2.6 * len(name):.2f} {ty:.2f} Td ({name}) Tj ET")
    _write_pdf(path, out)


# ---------------------------------------------------------------- a made-up photo of a room, and a colour sales sheet

def room_photo(seed: int = 3) -> np.ndarray:
    """A pretend photo of a room, drawn from scratch: a warm wall with soft light, a wooden floor, a sofa, a
    window, a picture frame and a door frame (straight dark lines a plan reader could mistake for walls), noise."""
    rng = np.random.default_rng(seed)
    h, w = 900, 1200
    ys, xs = np.mgrid[0:h, 0:w]
    light = (0.75 + 0.25 * (xs / w))[..., None]
    img = np.zeros((h, w, 3), np.float32)
    img[:] = (150, 185, 215)                                       # a warm beige wall (BGR)
    img[560:] = (40, 85, 150)                                      # a wooden floor
    img *= light
    cv2.rectangle(img, (760, 120), (1060, 420), (240, 235, 225), -1)            # a window
    cv2.rectangle(img, (760, 120), (1060, 420), (30, 30, 30), 12)
    cv2.line(img, (910, 120), (910, 420), (30, 30, 30), 8)
    cv2.rectangle(img, (120, 140), (300, 530), (35, 35, 40), 14)                # a door frame
    cv2.rectangle(img, (380, 200), (600, 330), (25, 25, 25), 10)                # a picture frame
    cv2.rectangle(img, (330, 460), (720, 640), (120, 70, 60), -1)               # a sofa
    cv2.rectangle(img, (330, 430), (720, 470), (100, 60, 50), -1)
    img += rng.normal(0, 7, img.shape)
    img = cv2.GaussianBlur(np.clip(img, 0, 255), (5, 5), 1.0).astype(np.uint8)
    ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 70])
    return cv2.imdecode(jpg, cv2.IMREAD_COLOR)


def colour_sheet(plan: Plan) -> np.ndarray:
    """The plan as an estate agent's sales sheet draws it: the same walls, the floor inside filled with flat
    colours in bands, and the page round the home left white."""
    grey = picture(plan)
    img = cv2.cvtColor(grey, cv2.COLOR_GRAY2BGR)
    ys, xs = np.nonzero(grey < 128)
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    colours = [(150, 200, 240), (150, 210, 160), (235, 190, 150)]
    band = (x1 - x0) // len(colours) + 1
    for i, c in enumerate(colours):
        part = img[y0:y1, x0 + i * band:min(x1, x0 + (i + 1) * band)]
        part[grey[y0:y1, x0 + i * band:min(x1, x0 + (i + 1) * band)] > 200] = c
    return img
