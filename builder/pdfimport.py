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
LIVE_FONTS = ("FuturaPT", "Jost")  # Jost: il font del sito, usato nelle tavole create dallo studio
WEIGHTS = {"Book": 400, "Regular": 400, "Medium": 500, "Demi": 600, "SemiBold": 600, "Bold": 700}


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
    area = pymupdf.Rect(rect) + (-3, -3, 3, 3)  # tolleranza: i blocchi possono sporgere di qualche decimo di punto
    blocks = [b for b in page.get_text("dict")["blocks"] if b["type"] == 0 and pymupdf.Rect(b["bbox"]) in area]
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
                html += f"<strong>{t}</strong>" if any(w in s["font"] for w in ("Demi", "Medium", "Bold")) and t.strip() else t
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
    """Propone la colonna per telefono di una pagina: blocchi di testo e ritagli, nell'ordine di lettura.

    - Testo: solo i paragrafi veri (almeno qualche parola) e i titoli, nei font "vivi" (diventano testo del sito);
      etichette brevi, numeri, celle di tabella e didascalie restano dentro i ritagli, come testo vero sovrapposto.
    - Ritagli: immagini, disegni vettoriali (tabelle, schemi) ed etichette vicine vengono uniti in gruppi visivi,
      così una griglia di foto o un disegno tecnico restano interi e leggibili.
    - Ordine: per fasce orizzontali (un elemento largo quasi quanto la pagina fa da fascia a sé), dentro ogni fascia
      per colonne da sinistra a destra, dentro ogni colonna dall'alto in basso.
    Va sempre ricontrollata nello studio, ma per le impaginazioni comuni è già quella giusta.
    """
    W, H = page.rect.width, page.rect.height
    area = W * H
    photos: list[pymupdf.Rect] = []  # immagini raster: restano separate se non si toccano
    marks: list[pymupdf.Rect] = []  # disegni vettoriali ed etichette brevi: si uniscono se vicini
    prose: list[pymupdf.Rect] = []
    for i in page.get_image_info():
        r = pymupdf.Rect(i["bbox"]) & page.rect
        if r.width > 8 and r.height > 8:
            photos.append(r)
    for d in page.get_drawings():
        r = pymupdf.Rect(d["rect"]) & page.rect
        if r.is_empty or r.get_area() > area * 0.9 or d.get("fill") and r.get_area() > area * 0.35:
            continue  # sfondo della pagina o pannelli colorati grandi
        if min(r.width, r.height) < 3 and (r.width > W * 0.2 or r.height > H * 0.25):
            continue  # linee di separazione lunghe: unirebbero gruppi diversi
        marks.append(r + (-1, -1, 1, 1))
    for b in page.get_text("dict")["blocks"]:
        if b["type"] != 0:
            continue
        spans = [s for line in b["lines"] for s in line["spans"] if s["text"].strip()]
        if not spans:
            continue
        live = all(s["font"].startswith(LIVE_FONTS) for s in spans)
        words = len(" ".join(s["text"] for s in spans).split())
        size = max(s["size"] for s in spans)
        horizontal = all(abs(line["dir"][1]) < 0.01 for line in b["lines"])
        heading = size >= 40 or size >= 30 and b["bbox"][3] < 170  # titoli: molto grandi o in cima alla pagina
        if live and horizontal and (words >= 7 and len(b["lines"]) >= 2 or heading):
            prose.append(pymupdf.Rect(b["bbox"]))
        else:
            # etichette: scritta per scritta (i blocchi di testo dei PDF a volte attraversano mezza pagina)
            marks += [pymupdf.Rect(s["bbox"]) for s in spans]

    if any(r.get_area() > area * 0.85 for r in photos):
        return [("i", 0, 0, round(W), round(H))]  # un'unica illustrazione a tutta pagina
    items = [("p", r) for r in photos] + [("m", r) for r in marks] + [("t", r) for r in prose]
    leaves = merge_small(xy_cut(items, area), area)
    pad = 4
    out = []
    for kind, r in leaves:
        out.append((kind, *[round(v) for v in (max(0, r.x0 - pad), max(0, r.y0 - pad), min(W, r.x1 + pad), min(H, r.y1 + pad))]))
    return out


GAP = 14  # spazio bianco minimo (punti) per separare due blocchi
PHOTO_GAP = 5  # tra foto affiancate basta un filo di spazio


def bbox(items) -> pymupdf.Rect:
    r = pymupdf.Rect(items[0][1])
    for _, x in items[1:]:
        r |= x
    return r


def best_cut(items, axis: int, min_gap: float):
    """Lo spazio vuoto più ampio lungo un asse (0 = colonne, 1 = fasce): (ampiezza, coordinata) oppure None."""
    spans = sorted((r.x0, r.x1) if axis == 0 else (r.y0, r.y1) for _, r in items)
    best, end = None, spans[0][1]
    for a, b in spans[1:]:
        if a - end >= min_gap and (best is None or a - end > best[0]):
            best = (a - end, (a + end) / 2)
        end = max(end, b)
    return best


def xy_cut(items: list[tuple], page_area: float) -> list[tuple]:
    """Taglio XY ricorsivo: divide lungo lo spazio bianco più ampio (fasce o colonne) finché i pezzi sono omogenei.
    Restituisce [("t" | "i", riquadro)] nell'ordine di lettura (dall'alto, poi da sinistra)."""
    kinds = {k for k, _ in items}
    box = bbox(items)
    if kinds == {"t"}:
        return [("t", box)]
    # zona piccola senza paragrafi (griglia di icone, schema con didascalie): resta un ritaglio solo
    if "t" not in kinds and box.get_area() < page_area * 0.06:
        return [("i", box)]
    min_gap = PHOTO_GAP if kinds == {"p"} else GAP
    cuts = [(c, axis) for axis in (1, 0) if (c := best_cut(items, axis, min_gap))]
    if kinds == {"p"}:
        # foto: si separano solo se ogni pezzo resta abbastanza grande da valere un ritaglio
        cuts = [(c, axis) for c, axis in cuts
                if all(bbox(part).get_area() > page_area * 0.05 for part in split(items, axis, c[1]) if part)]
    if not cuts:
        return [("i" if kinds != {"t"} else "t", box)]
    (gap, at), axis = max(cuts, key=lambda c: (c[0][0], c[1]))  # a parità, prima le fasce
    out = []
    for part in split(items, axis, at):
        if part:
            out += xy_cut(part, page_area)
    return out


def merge_small(leaves: list[tuple], page_area: float) -> list[tuple]:
    """Ritagli piccoli consecutivi e vicini (etichette attorno a un disegno, icone) uniti tra loro o al ritaglio accanto:
    su telefono ogni ritaglio occupa tutta la larghezza e tanti pezzetti diventerebbero enormi e slegati."""
    out: list[tuple] = []
    for kind, r in leaves:
        if out and kind == "i" and out[-1][0] == "i":
            prev = out[-1][1]
            near = max(0, r.x0 - prev.x1, prev.x0 - r.x1) < 70 and max(0, r.y0 - prev.y1, prev.y0 - r.y1) < 70
            small = min(r.get_area(), prev.get_area()) < page_area * 0.03
            if near and small and (prev | r).get_area() < page_area * 0.5:
                out[-1] = ("i", prev | r)
                continue
        out.append((kind, pymupdf.Rect(r)))
    return out


def split(items, axis: int, at: float):
    first = [it for it in items if ((it[1].x0 + it[1].x1) / 2 if axis == 0 else (it[1].y0 + it[1].y1) / 2) < at]
    second = [it for it in items if it not in first]
    return first, second


def merge_rects(rects: list[pymupdf.Rect], gap: float, horizontal_gap: float | None = None) -> list[pymupdf.Rect]:
    """Unisce i riquadri che distano meno di `gap` (in orizzontale `horizontal_gap`, se dato)."""
    rects = [pymupdf.Rect(r) for r in rects]
    hg = gap if horizontal_gap is None else horizontal_gap
    merged = True
    while merged:
        merged = False
        for i in range(len(rects)):
            for j in range(i + 1, len(rects)):
                a, b = rects[i], rects[j]
                grown = pymupdf.Rect(a.x0 - hg, a.y0 - gap, a.x1 + hg, a.y1 + gap)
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
                phone.append({"html": texts[i], "rect": [round(v) for v in rect]})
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
