"""EXAMEN - TEXTE : comparaison des techniques sans perte, puis choix de la meilleure.

Objectif : reduire le fichier texte d'au moins 70 % PAR RAPPORT A SA TAILLE SUR DISQUE (100 Mo -> 30 Mo).
Regle de qualite : SANS PERTE OBLIGATOIRE (octets restaures == octets d'origine, SHA-256 identique).

Techniques de la liste applicables au texte :
    7-Zip (PPMd ordre 6 / 12, LZMA2), xz (LZMA2), Bzip2, Brotli (mode texte / generique), LZ4 HC.
"""
import hashlib
import math
import os
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import compresseurs as comp_gen                               # noqa: E402

OBJECTIF = 0.70
taille_lisible = comp_gen.taille_lisible

TECHNIQUES_TEXTE = [
    ("7z-ppmd-max", "7-Zip (PPMd max, ordre 16, 128 Mo)", "7-Zip", ".7z"),
    ("7z-ppmd-12", "7-Zip (PPMd, ordre 12)", "7-Zip", ".7z"),
    ("7z-ppmd", "7-Zip (PPMd, ordre 6)", "7-Zip", ".7z"),
    ("7z-lzma2", "7-Zip (LZMA2 extrême, dict étendu)", "7-Zip", ".7z"),
    ("xz", "xz (LZMA2, préréglage 9 extrême)", "xz", ".xz"),
    ("bzip2", "Bzip2 (niveau 9)", "Bzip", ".bz2"),
    ("brotli-texte", "Brotli texte (qualité 11, mode TEXT)", "Brotli", ".br"),
    ("brotli", "Brotli générique (qualité 11)", "Brotli", ".br"),
    ("lz4", "LZ4 HC (niveau 16)", "LZ4", ".lz4"),
]


def disponibilites():
    return comp_gen.disponibilites_generaux()


def sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def decoder_texte_apercu(octets, max_cars=15000):
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            txt = octets[:max_cars * 4].decode(enc)
            return txt[:max_cars], enc
        except UnicodeDecodeError:
            continue
    return octets[:max_cars].decode("utf-8", errors="replace"), "binaire/mixte"


def _statut(c, ref, cible):
    c["reduction"] = 1 - c["taille"] / ref
    c["atteint"] = c["taille"] <= cible
    c["ok"] = bool(c["identique"])
    c["type"] = "Sans perte" if c["identique"] else "Corrompu"
    return c


def nom_combinaison(c):
    if c.get("nom_force"):
        return c["nom_force"]
    base = comp_gen.COURT.get(c["params"]["nom"], c["params"]["nom"])
    return base + (f" + {comp_gen.COURT[c['post']]}" if c.get("post") else "")


def libelle_params(c):
    nom = c["params"]["nom"]
    lib, _, _ = comp_gen.meta_compresseur(nom)
    return lib + (f" + {comp_gen.COURT[c['post']]}" if c.get("post") else "")


def cle_rang(c):
    if c.get("indispo") or c.get("erreur"):
        return (3, 0, 0)
    if c["ok"] and c["atteint"]:
        return (0, c["taille"], 0)
    return (1, c["taille"], 0) if c["ok"] else (2, c["taille"], 0)


def verdict(c, meilleur=False):
    if c.get("indispo"):
        return "non disponible : " + c["message"]
    if c.get("erreur"):
        return "échec : " + c["erreur"]
    if not c["ok"]:
        return "✘ perte de données détectée (interdit pour le texte)"
    if not c["atteint"]:
        return "✘ −70 % non atteint"
    return "★ MEILLEURE COMBINAISON" if meilleur else "✔ conforme (−70 % atteint, sans perte)"


def _echec(nom_tech, message, indispo=False):
    return dict(famille="?", params={}, post=None, indispo=indispo, erreur=None if indispo else message,
                message=message, nom_force=nom_tech, taille=0, identique=False, ok=False,
                atteint=False, reduction=0, type="—", temps=0, donnees=b"", extension="")


def evaluer_texte(octets, nom, ref, cible, post=None):
    t = time.time()
    d = comp_gen.comprimer(nom, octets)
    _, _, ext = comp_gen.meta_compresseur(nom)
    if post:
        d = comp_gen.comprimer(post, d)
        ext = ext + comp_gen.meta_compresseur(post)[2]
        rest_post = comp_gen.decomprimer(post, d)
        rest = comp_gen.decomprimer(nom, rest_post)
    else:
        rest = comp_gen.decomprimer(nom, d)
    ident = (rest == octets)
    c = dict(famille="general", params={"nom": nom}, post=post, donnees=d, taille=len(d),
             identique=ident, temps=time.time() - t, extension=ext)
    return _statut(c, ref, cible)


def decrire(c):
    nom = c["params"]["nom"]
    lib, _, _ = comp_gen.meta_compresseur(nom)
    comp = [f"{lib} appliqué directement aux octets du texte"]
    dec = [f"décompression {comp_gen.COURT[nom]}"]
    if c.get("post"):
        lib2, _, _ = comp_gen.meta_compresseur(c["post"])
        comp.append(f"{lib2} appliqué en sur-compression")
        dec.insert(0, f"décompression {comp_gen.COURT[c['post']]}")
    return comp, dec


def enregistrer_et_verifier(c, octets_orig, dossier, stem):
    os.makedirs(dossier, exist_ok=True)
    chemin = os.path.join(dossier, f"{stem}_meilleur{c['extension'] or '.bin'}")
    with open(chemin, "wb") as f:
        f.write(c["donnees"])
    data = open(chemin, "rb").read()
    if c.get("post"):
        data = comp_gen.decomprimer(c["post"], data)
    rest = comp_gen.decomprimer(c["params"]["nom"], data)
    ident = (rest == octets_orig)
    assert ident, "la décompression ne redonne pas exactement le texte d'origine"
    return chemin, rest, ident


def comparer(chemin, dossier_sortie, evt):
    disque = os.path.getsize(chemin)
    cible = (1 - OBJECTIF) * disque
    evt("etat", ("Lecture du fichier texte...", 0, 1))
    octets = open(chemin, "rb").read()
    apercu, encodage = decoder_texte_apercu(octets)
    disp = disponibilites()
    evt("info", dict(disque=disque, cible=cible, encodage=encodage,
                     nb_lignes=octets.count(b"\n") + 1, sha=sha256_hex(octets)))

    taches = [(lib, lambda n=nom: evaluer_texte(octets, n, disque, cible))
              for nom, lib, tech, _ in TECHNIQUES_TEXTE if disp[tech][0]]
    lignes = []
    for tech, (ok, msg) in disp.items():
        if not ok:
            l = _echec(tech, msg, indispo=True)
            lignes.append(l)
            evt("ligne", l)

    total = len(taches)
    fait = 0
    evt("etat", (f"Exploration texte : 0 / {total} techniques terminées...", 0, total))
    with ThreadPoolExecutor(max_workers=min(4, max(1, total))) as pool:
        futs = {pool.submit(f): nom for nom, f in taches}
        for fut in as_completed(futs):
            fait += 1
            try:
                c = fut.result()
            except Exception as e:
                traceback.print_exc()
                c = _echec(futs[fut], f"{type(e).__name__}: {e}")
            lignes.append(c)
            evt("ligne", c)
            evt("etat", (f"Exploration texte : {fait} / {total} ({futs[fut]})", fait, total))

    # Tester l'empilement sur la meilleure base pour verifier s'il apporte un gain (souvent negatif par surcout d'en-tete)
    valides = [c for c in lignes if not c.get("indispo") and not c.get("erreur") and c["ok"]]
    if valides:
        base = min(valides, key=cle_rang)
        for nom in ("brotli-texte", "xz", "7z-ppmd"):
            tech = comp_gen.meta_compresseur(nom)[1]
            if disp[tech][0] and nom != base["params"]["nom"]:
                c_post = evaluer_texte(octets, base["params"]["nom"], disque, cible, post=nom)
                lignes.append(c_post)
                evt("ligne", c_post)

    classees = sorted(lignes, key=cle_rang)
    evt("classement", classees)
    candidats = [c for c in classees if not c.get("indispo") and not c.get("erreur") and c["ok"]]
    if not candidats:
        raise RuntimeError("Aucune technique valide disponible pour compresser ce texte.")
    best = candidats[0]
    stem = os.path.splitext(os.path.basename(chemin))[0]
    evt("etat", ("Enregistrement, relecture et vérification SHA-256...", 0, 0))
    sortie, rest, ident = enregistrer_et_verifier(best, octets, dossier_sortie, stem)
    final = dict(best, taille=os.path.getsize(sortie), identique=ident)
    _statut(final, disque, cible)
    comp, dec = decrire(final)
    apercu_rest, _ = decoder_texte_apercu(rest)
    evt("resultat", dict(cand=final, chemin=sortie, disque=disque, cible=cible,
                         apercu_orig=apercu, apercu_rest=apercu_rest,
                         sha_orig=sha256_hex(octets), sha_rest=sha256_hex(rest),
                         etapes_compression=comp, etapes_decompression=dec))


def compresser_manuel(chemin, dossier_sortie, nom, post, evt):
    disque = os.path.getsize(chemin)
    cible = (1 - OBJECTIF) * disque
    octets = open(chemin, "rb").read()
    apercu, encodage = decoder_texte_apercu(octets)
    disp = disponibilites()
    evt("info", dict(disque=disque, cible=cible, encodage=encodage,
                     nb_lignes=octets.count(b"\n") + 1, sha=sha256_hex(octets)))
    tech = comp_gen.meta_compresseur(nom)[1]
    if not disp[tech][0]:
        raise RuntimeError(f"{tech} non disponible : {disp[tech][1]}")
    if post:
        ptech = comp_gen.meta_compresseur(post)[1]
        if not disp[ptech][0]:
            raise RuntimeError(f"{ptech} non disponible : {disp[ptech][1]}")
    evt("etat", (f"Compression manuelle : {comp_gen.COURT.get(nom, nom)}...", 0, 0))
    cand = evaluer_texte(octets, nom, disque, cible, post=post)
    evt("ligne", cand)
    stem = os.path.splitext(os.path.basename(chemin))[0]
    sortie, rest, ident = enregistrer_et_verifier(cand, octets, dossier_sortie, stem)
    final = dict(cand, taille=os.path.getsize(sortie), identique=ident)
    _statut(final, disque, cible)
    comp, dec = decrire(final)
    apercu_rest, _ = decoder_texte_apercu(rest)
    evt("resultat", dict(cand=final, chemin=sortie, disque=disque, cible=cible,
                         apercu_orig=apercu, apercu_rest=apercu_rest,
                         sha_orig=sha256_hex(octets), sha_rest=sha256_hex(rest),
                         etapes_compression=comp, etapes_decompression=dec))
