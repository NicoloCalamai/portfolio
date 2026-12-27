"""Studio: applicazione locale per gestire il portfolio senza toccare file e codice.

Avvio (dalla cartella del repo):  uv run python -m studio     → si apre il browser su http://127.0.0.1:8765/studio/

- /studio/            l'interfaccia (studio/static/)
- /studio/api/...     le operazioni sui contenuti (content/), il build e la pubblicazione
- /                   l'anteprima: il sito generato in site/, esattamente come sarà online
"""
from __future__ import annotations

import io
import re
import time
import shutil
import threading
import uuid
from pathlib import Path

import pymupdf
from fastapi import Body, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps

from builder import content as C
from builder.assets import encode, render_pdf
from builder.build import BuildError, build
from builder.jsonio import read_json, write_json
from builder.pdfimport import auto_layout, import_page, largest_image
from builder.tavola import relayout

from . import publish, roomdiff, templates

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"
SITE = ROOT / "site"
UPLOADS = ROOT / ".cache" / "uploads"
PREVIEWS = ROOT / ".cache" / "previews"
STATIC = Path(__file__).parent / "static"

app = FastAPI(title="Studio portfolio")
lock = threading.Lock()  # una modifica / un build alla volta


# ---------- utilità ----------
def site_json() -> dict:
    return read_json(CONTENT / "sito.json")


def write_if_changed(f: Path, data):
    """Scrive solo se il contenuto è davvero diverso: un salvataggio senza modifiche non tocca il file."""
    if not f.exists() or read_json(f) != data:
        write_json(f, data)


def save_site(data: dict):
    write_if_changed(CONTENT / "sito.json", data)


def pdir(pid: str) -> Path:
    if not C.ID_RE.match(pid):
        raise HTTPException(400, "Nome del progetto non valido")
    d = CONTENT / "progetti" / pid
    if not (d / "progetto.json").exists():
        raise HTTPException(404, f"Il progetto «{pid}» non esiste")
    return d


def project_json(pid: str) -> dict:
    return read_json(pdir(pid) / "progetto.json")


OPTIONAL = {"theme", "accent", "hero", "nda", "zone", "items", "kicker", "heading"}  # se vuoti non si scrivono


def tidy(data: dict) -> dict:
    """Toglie i campi interni (_…, id) e quelli facoltativi vuoti: selezionare e deselezionare una voce
    non deve lasciare `"items": []` o `"nda": false` nel file, cioè una modifica che git vede ma il sito no."""
    out = {}
    for k, v in data.items():
        if k.startswith("_") or k == "id" and "category" in data:
            continue
        if k in OPTIONAL and v in (None, False, "", [], {}):
            continue
        if k == "items" and isinstance(v, list):
            v = [tidy(it) for it in v]
        out[k] = v
    return out


def save_project(pid: str, data: dict):
    f = pdir(pid) / "progetto.json"
    clean = tidy(data)
    write_if_changed(f, clean)


def tdir(pid: str, tid: str) -> Path:
    if not re.match(r"^[\w-]+$", tid):
        raise HTTPException(400, "Tavola non valida")
    d = pdir(pid) / "tavole" / tid
    if not (d / "tavola.json").exists():
        raise HTTPException(404, f"La tavola {tid} non esiste")
    return d


def next_tid(pid: str) -> str:
    existing = [int(d.name) for d in (pdir(pid) / "tavole").glob("*") if d.name.isdigit()] if (pdir(pid) / "tavole").exists() else []
    return f"{max(existing, default=0) + 1:02d}"


def slugify(text: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "progetto"


def save_image(upload: UploadFile, dest_stem: Path, max_width: int | None = None) -> str:
    """Salva un'immagine caricata come WebP (qualità alta: il sito poi la ricomprime). Restituisce il nome del file."""
    data = upload.file.read()
    try:
        im = Image.open(io.BytesIO(data))
        im = ImageOps.exif_transpose(im).convert("RGB")
    except Exception:
        raise HTTPException(400, "Il file non è un'immagine leggibile (usa JPG, PNG o WebP)")
    if max_width and im.width > max_width:
        im = im.resize((max_width, round(im.height * max_width / im.width)), Image.LANCZOS)
    dest = dest_stem.with_suffix(".webp")
    dest.parent.mkdir(parents=True, exist_ok=True)
    for old in dest.parent.glob(dest_stem.name + ".*"):
        old.unlink()
    dest.write_bytes(encode(im, "webp", 92))
    return dest.name


def png(im: Image.Image, fmt="webp", quality=80) -> Response:
    return Response(encode(im, fmt, quality), media_type=f"image/{fmt}", headers={"Cache-Control": "no-cache"})


# ---------- stato generale ----------
@app.get("/studio/api/state")
def state():
    c = C.load(CONTENT)
    problems = C.validate(c)
    projects = []
    for p in c.projects:
        projects.append({
            "id": p["id"], "title": p.get("title", []), "category": p.get("category"),
            "cover": f"/studio/api/file/progetti/{p['id']}/{p['cover']}" if p.get("cover") else None,
            "pages": len(p["_pages"]), "items": len(p.get("items", [])), "missingZone": missing_zone(p),
            "problems": [x for x in problems if x.startswith(f"progetti/{p['id']}:") or x.startswith(f"progetti/{p['id']} ")],
        })
    pending = read_pending()
    return {"site": c.site, "projects": projects, "problems": problems, "git": publish.status(ROOT),
            "pending": {k: len(pending.get(k, [])) for k in SIDES}}


@app.get("/studio/api/file/{path:path}")
def content_file(path: str):
    f = (CONTENT / path).resolve()
    if CONTENT.resolve() not in f.parents or not f.is_file():
        raise HTTPException(404)
    return FileResponse(f, headers={"Cache-Control": "no-cache"})


# ---------- progetti ----------
@app.get("/studio/api/projects/{pid}")
def get_project(pid: str):
    d = pdir(pid)
    p = read_json(d / "progetto.json")
    tavole = []
    if (d / "tavole").exists():
        for t in sorted((d / "tavole").iterdir()):
            if (t / "tavola.json").exists():
                tj = read_json(t / "tavola.json")
                tavole.append({"tid": t.name, "size": tj.get("size"), "phoneBlocks": len(tj.get("phone", [])),
                               "preview": f"/studio/api/projects/{pid}/tavole/{t.name}/preview.webp?w=480&v={int((t / 'tavola.json').stat().st_mtime)}"})
    return {"id": pid, "project": p, "tavole": tavole}


@app.put("/studio/api/projects/{pid}")
def put_project(pid: str, data: dict = Body(...)):
    with lock:
        p = data.get("project", data)
        save_project(pid, p)
    return get_project(pid)


@app.post("/studio/api/projects")
def new_project(data: dict = Body(...)):
    title = (data.get("title") or "").strip()
    if not title:
        raise HTTPException(400, "Serve un titolo")
    category = data.get("category") if data.get("category") in C.CATEGORIES else "product"
    with lock:
        site = site_json()
        pid = base = slugify(data.get("id") or title)
        n = 2
        while (CONTENT / "progetti" / pid).exists():
            pid = f"{base}-{n}"
            n += 1
        d = CONTENT / "progetti" / pid
        (d / "tavole").mkdir(parents=True)
        write_json(d / "progetto.json", {"category": category, "title": title.split("\n"), "description": [], "info": [],
                                         "software": [], "pages": []})
        site["projects"].append(pid)
        save_site(site)
    return {"id": pid}


@app.delete("/studio/api/projects/{pid}")
def delete_project(pid: str):
    with lock:
        d = pdir(pid)
        site = site_json()
        site["projects"] = [x for x in site["projects"] if x != pid]
        save_site(site)
        shutil.rmtree(d)
    return {"ok": True}


@app.put("/studio/api/order")
def put_order(data: dict = Body(...)):
    with lock:
        site = site_json()
        order = data["projects"]
        if sorted(order) != sorted(site["projects"]):
            raise HTTPException(400, "L'elenco dei progetti non corrisponde")
        site["projects"] = order
        save_site(site)
    return {"ok": True}


@app.post("/studio/api/projects/{pid}/image")
def project_image(pid: str, kind: str = Query(...), file: UploadFile = File(...)):
    if kind not in ("hero", "cover"):
        raise HTTPException(400)
    with lock:
        d = pdir(pid)
        name = save_image(file, d / ("hero" if kind == "hero" else "copertina"), max_width=2000 if kind == "hero" else 1000)
        p = read_json(d / "progetto.json")
        p[kind] = name
        save_project(pid, p)
    return get_project(pid)


@app.delete("/studio/api/projects/{pid}/image")
def delete_project_image(pid: str, kind: str = Query(...)):
    with lock:
        d = pdir(pid)
        p = read_json(d / "progetto.json")
        if p.get(kind) and (d / p[kind]).exists():
            (d / p[kind]).unlink()
        p.pop(kind, None)
        save_project(pid, p)
    return get_project(pid)


# ---------- tavole ----------
def preview_image(t: Path, width: int) -> Image.Image:
    tj = read_json(t / "tavola.json")
    bg = t / tj["background"]
    key = f"{t.parent.parent.name}-{t.name}-{width}-{int(bg.stat().st_mtime)}-{bg.stat().st_size}"
    cached = PREVIEWS / f"{key}.webp"
    if cached.exists():
        return Image.open(cached)
    if bg.suffix.lower() == ".pdf":
        im = render_pdf(pymupdf.open(bg)[0], width=width)
    else:
        im = Image.open(bg).convert("RGB")
        im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
    PREVIEWS.mkdir(parents=True, exist_ok=True)
    im.save(cached, "WEBP", quality=80)
    return im


@app.get("/studio/api/projects/{pid}/tavole/{tid}/preview.webp")
def tavola_preview(pid: str, tid: str, w: int = 480):
    return png(preview_image(tdir(pid, tid), max(120, min(w, 1920))))


@app.get("/studio/api/projects/{pid}/tavole/{tid}")
def get_tavola(pid: str, tid: str):
    t = read_json(tdir(pid, tid) / "tavola.json")
    return {"tid": tid, "tavola": t, "preview": f"/studio/api/projects/{pid}/tavole/{tid}/preview.webp?w=1600"}


@app.put("/studio/api/projects/{pid}/tavole/{tid}")
def put_tavola(pid: str, tid: str, data: dict = Body(...)):
    """Salva la versione per telefono e i link. I blocchi di testo il cui riquadro è cambiato (e che non sono stati
    scritti a mano) vengono rigenerati dalle scritte della tavola."""
    with lock:
        f = tdir(pid, tid) / "tavola.json"
        t = read_json(f)
        phone = []
        for b in data.get("phone", []):
            r = [round(v) for v in b["rect"]] if b.get("rect") else None
            if b.get("kind") == "t" or "html" in b:
                block = {"html": b.get("html", ""), "rect": r}
                if b.get("edited"):
                    block["edited"] = True
                changed = r != b.get("_rect0") or not block["html"]
                block["_regen"] = changed and not b.get("edited")
            else:
                block = {"rect": r}
            phone.append(block)
        t["phone"] = phone
        t["links"] = [{"rect": [round(v) for v in l["rect"]], "href": l["href"], "label": l.get("label") or "Apri il link"}
                      for l in data.get("links", []) if l.get("href") and l.get("rect")]
        if not t["links"]:
            t.pop("links")
        # rigenera solo i blocchi che lo richiedono
        regen = [b.pop("_regen") for b in t["phone"] if "html" in b]
        keep = {i: b["html"] for i, b in enumerate(x for x in t["phone"] if "html" in x) if not regen[i]}
        relayout(t)
        for i, b in enumerate(x for x in t["phone"] if "html" in x):
            if i in keep:
                b["html"] = keep[i]
        write_if_changed(f, t)
    return get_tavola(pid, tid)


@app.post("/studio/api/projects/{pid}/tavole/{tid}/auto")
def auto_phone(pid: str, tid: str):
    """Ripropone la versione per telefono automatica (solo per tavole da PDF)."""
    with lock:
        d = tdir(pid, tid)
        t = read_json(d / "tavola.json")
        bg = d / t["background"]
        if bg.suffix.lower() != ".pdf":
            raise HTTPException(400, "Disponibile solo per le tavole importate da PDF")
        layout = auto_layout(pymupdf.open(bg)[0])
        t["phone"] = [{"html": "", "rect": list(r)} if k == "t" else {"rect": list(r)} for k, *r in layout]
        relayout(t)
        t["phone"] = [b for b in t["phone"] if "html" not in b or b["html"]]
        write_json(d / "tavola.json", t)
    return get_tavola(pid, tid)


@app.delete("/studio/api/projects/{pid}/tavole/{tid}")
def delete_tavola(pid: str, tid: str):
    with lock:
        d = tdir(pid, tid)
        p = project_json(pid)
        p["pages"] = [x for x in p.get("pages", []) if x != tid]
        for it in p.get("items", []):
            it["pages"] = [x for x in it.get("pages", []) if x != tid]
        save_project(pid, p)
        shutil.rmtree(d)
    return get_project(pid)


# ---------- importazione da PDF ----------
@app.post("/studio/api/uploads")
def upload_pdf(file: UploadFile = File(...)):
    uid = uuid.uuid4().hex[:12]
    UPLOADS.mkdir(parents=True, exist_ok=True)
    dest = UPLOADS / f"{uid}.pdf"
    with open(dest, "wb") as f:
        shutil.copyfileobj(file.file, f)
    try:
        doc = pymupdf.open(dest)
    except Exception:
        dest.unlink()
        raise HTTPException(400, "Il file non è un PDF leggibile")
    pages = [{"n": i + 1, "size": [round(p.rect.width), round(p.rect.height)],
              "preview": f"/studio/api/uploads/{uid}/{i + 1}.webp"} for i, p in enumerate(doc)]
    return {"upload": uid, "name": file.filename, "pages": pages}


@app.get("/studio/api/uploads/{uid}/{n}.webp")
def upload_preview(uid: str, n: int, w: int = 360):
    f = UPLOADS / f"{re.sub(r'[^a-f0-9]', '', uid)}.pdf"
    if not f.exists():
        raise HTTPException(404)
    return png(render_pdf(pymupdf.open(f)[n - 1], width=w))


@app.post("/studio/api/projects/{pid}/import")
def import_pdf(pid: str, data: dict = Body(...)):
    """data: {upload, pages: [{n, action: "tavola" | "hero" | "cover" | "skip", stripTitle, target: "" | id elemento}]}"""
    f = UPLOADS / f"{re.sub(r'[^a-f0-9]', '', data['upload'])}.pdf"
    if not f.exists():
        raise HTTPException(404, "Il PDF caricato non c'è più: ricaricalo")
    with lock:
        d = pdir(pid)
        p = read_json(d / "progetto.json")
        doc = pymupdf.open(f)
        created = []
        for entry in data["pages"]:
            n, action = int(entry["n"]), entry.get("action", "tavola")
            page = doc[n - 1]
            if action in ("hero", "cover"):
                rect = largest_image(page) or page.rect
                width = 1400 if action == "hero" else 900
                im = render_pdf(page, clip=rect, width=width)
                if action == "cover":  # copertina dell'overview: proporzioni fisse (come le altre), ritaglio centrato
                    im = ImageOps.fit(im, (600, 729), Image.LANCZOS)
                name = "hero.webp" if action == "hero" else "copertina.webp"
                for old in d.glob(("hero" if action == "hero" else "copertina") + ".*"):
                    old.unlink()
                (d / name).write_bytes(encode(im, "webp", 92))
                p[action] = name
            elif action == "tavola":
                tid = next_tid(pid)
                import_page(doc, n, d / "tavole" / tid, strip_title=bool(entry.get("stripTitle")))
                target = entry.get("target")
                item = next((it for it in p.get("items", []) if it["id"] == target), None) if target else None
                (item.setdefault("pages", []) if item else p.setdefault("pages", [])).append(tid)
                created.append(tid)
        save_project(pid, p)
    return {**get_project(pid), "created": created}


# ---------- tavole da modello (senza PDF) ----------
@app.get("/studio/api/templates")
def list_templates():
    return templates.catalog()


@app.post("/studio/api/projects/{pid}/compose")
async def compose_tavola(pid: str, template: str = Form(...), title: str = Form(""), text: str = Form(""),
                         target: str = Form(""), files: list[UploadFile] = File(default=[])):
    images = [Image.open(io.BytesIO(await f.read())) for f in files]
    with lock:
        d = pdir(pid)
        p = read_json(d / "progetto.json")
        tid = next_tid(pid)
        try:
            templates.compose(d / "tavole" / tid, template, images=images, title=title, text=text)
        except ValueError as e:
            raise HTTPException(400, str(e))
        item = next((it for it in p.get("items", []) if it["id"] == target), None) if target else None
        (item.setdefault("pages", []) if item else p.setdefault("pages", [])).append(tid)
        save_project(pid, p)
    return {**get_project(pid), "created": [tid]}


# ---------- About e impostazioni ----------
@app.put("/studio/api/site")
def put_site(data: dict = Body(...)):
    with lock:
        site = site_json()
        for key in ("name", "domain", "roomAlt", "seo", "about"):
            if key in data:
                site[key] = data[key]
        save_site(site)
    return state()


@app.post("/studio/api/about/image")
def about_image(kind: str = Query(...), index: int = Query(0), file: UploadFile = File(...)):
    with lock:
        site = site_json()
        adir = CONTENT / "about"
        if kind == "photo":
            site["about"]["photo"] = save_image(file, adir / "foto", max_width=2000)
        elif kind == "skill":
            skills = site["about"]["softSkills"]
            if not 0 <= index < len(skills):
                raise HTTPException(400)
            skills[index]["icon"] = save_image(file, adir / f"skill-{uuid.uuid4().hex[:6]}", max_width=320)
        else:
            raise HTTPException(400)
        save_site(site)
    return state()


# ---------- stanza ----------
SIDES = ("desktop", "phone")
PENDING = CONTENT / "stanza" / "in-attesa.json"


def read_pending() -> dict:
    """Aree trovate cambiando l'immagine della stanza ma non ancora collegate a un progetto (es. l'oggetto di un
    progetto che verrà aggiunto dopo): {"desktop": [{points, area, date}], "phone": [...]}. Il sito non le usa."""
    data = read_json(PENDING) if PENDING.exists() else {}
    return {k: data.get(k, []) for k in SIDES}


def save_pending(data: dict):
    data = {k: data.get(k) for k in SIDES if data.get(k)}
    if data:
        write_if_changed(PENDING, data)
    else:
        PENDING.unlink(missing_ok=True)


def missing_zone(p: dict) -> list[str]:
    """Lati (computer, telefono) dove il progetto, o uno dei suoi elementi, non ha ancora una zona nella stanza.
    In una collezione si clicca sui singoli elementi, quindi conta solo la loro zona."""
    targets = p.get("items") or [p]
    return [k for k in SIDES if any(not (t.get("zone") or {}).get(k) for t in targets)]


@app.get("/studio/api/room")
def room_info():
    c = C.load(CONTENT)
    out = {}
    for key in ("desktop", "phone"):
        f = c.room[key]
        w, h = C.image_size(f) if f.exists() else (0, 0)
        out[key] = {"src": f"/studio/api/file/stanza/{f.name}?v={int(f.stat().st_mtime) if f.exists() else 0}", "width": w, "height": h}
    zones = []
    for p in c.projects:
        zones.append({"project": p["id"], "item": None, "name": " ".join(p.get("title", [])), "zone": p.get("zone")})
        for it in p.get("items", []):
            zones.append({"project": p["id"], "item": it["id"], "name": it.get("title", it["id"]), "zone": it.get("zone")})
    return {"room": out, "zones": zones, "pending": read_pending()}


@app.put("/studio/api/room/zones")
def put_zones(data: dict = Body(...)):
    """data: {zones: [{project, item, zone}], pending?: {desktop, phone}}: aggiorna le zone dei progetti/elementi
    indicati e, se presenti, le aree in attesa."""
    with lock:
        if "pending" in data:
            save_pending({**read_pending(), **data["pending"]})
        by_project: dict[str, dict] = {}
        for z in data["zones"]:
            p = by_project.setdefault(z["project"], project_json(z["project"]))
            target = p if not z.get("item") else next((it for it in p.get("items", []) if it["id"] == z["item"]), None)
            if target is None:
                raise HTTPException(400, f"Elemento {z['item']} non trovato")
            zone = {k: v for k, v in (z.get("zone") or {}).items() if v}
            if zone.get("desktop") or zone.get("phone"):
                target["zone"] = zone
            else:
                target.pop("zone", None)
        for pid, p in by_project.items():
            save_project(pid, p)
    return room_info()


@app.post("/studio/api/room/{which}")
def upload_room(which: str, file: UploadFile = File(...)):
    """Nuova immagine della stanza: la salva da parte e propone le zone degli oggetti nuovi o cambiati
    confrontandola con quella attuale (l'immagine attuale viene sostituita solo con /apply)."""
    if which not in ("desktop", "phone"):
        raise HTTPException(400)
    data = file.file.read()
    try:
        new = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    except Exception:
        raise HTTPException(400, "Il file non è un'immagine leggibile")
    UPLOADS.mkdir(parents=True, exist_ok=True)
    uid = uuid.uuid4().hex[:12]
    new.save(UPLOADS / f"room-{uid}.png")
    c = C.load(CONTENT)
    old = Image.open(c.room[which]).convert("RGB")
    zones = [z["zone"].get(which) for z in room_info()["zones"] if z["zone"] and z["zone"].get(which)]
    result = roomdiff.analyze(old, new, zones)
    return {"upload": uid, "which": which, "width": new.width, "height": new.height,
            "preview": f"/studio/api/uploads/room-{uid}.webp", **result}


@app.get("/studio/api/uploads/room-{uid}.webp")
def room_upload_preview(uid: str):
    f = UPLOADS / f"room-{re.sub(r'[^a-f0-9]', '', uid)}.png"
    if not f.exists():
        raise HTTPException(404)
    return png(Image.open(f), quality=85)


@app.post("/studio/api/room/{which}/apply")
def apply_room(which: str, data: dict = Body(...)):
    """Sostituisce la stanza con l'immagine caricata. `transform`: se l'inquadratura è cambiata, sposta anche le zone
    esistenti (matrice 3×3 proposta da /room/<which>); `zones`: le zone nuove o corrette da salvare."""
    f = UPLOADS / f"room-{re.sub(r'[^a-f0-9]', '', data['upload'])}.png"
    if not f.exists() or which not in ("desktop", "phone"):
        raise HTTPException(404, "L'immagine caricata non c'è più: ricaricala")
    with lock:
        c = C.load(CONTENT)
        dest = CONTENT / "stanza" / ("desktop.jpg" if which == "desktop" else "telefono.jpg")
        for old in (CONTENT / "stanza").glob(dest.stem + ".*"):
            old.unlink()
        Image.open(f).convert("RGB").save(dest, "JPEG", quality=95)
        m = data.get("transform")
        pending = read_pending()
        if m:
            pending[which] = [{**a, "points": roomdiff.transform_points(a["points"], m)} for a in pending[which]]
        today = time.strftime("%Y-%m-%d")
        pending[which] += [{"points": a["points"], "area": a.get("area"), "date": today} for a in data.get("pending", [])]
        save_pending(pending)
        if m:
            for p in c.projects:
                pj = project_json(p["id"])
                for target in [pj, *pj.get("items", [])]:
                    pts = (target.get("zone") or {}).get(which)
                    if pts:
                        target["zone"][which] = roomdiff.transform_points(pts, m)
                save_project(p["id"], pj)
    if data.get("zones"):
        put_zones({"zones": data["zones"]})
    return room_info()


# ---------- build, anteprima e pubblicazione ----------
@app.post("/studio/api/build")
def do_build():
    with lock:
        try:
            summary = build(ROOT)
        except BuildError as e:
            return JSONResponse({"ok": False, "problems": e.problems}, status_code=200)
    return {"ok": True, "summary": summary}


@app.post("/studio/api/publish")
def do_publish():
    with lock:
        try:
            build(ROOT)
        except BuildError as e:
            return {"ok": False, "problems": e.problems, "log": []}
        return publish.publish(ROOT)


@app.post("/studio/api/sync")
def do_sync():
    with lock:
        return publish.pull(ROOT)


# ---------- file statici ----------
app.mount("/studio/static", StaticFiles(directory=STATIC), name="studio-static")


@app.get("/studio/")
def studio_index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/studio")
def studio_redirect():
    return RedirectResponse("/studio/")


class PreviewFiles(StaticFiles):
    """Il sito generato, senza cache: dopo un build l'anteprima mostra subito la versione nuova."""

    def file_response(self, *args, **kwargs):
        resp = super().file_response(*args, **kwargs)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


SITE.mkdir(exist_ok=True)
app.mount("/", PreviewFiles(directory=SITE, html=True, check_dir=False), name="preview")
