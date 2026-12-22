"""Da pagina di PDF a tavola del sito (formato in content/progetti/<id>/tavole/<tid>/).

Una tavola è:
- `tavola.pdf`: la pagina da sola, senza le scritte che sul sito diventano testo vero (vettoriale: il sito la
  renderizza alla dimensione che serve, come un'immagine);
- `tavola.json`: le scritte (`text`), la versione per telefono (`phone`: colonna di blocchi di testo e ritagli)
  e i link trasparenti (`links`, es. sopra i QR code).

Le coordinate sono in punti del PDF (pagina 1920 × 1080).
"""
from __future__ import annotations

import math
import re
from html import escape as html_escape
from pathlib import Path

import pymupdf

from .jsonio import write_json

# Le scritte in questi font diventano testo vero sopra l'immagine; le altre (es. le quote in Arial dei disegni
# tecnici) restano parte dell'immagine.
LIVE_FONTS = ("FuturaPT",)
WEIGHTS = {"Book": 400, "Medium": 500, "Demi": 600, "Bold": 700}


def remove_titles(page: pymupdf.Page) -> None:
    """Toglie il titolo in alto a sinistra (es. "Vectorial Artwork" / "Fiat 131 Abarth"): sul sito è già nell'intestazione."""
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                x0, y0, x1, y1 = span["bbox"]
                if span["size"] >= 31 and y1 <= 160 and x0 < 700:
                    page.add_redact_annot(pymupdf.Rect(span["bbox"]), fill=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)


def text_html(page: pymupdf.Page, rect) -> str:
    """Testo dei blocchi dentro `rect` come HTML: titoli di sezione (corpo >= 40) in <h3>, sottotitoli (>= 30) in <h4>,
    righe "- " in elenchi, Demi/Medium in grassetto. Uno stacco verticale tra le righe inizia un nuovo paragrafo."""
    out = []
    blocks = [b for b in page.get_text("dict")["blocks"] if b["type"] == 0 and pymupdf.Rect(b["bbox"]) in pymupdf.Rect(rect)]
    for block in sorted(blocks, key=lambda b: (round(b["bbox"][1]), b["bbox"][0])):
        items = []  # [tipo, html]: "p" paragrafo, "li" voce di elenco, "h3"/"h4" titoli
        prev_bottom = None
        for line in block["lines"]:
            spans = [s for s in line["spans"] if s["text"].strip()]
            if not spans:
                continue
            size = max(s["size"] for s in spans)
            gap = prev_bottom is not None and line["bbox"][1] - prev_bottom > size * 0.6
            prev_bottom = line["bbox"][3]
            html = ""
            for s in line["spans"]:
                t = html_escape(s["text"])
                html += f"<strong>{t}</strong>" if ("Demi" in s["font"] or "Medium" in s["font"]) and t.strip() else t
            html = re.sub(r"\s+", " ", html.replace("</strong><strong>", "")).strip()
            plain = re.sub(r"<[^>]+>", "", html)
            kind = "h3" if size >= 40 else "h4" if size >= 30 else "li" if plain.startswith("-") else "p"
            if kind == "li":
                html = re.sub(r"^(<strong>)?-\s*", r"\1", html)
            if items and not gap and (kind != "li" and items[-1][0] == kind or kind == "p" and items[-1][0] == "li"):
                items[-1][1] += " " + html
            else:
                items.append([kind, html])
        for kind, html in items:
            html = html.replace("<strong> ", " <strong>").replace(" </strong>", "</strong> ").replace("<strong></strong>", "")
            html = re.sub(r"</strong>\s+<strong>", " ", html)
            html = re.sub(r"\s+", " ", html).strip()
            out.append(f"<li>{html}</li>" if kind == "li" else f"<{kind}>{html}</{kind}>")
    # voci di elenco consecutive in un unico <ul>
    return re.sub(r"((?:<li>.*?</li>)+)", r"<ul>\1</ul>", "".join(out))


def live_spans(page: pymupdf.Page) -> list[dict]:
    """Scritte della pagina da rendere testo vero. Ognuna è [x, y, lunghezza, corpo, peso, colore, testo, angolo]:
    (x, y) è l'inizio della linea di base, la lunghezza è misurata lungo la direzione del testo (angolo in gradi,
    -90 = dal basso verso l'alto). Restituisce anche il riquadro di ogni scritta e del suo blocco."""
    spans = []
    for block in page.get_text("rawdict")["blocks"]:
        if block["type"] != 0:
            continue
        for line in block["lines"]:
            dx, dy = line["dir"]
            for span in line["spans"]:
                if not span["font"].startswith(LIVE_FONTS):
                    continue
                chars = span["chars"]
                while chars and not chars[0]["c"].strip():
                    chars = chars[1:]
                while chars and not chars[-1]["c"].strip():
                    chars = chars[:-1]
                if not chars:
                    continue
                ox, oy = chars[0]["origin"]
                x0, y0, x1, y1 = chars[-1]["bbox"]
                length = max((cx - ox) * dx + (cy - oy) * dy for cx in (x0, x1) for cy in (y0, y1))
                style = span["font"].split("-")[-1]
                color = f"#{span['color']:06x}"
                spans.append({
                    "data": [round(ox, 1), round(oy, 1), round(length, 1), round(span["size"], 2), WEIGHTS.get(style, 400),
                             "" if color == "#000000" else color, "".join(c["c"] for c in chars),
                             round(math.degrees(math.atan2(dy, dx)))],
                    "bbox": pymupdf.Rect(span["bbox"]),
                    "block": pymupdf.Rect(block["bbox"]),
                })
    return spans


# ---------- versione per telefono rilevata automaticamente ----------
def auto_layout(page: pymupdf.Page) -> list[tuple]:
    """Propone la colonna per telefono di una pagina: blocchi di testo e ritagli delle immagini nell'ordine di lettura.

    Le immagini vicine vengono unite (una griglia di foto resta un ritaglio solo, leggibile anche su telefono),
    i testi in font "vivi" diventano blocchi di testo. L'ordine è per colonne: da sinistra a destra, poi dall'alto.
    Va sempre ricontrollata nello studio, ma per le impaginazioni comuni è già quella giusta.
    """
    W, H = page.rect.width, page.rect.height
    images = [pymupdf.Rect(i["bbox"]) & page.rect for i in page.get_image_info() if i["bbox"]]
    images += [pymupdf.Rect(d["rect"]) & page.rect for d in page.get_drawings()
               if d["rect"].width * d["rect"].height > W * H * 0.01 and d["rect"].width < W * 0.98]
    images = [r for r in images if r.width > 20 and r.height > 20]
    images = merge_rects(images, gap=W * 0.012)
    # immagine che copre quasi tutta la pagina: la tavola è un'unica illustrazione
    if any(r.width * r.height > W * H * 0.8 for r in images):
        images = [page.rect]

    texts = []
    for b in page.get_text("dict")["blocks"]:
        if b["type"] != 0:
            continue
        r = pymupdf.Rect(b["bbox"])
        fonts = {s["font"] for line in b["lines"] for s in line["spans"] if s["text"].strip()}
        if not fonts or not all(f.startswith(LIVE_FONTS) for f in fonts):
            continue
        if any(img.contains(r) for img in images):
            continue  # didascalie dentro le immagini: restano sopra il ritaglio come testo vero
        texts.append(r)
    texts = merge_rects(texts, gap=40)

    blocks = [("i", r) for r in images] + [("t", r) for r in texts]
    # ordine di lettura: colonne (per sovrapposizione orizzontale), poi dall'alto in basso
    blocks.sort(key=lambda b: (b[1].x0 // (W / 3), b[1].y0))
    pad = 4
    return [(k, *[round(v) for v in (r.x0 - pad, r.y0 - pad, r.x1 + pad, r.y1 + pad)]) for k, r in blocks]


def merge_rects(rects: list[pymupdf.Rect], gap: float) -> list[pymupdf.Rect]:
    rects = [pymupdf.Rect(r) for r in rects]
    merged = True
    while merged:
        merged = False
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                a, b = rects[i], rects[j]
                grown = pymupdf.Rect(a.x0 - gap, a.y0 - gap, a.x1 + gap, a.y1 + gap)
                if grown.intersects(b):
                    rects[i] = a | b
                    del rects[j]
                    merged = True
                    break
            if merged:
                break
    return rects


# ---------- importazione ----------
def import_page(doc: pymupdf.Document, n: int, out_dir: Path, *, layout=None, strip_title=False, links=()) -> dict:
    """Converte la pagina `n` (da 1) di `doc` in una tavola dentro `out_dir`. Modifica la pagina in `doc`.

    `layout`: colonna per telefono, lista di ("t" | "i", x0, y0, x1, y1); senza, viene proposta da `auto_layout`.
    """
    page = doc[n - 1]
    if strip_title:
        remove_titles(page)
    if layout is None:
        layout = auto_layout(page)
    # Le scritte vengono lette prima di toglierle dalla pagina: sul sito sono testo vero sovrapposto all'immagine.
    spans = live_spans(page)
    texts = {i: text_html(page, r) for i, (k, *r) in enumerate(layout) if k == "t"}
    for sp in spans:
        page.add_redact_annot(sp["bbox"], fill=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)

    text_rects = [pymupdf.Rect(r) for k, *r in layout if k == "t"]
    phone = []
    for i, (kind, *rect) in enumerate(layout):
        if kind == "t":
            if texts[i]:
                phone.append({"html": texts[i]})
            continue
        clip = pymupdf.Rect(rect) & page.rect
        block = {"rect": [round(v) for v in clip]}
        # scritte che cadono in questo ritaglio e non sono già nei blocchi di testo
        inside = [j for j, sp in enumerate(spans) if clip.contains((sp["bbox"].tl + sp["bbox"].br) / 2)
                  and not any(sp["block"] in r for r in text_rects)]
        if inside:
            block["text"] = inside
        phone.append(block)

    out_dir.mkdir(parents=True, exist_ok=True)
    single = pymupdf.open()
    single.insert_pdf(doc, from_page=n - 1, to_page=n - 1)
    single.save(out_dir / "tavola.pdf", garbage=4, deflate=True, deflate_images=True, deflate_fonts=True)
    tavola = {
        "background": "tavola.pdf",
        "size": [round(page.rect.width), round(page.rect.height)],
        "text": [sp["data"] for sp in spans],
        "phone": phone,
    }
    if links:
        tavola["links"] = list(links)
    write_json(out_dir / "tavola.json", tavola)
    return tavola


def largest_image(page: pymupdf.Page) -> pymupdf.Rect | None:
    boxes = [pymupdf.Rect(i["bbox"]) & page.rect for i in page.get_image_info() if i["bbox"]]
    return max(boxes, key=lambda b: b.width * b.height) if boxes else None
