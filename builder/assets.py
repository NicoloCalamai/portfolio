"""Immagini e file del sito: conversione, cache e nomi con l'impronta del contenuto.

Ogni file pubblicato in site/assets/ ha nel nome un pezzo del suo hash (es. assets/progetti/sgabello/01-1920.3fa9c2d1e0.webp):
quando un'immagine cambia cambia anche l'indirizzo, quindi i browser e Cloudflare possono tenerla in cache per sempre
(vedi web/_headers) e non serve più aggiungere "?v=2" a mano.

Le conversioni (render del PDF, ridimensionamenti, WebP) sono lente: il risultato viene salvato in .cache/ con una chiave
che dipende dal file di partenza e dai parametri. Un build dopo una piccola modifica rifà solo quello che è cambiato.
"""
from __future__ import annotations

import hashlib
import io
import json
import shutil
from pathlib import Path

import pymupdf
from PIL import Image

# Da cambiare quando cambia il modo di generare le immagini: invalida tutta la cache.
PIPELINE_VERSION = "1"


class Assets:
    def __init__(self, out: Path, cache: Path):
        self.out = out  # cartella del sito (site/ o una sua copia temporanea)
        self.cache = cache
        self.cache.mkdir(parents=True, exist_ok=True)
        self._digests: dict[Path, str] = {}
        self._pdfs: dict[Path, pymupdf.Document] = {}
        self.written: list[str] = []
        self.stats = {"cache": 0, "nuovi": 0}
        self.used: set[str] = set()  # chiavi della cache usate in questo build

    # ---------- base ----------
    def digest(self, path: Path) -> str:
        path = Path(path).resolve()
        if path not in self._digests:
            h = hashlib.sha256()
            with open(path, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            self._digests[path] = h.hexdigest()
        return self._digests[path]

    def publish(self, stem: str, ext: str, data: bytes) -> str:
        """Scrive `data` in assets/<stem>.<hash>.<ext> e ne restituisce l'indirizzo (relativo alla radice del sito)."""
        h = hashlib.sha256(data).hexdigest()[:10]
        rel = f"assets/{stem}.{h}.{ext}"
        dst = self.out / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        self.written.append(rel)
        return rel

    def cached(self, key_parts: dict, make):
        """Restituisce (bytes, meta) dalla cache, oppure li calcola con make() -> (bytes, meta) e li salva."""
        key = hashlib.sha256(json.dumps({"v": PIPELINE_VERSION, **key_parts}, sort_keys=True).encode()).hexdigest()
        self.used.add(key)
        data_f, meta_f = self.cache / f"{key}.bin", self.cache / f"{key}.json"
        if data_f.exists() and meta_f.exists():
            self.stats["cache"] += 1
            return data_f.read_bytes(), json.loads(meta_f.read_text(encoding="utf-8"))
        data, meta = make()
        data_f.write_bytes(data)
        meta_f.write_text(json.dumps(meta), encoding="utf-8", newline="\n")
        self.stats["nuovi"] += 1
        return data, meta

    # ---------- immagini ----------
    def image(self, src: Path, stem: str, *, width: int | None = None, crop=None, quality=80, fmt="webp") -> dict:
        """Immagine `src` (eventualmente ritagliata, `crop` in pixel, e ridotta a `width`) convertita in WebP o JPEG.
        Un WebP già della misura giusta viene pubblicato così com'è, senza ricomprimerlo."""
        src = Path(src)
        if fmt == "webp" and src.suffix.lower() == ".webp" and crop is None:
            with Image.open(src) as im:
                if width is None or im.width <= width:
                    return {"src": self.publish(stem, "webp", src.read_bytes()), "w": im.width, "h": im.height}

        def make():
            with Image.open(src) as im:
                img = im.convert("RGB")
            if crop:
                img = img.crop(tuple(round(v) for v in crop))
            if width and img.width != width:
                img = img.resize((width, round(img.height * width / img.width)), Image.LANCZOS)
            return encode(img, fmt, quality), {"w": img.width, "h": img.height}

        data, meta = self.cached({"op": "image", "src": self.digest(src), "width": width, "crop": crop, "q": quality, "fmt": fmt}, make)
        return {"src": self.publish(stem, "jpg" if fmt == "jpeg" else fmt, data), **meta}

    def page(self, tavola: dict, stem: str, *, width: int, clip=None, quality=80, via: int | None = None) -> dict:
        """Sfondo di una tavola (PDF vettoriale o immagine) alla larghezza `width`; `clip` in punti della tavola.
        `via`: il PDF viene prima renderizzato a questa larghezza e poi ridotto (resa più morbida, come le tavole a 1100 px)."""
        bg = tavola["_dir"] / tavola["background"]
        size = tavola["size"]
        if bg.suffix.lower() != ".pdf":
            with Image.open(bg) as im:
                k = im.width / size[0]
            crop = [v * k for v in clip] if clip else None
            return self.image(bg, stem, width=width, crop=crop, quality=quality)

        def make():
            img = render_pdf(self.pdf(bg)[0], clip=clip, width=via or width)
            if via:
                img = img.resize((width, round(img.height * width / img.width)), Image.LANCZOS)
            return encode(img, "webp", quality), {"w": img.width, "h": img.height}

        data, meta = self.cached({"op": "pdf", "src": self.digest(bg), "width": width, "clip": clip, "q": quality, "via": via}, make)
        return {"src": self.publish(stem, "webp", data), **meta}

    def pdf(self, path: Path) -> pymupdf.Document:
        if path not in self._pdfs:
            self._pdfs[path] = pymupdf.open(path)
        return self._pdfs[path]

    def prune(self):
        """Toglie dalla cache quello che questo build non ha usato (immagini vecchie)."""
        for f in self.cache.iterdir():
            if f.stem not in self.used:
                f.unlink()

    def copy_static(self, src: Path, rel: str):
        dst = self.out / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)


def render_pdf(page: pymupdf.Page, clip=None, width=1920) -> Image.Image:
    rect = pymupdf.Rect(clip) if clip else page.rect
    pix = page.get_pixmap(matrix=pymupdf.Matrix(width / rect.width, width / rect.width), clip=rect if clip else None)
    return Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")


def encode(img: Image.Image, fmt: str, quality: int) -> bytes:
    buf = io.BytesIO()
    if fmt == "jpeg":
        img.save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
    else:
        img.save(buf, "WEBP", quality=quality, method=6)
    return buf.getvalue()
