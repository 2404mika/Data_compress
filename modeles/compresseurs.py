"""Compresseurs generaux sans perte partages entre Image, Texte, Audio et Video.

Techniques de la liste de l'examen :
    7-Zip (LZMA2 / PPMd), xz, Bzip, Brotli, LZ4.
"""
import io
import bz2
import lzma

try:
    import brotli
except ImportError:
    brotli = None
try:
    import lz4.frame as lz4f
except ImportError:
    lz4f = None
try:
    import py7zr
except ImportError:
    py7zr = None

taille_lisible = lambda n: (f"{n / 1e6:.2f} Mo" if n >= 999_950 else f"{n / 1e3:.1f} ko" if n >= 1000
                            else f"{int(n)} octets").replace(".", ",")


def _xz(data):
    return lzma.compress(data, format=lzma.FORMAT_XZ, preset=9 | lzma.PRESET_EXTREME)


def _xz_delta(data, dist=3):
    f = [{"id": lzma.FILTER_DELTA, "dist": dist}, {"id": lzma.FILTER_LZMA2, "preset": 9 | lzma.PRESET_EXTREME}]
    return lzma.compress(data, format=lzma.FORMAT_XZ, filters=f)


def _7z(filtre):
    def comprimer_data(data):
        b = io.BytesIO()
        with py7zr.SevenZipFile(b, "w", filters=[filtre()]) as z:
            z.writestr(data, "donnees")
        return b.getvalue()
    return comprimer_data


def _7z_lire(data):
    with py7zr.SevenZipFile(io.BytesIO(data), "r") as z:
        return z.readall()["donnees"].read()


def _filtre_lzma2(dict_mo=64):
    return {"id": py7zr.FILTER_LZMA2, "preset": 9 | lzma.PRESET_EXTREME, "dict_size": dict_mo * 1024 * 1024}


def _filtre_ppmd(ordre=6, mem=24):
    return {"id": py7zr.FILTER_PPMD, "order": ordre, "mem": mem}


def _brotli_texte(data):
    return brotli.compress(data, mode=brotli.MODE_TEXT, quality=11, lgwin=24)


def _brotli_generique(data):
    return brotli.compress(data, mode=brotli.MODE_GENERIC, quality=11, lgwin=24)


# nom -> (libelle, technique (cle de disponibilite), extension, compresser, decompresser)
COMPRESSEURS = {
    "xz": ("xz (LZMA2, préréglage 9 extrême)", "xz", ".xz", _xz, lzma.decompress),
    "xz-delta": ("xz (filtre Delta ×3 + LZMA2)", "xz", ".xz", _xz_delta, lzma.decompress),
    "bzip2": ("Bzip2 (niveau 9)", "Bzip", ".bz2", lambda d: bz2.compress(d, 9), bz2.decompress),
    "brotli": ("Brotli (qualité 11, fenêtre 16 Mo)", "Brotli", ".br",
               lambda d: _brotli_generique(d), lambda d: brotli.decompress(d)),
    "lz4": ("LZ4 HC (niveau 16)", "LZ4", ".lz4", lambda d: lz4f.compress(d, compression_level=16),
            lambda d: lz4f.decompress(d)),
    "7z-lzma2": ("7-Zip (LZMA2 extrême)", "7-Zip", ".7z", None, _7z_lire),
    "7z-ppmd": ("7-Zip (PPMd, ordre 6)", "7-Zip", ".7z", None, _7z_lire),
}

# Variantes supplementaires utiles pour le texte ou l'audio PCM
COMPRESSEURS_TEXTE = {
    "brotli-texte": ("Brotli texte (qualité 11, mode TEXT)", "Brotli", ".br",
                     _brotli_texte, lambda d: brotli.decompress(d)),
    "7z-ppmd-12": ("7-Zip (PPMd, ordre 12)", "7-Zip", ".7z", None, _7z_lire),
    "7z-ppmd-max": ("7-Zip (PPMd max, ordre 16, 128 Mo)", "7-Zip", ".7z", None, _7z_lire),
}

COURT = {
    "xz": "xz",
    "xz-delta": "xz Delta",
    "xz-delta2": "xz Delta ×2",
    "xz-delta4": "xz Delta ×4",
    "bzip2": "Bzip2",
    "brotli": "Brotli",
    "brotli-texte": "Brotli (texte)",
    "lz4": "LZ4",
    "7z-lzma2": "7-Zip LZMA2",
    "7z-ppmd": "7-Zip PPMd",
    "7z-ppmd-12": "7-Zip PPMd (o12)",
    "7z-ppmd-max": "7-Zip PPMd (o16/128M)",
}


def disponibilites_generaux():
    """technique -> (disponible, message si absente)."""
    return {
        "xz": (True, ""),
        "Bzip": (True, ""),
        "Brotli": (brotli is not None, "python -m pip install brotli"),
        "LZ4": (lz4f is not None, "python -m pip install lz4"),
        "7-Zip": (py7zr is not None, "python -m pip install py7zr"),
    }


def comprimer(nom, data):
    if nom == "7z-lzma2":
        dict_mo = 128 if len(data) > 4_000_000 else 32
        return _7z(lambda: _filtre_lzma2(dict_mo))(data)
    if nom == "7z-ppmd":
        return _7z(lambda: _filtre_ppmd(6, 24))(data)
    if nom == "7z-ppmd-12":
        return _7z(lambda: _filtre_ppmd(12, 64))(data)
    if nom == "7z-ppmd-max":
        return _7z(lambda: _filtre_ppmd(16, 128))(data)
    if nom == "xz-delta2":
        return _xz_delta(data, dist=2)
    if nom == "xz-delta4":
        return _xz_delta(data, dist=4)
    if nom in COMPRESSEURS_TEXTE:
        return COMPRESSEURS_TEXTE[nom][3](data)
    return COMPRESSEURS[nom][3](data)


def decomprimer(nom, data):
    if nom in ("xz-delta2", "xz-delta4"):
        return lzma.decompress(data)
    if nom in COMPRESSEURS_TEXTE:
        return COMPRESSEURS_TEXTE[nom][4](data)
    return COMPRESSEURS[nom][4](data)


def meta_compresseur(nom):
    if nom == "xz-delta2":
        return ("xz (filtre Delta ×2 + LZMA2)", "xz", ".xz")
    if nom == "xz-delta4":
        return ("xz (filtre Delta ×4 + LZMA2)", "xz", ".xz")
    if nom in COMPRESSEURS_TEXTE:
        lib, tech, ext, *_ = COMPRESSEURS_TEXTE[nom]
        return lib, tech, ext
    lib, tech, ext, *_ = COMPRESSEURS[nom]
    return lib, tech, ext
