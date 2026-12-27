"""The web app: upload page, progress, and the 3D home.

    .venv/bin/python -m app            (then open http://localhost:8765)

Reads ANTHROPIC_API_KEY from the environment or from a .env file next to this folder."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import pipeline, room_fix

HERE = Path(__file__).parent
STATIC = HERE / "static"
DATA = Path(os.environ.get("HOMES_DIR", HERE / "data" / "homes"))
DATA.mkdir(parents=True, exist_ok=True)
MAX_FILE = 60 * 1024 * 1024
OK_EXT = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".heic"}


def load_env():
    """KEY=value lines from .env (the repo folder) or the file named by ENV_FILE; existing settings win."""
    for p in [os.environ.get("ENV_FILE"), HERE.parent / ".env"]:
        if p and Path(p).is_file():
            for line in Path(p).read_text().splitlines():
                m = re.match(r"\s*([A-Z_][A-Z0-9_]*)\s*=\s*(.*)\s*$", line)
                if m and m.group(1) not in os.environ:
                    os.environ[m.group(1)] = m.group(2).strip().strip("\"'")


load_env()
app = FastAPI(title="3D Home")


@app.middleware("http")
async def fresh_static(request, call_next):
    """Browsers check for a newer copy of the app's own files each time (vendor files can be cached)."""
    resp = await call_next(request)
    path = request.url.path
    if path.startswith("/static/") and "/vendor/" not in path:
        resp.headers["Cache-Control"] = "no-cache"
    return resp


def _home_dir(hid: str) -> Path:
    if not re.fullmatch(r"[0-9A-Za-z-]+", hid):
        raise HTTPException(404)
    d = DATA / hid
    if not d.is_dir():
        raise HTTPException(404, "No such home")
    return d


def _safe_name(name: str, used: set) -> str:
    stem, ext = os.path.splitext(os.path.basename(name or "file"))
    stem = re.sub(r"[^\w\- .()]+", "_", stem).strip(" .") or "file"
    out, n = stem + ext.lower(), 2
    while out in used:
        out, n = f"{stem} ({n}){ext.lower()}", n + 1
    used.add(out)
    return out


@app.get("/api/status")
def status():
    return {"claude": bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")),
            "model": os.environ.get("PLAN_MODEL") or "claude-opus-5-5"}


@app.post("/api/homes")
async def create_home(files: list[UploadFile] = File(...), meta: str = Form("{}")):
    """meta: {"name": str, "notes": str, "files": [{"kind": "plan"|"photo", "room": str}] in the same order}."""
    try:
        info = json.loads(meta)
    except json.JSONDecodeError:
        raise HTTPException(400, "Bad form")
    kinds = info.get("files", [])
    hid, d = pipeline.new_home(DATA)
    saved, used = [], set()
    for i, up in enumerate(files):
        ext = os.path.splitext(up.filename or "")[1].lower()
        if ext not in OK_EXT:
            continue
        name = _safe_name(up.filename, used)
        size = 0
        with open(d / "files" / name, "wb") as out:
            while chunk := await up.read(1 << 20):
                size += len(chunk)
                if size > MAX_FILE:
                    raise HTTPException(413, f"{up.filename} is larger than 60 MB")
                out.write(chunk)
        k = kinds[i] if i < len(kinds) else {}
        kind = k.get("kind") or ("plan" if ext == ".pdf" else "photo")
        saved.append({"name": name, "kind": kind if kind in ("plan", "photo") else "photo",
                      "room": str(k.get("room", ""))[:80]})
    if not any(f["kind"] == "plan" for f in saved):
        raise HTTPException(400, "Add at least one floor plan (a PDF or a picture of the plan).")
    (d / "upload.json").write_text(json.dumps({"files": saved, "notes": info.get("notes", ""), "name": info.get("name", "")}))
    pipeline.start(d, saved, str(info.get("notes", ""))[:2000], str(info.get("name", ""))[:60])
    return {"home_id": hid}


@app.get("/api/homes")
def list_homes():
    out = []
    for d in sorted(DATA.iterdir(), reverse=True):
        h = d / "home.json"
        if h.is_file():
            s = json.loads(h.read_text())
            out.append({"id": d.name, "name": s.get("name"), "rooms": len(s.get("rooms", [])),
                        "indoor_m2": s.get("indoor_m2"), "created": s.get("meta", {}).get("created")})
    return out


@app.get("/api/homes/{hid}/job")
def job(hid: str):
    p = _home_dir(hid) / "job.json"
    if not p.is_file():
        raise HTTPException(404)
    return JSONResponse(json.loads(p.read_text()), headers={"Cache-Control": "no-store"})


@app.get("/api/homes/{hid}")
def home(hid: str):
    d = _home_dir(hid)
    p = d / "home.json"
    if not p.is_file():
        raise HTTPException(404, "Not ready yet")
    scene = json.loads(p.read_text())
    saved = d / "state.json"
    if saved.is_file():                                   # device settings and room names the resident changed
        st = json.loads(saved.read_text())
        scene["devices"] = st.get("devices", scene["devices"])
        names = st.get("names", {})
        for r in scene["rooms"]:
            r["name"] = names.get(r["key"], r["name"])
    scene["undo_count"] = room_fix.history_count(d)
    return JSONResponse(scene, headers={"Cache-Control": "no-store"})


@app.put("/api/homes/{hid}/state")
async def save_state(hid: str, body: dict):
    d = _home_dir(hid)
    devices = body.get("devices")
    names = body.get("names", {})
    if not isinstance(devices, list) or not isinstance(names, dict):
        raise HTTPException(400)
    (d / "state.json").write_text(json.dumps({"devices": devices[:500], "names": {str(k): str(v)[:60] for k, v in names.items()}}))
    return {"ok": True}


@app.post("/api/homes/{hid}/rooms/{key}/fix")
async def fix_room(hid: str, key: str, text: str = Form(""), files: list[UploadFile] = File(default=[])):
    """Ask Claude to fix one room from the resident's words and photos."""
    d = _home_dir(hid)
    if not (d / "home.json").is_file():
        raise HTTPException(404, "Not ready yet")
    if not any(r["key"] == key for r in json.loads((d / "home.json").read_text())["rooms"]):
        raise HTTPException(404, "No such room")
    if room_fix.running(d):
        raise HTTPException(409, "Claude is still working on the last change.")
    if not text.strip() and not files:
        raise HTTPException(400, "Say what is wrong, or add a photo.")
    used = {p.name for p in (d / "files").iterdir()}
    saved = []
    for up in files:
        ext = os.path.splitext(up.filename or "")[1].lower()
        if ext not in OK_EXT - {".pdf"}:
            continue
        name = _safe_name(up.filename, used)
        data = await up.read()
        if len(data) > MAX_FILE:
            raise HTTPException(413, f"{up.filename} is larger than 60 MB")
        (d / "files" / name).write_bytes(data)
        saved.append(name)
    room_fix.start(d, key, text.strip()[:2000], saved)
    return {"ok": True}


@app.get("/api/homes/{hid}/fix")
def fix_status(hid: str):
    p = _home_dir(hid) / "fix_job.json"
    if not p.is_file():
        raise HTTPException(404)
    return JSONResponse(json.loads(p.read_text()), headers={"Cache-Control": "no-store"})


@app.post("/api/homes/{hid}/undo")
def undo(hid: str):
    d = _home_dir(hid)
    if room_fix.running(d):
        raise HTTPException(409, "Claude is still working on a change.")
    note = room_fix.undo(d)
    if note is None:
        raise HTTPException(400, "There is nothing to undo.")
    return {"undone": note}


@app.get("/api/homes/{hid}/thumbs/{name}")
def thumb(hid: str, name: str):
    p = _home_dir(hid) / "thumbs" / os.path.basename(name)
    if not p.is_file():
        raise HTTPException(404)
    return FileResponse(p)


@app.get("/api/homes/{hid}/traced.jpg")
def traced(hid: str):
    p = _home_dir(hid) / "traced.jpg"
    if not p.is_file():
        raise HTTPException(404)
    return FileResponse(p)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=STATIC), name="static")
