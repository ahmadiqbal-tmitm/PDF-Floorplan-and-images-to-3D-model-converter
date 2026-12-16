"""Read the room names written on a picture of a plan.

Uses the text reader that is built into macOS (Apple's Vision framework), through a tiny helper in
mac/readwords.swift. It works offline and needs nothing installed beyond Apple's free command line tools,
which are only needed once, to build the helper. If the helper cannot be built or run (another system, no
command line tools), no names are read and the rooms are simply numbered: nothing else changes.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2

SOURCE = Path(__file__).parent / "mac" / "readwords.swift"
HELPER = Path.home() / "Library" / "Caches" / "plan-to-3d" / "readwords"


class Word(tuple):
    """(text, x, y), plus whether the words run across the page (True) or up it (False)."""
    def __new__(cls, text, x, y, across=True, angle=0.0):
        word = super().__new__(cls, (text, x, y))
        word.across = across
        word.angle = angle                                # 0 across, 90 down the page, -90 up it, 180 upside down
        return word


def helper() -> Path | None:
    if sys.platform != "darwin":
        return None
    if HELPER.exists() and HELPER.stat().st_mtime >= SOURCE.stat().st_mtime:
        return HELPER
    try:
        HELPER.parent.mkdir(parents=True, exist_ok=True)
        done = subprocess.run(["/usr/bin/swiftc", "-O", str(SOURCE), "-o", str(HELPER)], capture_output=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return HELPER if done.returncode == 0 and HELPER.exists() else None


def read(grey) -> list[tuple[str, float, float]]:
    """Words on the picture as (text, x, y) in pixels. An empty list if they could not be read."""
    tool = helper()
    if tool is None:
        return []
    h, w = grey.shape[:2]
    with tempfile.TemporaryDirectory() as folder:
        shot = str(Path(folder) / "plan.png")
        cv2.imwrite(shot, grey)
        try:
            out = subprocess.run([str(tool), shot], capture_output=True, text=True, timeout=120).stdout
            words = json.loads(out or "[]")
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return []
    return [Word(d["text"], d["x"] * w, d["y"] * h, d.get("w", 1) * w >= d.get("h", 0) * h, d.get("angle", 0.0)) for d in words]
