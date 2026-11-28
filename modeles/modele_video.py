"""EXAMEN - VIDEO : comparaison des combinaisons de techniques, puis choix de la meilleure.

Objectif : reduire la video d'au moins 70 % PAR RAPPORT A SA TAILLE SUR DISQUE et pousser le taux de compression
au-dela de 70 % tant que la qualite reste conforme.
Regle de qualite : sans perte, ou avec perte si PSNR >= 35 dB ET SSIM >= 0,95 (mesures par image).

Techniques de la liste applicables a une video :
    H.265 (libx265), VP9 (libvpx-vp9), VP8 (libvpx)           (codecs video)
    Opus (libopus), AC-3 (ac3), WMA (wmav2), DTS (dca), AMR   (codecs audio pour la piste son)
    7-Zip (LZMA2 / PPMd), xz, Bzip, Brotli, LZ4               (compresseurs generaux)
Une COMBINAISON = un codec video + un codec audio (si piste son), suivis eventuellement d'un compresseur general.

Methode optimisee (parametres avances, sans plancher artificiel) :
  1. EXPLORATION rapide sur un extrait (~8 s au centre si la video depasse 12 s) :
     - Suppression des planchers fixes : le debit video peut descendre sous 25 kb/s (mode CRF etendu jusqu'a
       CRF 51 pour H.265 et CRF 63 pour VP9/VP8, GOP long -g 600, bframes=8/ref=5 ou lag-in-frames=25/arnr/tpl),
       et Opus s'adapte jusqu'a 6-12 kb/s mono si le budget global est tres serre.
     - Tant que PSNR >= 35,3 dB et SSIM >= 0,952, le CRF est pousse vers le haut (meme si -70 % n'est pas encore
       atteint sur une source a tres bas debit) jusqu'a trouver le taux de compression MAXIMAL conforme.
     - En cas de marge serree autour de 35 dB, bascule automatique sur un encodage 2 passes cible.
  2. CLASSEMENT : parmi les combinaisons conformes (>= 70 % et qualite OK), la meilleure est celle qui obtient
     la PLUS PETITE TAILLE (taux de compression maximal), a egalite le PSNR le plus haut.
  3. VALIDATION des 3 meilleures sur la video ENTIERE, puis verification aller-retour sur disque.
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

import cv2
import numpy as np

from . import compresseurs as comp_gen                               # noqa: E402
from . import metriques                                              # noqa: E402

OBJECTIF = 0.70
PSNR_MIN = 35.0
SSIM_MIN = 0.95
SEUIL_EXTRAIT_S = 12.0
DUREE_EXTRAIT_S = 8.0
MAX_FRAMES_EXPLO = 12
MAX_FRAMES_VALID = 24
MAX_OCTETS_GENERAL_EXPLO = 1_000_000
VERROU = threading.Lock()
DRAPEAUX = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
NULL_SINK = "NUL" if os.name == "nt" else "/dev/null"

taille_lisible = comp_gen.taille_lisible


# ====================================================================== ffmpeg & disponibilite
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
        "H.265": ("libx265" in encs, msg_ff),
        "VP9": ("libvpx-vp9" in encs, msg_ff),
        "VP8": ("libvpx" in encs, msg_ff),
        "Opus": ("libopus" in encs, msg_ff),
        "AC-3": ("ac3" in encs, msg_ff),
        "WMA": ("wmav2" in encs, msg_ff),
        "DTS": ("dca" in encs, msg_ff),
        "AMR": ("libvo_amrwbenc" in encs or "libopencore_amrnb" in encs, msg_ff),
    }
    d.update(comp_gen.disponibilites_generaux())
    return d


# ====================================================================== inspection & lecture video
def inspecter_video(chemin):
    """Retourne les metadonnees completes de la video."""
    cap = cv2.VideoCapture(chemin)
    if not cap.isOpened():
        raise ValueError("Impossible d'ouvrir cette vidéo.")
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
    nb_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    cap.release()

    exe = _exe_ffmpeg()
    duree = nb_frames / fps if (nb_frames > 0 and fps > 0) else 0.0
    a_audio, audio_canaux, audio_rate = False, 0, 44100
    codec_v, codec_a = "?", "aucune"
    bt709 = False
    if exe:
        p = subprocess.run([exe, "-hide_banner", "-i", chemin], capture_output=True, text=True,
                           errors="replace", creationflags=DRAPEAUX)
        txt = p.stderr
        m_dur = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", txt)
        if m_dur:
            duree = int(m_dur.group(1)) * 3600 + int(m_dur.group(2)) * 60 + float(m_dur.group(3))
        m_v = re.search(r"Stream #.*Video:\s*([^\n]+)", txt)
        if m_v:
            ligne_v = m_v.group(1)
            codec_v = ligne_v.split(",")[0].split("(")[0].strip()
            bt709 = "bt709" in ligne_v.lower()
        m_a = re.search(r"Stream #.*Audio:\s*([^,\s(]+).*?(\d+)\s*Hz,\s*([^,]+)", txt)
        if m_a:
            a_audio = True
            codec_a = m_a.group(1)
            audio_rate = int(m_a.group(2))
            audio_canaux = 1 if "mono" in m_a.group(3).lower() else 2
    if duree <= 0:
        duree = 1.0
    return dict(w=w, h=h, fps=fps, nb_frames=nb_frames, duree=duree, disque=os.path.getsize(chemin),
                a_audio=a_audio, audio_canaux=audio_canaux, audio_rate=audio_rate,
                codec_v=codec_v, codec_a=codec_a, bt709=bt709)


def lire_indices_specifiques(total_ref, max_ech):
    if total_ref <= max_ech:
        return list(range(total_ref))
    return [int(i) for i in np.linspace(0, total_ref - 1, max_ech, dtype=int)]


def lire_frames_par_indices(chemin, indices, w_cible=None, h_cible=None):
    cap = cv2.VideoCapture(chemin)
    if not cap.isOpened():
        raise ValueError(f"Impossible de lire la vidéo : {chemin}")
    cibles = set(indices)
    max_idx = max(indices)
    out = {}
    i = 0
    while i <= max_idx:
        ok, bgr = cap.read()
        if not ok:
            break
        if i in cibles:
            if w_cible and h_cible and (bgr.shape[1] != w_cible or bgr.shape[0] != h_cible):
                bgr = bgr[:h_cible, :w_cible]
            out[i] = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        i += 1
    cap.release()
    return out


def creer_extrait_reference(chemin, meta, dossier_tmp):
    """Extrait un segment central sans perte (FFV1 + PCM) pour l'exploration rapide."""
    exe = _exe_ffmpeg()
    t0 = max(0.0, (meta["duree"] - DUREE_EXTRAIT_S) / 2.0)
    extrait = os.path.join(dossier_tmp, "ref_extrait.mkv")
    cmd = [exe, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t0:.3f}", "-i", chemin,
           "-t", f"{DUREE_EXTRAIT_S:.3f}", "-c:v", "ffv1", "-level", "1", "-threads", "4"]
    cmd += ["-c:a", "pcm_s16le"] if meta["a_audio"] else ["-an"]
    cmd.append(extrait)
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", creationflags=DRAPEAUX)
    if r.returncode != 0:
        raise RuntimeError(f"Extraction extrait vidéo échouée : {r.stderr.strip()}")
    info = inspecter_video(extrait)
    info["bt709"] = meta.get("bt709", False)
    return extrait, info


# ====================================================================== audio auxiliaire & metriques
def _extraire_pcm(chemin, rate=22050, canaux=1):
    exe = _exe_ffmpeg()
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp_path = tmp.name
    try:
        r = subprocess.run([exe, "-hide_banner", "-loglevel", "error", "-y", "-i", chemin, "-vn",
                            "-acodec", "pcm_s16le", "-ar", str(rate), "-ac", str(canaux), tmp_path],
                           capture_output=True, text=True, errors="replace", creationflags=DRAPEAUX)
        if r.returncode != 0 or not os.path.exists(tmp_path):
            return None
        raw = open(tmp_path, "rb").read()
        p = raw.find(b"data")
        if p < 0:
            return None
        sz = struct.unpack("<I", raw[p + 4:p + 8])[0]
        return np.frombuffer(raw[p + 8:p + 8 + sz], dtype="<i2").copy()
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def _spec_psnr_ssim(a, b):
    if a is None or b is None or len(a) < 2048 or len(b) < 2048:
        return None, None
    max_lag = 2048
    start = min(11025, max(0, len(a) // 4))
    L = min(32768, len(a) - start - max_lag, len(b) - start - max_lag)
    if L >= 2048:
        x = a[start:start + L].astype(np.float64)
        y = b[start - max_lag:start + L + max_lag].astype(np.float64)
        lag = int(np.argmax(np.correlate(y, x, mode="valid"))) - max_lag
        if lag > 0:
            b = b[lag:]
        elif lag < 0:
            a = a[-lag:]
    n = min(len(a), len(b))
    if n < 2048:
        return None, None
    a, b = a[:n].astype(np.float64) / 32768.0, b[:n].astype(np.float64) / 32768.0
    win = np.hanning(1024)

    def spec(s):
        fr = np.lib.stride_tricks.sliding_window_view(s, 1024)[::256]
        mag = np.abs(np.fft.rfft(fr * win, axis=1)) / (win.sum() / 2)
        db = np.clip(20.0 * np.log10(np.maximum(mag, 1e-5)), -80.0, 0.0)
        return ((db + 80.0) * (255.0 / 80.0)).clip(0, 255).astype(np.uint8)

    ia, ib = spec(a), spec(b)
    m = min(len(ia), len(ib))
    with VERROU:
        res = metriques.calculer(ia[:m, :, None], ib[:m, :, None])
    return float(res["psnr"]), float(res["ssim"])


def mesurer_video(ref_frames_dict, chemin_dec, w, h, pcm_orig=None):
    indices = sorted(ref_frames_dict.keys())
    dec_dict = lire_frames_par_indices(chemin_dec, indices, w_cible=w, h_cible=h)
    psnrs, ssims, ident_tous = [], [], True
    for idx in indices:
        if idx not in dec_dict:
            continue
        with VERROU:
            m = metriques.calculer(ref_frames_dict[idx], dec_dict[idx])
        psnrs.append(m["psnr"])
        ssims.append(m["ssim"])
        ident_tous = ident_tous and m["identique"]
    if not psnrs:
        raise RuntimeError("Aucune frame comparable après décodage.")
    psnr_moy = math.inf if all(math.isinf(x) for x in psnrs) else float(np.mean([min(x, 100.0) for x in psnrs]))
    ssim_moy = float(np.mean(ssims))
    psnr_a, ssim_a = (None, None)
    if pcm_orig is not None:
        psnr_a, ssim_a = _spec_psnr_ssim(pcm_orig, _extraire_pcm(chemin_dec))
    return dict(psnr=psnr_moy, ssim=ssim_moy, psnr_min=float(min(psnrs)), ssim_min=float(min(ssims)),
                identique=ident_tous, nb_ech=len(psnrs), psnr_audio=psnr_a, ssim_audio=ssim_a)


# ====================================================================== codecs video & audio
VIDEO_CODECS = {
    "h265": ("H.265 (HEVC)", "H.265", "libx265", (18, 51)),
    "vp9": ("VP9", "VP9", "libvpx-vp9", (20, 63)),
    "vp8": ("VP8", "VP8", "libvpx", (12, 63)),
}

AUDIO_CODECS = {
    "opus": ("Opus", "Opus", "libopus", 20),
    "ac3": ("AC-3", "AC-3", "ac3", 96),
    "wmav2": ("WMA", "WMA", "wmav2", 48),
    "dts": ("DTS", "DTS", "dca", 384),
    "amr_wb": ("AMR-WB", "AMR", "libvo_amrwbenc", 24),
    "aucun": ("Sans audio", None, None, 0),
}


def conteneur_pour(cv, ca):
    if cv in ("vp9", "vp8") and ca in ("opus", "aucun"):
        return ".webm"
    return ".mkv"


def _args_audio(ca, debit_a, meta):
    if not meta["a_audio"] or ca == "aucun":
        return ["-an"]
    if ca == "opus":
        ac = ["-ac", "1"] if debit_a <= 16 else []
        return ["-c:a", "libopus", "-b:a", f"{max(6, int(debit_a))}k",
                "-vbr", "on", "-compression_level", "10", "-application", "audio"] + ac
    if ca == "ac3":
        sr = 48000 if meta["audio_rate"] % 8000 == 0 else 44100
        return ["-c:a", "ac3", "-ar", str(sr), "-b:a", f"{max(96, int(debit_a))}k"]
    if ca == "wmav2":
        return ["-c:a", "wmav2", "-ac", str(min(2, max(1, meta["audio_canaux"]))), "-b:a", f"{max(32, int(debit_a))}k"]
    if ca == "dts":
        sr = 48000 if meta["audio_rate"] % 8000 == 0 else 44100
        return ["-c:a", "dca", "-strict", "-2", "-ar", str(sr), "-b:a", f"{max(384, int(debit_a))}k"]
    if ca == "amr_wb":
        return ["-c:a", "libvo_amrwbenc", "-ar", "16000", "-ac", "1", "-b:a", "23850"]
    raise ValueError(ca)


def _vf_paire(meta):
    if (meta["w"] % 2) or (meta["h"] % 2):
        return ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"]
    return []


def _tags_couleur(meta):
    if meta.get("bt709"):
        return ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
    return []


def encoder_video_crf(chemin_src, meta, cv, ca, crf, debit_a, dossier_tmp, rapide=False):
    """Encodage 1 passe a CRF pousse (GOP 600, bframes=8, ref=5, tpl=1, arnr) pour max compression et vitesse."""
    exe = _exe_ffmpeg()
    ext = conteneur_pour(cv, ca)
    sortie = os.path.join(dossier_tmp, f"enc_{cv}_{ca}_crf{crf}{ext}")
    vf = _vf_paire(meta)
    col = _tags_couleur(meta)
    gop = ["-g", "600"]

    if cv == "h265":
        preset = "fast" if rapide else ("medium" if meta["duree"] > 90 else "slow")
        x265_p = "log-level=error:aq-mode=2:bframes=8:b-adapt=2:ref=5"
        v = vf + gop + col + ["-c:v", "libx265", "-preset", preset, "-tune", "ssim",
                              "-crf", str(int(crf)), "-pix_fmt", "yuv420p", "-x265-params", x265_p]
    elif cv == "vp9":
        cu = "4" if rapide else ("3" if meta["duree"] > 90 else "2")
        v = vf + gop + col + ["-c:v", "libvpx-vp9", "-crf", str(int(crf)), "-b:v", "0", "-deadline", "good",
                              "-cpu-used", cu, "-row-mt", "1", "-auto-alt-ref", "1", "-lag-in-frames", "25",
                              "-arnr-maxframes", "7", "-arnr-strength", "4", "-enable-tpl", "1",
                              "-aq-mode", "0", "-pix_fmt", "yuv420p"]
    elif cv == "vp8":
        cu = "5" if rapide else "3"
        v = vf + gop + ["-c:v", "libvpx", "-crf", str(int(crf)), "-b:v", "2500k", "-qmin", "4", "-qmax", "63",
                        "-auto-alt-ref", "1", "-lag-in-frames", "25", "-deadline", "good",
                        "-cpu-used", cu, "-pix_fmt", "yuv420p"]
    else:
        raise ValueError(cv)

    cmd = [exe, "-hide_banner", "-loglevel", "error", "-y", "-i", chemin_src] + v + _args_audio(ca, debit_a, meta) + [sortie]
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", creationflags=DRAPEAUX)
    if r.returncode != 0 or not os.path.exists(sortie):
        raise RuntimeError(f"Échec encodage CRF {cv}+{ca} : {r.stderr.strip()[:260]}")
    return sortie


def encoder_video_2passes(chemin_src, meta, cv, ca, bv_kbps, debit_a, dossier_tmp, rapide=False):
    """Encodage 2 passes sans plancher (descend jusqu'a 4 kb/s si besoin) pour les cas serres."""
    exe = _exe_ffmpeg()
    bv = max(4, int(bv_kbps))
    ext = conteneur_pour(cv, ca)
    sortie = os.path.join(dossier_tmp, f"enc_{cv}_{ca}_{bv}{ext}")
    passlog = os.path.join(dossier_tmp, f"pass_{cv}_{ca}_{bv}")
    vf = _vf_paire(meta)
    col = _tags_couleur(meta)
    gop = ["-g", "600"]

    if cv == "h265":
        preset = "fast" if rapide else ("medium" if meta["duree"] > 90 else "slow")
        x265_p = "log-level=error:aq-mode=2:bframes=8:b-adapt=2:ref=5"
        v1 = vf + gop + ["-c:v", "libx265", "-preset", preset, "-tune", "ssim", "-b:v", f"{bv}k",
                         "-pass", "1", "-passlogfile", passlog, "-x265-params", x265_p]
        v2 = vf + gop + col + ["-c:v", "libx265", "-preset", preset, "-tune", "ssim", "-b:v", f"{bv}k",
                               "-pass", "2", "-passlogfile", passlog, "-pix_fmt", "yuv420p", "-x265-params", x265_p]
    elif cv == "vp9":
        cu1 = "5" if rapide else "4"
        cu2 = "4" if rapide else ("3" if meta["duree"] > 90 else "2")
        v1 = vf + gop + ["-c:v", "libvpx-vp9", "-b:v", f"{bv}k", "-pass", "1", "-passlogfile", passlog,
                         "-deadline", "good", "-cpu-used", cu1, "-row-mt", "1", "-pix_fmt", "yuv420p"]
        v2 = vf + gop + col + ["-c:v", "libvpx-vp9", "-b:v", f"{bv}k", "-pass", "2", "-passlogfile", passlog,
                               "-deadline", "good", "-cpu-used", cu2, "-row-mt", "1", "-auto-alt-ref", "1",
                               "-lag-in-frames", "25", "-arnr-maxframes", "7", "-arnr-strength", "4",
                               "-enable-tpl", "1", "-aq-mode", "0", "-pix_fmt", "yuv420p"]
    elif cv == "vp8":
        cu = "5" if rapide else "3"
        v1 = vf + gop + ["-c:v", "libvpx", "-b:v", f"{bv}k", "-pass", "1", "-passlogfile", passlog,
                         "-deadline", "good", "-cpu-used", cu, "-pix_fmt", "yuv420p"]
        v2 = vf + gop + ["-c:v", "libvpx", "-b:v", f"{bv}k", "-pass", "2", "-passlogfile", passlog,
                         "-deadline", "good", "-cpu-used", cu, "-qmin", "4", "-qmax", "63", "-pix_fmt", "yuv420p"]
    else:
        raise ValueError(cv)

    fmt_p1 = "matroska" if cv == "h265" else "webm"
    cmd1 = [exe, "-hide_banner", "-loglevel", "error", "-y", "-i", chemin_src] + v1 + ["-an", "-f", fmt_p1, NULL_SINK]
    r1 = subprocess.run(cmd1, capture_output=True, text=True, errors="replace", creationflags=DRAPEAUX)
    if r1.returncode != 0:
        raise RuntimeError(f"Échec passe 1 {cv}+{ca} : {r1.stderr.strip()[:260]}")

    cmd2 = [exe, "-hide_banner", "-loglevel", "error", "-y", "-i", chemin_src] + v2 + _args_audio(ca, debit_a, meta) + [sortie]
    r2 = subprocess.run(cmd2, capture_output=True, text=True, errors="replace", creationflags=DRAPEAUX)
    if r2.returncode != 0 or not os.path.exists(sortie):
        raise RuntimeError(f"Échec passe 2 {cv}+{ca} : {r2.stderr.strip()[:260]}")
    return sortie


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
    if c["famille"] == "general":
        base = comp_gen.COURT[c["params"]["nom"]]
    else:
        cv = VIDEO_CODECS[c["famille"]][0]
        ca = c["params"].get("ca", "aucun")
        base = f"{cv} + {AUDIO_CODECS[ca][0]}" if ca != "aucun" else f"{cv} (sans audio)"
    return base + (f" + {comp_gen.COURT[c['post']]}" if c.get("post") else "")


def libelle_params(c):
    p, f = c["params"], c["famille"]
    if f == "general":
        return "niveau maximal · sur les octets du fichier"
    parts = [f"CRF {p['val']}" if p.get("mode") == "crf" else f"vidéo {p['val']} kb/s (2 passes)"]
    if p.get("ca") and p["ca"] != "aucun":
        parts.append(f"audio {p['debit_a']} kb/s")
    parts.append(p.get("conteneur", ""))
    return " · ".join(x for x in parts if x)


def cle_rang(c):
    """Classement : parmi les conformes (>= 70 % et qualite OK), on retient la PLUS PETITE TAILLE
    (taux de compression maximal au-dela de 70 %), a egalite le PSNR le plus haut."""
    if c.get("indispo") or c.get("erreur"):
        return (3, 0, 0)
    q = math.inf if c["identique"] else c["psnr"]
    if c["ok"] and c["atteint"]:
        return (0, c["taille"], -q)
    if c["ok"]:
        return (1, c["taille"], 0)
    if c["atteint"]:
        return (2, -q, c["taille"])
    return (2, c["taille"], 0)


def verdict(c, meilleur=False):
    if c.get("indispo"):
        return "non disponible : " + c["message"]
    if c.get("erreur"):
        return "échec : " + c["erreur"]
    if not c["ok"] and not c["atteint"]:
        return f"✘ −70 % et qualité insuffisants (PSNR ≥ {PSNR_MIN:.0f} dB, SSIM ≥ {SSIM_MIN})"
    if not c["ok"]:
        return f"✘ qualité insuffisante (PSNR ≥ {PSNR_MIN:.0f} dB et SSIM ≥ {SSIM_MIN} exigés)"
    if not c["atteint"]:
        return "✘ −70 % non atteint"
    return "★ MEILLEURE COMBINAISON (taux max conforme)" if meilleur else "✔ conforme (qualité OK)"


def _debit_audio_adapte(ca, meta, cible):
    if not meta["a_audio"] or ca == "aucun":
        return 0
    if ca == "amr_wb":
        return 24
    if ca == "dts":
        return 384
    if ca == "ac3":
        return 96
    if ca == "wmav2":
        return 32
    budget_total_kbps = (cible * 8.0) / (1000.0 * max(0.5, meta["duree"]))
    if budget_total_kbps < 40:
        return 8
    if budget_total_kbps < 80:
        return 12
    return max(16, min(48, int(budget_total_kbps * 0.12)))


def eval_combinaison(chemin_src, meta, ref_frames, pcm_orig, cv, ca, mode, val, debit_a, ref, cible, post=None, rapide=False):
    t = time.time()
    ext = conteneur_pour(cv, ca)
    with tempfile.TemporaryDirectory() as d:
        if mode == "crf":
            sortie = encoder_video_crf(chemin_src, meta, cv, ca, val, debit_a, d, rapide=rapide)
        else:
            sortie = encoder_video_2passes(chemin_src, meta, cv, ca, val, debit_a, d, rapide=rapide)
        donnees = open(sortie, "rb").read()
        mes = mesurer_video(ref_frames, sortie, meta["w"], meta["h"], pcm_orig=pcm_orig)
    c = dict(
        famille=cv,
        params=dict(ca=ca, mode=mode, val=val, debit_a=debit_a, conteneur=ext),
        post=None, donnees=donnees, taille=len(donnees), extension=ext,
        psnr=mes["psnr"], ssim=mes["ssim"], psnr_min=mes["psnr_min"], ssim_min=mes["ssim_min"],
        identique=mes["identique"], psnr_audio=mes["psnr_audio"], ssim_audio=mes["ssim_audio"],
    )
    if post:
        d_post = comp_gen.comprimer(post, donnees)
        c["post"] = post
        c["donnees"] = d_post
        c["taille"] = len(d_post)
        c["extension"] = ext + comp_gen.meta_compresseur(post)[2]
    c["temps"] = time.time() - t
    return _statut(c, ref, cible)


def appliquer_post(c, post, ref, cible):
    t = time.time()
    d = comp_gen.comprimer(post, c["donnees"])
    n = dict(c)
    n.update(post=post, donnees=d, taille=len(d), extension=c["extension"] + comp_gen.meta_compresseur(post)[2],
             temps=c["temps"] + (time.time() - t))
    return _statut(n, ref, cible)


# ====================================================================== recherche optimisee (CRF max + fallback 2 passes)
def _crf_initial(cv, ref, meta):
    src_kbps = (ref * 8.0) / (1000.0 * max(0.5, meta["duree"]))
    if cv == "h265":
        return 44 if src_kbps <= 150 else (35 if src_kbps <= 650 else 31)
    if cv == "vp9":
        return 54 if src_kbps <= 150 else (43 if src_kbps <= 650 else 36)
    return 52 if src_kbps <= 150 else (42 if src_kbps <= 650 else 34)


def chercher_reglage(chemin_src, meta, ref_frames, pcm_orig, cv, ca, ref, cible, rapide=True, pousser_max=True):
    """Cherche le PLUS GRAND CRF (plus petite taille) qui respecte PSNR >= 35 dB et SSIM >= 0,95,
    puis ajuste par 2 passes si la frontiere est serree."""
    t_start = time.time()
    debit_a = _debit_audio_adapte(ca, meta, cible)
    budget_tot_kbps = (cible * 8.0) / (1000.0 * max(0.5, meta["duree"]))

    if not pousser_max:
        # Mode rapide pour les variantes audio alternatives (AC-3, WMA, AMR-WB, DTS)
        bv = max(4, int(budget_tot_kbps * 0.96 - debit_a))
        c = eval_combinaison(chemin_src, meta, ref_frames, pcm_orig, cv, ca, "bitrate", bv, debit_a, ref, cible, rapide=rapide)
        c["temps"] = time.time() - t_start
        return c

    crf_min, crf_max = VIDEO_CODECS[cv][3]
    cache = {}
    psnr_seuil = PSNR_MIN + (0.3 if rapide else 0.05)
    ssim_seuil = SSIM_MIN + (0.002 if rapide else 0.0005)

    def f_crf(crf):
        crf = max(crf_min, min(crf_max, int(crf)))
        if crf not in cache:
            cache[crf] = eval_combinaison(chemin_src, meta, ref_frames, pcm_orig, cv, ca,
                                          "crf", crf, debit_a, ref, cible, rapide=rapide)
        return cache[crf]

    def est_sur(c):
        return c["identique"] or (c["psnr"] >= psnr_seuil and c["ssim"] >= ssim_seuil)

    crf = _crf_initial(cv, ref, meta)
    cur = f_crf(crf)

    if est_sur(cur):
        # Pousser vers le HAUT (CRF croissant -> taille plus petite), meme si -70% pas encore atteint !
        lo_ok = crf
        hi_ko = None
        for _ in range(4):
            if lo_ok >= crf_max:
                break
            marge = 20.0 if cur["identique"] else (cur["psnr"] - psnr_seuil)
            pas = 10 if marge > 10 else (6 if marge > 4.5 else (3 if marge > 1.8 else 2))
            suiv = min(crf_max, lo_ok + pas)
            if suiv == lo_ok:
                break
            c2 = f_crf(suiv)
            if est_sur(c2):
                lo_ok = suiv
                cur = c2
                if cur["psnr"] < psnr_seuil + 0.8 and cur["atteint"]:
                    break
            else:
                hi_ko = suiv
                break
        # Dichotomie courte (2 pas max) entre lo_ok et hi_ko pour gagner encore des octets
        if hi_ko is not None:
            for _ in range(2):
                if hi_ko - lo_ok <= 1:
                    break
                mid = (lo_ok + hi_ko) // 2
                cm = f_crf(mid)
                if est_sur(cm):
                    lo_ok = mid
                    cur = cm
                else:
                    hi_ko = mid
        best = cache[lo_ok]
    else:
        # Trop degrade au CRF initial -> descendre le CRF pour retrouver >= 35 dB / 0,95
        best = cur
        hi_ko = crf
        lo_ok = None
        for pas in (5, 6, 8):
            suiv = max(crf_min, hi_ko - pas)
            if suiv == hi_ko:
                break
            c2 = f_crf(suiv)
            if est_sur(c2):
                lo_ok = suiv
                best = c2
                break
            hi_ko = suiv
        if lo_ok is not None and hi_ko - lo_ok > 2:
            mid = (lo_ok + hi_ko) // 2
            cm = f_crf(mid)
            if est_sur(cm):
                best = cm

    # Si aucune passe CRF n'a reussi simultanement -70 % et la qualite (cas tres serre), tenter 1 encodage 2 passes cible
    if not (best["ok"] and best["atteint"]):
        bv = max(4, int(budget_tot_kbps * 0.95 - debit_a))
        c2p = eval_combinaison(chemin_src, meta, ref_frames, pcm_orig, cv, ca,
                               "bitrate", bv, debit_a, ref, cible, rapide=rapide)
        if cle_rang(c2p) < cle_rang(best):
            best = c2p

    best["temps"] = time.time() - t_start
    return best


# ====================================================================== phase 1 : exploration
def _echec(nom_tech, message, indispo=False):
    return dict(famille="?", params={}, post=None, indispo=indispo, erreur=None if indispo else message,
                message=message, nom_force=nom_tech, taille=0, psnr=0, ssim=0, psnr_min=0, ssim_min=0,
                identique=False, ok=False, atteint=False, reduction=0, type="—", temps=0, donnees=b"", extension="")


def _tache(nom, fonction):
    try:
        return fonction()
    except Exception as e:
        traceback.print_exc()
        return [_echec(nom, f"{type(e).__name__}: {e}")]


def explorer(chemin_orig, chemin_src, meta_e, ref_frames, pcm_orig, ref_e, cible_e, evt, disponibles):
    with open(chemin_orig, "rb") as f:
        octets_gen = f.read(MAX_OCTETS_GENERAL_EXPLO)
    ref_gen = len(octets_gen)
    cible_gen = (1 - OBJECTIF) * ref_gen

    taches = []

    def general(nom):
        def run():
            t = time.time()
            d = comp_gen.comprimer(nom, octets_gen)
            _, _, ext = comp_gen.meta_compresseur(nom)
            c = dict(famille="general", params={"nom": nom}, post=None, donnees=d, taille=len(d),
                     psnr=math.inf, ssim=1.0, psnr_min=math.inf, ssim_min=1.0, identique=True,
                     temps=time.time() - t, extension=ext, psnr_audio=None, ssim_audio=None)
            return [_statut(c, ref_gen, cible_gen)]
        return run

    for nom, (lib, tech, *_r) in comp_gen.COMPRESSEURS.items():
        if nom != "xz-delta" and disponibles[tech][0]:
            taches.append((lib, general(nom)))

    if meta_e["a_audio"]:
        budget_kbps = (cible_e * 8.0) / (1000.0 * max(0.5, meta_e["duree"]))
        paires = [("h265", "opus"), ("vp9", "opus"), ("vp8", "opus"),
                  ("h265", "amr_wb"), ("h265", "wmav2"), ("h265", "ac3")]
        if budget_kbps >= 320:
            paires.append(("h265", "dts"))
        else:
            paires.append(("h265", "dts"))
    else:
        paires = [("h265", "aucun"), ("vp9", "aucun"), ("vp8", "aucun")]

    for cv, ca in paires:
        t_v = VIDEO_CODECS[cv][1]
        t_a = AUDIO_CODECS[ca][1]
        if not disponibles[t_v][0] or (t_a and not disponibles[t_a][0]):
            continue
        nom_paire = f"{t_v} + {t_a}" if t_a else t_v
        pousser = (ca in ("opus", "aucun"))
        taches.append((nom_paire, lambda v=cv, a=ca, p=pousser: [chercher_reglage(
            chemin_src, meta_e, ref_frames, pcm_orig, v, a, ref_e, cible_e, rapide=True, pousser_max=p)]))

    lignes = []
    for tech, (ok, msg) in disponibles.items():
        if not ok:
            l = _echec(tech, msg, indispo=True)
            lignes.append(l)
            evt("ligne", l)

    total = len(taches)
    fait = 0
    evt("etat", (f"Exploration vidéo : 0 / {total} combinaisons terminées...", 0, total))
    with ThreadPoolExecutor(max_workers=min(3, max(2, (os.cpu_count() or 4) // 4))) as pool:
        futs = {pool.submit(_tache, nom, f): nom for nom, f in taches}
        encodees = []
        for fut in as_completed(futs):
            fait += 1
            for c in fut.result():
                lignes.append(c)
                evt("ligne", c)
                if c["famille"] in VIDEO_CODECS and not c.get("erreur"):
                    encodees.append(c)
            evt("etat", (f"Exploration vidéo : {fait} / {total} terminées ({futs[fut]})", fait, total))

    valides = [c for c in encodees if c["ok"]] or encodees
    if valides:
        base = min(valides, key=cle_rang)
        for nom in ("xz", "bzip2", "brotli", "lz4", "7z-lzma2", "7z-ppmd"):
            tech = comp_gen.meta_compresseur(nom)[1]
            if disponibles[tech][0]:
                c = appliquer_post(base, nom, ref_e, cible_e)
                lignes.append(c)
                evt("ligne", c)
    return lignes


# ====================================================================== validation & aller-retour
def decrire(c):
    f, p = c["famille"], c["params"]
    comp, dec = [], []
    if f == "general":
        lib, _, _ = comp_gen.meta_compresseur(p["nom"])
        comp.append(f"{lib} appliqué directement aux octets du fichier vidéo")
        dec.append("décompression " + comp_gen.COURT[p["nom"]])
        return comp, dec
    cv = VIDEO_CODECS[f][0]
    mode = f"CRF {p['val']} (GOP 600)" if p["mode"] == "crf" else f"débit cible {p['val']} kb/s (2 passes, GOP 600)"
    comp.append(f"Vidéo {cv} ({VIDEO_CODECS[f][2]}) : {mode}, pixel yuv420p")
    ca = p.get("ca", "aucun")
    if ca != "aucun":
        comp.append(f"Audio {AUDIO_CODECS[ca][0]} ({AUDIO_CODECS[ca][2]}) : {p['debit_a']} kb/s")
    comp.append(f"Conteneur {p.get('conteneur', '.mkv')}")
    dec.append(f"démuxage {p.get('conteneur', '.mkv')} + décodage vidéo {cv}" +
               (f" et audio {AUDIO_CODECS[ca][0]}" if ca != "aucun" else ""))
    if c.get("post"):
        lib, _, _ = comp_gen.meta_compresseur(c["post"])
        comp.append(f"{lib} appliqué au fichier vidéo")
        dec.insert(0, "décompression " + comp_gen.COURT[c["post"]])
    return comp, dec


def enregistrer_et_verifier(c, chemin_orig, meta, ref_frames, pcm_orig, octets_orig, dossier, stem):
    os.makedirs(dossier, exist_ok=True)
    chemin = os.path.join(dossier, f"{stem}_meilleur{c['extension'] or '.bin'}")
    with open(chemin, "wb") as f:
        f.write(c["donnees"])
    data = open(chemin, "rb").read()
    if c["famille"] == "general":
        octets = comp_gen.decomprimer(c["params"]["nom"], data)
        assert octets == octets_orig, "la décompression ne redonne pas le fichier vidéo d'origine"
        idx = sorted(ref_frames.keys())
        return chemin, [ref_frames[i] for i in idx], [ref_frames[i] for i in idx], dict(
            psnr=math.inf, ssim=1.0, psnr_min=math.inf, ssim_min=1.0, identique=True, psnr_audio=None, ssim_audio=None)

    with tempfile.TemporaryDirectory() as d:
        if c.get("post"):
            data = comp_gen.decomprimer(c["post"], data)
        tmp_vid = os.path.join(d, "relue" + conteneur_pour(c["famille"], c["params"].get("ca", "aucun")))
        open(tmp_vid, "wb").write(data)
        mes = mesurer_video(ref_frames, tmp_vid, meta["w"], meta["h"], pcm_orig=pcm_orig)
        idx = sorted(ref_frames.keys())
        dec_dict = lire_frames_par_indices(tmp_vid, idx, w_cible=meta["w"], h_cible=meta["h"])
        orig_list = [ref_frames[i] for i in idx if i in dec_dict]
        rest_list = [dec_dict[i] for i in idx if i in dec_dict]
    return chemin, orig_list, rest_list, mes


# ====================================================================== orchestration
def _preparer_refs(chemin, meta, max_ech):
    cap = cv2.VideoCapture(chemin)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    if total <= 0:
        total = 0
        while cap.read()[0]:
            total += 1
    cap.release()
    indices = lire_indices_specifiques(total, max_ech)
    ref_frames = lire_frames_par_indices(chemin, indices, w_cible=meta["w"], h_cible=meta["h"])
    pcm_orig = _extraire_pcm(chemin) if meta["a_audio"] else None
    return ref_frames, pcm_orig


def comparer(chemin, dossier_sortie, evt):
    evt("etat", ("Analyse de la vidéo...", 0, 1))
    meta = inspecter_video(chemin)
    disque = meta["disque"]
    cible = (1 - OBJECTIF) * disque
    disp = disponibilites()
    entiere = meta["duree"] <= SEUIL_EXTRAIT_S
    evt("info", dict(meta=meta, entiere=entiere, cible=cible, duree_extrait=meta["duree"] if entiere else DUREE_EXTRAIT_S))

    with tempfile.TemporaryDirectory() as d_tmp:
        if entiere:
            src_explo, meta_e = chemin, meta
            ref_e, cible_e = disque, cible
            evt("etat", ("Lecture des images de référence...", 0, 1))
            ref_frames_e, pcm_e = _preparer_refs(src_explo, meta_e, MAX_FRAMES_EXPLO)
        else:
            evt("etat", ("Extraction de l'extrait central (~8 s) pour l'exploration...", 0, 0))
            src_explo, meta_e = creer_extrait_reference(chemin, meta, d_tmp)
            ratio = meta_e["duree"] / meta["duree"]
            ref_e = disque * ratio
            cible_e = cible * ratio
            ref_frames_e, pcm_e = _preparer_refs(src_explo, meta_e, MAX_FRAMES_EXPLO)

        lignes = explorer(chemin, src_explo, meta_e, ref_frames_e, pcm_e, ref_e, cible_e, evt, disp)

    classees = sorted(lignes, key=cle_rang)
    evt("classement", classees)
    tous_valides = [c for c in classees if not c.get("indispo") and not c.get("erreur")]
    if not tous_valides:
        raise RuntimeError("Toutes les techniques vidéo ont échoué.")

    conformes = [c for c in tous_valides if c["ok"] and c["atteint"]]
    atteints_video = [c for c in tous_valides if c["famille"] in VIDEO_CODECS and c["atteint"]]
    atteints_video.sort(key=lambda c: (-c["psnr"], -c["ssim"], c["taille"]))
    pool = conformes or atteints_video or [c for c in tous_valides if c["famille"] in VIDEO_CODECS] or tous_valides
    vus, distincts = set(), []
    for c in pool:
        cle = (c["famille"], c["params"].get("ca"), c["params"].get("nom"))
        if cle not in vus:
            vus.add(cle)
            distincts.append(c)
    finalistes = distincts[:3]

    evt("etat", ("Lecture des images de référence sur la vidéo entière...", 0, 0))
    ref_frames_full, pcm_full = _preparer_refs(chemin, meta, MAX_FRAMES_VALID)
    octets_orig = None
    valides = []
    for i, c in enumerate(finalistes, 1):
        evt("etat", (f"Validation sur la vidéo entière : {nom_combinaison(c)} ({i} / {len(finalistes)})...", 0, 0))
        if c["famille"] == "general":
            if octets_orig is None:
                octets_orig = open(chemin, "rb").read()
            t = time.time()
            d = comp_gen.comprimer(c["params"]["nom"], octets_orig)
            v = _statut(dict(c, donnees=d, taille=len(d), temps=time.time() - t,
                             psnr=math.inf, ssim=1.0, psnr_min=math.inf, ssim_min=1.0, identique=True),
                        disque, cible)
        else:
            mode = c["params"]["mode"]
            val = c["params"]["val"]
            deb_a = c["params"]["debit_a"]
            v = eval_combinaison(chemin, meta, ref_frames_full, pcm_full,
                                 c["famille"], c["params"]["ca"], mode, val, deb_a, disque, cible, rapide=False)
            # Ajustement leger si la validation sur la video entiere depasse ou perd un peu en qualite
            if mode == "crf" and not (v["ok"] and v["atteint"]):
                crf_min, crf_max = VIDEO_CODECS[c["famille"]][3]
                if v["ok"] and not v["atteint"] and val < crf_max:
                    val2 = min(crf_max, val + 4)
                    v2 = eval_combinaison(chemin, meta, ref_frames_full, pcm_full,
                                          c["famille"], c["params"]["ca"], "crf", val2, deb_a, disque, cible, rapide=False)
                    if cle_rang(v2) < cle_rang(v):
                        v = v2
                elif not v["ok"] and val > crf_min:
                    val2 = max(crf_min, val - 3)
                    v2 = eval_combinaison(chemin, meta, ref_frames_full, pcm_full,
                                          c["famille"], c["params"]["ca"], "crf", val2, deb_a, disque, cible, rapide=False)
                    if cle_rang(v2) < cle_rang(v):
                        v = v2
            if c.get("post"):
                vp = appliquer_post(v, c["post"], disque, cible)
                if vp["taille"] < v["taille"]:
                    v = vp
        valides.append(v)
        evt("validation", v)

    best = min(valides, key=cle_rang)
    if best["famille"] == "general" and octets_orig is None:
        octets_orig = open(chemin, "rb").read()
    stem = os.path.splitext(os.path.basename(chemin))[0]
    evt("etat", ("Enregistrement, relecture et vérification de la vidéo gagnante...", 0, 0))
    sortie, orig_imgs, rest_imgs, mes = enregistrer_et_verifier(
        best, chemin, meta, ref_frames_full, pcm_full, octets_orig, dossier_sortie, stem)
    final = dict(best)
    final.update(taille=os.path.getsize(sortie), psnr=mes["psnr"], ssim=mes["ssim"],
                 psnr_min=mes["psnr_min"], ssim_min=mes["ssim_min"], identique=mes["identique"],
                 psnr_audio=mes["psnr_audio"], ssim_audio=mes["ssim_audio"])
    _statut(final, disque, cible)
    comp, dec = decrire(final)
    evt("resultat", dict(cand=final, chemin=sortie, orig_frames=orig_imgs, rest_frames=rest_imgs,
                         fps=meta["fps"], disque=disque, cible=cible,
                         etapes_compression=comp, etapes_decompression=dec, valides=valides))


def compresser_manuel(chemin, dossier_sortie, cv, ca, post, evt, crf=None, debit_audio=None):
    """Compresse la video avec UNE combinaison choisie manuellement (sans comparaison globale)."""
    evt("etat", ("Analyse de la vidéo...", 0, 1))
    meta = inspecter_video(chemin)
    disque = meta["disque"]
    cible = (1 - OBJECTIF) * disque
    disp = disponibilites()
    evt("info", dict(meta=meta, entiere=True, cible=cible, duree_extrait=meta["duree"]))

    octets_orig = None
    ref_frames_full, pcm_full = _preparer_refs(chemin, meta, MAX_FRAMES_VALID)

    if cv in comp_gen.COMPRESSEURS:
        lib, tech, ext, *_ = comp_gen.COMPRESSEURS[cv]
        if not disp[tech][0]:
            raise RuntimeError(f"{tech} non disponible : {disp[tech][1]}")
        evt("etat", (f"Compression manuelle : {lib}...", 0, 0))
        octets_orig = open(chemin, "rb").read()
        t = time.time()
        d = comp_gen.comprimer(cv, octets_orig)
        assert comp_gen.decomprimer(cv, d) == octets_orig, "aller-retour impossible"
        cand = _statut(dict(famille="general", params={"nom": cv}, post=None, donnees=d, taille=len(d),
                            psnr=math.inf, ssim=1.0, psnr_min=math.inf, ssim_min=1.0, identique=True,
                            temps=time.time() - t, extension=ext, psnr_audio=None, ssim_audio=None),
                       disque, cible)
    else:
        t_v = VIDEO_CODECS[cv][1]
        if not disp[t_v][0]:
            raise RuntimeError(f"{t_v} non disponible : {disp[t_v][1]}")
        ca_eff = ca if meta["a_audio"] else "aucun"
        t_a = AUDIO_CODECS[ca_eff][1]
        if t_a and not disp[t_a][0]:
            raise RuntimeError(f"{t_a} non disponible : {disp[t_a][1]}")
        if post:
            _, ptech, _ = comp_gen.meta_compresseur(post)
            if not disp[ptech][0]:
                raise RuntimeError(f"{ptech} non disponible : {disp[ptech][1]}")

        evt("etat", (f"Encodage manuel : {t_v}" + (f" + {t_a}" if t_a else "") + "...", 0, 0))
        if crf is None:
            cand = chercher_reglage(chemin, meta, ref_frames_full, pcm_full, cv, ca_eff, disque, cible,
                                    rapide=False, pousser_max=True)
        else:
            deb = int(debit_audio) if debit_audio else _debit_audio_adapte(ca_eff, meta, cible)
            cand = eval_combinaison(chemin, meta, ref_frames_full, pcm_full, cv, ca_eff,
                                    "crf", int(crf), deb, disque, cible)
        if post:
            cand = appliquer_post(cand, post, disque, cible)

    evt("ligne", cand)
    evt("validation", cand)
    stem = os.path.splitext(os.path.basename(chemin))[0]
    evt("etat", ("Enregistrement, relecture et vérification de la vidéo...", 0, 0))
    sortie, orig_imgs, rest_imgs, mes = enregistrer_et_verifier(
        cand, chemin, meta, ref_frames_full, pcm_full, octets_orig, dossier_sortie, stem)
    final = dict(cand)
    final.update(taille=os.path.getsize(sortie), psnr=mes["psnr"], ssim=mes["ssim"],
                 psnr_min=mes["psnr_min"], ssim_min=mes["ssim_min"], identique=mes["identique"],
                 psnr_audio=mes["psnr_audio"], ssim_audio=mes["ssim_audio"])
    _statut(final, disque, cible)
    comp, dec = decrire(final)
    evt("resultat", dict(cand=final, chemin=sortie, orig_frames=orig_imgs, rest_frames=rest_imgs,
                         fps=meta["fps"], disque=disque, cible=cible,
                         etapes_compression=comp, etapes_decompression=dec, valides=[final]))
