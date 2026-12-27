"""Prova del riconoscimento degli oggetti nella stanza (studio/roomdiff.py) sulle immagini vere.

    uv run python tools/test_stanza.py

1. Per ogni oggetto con una zona: lo cancella dall'immagine (riempiendo con lo sfondo intorno), usa quella come
   «stanza vecchia» e controlla quanto il contorno proposto coincide con la zona disegnata a mano (IoU, 1 = identico).
   Ripete con un po' di rumore da nuovo render (luce +3%, JPEG).
2. Poster nuovo incollato, inquadratura spostata e ingrandita, stessa stanza ri-esportata (nessuna proposta attesa).
"""
import io
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageEnhance

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from studio.roomdiff import analyze, iou, transform_points  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"


def zones():
    site = json.loads((CONTENT / "sito.json").read_text(encoding="utf-8"))
    out = []
    for pid in site["projects"]:
        p = json.loads((CONTENT / "progetti" / pid / "progetto.json").read_text(encoding="utf-8"))
        if p.get("zone"):
            out.append((pid, p["zone"].get("desktop"), p["zone"].get("phone")))
        for it in p.get("items", []):
            if it.get("zone"):
                out.append((f"{pid}/{it['id']}", it["zone"].get("desktop"), it["zone"].get("phone")))
    return out


def rerender(im, bright=1.03, quality=85):
    im = ImageEnhance.Brightness(im).enhance(bright)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=quality)
    return Image.open(b).convert("RGB")


def remove(im, poly):
    a = np.asarray(im).copy()
    m = np.zeros(a.shape[:2], np.uint8)
    cv2.fillPoly(m, [np.int32(poly)], 255)
    m = cv2.dilate(m, np.ones((9, 9), np.uint8))
    small, ms = cv2.resize(a, None, fx=0.5, fy=0.5), cv2.resize(m, None, fx=0.5, fy=0.5)
    fill = cv2.resize(cv2.inpaint(small, ms, 7, cv2.INPAINT_TELEA), (a.shape[1], a.shape[0]))
    a[m > 0] = fill[m > 0]
    return Image.fromarray(a)


def objects():
    zs = zones()
    for which, file, col in (("computer", "desktop.jpg", 1), ("telefono", "telefono.jpg", 2)):
        real = Image.open(CONTENT / "stanza" / file).convert("RGB")
        print(f"\n{which} {real.size[0]}×{real.size[1]}")
        for noisy in (False, True):
            scores = []
            for name, *polys in zs:
                poly = polys[col - 1]
                if not poly:
                    continue
                r = analyze(remove(real, poly), rerender(real) if noisy else real)
                best = max((iou(p["points"], poly, (real.height, real.width)) for p in r["proposals"]), default=0)
                scores.append(best)
                print(f"  {'nuovo render' if noisy else 'stessa immagine'}  {name:38s} IoU {best:.2f}  ({len(r['proposals'])} proposte)")
            print(f"  → media IoU {np.mean(scores):.2f}, ritrovati bene (IoU > 0.6) {sum(s > 0.6 for s in scores)}/{len(scores)}")


def synthetic():
    real = Image.open(CONTENT / "stanza" / "desktop.jpg").convert("RGB")
    W, H = real.size
    print()
    poster = Image.open(CONTENT / "progetti" / "fanzine" / "copertina.webp").convert("RGB").resize((260, 316))
    new = real.copy()
    x, y = 2750, 260
    new.paste(poster, (x, y))
    t = time.time()
    r = analyze(real, new)
    box = [[x, y], [x + 260, y], [x + 260, y + 316], [x, y + 316]]
    best = max((iou(p["points"], box, (H, W)) for p in r["proposals"]), default=0)
    print(f"poster nuovo: {len(r['proposals'])} proposte, IoU {best:.2f}, {time.time() - t:.1f} s")

    z = json.loads((CONTENT / "progetti" / "sgabello" / "progetto.json").read_text(encoding="utf-8"))["zone"]["desktop"]
    k, dx, dy = 1.04, -60, -30
    moved = real.resize((round(W * k), round(H * k)), Image.LANCZOS).crop((-dx, -dy, -dx + W, -dy + H))
    r = analyze(real, rerender(moved), [z])
    exp = [[px * k + dx, py * k + dy] for px, py in z]
    got = transform_points(z, r["transform"]) if r["transform"] else z
    err = max(abs(a - b) for p, q in zip(got, exp) for a, b in zip(p, q))
    print(f"inquadratura spostata e ingrandita: allineata {r['aligned']}, errore delle zone spostate {err:.1f} px, "
          f"{len(r['proposals'])} proposte (attese 0)")

    r = analyze(real, ImageEnhance.Color(rerender(real, 1.05, 80)).enhance(0.95))
    print(f"stessa stanza ri-esportata (luce +5%, colori −5%, JPEG 80): {len(r['proposals'])} proposte (attese 0)")


if __name__ == "__main__":
    objects()
    synthetic()
