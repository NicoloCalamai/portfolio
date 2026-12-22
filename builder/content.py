"""Lettura e controllo della cartella content/.

    content/
      sito.json                     nome, dominio, testi SEO, ordine dei progetti, About
      about/                        foto e icone delle soft skill
      stanza/desktop.jpg            stanza orizzontale (computer)
      stanza/telefono.jpg           stanza verticale (telefono)
      progetti/<id>/progetto.json   un progetto: testi, immagini, tavole, zona nella stanza, elementi
      progetti/<id>/tavole/<tid>/   una tavola: tavola.json + sfondo (tavola.pdf oppure un'immagine)

`load()` restituisce i dati con i percorsi dei file già risolti; `validate()` l'elenco dei problemi, in italiano,
da mostrare a chi ha preparato i contenuti (il build si ferma se ce ne sono).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from .jsonio import read_json

CATEGORIES = ("product", "graphic")
THEMES = ("light", "grey", "dark")
ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")


@dataclass
class Content:
    root: Path
    site: dict
    projects: list[dict]
    room: dict  # {"desktop": Path, "phone": Path}
    problems: list[str] = field(default_factory=list)


def load(root: Path) -> Content:
    root = Path(root)
    problems: list[str] = []
    site = read_json(root / "sito.json")
    projects = []
    for pid in site.get("projects", []):
        pdir = root / "progetti" / pid
        if not (pdir / "progetto.json").exists():
            problems.append(f"sito.json: il progetto «{pid}» è nell'elenco ma manca content/progetti/{pid}/progetto.json")
            continue
        projects.append(load_project(pdir))
    listed = set(site.get("projects", []))
    for d in sorted((root / "progetti").glob("*/progetto.json")):
        if d.parent.name not in listed:
            problems.append(f"progetti/{d.parent.name}: la cartella esiste ma il progetto non è nell'elenco di sito.json (non viene pubblicato)")
    room = {"desktop": root / "stanza" / "desktop.jpg", "phone": root / "stanza" / "telefono.jpg"}
    for key, ext in (("desktop", "desktop"), ("phone", "telefono")):
        if not room[key].exists():  # accetta anche png/webp
            alt = next((root / "stanza" / f"{ext}{e}" for e in IMAGE_EXT if (root / "stanza" / f"{ext}{e}").exists()), None)
            room[key] = alt or room[key]
    return Content(root, site, projects, room, problems)


def load_project(pdir: Path) -> dict:
    p = read_json(pdir / "progetto.json")
    p["id"] = pdir.name
    p["_dir"] = pdir
    tavole = pdir / "tavole"
    p["_pages"] = {d.name: load_page(d) for d in sorted(tavole.iterdir()) if (d / "tavola.json").exists()} if tavole.exists() else {}
    return p


def load_page(tdir: Path) -> dict:
    t = read_json(tdir / "tavola.json")
    t["_dir"] = tdir
    t["_key"] = f"{tdir.parent.parent.name}/{tdir.name}"
    return t


def image_size(path: Path) -> tuple[int, int]:
    with Image.open(path) as im:
        return im.size


# ---------- controlli ----------
def validate(c: Content) -> list[str]:
    out = list(c.problems)
    s = c.site
    for key in ("name", "domain", "projects", "about", "seo"):
        if not s.get(key):
            out.append(f"sito.json: manca «{key}»")
    seen = set()
    for pid in s.get("projects", []):
        if pid in seen:
            out.append(f"sito.json: il progetto «{pid}» compare due volte nell'elenco")
        seen.add(pid)

    room_size = {}
    for key, label in (("desktop", "orizzontale"), ("phone", "per telefono")):
        f = c.room[key]
        if not f.exists():
            out.append(f"stanza: manca l'immagine della stanza {label} ({f.relative_to(c.root)})")
        else:
            room_size[key] = image_size(f)

    for p in c.projects:
        out += validate_project(p, room_size)

    a = s.get("about", {})
    adir = c.root / "about"
    if a.get("photo") and not (adir / a["photo"]).exists():
        out.append(f"about: manca la foto about/{a['photo']}")
    for i, sk in enumerate(a.get("softSkills", []), 1):
        if not isinstance(sk, dict) or not sk.get("text"):
            out.append(f"about: la soft skill n. {i} non ha testo")
        elif sk.get("icon") and not (adir / sk["icon"]).exists():
            out.append(f"about: manca l'icona about/{sk['icon']} della soft skill «{sk['text']}»")
    return out


def validate_project(p: dict, room_size: dict) -> list[str]:
    where = f"progetti/{p['id']}"
    out = []
    if not ID_RE.match(p["id"]):
        out.append(f"{where}: il nome della cartella può contenere solo lettere minuscole, numeri e trattini")
    if p.get("category") not in CATEGORIES:
        out.append(f"{where}: «category» deve essere uno tra {', '.join(CATEGORIES)}")
    if p.get("theme") and p["theme"] not in THEMES:
        out.append(f"{where}: «theme» deve essere uno tra {', '.join(THEMES)}")
    if not p.get("title") or not isinstance(p["title"], list):
        out.append(f"{where}: manca il titolo («title», una lista di righe)")
    for key in ("description", "info", "software"):
        if not isinstance(p.get(key), list):
            out.append(f"{where}: «{key}» deve essere una lista")
    for key in ("hero", "cover"):
        if p.get(key) and not (p["_dir"] / p[key]).exists():
            out.append(f"{where}: manca l'immagine {p[key]} («{key}»)")
    if not p.get("cover"):
        out.append(f"{where}: manca la copertina («cover»), usata nell'overview")
    if not p.get("hero") and not p.get("items"):
        out.append(f"{where}: serve un'immagine principale («hero») oppure degli elementi («items»)")

    out += check_pages(where, p, p.get("pages", []))
    out += check_zone(where, p.get("zone"), room_size, need_label=True)
    ids = set()
    for it in p.get("items", []):
        iw = f"{where} › {it.get('id', '?')}"
        if not ID_RE.match(it.get("id", "")):
            out.append(f"{iw}: «id» mancante o non valido (solo minuscole, numeri e trattini)")
        if it.get("id") in ids:
            out.append(f"{iw}: «id» ripetuto")
        ids.add(it.get("id"))
        if not it.get("title"):
            out.append(f"{iw}: manca il titolo")
        if not it.get("pages"):
            out.append(f"{iw}: servono delle tavole («pages»)")
        out += check_pages(iw, p, it.get("pages", []))
        out += check_zone(iw, it.get("zone"), room_size)

    used = set(p.get("pages", [])) | {t for it in p.get("items", []) for t in it.get("pages", [])}
    for tid, t in p["_pages"].items():
        if tid not in used:
            out.append(f"{where}: la tavola {tid} esiste ma non è usata (aggiungila a «pages» o eliminala)")
        out += check_page(f"{where} › tavola {tid}", t)
    return out


def check_pages(where: str, p: dict, pages: list) -> list[str]:
    return [f"{where}: la tavola «{tid}» non esiste (manca tavole/{tid}/tavola.json)" for tid in pages if tid not in p["_pages"]]


def check_page(where: str, t: dict) -> list[str]:
    out = []
    bg = t.get("background")
    if not bg or not (t["_dir"] / bg).exists():
        out.append(f"{where}: manca lo sfondo ({bg or 'background'})")
    if not (isinstance(t.get("size"), list) and len(t["size"]) == 2):
        out.append(f"{where}: «size» deve essere [larghezza, altezza]")
    n = len(t.get("text", []))
    for i, b in enumerate(t.get("phone", [])):
        if "html" in b:
            continue
        r = b.get("rect")
        if not (isinstance(r, list) and len(r) == 4 and r[0] < r[2] and r[1] < r[3]):
            out.append(f"{where}: il blocco per telefono n. {i + 1} ha un riquadro non valido")
        if any(not (0 <= j < n) for j in b.get("text", [])):
            out.append(f"{where}: il blocco per telefono n. {i + 1} si riferisce a scritte che non esistono")
    for l in t.get("links", []):
        if not l.get("href") or len(l.get("rect", [])) != 4:
            out.append(f"{where}: un link non ha indirizzo o riquadro")
    return out


def check_zone(where: str, zone: dict | None, room_size: dict, need_label=False) -> list[str]:
    if not zone:
        return []
    out = []
    if need_label and not zone.get("label"):
        out.append(f"{where}: la zona nella stanza non ha un'etichetta («label»)")
    for key, label in (("desktop", "orizzontale"), ("phone", "per telefono")):
        pts = zone.get(key)
        if pts is None:
            continue
        if len(pts) < 3:
            out.append(f"{where}: la zona nella stanza {label} ha meno di 3 punti")
            continue
        w, h = room_size.get(key, (10**6, 10**6))
        if any(not (0 <= x <= w and 0 <= y <= h) for x, y in pts):
            out.append(f"{where}: la zona nella stanza {label} esce dall'immagine ({w} × {h})")
    return out
