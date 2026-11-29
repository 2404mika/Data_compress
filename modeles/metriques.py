import math

import numpy as np
from numba import njit, prange

L = 255.0
K1, K2 = 0.01, 0.03
TAILLE_FENETRE = 11
SIGMA = 1.5


BANDE_LIGNES = 512


def _somme_carres(a, b, c):

    total = 0
    for r in range(0, a.shape[0], BANDE_LIGNES):
        d = a[r:r + BANDE_LIGNES, :, c].astype(np.int32) - b[r:r + BANDE_LIGNES, :, c]
        total += int(np.sum(d * d, dtype=np.int64))
    return total


def mse(a, b):

    return sum(_somme_carres(a, b, c) for c in range(a.shape[2])) / a.size


def nb_pixels_differents(a, b):

    total = 0
    for r in range(0, a.shape[0], BANDE_LIGNES):
        total += int(np.count_nonzero(np.any(a[r:r + BANDE_LIGNES] != b[r:r + BANDE_LIGNES], axis=2)))
    return total


def psnr(erreur_quadratique):
    if erreur_quadratique == 0:
        return math.inf
    return 10 * math.log10(L * L / erreur_quadratique)


def _noyau():
    x = np.arange(TAILLE_FENETRE) - TAILLE_FENETRE // 2
    k = np.exp(-(x ** 2) / (2 * SIGMA ** 2))
    return k / k.sum()


@njit(parallel=True, cache=True, nogil=True)
def _filtre(x, k):

    n = len(k)
    h, w = x.shape
    t = np.empty((h, w - n + 1))
    for i in prange(h):
        for j in range(w - n + 1):
            s = 0.0
            for q in range(n):
                s += k[q] * x[i, j + q]
            t[i, j] = s
    sortie = np.empty((h - n + 1, w - n + 1))
    for i in prange(h - n + 1):
        for j in range(w - n + 1):
            s = 0.0
            for q in range(n):
                s += k[q] * t[i + q, j]
            sortie[i, j] = s
    return sortie


def ssim_canal(x, y):

    h, w = x.shape
    n = TAILLE_FENETRE
    k = _noyau()
    c1, c2 = (K1 * L) ** 2, (K2 * L) ** 2
    lignes_sortie = h - n + 1
    bande = 128
    somme = 0.0
    for a in range(0, lignes_sortie, bande):
        b = min(lignes_sortie, a + bande)
        xb = x[a:b + n - 1].astype(np.float64)
        yb = y[a:b + n - 1].astype(np.float64)
        mx, my = _filtre(xb, k), _filtre(yb, k)
        sxx = _filtre(xb * xb, k) - mx * mx
        syy = _filtre(yb * yb, k) - my * my
        sxy = _filtre(xb * yb, k) - mx * my
        carte = ((2 * mx * my + c1) * (2 * sxy + c2)) / ((mx * mx + my * my + c1) * (sxx + syy + c2))
        somme += float(carte.sum())
    return somme / (lignes_sortie * (w - n + 1))


def ssim(a, b):

    if min(a.shape[:2]) < TAILLE_FENETRE:
        return float("nan")
    return float(np.mean([ssim_canal(a[:, :, c], b[:, :, c]) for c in range(a.shape[2])]))


def calculer(original, restaure):

    h, w, nc = original.shape
    sommes = [_somme_carres(original, restaure, c) for c in range(nc)]
    canaux = [t / (h * w) for t in sommes]
    e = sum(sommes) / original.size
    return dict(mse=e, psnr=psnr(e), ssim=ssim(original, restaure), mse_canaux=canaux, identique=bool(e == 0))
