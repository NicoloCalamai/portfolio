"""Avvia lo studio: rigenera il sito (per l'anteprima), apre il browser e resta in ascolto finché non si chiude."""
import sys
import threading
import webbrowser

import uvicorn

from builder.build import BuildError, build

from .server import ROOT

HOST, PORT = "127.0.0.1", 8765


def main():
    print("Preparo l'anteprima del sito…")
    try:
        build(ROOT)
    except BuildError as e:
        print("Attenzione, i contenuti hanno dei problemi (li vedi nello studio):\n" + "\n".join(f"  ✗ {p}" for p in e.problems))
    url = f"http://{HOST}:{PORT}/studio/"
    if "--no-browser" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    print(f"\nStudio aperto su {url}\nPer chiuderlo: chiudi questa finestra (o premi Ctrl+C).\n")
    uvicorn.run("studio.server:app", host=HOST, port=PORT, log_level="warning")


main()
