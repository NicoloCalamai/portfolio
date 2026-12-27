# Portfolio — Nicolò Calamai

Sito statico (HTML/CSS/JS, nessun database) con uno **studio** locale per gestirlo senza toccare codice e file.

```
content/   i contenuti: è l'unica cosa che cambia quando si aggiorna il portfolio
web/       la pagina: index.html (modello), styles.css, app.js, favicon, _headers
builder/   il generatore: legge content/ e web/, scrive site/
studio/    l'applicazione locale per modificare content/ e pubblicare
site/      il sito generato, pubblicato da Cloudflare Pages (non va modificato a mano)
```

## Usare lo studio

Doppio clic su **`Avvia Studio.bat`** (Windows) o **`Avvia Studio.command`** (Mac). Serve [Git](https://git-scm.com/download/win)
installato; la prima volta il lanciatore installa `uv` (che scarica Python e le librerie, qualche minuto) e chiede
nome ed email per i commit. A ogni avvio scarica le modifiche da GitHub. Si apre il browser su
http://127.0.0.1:8765/studio/; per chiudere lo studio si chiude la finestra nera. Dallo studio si può:

- **Progetti**: crearli, riordinarli (trascinando), modificare testi, immagine principale e copertina;
- **Tavole**: importarle da un PDF (una pagina 1920 × 1080 per tavola) o crearle da un modello caricando le immagini;
  per ognuna si controlla la versione per telefono e si aggiungono link cliccabili (es. sopra i QR code);
- **Stanza**: disegnare le zone cliccabili degli oggetti; caricando una nuova immagine della stanza, lo studio la
  confronta con quella attuale e propone il contorno degli oggetti nuovi o cambiati (e sposta le zone esistenti se
  l'inquadratura è cambiata). Se un oggetto è l'unico senza zona viene collegato in automatico (da confermare); se il
  progetto non c'è ancora l'area resta «in attesa» e la si collega quando lo si aggiunge;
- **About** e **Impostazioni** (testi per Google e anteprime social);
- **Anteprima**: genera il sito e lo apre esattamente come sarà online;
- **Pubblica**: genera il sito, fa il commit di `content/` e `site/` con il messaggio fisso «Nuovo upload» e il push.
  Cloudflare lo mette online in un paio di minuti. Lo studio non include mai nel commit altri file del repository.

Da terminale, lo stesso: `uv run python -m studio`.

## Contenuti

```
content/sito.json                         nome, dominio, testi SEO, ordine dei progetti, About
content/about/                            foto e icone delle soft skill
content/stanza/desktop.jpg, telefono.jpg  le due immagini della stanza
content/stanza/in-attesa.json             aree della stanza non ancora collegate a un progetto (solo per lo studio)
content/progetti/<id>/progetto.json       un progetto (l'id è anche l'indirizzo: /progetti/<id>/)
content/progetti/<id>/tavole/<nn>/        una tavola: tavola.pdf (o un'immagine) + tavola.json
```

- Nei testi: `**grassetto**`, `[[testo]]` nel colore `accent` del progetto, righe `- ` = elenco, paragrafi separati
  da una riga vuota.
- `progetto.json`: `category` (product | graphic), `theme` facoltativo (light | grey | dark), `accent`, `title` (righe),
  `hero` e `cover` (file nella cartella), `description`, `info` (righe o coppie [etichetta, valore]), `software`,
  `pages` (le tavole, in ordine), `nda`, `zone` ({label, desktop: poligono, phone: poligono}), `items` (elementi di
  una collezione, con `id`, `title`, `kicker`, `heading`, `pages`, `zone`). Il numero (01, 02…) segue l'ordine in
  `sito.json`.
- `tavola.json`: `background` (lo sfondo), `size` ([1920, 1080] punti), `text` (le scritte, mostrate come testo vero
  sopra lo sfondo, che le ha tolte), `phone` (la colonna per telefono: blocchi `{html, rect}` di testo e `{rect, text}`
  di ritaglio), `links` (`{rect, href, label}`). Coordinate in punti della tavola.
- Zone della stanza: poligoni in pixel delle immagini della stanza.

## Generare il sito

```
uv run python -m builder           # controlla i contenuti e rigenera site/
uv run python -m builder --check   # solo i controlli
```

Ogni immagine pubblicata ha l'impronta del contenuto nel nome (`assets/…/01-1920.3fa9c2d1e0.webp`): può stare in cache
per sempre e quando cambia cambia anche l'indirizzo. Le conversioni vengono tenute in `.cache/`, quindi dopo una
piccola modifica il build richiede meno di un secondo. Lo studio rigenera il sito da solo prima dell'anteprima e
della pubblicazione.

Il generatore produce anche le pagine per Google: una pagina vera per ogni progetto, elemento e per l'About
(`/progetti/sgabello/`, `/about/`…) con titolo, descrizione, anteprima social e testo propri, più `sitemap.xml`,
`robots.txt` e `404.html`. Il visitatore vede il sito di sempre con la scheda già aperta.

## Controllare che il sito non cambi

```
uv run --group dev python tools/screenshots.py site/ /tmp/prima        # prima della modifica
uv run --group dev python tools/screenshots.py site/ /tmp/dopo         # dopo
uv run python tools/screenshots.py --compare /tmp/prima /tmp/dopo /tmp/differenze
```

Fotografa ogni pagina su computer e telefono (con il Chrome installato) e segnala i pixel cambiati.

## Pubblicazione su Cloudflare Pages

Cloudflare Dashboard → Workers & Pages → progetto collegato al repo: Framework preset **None**, Build command vuoto,
Build output directory **`site`**. Ogni push su `main` ripubblica il sito.

## Font

Il PDF usa **Futura PT** (Adobe Fonts). Il sito usa Jost (Google Fonts), quasi identico. Per usare Futura PT originale:
crea un Web Project su fonts.adobe.com con Futura PT (Book, Medium, Demi) e aggiungi il `<link>` del kit in
`web/index.html`: il CSS lo usa automaticamente (`font-family: "futura-pt", ...`).
