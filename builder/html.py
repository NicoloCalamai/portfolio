"""Pagine HTML del sito: la home e, per Google, una pagina vera per ogni progetto, elemento di collezione e per l'About.

Sono tutte copie di web/index.html con titolo, descrizione, anteprima social, dati strutturati e il testo della scheda
già scritto nell'HTML: il visitatore vede il sito di sempre con la scheda aperta, Google trova una pagina con il suo
contenuto. Qui si generano anche 404.html, sitemap.xml e robots.txt.
"""
from __future__ import annotations

import json
import re
from html import escape

OG_SIZE = (1200, 630)
CATEGORY = {"product": "Product design", "graphic": "Graphic design"}


# ---------- testo ----------
def inline(s):
    s = escape(s, quote=False)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    return re.sub(r"\[\[(.+?)\]\]", r"\1", s)


def plain(s):
    return re.sub(r"\*\*|\[\[|\]\]", "", s).replace("\n- ", " ").lstrip("- ")


def blocks(paragraphs):
    out = []
    for block in paragraphs:
        lines = block.split("\n")
        if all(l.startswith("- ") for l in lines):
            out.append("<ul>" + "".join(f"<li>{inline(l[2:])}</li>" for l in lines) + "</ul>")
        else:
            out.append(f"<p>{inline(block)}</p>")
    return "".join(out)


def clip(text, n=158):
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= n:
        return text
    return text[: n - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def info_line(entry):
    return f"<strong>{escape(entry[0])}:</strong> {inline(entry[1])}" if isinstance(entry, list) else inline(entry)


def project_name(p):
    return " ".join(p["title"])


def project_path(p, item=None):
    return f"/progetti/{p['id']}/" + (f"{item['id']}/" if item else "")


class Pages:
    def __init__(self, site: dict, data: dict, template: str):
        self.site = site
        self.data = data
        self.template = template
        self.base = site["domain"].rstrip("/")
        self.name = site["name"]
        self.seo = site["seo"]
        self.me_id = f"{self.base}/#{self.seo.get('person', {}).get('id', 'me')}"

    def url(self, rel):
        return f"{self.base}/{rel}"

    # ---------- dati strutturati ----------
    def person(self):
        about, me = self.data["about"], self.seo.get("person", {})
        instagram = [c["value"] for c in about["contacts"] if c["type"] == "instagram" and c.get("value")]
        out = {"@type": "Person", "@id": self.me_id, "name": self.name}
        for key in ("givenName", "familyName"):
            if me.get(key):
                out[key] = me[key]
        out["url"] = f"{self.base}/"
        out["image"] = self.url(about["photo"])
        if me.get("jobTitle"):
            out["jobTitle"] = me["jobTitle"]
        out["email"] = f"mailto:{about['email']}"
        if me.get("address"):
            out["address"] = {"@type": "PostalAddress", **me["address"]}
        if me.get("homeLocation"):
            out["homeLocation"] = {"@type": "Place", "name": me["homeLocation"]}
        if me.get("alumniOf"):
            out["alumniOf"] = me["alumniOf"]
        if me.get("credential"):
            out["hasCredential"] = {"@type": "EducationalOccupationalCredential", "name": me["credential"], "credentialCategory": "degree"}
        out["knowsAbout"] = [*me.get("knowsAbout", []), *about["software"]]
        out["sameAs"] = [f"https://www.instagram.com/{v.lstrip('@')}/" for v in instagram]
        return out

    def website(self):
        return {"@type": "WebSite", "@id": f"{self.base}/#website", "url": f"{self.base}/", "name": f"{self.name} — Portfolio",
                "inLanguage": "it-IT", "author": {"@id": self.me_id}}

    def breadcrumbs(self, trail):
        return {"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": name, "item": f"{self.base}{path}"} for i, (name, path) in enumerate(trail)]}

    # ---------- <head> ----------
    def head(self, title, desc, path, image, graph, og_type="website", noindex=False):
        url = f"{self.base}{path}"
        ld = json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
        lines = [f"<title>{escape(title)}</title>", f'<meta name="description" content="{escape(desc)}">']
        if noindex:
            lines.append('<meta name="robots" content="noindex">')
        else:
            lines += [
                f'<link rel="canonical" href="{url}">',
                f'<meta name="author" content="{escape(self.name)}">',
                f'<meta property="og:type" content="{og_type}">',
                f'<meta property="og:site_name" content="{escape(self.name)} — Portfolio">',
                '<meta property="og:locale" content="it_IT">',
                f'<meta property="og:url" content="{url}">',
                f'<meta property="og:title" content="{escape(title)}">',
                f'<meta property="og:description" content="{escape(desc)}">',
                f'<meta property="og:image" content="{image}">',
                f'<meta property="og:image:width" content="{OG_SIZE[0]}">',
                f'<meta property="og:image:height" content="{OG_SIZE[1]}">',
                '<meta name="twitter:card" content="summary_large_image">',
                f'<script type="application/ld+json">{ld}</script>',
            ]
        return "<!--seo-->\n  " + "\n  ".join(lines) + "\n  <!--/seo-->"

    # ---------- contenuto già scritto nell'HTML (lo stesso che app.js mostra nella scheda) ----------
    def tavole(self, pages, alt):
        out = []
        for i, pg in enumerate(pages, 1):
            text = "".join(b["html"] for b in pg["phone"] if "html" in b)
            # scritte della tavola che non sono già nei blocchi di testo qui sopra
            labels = [pg["text"][j][6] for b in pg["phone"] for j in b.get("text", [])]
            if labels:
                text += f"<p>{escape(' · '.join(labels))}</p>"
            src = pg["src"]["1100"]
            out.append(f'<section>{text}<img src="{src}" width="{pg["w1100"]}" height="{pg["h1100"]}" loading="lazy" alt="{escape(alt)} — tavola {i}"></section>')
        return "".join(out)

    def render_project(self, p):
        projects = self.data["projects"]
        name = project_name(p)
        siblings = [q for q in projects if q["category"] == p["category"]]
        i = siblings.index(p)
        others = [siblings[(i - 1) % len(siblings)], siblings[(i + 1) % len(siblings)]]
        parts = [
            f'<article><header><h1>{escape(name)}</h1><p>{CATEGORY[p["category"]]} · {escape(self.name)}</p></header>',
            blocks(p["description"]),
            "<h2>Informazioni aggiuntive</h2><ul>" + "".join(f"<li>{info_line(e)}</li>" for e in p["info"]) + "</ul>",
            "<h2>Software utilizzati</h2><ul>" + "".join(f"<li>{escape(s)}</li>" for s in p["software"]) + "</ul>",
        ]
        if p.get("hero"):
            parts.append(f'<img src="{p["hero"]}" loading="lazy" alt="{escape(name)} — {escape(self.name)}">')
        if p.get("pages"):
            parts.append(self.tavole(p["pages"], name))
        if p.get("items"):
            parts.append("<h2>Elementi della collezione</h2><ul>" + "".join(
                f'<li><a href="{project_path(p, it)}">{escape(it["title"])}</a></li>' for it in p["items"]) + "</ul>")
        if p.get("nda"):
            parts.append(f'<h2>{escape(p["nda"]["title"])}</h2>' + blocks(p["nda"]["text"]))
        parts.append('<nav aria-label="Altri progetti"><ul>' + "".join(
            f'<li><a href="{project_path(q)}">{escape(project_name(q))}</a></li>' for q in others) + "</ul></nav></article>")
        return "".join(parts)

    def render_item(self, p, item):
        name = project_name(p)
        kicker = f"{escape(item['kicker'])} · " if item.get("kicker") else ""
        others = "".join(f'<li><a href="{project_path(p, it)}">{escape(it["title"])}</a></li>' for it in p["items"] if it is not item)
        return (
            f'<article><header><h1>{escape(item["title"])}</h1><p>{kicker}<a href="{project_path(p)}">{escape(name)}</a> · {escape(self.name)}</p></header>'
            f"{blocks(p['description'])}{self.tavole(item['pages'], item['title'])}"
            f'<nav aria-label="Altri elementi della collezione"><ul>{others}</ul></nav></article>'
        )

    def render_about(self):
        a = self.data["about"]
        contacts = "".join(f"<li>{escape(c['label'])}: {escape(c['value'])}</li>" for c in a["contacts"] if c.get("value"))
        return (
            f'<article><header><h1>About — {escape(self.name)}</h1><p>{escape(self.seo.get("tagline", ""))}</p></header>'
            f'<img src="{a["photo"]}" loading="lazy" alt="{escape(self.name)}">{blocks(a["bio"])}'
            "<h2>Formazione</h2><ul>" + "".join(f"<li>{inline(e)}</li>" for e in a["education"]) + "</ul>"
            "<h2>Software skills</h2><ul>" + "".join(f"<li>{escape(s)}</li>" for s in a["software"]) + "</ul>"
            "<h2>Soft skills</h2><ul>" + "".join(f"<li>{escape(s['text'])}</li>" for s in a["softSkills"]) + "</ul>"
            f"<h2>Contatti</h2><ul>{contacts}</ul></article>"
        )

    def home_intro(self):
        names = ", ".join(project_name(p) for p in self.data["projects"])
        return (
            f'<!--intro--><div class="sr-only"><h1>{escape(self.seo.get("headline", self.name))}</h1>'
            f"<p>{escape(self.seo['homeDescription'])} Progetti: {escape(names)}.</p></div><!--/intro-->"
        )

    def fill(self, seo, intro="", prerender="", base=False):
        html = re.sub(r"<!--seo-->.*?<!--/seo-->", lambda _: seo, self.template, flags=re.S)
        html = re.sub(r"<!--intro-->.*?<!--/intro-->", lambda _: intro or "<!--intro--><!--/intro-->", html, flags=re.S)
        html = re.sub(r"<!--prerender-->.*?<!--/prerender-->", lambda _: f"<!--prerender-->{prerender}<!--/prerender-->", html, flags=re.S)
        if base:  # le pagine in sottocartelle caricano assets, css e js dalla radice del sito
            html = html.replace('<meta charset="utf-8">', '<meta charset="utf-8">\n  <base href="/">', 1)
        return html

    # ---------- tutte le pagine ----------
    def all(self, og):
        """`og(src, name, mode)` crea l'immagine di anteprima e ne restituisce l'indirizzo assoluto.
        Restituisce [(percorso, html, [immagini per la sitemap])] e l'html della 404."""
        d, seo = self.data, self.seo
        me = self.person()
        pages = []

        home_title, home_desc = seo["homeTitle"], seo["homeDescription"]
        home_img = og(d["roomImages"]["desktopSmall"], "home", "cover")
        pages.append(("/", self.fill(self.head(home_title, home_desc, "/", home_img, [
            me, self.website(),
            {"@type": "ProfilePage", "@id": f"{self.base}/#page", "url": f"{self.base}/", "name": home_title,
             "mainEntity": {"@id": me["@id"]}, "isPartOf": {"@id": f"{self.base}/#website"}}]), self.home_intro()),
            [self.url(d["roomImages"]["desktop"])]))

        a = d["about"]
        about_desc = clip(seo["aboutDescription"].replace("{bio}", plain(a["bio"][0]))) if seo.get("aboutDescription") else clip(plain(a["bio"][0]))
        about_img = og(a["photo"], "about", "contain")
        pages.append(("/about/", self.fill(self.head(seo.get("aboutTitle", f"About — {self.name}"), about_desc, "/about/", about_img, [
            me, self.website(), self.breadcrumbs([(self.name, "/"), ("About", "/about/")])], "profile"),
            prerender=self.render_about(), base=True), [self.url(a["photo"])]))

        for p in d["projects"]:
            name = project_name(p)
            path = project_path(p)
            cat = CATEGORY[p["category"]]
            desc = clip(f"{name}, progetto di {cat.lower()} di {self.name}. " + " ".join(plain(b) for b in p["description"]))
            first = p.get("pages") or (p.get("items") or [{}])[0].get("pages") or []
            if p.get("hero"):
                img = og(p["hero"], p["id"], "contain")
            elif first:
                img = og(first[-1]["src"]["1920"], p["id"], "cover")
            else:
                img = og(p["thumb"], p["id"], "contain")
            images = ([self.url(p["hero"])] if p.get("hero") else []) + [self.url(pg["src"]["1920"]) for pg in p.get("pages", [])]
            work = {"@type": "CreativeWork", "@id": f"{self.base}{path}#work", "name": name, "description": desc, "url": f"{self.base}{path}",
                    "image": img, "genre": cat, "inLanguage": "it-IT", "creator": {"@id": me["@id"]}, "isPartOf": {"@id": f"{self.base}/#website"}}
            crumbs = self.breadcrumbs([(self.name, "/"), (name, path)])
            pages.append((path, self.fill(self.head(f"{name} — {cat} | {self.name}", desc, path, img, [me, self.website(), work, crumbs], "article"),
                                          prerender=self.render_project(p), base=True), images))

            for item in p.get("items", []):
                ipath = project_path(p, item)
                kind = item.get("kicker") or name
                idesc = clip(f"{item['title']} — {kind} di {self.name}, dalla collezione {name}. " + plain(p["description"][0]))
                iimg = og(item["pages"][-1]["src"]["1920"], f"{p['id']}-{item['id']}", "cover")
                iwork = {**work, "@id": f"{self.base}{ipath}#work", "name": item["title"], "description": idesc, "url": f"{self.base}{ipath}",
                         "image": iimg, "isPartOf": {"@id": f"{self.base}{path}#work"}}
                icrumbs = self.breadcrumbs([(self.name, "/"), (name, path), (item["title"], ipath)])
                pages.append((ipath, self.fill(self.head(f"{item['title']} — {name} | {self.name}", idesc, ipath, iimg, [me, self.website(), iwork, icrumbs], "article"),
                                               prerender=self.render_item(p, item), base=True), [self.url(pg["src"]["1920"]) for pg in item["pages"]]))

        not_found = self.fill(self.head(f"Pagina non trovata — {self.name}", home_desc, "/", home_img, [], noindex=True), base=True)
        return pages, not_found


def sitemap(base, entries):
    """`entries`: [(percorso, lastmod, [immagini])]"""
    urls = []
    for path, lastmod, images in entries:
        imgs = "".join(f"<image:image><image:loc>{escape(src)}</image:loc></image:image>" for src in images)
        urls.append(f"  <url><loc>{base}{path}</loc><lastmod>{lastmod}</lastmod>{imgs}</url>")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
            'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">\n' + "\n".join(urls) + "\n</urlset>\n")
