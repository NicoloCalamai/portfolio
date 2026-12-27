// Studio del portfolio: interfaccia per modificare content/ e pubblicare il sito.
// Tutto passa dalle API in studio/server.py; qui non si scrive mai direttamente su disco.
"use strict";

// ---------- utilità ----------
// append() del DOM scriverebbe "null" per i pezzi facoltativi assenti: qui vengono semplicemente saltati
const nativeAppend = Element.prototype.append;
Element.prototype.append = function (...nodes) {
  return nativeAppend.apply(this, nodes.flat(Infinity).filter((n) => n !== null && n !== undefined && n !== false));
};
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const main = $("#main");
const dialog = $("#dialog");
const SVG_NS = "http://www.w3.org/2000/svg";
const clone = (v) => JSON.parse(JSON.stringify(v));

function h(tag, attrs = {}, ...children) {
  const svg = ["svg", "rect", "polygon", "circle", "text", "g", "image", "line"].includes(tag);
  const el = svg ? document.createElementNS(SVG_NS, tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === "class") el.setAttribute("class", v);
    else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
    else if (k === "dataset") Object.assign(el.dataset, v);
    else if (k === "html") el.innerHTML = v;
    else if (k === "value" && !svg) el.value = v;
    else if (k === "checked" || k === "selected" || k === "disabled" || k === "hidden" || k === "multiple") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

async function api(method, url, body) {
  const opts = { method, headers: {} };
  if (body instanceof FormData) opts.body = body;
  else if (body !== undefined) {
    opts.body = JSON.stringify(body);
    opts.headers["Content-Type"] = "application/json";
  }
  const res = await fetch("/studio/api" + url, opts);
  let data = null;
  try { data = await res.json(); } catch {}
  if (!res.ok) throw new Error(data?.detail ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : `Errore ${res.status}`);
  return data;
}

let toastTimer;
function toast(msg, bad = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (bad ? " bad" : "");
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), bad ? 6000 : 3000);
}

function busy(msg = "Un momento…") {
  const el = h("div", { class: "busy" }, msg);
  document.body.append(el);
  return () => el.remove();
}

async function run(fn, msg) {
  const done = msg ? busy(msg) : () => {};
  try { return await fn(); } catch (e) { toast(e.message, true); } finally { done(); }
}

const paras = (arr) => (arr || []).join("\n\n");
const unparas = (text) => text.split(/\n\s*\n/).map((s) => s.trim()).filter(Boolean);
const lines = (text) => text.split("\n").map((s) => s.trim()).filter(Boolean);
const list = (text) => text.split(",").map((s) => s.trim()).filter(Boolean);
const slug = (s) => s.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
const projectName = (p) => (p.title || []).join(" ");

function field(label, input, hint) {
  return h("label", { class: "field" }, h("span", {}, label), input, hint ? h("span", { class: "hint" }, hint) : null);
}

function openDialog({ title, body, foot = [], wide = false, onClose }) {
  dialog.className = "dialog" + (wide ? " wide" : "");
  dialog.innerHTML = "";
  const close = h("button", { class: "btn btn-small", type: "button", onclick: () => dialog.close() }, "Chiudi");
  dialog.append(h("div", { class: "dialog-inner" },
    h("div", { class: "dialog-head" }, h("h2", {}, title), close),
    h("div", { class: "dialog-body" }, body),
    foot.length ? h("div", { class: "dialog-foot" }, foot) : null));
  dialog.onclose = () => onClose?.();
  if (!dialog.open) dialog.showModal();
}

// Coordinate del puntatore nel sistema dell'SVG (viewBox in pixel dell'immagine o punti della tavola)
function svgPoint(svg, e) {
  const pt = svg.createSVGPoint();
  pt.x = e.clientX;
  pt.y = e.clientY;
  return pt.matrixTransform(svg.getScreenCTM().inverse());
}

// ---------- stato, salvataggi e navigazione ----------
const S = { state: null, dirty: false, saveFn: null };

function setDirty(on, saveFn) {
  S.dirty = on;
  if (saveFn) S.saveFn = saveFn;
  let bar = $(".save-bar");
  if (!bar) {
    bar = h("div", { class: "save-bar", hidden: true },
      h("span", {}, "Modifiche non salvate"),
      h("button", { class: "btn btn-primary btn-small", type: "button", onclick: () => saveNow() }, "Salva"));
    document.body.append(bar);
  }
  bar.hidden = !on;
}

async function saveNow() {
  if (!S.dirty || !S.saveFn) return true;
  try {
    await S.saveFn();
    setDirty(false);
    toast("Salvato");
    refreshStatus();
    return true;
  } catch (e) {
    toast(e.message, true);
    return false;
  }
}

addEventListener("beforeunload", (e) => { if (S.dirty) e.preventDefault(); });
addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key === "s") { e.preventDefault(); saveNow(); }
});

let currentHash = location.hash;
addEventListener("hashchange", async () => {
  if (S.dirty && location.hash !== currentHash) {
    if (!confirm("Ci sono modifiche non salvate. Le salvo prima di cambiare pagina?")) {
      setDirty(false);
    } else if (!(await saveNow())) {
      history.replaceState(null, "", currentHash);
      return;
    }
  }
  currentHash = location.hash;
  route();
});

async function refreshStatus() {
  try {
    S.state = await api("GET", "/state");
  } catch (e) {
    toast(e.message, true);
    return;
  }
  const g = S.state.git;
  const n = S.state.problems.length;
  $("#status").innerHTML = "";
  $("#status").append(
    h("div", {}, "Branch ", h("strong", {}, g.branch), g.live ? "" : h("div", { class: "warn" }, "Non è main: il sito online non cambia")),
    h("div", {}, g.changes ? `${g.changes} file da pubblicare` : g.ahead ? `${g.ahead} commit da inviare` : "Tutto pubblicato"),
    n ? h("div", { class: "warn" }, `${n} ${n === 1 ? "problema" : "problemi"} nei contenuti`) : null,
  );
}

async function route() {
  const [, section, id] = (location.hash || "#/progetti").split("/");
  $$(".side-nav a").forEach((a) => a.classList.toggle("is-active", a.dataset.nav === (section === "progetto" ? "progetti" : section)));
  setDirty(false);
  main.innerHTML = "";
  if (section === "progetto" && id) return viewProject(decodeURIComponent(id));
  if (section === "stanza") return viewRoom(id ? decodeURIComponent(id) : null);
  if (section === "about") return viewAbout();
  if (section === "impostazioni") return viewSettings();
  return viewProjects();
}

function problemsBox(problems, title = "Da sistemare prima di pubblicare") {
  if (!problems?.length) return null;
  return h("div", { class: "problems" }, h("strong", {}, title), h("ul", {}, problems.map((p) => h("li", {}, p))));
}

// ---------- drag & drop per riordinare ----------
function sortable(container, selector, onChange) {
  let dragged = null;
  container.addEventListener("dragstart", (e) => {
    dragged = e.target.closest(selector);
    if (!dragged) return;
    dragged.classList.add("is-dragging");
    e.dataTransfer.effectAllowed = "move";
  });
  container.addEventListener("dragend", () => {
    dragged?.classList.remove("is-dragging");
    $$(".drop-before", container).forEach((el) => el.classList.remove("drop-before"));
    dragged = null;
  });
  container.addEventListener("dragover", (e) => {
    if (!dragged) return;
    e.preventDefault();
    const over = e.target.closest(selector);
    $$(".drop-before", container).forEach((el) => el.classList.remove("drop-before"));
    if (over && over !== dragged) over.classList.add("drop-before");
  });
  container.addEventListener("drop", (e) => {
    if (!dragged) return;
    e.preventDefault();
    const over = e.target.closest(selector);
    if (over && over !== dragged) container.insertBefore(dragged, over);
    else if (!over) container.append(dragged);
    onChange([...container.querySelectorAll(selector)]);
  });
}

// =====================================================================
// Progetti
// =====================================================================
async function viewProjects() {
  await refreshStatus();
  const st = S.state;
  const cards = h("div", { class: "cards" }, st.projects.map((p, i) =>
    h("a", { class: "card", href: `#/progetto/${p.id}`, draggable: "true", dataset: { id: p.id } },
      h("div", { class: "card-img", style: { backgroundImage: p.cover ? `url("${p.cover}")` : "" } }),
      h("div", { class: "card-body" },
        h("div", { class: "card-num" }, String(i + 1).padStart(2, "0"), " · ", p.category === "graphic" ? "Graphic" : "Product"),
        h("div", { class: "card-title" }, projectName(p)),
        h("span", { class: "badge" }, p.items ? `${p.items} elementi` : `${p.pages} tavole`),
        p.problems.length ? h("span", { class: "badge bad" }, `${p.problems.length} da sistemare`) : null,
        p.missingZone.length ? h("span", { class: "badge warn" }, `senza zona: ${p.missingZone.map((k) => SIDE_NAME[k]).join(", ")}`) : null))));
  sortable(cards, ".card", async (els) => {
    await run(() => api("PUT", "/order", { projects: els.map((el) => el.dataset.id) }));
    toast("Ordine salvato");
    viewProjectsRefresh();
  });
  main.append(
    h("div", { class: "head" }, h("h1", {}, "Progetti"),
      h("button", { class: "btn btn-primary", type: "button", onclick: newProjectDialog }, "+ Nuovo progetto")),
    problemsBox(st.problems.filter((p) => !p.startsWith("progetti/"))),
    pendingNotice(),
    h("p", { class: "hint" }, "Trascina le copertine per cambiare l'ordine: il numero (01, 02…) segue la posizione. Nell'overview del sito i progetti sono divisi tra Product e Graphic."),
    cards);
}
const SIDE_NAME = { desktop: "computer", phone: "telefono" };
// aree della stanza trovate cambiando l'immagine ma non ancora collegate a un progetto
function pendingNotice(pid) {
  const n = S.state.pending || {};
  const parts = Object.keys(SIDE_NAME).filter((k) => n[k]).map((k) => `${n[k]} sul ${SIDE_NAME[k]}`);
  if (!parts.length) return null;
  return h("div", { class: "notice" }, `Nella stanza ci sono aree in attesa di un progetto (${parts.join(", ")}). `,
    h("a", { href: pid ? `#/stanza/${pid}` : "#/stanza" }, "Collegale nella Stanza →"));
}
const viewProjectsRefresh = () => { main.innerHTML = ""; viewProjects(); };

function newProjectDialog() {
  const title = h("input", { placeholder: "Es. Lampada da tavolo" });
  const cat = h("select", {}, h("option", { value: "product" }, "Product design"), h("option", { value: "graphic" }, "Graphic design"));
  const create = async () => {
    if (!title.value.trim()) return toast("Serve un titolo", true);
    const r = await run(() => api("POST", "/projects", { title: title.value, category: cat.value }));
    if (r) { dialog.close(); location.hash = `#/progetto/${r.id}`; }
  };
  openDialog({
    title: "Nuovo progetto",
    body: h("div", {}, field("Titolo", title, "Puoi andare a capo per spezzare il titolo su due righe, come «Progetto / Pensilina» (lo cambi dopo)."), field("Categoria", cat)),
    foot: [h("button", { class: "btn btn-primary", type: "button", onclick: create }, "Crea")],
  });
  title.focus();
}

// =====================================================================
// Editor del progetto
// =====================================================================
async function viewProject(pid) {
  const data = await run(() => api("GET", `/projects/${pid}`), "Carico il progetto…");
  if (!data) return;
  await refreshStatus();
  const p = clone(data.project);
  p.items = p.items || [];
  p.pages = p.pages || [];
  const dirty = () => setDirty(true, () => api("PUT", `/projects/${pid}`, { project: p }));
  const info = S.state.projects.find((x) => x.id === pid);

  const reload = async () => { await saveNow(); main.innerHTML = ""; viewProject(pid); };

  // --- testi ---
  const titleIn = h("textarea", { rows: 2, style: { minHeight: "60px" }, value: p.title.join("\n"), oninput: (e) => { p.title = lines(e.target.value); dirty(); } });
  const catIn = h("select", { onchange: (e) => { p.category = e.target.value; dirty(); } },
    h("option", { value: "product", selected: p.category === "product" }, "Product design"),
    h("option", { value: "graphic", selected: p.category === "graphic" }, "Graphic design"));
  const themeIn = h("select", { onchange: (e) => { if (e.target.value) p.theme = e.target.value; else delete p.theme; dirty(); } },
    [["", "Automatico (chiaro per product, grigio per graphic)"], ["light", "Chiaro"], ["grey", "Grigio"], ["dark", "Scuro"]]
      .map(([v, l]) => h("option", { value: v, selected: (p.theme || "") === v }, l)));
  const accentOn = h("input", { type: "checkbox", checked: !!p.accent, onchange: (e) => { if (e.target.checked) p.accent = accentIn.value; else delete p.accent; dirty(); } });
  const accentIn = h("input", { type: "color", value: p.accent || "#ea5500", oninput: (e) => { if (accentOn.checked) { p.accent = e.target.value; dirty(); } } });
  const descIn = h("textarea", { class: "tall", value: paras(p.description), oninput: (e) => { p.description = unparas(e.target.value); dirty(); } });
  const softIn = h("input", { value: (p.software || []).join(", "), oninput: (e) => { p.software = list(e.target.value); dirty(); } });

  const infoBox = h("div");
  const renderInfo = () => {
    infoBox.innerHTML = "";
    p.info.forEach((entry, i) => {
      const isPair = Array.isArray(entry);
      const lab = h("input", { class: "narrow", placeholder: "Etichetta (facoltativa)", value: isPair ? entry[0] : "" });
      const val = h("input", { placeholder: "Valore", value: isPair ? entry[1] : entry });
      const upd = () => { p.info[i] = lab.value.trim() ? [lab.value.trim(), val.value] : val.value; dirty(); };
      lab.oninput = upd;
      val.oninput = upd;
      infoBox.append(h("div", { class: "row" }, lab, val,
        h("button", { class: "btn btn-icon", type: "button", title: "Sposta su", onclick: () => { if (i) { [p.info[i - 1], p.info[i]] = [p.info[i], p.info[i - 1]]; dirty(); renderInfo(); } } }, "↑"),
        h("button", { class: "btn btn-icon btn-danger", type: "button", title: "Togli", onclick: () => { p.info.splice(i, 1); dirty(); renderInfo(); } }, "✕")));
    });
    infoBox.append(h("button", { class: "btn btn-small", type: "button", onclick: () => { p.info.push(["", ""]); renderInfo(); } }, "+ Aggiungi riga"));
  };
  renderInfo();

  const ndaOn = h("input", { type: "checkbox", checked: !!p.nda });
  const ndaTitle = h("input", { value: p.nda?.title || "", placeholder: "Titolo del box (es. Progetto sotto NDA)" });
  const ndaText = h("textarea", { value: paras(p.nda?.text) });
  const ndaBox = h("div", { hidden: !p.nda }, field("Titolo", ndaTitle), field("Testo", ndaText));
  const updNda = () => {
    ndaBox.hidden = !ndaOn.checked;
    if (ndaOn.checked) p.nda = { title: ndaTitle.value, text: unparas(ndaText.value) };
    else delete p.nda;
    dirty();
  };
  ndaOn.onchange = updNda;
  ndaTitle.oninput = updNda;
  ndaText.oninput = updNda;

  // --- immagini ---
  const imageSlot = (kind, label, hint) => {
    const file = p[kind];
    const input = h("input", { type: "file", accept: "image/*", hidden: true, onchange: async (e) => {
      if (!e.target.files[0]) return;
      await saveNow();
      const fd = new FormData();
      fd.append("file", e.target.files[0]);
      if (await run(() => api("POST", `/projects/${pid}/image?kind=${kind}`, fd), "Carico l'immagine…")) reload();
    } });
    return h("div", { class: "img-slot" },
      h("div", { class: "thumb" + (kind === "cover" ? " cover-ratio" : ""), style: { backgroundImage: file ? `url("/studio/api/file/progetti/${pid}/${file}?t=${Date.now()}")` : "" } }),
      h("div", {}, h("h3", {}, label), h("p", { class: "hint" }, hint),
        h("div", { class: "row" },
          h("button", { class: "btn btn-small", type: "button", onclick: () => input.click() }, file ? "Sostituisci" : "Carica"),
          file ? h("button", { class: "btn btn-small btn-danger", type: "button", onclick: async () => { await saveNow(); if (await run(() => api("DELETE", `/projects/${pid}/image?kind=${kind}`))) reload(); } }, "Togli") : null),
        input));
  };

  // --- tavole ---
  const allTids = data.tavole.map((t) => t.tid);
  const ownerOf = {};
  p.pages.forEach((t) => (ownerOf[t] = ""));
  p.items.forEach((it) => (it.pages || []).forEach((t) => (ownerOf[t] = it.id)));
  const ordered = [...p.pages, ...p.items.flatMap((it) => it.pages || [])].filter((t) => allTids.includes(t));
  allTids.forEach((t) => { if (!ordered.includes(t)) { ordered.push(t); ownerOf[t] = "-"; } });
  const tavInfo = Object.fromEntries(data.tavole.map((t) => [t.tid, t]));

  const tavGrid = h("div", { class: "tavole" });
  const syncPages = () => {
    const order = $$(".tavola", tavGrid).map((el) => el.dataset.tid);
    p.pages = order.filter((t) => ownerOf[t] === "");
    p.items.forEach((it) => (it.pages = order.filter((t) => ownerOf[t] === it.id)));
    dirty();
  };
  const ownerOptions = (tid) => [
    h("option", { value: "", selected: ownerOf[tid] === "" }, p.items.length ? "Progetto (scheda principale)" : "Mostrata nel progetto"),
    ...p.items.map((it) => h("option", { value: it.id, selected: ownerOf[tid] === it.id }, `Elemento: ${it.title || it.id}`)),
    h("option", { value: "-", selected: ownerOf[tid] === "-" }, "Non usata (non pubblicata)"),
  ];
  const renderTavole = () => {
    tavGrid.innerHTML = "";
    if (!ordered.length) tavGrid.append(h("div", { class: "empty" }, "Nessuna tavola: importale da un PDF o creale da un modello."));
    ordered.forEach((tid) => {
      const t = tavInfo[tid];
      tavGrid.append(h("div", { class: "tavola", draggable: "true", dataset: { tid } },
        h("img", { src: t.preview, alt: "", draggable: "false" }),
        h("div", { class: "tavola-body" },
          h("div", {}, h("strong", {}, `Tavola ${tid}`), " ", h("span", { class: "muted" }, `· ${t.phoneBlocks} blocchi telefono`)),
          h("select", { onchange: (e) => { ownerOf[tid] = e.target.value; syncPages(); } }, ownerOptions(tid)),
          h("div", { class: "row" },
            h("button", { class: "btn btn-small", type: "button", onclick: async () => { await saveNow(); tavolaEditor(pid, tid, reload); } }, "Telefono e link"),
            h("button", { class: "btn btn-small btn-danger", type: "button", onclick: async () => {
              if (!confirm(`Eliminare la tavola ${tid}? Non si può annullare.`)) return;
              await saveNow();
              if (await run(() => api("DELETE", `/projects/${pid}/tavole/${tid}`))) reload();
            } }, "Elimina")))));
    });
  };
  renderTavole();
  sortable(tavGrid, ".tavola", (els) => { ordered.splice(0, ordered.length, ...els.map((el) => el.dataset.tid)); syncPages(); });

  // --- elementi della collezione ---
  const itemsBox = h("div");
  const renderItems = () => {
    itemsBox.innerHTML = "";
    p.items.forEach((it, i) => {
      const heading = h("div");
      const renderHeading = () => {
        heading.innerHTML = "";
        (it.heading || []).forEach((seg, j) => {
          heading.append(h("div", { class: "row" },
            h("input", { value: seg[0], placeholder: "Pezzo di titolo", oninput: (e) => { seg[0] = e.target.value; dirty(); } }),
            h("input", { type: "color", value: seg[1] || "#111111", oninput: (e) => { seg[1] = e.target.value; dirty(); } }),
            h("button", { class: "btn btn-icon btn-danger", type: "button", onclick: () => { it.heading.splice(j, 1); if (!it.heading.length) delete it.heading; dirty(); renderHeading(); } }, "✕")));
        });
        heading.append(h("button", { class: "btn btn-small", type: "button", onclick: () => { it.heading = it.heading || []; it.heading.push([it.heading.length ? "" : it.title || "", "#111111"]); dirty(); renderHeading(); } }, "+ Pezzo colorato"));
      };
      renderHeading();
      itemsBox.append(h("div", { class: "panel", style: { background: "#faf8f5" } },
        h("div", { class: "head", style: { marginBottom: "10px" } }, h("h3", { style: { margin: 0, marginRight: "auto" } }, it.title || "Nuovo elemento"),
          h("button", { class: "btn btn-small btn-danger", type: "button", onclick: () => {
            if (!confirm(`Togliere l'elemento «${it.title}»? Le sue tavole restano, come «non usate».`)) return;
            (it.pages || []).forEach((t) => (ownerOf[t] = "-"));
            p.items.splice(i, 1); dirty(); renderItems(); renderTavole();
          } }, "Togli elemento")),
        h("div", { class: "cols" },
          field("Titolo", h("input", { value: it.title || "", oninput: (e) => { it.title = e.target.value; dirty(); } })),
          field("Sopratitolo (facoltativo)", h("input", { value: it.kicker || "", placeholder: "Es. Vectorial Artwork", oninput: (e) => { if (e.target.value) it.kicker = e.target.value; else delete it.kicker; dirty(); } })),
          field("Indirizzo", h("input", { value: it.id, oninput: (e) => { it.id = slug(e.target.value); dirty(); } }), `nicolocalamai.com/progetti/${pid}/${it.id}/ — cambiarlo rompe i link già condivisi.`)),
        field("Titolo a colori (facoltativo)", heading, "Il titolo grande nella pagina dell'elemento, diviso in pezzi di colori diversi come nel PDF. Senza, si usa il titolo normale.")));
    });
    itemsBox.append(h("button", { class: "btn", type: "button", onclick: () => {
      const title = prompt("Titolo del nuovo elemento (es. il nome del poster o della maglietta)");
      if (!title) return;
      let id = slug(title) || "elemento";
      while (p.items.some((x) => x.id === id)) id += "-2";
      p.items.push({ id, title, pages: [] });
      dirty(); renderItems(); renderTavole();
    } }, "+ Aggiungi elemento"));
  };
  renderItems();

  const zoneText = (z) => !z ? "nessuna" : [z.desktop ? "computer ✓" : "computer —", z.phone ? "telefono ✓" : "telefono —"].join(" · ");

  main.append(
    h("div", { class: "head" },
      h("a", { href: "#/progetti", class: "btn btn-small" }, "← Progetti"),
      h("h1", {}, projectName(p) || pid),
      h("a", { class: "btn", href: `/progetti/${pid}/`, target: "_blank", onclick: async (e) => { e.preventDefault(); await preview(`/progetti/${pid}/`); } }, "Vedi nell'anteprima"),
      h("button", { class: "btn btn-danger", type: "button", onclick: async () => {
        if (!confirm(`Eliminare il progetto «${projectName(p)}» con tutte le sue tavole? Non si può annullare (ma finché non pubblichi, resta su GitHub la versione online).`)) return;
        if (await run(() => api("DELETE", `/projects/${pid}`))) { setDirty(false); location.hash = "#/progetti"; }
      } }, "Elimina progetto")),
    problemsBox(info?.problems),
    h("div", { class: "panel" }, h("h2", {}, "Testi"),
      h("div", { class: "cols" },
        h("div", {},
          field("Titolo", titleIn, "Una riga per ogni riga del titolo grande."),
          field("Categoria", catIn),
          field("Colori della scheda", themeIn),
          field("Colore in evidenza", h("div", { class: "row" }, accentOn, accentIn, h("span", { class: "hint" }, "Angoli, linea del titolo e il [[testo tra doppie quadre]]"))),
          field("Software utilizzati", softIn, "Separati da virgole.")),
        h("div", {},
          field("Descrizione", descIn, "Paragrafi separati da una riga vuota. **testo** = grassetto, [[testo]] = nel colore in evidenza. Righe che iniziano con «- » diventano un elenco."))),
      field("Informazioni aggiuntive", infoBox, "Con etichetta diventa «Etichetta: valore» (es. Corso: Product Design); senza, una riga semplice."),
      h("label", { class: "row" }, ndaOn, " Progetto riservato: mostra un box «Confidential» con il contatto email"),
      ndaBox),
    h("div", { class: "panel" }, h("h2", {}, "Immagini"),
      h("div", { class: "cols" },
        imageSlot("hero", "Immagine principale", "Accanto alla descrizione, nella scheda. Le collezioni (con elementi) non la usano."),
        imageSlot("cover", "Copertina", "Nell'overview dei progetti. Viene mostrata in verticale (circa 5 : 6)."))),
    h("div", { class: "panel" },
      h("div", { class: "head", style: { marginBottom: "12px" } }, h("h2", { style: { margin: 0, marginRight: "auto" } }, "Tavole"),
        h("button", { class: "btn", type: "button", onclick: async () => { await saveNow(); importDialog(pid, p, reload); } }, "Importa da PDF"),
        h("button", { class: "btn", type: "button", onclick: async () => { await saveNow(); composeDialog(pid, p, reload); } }, "Crea da modello")),
      h("p", { class: "hint" }, "Trascina per cambiare l'ordine. «Telefono e link» apre la versione per telefono della tavola (come viene spezzata in colonna) e le zone cliccabili, es. sopra i QR code."),
      tavGrid),
    h("div", { class: "panel" }, h("h2", {}, "Elementi della collezione"),
      h("p", { class: "hint" }, "Per i progetti fatti di più pezzi (poster, magliette): ogni elemento ha la sua pagina, le sue tavole e il suo oggetto nella stanza. Un progetto normale non ne ha."),
      itemsBox),
    h("div", { class: "panel" }, h("h2", {}, "Nella stanza"),
      info?.missingZone.length ? pendingNotice(pid) : null,
      h("p", {}, "Zona del progetto: ", h("strong", {}, zoneText(p.zone)),
        ...p.items.map((it) => h("span", {}, h("br"), `${it.title}: `, h("strong", {}, zoneText(it.zone))))),
      h("a", { class: "btn", href: `#/stanza/${pid}` }, "Modifica le zone nella stanza")));
}

// ---------- importazione da PDF ----------
function importDialog(pid, p, done) {
  const fileIn = h("input", { type: "file", accept: "application/pdf" });
  const body = h("div", {},
    h("p", {}, "Scegli il PDF del progetto (una pagina 1920 × 1080 per tavola, come quelle di InDesign). Poi decidi cosa fare di ogni pagina."),
    fileIn);
  let upload = null;
  const choices = [];
  fileIn.onchange = async () => {
    if (!fileIn.files[0]) return;
    const fd = new FormData();
    fd.append("file", fileIn.files[0]);
    upload = await run(() => api("POST", "/uploads", fd), "Leggo il PDF…");
    if (!upload) return;
    body.innerHTML = "";
    const grid = h("div", { class: "pdf-pages" });
    upload.pages.forEach((pg, i) => {
      const c = { n: pg.n, action: "tavola", target: "", stripTitle: false };
      choices.push(c);
      const card = h("div", { class: "pdf-page" });
      const act = h("select", { onchange: (e) => { c.action = e.target.value; card.classList.toggle("skip", c.action === "skip"); extra.hidden = c.action !== "tavola"; } },
        h("option", { value: "tavola" }, "Tavola"),
        h("option", { value: "hero" }, "Immagine principale (la foto più grande)"),
        h("option", { value: "cover" }, "Copertina (la foto più grande, ritagliata)"),
        h("option", { value: "skip" }, "Non importare"));
      const extra = h("div", {},
        p.items.length ? h("select", { onchange: (e) => (c.target = e.target.value) },
          h("option", { value: "" }, "Nella scheda del progetto"),
          p.items.map((it) => h("option", { value: it.id }, `Elemento: ${it.title}`))) : null,
        h("label", { class: "row", style: { margin: "4px 0 0" } }, h("input", { type: "checkbox", onchange: (e) => (c.stripTitle = e.target.checked) }), "Togli il titolo grande in alto a sinistra"));
      card.append(h("img", { src: pg.preview, alt: "" }), h("strong", {}, `Pagina ${pg.n}`),
        pg.size[0] / pg.size[1] < 1.6 || pg.size[0] / pg.size[1] > 1.95 ? h("span", { class: "badge bad" }, `Formato ${pg.size[0]} × ${pg.size[1]}: non è 16 : 9`) : null,
        act, extra);
      grid.append(card);
    });
    body.append(h("p", { class: "hint" }, "Ogni tavola viene importata con le scritte trasformate in testo vero e con una proposta di versione per telefono: controllala dopo con «Telefono e link»."), grid);
  };
  const go = async () => {
    if (!upload) return toast("Scegli prima un PDF", true);
    const r = await run(() => api("POST", `/projects/${pid}/import`, { upload: upload.upload, pages: choices.filter((c) => c.action !== "skip") }), "Importo le tavole… (può volerci un po')");
    if (r) { dialog.close(); toast(`${r.created.length} tavole importate`); done(); }
  };
  openDialog({ title: "Importa da PDF", body, foot: [h("button", { class: "btn btn-primary", type: "button", onclick: go }, "Importa")] });
}

// ---------- tavola da modello ----------
async function composeDialog(pid, p, done) {
  const catalog = await run(() => api("GET", "/templates"));
  if (!catalog) return;
  let tpl = catalog[1];
  const box = h("div");
  const schematic = (t) => h("svg", { viewBox: "0 0 1920 1080" },
    h("rect", { x: 0, y: 0, width: 1920, height: 1080, fill: "#f3f0eb" }),
    t.title ? h("rect", { x: 36, y: 40, width: 500, height: 36, fill: "#161514" }) : null,
    t.textRect ? [0, 1, 2, 3, 4, 5].map((i) => h("rect", { x: t.textRect[0], y: t.textRect[1] + 30 + i * 70, width: (t.textRect[2] - t.textRect[0]) * (i % 3 === 2 ? 0.6 : 1), height: 26, fill: "#b9b2a8" })) : null,
    t.rects.map((r) => h("rect", { x: r[0], y: r[1], width: r[2] - r[0], height: r[3] - r[1], fill: "#ea5500", "fill-opacity": 0.55 })));
  const titleIn = h("input", { placeholder: "Es. RENDER, CONTESTO, MOCKUP" });
  const textIn = h("textarea", { class: "tall" });
  const targetIn = p.items.length ? h("select", {}, h("option", { value: "" }, "Nella scheda del progetto"), p.items.map((it) => h("option", { value: it.id }, `Elemento: ${it.title}`))) : null;
  let files = [];
  const render = () => {
    box.innerHTML = "";
    files = Array(tpl.images).fill(null);
    box.append(
      h("div", { class: "templates" }, catalog.map((t) => h("button", { type: "button", class: "template" + (t.id === tpl.id ? " is-active" : ""), onclick: () => { tpl = t; render(); } }, schematic(t), t.label))),
      tpl.title ? field("Titolo della tavola", titleIn) : null,
      tpl.text ? field("Testo", textIn, "Paragrafi separati da una riga vuota, **grassetto**, righe «- » per gli elenchi. Se è troppo lungo per lo spazio te lo dico.") : null,
      h("div", { class: "cols" }, files.map((_, i) => field(`Immagine ${i + 1}`, h("input", { type: "file", accept: "image/*", onchange: (e) => (files[i] = e.target.files[0]) }),
        "Viene ritagliata al centro per riempire il suo riquadro."))),
      targetIn ? field("Dove va", targetIn) : null);
  };
  render();
  const go = async () => {
    if (files.some((f) => !f)) return toast(`Servono ${tpl.images} immagini`, true);
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    fd.append("template", tpl.id);
    fd.append("title", tpl.title ? titleIn.value : "");
    fd.append("text", tpl.text ? textIn.value : "");
    fd.append("target", targetIn?.value || "");
    const r = await run(() => api("POST", `/projects/${pid}/compose`, fd), "Compongo la tavola…");
    if (r) { dialog.close(); toast("Tavola creata"); done(); }
  };
  openDialog({ title: "Crea una tavola da un modello", body: box, foot: [h("button", { class: "btn btn-primary", type: "button", onclick: go }, "Crea tavola")] });
}

// =====================================================================
// Editor della tavola: versione per telefono e link
// =====================================================================
async function tavolaEditor(pid, tid, done) {
  const data = await run(() => api("GET", `/projects/${pid}/tavole/${tid}`), "Carico la tavola…");
  if (!data) return;
  const t = data.tavola;
  const [W, H] = t.size;
  // blocchi: telefono (nell'ordine della colonna) e link
  let blocks = [];
  let changed = false;
  const load = (tav) => {
    blocks = [
      ...tav.phone.map((b) => ("html" in b ? { kind: "t", rect: b.rect || [0, 0, W, 100], html: b.html, edited: !!b.edited, _rect0: b.rect ? [...b.rect] : null } : { kind: "i", rect: b.rect })),
      ...(tav.links || []).map((l) => ({ kind: "l", rect: l.rect, href: l.href, label: l.label })),
    ];
  };
  load(t);
  let sel = null;
  const img = h("img", { src: data.preview, alt: "", draggable: "false" });
  const svg = h("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none" });
  const stage = h("div", { class: "stage" }, img, svg);
  const listBox = h("div", { class: "blk-list" });
  const phone = h("div", { class: "phone-preview" });
  const mark = () => { changed = true; saveBtn.disabled = false; };
  const phoneOrder = () => blocks.filter((b) => b.kind !== "l");

  const draw = () => {
    svg.innerHTML = "";
    blocks.forEach((b, i) => {
      const [x0, y0, x1, y1] = b.rect;
      const g = h("g", {});
      const r = h("rect", { class: `blk ${b.kind}${sel === b ? " is-selected" : ""}`, x: x0, y: y0, width: x1 - x0, height: y1 - y0 });
      r.addEventListener("pointerdown", (e) => startDrag(e, b, "move"));
      g.append(r);
      const num = b.kind === "l" ? "link" : String(phoneOrder().indexOf(b) + 1);
      g.append(h("text", { class: "blk-num", x: x0 + 12, y: y0 + 40 }, num));
      if (sel === b) {
        [[x0, y0, "tl"], [x1, y0, "tr"], [x0, y1, "bl"], [x1, y1, "br"]].forEach(([cx, cy, corner]) => {
          const hd = h("rect", { class: "handle", x: cx - 9, y: cy - 9, width: 18, height: 18 });
          hd.addEventListener("pointerdown", (e) => startDrag(e, b, corner));
          g.append(hd);
        });
      }
      svg.append(g);
    });
  };
  const startDrag = (e, b, mode) => {
    e.stopPropagation();
    e.preventDefault();
    sel = b;
    const p0 = svgPoint(svg, e);
    const r0 = [...b.rect];
    const move = (ev) => {
      const p = svgPoint(svg, ev);
      const dx = p.x - p0.x, dy = p.y - p0.y;
      let [x0, y0, x1, y1] = r0;
      if (mode === "move") { x0 += dx; x1 += dx; y0 += dy; y1 += dy; }
      if (mode.includes("l")) x0 = Math.min(x0 + dx, x1 - 20);
      if (mode.includes("r") && mode !== "move") x1 = Math.max(x1 + dx, x0 + 20);
      if (mode.includes("t")) y0 = Math.min(y0 + dy, y1 - 20);
      if (mode.includes("b")) y1 = Math.max(y1 + dy, y0 + 20);
      b.rect = [x0, y0, x1, y1].map(Math.round);
      draw();
    };
    const up = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); mark(); renderSide(); };
    addEventListener("pointermove", move);
    addEventListener("pointerup", up);
    draw();
    renderSide();
  };
  svg.addEventListener("pointerdown", () => { sel = null; draw(); renderSide(); });

  const renderPhone = () => {
    phone.innerHTML = "";
    const inner = 244;
    phoneOrder().forEach((b) => {
      if (b.kind === "t") {
        phone.append(h("div", { class: "ph-text", html: b.html || "<p style='color:#aaa'>(testo rigenerato al salvataggio)</p>" }));
      } else {
        const [x0, y0, x1, y1] = b.rect;
        const k = inner / (x1 - x0);
        phone.append(h("div", { class: "ph-img", style: {
          height: `${(y1 - y0) * k}px`, backgroundImage: `url("${data.preview}")`,
          backgroundSize: `${W * k}px ${H * k}px`, backgroundPosition: `${-x0 * k}px ${-y0 * k}px` } }));
      }
    });
  };

  const renderSide = () => {
    listBox.innerHTML = "";
    blocks.forEach((b) => {
      const n = b.kind === "l" ? "Link" : `${phoneOrder().indexOf(b) + 1}. ${b.kind === "t" ? "Testo" : "Ritaglio"}`;
      const item = h("div", { class: `blk-item ${b.kind}${sel === b ? " is-selected" : ""}`, onclick: () => { sel = b; draw(); renderSide(); } }, h("strong", {}, n));
      if (b.kind === "t") {
        if (sel === b) {
          item.append(
            h("div", { class: "row" }, h("label", { class: "row", style: { margin: 0 } },
              h("input", { type: "checkbox", checked: b.edited, onchange: (e) => { b.edited = e.target.checked; mark(); renderSide(); } }), " Testo scritto a mano")),
            b.edited
              ? h("textarea", { value: b.html, oninput: (e) => { b.html = e.target.value; mark(); renderPhone(); } })
              : h("div", { class: "hint" }, "Il testo viene preso dalle scritte della tavola dentro il riquadro: spostalo o allargalo e al salvataggio si aggiorna."));
        }
        item.append(h("div", { class: "html-preview", html: b.html || "" }));
      }
      if (b.kind === "l" && sel === b) {
        item.append(
          h("div", { class: "row" }, h("input", { placeholder: "https://…", value: b.href || "", oninput: (e) => { b.href = e.target.value; mark(); } })),
          h("div", { class: "row" }, h("input", { placeholder: "Descrizione (per l'accessibilità)", value: b.label || "", oninput: (e) => { b.label = e.target.value; mark(); } })));
      }
      listBox.append(item);
    });
    renderPhone();
  };

  const add = (kind) => {
    const b = { kind, rect: [W / 2 - 200, H / 2 - 150, W / 2 + 200, H / 2 + 150].map(Math.round) };
    if (kind === "t") Object.assign(b, { html: "", edited: false, _rect0: null });
    if (kind === "l") Object.assign(b, { rect: [W / 2 - 70, H / 2 - 70, W / 2 + 70, H / 2 + 70], href: "", label: "" });
    blocks.splice(kind === "l" ? blocks.length : phoneOrder().length, 0, b);
    sel = b; mark(); draw(); renderSide();
  };
  const moveSel = (d) => {
    if (!sel || sel.kind === "l") return;
    const order = phoneOrder();
    const i = order.indexOf(sel), j = i + d;
    if (j < 0 || j >= order.length) return;
    const bi = blocks.indexOf(order[i]), bj = blocks.indexOf(order[j]);
    [blocks[bi], blocks[bj]] = [blocks[bj], blocks[bi]];
    mark(); draw(); renderSide();
  };
  const save = async () => {
    const body = {
      phone: phoneOrder().map((b) => (b.kind === "t" ? { kind: "t", rect: b.rect, html: b.html, edited: b.edited, _rect0: b._rect0 } : { rect: b.rect })),
      links: blocks.filter((b) => b.kind === "l").map((b) => ({ rect: b.rect, href: b.href, label: b.label })),
    };
    if (blocks.some((b) => b.kind === "l" && !b.href)) return toast("Un link non ha l'indirizzo", true);
    const r = await run(() => api("PUT", `/projects/${pid}/tavole/${tid}`, body), "Salvo…");
    if (r) { load(r.tavola); sel = null; changed = false; saveBtn.disabled = true; draw(); renderSide(); toast("Tavola salvata"); }
  };
  const saveBtn = h("button", { class: "btn btn-primary", type: "button", disabled: true, onclick: save }, "Salva");
  const isPdf = t.background.toLowerCase().endsWith(".pdf");

  const toolbar = h("div", { class: "toolbar" },
    h("button", { class: "btn btn-small", type: "button", onclick: () => add("i") }, "+ Ritaglio"),
    h("button", { class: "btn btn-small", type: "button", onclick: () => add("t") }, "+ Testo"),
    h("button", { class: "btn btn-small", type: "button", onclick: () => add("l") }, "+ Link"),
    h("button", { class: "btn btn-small", type: "button", onclick: () => moveSel(-1) }, "↑ Prima"),
    h("button", { class: "btn btn-small", type: "button", onclick: () => moveSel(1) }, "↓ Dopo"),
    h("button", { class: "btn btn-small btn-danger", type: "button", onclick: () => { if (sel) { blocks.splice(blocks.indexOf(sel), 1); sel = null; mark(); draw(); renderSide(); } } }, "Elimina"),
    h("button", { class: "btn btn-small", type: "button", onclick: () => { blocks = [{ kind: "i", rect: [0, 0, W, H] }, ...blocks.filter((b) => b.kind === "l")]; sel = null; mark(); draw(); renderSide(); } }, "Tutta intera"),
    isPdf ? h("button", { class: "btn btn-small", type: "button", onclick: async () => {
      if (!confirm("Sostituire la versione per telefono con quella proposta automaticamente?")) return;
      const r = await run(() => api("POST", `/projects/${pid}/tavole/${tid}/auto`), "Analizzo la tavola…");
      if (r) { load(r.tavola); sel = null; changed = false; saveBtn.disabled = true; draw(); renderSide(); }
    } }, "Proposta automatica") : null);

  openDialog({
    title: `Tavola ${tid} — versione per telefono e link`, wide: true,
    body: h("div", { class: "editor" },
      h("div", { style: { display: "flex", flexDirection: "column", minHeight: 0 } }, toolbar,
        h("p", { class: "hint", style: { margin: "0 0 8px" } }, "Su telefono la tavola diventa una colonna: i riquadri numerati, in quest'ordine. Arancione = ritaglio dell'immagine, blu = testo, verde = link cliccabile. Trascina per spostare, gli angoli per ridimensionare."),
        h("div", { class: "editor-canvas" }, stage)),
      h("div", { class: "editor-side" }, listBox, h("h3", {}, "Anteprima telefono"), phone)),
    foot: [saveBtn],
    onClose: () => { if (changed && confirm("Salvare le modifiche alla tavola?")) save().then(done); else done(); },
  });
  draw();
  renderSide();
}

// =====================================================================
// Stanza: zone cliccabili e nuove immagini
// =====================================================================
async function viewRoom(focus) {
  const data = await run(() => api("GET", "/room"), "Carico la stanza…");
  if (!data) return;
  await refreshStatus();
  let which = "desktop";
  const zones = clone(data.zones); // [{project, item, name, zone}]
  let sel = zones.find((z) => z.project === focus && !z.item) || null;
  let drawing = null; // punti in corso di disegno
  let proposal = null; // risultato dell'analisi di una nuova immagine
  const pending = { desktop: [], phone: [], ...clone(data.pending || {}) }; // aree in attesa di un progetto
  const pend = () => pending[which];
  const dirtyZones = new Set();
  const saveZones = () => api("PUT", "/room/zones", {
    zones: [...dirtyZones].map((x) => ({ project: x.project, item: x.item, zone: x.zone })),
    pending: Object.fromEntries(Object.entries(pending).map(([k, list]) => [k, list.map(({ points, area, date }) => ({ points, area, date }))])),
  }).then(() => dirtyZones.clear());
  const markDirty = (z) => { if (z) dirtyZones.add(z); setDirty(true, saveZones); };

  // cosa si può collegare a un'area: un progetto senza elementi o un elemento di una collezione
  // (in una collezione si clicca sui singoli elementi, non sul progetto)
  const hasItems = (z) => !z.item && zones.some((x) => x.project === z.project && x.item);
  const needsZone = (z) => !hasItems(z) && !pts(z);
  const fullName = (z) => (z.item ? `${zones.find((x) => x.project === z.project && !x.item)?.name} › ${z.name}` : z.name);
  // un solo oggetto senza zona e una sola area libera: l'abbinamento è ovvio e viene proposto (resta da confermare)
  const autoPick = (areas) => {
    const free = zones.filter(needsZone);
    if (areas.length === 1 && !areas[0].assign && free.length === 1) { areas[0].assign = free[0]; areas[0].auto = true; }
  };
  const targetSelect = (area, extra) => {
    const without = zones.map((z, j) => [z, j]).filter(([z]) => needsZone(z));
    const withZone = zones.map((z, j) => [z, j]).filter(([z]) => !needsZone(z) && (!hasItems(z) || pts(z)));
    const opt = ([z, j]) => h("option", { value: j, selected: area.assign === z }, fullName(z));
    return h("select", {
      class: area.auto ? "auto-picked" : "",
      onchange: (e) => {
        const v = e.target.value;
        area.auto = false;
        area.assign = /^\d+$/.test(v) ? zones[+v] : null;
        area.keep = v === "wait";
        renderSide();
      },
    }, extra,
    without.length ? h("optgroup", { label: `Senza zona sul ${SIDE_NAME[which]}` }, without.map(opt)) : null,
    withZone.length ? h("optgroup", { label: "Hanno già una zona (verrebbe sostituita)" }, withZone.map(opt)) : null);
  };
  const autoNote = (area) => (area.auto ? h("span", { class: "auto-note" }, "Scelto in automatico: è l'unico oggetto senza zona. Controlla prima di confermare.") : null);
  const picked = new Set(); // lati per cui la proposta automatica sulle aree in attesa è già stata fatta

  const canvas = h("div", { class: "editor-canvas" });
  const side = h("div", { class: "editor-side" });
  const tabs = h("div", { class: "tabs" });
  const fileIn = h("input", { type: "file", accept: "image/*", hidden: true, onchange: () => uploadNew() });

  const roomOf = () => (proposal ? { src: proposal.preview, width: proposal.width, height: proposal.height } : data.room[which]);
  const pts = (z) => z.zone?.[which];

  const render = () => {
    if (!proposal && !picked.has(which)) { autoPick(pend()); picked.add(which); }
    tabs.innerHTML = "";
    [["desktop", "Computer"], ["phone", "Telefono"]].forEach(([k, l]) => tabs.append(h("button", {
      type: "button", class: which === k ? "is-active" : "", disabled: !!proposal,
      onclick: () => { which = k; drawing = null; render(); } }, l)));
    renderCanvas();
    renderSide();
  };

  let svg;
  const renderCanvas = () => {
    const room = roomOf();
    canvas.innerHTML = "";
    svg = h("svg", { viewBox: `0 0 ${room.width} ${room.height}`, preserveAspectRatio: "none" });
    const stage = h("div", { class: "stage" }, h("img", { src: room.src, alt: "", draggable: "false" }), svg);
    canvas.append(stage);
    drawShapes();
    svg.addEventListener("pointerdown", (e) => {
      if (!drawing) return;
      const p = svgPoint(svg, e);
      const first = drawing[0];
      const close = first && drawing.length >= 3 && Math.hypot(p.x - first[0], p.y - first[1]) < room.width / 120;
      if (close) return finishDrawing();
      drawing.push([Math.round(p.x), Math.round(p.y)]);
      drawShapes();
    });
  };

  const polyEl = (points, cls, onclick) => {
    const el = h("polygon", { class: cls, points: points.map((p) => p.join(",")).join(" ") });
    if (onclick) el.addEventListener("pointerdown", (e) => { if (drawing) return; e.stopPropagation(); onclick(); });
    return el;
  };

  const vertices = (points, onchange) => {
    const g = h("g");
    const r = roomOf().width / 260;
    points.forEach((pt, i) => {
      const c = h("circle", { class: "vertex", cx: pt[0], cy: pt[1], r });
      c.addEventListener("pointerdown", (e) => {
        e.stopPropagation();
        if (e.altKey || e.button === 2) { if (points.length > 3) { points.splice(i, 1); onchange(); drawShapes(); } return; }
        const move = (ev) => { const p = svgPoint(svg, ev); pt[0] = Math.round(p.x); pt[1] = Math.round(p.y); drawShapes(); };
        const up = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); onchange(); };
        addEventListener("pointermove", move);
        addEventListener("pointerup", up);
      });
      c.addEventListener("contextmenu", (e) => e.preventDefault());
      g.append(c);
      // punto a metà del lato: trascinandolo si aggiunge un vertice
      const nx = points[(i + 1) % points.length];
      const m = h("circle", { class: "vertex", cx: (pt[0] + nx[0]) / 2, cy: (pt[1] + nx[1]) / 2, r: r * 0.6, style: { opacity: 0.6 } });
      m.addEventListener("pointerdown", (e) => {
        e.stopPropagation();
        const np = [Math.round((pt[0] + nx[0]) / 2), Math.round((pt[1] + nx[1]) / 2)];
        points.splice(i + 1, 0, np);
        const move = (ev) => { const p = svgPoint(svg, ev); np[0] = Math.round(p.x); np[1] = Math.round(p.y); drawShapes(); };
        const up = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", up); onchange(); };
        addEventListener("pointermove", move);
        addEventListener("pointerup", up);
        drawShapes();
      });
      g.append(m);
    });
    return g;
  };

  const drawShapes = () => {
    svg.innerHTML = "";
    if (proposal) {
      proposal.proposals.forEach((pr) => {
        svg.append(polyEl(pr.points, "zone-poly proposal" + (sel === pr ? " is-selected" : ""), () => { sel = pr; render(); }));
      });
      if (sel && proposal.proposals.includes(sel)) svg.append(vertices(sel.points, () => {}));
    } else {
      zones.forEach((z) => { if (pts(z)) svg.append(polyEl(pts(z), "zone-poly" + (sel === z ? " is-selected" : ""), () => { sel = z; drawing = null; render(); })); });
      pend().forEach((a) => svg.append(polyEl(a.points, "zone-poly pending" + (sel === a ? " is-selected" : ""), () => { sel = a; drawing = null; render(); })));
      if (sel && pend().includes(sel) && !drawing) svg.append(vertices(sel.points, () => markDirty()));
      else if (sel && pts(sel) && !drawing) svg.append(vertices(pts(sel), () => markDirty(sel)));
    }
    if (drawing?.length) {
      svg.append(h("polygon", { class: "zone-poly is-selected", points: drawing.map((p) => p.join(",")).join(" ") }));
      svg.append(vertices(drawing, () => {}));
    }
  };

  const finishDrawing = () => {
    if (!drawing || drawing.length < 3) return toast("Servono almeno 3 punti", true);
    if (proposal) { sel.points = drawing; }
    else if (pend().includes(sel)) { sel.points = drawing; markDirty(); }
    else {
      sel.zone = sel.zone || {};
      if (!sel.item && !sel.zone.label) sel.zone.label = sel.name;
      sel.zone[which] = drawing;
      markDirty(sel);
    }
    drawing = null;
    render();
  };
  addEventListener("keydown", function onKey(e) {
    if (!document.body.contains(canvas)) return removeEventListener("keydown", onKey);
    if (e.key === "Enter" && drawing) finishDrawing();
    if (e.key === "Escape" && drawing) { drawing = null; render(); }
  });

  const renderSide = () => {
    side.innerHTML = "";
    if (proposal) return renderProposalSide();
    side.append(h("p", { class: "hint", style: { margin: 0 } },
      "Scegli un progetto, poi trascina i punti bianchi. Trascina i punti piccoli (a metà dei lati) per aggiungerne uno; Alt+clic su un punto per toglierlo. «Ridisegna»: clicca i punti uno dopo l'altro, Invio per chiudere."));
    if (pend().length) side.append(pendingBox());
    const listEl = h("div", { class: "zone-list" });
    zones.forEach((z) => {
      const badge = pts(z) ? h("span", { class: "badge ok" }, "✓") : needsZone(z) ? h("span", { class: "badge warn" }, "senza zona") : null;
      listEl.append(h("div", { class: "zone-item" + (z.item ? " child" : "") + (sel === z ? " is-selected" : ""), onclick: () => { sel = z; drawing = null; render(); } },
        h("span", {}, z.name), badge));
    });
    side.append(listEl);
    if (sel) {
      side.append(h("div", { class: "panel", style: { marginBottom: 0 } },
        h("h3", {}, sel.name),
        !sel.item ? field("Etichetta al passaggio del mouse", h("input", { value: sel.zone?.label || "", placeholder: sel.name, oninput: (e) => { sel.zone = sel.zone || {}; sel.zone.label = e.target.value; markDirty(sel); } }),
          "Es. «Modello in scala 1:20»: il nome dell'oggetto nella stanza.") : null,
        h("div", { class: "row" },
          h("button", { class: "btn btn-small", type: "button", onclick: () => { drawing = []; drawShapes(); toast("Clicca i punti del contorno, Invio per chiudere"); } }, "Ridisegna"),
          pts(sel) ? h("button", { class: "btn btn-small btn-danger", type: "button", onclick: () => { delete sel.zone[which]; markDirty(sel); render(); } }, "Togli zona") : null)));
    }
  };

  const pendingBox = () => {
    const box = h("div", { class: "pending-box" },
      h("h3", {}, `In attesa di un progetto (${pend().length})`),
      h("p", { class: "hint" }, "Aree trovate cambiando l'immagine e non ancora collegate, es. l'oggetto di un progetto aggiunto dopo. Scegli il progetto e premi «Collega»; prima puoi correggere i punti."));
    pend().forEach((a, i) => box.append(h("div", {
      class: "zone-item" + (sel === a ? " is-selected" : ""), style: { flexDirection: "column", alignItems: "stretch" },
      onclick: (e) => { if (e.target.closest("select, button")) return; sel = a; drawing = null; render(); },
    },
    h("strong", {}, `Area ${i + 1}`, h("span", { class: "muted" }, a.date ? ` · dal ${a.date.split("-").reverse().join("/")}` : "")),
    targetSelect(a, h("option", { value: "", selected: !a.assign }, "Scegli il progetto…")),
    autoNote(a),
    h("div", { class: "row" },
      h("button", { class: "btn btn-small btn-primary", type: "button", onclick: () => link(a) }, "Collega"),
      h("button", { class: "btn btn-small btn-danger", type: "button", onclick: () => discard(a) }, "Scarta")))));
    return box;
  };
  const link = (a) => {
    const z = a.assign;
    if (!z) return toast("Scegli prima il progetto", true);
    if (pts(z) && !confirm(`«${fullName(z)}» ha già una zona sul ${SIDE_NAME[which]}: sostituirla con questa?`)) return;
    z.zone = z.zone || {};
    if (!z.item && !z.zone.label) z.zone.label = z.name;
    z.zone[which] = a.points;
    pending[which] = pend().filter((x) => x !== a);
    autoPick(pend()); // se ora resta un'area sola e un oggetto solo, si propone anche quello
    sel = z;
    markDirty(z);
    toast(`Zona collegata a «${fullName(z)}»: ricordati di salvare`);
    render();
  };
  const discard = (a) => {
    pending[which] = pend().filter((x) => x !== a);
    sel = null;
    markDirty();
    render();
  };

  // ---- nuova immagine della stanza ----
  const uploadNew = async () => {
    if (!fileIn.files[0]) return;
    await saveNow();
    const fd = new FormData();
    fd.append("file", fileIn.files[0]);
    fileIn.value = "";
    const r = await run(() => api("POST", `/room/${which}`, fd), "Confronto la nuova immagine con quella attuale…");
    if (!r) return;
    proposal = r;
    // zone esistenti con un poligono per questa immagine, nello stesso ordine usato dal server
    const existing = zones.filter((z) => pts(z));
    proposal.proposals.forEach((pr) => { pr.assign = pr.overlaps.length ? existing[pr.overlaps[0]] : null; pr.keep = !pr.assign; });
    autoPick(proposal.proposals.filter((pr) => !pr.assign));
    sel = proposal.proposals[0] || null;
    render();
  };

  const renderProposalSide = () => {
    side.append(
      h("h3", {}, "Nuova immagine: cosa è cambiato"),
      proposal.warning ? h("div", { class: "problems", style: { borderColor: "#e0a100", background: "#fff8e6" } }, proposal.warning) : null,
      h("p", { class: "hint", style: { margin: 0 } }, `Differenze trovate sul ${proposal.changed}% dell'immagine. In blu le aree cambiate: per ognuna scegli a quale progetto appartiene. Se il progetto non c'è ancora lasciala «in attesa»: la ritrovi qui quando lo aggiungi. Puoi correggere i punti; «Ridisegna» per tracciarla a mano.`));
    proposal.proposals.forEach((pr, i) => {
      const select = targetSelect(pr, [
        h("option", { value: "wait", selected: !pr.assign && pr.keep }, "In attesa (il progetto lo aggiungo dopo)"),
        h("option", { value: "", selected: !pr.assign && !pr.keep }, "Ignora (non è un oggetto)")]);
      side.append(h("div", { class: "zone-item" + (sel === pr ? " is-selected" : ""), style: { flexDirection: "column", alignItems: "stretch" },
        onclick: (e) => { if (e.target.closest("select")) return; sel = pr; renderSide(); drawShapes(); } },
      h("strong", {}, `Area ${i + 1}`, h("span", { class: "muted" }, ` · ${pr.area}% dell'immagine`)), select, autoNote(pr)));
    });
    if (!proposal.proposals.length) side.append(h("div", { class: "empty" }, "Nessuna differenza evidente: puoi applicare l'immagine e sistemare le zone a mano."));
    side.append(h("div", { class: "row" },
      sel ? h("button", { class: "btn btn-small", type: "button", onclick: () => { drawing = []; drawShapes(); } }, "Ridisegna l'area") : null),
      h("div", { class: "row" },
        h("button", { class: "btn btn-primary", type: "button", onclick: applyNew }, "Usa la nuova immagine"),
        h("button", { class: "btn", type: "button", onclick: () => { proposal = null; sel = null; render(); } }, "Annulla")));
  };

  const applyNew = async () => {
    const assigned = proposal.proposals.filter((pr) => pr.assign);
    const seen = new Set();
    for (const pr of assigned) { if (seen.has(pr.assign)) return toast(`«${pr.assign.name}» è assegnato a due aree`, true); seen.add(pr.assign); }
    const out = assigned.map((pr) => {
      const zone = clone(pr.assign.zone || {});
      if (!pr.assign.item && !zone.label) zone.label = pr.assign.name;
      zone[which] = pr.points;
      return { project: pr.assign.project, item: pr.assign.item, zone };
    });
    const waiting = proposal.proposals.filter((pr) => !pr.assign && pr.keep).map((pr) => ({ points: pr.points, area: pr.area }));
    const r = await run(() => api("POST", `/room/${which}/apply`, { upload: proposal.upload, transform: proposal.transform, zones: out, pending: waiting }), "Salvo la nuova stanza…");
    if (r) { toast("Stanza aggiornata"); setDirty(false); main.innerHTML = ""; viewRoom(); }
  };

  main.append(
    h("div", { class: "head" }, h("h1", {}, "Stanza"), tabs,
      h("button", { class: "btn", type: "button", onclick: () => fileIn.click() }, "Carica nuova immagine…"), fileIn),
    h("div", { class: "editor", style: { height: "calc(100vh - 140px)" } }, canvas, side));
  render();
}

// =====================================================================
// About
// =====================================================================
async function viewAbout() {
  await refreshStatus();
  const a = clone(S.state.site.about);
  const dirty = () => setDirty(true, () => api("PUT", "/site", { about: a }));
  const reload = async () => { await saveNow(); main.innerHTML = ""; viewAbout(); };
  const upload = (kind, index) => h("input", { type: "file", accept: "image/*", hidden: true, onchange: async (e) => {
    if (!e.target.files[0]) return;
    await saveNow();
    const fd = new FormData();
    fd.append("file", e.target.files[0]);
    if (await run(() => api("POST", `/about/image?kind=${kind}&index=${index}`, fd), "Carico…")) reload();
  } });

  const photoIn = upload("photo", 0);
  const contacts = h("div");
  const renderContacts = () => {
    contacts.innerHTML = "";
    a.contacts.forEach((c, i) => contacts.append(h("div", { class: "row" },
      h("select", { class: "narrow", onchange: (e) => { c.type = e.target.value; dirty(); } },
        [["email", "Email"], ["phone", "Telefono"], ["instagram", "Instagram"], ["link", "Link"]].map(([v, l]) => h("option", { value: v, selected: c.type === v }, l))),
      h("input", { class: "narrow", value: c.label, placeholder: "Etichetta", oninput: (e) => { c.label = e.target.value; dirty(); } }),
      h("input", { value: c.value, placeholder: "Valore (vuoto = non mostrato)", oninput: (e) => { c.value = e.target.value; dirty(); } }),
      h("button", { class: "btn btn-icon btn-danger", type: "button", onclick: () => { a.contacts.splice(i, 1); dirty(); renderContacts(); } }, "✕"))));
    contacts.append(h("button", { class: "btn btn-small", type: "button", onclick: () => { a.contacts.push({ type: "link", label: "", value: "" }); renderContacts(); } }, "+ Contatto"));
  };
  renderContacts();

  const skills = h("div");
  const renderSkills = () => {
    skills.innerHTML = "";
    a.softSkills.forEach((s, i) => {
      const up = upload("skill", i);
      skills.append(h("div", { class: "row" },
        h("div", { style: { width: "44px", height: "44px", flex: "none", background: s.icon ? `url("/studio/api/file/about/${s.icon}") center / contain no-repeat` : "#eee", borderRadius: "6px" } }),
        h("input", { value: s.text, oninput: (e) => { s.text = e.target.value; dirty(); } }),
        h("button", { class: "btn btn-small", type: "button", onclick: () => up.click() }, "Icona"), up,
        h("button", { class: "btn btn-icon", type: "button", onclick: () => { if (i) { [a.softSkills[i - 1], a.softSkills[i]] = [a.softSkills[i], a.softSkills[i - 1]]; dirty(); renderSkills(); } } }, "↑"),
        h("button", { class: "btn btn-icon btn-danger", type: "button", onclick: () => { a.softSkills.splice(i, 1); dirty(); renderSkills(); } }, "✕")));
    });
    skills.append(h("button", { class: "btn btn-small", type: "button", onclick: async () => { a.softSkills.push({ text: "Nuova skill" }); dirty(); renderSkills(); } }, "+ Soft skill"));
  };
  renderSkills();

  main.append(
    h("div", { class: "head" }, h("h1", {}, "About"),
      h("button", { class: "btn", type: "button", onclick: () => preview("/about/") }, "Vedi nell'anteprima")),
    h("div", { class: "panel" },
      h("div", { class: "img-slot" },
        h("div", { class: "thumb", style: { backgroundImage: `url("/studio/api/file/about/${a.photo}?t=${Date.now()}")` } }),
        h("div", {}, h("h3", {}, "Foto"), h("button", { class: "btn btn-small", type: "button", onclick: () => photoIn.click() }, "Sostituisci"), photoIn))),
    h("div", { class: "panel" }, h("h2", {}, "Testi"),
      field("Presentazione", h("textarea", { class: "tall", value: paras(a.bio), oninput: (e) => { a.bio = unparas(e.target.value); dirty(); } }), "Paragrafi separati da una riga vuota, **grassetto**."),
      field("Formazione", h("textarea", { value: a.education.join("\n"), oninput: (e) => { a.education = lines(e.target.value); dirty(); } }), "Una voce per riga, **grassetto**."),
      field("Software", h("input", { value: a.software.join(", "), oninput: (e) => { a.software = list(e.target.value); dirty(); } }), "Separati da virgole.")),
    h("div", { class: "panel" }, h("h2", {}, "Soft skills"), skills),
    h("div", { class: "panel" }, h("h2", {}, "Contatti"),
      field("Email principale", h("input", { type: "email", value: a.email, oninput: (e) => { a.email = e.target.value; dirty(); } }), "Usata nel box dei progetti riservati e per Google."),
      contacts));
}

// =====================================================================
// Impostazioni
// =====================================================================
async function viewSettings() {
  await refreshStatus();
  const s = clone(S.state.site);
  const seo = s.seo;
  const dirty = () => setDirty(true, () => api("PUT", "/site", { name: s.name, domain: s.domain, roomAlt: s.roomAlt, seo }));
  const inp = (obj, key, attrs = {}) => h(attrs.textarea ? "textarea" : "input", { value: obj[key] || "", oninput: (e) => { obj[key] = e.target.value; dirty(); } });
  const personIn = h("textarea", { class: "tall", value: JSON.stringify(seo.person || {}, null, 2), oninput: (e) => {
    try { seo.person = JSON.parse(e.target.value); personIn.style.borderColor = ""; dirty(); } catch { personIn.style.borderColor = "var(--bad)"; }
  } });
  main.append(
    h("div", { class: "head" }, h("h1", {}, "Impostazioni")),
    h("div", { class: "panel" }, h("h2", {}, "Sito"),
      field("Nome", inp(s, "name"), "In alto a sinistra, nella copertina e nei titoli."),
      field("Dominio", inp(s, "domain"), "Indirizzo del sito online, senza la barra finale."),
      field("Descrizione della stanza", inp(s, "roomAlt"), "Per chi non vede l'immagine (lettori di schermo) e per Google.")),
    h("div", { class: "panel" }, h("h2", {}, "Google e anteprime social"),
      field("Titolo della home", inp(seo, "homeTitle")),
      field("Descrizione della home", inp(seo, "homeDescription", { textarea: true }), "Quella che Google mostra sotto il titolo: meglio sotto i 160 caratteri."),
      field("Titolo principale (nascosto, per Google)", inp(seo, "headline")),
      field("Sottotitolo dell'About", inp(seo, "tagline")),
      field("Titolo della pagina About", inp(seo, "aboutTitle")),
      field("Descrizione della pagina About", inp(seo, "aboutDescription", { textarea: true }), "{bio} viene sostituito dal primo paragrafo della presentazione.")),
    h("div", { class: "panel" }, h("h2", {}, "Dati strutturati della persona (avanzato)"),
      h("p", { class: "hint" }, "Informazioni per Google (nome, città, scuole…) in formato JSON. Se il bordo diventa rosso il testo non è valido e non viene salvato."),
      personIn));
}

// =====================================================================
// Anteprima e pubblicazione
// =====================================================================
async function preview(path = "/") {
  await saveNow();
  const r = await run(() => api("POST", "/build"), "Genero l'anteprima del sito…");
  if (!r) return;
  if (!r.ok) {
    openDialog({ title: "Prima di vedere l'anteprima", body: problemsBox(r.problems, "Ci sono dei problemi nei contenuti:") });
    return;
  }
  refreshStatus();
  window.open(path, "portfolio-preview");
}

async function publishFlow() {
  await saveNow();
  await refreshStatus();
  const g = S.state.git;
  const go = async () => {
    const r = await run(() => api("POST", "/publish"), "Genero il sito e pubblico… (può volerci un minuto)");
    if (!r) return;
    refreshStatus();
    const log = r.log?.length ? h("details", {}, h("summary", {}, "Dettagli tecnici"), h("div", { class: "log" }, r.log.join("\n"))) : null;
    openDialog({
      title: r.ok ? (r.nothing ? "Niente da pubblicare" : "Fatto") : "Pubblicazione non riuscita",
      body: h("div", {}, r.problems ? problemsBox(r.problems, "Il sito non è stato pubblicato. Da sistemare:") : h("p", {}, r.message || r.error), log),
    });
  };
  openDialog({
    title: "Pubblica il sito",
    body: h("div", {},
      h("p", {}, "Genero il sito con le modifiche, lo salvo su GitHub (commit «Nuovo upload») e Cloudflare lo mette online in un paio di minuti."),
      g.live ? null : h("div", { class: "problems" }, `Attenzione: stai lavorando sul branch «${g.branch}», non su main. Il sito online non cambierà.`),
      h("p", { class: "muted" }, g.changes ? `${g.changes} file modificati.` : "Non risultano modifiche dall'ultima pubblicazione.")),
    foot: [h("button", { class: "btn btn-primary", type: "button", onclick: go }, "Pubblica")],
  });
}

$("#preview-btn").addEventListener("click", () => preview("/"));
$("#publish-btn").addEventListener("click", publishFlow);
if (!location.hash) history.replaceState(null, "", "#/progetti");
currentHash = location.hash;
route();
