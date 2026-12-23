"""Tavole create dallo studio senza PDF: si sceglie un modello, si caricano le immagini e si scrivono i testi.

Il modello viene composto come pagina PDF (1920 × 1080 punti) con le immagini e i testi in Jost, il font del sito;
poi la pagina passa dallo stesso importatore dei PDF veri (builder.pdfimport). Il risultato è identico a una tavola
importata: testo vero sopra l'immagine, versione per telefono già pronta (i riquadri del modello sono noti).
"""
from __future__ import annotations

import io
import re
from html import escape
from pathlib import Path

import pymupdf
from PIL import Image, ImageOps

from builder.pdfimport import import_page

FONTS = Path(__file__).parent / "fonts"
W, H = 1920, 1080
M = 36  # margine
TOP = 118  # sotto il titolo
TITLE = {"pos": (36, 68.5), "size": 42.64}  # come i titoli di sezione delle tavole del PDF ("CONTESTO", "RENDER"…)
HEAD_RECT = (0, 15, 960, 100)


def grid(cols: int, rows: int, top: int = TOP, gap: int = 12):
    cw = (W - 2 * M - gap * (cols - 1)) / cols
    rh = (H - M - top - gap * (rows - 1)) / rows
    return [(round(M + c * (cw + gap)), round(top + r * (rh + gap)), round(M + c * (cw + gap) + cw), round(top + r * (rh + gap) + rh))
            for r in range(rows) for c in range(cols)]


# nome: (descrizione, riquadri delle immagini, ha il titolo, riquadro del testo o None)
TEMPLATES = {
    "intera": ("Un'immagine a tutta pagina", [(0, 0, W, H)], False, None),
    "titolo-una": ("Titolo e un'immagine grande", grid(1, 1), True, None),
    "titolo-due": ("Titolo e due immagini affiancate", grid(2, 1), True, None),
    "tre-verticali": ("Tre immagini verticali", grid(3, 1, top=M), False, None),
    "titolo-tre": ("Titolo e tre immagini verticali", grid(3, 1), True, None),
    "testo-immagine": ("Titolo e testo a sinistra, immagine a destra", [(690, M, W - M, H - M)], True, (M, TOP, 660, H - M)),
    "griglia-sei": ("Titolo e sei immagini (3 × 2)", grid(3, 2), True, None),
}


def catalog() -> list[dict]:
    return [{"id": k, "label": v[0], "images": len(v[1]), "title": v[2], "text": v[3] is not None,
             "rects": v[1], "textRect": v[3]} for k, v in TEMPLATES.items()]


def markdown_html(text: str) -> str:
    """Testo come nei campi dei progetti: righe vuote = paragrafi, **grassetto**, righe "- " = elenco."""
    out = []
    for block in re.split(r"\n\s*\n", text.strip()):
        for line in block.split("\n") if all(l.strip().startswith("- ") for l in block.split("\n")) else [block]:
            html = escape(line.strip()).replace("\n", " ")
            html = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", html)
            out.append(f'<p class="{"li" if line.strip().startswith("- ") else ""}">{html}</p>')
    return "".join(out)


CSS = """
@font-face { font-family: Jost; src: url(Jost-Regular.ttf); font-weight: 400; }
@font-face { font-family: Jost; src: url(Jost-SemiBold.ttf); font-weight: 600; }
body { font-family: Jost; font-size: 22px; line-height: 1.4; color: #111; text-align: justify; }
p { margin: 0 0 16px 0; }
p.li { margin: 0 0 4px 0; text-align: left; }
strong { font-weight: 600; }
"""


def fit(im: Image.Image, rect) -> bytes:
    """L'immagine ritagliata al centro per riempire il riquadro (2 px per punto: nitida anche su schermi densi)."""
    x0, y0, x1, y1 = rect
    w, h = round((x1 - x0) * 2), round((y1 - y0) * 2)
    im = ImageOps.exif_transpose(im).convert("RGB")
    k = max(w / im.width, h / im.height)
    if k > 1:  # immagine più piccola del riquadro: non la ingrandisce inutilmente
        w, h = round(w / k), round(h / k)
    im = ImageOps.fit(im, (w, h), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=92)
    return buf.getvalue()


def compose(out_dir: Path, template: str, images: list[Image.Image], title: str = "", text: str = "") -> dict:
    if template not in TEMPLATES:
        raise ValueError("Modello sconosciuto")
    label, rects, has_title, text_rect = TEMPLATES[template]
    if len(images) != len(rects):
        raise ValueError(f"Il modello «{label}» vuole {len(rects)} immagini, ne sono arrivate {len(images)}")

    doc = pymupdf.open()
    page = doc.new_page(width=W, height=H)
    page.draw_rect(page.rect, color=None, fill=(1, 1, 1))
    for im, r in zip(images, rects):
        page.insert_image(pymupdf.Rect(r), stream=fit(im, r), keep_proportion=False)
    layout = []
    if has_title and title.strip():
        page.insert_font(fontname="JostM", fontfile=str(FONTS / "Jost-Medium.ttf"))
        page.insert_text(TITLE["pos"], title.strip().upper(), fontsize=TITLE["size"], fontname="JostM", color=(0, 0, 0))
        layout.append(("t", *HEAD_RECT))
    if text_rect and text.strip():
        spare, _ = page.insert_htmlbox(pymupdf.Rect(text_rect), markdown_html(text), css=CSS, archive=pymupdf.Archive(str(FONTS)))
        if spare < 0:
            raise ValueError("Il testo è troppo lungo per stare nella tavola: accorcialo")
    # ordine di lettura per telefono: testo prima delle immagini accanto
    if text_rect and text.strip():
        layout.append(("t", *text_rect))
    layout += [("i", *r) for r in rects]

    tmp = pymupdf.open("pdf", doc.tobytes())
    return import_page(tmp, 1, out_dir, layout=layout)
