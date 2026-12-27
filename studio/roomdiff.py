"""Confronto tra la stanza attuale e una nuova versione: trova gli oggetti nuovi o cambiati e ne propone il contorno.

1. Allineamento: se l'inquadratura è cambiata (immagine spostata, ingrandita, di altre dimensioni) i punti in comune
   tra le due immagini (ORB) danno la trasformazione da vecchia a nuova; serve anche a spostare le zone esistenti.
2. Differenza: le due immagini allineate vengono confrontate nello spazio colore Lab, dopo una sfocatura che toglie il
   rumore della compressione; le aree con differenza alta, ripulite, sono i candidati.
3. Contorno: per ogni area, GrabCut (segmentazione per colori) separa l'oggetto dallo sfondo intorno, così le ombre e i
   riflessi sul pavimento restano fuori il più possibile; il contorno viene semplificato in un poligono con pochi punti.

Il risultato è una proposta: nello studio si controlla, si correggono i punti e si assegna al progetto giusto.
"""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image

MAX_SIDE = 1600  # le analisi si fanno su una versione ridotta (veloce); i punti tornano poi in scala piena


def to_cv(im: Image.Image) -> np.ndarray:
    return cv2.cvtColor(np.asarray(im.convert("RGB")), cv2.COLOR_RGB2BGR)


def analyze(old: Image.Image, new: Image.Image, zones: list[list] | None = None) -> dict:
    A, B = to_cv(old), to_cv(new)
    k = min(1.0, MAX_SIDE / max(B.shape[:2]))
    a_small = cv2.resize(A, None, fx=k * B.shape[1] / A.shape[1], fy=k * B.shape[0] / A.shape[0], interpolation=cv2.INTER_AREA) \
        if A.shape[:2] != B.shape[:2] else cv2.resize(A, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    b_small = cv2.resize(B, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    # scala tra vecchia (pixel originali) e vecchia ridotta
    sx_old, sy_old = a_small.shape[1] / A.shape[1], a_small.shape[0] / A.shape[0]

    H_small, inliers = align(a_small, b_small)
    identity = H_small is None or is_identity(H_small, b_small.shape)
    if identity:
        H_small = np.eye(3)
    warped = cv2.warpPerspective(a_small, H_small, (b_small.shape[1], b_small.shape[0]))
    valid = cv2.warpPerspective(np.full(a_small.shape[:2], 255, np.uint8), H_small, (b_small.shape[1], b_small.shape[0]))
    valid = cv2.erode(valid, np.ones((7, 7), np.uint8))

    mask, score = difference_mask(warped, b_small, valid)
    changed = float((mask > 0).sum()) / float((valid > 0).sum() or 1)

    # trasformazione in pixel originali: vecchia (piena) → nuova (piena)
    S_old = np.diag([sx_old, sy_old, 1.0])
    S_new_inv = np.diag([1 / k, 1 / k, 1.0])
    H_full = S_new_inv @ H_small @ S_old

    proposals = []
    n, labels = group(mask, reach=max(6, round(b_small.shape[1] * 0.012)))
    min_area = b_small.shape[0] * b_small.shape[1] * 0.0008
    for i in range(1, n):
        area = int((labels == i).sum())
        if area < min_area:
            continue
        x, y, w, h = cv2.boundingRect((labels == i).astype(np.uint8))
        if min(w, h) < 0.008 * max(b_small.shape[:2]):
            continue  # striscia sottile (di solito sul bordo, dopo l'allineamento): non è un oggetto
        # forza = differenza nelle parti più cambiate (la media si abbassa per le parti simili incluse dalla soglia bassa)
        strength = float(np.percentile(score[labels == i], 90))
        if strength < 24 and area < min_area * 10:
            continue  # differenza debole e piccola: rumore (compressione, ricampionamento)
        region = (labels == i).astype(np.uint8) * 255
        refined = refine(b_small, region)
        poly = polygon(refined if refined is not None else region)
        if poly is None:
            continue
        pts = [[round(px / k), round(py / k)] for px, py in poly]
        proposals.append({
            "points": pts,
            "area": round(float(area) / (b_small.shape[0] * b_small.shape[1]) * 100, 2),
            "strength": round(strength, 1),
        })
    proposals.sort(key=lambda p: -p["area"])
    proposals = proposals[:12]

    # zone esistenti (già spostate nella nuova inquadratura) toccate da ogni proposta
    moved = [transform_points(z, H_full.tolist()) for z in zones or []] if not identity else (zones or [])
    for p in proposals:
        p["overlaps"] = [j for j, z in enumerate(moved) if iou(p["points"], z, B.shape) > 0.2]

    return {
        "transform": None if identity else H_full.tolist(),
        "aligned": bool(identity or inliers >= 12),
        "matches": int(inliers),
        "changed": round(changed * 100, 1),
        "warning": warning(changed, identity, inliers, A.shape, B.shape),
        "proposals": proposals,
    }


def align(a: np.ndarray, b: np.ndarray):
    """Omografia da a a b con punti ORB e RANSAC; None se non si trova."""
    ga, gb = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY), cv2.cvtColor(b, cv2.COLOR_BGR2GRAY)
    orb = cv2.ORB_create(5000)
    ka, da = orb.detectAndCompute(ga, None)
    kb, db = orb.detectAndCompute(gb, None)
    if da is None or db is None or len(ka) < 20 or len(kb) < 20:
        return None, 0
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
    pairs = matcher.knnMatch(da, db, k=2)
    good = [m for m, *rest in pairs if rest and m.distance < 0.75 * rest[0].distance]
    if len(good) < 20:
        return None, len(good)
    src = np.float32([ka[m.queryIdx].pt for m in good])
    dst = np.float32([kb[m.trainIdx].pt for m in good])
    H, inl = cv2.findHomography(src, dst, cv2.RANSAC, 3.0)
    return H, int(inl.sum()) if inl is not None else 0


def is_identity(H: np.ndarray, shape, tol=1.5) -> bool:
    h, w = shape[:2]
    corners = np.float32([[0, 0], [w, 0], [w, h], [0, h]]).reshape(-1, 1, 2)
    moved = cv2.perspectiveTransform(corners, H)
    return float(np.abs(moved - corners).max()) < tol


def difference_mask(a: np.ndarray, b: np.ndarray, valid: np.ndarray):
    la = cv2.cvtColor(cv2.GaussianBlur(a, (5, 5), 0), cv2.COLOR_BGR2LAB).astype(np.float32)
    lb = cv2.cvtColor(cv2.GaussianBlur(b, (5, 5), 0), cv2.COLOR_BGR2LAB).astype(np.float32)
    # luce o colore cambiati un po' su tutta l'immagine (nuovo render, altra esportazione): si compensano, così
    # resta solo la differenza locale. La mediana non risente degli oggetti cambiati, che sono una piccola parte.
    if (valid > 0).any():
        for c in range(3):
            la[..., c] += float(np.median(lb[..., c][valid > 0] - la[..., c][valid > 0]))
    # la luminosità conta meno del colore: un'ombra cambia soprattutto L, un oggetto anche a e b
    d = np.sqrt(0.5 * (la[..., 0] - lb[..., 0]) ** 2 + (la[..., 1] - lb[..., 1]) ** 2 + (la[..., 2] - lb[..., 2]) ** 2)
    d[valid == 0] = 0
    # soglia doppia: le aree molto diverse (almeno 18, o di più se tutta l'immagine è cambiata un po' per luce o
    # compressione) fanno da seme; poi ci si allarga alle aree attaccate che sono diverse anche solo un po'
    # (le parti dell'oggetto nuovo con colori simili a ciò che c'era prima)
    base = float(np.percentile(d[valid > 0], 90)) if (valid > 0).any() else 0
    high = max(18.0, base * 1.8)
    low = max(7.0, base * 1.2)
    seeds = (d > high).astype(np.uint8) * 255
    seeds = cv2.morphologyEx(seeds, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    weak = cv2.morphologyEx((d > low).astype(np.uint8) * 255, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, labels = cv2.connectedComponents(weak | seeds)
    keep = np.unique(labels[seeds > 0])
    mask = np.isin(labels, keep[keep > 0]).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)))
    mask = fill_holes(mask)
    return mask, d


def group(mask: np.ndarray, reach: int):
    """Pezzi vicini (piano, molla e base di uno sgabello) diventano un'area sola: etichette dei gruppi."""
    joined = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * reach + 1, 2 * reach + 1)))
    n, labels = cv2.connectedComponents(joined)
    labels[mask == 0] = 0
    return n, labels


def fill_holes(mask: np.ndarray) -> np.ndarray:
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out = np.zeros_like(mask)
    cv2.drawContours(out, contours, -1, 255, thickness=cv2.FILLED)
    return out


def refine(img: np.ndarray, region: np.ndarray):
    """GrabCut attorno all'area cambiata: dentro = probabilmente oggetto, intorno = sfondo. None se non converge."""
    x, y, w, h = cv2.boundingRect(region)
    pad = max(12, int(0.25 * max(w, h)))
    H, W = region.shape
    x0, y0, x1, y1 = max(0, x - pad), max(0, y - pad), min(W, x + w + pad), min(H, y + h + pad)
    crop, reg = img[y0:y1, x0:x1], region[y0:y1, x0:x1]
    gc = np.full(reg.shape, cv2.GC_BGD, np.uint8)
    gc[cv2.dilate(reg, np.ones((9, 9), np.uint8)) > 0] = cv2.GC_PR_BGD
    gc[reg > 0] = cv2.GC_PR_FGD
    gc[cv2.erode(reg, np.ones((9, 9), np.uint8)) > 0] = cv2.GC_PR_FGD
    try:
        bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
        cv2.grabCut(crop, gc, None, bgd, fgd, 4, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return None
    fg = np.where((gc == cv2.GC_FGD) | (gc == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    # tiene i pezzi che stanno sull'area cambiata (un oggetto può risultare in più parti), e solo se non ha
    # buttato via quasi tutto
    n, labels = cv2.connectedComponents(fg)
    keep = np.zeros_like(fg)
    for i in range(1, n):
        piece = labels == i
        if (reg[piece] > 0).mean() > 0.5:
            keep[piece] = 255
    if (keep > 0).sum() < 0.3 * (reg > 0).sum():
        return None
    out = np.zeros_like(region)
    out[y0:y1, x0:x1] = keep
    return out


def polygon(mask: np.ndarray, max_points=24):
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return None
    # una zona da cliccare copre anche i vuoti dell'oggetto (l'interno di una molla) e le parti simili allo sfondo
    # rimaste fuori: se il contorno pieno (convesso) aggiunge poco, si usa quello
    hull = cv2.convexHull(np.vstack(contours))
    if cv2.contourArea(hull) <= 1.3 * sum(cv2.contourArea(c) for c in contours):
        mask = np.zeros_like(mask)
        cv2.fillPoly(mask, [hull], 255)
        contours = [hull]
    if len(contours) > 1:
        # più pezzi: si uniscono chiudendo gli spazi tra loro (una zona cliccabile è un poligono solo)
        x, y, w, h = cv2.boundingRect(np.vstack(contours))
        r = max(3, round(0.08 * max(w, h)))
        mask = fill_holes(cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))))
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if len(contours) > 1:
            contours = [cv2.convexHull(np.vstack(contours))]
    c = max(contours, key=cv2.contourArea)
    peri = cv2.arcLength(c, True)
    eps = 0.004 * peri
    approx = cv2.approxPolyDP(c, eps, True)
    while len(approx) > max_points:
        eps *= 1.3
        approx = cv2.approxPolyDP(c, eps, True)
    if len(approx) < 3:
        return None
    return [(float(p[0][0]), float(p[0][1])) for p in approx]


def transform_points(points: list, H: list) -> list:
    pts = np.float32(points).reshape(-1, 1, 2)
    out = cv2.perspectiveTransform(pts, np.float64(H))
    return [[round(float(x)), round(float(y))] for x, y in out.reshape(-1, 2)]


def iou(p1: list, p2: list, shape) -> float:
    h, w = shape[:2]
    k = min(1.0, 800 / max(h, w))
    m1, m2 = np.zeros((int(h * k) + 1, int(w * k) + 1), np.uint8), np.zeros((int(h * k) + 1, int(w * k) + 1), np.uint8)
    cv2.fillPoly(m1, [np.int32(np.float32(p1) * k)], 1)
    cv2.fillPoly(m2, [np.int32(np.float32(p2) * k)], 1)
    inter, union = (m1 & m2).sum(), (m1 | m2).sum()
    return float(inter) / float(union) if union else 0.0


def warning(changed, identity, inliers, old_shape, new_shape):
    if not identity and inliers < 12:
        return "Le due immagini sembrano troppo diverse per essere confrontate: le zone vanno disegnate a mano."
    if changed > 0.35:
        return ("È cambiata gran parte dell'immagine (luce, colori o inquadratura): le proposte potrebbero non essere "
                "affidabili, controllale bene.")
    if not identity:
        return "L'inquadratura è cambiata: le zone esistenti verranno spostate di conseguenza."
    return None
