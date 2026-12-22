"""Screenshot di tutte le pagine del sito (desktop e telefono), per controllare che una modifica non cambi l'aspetto.

Uso:
    uv run --group dev python tools/screenshots.py site/ /percorso/uscita          # scatta
    uv run --group dev python tools/screenshots.py --compare vecchi/ nuovi/ diff/   # confronta due serie

Usa il Chrome installato sul computer (nessun download). Le schede vengono fotografate per intero:
la finestra viene allungata fino all'altezza del contenuto.
"""
import functools
import http.server
import json
import sys
import threading
from pathlib import Path

DEVICES = {
    "desktop": {"viewport": {"width": 1440, "height": 900}},
    "phone": {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "is_mobile": True, "has_touch": True},
}


def serve(root: Path):
    handler = functools.partial(QuietHandler, directory=str(root))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def targets(page):
    """Indirizzi delle schede, letti dal sito stesso (funziona con la struttura vecchia e con la nuova)."""
    return page.evaluate("""() => {
      const P = window.PROJECTS || window.SITE.projects;
      const out = [];
      for (const p of P) {
        out.push(`#/p/${p.id}`);
        for (const it of p.items || []) out.push(`#/p/${p.id}/${it.id}`);
      }
      return [...out, "#/about"];
    }""")


def shoot(site: Path, out: Path):
    from playwright.sync_api import sync_playwright

    out.mkdir(parents=True, exist_ok=True)
    server, base = serve(site)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        for dev, opts in DEVICES.items():
            ctx = browser.new_context(**opts, reduced_motion="reduce")
            ctx.add_init_script("try { sessionStorage.setItem('cover-seen', '1') } catch {}")
            page = ctx.new_page()
            page.goto(base + "/", wait_until="networkidle")
            page.wait_for_timeout(800)
            page.screenshot(path=out / f"{dev}--home.png")
            # la stanza con uno spot acceso: verifica poligoni ed etichetta
            page.evaluate("() => document.querySelector('.zone')?.dispatchEvent(new PointerEvent('pointerenter'))")
            page.wait_for_timeout(400)
            page.screenshot(path=out / f"{dev}--home-spot.png")
            page.evaluate("() => document.querySelector('[data-set-view=list]').click()")
            page.wait_for_timeout(900)
            page.screenshot(path=out / f"{dev}--list.png", full_page=True)
            for hash_ in targets(page):
                page.set_viewport_size(opts["viewport"])
                page.goto(base + "/" + hash_, wait_until="networkidle")
                page.wait_for_timeout(600)
                # carica tutte le immagini "lazy" e allunga la finestra fino in fondo alla scheda
                page.evaluate("() => document.querySelectorAll('.sheet img').forEach(i => i.loading = 'eager')")
                page.wait_for_load_state("networkidle")
                h = page.evaluate("() => document.querySelector('.sheet').scrollHeight")
                page.set_viewport_size({"width": opts["viewport"]["width"], "height": min(h, 30000)})
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(700)
                name = hash_.strip("#/").replace("/", "_")
                page.screenshot(path=out / f"{dev}--{name}.png")
            ctx.close()
        browser.close()
    server.shutdown()
    print(f"screenshot in {out}")


def compare(a: Path, b: Path, out: Path):
    from PIL import Image, ImageChops

    out.mkdir(parents=True, exist_ok=True)
    report = {}
    for fa in sorted(a.glob("*.png")):
        fb = b / fa.name
        if not fb.exists():
            report[fa.name] = "manca nella seconda serie"
            continue
        ia, ib = Image.open(fa).convert("RGB"), Image.open(fb).convert("RGB")
        if ia.size != ib.size:
            report[fa.name] = f"dimensioni diverse {ia.size} → {ib.size}"
            w, h = max(ia.width, ib.width), max(ia.height, ib.height)
            ia2, ib2 = Image.new("RGB", (w, h)), Image.new("RGB", (w, h))
            ia2.paste(ia), ib2.paste(ib)
            ia, ib = ia2, ib2
        diff = ImageChops.difference(ia, ib).convert("L")
        changed = sum(1 for v in diff.getdata() if v > 40)
        pct = 100 * changed / (diff.width * diff.height)
        if pct > 0.01:
            mask = diff.point(lambda v: 255 if v > 40 else 0)
            vis = Image.blend(ia, Image.new("RGB", ia.size, (255, 0, 0)), 0.0)
            vis.paste((255, 0, 0), mask=mask)
            vis.save(out / fa.name)
        report.setdefault(fa.name, f"{pct:.3f}% pixel diversi")
    for fb in sorted(b.glob("*.png")):
        if not (a / fb.name).exists():
            report[fb.name] = "nuovo (manca nella prima serie)"
    print(json.dumps(report, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    if sys.argv[1] == "--compare":
        compare(Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
    else:
        shoot(Path(sys.argv[1]), Path(sys.argv[2]))
