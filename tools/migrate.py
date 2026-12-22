"""Migrazione una tantum: dal vecchio sito (site/projects.js scritto a mano + "Portfolio def.pdf" unico)
alla cartella content/, un progetto per cartella e una cartella per tavola.

Uso (dalla cartella del repo, con il vecchio site/ ancora presente):
    uv run python tools/migrate.py
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from builder.jsonio import write_json  # noqa: E402
from builder.pdfimport import import_page  # noqa: E402

OLD = ROOT / "site"
PDF = ROOT / "Portfolio def.pdf"
CONTENT = ROOT / "content"

# ---- dal vecchio tools/build_assets.py ----
TITLE_PAGES = [27, 29, 31, 34, 36, 38, 40]
HEAD = ("t", 0, 15, 960, 100)
THREE_TALL = [("i", 35, 35, 645, 1046), ("i", 655, 35, 1265, 1046), ("i", 1275, 35, 1885, 1046)]
THREE_TALL_HEAD = [HEAD, ("i", 35, 118, 645, 1046), ("i", 655, 118, 1265, 1046), ("i", 1275, 118, 1885, 1046)]
SPREADS = [("i", 36, 120, 588, 515), ("i", 684, 118, 1237, 516), ("i", 1332, 120, 1884, 515),
           ("t", 0, 545, 960, 625), ("i", 36, 649, 588, 1045), ("i", 684, 649, 1236, 1045), ("i", 1332, 649, 1884, 1045)]
PHONE_LAYOUT = {
    6: [HEAD, ("i", 25, 100, 975, 1065), ("t", 975, 15, 1920, 370), ("i", 990, 375, 1900, 1065)],
    7: [("t", 0, 15, 640, 200), ("i", 80, 210, 600, 1060), ("i", 650, 75, 1900, 1060)],
    8: [HEAD, ("i", 0, 100, 1920, 1080)],
    9: [HEAD, ("i", 20, 100, 640, 980), ("i", 670, 100, 1900, 1000)],
    10: [HEAD, ("i", 25, 110, 1275, 1055), ("i", 1285, 110, 1900, 1055)],
    11: [HEAD, ("i", 25, 180, 1270, 905), ("i", 1270, 180, 1900, 905)],
    12: [HEAD, ("i", 25, 110, 955, 1055), ("i", 966, 110, 1900, 1055)],
    13: [HEAD, ("i", 25, 110, 1275, 1055), ("t", 1580, 105, 1900, 265), ("i", 1280, 270, 1900, 1055)],
    15: [HEAD, ("i", 25, 100, 900, 480), ("t", 25, 540, 700, 600), ("i", 25, 600, 1240, 1060), ("i", 1250, 90, 1900, 1060)],
    16: THREE_TALL,
    18: [("i", 0, 0, 1920, 1080)],
    22: [HEAD, ("i", 25, 110, 920, 750), ("t", 25, 750, 660, 1060), ("i", 950, 110, 1900, 1055)],
    23: [("t", 0, 15, 960, 100), *SPREADS],
    24: [("t", 0, 15, 960, 100), *SPREADS],
    25: THREE_TALL,
    27: [("t", 25, 105, 660, 600), ("i", 30, 625, 655, 1055), ("i", 690, 50, 1420, 1025), ("i", 1440, 25, 1895, 1055)],
    28: [("i", 35, 175, 1326, 905), ("i", 1384, 15, 1896, 1080)],
    29: [("t", 25, 105, 660, 600), ("i", 30, 625, 655, 1050), ("i", 660, 180, 1435, 900), ("i", 1440, 25, 1895, 1055)],
    30: [("i", 0, 0, 645, 1080), ("i", 655, 36, 1265, 1044), ("i", 1275, 29, 1900, 1080)],
    31: [("t", 25, 155, 660, 640), ("i", 30, 650, 655, 1055), ("i", 660, 25, 1445, 1055), ("i", 1445, 25, 1895, 1055)],
    32: [("i", 25, 25, 1054, 1055), ("i", 1054, 25, 1895, 1055)],
    34: [("t", 25, 165, 660, 475), ("i", 30, 485, 655, 660), ("t", 25, 695, 660, 1060), ("i", 700, 25, 1895, 1060)],
    35: THREE_TALL_HEAD,
    36: [("t", 25, 165, 660, 615), ("i", 30, 630, 655, 775), ("t", 25, 785, 660, 1060), ("i", 690, 25, 1895, 1060)],
    37: THREE_TALL_HEAD,
    38: [("t", 25, 165, 660, 530), ("i", 30, 545, 655, 715), ("t", 25, 750, 660, 1060), ("i", 690, 25, 1895, 1060)],
    39: [HEAD, ("i", 35, 120, 955, 1044), ("i", 965, 120, 1885, 1044)],
    40: [("t", 25, 165, 660, 275), ("i", 30, 280, 655, 545), ("t", 25, 550, 660, 1060), ("i", 690, 40, 1895, 1060)],
    41: [("i", 0, 0, 1920, 1080)],
}

# ---- dal vecchio tools/build_seo.py ----
SEO = {
    "homeTitle": "Nicolò Calamai — Product e Graphic Designer | Portfolio",
    "homeDescription": "Portfolio di Nicolò Calamai, product e graphic designer di Bisuschio (Varese), laureato in Design alla LABA di Brescia. "
                       "Prototipi in scala reale, arredo, mobilità, fanzine, t-shirt e poster automotive.",
    "headline": "Nicolò Calamai — Product e Graphic Designer",
    "tagline": "Product e graphic designer · Bisuschio (Varese)",
    "aboutTitle": "About — Nicolò Calamai, designer a Varese",
    "aboutDescription": "Nicolò Calamai, designer di Bisuschio (Varese). {bio} Laurea in Design alla LABA di Brescia.",
    "person": {
        "id": "nicolo",
        "givenName": "Nicolò",
        "familyName": "Calamai",
        "jobTitle": "Product Designer e Graphic Designer",
        "address": {"addressLocality": "Bisuschio", "addressRegion": "VA", "addressCountry": "IT"},
        "homeLocation": "Bisuschio, Varese, Lombardia, Italia",
        "alumniOf": [
            {"@type": "CollegeOrUniversity", "name": "LABA – Libera Accademia di Belle Arti di Brescia"},
            {"@type": "HighSchool", "name": "Liceo Artistico A. Frattini, Varese"},
        ],
        "credential": "Laurea triennale in Design",
        "knowsAbout": ["Product design", "Graphic design", "Industrial design", "Prototipazione", "Modellazione 3D", "Stampa 3D"],
    },
}


def load_old():
    script = """
      const vm = require("vm"), fs = require("fs");
      const ctx = { window: {} };
      vm.runInNewContext(fs.readFileSync("projects.js", "utf8"), ctx);
      process.stdout.write(JSON.stringify(ctx.window));
    """
    out = subprocess.run(["node", "-e", script], cwd=OLD, capture_output=True, check=True)
    return json.loads(out.stdout.decode("utf-8"))


def copy(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def main():
    old = load_old()
    if CONTENT.exists():
        shutil.rmtree(CONTENT)
    doc = pymupdf.open(PDF)
    order = []

    for num, p in enumerate(old["PROJECTS"], 1):
        pid = p["id"]
        order.append(pid)
        pdir = CONTENT / "progetti" / pid
        # pagine del PDF di questo progetto (e dei suoi elementi), nell'ordine, numerate 01, 02, … dentro il progetto
        pdf_pages = list(p.get("pages", [])) + [n for it in p.get("items", []) for n in it["pages"]]
        tid = {n: f"{i:02d}" for i, n in enumerate(pdf_pages, 1)}
        links = [*p.get("links", []), *[l for it in p.get("items", []) for l in it.get("links", [])]]
        for n in pdf_pages:
            page_links = [{k: v for k, v in l.items() if k != "page"} for l in links if l["page"] == n]
            import_page(doc, n, pdir / "tavole" / tid[n], layout=PHONE_LAYOUT.get(n, [("i", 0, 0, 1920, 1080)]),
                        strip_title=n in TITLE_PAGES, links=page_links)
            print(f"  {pid}: pagina {n} → tavola {tid[n]}")

        proj = {"category": p["category"]}
        for key in ("theme", "accent"):
            if key in p:
                proj[key] = p[key]
        proj["title"] = p["title"]
        if p.get("hero"):
            copy(OLD / p["hero"], pdir / "hero.webp")
            proj["hero"] = "hero.webp"
        copy(OLD / p["thumb"], pdir / "copertina.webp")
        proj["cover"] = "copertina.webp"
        proj["description"] = p["description"]
        proj["info"] = p["info"]
        proj["software"] = p["software"]
        proj["pages"] = [tid[n] for n in p.get("pages", [])]
        if p.get("nda"):
            proj["nda"] = p["nda"]
        if p.get("zone"):
            z = p["zone"]
            proj["zone"] = {"label": z["label"], "desktop": z["points"], "phone": z["phone"]}
        if p.get("items"):
            proj["items"] = []
            for it in p["items"]:
                item = {"id": it["id"]}
                if it.get("kicker"):
                    item["kicker"] = it["kicker"]
                item["title"] = it["title"]
                if it.get("heading"):
                    item["heading"] = it["heading"]
                item["pages"] = [tid[n] for n in it["pages"]]
                if it.get("zone"):
                    item["zone"] = {"desktop": it["zone"]["points"], "phone": it["zone"]["phone"]}
                proj["items"].append(item)
        write_json(pdir / "progetto.json", proj)

    a = old["ABOUT"]
    adir = CONTENT / "about"
    copy(OLD / a["photo"].split("?")[0], adir / "foto.webp")
    skills = []
    for i, s in enumerate(a["softSkills"], 1):
        copy(OLD / "assets" / "icons" / f"skill-{i}.webp", adir / f"skill-{i}.webp")
        skills.append({"text": s, "icon": f"skill-{i}.webp"})
    site = {
        "name": "Nicolò Calamai",
        "domain": "https://nicolocalamai.com",
        "seo": SEO,
        "projects": order,
        "about": {
            "photo": "foto.webp",
            "email": a["email"],
            "contacts": a["contacts"],
            "bio": a["bio"],
            "education": a["education"],
            "software": a["software"],
            "softSkills": skills,
        },
    }
    write_json(CONTENT / "sito.json", site)
    print(f"contenuti scritti in {CONTENT}")


if __name__ == "__main__":
    main()
