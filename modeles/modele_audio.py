"""EXAMEN - AUDIO : comparaison des combinaisons de techniques, puis choix de la meilleure.

Objectif : reduire le fichier audio d'au moins 70 % PAR RAPPORT A SA TAILLE SUR DISQUE (100 Mo -> 30 Mo).
Regle de qualite : sans perte, ou avec perte si PSNR >= 35 dB ET SSIM >= 0,95.

Techniques de la liste applicables a l'audio :
    Opus (libopus), AC-3 (ac3), WMA (wmav2), DTS (dca), AMR (AMR-WB / AMR-NB)  (codecs audio)
    7-Zip (LZMA2 / PPMd), xz (dont Delta), Bzip, Brotli, LZ4                   (compresseurs generaux)

Mesure de qualite :
    Les codecs perceptuels (Opus, AC-3, WMA) modifient la phase et introduisent un decalage d'amorcage :
    apres alignement temporel par intercorrelation, on calcule a la fois les metriques SPECTRALES
    (PSNR et SSIM 2D sur le spectrogramme log-amplitude STFT, plus LSD) et les metriques FORME D'ONDE
    (PSNR, SNR et SSIM 1D).
"""
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np

from . import compresseurs as comp_gen                               # noqa: E402
from . import metriques                                              # noqa: E402

OBJECTIF = 0.70
PSNR_MIN = 35.0
SSIM_MIN = 0.95
SEUIL_EXTRAIT_S = 45.0
DUREE_EXTRAIT_S = 30.0
VERROU = threading.Lock()
DRAPEAUX = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

taille_lisible = comp_gen.taille_lisible


def _exe_ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg")


def _encodeurs_ffmpeg():
    exe = _exe_ffmpeg()
    if not exe:
        return set()
    try:
        p = subprocess.run([exe, "-hide_banner", "-encoders"], capture_output=True, text=True,
                           errors="replace", creationflags=DRAPEAUX)
        encs = set()
        for l in p.stdout.splitlines():
            m = re.match(r"^\s*[VAS\.][A-Z\.]{5}\s+([A-Za-z0-9_\-]+)\s+", l)
            if m:
                encs.add(m.group(1))
        return encs
    except Exception:
        return set()


def disponibilites():
    encs = _encodeurs_ffmpeg()
    msg_ff = "installer imageio-ffmpeg (python -m pip install imageio-ffmpeg)"
    d = {
        "Opus": ("libopus" in encs, msg_ff),
        "AC-3": ("ac3" in encs, msg_ff),
        "WMA": ("wmav2" in encs, msg_ff),
        "DTS": ("dca" in encs, msg_ff),
        "AMR": ("libvo_amrwbenc" in encs or "libopencore_amrnb" in encs, msg_ff),
    }
    d.update(comp_gen.disponibilites_generaux())
    return d


# ====================================================================== lecture / ecriture WAV
def lire_wav_pcm(chemin):
    """Lit un WAV PCM 16 bits rapidement, ou convertit tout autre format via ffmpeg."""
    if os.path.splitext(chemin)[1].lower() == ".wav":
        with open(chemin, "rb") as f:
            data = f.read()
        if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
            pos, fmt, pcm = 12, None, None
            while pos + 8 <= len(data):
                cid = data[pos:pos + 4]
                sz = struct.unpack("<I", data[pos + 4:pos + 8])[0]
                if cid == b"fmt ":
                    fmt = struct.unpack("<HHIIHH", data[pos + 8:pos + 24])
                elif cid == b"data":
                    pcm = (pos + 8, min(sz, len(data) - pos - 8))
                    break
                pos += 8 + sz + (sz & 1)
            if fmt and pcm and fmt[0] in (1, 65534) and fmt[5] == 16:
                canaux, rate, align = fmt[1], fmt[2], fmt[4]
                n = pcm[1] // align
                samples = np.frombuffer(data[pcm[0]:pcm[0] + n * align], dtype="<i2").reshape(n, canaux).copy()
                return dict(samples=np.ascontiguousarray(samples), rate=rate, canaux=canaux,
                            duree=n / float(rate), disque=len(data))
    exe = _exe_ffmpeg()
    if not exe:
        raise RuntimeError("ffmpeg est requis pour lire ce fichier audio.")
    p = subprocess.run([exe, "-hide_banner", "-i", chemin], capture_output=True, text=True,
                       errors="replace", creationflags=DRAPEAUX)
    m = re.search(r"Audio:.*?(\d+)\s*Hz,\s*([^,]+)", p.stderr)
    rate = int(m.group(1)) if m else 44100
    canaux = 1 if (m and "mono" in m.group(2).lower()) else 2
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp_path = tmp.name
    try:
        r = subprocess.run([exe, "-hide_banner", "-loglevel", "error", "-y", "-i", chemin,
                            "-acodec", "pcm_s16le", "-ar", str(rate), "-ac", str(canaux), tmp_path],
                           capture_output=True, text=True, errors="replace", creationflags=DRAPEAUX)
        if r.returncode != 0:
            raise RuntimeError(f"Lecture audio impossible : {r.stderr.strip()}")
        res = lire_wav_pcm(tmp_path)
        res["disque"] = os.path.getsize(chemin)
        return res
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def ecrire_wav(chemin, samples, rate):
    n, canaux = samples.shape
    donnees = np.ascontiguousarray(samples, dtype="<i2")
    taille = donnees.nbytes
    entete = (b"RIFF" + struct.pack("<I", 36 + taille) + b"WAVE" + b"fmt " +
              struct.pack("<IHHIIHH", 16, 1, canaux, rate, rate * canaux * 2, canaux * 2, 16) +
              b"data" + struct.pack("<I", taille))
    with open(chemin, "wb") as f:
        f.write(entete)
        donnees.tofile(f)


def extrait_central(audio):
    samples, rate = audio["samples"], audio["rate"]
    if audio["duree"] <= SEUIL_EXTRAIT_S:
        return audio
    n_ext = int(DUREE_EXTRAIT_S * rate)
    i0 = max(0, (len(samples) - n_ext) // 2)
    seg = np.ascontiguousarray(samples[i0:i0 + n_ext])
    return dict(samples=seg, rate=rate, canaux=audio["canaux"], duree=len(seg) / float(rate),
                disque=int(round(audio["disque"] * (len(seg) / len(samples)))))


# ====================================================================== metriques audio
def aligner_signaux(a, b, rate, max_lag=4096):
    start = min(rate, max(0, len(a) // 4))
    L = min(65536, len(a) - start - max_lag, len(b) - start - max_lag)
    if L < 4096:
        n = min(len(a), len(b))
        return a[:n], b[:n], 0
    x = a[start:start + L].mean(axis=1).astype(np.float64)
    y = b[start - max_lag:start + L + max_lag].mean(axis=1).astype(np.float64)
    c = np.correlate(y, x, mode="valid")
    lag = int(np.argmax(c)) - max_lag
    if lag > 0:
        b = b[lag:]
    elif lag < 0:
        a = a[-lag:]
    n = min(len(a), len(b))
    return a[:n], b[:n], lag


def _spectrogramme_db(samples):
    x = samples.mean(axis=1).astype(np.float64) / 32768.0
    if len(x) < 1024:
        x = np.pad(x, (0, 1024 - len(x)))
    win = np.hanning(1024)
    hop = max(256, len(x) // 1600) if len(x) > 400_000 else 256
    frames = np.lib.stride_tricks.sliding_window_view(x, 1024)[::hop]
    S = np.abs(np.fft.rfft(frames * win, axis=1)) / (win.sum() / 2.0)
    return np.clip(20.0 * np.log10(np.maximum(S, 1e-5)), -80.0, 0.0)


def spectrogramme_rgb(samples):
    """Produit une image RGB (H_freq, W_temps, 3) lisible du spectrogramme pour l'interface."""
    db = _spectrogramme_db(samples)  # (T, F)
    norm = ((db + 80.0) / 80.0).clip(0.0, 1.0).T[::-1]  # hautes frequences en haut
    # Palette bleu nuit -> cyan -> jaune -> blanc
    r = np.clip(255 * (1.8 * norm - 0.55), 0, 255)
    g = np.clip(255 * (1.5 * norm - 0.15), 0, 255)
    b = np.clip(255 * (0.25 + 1.4 * norm - 0.9 * np.maximum(0, norm - 0.7)), 0, 255)
    return np.stack([r, g, b], axis=2).astype(np.uint8)


def _ssim_1d(x, y):
    k = np.exp(-(np.arange(11) - 5) ** 2 / (2 * 1.5 ** 2))
    k /= k.sum()
    c1, c2 = (0.01 * 65535.0) ** 2, (0.03 * 65535.0) ** 2
    mx, my = np.convolve(x, k, "valid"), np.convolve(y, k, "valid")
    sxx = np.convolve(x * x, k, "valid") - mx * mx
    syy = np.convolve(y * y, k, "valid") - my * my
    sxy = np.convolve(x * y, k, "valid") - mx * my
    return float((((2 * mx * my + c1) * (2 * sxy + c2)) / ((mx * mx + my * my + c1) * (sxx + syy + c2))).mean())


def mesurer(orig, rest, rate):
    if orig.shape == rest.shape and np.array_equal(orig, rest):
        return dict(psnr=math.inf, ssim=1.0, psnr_onde=math.inf, snr=math.inf, ssim_onde=1.0,
                    lsd=0.0, identique=True)
    a, b, _lag = aligner_signaux(orig, rest, rate)
    da, db = a.astype(np.float64), b.astype(np.float64)
    mse_w = float(np.mean((da - db) ** 2))
    psnr_w = math.inf if mse_w == 0 else 10.0 * math.log10((32767.0 ** 2) / mse_w)
    sig = float(np.mean(da ** 2))
    snr = math.inf if mse_w == 0 else (10.0 * math.log10(sig / mse_w) if sig > 0 else -math.inf)
    ssim_w = float(np.mean([_ssim_1d(da[:, c], db[:, c]) for c in range(a.shape[1])]))

    sa, sb = _spectrogramme_db(a), _spectrogramme_db(b)
    m = min(len(sa), len(sb))
    sa, sb = sa[:m], sb[:m]
    lsd = float(np.sqrt(np.mean((sa - sb) ** 2)))
    ia = ((sa + 80.0) * (255.0 / 80.0)).clip(0, 255).astype(np.uint8)
    ib = ((sb + 80.0) * (255.0 / 80.0)).clip(0, 255).astype(np.uint8)
    with VERROU:
        spec = metriques.calculer(ia[:, :, None], ib[:, :, None])
    return dict(psnr=float(spec["psnr"]), ssim=float(spec["ssim"]),
                psnr_onde=psnr_w, snr=snr, ssim_onde=ssim_w, lsd=lsd, identique=False)


# ====================================================================== codecs audio
CODECS = {
    "opus": ("Opus", ".opus", "libopus", [320, 256, 192, 176, 160, 144, 128, 96, 64, 48, 32, 24, 16]),
    "ac3": ("AC-3", ".ac3", "ac3", [448, 384, 320, 256, 192, 160, 128, 96]),
    "wmav2": ("WMA", ".wma", "wmav2", [320, 256, 192, 160, 128, 96, 64, 48, 32]),
    "dts": ("DTS", ".dts", "dca", [512, 384, 256, 192]),
    "amr_wb": ("AMR-WB", ".amr", "libvo_amrwbenc", [24]),
    "amr_nb": ("AMR-NB", ".amr", "libopencore_amrnb", [12]),
}


def encoder_audio(samples, rate, canaux, famille, debit):
    exe = _exe_ffmpeg()
    _, ext, enc, _ = CODECS[famille]
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "in.wav")
        out = os.path.join(d, "out" + ext)
        ecrire_wav(src, samples, rate)
        cmd = [exe, "-hide_banner", "-loglevel", "error", "-y", "-i", src]
        if famille == "opus":
            cmd += ["-c:a", "libopus", "-b:a", f"{debit}k", "-vbr", "on", "-compression_level", "10"]
        elif famille == "ac3":
            sr = 48000 if rate % 8000 == 0 else 44100
            cmd += ["-c:a", "ac3", "-ar", str(sr), "-b:a", f"{debit}k"]
        elif famille == "wmav2":
            cmd += ["-c:a", "wmav2", "-ac", str(min(2, canaux)), "-b:a", f"{debit}k"]
        elif famille == "dts":
            sr = 48000 if rate % 8000 == 0 else 44100
            cmd += ["-c:a", "dca", "-strict", "-2", "-ar", str(sr), "-b:a", f"{debit}k"]
        elif famille == "amr_wb":
            cmd += ["-c:a", "libvo_amrwbenc", "-ar", "16000", "-ac", "1", "-b:a", "23850", "-f", "amr"]
        elif famille == "amr_nb":
            cmd += ["-c:a", "libopencore_amrnb", "-ar", "8000", "-ac", "1", "-b:a", "12200", "-f", "amr"]
        cmd.append(out)
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", creationflags=DRAPEAUX)
        if r.returncode != 0 or not os.path.exists(out):
            raise RuntimeError(f"Échec encodage {famille} : {r.stderr.strip()[:260]}")
        return open(out, "rb").read()


def decoder_audio(data, famille, rate, canaux):
    exe = _exe_ffmpeg()
    _, ext, _, _ = CODECS[famille]
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "in" + ext)
        wav = os.path.join(d, "dec.wav")
        open(src, "wb").write(data)
        cmd = [exe, "-hide_banner", "-loglevel", "error", "-y"]
        if famille in ("amr_wb", "amr_nb"):
            cmd += ["-f", "amr"]
        cmd += ["-i", src, "-acodec", "pcm_s16le", "-ar", str(rate), "-ac", str(canaux), wav]
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", creationflags=DRAPEAUX)
        if r.returncode != 0 or not os.path.exists(wav):
            raise RuntimeError(f"Échec décodage {famille} : {r.stderr.strip()[:260]}")
        return lire_wav_pcm(wav)["samples"]


# ====================================================================== candidats & statut
def _statut(c, ref, cible):
    c["reduction"] = 1 - c["taille"] / ref
    c["atteint"] = c["taille"] <= cible
    c["ok"] = c["identique"] or (c["psnr"] >= PSNR_MIN and c["ssim"] >= SSIM_MIN)
    c["type"] = "Sans perte" if c["identique"] else "Avec perte"
    return c


def nom_combinaison(c):
    if c.get("nom_force"):
        return c["nom_force"]
    base = CODECS[c["famille"]][0] if c["famille"] in CODECS else comp_gen.COURT[c["params"]["nom"]]
    return base + (f" + {comp_gen.COURT[c['post']]}" if c.get("post") else "")


def libelle_params(c):
    p, f = c["params"], c["famille"]
    if f == "general":
        return "niveau maximal · sur les octets du fichier"
    if f == "amr_wb":
        return "23,85 kb/s · 16 kHz mono"
    if f == "amr_nb":
        return "12,2 kb/s · 8 kHz mono"
    return f"{p['debit']} kb/s"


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


def eval_codec(samples, rate, canaux, famille, debit, ref, cible, post=None):
    t = time.time()
    data = encoder_audio(samples, rate, canaux, famille, debit)
    rest = decoder_audio(data, famille, rate, canaux)
    m = mesurer(samples, rest, rate)
    ext = CODECS[famille][1]
    c = dict(famille=famille, params={"debit": debit}, post=None, donnees=data, taille=len(data),
             extension=ext, **m)
    if post:
        c = appliquer_post(c, post, ref, cible)
    c["temps"] = time.time() - t
    return _statut(c, ref, cible)


def appliquer_post(c, post, ref, cible):
    t = time.time()
    d = comp_gen.comprimer(post, c["donnees"])
    n = dict(c)
    n.update(post=post, donnees=d, taille=len(d), extension=c["extension"] + comp_gen.meta_compresseur(post)[2],
             temps=c["temps"] + (time.time() - t))
    return _statut(n, ref, cible)


def chercher_debit(samples, rate, canaux, famille, ref, cible):
    debits = CODECS[famille][3]
    meilleur_atteint = None
    plus_petit = None
    for deb in debits:
        c = eval_codec(samples, rate, canaux, famille, deb, ref, cible)
        plus_petit = c
        if c["atteint"]:
            meilleur_atteint = c
            break
    return meilleur_atteint or plus_petit


# ====================================================================== exploration & validation
def _echec(nom_tech, message, indispo=False):
    return dict(famille="?", params={}, post=None, indispo=indispo, erreur=None if indispo else message,
                message=message, nom_force=nom_tech, taille=0, psnr=0, ssim=0, psnr_onde=0, snr=0, ssim_onde=0,
                lsd=0, identique=False, ok=False, atteint=False, reduction=0, type="—", temps=0,
                donnees=b"", extension="")


def _tache(nom, fonction):
    try:
        return fonction()
    except Exception as e:
        traceback.print_exc()
        return [_echec(nom, f"{type(e).__name__}: {e}")]


def explorer(extrait, ref, cible, evt, disponibles):
    samples, rate, canaux = extrait["samples"], extrait["rate"], extrait["canaux"]
    brut = samples.tobytes()
    taches = []

    def general(nom):
        def run():
            t = time.time()
            d = comp_gen.comprimer(nom, brut)
            _, _, ext = comp_gen.meta_compresseur(nom)
            c = dict(famille="general", params={"nom": nom}, post=None, donnees=d, taille=len(d),
                     psnr=math.inf, ssim=1.0, psnr_onde=math.inf, snr=math.inf, ssim_onde=1.0, lsd=0.0,
                     identique=True, temps=time.time() - t, extension=ext)
            return [_statut(c, ref, cible)]
        return run

    for nom in list(comp_gen.COMPRESSEURS.keys()) + ["xz-delta4"]:
        lib, tech, _ = comp_gen.meta_compresseur(nom)
        if nom != "xz-delta" and disponibles[tech][0]:
            taches.append((lib, general(nom)))

    for fam, key in [("opus", "Opus"), ("ac3", "AC-3"), ("wmav2", "WMA"), ("dts", "DTS"),
                     ("amr_wb", "AMR"), ("amr_nb", "AMR")]:
        if disponibles[key][0]:
            taches.append((CODECS[fam][0], lambda f=fam: [chercher_debit(samples, rate, canaux, f, ref, cible)]))

    lignes = []
    for tech, (ok, msg) in disponibles.items():
        if not ok:
            l = _echec(tech, msg, indispo=True)
            lignes.append(l)
            evt("ligne", l)

    total = len(taches)
    fait = 0
    evt("etat", (f"Exploration audio : 0 / {total} techniques terminées...", 0, total))
    with ThreadPoolExecutor(max_workers=max(2, min(4, (os.cpu_count() or 4) // 2))) as pool:
        futs = {pool.submit(_tache, nom, f): nom for nom, f in taches}
        encodees = []
        for fut in as_completed(futs):
            fait += 1
            for c in fut.result():
                lignes.append(c)
                evt("ligne", c)
                if c["famille"] in CODECS and not c.get("erreur"):
                    encodees.append(c)
            evt("etat", (f"Exploration audio : {fait} / {total} ({futs[fut]})", fait, total))

    valides = [c for c in encodees if c["ok"]]
    if valides:
        base = min(valides, key=cle_rang)
        for nom, (_l, tech, *_r) in comp_gen.COMPRESSEURS.items():
            if nom != "xz-delta" and disponibles[tech][0]:
                c = appliquer_post(base, nom, ref, cible)
                lignes.append(c)
                evt("ligne", c)
    return lignes


def decrire(c):
    f, p = c["famille"], c["params"]
    comp, dec = [], []
    if f in CODECS:
        nom, ext, enc, _ = CODECS[f]
        comp.append(f"Encodage audio {nom} ({enc}) : {libelle_params(c)}")
        dec.append(f"décodage {nom} ({ext})")
    else:
        lib, _, _ = comp_gen.meta_compresseur(p["nom"])
        comp.append(f"{lib} appliqué directement aux octets du fichier audio")
        dec.append("décompression " + comp_gen.COURT[p["nom"]])
    if c.get("post"):
        lib, _, _ = comp_gen.meta_compresseur(c["post"])
        comp.append(f"{lib} appliqué au flux {CODECS[f][1]}")
        dec.insert(0, "décompression " + comp_gen.COURT[c["post"]])
    return comp, dec


def enregistrer_et_verifier(c, audio, octets_orig, dossier, stem):
    os.makedirs(dossier, exist_ok=True)
    chemin = os.path.join(dossier, f"{stem}_meilleur{c['extension'] or '.bin'}")
    with open(chemin, "wb") as f:
        f.write(c["donnees"])
    data = open(chemin, "rb").read()
    if c["famille"] == "general":
        octets = comp_gen.decomprimer(c["params"]["nom"], data)
        assert octets == octets_orig, "la décompression ne redonne pas le fichier audio d'origine"
        m = dict(psnr=math.inf, ssim=1.0, psnr_onde=math.inf, snr=math.inf, ssim_onde=1.0, lsd=0.0, identique=True)
        return chemin, audio["samples"], m
    if c.get("post"):
        data = comp_gen.decomprimer(c["post"], data)
    rest = decoder_audio(data, c["famille"], audio["rate"], audio["canaux"])
    m = mesurer(audio["samples"], rest, audio["rate"])
    return chemin, rest, m


def comparer(chemin, dossier_sortie, evt):
    evt("etat", ("Lecture du fichier audio...", 0, 1))
    audio = lire_wav_pcm(chemin)
    disque = audio["disque"]
    cible = (1 - OBJECTIF) * disque
    extrait = extrait_central(audio)
    entiere = extrait is audio
    disp = disponibilites()
    evt("info", dict(rate=audio["rate"], canaux=audio["canaux"], duree=audio["duree"],
                     disque=disque, cible=cible, entiere=entiere))

    lignes = explorer(extrait, extrait["disque"], (1 - OBJECTIF) * extrait["disque"], evt, disp)
    classees = sorted(lignes, key=cle_rang)
    evt("classement", classees)
    candidats = [c for c in classees if not c.get("indispo") and not c.get("erreur") and c["ok"]]
    vus, distincts = set(), []
    for c in [c for c in candidats if c["atteint"]] or candidats:
        cle = (c["famille"], tuple(sorted(c["params"].items())))
        if cle not in vus:
            vus.add(cle)
            distincts.append(c)
    finalistes = distincts[:3]
    if not finalistes:
        raise RuntimeError("Aucune combinaison ne respecte PSNR ≥ 35 dB et SSIM ≥ 0,95.")

    octets_orig = None
    valides = []
    for i, c in enumerate(finalistes, 1):
        evt("etat", (f"Validation sur l'audio entier : {nom_combinaison(c)} ({i} / {len(finalistes)})...", 0, 0))
        if entiere:
            v = c
        elif c["famille"] == "general":
            if octets_orig is None:
                octets_orig = open(chemin, "rb").read()
            t = time.time()
            d = comp_gen.comprimer(c["params"]["nom"], octets_orig)
            v = _statut(dict(c, donnees=d, taille=len(d), temps=time.time() - t,
                             psnr=math.inf, ssim=1.0, psnr_onde=math.inf, snr=math.inf, ssim_onde=1.0, lsd=0.0,
                             identique=True), disque, cible)
        else:
            v = chercher_debit(audio["samples"], audio["rate"], audio["canaux"], c["famille"], disque, cible)
            if c.get("post"):
                v = appliquer_post(v, c["post"], disque, cible)
        valides.append(v)
        evt("validation", v)

    best = min(valides, key=cle_rang)
    if best["famille"] == "general" and octets_orig is None:
        octets_orig = open(chemin, "rb").read()
    stem = os.path.splitext(os.path.basename(chemin))[0]
    evt("etat", ("Enregistrement, relecture et vérification du fichier audio...", 0, 0))
    sortie, rest, m = enregistrer_et_verifier(best, audio, octets_orig, dossier_sortie, stem)
    final = dict(best, taille=os.path.getsize(sortie), **m)
    _statut(final, disque, cible)
    comp, dec = decrire(final)
    evt("resultat", dict(cand=final, chemin=sortie, orig=audio["samples"], rest=rest, rate=audio["rate"],
                         disque=disque, cible=cible, etapes_compression=comp, etapes_decompression=dec,
                         valides=valides))


def compresser_manuel(chemin, dossier_sortie, choix, post, evt, debit=None):
    evt("etat", ("Lecture du fichier audio...", 0, 1))
    audio = lire_wav_pcm(chemin)
    disque = audio["disque"]
    cible = (1 - OBJECTIF) * disque
    disp = disponibilites()
    evt("info", dict(rate=audio["rate"], canaux=audio["canaux"], duree=audio["duree"],
                     disque=disque, cible=cible, entiere=True))

    octets_orig = None
    if choix in comp_gen.COMPRESSEURS or choix in ("xz-delta2", "xz-delta4"):
        lib, tech, ext = comp_gen.meta_compresseur(choix)
        if not disp[tech][0]:
            raise RuntimeError(f"{tech} non disponible : {disp[tech][1]}")
        evt("etat", (f"Compression manuelle : {lib}...", 0, 0))
        octets_orig = open(chemin, "rb").read()
        t = time.time()
        d = comp_gen.comprimer(choix, octets_orig)
        assert comp_gen.decomprimer(choix, d) == octets_orig, "aller-retour impossible"
        cand = _statut(dict(famille="general", params={"nom": choix}, post=None, donnees=d, taille=len(d),
                            psnr=math.inf, ssim=1.0, psnr_onde=math.inf, snr=math.inf, ssim_onde=1.0, lsd=0.0,
                            identique=True, temps=time.time() - t, extension=ext), disque, cible)
    else:
        nom_c, _, _, debits = CODECS[choix]
        tech_map = {"opus": "Opus", "ac3": "AC-3", "wmav2": "WMA", "dts": "DTS", "amr_wb": "AMR", "amr_nb": "AMR"}
        if not disp[tech_map[choix]][0]:
            raise RuntimeError(f"{tech_map[choix]} non disponible")
        if post:
            ptech = comp_gen.meta_compresseur(post)[1]
            if not disp[ptech][0]:
                raise RuntimeError(f"{ptech} non disponible : {disp[ptech][1]}")
        evt("etat", (f"Encodage manuel : {nom_c}...", 0, 0))
        if debit is None:
            cand = chercher_debit(audio["samples"], audio["rate"], audio["canaux"], choix, disque, cible)
            if post:
                cand = appliquer_post(cand, post, disque, cible)
        else:
            cand = eval_codec(audio["samples"], audio["rate"], audio["canaux"], choix, int(debit),
                              disque, cible, post=post)

    evt("ligne", cand)
    evt("validation", cand)
    stem = os.path.splitext(os.path.basename(chemin))[0]
    sortie, rest, m = enregistrer_et_verifier(cand, audio, octets_orig, dossier_sortie, stem)
    final = dict(cand, taille=os.path.getsize(sortie), **m)
    _statut(final, disque, cible)
    comp, dec = decrire(final)
    evt("resultat", dict(cand=final, chemin=sortie, orig=audio["samples"], rest=rest, rate=audio["rate"],
                         disque=disque, cible=cible, etapes_compression=comp, etapes_decompression=dec,
                         valides=[final]))
