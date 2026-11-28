"""Boite a outils graphique de l'interface k-means : couleurs, style ttk, cartes, tuiles de mesure, graphiques."""
import math
import tkinter as tk
from tkinter import ttk

import numpy as np
from PIL import Image, ImageTk

FOND = "#F2F4F8"
CARTE = "#FFFFFF"
BORD = "#DDE3EC"
ENCRE = "#18212D"
GRIS = "#667085"
ACCENT = "#3B5BDB"
ACCENT_F = "#2C46B0"
ACCENT_C = "#E7ECFD"
VERT = "#2B9A66"
ORANGE = "#E59F2B"
ROUGE = "#D64545"
MARINE = "#111B3A"
SOMBRE = "#20252C"
POLICE = "Segoe UI"


def fr(x, decimales=2):
    """Nombre a la francaise (virgule decimale)."""
    return f"{x:.{decimales}f}".replace(".", ",")


def milliers(n):
    return f"{int(n):,}".replace(",", " ")


# ====================================================================== style
def appliquer_style(racine):
    s = ttk.Style()
    s.theme_use("clam")
    racine.configure(bg=FOND)
    s.configure(".", font=(POLICE, 10), background=FOND, foreground=ENCRE, bordercolor=BORD, focuscolor=FOND)
    s.configure("TFrame", background=FOND)
    s.configure("Carte.TFrame", background=CARTE)
    s.configure("TLabel", background=FOND, foreground=ENCRE)
    s.configure("Carte.TLabel", background=CARTE, foreground=ENCRE)
    s.configure("Doux.TLabel", background=CARTE, foreground=GRIS)
    s.configure("Gras.TLabel", background=CARTE, foreground=ENCRE, font=(POLICE, 10, "bold"))
    s.configure("Carte.TCheckbutton", background=CARTE)

    s.configure("TButton", background="#E8ECF3", foreground=ENCRE, borderwidth=0, padding=(14, 7),
                font=(POLICE, 10, "bold"), relief="flat")
    s.map("TButton", background=[("active", "#D9DFEA"), ("disabled", "#EEF0F4")],
          foreground=[("disabled", "#A0A8B5")])
    s.configure("Secondaire.TButton", background=ACCENT_C, foreground=ACCENT_F, borderwidth=0, padding=(16, 7),
                font=(POLICE, 10, "bold"), relief="flat")
    s.map("Secondaire.TButton", background=[("active", "#D3DCFA"), ("disabled", "#EEF0F4")],
          foreground=[("disabled", "#A0A8B5")])
    s.configure("Accent.TButton", background=ACCENT, foreground="#FFFFFF", font=(POLICE, 12, "bold"),
                padding=(28, 12))
    s.map("Accent.TButton", background=[("active", ACCENT_F), ("disabled", "#AEBBEA")],
          foreground=[("disabled", "#FFFFFF")])
    s.configure("Chip.TButton", background=ACCENT_C, foreground=ACCENT, padding=(6, 3), font=(POLICE, 9, "bold"))
    s.map("Chip.TButton", background=[("active", "#D3DCFA")])

    for nom in ("TEntry", "TSpinbox", "TCombobox"):
        s.configure(nom, fieldbackground="#FFFFFF", bordercolor=BORD, lightcolor=BORD, darkcolor=BORD, padding=5)
    s.map("TCombobox", fieldbackground=[("readonly", "#FFFFFF")], selectbackground=[("readonly", "#FFFFFF")],
          selectforeground=[("readonly", ENCRE)])
    s.configure("Horizontal.TProgressbar", troughcolor="#E1E6EF", background=ACCENT, borderwidth=0, thickness=8)
    s.configure("Horizontal.TScale", background=FOND, troughcolor="#D5DBE6")

    # sous-onglets
    s.configure("TNotebook", background=FOND, borderwidth=0, tabmargins=(0, 0, 0, 0))
    s.configure("TNotebook.Tab", background="#E4E8F0", foreground=GRIS, padding=(22, 9), font=(POLICE, 10, "bold"),
                borderwidth=0)
    s.map("TNotebook.Tab", background=[("selected", CARTE)], foreground=[("selected", ACCENT)])
    # onglets principaux
    s.configure("Principal.TNotebook", background=FOND, borderwidth=0, tabmargins=(14, 10, 0, 0))
    s.configure("Principal.TNotebook.Tab", background="#DCE2EE", foreground=GRIS, padding=(40, 6),
                font=(POLICE, 13, "bold"), borderwidth=0)
    s.map("Principal.TNotebook.Tab", background=[("selected", ACCENT)], foreground=[("selected", "#FFFFFF")])


class Entete(tk.Frame):
    """Bandeau superieur de la fenetre."""

    def __init__(self, parent, titre, sous_titre):
        super().__init__(parent, bg=MARINE)
        tk.Frame(self, bg=ACCENT, width=6).pack(side="left", fill="y")
        bloc = tk.Frame(self, bg=MARINE)
        bloc.pack(side="left", padx=18, pady=7)
        tk.Label(bloc, text=titre, bg=MARINE, fg="#FFFFFF", font=(POLICE, 16, "bold")).pack(side="left")
        tk.Label(bloc, text="     " + sous_titre, bg=MARINE, fg="#A9B4D0", font=(POLICE, 10)).pack(side="left")


class Carte(tk.Frame):
    """Panneau blanc a bord fin, avec un titre en petites capitales.  Le contenu va dans .corps."""

    def __init__(self, parent, titre=None, marge=14):
        super().__init__(parent, bg=CARTE, highlightthickness=1, highlightbackground=BORD, highlightcolor=BORD)
        if titre:
            tk.Label(self, text=titre.upper(), bg=CARTE, fg=GRIS, font=(POLICE, 9, "bold")).pack(
                anchor="w", padx=marge, pady=(10, 0))
        self.corps = tk.Frame(self, bg=CARTE)
        self.corps.pack(fill="both", expand=True, padx=marge, pady=(6, marge))


class Tuile(tk.Frame):
    """Une mesure : petit titre, grande valeur coloree, courte note (sans bordure gauche)."""

    def __init__(self, parent, titre, largeur=190, compact=False):
        super().__init__(parent, bg=CARTE, highlightthickness=1, highlightbackground=BORD)
        c = tk.Frame(self, bg=CARTE)
        c.pack(fill="both", expand=True, padx=14, pady=7 if compact else 10)
        tk.Label(c, text=titre, bg=CARTE, fg=GRIS, font=(POLICE, 9, "bold"), anchor="w").pack(fill="x")
        self.valeur = tk.Label(c, text="—", bg=CARTE, fg=GRIS, font=(POLICE, 17 if compact else 20, "bold"), anchor="w")
        self.valeur.pack(fill="x")
        self.note = tk.Label(c, text=" ", bg=CARTE, fg=GRIS, font=(POLICE, 9), anchor="w", justify="left",
                             wraplength=largeur)
        self.note.pack(fill="x")

    def maj(self, valeur, note="", couleur=ENCRE):
        self.valeur.configure(text=valeur, fg=couleur)
        self.note.configure(text=note or " ")

    def raz(self):
        self.maj("—", "", GRIS)


class ApercuCarre(tk.Frame):
    """Petit carre d'apercu (82 x 82 px) pour l'image ou la video selectionnee."""

    def __init__(self, parent, taille=82):
        super().__init__(parent, bg=CARTE, highlightthickness=1, highlightbackground=BORD, width=taille, height=taille)
        self.pack_propagate(False)
        self.taille = taille
        self.canvas = tk.Canvas(self, bg=SOMBRE, highlightthickness=0, width=taille, height=taille)
        self.canvas.pack(fill="both", expand=True)
        self.pil = None
        self.photo = None
        self._dessiner()

    def afficher(self, pil):
        self.pil = pil
        self._dessiner()

    def raz(self):
        self.afficher(None)

    def _dessiner(self):
        c = self.canvas
        c.delete("all")
        t = self.taille
        if self.pil is None:
            c.create_text(t / 2, t / 2, text="Aperçu", fill="#8D97A5", font=(POLICE, 9))
            return
        im = self.pil.copy()
        im.thumbnail((t, t), Image.BILINEAR)
        self.photo = ImageTk.PhotoImage(im)
        c.create_image(t / 2, t / 2, image=self.photo)


# ====================================================================== image
def vers_pil(img, taille=1800):
    p = Image.fromarray(np.ascontiguousarray(img))
    p.thumbnail((taille, taille))
    return p


class PanneauImage(tk.Frame):
    """Image PIL mise a l'echelle pour remplir le panneau (fond sombre)."""

    def __init__(self, parent, titre):
        super().__init__(parent, bg=FOND)
        tk.Label(self, text=titre, bg=FOND, fg=ENCRE, font=(POLICE, 11, "bold")).pack(anchor="w", pady=(0, 4))
        self.canvas = tk.Canvas(self, bg=SOMBRE, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self._dessiner())
        self.pil = None
        self.photo = None
        self.message = "—"

    def afficher(self, pil, message="—"):
        self.pil, self.message = pil, message
        self._dessiner()

    def _dessiner(self):
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 10 or h < 10:
            return
        if self.pil is None:
            c.create_text(w / 2, h / 2, text=self.message, fill="#8D97A5", font=(POLICE, 13), width=w - 40,
                          justify="center")
            return
        e = min(w / self.pil.width, h / self.pil.height)
        nw, nh = max(1, int(self.pil.width * e)), max(1, int(self.pil.height * e))
        self.photo = ImageTk.PhotoImage(self.pil.resize((nw, nh), Image.NEAREST if e > 1 else Image.BILINEAR))
        c.create_image(w / 2, h / 2, image=self.photo)


# ====================================================================== graphiques
def _hex(c):
    return "#%02x%02x%02x" % tuple(int(v) for v in c)


class Palette(tk.Canvas):
    """Les k centroides d'une image : pastilles de couleur + barre proportionnelle au nombre de pixels."""

    def __init__(self, parent):
        super().__init__(parent, bg=CARTE, highlightthickness=0)
        self.bind("<Configure>", lambda e: self._dessiner())
        self.couleurs = None
        self.effectifs = None

    def definir(self, couleurs, effectifs):
        self.couleurs, self.effectifs = couleurs, effectifs
        self._dessiner()

    def _dessiner(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 40 or h < 40:
            return
        if self.couleurs is None:
            self.create_text(w / 2, h / 2, text="La palette des couleurs apparaîtra ici.", fill=GRIS,
                             font=(POLICE, 12))
            return
        lum = self.couleurs @ np.array([0.299, 0.587, 0.114])
        ordre = np.argsort(lum)
        k = len(ordre)
        barre_h = 34
        zone_h = h - barre_h - 36
        cols = max(1, int(math.ceil(math.sqrt(k * w / max(zone_h, 1)))))
        lignes = int(math.ceil(k / cols))
        cote = max(4.0, min(w / cols, zone_h / lignes))
        x0 = (w - cote * cols) / 2
        for i, j in enumerate(ordre):
            x, y = x0 + (i % cols) * cote, (i // cols) * cote
            self.create_rectangle(x + 1, y + 1, x + cote - 1, y + cote - 1, fill=_hex(self.couleurs[j]), outline="")
            if cote >= 44:
                clair = lum[j] > 140
                self.create_text(x + cote / 2, y + cote / 2, text=str(j + 1), fill="#111" if clair else "#EEE",
                                 font=(POLICE, 9, "bold"))
        # barre : largeur proportionnelle au nombre de pixels de chaque cluster
        y = h - barre_h - 16
        self.create_text(0, y - 10, anchor="w", fill=GRIS, font=(POLICE, 9, "bold"),
                         text="RÉPARTITION DES PIXELS PAR CLUSTER (largeur = nombre de pixels)")
        tot = max(1, float(self.effectifs.sum()))
        x = 0.0
        for j in ordre:
            l = w * self.effectifs[j] / tot
            if l > 0:
                self.create_rectangle(x, y, x + l, y + barre_h, fill=_hex(self.couleurs[j]), outline="")
            x += l


class Histogramme(tk.Canvas):
    """Histogramme des valeurs (echelle log) avec un trait vertical par centroide."""

    def __init__(self, parent, legende_x="valeur"):
        super().__init__(parent, bg=CARTE, highlightthickness=0)
        self.bind("<Configure>", lambda e: self._dessiner())
        self.legende_x = legende_x
        self.donnees = None

    def definir(self, valeurs, effectifs, centroides, xmin, xmax, couleur=ACCENT):
        self.donnees = (np.asarray(valeurs), np.asarray(effectifs, dtype=np.float64), np.asarray(centroides), xmin,
                        xmax, couleur)
        self._dessiner()

    def _dessiner(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 80 or h < 80:
            return
        g, d, hau, bas = 46, 12, 26, 34
        iw, ih = w - g - d, h - hau - bas
        if self.donnees is None:
            self.create_text(w / 2, h / 2, text="L'histogramme et les centroïdes apparaîtront ici.", fill=GRIS,
                             font=(POLICE, 12))
            return
        val, eff, cen, xmin, xmax, couleur = self.donnees
        etendue = max(1.0, float(xmax - xmin))
        pos = np.clip(((val - xmin) / etendue * (iw - 1)).astype(int), 0, iw - 1)
        colonnes = np.bincount(pos, weights=eff, minlength=iw)
        haut = np.log1p(colonnes)
        haut = haut / max(haut.max(), 1e-9)
        self.create_rectangle(g, hau, g + iw, hau + ih, fill="#FAFBFD", outline=BORD)
        for x in range(iw):
            if haut[x] > 0:
                self.create_line(g + x, hau + ih, g + x, hau + ih - haut[x] * (ih - 4), fill="#B9C6F2")
        if len(cen) <= 600:                                       # un trait par centroide
            for c in cen:
                x = g + (c - xmin) / etendue * (iw - 1)
                self.create_line(x, hau, x, hau + ih, fill=ROUGE, width=1)
        else:                                                     # trop nombreux : petits traits sur l'axe
            for c in cen:
                x = g + (c - xmin) / etendue * (iw - 1)
                self.create_line(x, hau + ih - 10, x, hau + ih, fill=ROUGE)
        for i in range(5):
            v = xmin + etendue * i / 4
            x = g + iw * i / 4
            self.create_line(x, hau + ih, x, hau + ih + 4, fill=GRIS)
            self.create_text(x, hau + ih + 15, text=f"{int(round(v)):,}".replace(",", " "), fill=GRIS,
                             font=(POLICE, 9), anchor="n" if 0 < i < 4 else ("nw" if i == 0 else "ne"))
        self.create_text(g, hau - 2, anchor="sw", fill=GRIS, font=(POLICE, 9),
                         text=f"effectif (échelle log)   |   trait rouge = centroïde ({len(cen)})   |   {self.legende_x}")


class Courbe(tk.Canvas):
    """Erreur quadratique moyenne a chaque iteration du k-means."""

    def __init__(self, parent):
        super().__init__(parent, bg=CARTE, highlightthickness=0, height=100)
        self.bind("<Configure>", lambda e: self._dessiner())
        self.ys = []
        self.decimales = 0

    def definir(self, ys):
        self.ys = list(ys)
        self._dessiner()

    def _dessiner(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 80 or h < 60:
            return
        g, d, hau, bas = 58, 14, 10, 26
        iw, ih = w - g - d, h - hau - bas
        self.create_rectangle(g, hau, g + iw, hau + ih, fill="#FAFBFD", outline=BORD)
        if len(self.ys) < 1:
            self.create_text(g + iw / 2, hau + ih / 2, text="en attente...", fill=GRIS, font=(POLICE, 11))
            return
        ys = np.maximum(np.asarray(self.ys, dtype=np.float64), 1e-9)
        log = ys.max() / ys.min() > 30
        v = np.log10(ys) if log else ys
        lo, hi = float(v.min()), float(v.max())
        if hi - lo < 1e-12:
            hi = lo + 1
        n = len(ys)
        pts = []
        for i in range(n):
            x = g + (iw * i / (n - 1) if n > 1 else iw / 2)
            y = hau + ih - (v[i] - lo) / (hi - lo) * (ih - 8) - 4
            pts += [x, y]
        if n > 1:
            self.create_line(*pts, fill=ACCENT, width=2, smooth=False)
        if n <= 60:
            for i in range(n):
                self.create_oval(pts[2 * i] - 3, pts[2 * i + 1] - 3, pts[2 * i] + 3, pts[2 * i + 1] + 3, fill=ACCENT,
                                 outline="#FFFFFF")
        etiq = lambda y: f"{y:.{self.decimales}f}".replace(".", ",")
        self.create_text(g - 6, hau + 4, anchor="e", text=etiq(ys.max()), fill=GRIS, font=(POLICE, 9))
        self.create_text(g - 6, hau + ih - 4, anchor="e", text=etiq(ys.min()), fill=GRIS, font=(POLICE, 9))
        self.create_text(g, hau + ih + 14, anchor="w", text="itération 1", fill=GRIS, font=(POLICE, 9))
        self.create_text(g + iw, hau + ih + 14, anchor="e", text=f"itération {n}", fill=GRIS, font=(POLICE, 9))
        if log:
            self.create_text(g + iw / 2, hau + ih + 14, text="échelle logarithmique", fill=GRIS, font=(POLICE, 9))


class Onde(tk.Frame):
    """Forme d'onde d'un canal : enveloppe min / max si dense, courbe sinon."""

    def __init__(self, parent, titre):
        super().__init__(parent, bg=FOND)
        self.titre = tk.StringVar(value=titre)
        tk.Label(self, textvariable=self.titre, bg=FOND, fg=ENCRE, font=(POLICE, 10, "bold")).pack(anchor="w")
        self.canvas = tk.Canvas(self, bg=CARTE, highlightthickness=1, highlightbackground=BORD, height=120)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self._dessiner())
        self.serie, self.ymax, self.couleur = None, 1.0, ACCENT

    def definir(self, titre, serie, ymax, couleur):
        self.titre.set(titre)
        self.serie, self.ymax, self.couleur = serie, max(1.0, float(ymax)), couleur
        self._dessiner()

    def _dessiner(self):
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 20 or h < 20:
            return
        centre = h / 2
        c.create_line(0, centre, w, centre, fill="#E4E8EC")
        if self.serie is None or len(self.serie) < 2:
            return
        s = self.serie.astype(np.float64)
        echelle = (h / 2 - 5) / self.ymax
        n = len(s)
        if n <= w:
            xs = np.linspace(0, w - 1, n)
            ys = centre - s * echelle
            c.create_line(*np.column_stack([xs, ys]).reshape(-1), fill=self.couleur, width=1.6)
            if n <= w / 6:
                for x, y in zip(xs, ys):
                    c.create_oval(x - 2, y - 2, x + 2, y + 2, fill=self.couleur, outline="")
        else:
            bornes = np.linspace(0, n, w + 1).astype(np.int64)
            mini = np.minimum.reduceat(s, bornes[:-1])
            maxi = np.maximum.reduceat(s, bornes[:-1])
            for x in range(w):
                c.create_line(x, centre - maxi[x] * echelle, x, centre - mini[x] * echelle - 1, fill=self.couleur)
