"""Genera il sito statico in site/ a partire da content/ (i contenuti) e web/ (pagina, stile e logica).

Uso (dalla cartella del repo):
    uv run python -m builder            # controlla i contenuti e rigenera site/
    uv run python -m builder --check    # solo i controlli

site/ è interamente generata: non va modificata a mano (verrebbe sovrascritta).
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import time
from datetime import date
from html import escape
from pathlib import Path

from PIL import Image

from . import content as C
from .assets import Assets, encode
from .html import OG_SIZE, Pages, sitemap

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"
WEB = ROOT / "web"
SITE = ROOT / "site"
CACHE = ROOT / ".cache" / "assets"

PHONE_WIDTH = 1100  # larghezza massima dei ritagli per telefono (un telefono è largo ~390 px × 3)


class BuildError(Exception):
    def __init__(self, problems: list[str]):
        super().__init__("\n".join(problems))
        self.problems = problems


def page_data(A: Assets, p: dict, tid: str) -> dict:
    t = p["_pages"][tid]
    stem = f"progetti/{p['id']}/{tid}"
    W, H = t["size"]
    big = A.page(t, f"{stem}-1920", width=1920)
    small = A.page(t, f"{stem}-1100", width=1100, via=1920)
    phone = []
    for i, b in enumerate(t.get("phone") or [{"rect": [0, 0, W, H]}], 1):
        if "html" in b:
            phone.append({"html": b["html"]})
            continue
        x0, y0, x1, y1 = (max(0, b["rect"][0]), max(0, b["rect"][1]), min(W, b["rect"][2]), min(H, b["rect"][3]))
        width = min(PHONE_WIDTH, round((x1 - x0) * 2))
        img = A.page(t, f"{stem}-m{i}", width=width, clip=[x0, y0, x1, y1], quality=78)
        block = {"src": img["src"], "w": img["w"], "h": img["h"], "rect": [x0, y0, x1, y1]}
        if b.get("text"):
            block["text"] = b["text"]
        phone.append(block)
    out = {"src": {"1920": big["src"], "1100": small["src"]}, "w": big["w"], "h": big["h"],
           "w1100": small["w"], "h1100": small["h"], "size": [W, H], "text": t.get("text", []), "phone": phone}
    if t.get("links"):
        out["links"] = t["links"]
    return out


def zone_data(zone: dict | None) -> dict | None:
    if not zone:
        return None
    out = {"points": zone.get("desktop"), "phone": zone.get("phone")}
    if zone.get("label"):
        out["label"] = zone["label"]
    return out


def build_data(c: C.Content, A: Assets) -> dict:
    site = c.site
    desktop = A.image(c.room["desktop"], "stanza/desktop", quality=82)
    half = round(desktop["w"] / 2)
    desktop_small = A.image(c.room["desktop"], "stanza/desktop-small", width=half, quality=82)
    phone = A.image(c.room["phone"], "stanza/telefono", quality=82)

    projects = []
    for num, p in enumerate(c.projects, 1):
        pid, pdir = p["id"], p["_dir"]
        d = {"id": pid, "num": f"{num:02d}", "category": p["category"]}
        for key in ("theme", "accent"):
            if p.get(key):
                d[key] = p[key]
        d["title"] = p["title"]
        if p.get("hero"):
            d["hero"] = A.image(pdir / p["hero"], f"progetti/{pid}/hero", width=1600, quality=82)["src"]
        d["thumb"] = A.image(pdir / p["cover"], f"progetti/{pid}/copertina", width=800)["src"]
        d["description"] = p["description"]
        d["info"] = p["info"]
        d["software"] = p["software"]
        d["pages"] = [page_data(A, p, tid) for tid in p.get("pages", [])]
        if p.get("nda"):
            d["nda"] = p["nda"]
        if p.get("zone"):
            d["zone"] = zone_data(p["zone"])
        if p.get("items"):
            d["items"] = []
            for it in p["items"]:
                item = {k: it[k] for k in ("id", "kicker", "title", "heading") if it.get(k)}
                item["pages"] = [page_data(A, p, tid) for tid in it["pages"]]
                if it.get("zone"):
                    item["zone"] = zone_data(it["zone"])
                d["items"].append(item)
        projects.append(d)

    a, adir = site["about"], c.root / "about"
    about = {
        "photo": A.image(adir / a["photo"], "about/foto", width=1600, quality=82)["src"],
        "email": a["email"],
        "contacts": a["contacts"],
        "bio": a["bio"],
        "education": a["education"],
        "software": a["software"],
        "softSkills": [{"text": s["text"], **({"icon": A.image(adir / s["icon"], f"about/{Path(s['icon']).stem}", width=200, quality=90)["src"]} if s.get("icon") else {})}
                       for s in a["softSkills"]],
    }
    return {
        "name": site["name"],
        "homeTitle": site["seo"]["homeTitle"],
        "room": {"width": desktop["w"], "height": desktop["h"], "phone": {"width": phone["w"], "height": phone["h"]}},
        "roomImages": {"desktop": desktop["src"], "desktopSmall": desktop_small["src"], "desktopSmallW": desktop_small["w"],
                       "phone": phone["src"], "alt": site.get("roomAlt", f"La stanza di {site['name']}")},
        "about": about,
        "projects": projects,
    }


def og_image(A: Assets, base: str, rel_src: str, name: str, mode: str) -> str:
    """Anteprima per i social (1200 × 630, JPG): "contain" = immagine intera su sfondo del suo colore, "cover" = riempie tagliando."""
    src = A.out / rel_src

    def make():
        im = Image.open(src).convert("RGB")
        W, H = OG_SIZE
        if mode == "contain":
            bg = Image.new("RGB", OG_SIZE, im.getpixel((2, 2)))
            im.thumbnail((W - 80, H - 60), Image.LANCZOS)
            bg.paste(im, ((W - im.width) // 2, (H - im.height) // 2))
            im = bg
        else:
            k = max(W / im.width, H / im.height)
            im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
            x, y = (im.width - W) // 2, (im.height - H) // 2
            im = im.crop((x, y, x + W, y + H))
        return encode(im, "jpeg", 84), {}

    data, _ = A.cached({"op": "og", "src": A.digest(src), "mode": mode}, make)
    return f"{base}/{A.publish(f'og/{name}', 'jpg', data)}"


def fill_template(template: str, values: dict) -> str:
    def sub(m):
        key = m.group(1)
        if key not in values:
            raise KeyError(f"web/index.html: segnaposto sconosciuto {{{{{key}}}}}")
        return str(values[key])
    return re.sub(r"\{\{([\w.]+)\}\}", sub, template)


def old_lastmods(site: Path) -> dict[str, tuple[str, str]]:
    """Dal sito precedente: per ogni pagina la data nella sitemap e il suo html, per non cambiare la data se la pagina è uguale."""
    out = {}
    sm = site / "sitemap.xml"
    if not sm.exists():
        return out
    for loc, lastmod in re.findall(r"<loc>([^<]+)</loc><lastmod>([^<]+)</lastmod>", sm.read_text(encoding="utf-8")):
        path = "/" + loc.split("/", 3)[3] if loc.count("/") >= 3 else "/"
        f = site / path.strip("/") / "index.html"
        out[path] = (lastmod, f.read_text(encoding="utf-8") if f.exists() else "")
    return out


def swap(site_dir: Path, tmp: Path, old_dir: Path) -> None:
    """Mette il sito nuovo al posto del vecchio. Su Windows una cartella non si rinomina finché un programma tiene
    aperto un suo file (l'anteprima, Esplora risorse, l'antivirus): si riprova per qualche secondo e, se resta
    bloccata, si sostituisce il contenuto file per file."""
    for attempt in range(10):
        try:
            if site_dir.exists():
                site_dir.rename(old_dir)
            tmp.rename(site_dir)
            shutil.rmtree(old_dir, ignore_errors=True)
            return
        except PermissionError:
            if old_dir.exists() and not site_dir.exists():
                old_dir.rename(site_dir)  # rimette a posto il vecchio prima di riprovare
            time.sleep(0.5)
    for f in site_dir.rglob("*"):
        if f.is_file() and not (tmp / f.relative_to(site_dir)).exists():
            f.unlink(missing_ok=True)
    shutil.copytree(tmp, site_dir, dirs_exist_ok=True)
    shutil.rmtree(tmp, ignore_errors=True)


def build(root: Path = ROOT, out: Path | None = None, log=print) -> dict:
    """Rigenera il sito. Solleva BuildError con l'elenco dei problemi se i contenuti non sono validi."""
    t0 = time.time()
    content_dir, web, site_dir = root / "content", root / "web", out or root / "site"
    c = C.load(content_dir)
    problems = C.validate(c)
    if problems:
        raise BuildError(problems)

    tmp = site_dir.with_name(site_dir.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    A = Assets(tmp, root / ".cache" / "assets")

    data = build_data(c, A)
    rooms = data.pop("roomImages")
    data_js = "window.SITE = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n"
    values = {
        "name": escape(c.site["name"]),
        "styles.css": A.publish("styles", "css", (web / "styles.css").read_bytes()),
        "app.js": A.publish("app", "js", (web / "app.js").read_bytes()),
        "data.js": A.publish("data", "js", data_js.encode("utf-8")),
        # gli indirizzi nel CSS (variabili) partono dalla radice: valgono anche nelle pagine in sottocartelle
        "room.desktop": rooms["desktop"], "room.desktopSmall": rooms["desktopSmall"],
        "room.desktopSmallCss": "/" + rooms["desktopSmall"], "room.phoneCss": "/" + rooms["phone"],
        "room.desktopW": data["room"]["width"], "room.desktopH": data["room"]["height"],
        "room.desktopSmallW": rooms["desktopSmallW"],
        "room.phone": rooms["phone"], "room.phoneW": data["room"]["phone"]["width"], "room.phoneH": data["room"]["phone"]["height"],
        "room.alt": escape(rooms["alt"]),
    }
    template = fill_template((web / "index.html").read_text(encoding="utf-8"), values)
    for f in ("favicon.svg", "_headers"):
        if (web / f).exists():
            A.copy_static(web / f, f)

    base = c.site["domain"].rstrip("/")
    pages_builder = Pages(c.site, {**data, "roomImages": rooms}, template)
    pages, not_found = pages_builder.all(lambda src, name, mode: og_image(A, base, src, name, mode))

    previous = old_lastmods(site_dir)
    today = date.today().isoformat()
    entries = []
    for path, html, images in pages:
        f = tmp / path.strip("/") / "index.html"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(html, encoding="utf-8", newline="\n")
        old = previous.get(path)
        entries.append((path, old[0] if old and old[1] == html else today, images))
    (tmp / "404.html").write_text(not_found, encoding="utf-8", newline="\n")
    (tmp / "sitemap.xml").write_text(sitemap(base, entries), encoding="utf-8", newline="\n")
    (tmp / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {base}/sitemap.xml\n", encoding="utf-8", newline="\n")

    # sostituisce il sito vecchio con quello nuovo solo alla fine, quando è tutto pronto
    old_dir = site_dir.with_name(site_dir.name + ".old")
    shutil.rmtree(old_dir, ignore_errors=True)
    swap(site_dir, tmp, old_dir)
    A.prune()

    size = sum(f.stat().st_size for f in site_dir.rglob("*") if f.is_file())
    summary = {"pagine": len(pages), "progetti": len(c.projects), "immagini_nuove": A.stats["nuovi"], "dalla_cache": A.stats["cache"],
               "mb": round(size / 1e6, 1), "secondi": round(time.time() - t0, 1)}
    log(f"sito generato in {site_dir}: {summary['pagine']} pagine, {summary['mb']} MB, "
        f"{summary['immagini_nuove']} immagini nuove ({summary['dalla_cache']} dalla cache), {summary['secondi']} s")
    return summary


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "--check" in argv:
        c = C.load(CONTENT)
        problems = C.validate(c)
        print("\n".join(f"✗ {p}" for p in problems) if problems else "✓ contenuti a posto")
        return 1 if problems else 0
    try:
        build()
    except BuildError as e:
        print("Il sito non è stato generato. Da sistemare:\n" + "\n".join(f"✗ {p}" for p in e.problems), file=sys.stderr)
        return 1
    return 0
