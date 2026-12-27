"""Pictures sent to Claude: the plan with the converter's rooms drawn on it, each with a number, and a metre
grid, so Claude can say "room 7 is the guest bath" and "the bed goes at x 3.2, y 5.1"."""
from __future__ import annotations

import io
import math

import cv2
import numpy as np
from PIL import Image, ImageOps

from . import geometry2d as g2

COLOURS = [(66, 135, 245), (46, 160, 67), (232, 106, 23), (171, 71, 188), (0, 150, 160), (200, 60, 90), (120, 120, 0)]


def straightened(m, grey, long_side=1900, pad_m=1.0):
    """The converter's picture turned and scaled so map metres run straight across and down it.
    Returns (picture BGR, to_px, (x0, y0, x1, y1) metre box)."""
    pts = [q for room in m["rooms"] for q in room["outline"]] or [[0, 0], [10, 10]]
    x0, y0 = math.floor(min(q[0] for q in pts) - pad_m), math.floor(min(q[1] for q in pts) - pad_m)
    x1, y1 = math.ceil(max(q[0] for q in pts) + pad_m), math.ceil(max(q[1] for q in pts) + pad_m)
    s = long_side / max(x1 - x0, y1 - y0)
    W, H = int((x1 - x0) * s), int((y1 - y0) * s)

    def to_px(pt):
        return (pt[0] - x0) * s, (pt[1] - y0) * s
    r = m["reading"]
    if grey is not None and "metres_per_unit" in r and r.get("route") != "the PDF's own lines":
        k, (ox, oy) = 1 / r["metres_per_unit"], r["origin"]
        b = -math.radians(r.get("turned_deg", 0))
        R = np.array([[math.cos(b), -math.sin(b)], [math.sin(b), math.cos(b)]])
        A = (k / s) * R                                  # old pixel = A @ new pixel + c
        c = np.array([ox, oy]) + k * R @ np.array([x0, y0])
        M = np.hstack([A, c[:, None]])
        src = cv2.cvtColor(grey, cv2.COLOR_GRAY2BGR) if grey.ndim == 2 else grey
        pic = cv2.warpAffine(src, M, (W, H), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_AREA, borderValue=(255, 255, 255))
    else:
        pic = np.full((H, W, 3), 255, np.uint8)
    return pic, to_px, (x0, y0, x1, y1)


def annotated(m, grey, long_side=1900):
    """(annotated picture, clean picture) as JPEG bytes, both on the same straightened metre grid."""
    clean, to_px, (x0, y0, x1, y1) = straightened(m, grey, long_side)
    img = cv2.addWeighted(clean, 0.55, np.full_like(clean, 255), 0.45, 0)
    rooms = m["rooms"]
    s = to_px((1, 0))[0] - to_px((0, 0))[0]
    font = cv2.FONT_HERSHEY_SIMPLEX
    fs = max(0.45, s / 110)

    def P(pt):
        x, y = to_px(pt)
        return int(round(x)), int(round(y))

    for gx in range(x0, x1 + 1):
        cv2.line(img, P((gx, y0)), P((gx, y1)), (235, 200, 150) if gx % 5 else (205, 140, 80), 1, cv2.LINE_AA)
        if gx % 2 == 0 and gx < x1:
            cv2.putText(img, str(gx), P((gx + 0.06, y0 + 0.4)), font, fs, (160, 90, 30), 2, cv2.LINE_AA)
    for gy in range(y0, y1 + 1):
        cv2.line(img, P((x0, gy)), P((x1, gy)), (235, 200, 150) if gy % 5 else (205, 140, 80), 1, cv2.LINE_AA)
        if gy % 2 == 0 and gy > y0:
            cv2.putText(img, str(gy), P((x0 + 0.06, gy - 0.08)), font, fs, (160, 90, 30), 2, cv2.LINE_AA)
    for n, r in enumerate(rooms):
        cv2.polylines(img, [np.array([P(q) for q in r["outline"]], np.int32)], True, COLOURS[n % len(COLOURS)], 3, cv2.LINE_AA)
    for o in m["openings"]:
        cv2.circle(img, P(o["at"]), max(4, int(s * 0.1)), (0, 140, 255), -1, cv2.LINE_AA)
    for o in m.get("windows", []):
        cv2.circle(img, P(o["at"]), max(4, int(s * 0.1)), (230, 160, 40), -1, cv2.LINE_AA)
    for n, r in enumerate(rooms):
        cx, cy = P(g2.label_point([tuple(q) for q in r["outline"]]))
        text = str(r["id"])
        (tw, th), _ = cv2.getTextSize(text, font, fs * 1.2, 2)
        rad = int(max(tw, th) * 0.75) + 4
        cv2.circle(img, (cx, cy), rad, (255, 255, 255), -1, cv2.LINE_AA)
        cv2.circle(img, (cx, cy), rad, COLOURS[n % len(COLOURS)], 3, cv2.LINE_AA)
        cv2.putText(img, text, (cx - tw // 2, cy + th // 2), font, fs * 1.2, (20, 20, 20), 2, cv2.LINE_AA)
    enc = lambda pic: cv2.imencode(".jpg", pic, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()
    return enc(img), enc(clean)


def pdf_pages(path, long_side=1800, max_pages=4):
    """Each page of a PDF as JPEG bytes."""
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(path)
    pages = []
    for i in range(min(len(doc), max_pages)):
        page = doc[i]
        w, h = page.get_size()
        pil = page.render(scale=long_side / max(w, h)).to_pil().convert("RGB")
        buf = io.BytesIO()
        pil.save(buf, "JPEG", quality=85)
        pages.append(buf.getvalue())
    return pages


def photo(path, long_side=1024):
    """A room photo, upright and shrunk, as JPEG bytes."""
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((long_side, long_side))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=82)
        return buf.getvalue()


def thumbnail(src_path, dest_path, long_side=640):
    with Image.open(src_path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((long_side, long_side))
        im.save(dest_path, "JPEG", quality=80)
