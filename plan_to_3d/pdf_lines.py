"""Read walls straight out of a PDF that was drawn on a computer (not scanned).

Such a PDF holds the real lines, so nothing has to be guessed from pixels: thick dark strokes and thin dark
filled bars are walls, hairlines are windows, door swings and furniture, and the words are the room names.
Units are PDF points (1/72 inch) with y running down the page.
"""
from __future__ import annotations

import re

import pdfplumber

POINT_M = 0.0254 / 72


def _dark(colour) -> bool:
    if colour is None:
        return True
    if isinstance(colour, (int, float)):
        colour = (colour,)
    try:
        c = [float(v) for v in colour]
    except (TypeError, ValueError):
        return True
    if len(c) == 1:
        return c[0] < 0.55
    if len(c) == 3:
        return 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2] < 0.55
    if len(c) == 4:
        return 1 - min(1.0, 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2] + c[3]) < 0.55
    return True


def page_lines(page):
    """Every straight dark stroke as (x0, y0, x1, y1, width) and every dark filled box as (x0, y0, x1, y1)."""
    strokes, boxes = [], []
    for ln in page.lines:
        if ln.get("stroke", True) and _dark(ln.get("stroking_color")):
            pts = ln.get("pts") or [(ln["x0"], ln["top"]), (ln["x1"], ln["bottom"])]
            strokes.append((pts[0][0], pts[0][1], pts[-1][0], pts[-1][1], float(ln.get("linewidth") or 0)))
    for r in page.rects:
        if r.get("fill") and _dark(r.get("non_stroking_color")):
            boxes.append((r["x0"], r["top"], r["x1"], r["bottom"]))
        elif r.get("stroke") and _dark(r.get("stroking_color")):
            w = float(r.get("linewidth") or 0)
            x0, y0, x1, y1 = r["x0"], r["top"], r["x1"], r["bottom"]
            strokes += [(x0, y0, x1, y0, w), (x1, y0, x1, y1, w), (x1, y1, x0, y1, w), (x0, y1, x0, y0, w)]
    for c in page.curves:
        path = c.get("path") or []
        if any(op[0] == "c" for op in path) or not c.get("stroke") or not _dark(c.get("stroking_color")):
            continue                                     # real curves (door swings) are not walls
        pts = c.get("pts") or []
        w = float(c.get("linewidth") or 0)
        strokes += [(a[0], a[1], b[0], b[1], w) for a, b in zip(pts, pts[1:])]
    return strokes, boxes


def read(path: str, page_number: int = 0):
    """Wall rectangles, thin lines, words, the scale if the plan states one, and notes. Empty walls if the
    page holds no drawn lines (a scan saved as a PDF)."""
    notes = []
    with pdfplumber.open(path) as pdf:
        page = pdf.pages[page_number]
        size = (float(page.width), float(page.height))
        strokes, boxes = page_lines(page)
        words = page.extract_words(keep_blank_chars=True, x_tolerance=2)
        labels = [(w["text"], (w["x0"] + w["x1"]) / 2, (w["top"] + w["bottom"]) / 2) for w in words]
        has_picture = bool(page.images)
    rects, slanted = [], 0
    for x0, y0, x1, y1, w in strokes:
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        if min(dx, dy) > 0.02 * max(dx, dy, 1e-9):
            slanted += w > 1.5
            continue
        if dx >= dy:
            rects.append((min(x0, x1), y0 - w / 2, max(x0, x1), y0 + w / 2, max(dx, dy), w))
        else:
            rects.append((x0 - w / 2, min(y0, y1), x0 + w / 2, max(y0, y1), max(dx, dy), w))
    for x0, y0, x1, y1 in boxes:
        rects.append((x0, y0, x1, y1, max(x1 - x0, y1 - y0), min(x1 - x0, y1 - y0)))
    # Wall thickness: the thickest kind of line that still adds up to a fair length of the drawing.
    thick = [r for r in rects if r[5] >= 1.5 and r[4] >= 1.2 * r[5]]
    t = 0.0
    if thick:
        span = (max(r[2] for r in thick) - min(r[0] for r in thick)) + (max(r[3] for r in thick) - min(r[1] for r in thick))
        for cand in sorted({round(r[5], 2) for r in thick}, reverse=True):
            if sum(r[4] for r in thick if 0.6 * cand <= r[5] <= 1.6 * cand) >= 0.8 * span:
                t = cand
                break
    if not t:
        why = "it is a scan" if has_picture and len(rects) < 20 else "its walls are not drawn as thick lines"
        return [], [], labels, None, size, [f"The PDF's own lines could not be used ({why})."]
    walls = [r[:4] for r in rects if 0.45 * t <= r[5] <= 2.5 * t and r[4] >= 1.2 * r[5]]
    thin = [(x0, (y0 + y1) / 2, x1, (y0 + y1) / 2) if x1 - x0 >= y1 - y0 else ((x0 + x1) / 2, y0, (x0 + x1) / 2, y1)
            for x0, y0, x1, y1, _, w in rects if w < 0.45 * t]
    if slanted:
        notes.append(f"{slanted} slanted wall lines were left out: only straight-across and straight-up walls are read.")
    scale = None
    for text, _, _ in labels:
        hit = re.search(r"\b1\s*:\s*(\d{2,4})\b", text)
        if hit:
            scale = int(hit[1]) * POINT_M
            notes.append(f"The plan says its scale is 1:{hit[1]}.")
            break
    return walls, thin, labels, scale, size, notes


def page_count(path: str) -> int:
    """How many pages the PDF has."""
    with pdfplumber.open(path) as pdf:
        return len(pdf.pages)


def one_page(path: str, page: int, out: str) -> str:
    """Save page `page` (counting from 1) of a PDF as a PDF of its own at `out`, lines and words untouched."""
    import pypdfium2 as pdfium
    src = pdfium.PdfDocument(path)
    try:
        if not 1 <= page <= len(src):
            raise ValueError(f"{path} has {len(src)} page{'s' if len(src) != 1 else ''}; there is no page {page}.")
        new = pdfium.PdfDocument.new()
        new.import_pages(src, [page - 1])
        new.save(out)
        new.close()
    finally:
        src.close()
    return out


def as_picture(path: str, page_number: int = 0, long_side: int = 2000):
    """Draw the page as a grey picture (for scans saved as PDF, and for plans whose lines could not be used)."""
    import numpy as np
    with pdfplumber.open(path) as pdf:
        page = pdf.pages[page_number]
        res = 72 * long_side / max(float(page.width), float(page.height))
        img = page.to_image(resolution=res).original.convert("L")
    return np.array(img)
