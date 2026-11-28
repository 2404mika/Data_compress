"""EXAMEN - IMAGE : comparaison des combinaisons de techniques, puis choix de la meilleure.

Objectif : reduire l'image d'au moins 70 % PAR RAPPORT A SA TAILLE SUR DISQUE (100 Mo -> 30 Mo).
Regle de qualite : sans perte, ou avec perte si PSNR >= 35 dB ET SSIM >= 0,95.

Techniques de la liste applicables a une image :
    AVIF, JPEG XL, PNG-8, DjVu                     (codecs d'image)
    7-Zip (LZMA2 / PPMd), xz, Bzip, Brotli, LZ4    (compresseurs generaux)
Une COMBINAISON = un codec d'image (ou rien) suivi d'un compresseur general (ou rien), avec ses reglages.

Methode :
  1. EXPLORATION sur un extrait (centre de l'image, ~2 Mpx) : toutes les techniques en parallele.
     Pour chaque codec avec perte, on cherche le reglage qui donne la MEILLEURE QUALITE sans depasser la taille
     cible (30 % de la taille sur disque, proportionnelle a l'extrait).  C'est une comparaison "a taille egale".
  2. CLASSEMENT : seules les combinaisons conformes (qualite OK et -70 % atteint) sont retenues, la meilleure
     est celle de plus haute qualite (sans perte > PSNR le plus haut), a egalite la plus petite.
  3. VALIDATION des 3 meilleures sur l'image ENTIERE (le reglage est ajuste si besoin), puis choix final.
  4. Le gagnant est enregistre dans resultats/, relu, decompresse et mesure (aller-retour reel).
"""
import io
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
from PIL import Image, features

from . import compresseurs as comp_gen                               # noqa: E402
from . import metriques                                              # noqa: E402

try:
    import pillow_jxl                                         # noqa: F401  (enregistre le format JXL dans Pillow)
except ImportError:
    pillow_jxl = None

OBJECTIF = 0.70            # reduction demandee
PSNR_MIN = 35.0
SSIM_MIN = 0.95
EXTRAIT_PX = 2_000_000     # taille de l'extrait d'exploration
SEUIL_EXTRAIT = 2_600_000  # en dessous : l'image entiere sert d'extrait
VERROU = threading.Lock()  # le calcul SSIM (numba parallele) n'est pas reentrant

taille_lisible = comp_gen.taille_lisible
COMPRESSEURS = comp_gen.COMPRESSEURS
COURT = comp_gen.COURT
comprimer = comp_gen.comprimer
decomprimer = comp_gen.decomprimer


# ====================================================================== disponibilite des techniques
def trouver_djvu():
    """Retourne (c44, ddjvu) si DjVuLibre est installe, sinon None."""
    cherche = [None, r"C:\Program Files (x86)\DjVuLibre", r"C:\Program Files\DjVuLibre"]
    for d in cherche:
        c44 = shutil.which("c44", path=d) if d else shutil.which("c44")
        dd = shutil.which("ddjvu", path=d) if d else shutil.which("ddjvu")
        if c44 and dd:
            return c44, dd
    return None


def disponibilites():
    """technique -> (disponible, message si absente)."""
    d = {
        "AVIF": (bool(features.check("avif")), "Pillow sans AVIF : python -m pip install --upgrade pillow"),
        "JPEG XL": ("JXL" in Image.SAVE, "python -m pip install pillow-jxl-plugin"),
        "PNG-8": (True, ""),
        "DjVu": (trouver_djvu() is not None, "installer DjVuLibre (c44 / ddjvu) : https://djvu.sourceforge.net"),
    }
    d.update(comp_gen.disponibilites_generaux())
    return d


# ====================================================================== codecs d'image
METHODES = {"mediancut": Image.Quantize.MEDIANCUT, "octree": Image.Quantize.FASTOCTREE}
NB_COULEURS = [16, 32, 48, 64, 96, 128, 192, 256]


def encoder(img, famille, p):
    pil = Image.fromarray(np.ascontiguousarray(img))
    b = io.BytesIO()
    if famille == "avif":
        pil.save(b, "AVIF", quality=p["q"], subsampling=p.get("sub", "4:4:4"), speed=p.get("speed", 6))
    elif famille == "jxl":
        effort = p.get("effort", 7)
        if p.get("sans_perte"):
            pil.save(b, "JXL", lossless=True, effort=effort)
        else:
            pil.save(b, "JXL", quality=p["q"], effort=effort)
    elif famille == "png8":
        pal = pil.quantize(colors=p["n"], method=METHODES[p["methode"]])
        if p["tramage"]:
            pal = pil.quantize(palette=pal, dither=Image.Dither.FLOYDSTEINBERG)
        pal.save(b, "PNG", optimize=True)
    elif famille == "djvu":
        return _djvu_encoder(pil, p)
    else:
        raise ValueError(famille)
    return b.getvalue()


def decoder(data, famille, p):
    if famille == "djvu":
        return _djvu_decoder(data)
    return np.asarray(Image.open(io.BytesIO(data)).convert("RGB"))


def _djvu_encoder(pil, p):
    c44, _ = trouver_djvu()
    with tempfile.TemporaryDirectory() as d:
        ppm, sortie = os.path.join(d, "i.ppm"), os.path.join(d, "i.djvu")
        pil.save(ppm)
        subprocess.run([c44, "-decibel", str(p["db"]), ppm, sortie], check=True, capture_output=True)
        return open(sortie, "rb").read()


def _djvu_decoder(data):
    _, ddjvu = trouver_djvu()
    with tempfile.TemporaryDirectory() as d:
        src, ppm = os.path.join(d, "i.djvu"), os.path.join(d, "o.ppm")
        open(src, "wb").write(data)
        subprocess.run([ddjvu, "-format=ppm", src, ppm], check=True, capture_output=True)
        return np.asarray(Image.open(ppm).convert("RGB"))


EXT = {"avif": ".avif", "jxl": ".jxl", "png8": ".png", "djvu": ".djvu", "general": ""}
NOM_FAMILLE = {"avif": "AVIF", "jxl": "JPEG XL", "png8": "PNG-8", "djvu": "DjVu"}


# ====================================================================== candidats
def mesurer(original, restaure):
    with VERROU:
        m = metriques.calculer(original, restaure)
    return m["psnr"], m["ssim"], m["identique"]


def _statut(c, ref, cible):
    c["reduction"] = 1 - c["taille"] / ref
    c["atteint"] = c["taille"] <= cible
    c["ok"] = c["identique"] or (c["psnr"] >= PSNR_MIN and c["ssim"] >= SSIM_MIN)
    c["type"] = "Sans perte" if c["identique"] else "Avec perte"
    return c


def nom_combinaison(c):
    base = NOM_FAMILLE.get(c["famille"]) or COURT[c["params"]["nom"]]
    if c["famille"] == "jxl" and c["params"].get("sans_perte"):
        base = "JPEG XL (sans perte)"
    return base + (f" + {COURT[c['post']]}" if c.get("post") else "")


def libelle_params(c):
    p, f = c["params"], c["famille"]
    if f == "avif":
        return f"qualité {p['q']} · {p.get('sub', '4:4:4')} · vitesse {p.get('speed', 6)}"
    if f == "jxl":
        ef = p.get("effort", 7)
        return f"mode sans perte · effort {ef}" if p.get("sans_perte") else f"qualité {p['q']} · effort {ef}"
    if f == "png8":
        return f"{p['n']} couleurs · {p['methode']}" + (" · Floyd-Steinberg" if p["tramage"] else "")
    if f == "djvu":
        return f"IW44 · {p['db']} dB"
    return "niveau maximal · sur les octets bruts RVB"


def eval_codec(img, famille, p, ref, cible, post=None, base_donnees=None):
    t = time.time()
    data = encoder(img, famille, p)
    rest = decoder(data, famille, p)
    psnr, ssim, ident = mesurer(img, rest)
    c = dict(famille=famille, params=dict(p), post=None, donnees=data, taille=len(data), psnr=psnr, ssim=ssim,
             identique=ident, extension=EXT[famille])
    if post:
        c = appliquer_post(c, post, ref, cible)
    c["temps"] = time.time() - t
    return _statut(c, ref, cible)


def appliquer_post(c, post, ref, cible):
    d = comprimer(post, c["donnees"])
    n = dict(c)
    n.update(post=post, donnees=d, taille=len(d), extension=c["extension"] + COMPRESSEURS[post][2])
    return _statut(n, ref, cible)


def cle_rang(c):
    if c.get("indispo") or c.get("erreur"):
        return (3, 0, 0)
    q = math.inf if c["identique"] else c["psnr"]
    if c["ok"] and c["atteint"]:
        return (0, -q, c["taille"])
    return (1, c["taille"], 0) if c["ok"] else (2, c["taille"], 0)


def verdict(c, meilleur=False):
    if c.get("indispo"):
        return "non disponible : " + c["message"]
    if c.get("erreur"):
        return "échec : " + c["erreur"]
    if not c["ok"]:
        return f"✘ qualité insuffisante (PSNR ≥ {PSNR_MIN:.0f} dB et SSIM ≥ {SSIM_MIN} exigés)"
    if not c["atteint"]:
        return "✘ −70 % non atteint"
    return "★ MEILLEURE COMBINAISON" if meilleur else "✔ conforme (−70 % atteint, qualité OK)"


# ====================================================================== recherches de reglage
def chercher_qualite(img, famille, ref, cible):
    """Codec a qualite reglable : plus haute qualite dont la taille reste <= cible ; sinon la plus petite
    qualite acceptable (le -70 % ne sera alors pas atteint)."""
    cache = {}
    qmax = 99 if famille == "jxl" else 100                    # JPEG XL refuse 100 hors mode sans perte

    def f(q):
        if q not in cache:
            cache[q] = eval_codec(img, famille, {"q": q}, ref, cible)
        return cache[q]

    if f(qmax)["atteint"]:
        return f(qmax)
    lo, hi = 0, qmax                                          # lo : taille <= cible (0 = aucune), hi : taille > cible
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if f(mid)["atteint"]:
            lo = mid
        else:
            hi = mid
    if lo >= 1 and f(lo)["ok"]:
        return f(lo)
    # a la taille cible la qualite est insuffisante : plus petite qualite valide (au dessus de la cible)
    a, b = max(lo, 1), qmax
    if not f(b)["ok"]:
        return f(b)
    while b - a > 1:
        mid = (a + b) // 2
        if f(mid)["ok"]:
            b = mid
        else:
            a = mid
    return f(a) if f(a)["ok"] else f(b)


def chercher_png8(img, methode, tramage, ref, cible):
    resultats = None
    for n in reversed(NB_COULEURS):                           # du plus grand au plus petit nombre de couleurs
        c = eval_codec(img, "png8", {"n": n, "methode": methode, "tramage": tramage}, ref, cible)
        resultats = c
        if c["atteint"]:
            return c
    return resultats


def chercher_djvu(img, ref, cible):
    meilleur = None
    for db in (60, 52, 45, 40, 36, 33):
        c = eval_codec(img, "djvu", {"db": db}, ref, cible)
        if c["atteint"] and (meilleur is None or c["psnr"] > meilleur["psnr"]):
            return c
        meilleur = meilleur or c
    return meilleur


# ====================================================================== phase 1 : exploration
def _echec(nom_tech, message, indispo=False):
    return dict(famille="?", params={}, post=None, indispo=indispo, erreur=None if indispo else message,
                message=message, nom_force=nom_tech, taille=0, psnr=0, ssim=0, identique=False, ok=False,
                atteint=False, reduction=0, type="—", temps=0, donnees=b"", extension="")


def _tache(nom, fonction):
    try:
        return fonction()
    except Exception as e:                                    # une technique qui plante ne bloque pas les autres
        traceback.print_exc()
        return [_echec(nom, f"{type(e).__name__}: {e}")]


def explorer(extrait, ref, cible, evt, disponibles):
    brut = np.ascontiguousarray(extrait).tobytes()
    taches = []

    def general(nom):
        def run():
            t = time.time()
            d = comprimer(nom, brut)
            c = dict(famille="general", params={"nom": nom}, post=None, donnees=d, taille=len(d), psnr=math.inf,
                     ssim=1.0, identique=True, temps=time.time() - t, extension=COMPRESSEURS[nom][2])
            return [_statut(c, ref, cible)]
        return run

    for nom, (lib, tech, *_r) in COMPRESSEURS.items():
        if disponibles[tech][0]:
            taches.append((lib, general(nom)))

    def avec_posts(base):
        sortie = [base]
        if base["ok"]:
            for nom, (_l, tech, *_r) in COMPRESSEURS.items():
                if disponibles[tech][0]:
                    sortie.append(appliquer_post(base, nom, ref, cible))
        return sortie

    if disponibles["AVIF"][0]:
        taches.append(("AVIF", lambda: avec_posts(chercher_qualite(extrait, "avif", ref, cible))))
    if disponibles["JPEG XL"][0]:
        taches.append(("JPEG XL", lambda: avec_posts(chercher_qualite(extrait, "jxl", ref, cible))))
        taches.append(("JPEG XL sans perte", lambda: avec_posts(
            eval_codec(extrait, "jxl", {"sans_perte": True}, ref, cible))))
    if disponibles["PNG-8"][0]:
        for methode in METHODES:
            for tramage in (False, True):
                taches.append((f"PNG-8 {methode}", lambda m=methode, t=tramage: [chercher_png8(extrait, m, t, ref, cible)]))
    if disponibles["DjVu"][0]:
        taches.append(("DjVu", lambda: [chercher_djvu(extrait, ref, cible)]))

    lignes = []
    for tech, (ok, msg) in disponibles.items():
        if not ok:
            l = _echec(tech, msg, indispo=True)
            l["nom_force"] = tech
            lignes.append(l)
            evt("ligne", l)

    total = len(taches)
    fait = 0
    evt("etat", (f"Exploration : 0 / {total} techniques terminées...", 0, total))
    with ThreadPoolExecutor(max_workers=max(2, min(5, (os.cpu_count() or 4) // 2))) as ex:
        futs = {ex.submit(_tache, nom, f): nom for nom, f in taches}
        pngs = []
        for fut in as_completed(futs):
            fait += 1
            for c in fut.result():
                lignes.append(c)
                evt("ligne", c)
                if c["famille"] == "png8":
                    pngs.append(c)
            evt("etat", (f"Exploration : {fait} / {total} techniques terminées ({futs[fut]})", fait, total))
    # post-compression du meilleur PNG-8 (les 4 variantes ont ete testees seules)
    valides = [c for c in pngs if c["ok"] and not c["post"]]
    if valides:
        base = min(valides, key=cle_rang)
        for nom, (_l, tech, *_r) in COMPRESSEURS.items():
            if disponibles[tech][0]:
                c = appliquer_post(base, nom, ref, cible)
                lignes.append(c)
                evt("ligne", c)
    return lignes


# ====================================================================== phase 2 : validation sur l'image entiere
def _ajuster(famille, p, sens):
    p = dict(p)
    if famille in ("avif", "jxl") and not p.get("sans_perte"):
        q = min(99 if famille == "jxl" else 100, max(1, p["q"] + 4 * sens))
        if q == p["q"]:
            return None
        p["q"] = q
        return p
    if famille == "png8":
        i = NB_COULEURS.index(p["n"]) + sens
        if not 0 <= i < len(NB_COULEURS):
            return None
        p["n"] = NB_COULEURS[i]
        return p
    if famille == "djvu":
        return None
    return None


def valider(img, octets_fichier, c, ref, cible):
    """Refait la combinaison c sur l'image ENTIERE (reglage ajuste si la taille ou la qualite ne suivent pas)."""
    if c["famille"] == "general":
        t = time.time()
        nom = c["params"]["nom"]
        d = comprimer(nom, octets_fichier)
        assert decomprimer(nom, d) == octets_fichier, "aller-retour impossible"
        n = dict(c, donnees=d, taille=len(d), temps=time.time() - t, psnr=math.inf, ssim=1.0, identique=True)
        return _statut(n, ref, cible)
    p, post = dict(c["params"]), c["post"]
    if c["famille"] == "avif":
        p["speed"] = 4
    elif c["famille"] == "jxl":
        p["effort"] = 9
    meilleur = None
    for _ in range(6):
        r = eval_codec(img, c["famille"], p, ref, cible, post)
        if meilleur is None or cle_rang(r) < cle_rang(meilleur):
            meilleur = r
        if r["ok"] and r["atteint"]:
            break
        suivant = _ajuster(c["famille"], p, -1 if (not r["atteint"]) else +1)
        if suivant is None:
            if c["famille"] == "avif" and p.get("sub", "4:4:4") == "4:4:4" and not r["atteint"]:
                p = dict(p, sub="4:2:0", q=max(1, c["params"]["q"]))
                continue
            break
        p = suivant
    return meilleur


# ====================================================================== lecture / ecriture
def charger(chemin):
    if os.path.splitext(chemin)[1].lower() in (".tif", ".tiff"):
        import tifffile
        img = tifffile.imread(chemin)
        if img.ndim == 2:
            img = np.stack([img] * 3, axis=2)
        if img.ndim != 3 or img.shape[2] < 3:
            raise ValueError(f"Image non supportée, forme {img.shape}")
        img = img[:, :, :3]
        if img.dtype != np.uint8:
            raise ValueError(f"Seul le 8 bits par canal est géré (type {img.dtype})")
    else:
        img = np.asarray(Image.open(chemin).convert("RGB"))
    return np.ascontiguousarray(img)


def extrait_central(img):
    h, w = img.shape[:2]
    if h * w <= SEUIL_EXTRAIT:
        return img
    ch = min(h, int(math.sqrt(EXTRAIT_PX * h / w)))
    cw = min(w, EXTRAIT_PX // ch)
    y, x = (h - ch) // 2, (w - cw) // 2
    return np.ascontiguousarray(img[y:y + ch, x:x + cw])


def decrire(c):
    """Techniques utilisees : etapes de compression et de decompression."""
    f, p = c["famille"], c["params"]
    comp, dec = [], []
    if f == "avif":
        comp.append(f"AVIF (image fixe du codec AV1, via libavif) : qualité {p['q']}/100, chrominance {p.get('sub', '4:4:4')}, vitesse {p.get('speed', 6)}")
        dec.append("décodage AVIF")
    elif f == "jxl":
        ef = p.get("effort", 7)
        comp.append(f"JPEG XL sans perte (mode Modular), effort {ef}" if p.get("sans_perte")
                    else f"JPEG XL avec perte (mode VarDCT) : qualité {p['q']}/100, effort {ef}")
        dec.append("décodage JPEG XL")
    elif f == "png8":
        comp.append(f"PNG-8 : réduction à {p['n']} couleurs ({p['methode']}"
                    + (", tramage Floyd-Steinberg" if p["tramage"] else "") + "), image indexée sur 8 bits")
        comp.append("PNG : prédiction par ligne puis Deflate (zlib niveau 9, optimisé)")
        dec.append("lecture PNG + palette")
    elif f == "djvu":
        comp.append(f"DjVu (ondelettes IW44) : {p['db']} dB")
        dec.append("décodage DjVu")
    else:
        comp.append(COMPRESSEURS[p["nom"]][0] + " appliqué directement au fichier image")
        dec.append("décompression " + COURT[p["nom"]])
    if c.get("post"):
        comp.append(COMPRESSEURS[c["post"]][0] + " appliqué au fichier " + EXT[f])
        dec.insert(0, "décompression " + COURT[c["post"]])
    return comp, dec


def enregistrer_et_verifier(c, img, octets_fichier, dossier, stem):
    """Ecrit le fichier gagnant, le RELIT, le decompresse et mesure (aller-retour reel)."""
    os.makedirs(dossier, exist_ok=True)
    chemin = os.path.join(dossier, f"{stem}_meilleur{c['extension'] or '.bin'}")
    with open(chemin, "wb") as f:
        f.write(c["donnees"])
    data = open(chemin, "rb").read()
    if c["famille"] == "general":
        octets = decomprimer(c["params"]["nom"], data)
        assert octets == octets_fichier, "la décompression ne redonne pas le fichier d'origine"
        return chemin, img, math.inf, 1.0, True
    if c.get("post"):
        data = decomprimer(c["post"], data)
    rest = decoder(data, c["famille"], c["params"])
    psnr, ssim, ident = mesurer(img, rest)
    return chemin, rest, psnr, ssim, ident


# ====================================================================== orchestration
def comparer(chemin, dossier_sortie, evt):
    """evt(genre, valeur) est appele depuis des threads : il doit etre thread-safe (queue.put)."""
    disque = os.path.getsize(chemin)
    evt("etat", ("Lecture de l'image...", 0, 1))
    img = charger(chemin)
    h, w = img.shape[:2]
    extrait = extrait_central(img)
    eh, ew = extrait.shape[:2]
    entiere = extrait is img
    ref_e = disque * (eh * ew) / (h * w)
    cible_e = (1 - OBJECTIF) * ref_e
    disp = disponibilites()
    evt("info", dict(h=h, w=w, disque=disque, cible=(1 - OBJECTIF) * disque, eh=eh, ew=ew, entiere=entiere,
                     dispo=disp))

    lignes = explorer(extrait, ref_e, cible_e, evt, disp)
    classees = sorted(lignes, key=cle_rang)
    evt("classement", classees)
    candidats = [c for c in classees if not c.get("indispo") and not c.get("erreur") and c["ok"]]
    vus, distincts = set(), []
    for c in [c for c in candidats if c["atteint"]] or candidats:          # un seul candidat par codec + reglage
        cle = (c["famille"], tuple(sorted(c["params"].items())))
        if cle not in vus:
            vus.add(cle)
            distincts.append(c)
    finalistes = distincts[:3]
    if not finalistes:
        raise RuntimeError("Aucune combinaison ne respecte PSNR ≥ 35 dB et SSIM ≥ 0,95.")

    octets_fichier = None
    cible = (1 - OBJECTIF) * disque
    valides = []
    for i, c in enumerate(finalistes, 1):
        evt("etat", (f"Validation sur l'image entière : {nom_combinaison(c)} ({i} / {len(finalistes)})...", 0, 0))
        if entiere:
            v = c
        else:
            if c["famille"] == "general" and octets_fichier is None:
                octets_fichier = open(chemin, "rb").read()
            v = valider(img, octets_fichier, c, disque, cible)
        valides.append(v)
        evt("validation", v)
    best = min(valides, key=cle_rang)
    if octets_fichier is None and best["famille"] == "general":
        octets_fichier = open(chemin, "rb").read()
    stem = os.path.splitext(os.path.basename(chemin))[0]
    evt("etat", ("Enregistrement, relecture et décompression du fichier gagnant...", 0, 0))
    sortie, rest, psnr, ssim, ident = enregistrer_et_verifier(best, img, octets_fichier, dossier_sortie, stem)
    taille = os.path.getsize(sortie)
    final = dict(best)
    final.update(psnr=psnr, ssim=ssim, identique=ident, taille=taille)
    _statut(final, disque, cible)
    comp, dec = decrire(final)
    evt("resultat", dict(cand=final, chemin=sortie, original=img, restaure=rest, disque=disque, cible=cible,
                         etapes_compression=comp, etapes_decompression=dec, valides=valides))


def compresser_manuel(chemin, dossier_sortie, choix, post, evt, qualite=None, couleurs=256,
                      methode="mediancut", tramage=False, djvu_db=45):
    """Compresse l'image avec UNE combinaison choisie manuellement par l'utilisateur (sans comparaison globale)."""
    disque = os.path.getsize(chemin)
    cible = (1 - OBJECTIF) * disque
    evt("etat", ("Lecture de l'image...", 0, 1))
    img = charger(chemin)
    h, w = img.shape[:2]
    disp = disponibilites()
    evt("info", dict(h=h, w=w, disque=disque, cible=cible, eh=h, ew=w, entiere=True, dispo=disp))

    octets_fichier = None
    if choix in comp_gen.COMPRESSEURS:
        lib, tech, ext, *_ = comp_gen.COMPRESSEURS[choix]
        if not disp[tech][0]:
            raise RuntimeError(f"{tech} non disponible : {disp[tech][1]}")
        evt("etat", (f"Compression manuelle : {lib}...", 0, 0))
        octets_fichier = open(chemin, "rb").read()
        t = time.time()
        d = comprimer(choix, octets_fichier)
        assert decomprimer(choix, d) == octets_fichier, "aller-retour impossible"
        cand = _statut(dict(famille="general", params={"nom": choix}, post=None, donnees=d, taille=len(d),
                           psnr=math.inf, ssim=1.0, identique=True, temps=time.time() - t, extension=ext),
                       disque, cible)
    else:
        tech_map = {"avif": "AVIF", "jxl": "JPEG XL", "jxl-sp": "JPEG XL", "png8": "PNG-8", "djvu": "DjVu"}
        tech = tech_map[choix]
        if not disp[tech][0]:
            raise RuntimeError(f"{tech} non disponible : {disp[tech][1]}")
        if post:
            _, ptech, _ = comp_gen.meta_compresseur(post)
            if not disp[ptech][0]:
                raise RuntimeError(f"{ptech} non disponible : {disp[ptech][1]}")
        evt("etat", (f"Compression manuelle : {tech}...", 0, 0))
        if choix in ("avif", "jxl"):
            if qualite is None:
                cand = chercher_qualite(img, choix, disque, cible)
                if post:
                    cand = appliquer_post(cand, post, disque, cible)
            else:
                q = min(99, max(1, int(qualite))) if choix == "jxl" else min(100, max(1, int(qualite)))
                cand = eval_codec(img, choix, {"q": q}, disque, cible, post=post)
        elif choix == "jxl-sp":
            cand = eval_codec(img, "jxl", {"sans_perte": True}, disque, cible, post=post)
        elif choix == "png8":
            if couleurs is None:
                cand = chercher_png8(img, methode, tramage, disque, cible)
                if post:
                    cand = appliquer_post(cand, post, disque, cible)
            else:
                cand = eval_codec(img, "png8", {"n": int(couleurs), "methode": methode, "tramage": bool(tramage)},
                                  disque, cible, post=post)
        elif choix == "djvu":
            if djvu_db is None:
                cand = chercher_djvu(img, disque, cible)
                if post:
                    cand = appliquer_post(cand, post, disque, cible)
            else:
                cand = eval_codec(img, "djvu", {"db": int(djvu_db)}, disque, cible, post=post)
        else:
            raise ValueError(f"Choix inconnu : {choix}")

    evt("ligne", cand)
    evt("validation", cand)
    stem = os.path.splitext(os.path.basename(chemin))[0]
    evt("etat", ("Enregistrement, relecture et décompression du fichier...", 0, 0))
    sortie, rest, psnr, ssim, ident = enregistrer_et_verifier(cand, img, octets_fichier, dossier_sortie, stem)
    taille = os.path.getsize(sortie)
    final = dict(cand)
    final.update(psnr=psnr, ssim=ssim, identique=ident, taille=taille)
    _statut(final, disque, cible)
    comp, dec = decrire(final)
    evt("resultat", dict(cand=final, chemin=sortie, original=img, restaure=rest, disque=disque, cible=cible,
                         etapes_compression=comp, etapes_decompression=dec, valides=[final]))
