"""Operazioni su una tavola già importata, usate dallo studio quando si modifica la versione per telefono.

Le scritte (`text`) sono [x, y linea di base, lunghezza, corpo, peso, colore, testo, angolo] in punti della tavola.
I blocchi per telefono (`phone`) sono {"html", "rect"} (testo) oppure {"rect", "text": [indici]} (ritaglio).
"""
from __future__ import annotations

import math
import re
from html import escape


def span_bbox(s) -> tuple[float, float, float, float]:
    """Riquadro approssimato di una scritta (anche ruotata)."""
    x, y, length, size, *_rest = s
    angle = s[7] if len(s) > 7 else 0
    a = math.radians(angle)
    dx, dy = math.cos(a), math.sin(a)
    nx, ny = dy, -dx  # verso l'alto rispetto al testo
    pts = []
    for along in (0, length):
        for up in (-0.25 * size, 0.8 * size):
            pts.append((x + dx * along + nx * up, y + dy * along + ny * up))
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def center(b):
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def inside(pt, r) -> bool:
    return r[0] <= pt[0] <= r[2] and r[1] <= pt[1] <= r[3]


def spans_html(spans: list, rect) -> str:
    """HTML dei testi dentro `rect`, ricostruito dalle scritte: corpo >= 40 → <h3>, >= 30 → <h4>, righe "- " in elenco,
    peso >= 500 in grassetto, uno stacco più grande dell'interlinea inizia un nuovo paragrafo."""
    chosen = [s for s in spans if (s[7] if len(s) > 7 else 0) == 0 and inside(center(span_bbox(s)), rect)]
    if not chosen:
        return ""
    # segmenti: scritte sulla stessa linea di base e vicine tra loro (due colonne affiancate restano separate)
    chosen.sort(key=lambda s: (round(s[1]), s[0]))
    segments: list[list] = []
    for s in chosen:
        seg = next((g for g in segments if abs(g[-1][1] - s[1]) < 0.35 * s[3] and -0.5 * s[3] <= s[0] - (g[-1][0] + g[-1][2]) < 1.5 * s[3]), None)
        if seg:
            seg.append(s)
        else:
            segments.append([s])
    # colonne: segmenti che si sovrappongono in orizzontale; si leggono una colonna alla volta, da sinistra
    columns: list[list] = []
    for seg in sorted(segments, key=lambda g: g[0][0]):
        x0, x1 = seg[0][0], seg[-1][0] + seg[-1][2]
        col = next((c for c in columns if x0 < c[1] and x1 > c[0]), None)
        if col:
            col[0], col[1] = min(col[0], x0), max(col[1], x1)
            col[2].append(seg)
        else:
            columns.append([x0, x1, [seg]])
    lines = [seg for col in sorted(columns, key=lambda c: c[0]) for seg in sorted(col[2], key=lambda g: g[0][1])]
    items: list[list] = []  # [tipo, html, corpo, y]
    for line in lines:
        html, prev_end = "", None
        for s in line:
            if prev_end is not None and s[0] - prev_end > 0.05 * s[3] and not re.match(r"[.,;:!?)\]»”’]", s[6]) and not re.search(r"[(«“‘]$", html):
                html += " "
            t = escape(s[6])
            html += f"<strong>{t}</strong>" if s[4] >= 500 else t
            prev_end = s[0] + s[2]
        html = re.sub(r"</strong>(\s*)<strong>", r"\1", html)
        size = max(s[3] for s in line)
        y = line[0][1]
        plain = re.sub(r"<[^>]+>", "", html).strip()
        kind = "h3" if size >= 40 else "h4" if size >= 30 else "li" if plain.startswith("-") else "p"
        if kind == "li":
            html = re.sub(r"^(<strong>)?-\s*", r"\1", html.strip())
        if items:
            pk, _, psize, py = items[-1]
            gap = y - py > max(size, psize) * 1.55
            if not gap and (kind == pk and kind != "li" or kind == "p" and pk == "li"):
                items[-1][1] += " " + html
                items[-1][3] = y
                continue
        items.append([kind, html, size, y])
    out = []
    for kind, html, *_ in items:
        html = re.sub(r"</strong>(\s*)<strong>", r"\1", html)
        html = re.sub(r"\s+", " ", html).strip()
        out.append(f"<li>{html}</li>" if kind == "li" else f"<{kind}>{html}</{kind}>")
    return re.sub(r"((?:<li>.*?</li>)+)", r"<ul>\1</ul>", "".join(out))


def relayout(tavola: dict, regenerate_html: bool = True) -> dict:
    """Ricalcola, dopo una modifica dei riquadri: le scritte da mostrare sopra ogni ritaglio (quelle che non sono
    già in un blocco di testo) e, per i blocchi di testo senza "edited", l'HTML a partire dalle scritte."""
    spans = tavola.get("text", [])
    text_rects = [b["rect"] for b in tavola.get("phone", []) if "html" in b and b.get("rect")]
    for b in tavola.get("phone", []):
        r = b.get("rect")
        if not r:
            continue
        if "html" in b:
            if regenerate_html and not b.get("edited"):
                b["html"] = spans_html(spans, r)
            continue
        idx = [j for j, s in enumerate(spans)
               if inside(center(span_bbox(s)), r) and not any(inside(center(span_bbox(s)), tr) for tr in text_rects)]
        if idx:
            b["text"] = idx
        else:
            b.pop("text", None)
    return tavola
