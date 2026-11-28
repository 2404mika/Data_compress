"""Vue pour l'onglet Image."""
import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from modeles import modele_image as mi
from . import composants_ui as ui
from .composants_ui import (ACCENT, CARTE, ENCRE, FOND, ORANGE, ROUGE, VERT, ApercuCarre, Carte,
                            PanneauImage, Tuile, fr, vers_pil)

CHOIX_IMAGE = [
    ("AVIF", "avif"),
    ("JPEG XL (avec perte)", "jxl"),
    ("JPEG XL (sans perte)", "jxl-sp"),
    ("PNG-8 (256 couleurs)", "png8"),
    ("DjVu", "djvu"),
    ("7-Zip PPMd", "7z-ppmd"),
    ("7-Zip LZMA2", "7z-lzma2"),
    ("xz (Delta + LZMA2)", "xz-delta"),
    ("xz (LZMA2)", "xz"),
    ("Bzip2", "bzip2"),
    ("Brotli", "brotli"),
    ("LZ4", "lz4"),
]

CHOIX_POST = [
    ("Aucun", None),
    ("7-Zip PPMd", "7z-ppmd"),
    ("7-Zip LZMA2", "7z-lzma2"),
    ("xz", "xz"),
    ("Bzip2", "bzip2"),
    ("Brotli", "brotli"),
    ("LZ4", "lz4"),
]

COLONNES = (("combi", "Combinaison de techniques", 280, "w"), ("type", "Type", 110, "w"),
            ("taille", "Taille", 95, "e"), ("red", "Réduction", 90, "e"),
            ("psnr", "PSNR", 85, "e"), ("ssim", "SSIM", 80, "e"), ("verdict", "Verdict", 360, "w"),
            ("temps", "Temps", 70, "e"))


def _ligne_table(c, meilleur=False):
    if c.get("indispo") or c.get("erreur"):
        return (c["nom_force"], "—", "—", "—", "—", "—", mi.verdict(c), ""), "indispo"
    psnr = "+∞" if c["identique"] else fr(c["psnr"])
    tag = "ko"
    if c["ok"] and c["atteint"]:
        tag = "meilleur" if meilleur else "ok"
    elif c["ok"]:
        tag = "partiel"
    return (mi.nom_combinaison(c), c["type"], mi.taille_lisible(c["taille"]),
            f"{fr(100 * c['reduction'], 1)} %", psnr, fr(c["ssim"], 4), mi.verdict(c, meilleur),
            f"{c['temps']:.1f} s".replace(".", ",")), tag


def _creer_table(parent, hauteur):
    cadre = tk.Frame(parent, bg=CARTE)
    t = ttk.Treeview(cadre, columns=[c[0] for c in COLONNES], show="headings", height=hauteur)
    for cle, titre, larg, anc in COLONNES:
        t.heading(cle, text=titre)
        t.column(cle, width=larg, anchor=anc, stretch=(cle == "verdict"))
    sb = ttk.Scrollbar(cadre, orient="vertical", command=t.yview)
    t.configure(yscrollcommand=sb.set)
    t.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y")
    t.tag_configure("ok", background="#E6F4EC")
    t.tag_configure("meilleur", background="#CFE3FF", font=(ui.POLICE, 10, "bold"))
    t.tag_configure("partiel", background="#FFF3D6")
    t.tag_configure("ko", background="#FBE6E6")
    t.tag_configure("indispo", foreground="#8A94A3")
    return cadre, t


class VueImage:
    def __init__(self, parent):
        self.cadre = ttk.Frame(parent)
        self.chemin = None
        self.lignes = []
        self._on_lancer = None
        self._on_lancer_manuel = None

        self._carte_fichier()
        self.cahier = ttk.Notebook(self.cadre)
        self.cahier.pack(fill="both", expand=True, padx=14, pady=(0, 6))
        self.onglet1 = ttk.Frame(self.cahier, padding=(0, 12, 0, 0))
        self.onglet2 = ttk.Frame(self.cahier, padding=(0, 12, 0, 0))
        self.cahier.add(self.onglet1, text="  1. Comparaison des combinaisons  ")
        self.cahier.add(self.onglet2, text="  2. Meilleur résultat  ")
        self._onglet_comparaison()
        self._onglet_resultat()

        pied = ttk.Frame(self.cadre)
        pied.pack(fill="x", padx=14, pady=(0, 12))
        pied.columnconfigure(0, weight=1)
        self.prog = ttk.Progressbar(pied, mode="determinate", maximum=1)
        self.prog.grid(row=0, column=0, sticky="ew")
        self.lbl_statut = ttk.Label(pied, text="Sélectionne une image.", width=60, anchor="e")
        self.lbl_statut.grid(row=0, column=1, padx=(10, 0))

    def definir_actions(self, on_lancer, on_lancer_manuel):
        self._on_lancer = on_lancer
        self._on_lancer_manuel = on_lancer_manuel

    def _carte_fichier(self):
        carte = Carte(self.cadre, marge=12)
        carte.pack(fill="x", padx=14, pady=(8, 8))
        b = carte.corps
        b.columnconfigure(1, weight=1)

        ttk.Label(b, text="Image", style="Gras.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 12))
        self.var_chemin = tk.StringVar(value="")
        ttk.Entry(b, textvariable=self.var_chemin, state="readonly").grid(row=0, column=1, sticky="ew")
        ttk.Button(b, text="Parcourir...", command=self._televerser).grid(row=0, column=2, padx=(8, 0))

        man = tk.Frame(b, bg=CARTE)
        man.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        ttk.Label(man, text="Choix manuel", style="Gras.TLabel").pack(side="left", padx=(0, 10))
        self.var_choix = tk.StringVar(value=CHOIX_IMAGE[0][0])
        ttk.Combobox(man, textvariable=self.var_choix, values=[x[0] for x in CHOIX_IMAGE],
                     width=24, state="readonly").pack(side="left")
        ttk.Label(man, text=" + ", style="Gras.TLabel").pack(side="left", padx=4)
        self.var_post = tk.StringVar(value=CHOIX_POST[0][0])
        ttk.Combobox(man, textvariable=self.var_post, values=[x[0] for x in CHOIX_POST],
                     width=14, state="readonly").pack(side="left", padx=(0, 10))
        self.btn_manuel = ttk.Button(man, text="Compresser avec ce choix", style="Secondaire.TButton",
                                     command=lambda: self._on_lancer_manuel() if self._on_lancer_manuel else None)
        self.btn_manuel.pack(side="left")

        self.apercu = ApercuCarre(b, taille=82)
        self.apercu.grid(row=0, column=3, rowspan=2, padx=(16, 12), sticky="ns")

        self.btn_go = ttk.Button(b, text="Compresser", style="Accent.TButton",
                                 command=lambda: self._on_lancer() if self._on_lancer else None)
        self.btn_go.grid(row=0, column=4, rowspan=2, sticky="ns")

    def _televerser(self):
        chemin = filedialog.askopenfilename(
            title="Choisir une image",
            filetypes=[("Images", "*.tif *.tiff *.png *.jpg *.jpeg *.bmp *.webp"), ("Tous les fichiers", "*.*")])
        if chemin:
            self.choisir(chemin)

    def _charger_miniature(self, chemin):
        from PIL import Image
        try:
            with Image.open(chemin) as im:
                cp = im.convert("RGB")
                cp.thumbnail((160, 160))
                return cp
        except Exception:
            try:
                import numpy as np
                import tifffile
                arr = tifffile.imread(chemin)
                if arr.ndim == 2:
                    arr = np.stack([arr] * 3, axis=2)
                cp = Image.fromarray(arr[:, :, :3].astype("uint8"))
                cp.thumbnail((160, 160))
                return cp
            except Exception:
                return None

    def choisir(self, chemin):
        self.chemin = chemin
        self.var_chemin.set(chemin)
        self.apercu.afficher(self._charger_miniature(chemin))
        self.raz()
        self.lbl_statut.configure(text="Prêt.")

    def lire_choix_manuel(self):
        return dict(CHOIX_IMAGE)[self.var_choix.get()], dict(CHOIX_POST)[self.var_post.get()]

    def selectionner_onglet_comparaison(self):
        self.cahier.select(self.onglet1)

    def _onglet_comparaison(self):
        o = self.onglet1
        o.columnconfigure(0, weight=1)
        o.rowconfigure(0, weight=3)
        o.rowconfigure(1, weight=1)
        carte_e = Carte(o, "Exploration : toutes les techniques, sur un extrait de l'image", marge=10)
        carte_e.grid(row=0, column=0, sticky="nsew")
        cadre, self.table = _creer_table(carte_e.corps, 12)
        cadre.pack(fill="both", expand=True)
        carte_v = Carte(o, "Validation des meilleures combinaisons sur l'image entière", marge=10)
        carte_v.grid(row=1, column=0, sticky="nsew", pady=(10, 0))
        cadre2, self.table_val = _creer_table(carte_v.corps, 3)
        cadre2.pack(fill="both", expand=True)

    def _onglet_resultat(self):
        o = self.onglet2
        o.columnconfigure(0, weight=3, uniform="c")
        o.columnconfigure(1, weight=2, uniform="c")
        o.rowconfigure(0, weight=1)
        gauche = tk.Frame(o, bg=FOND)
        gauche.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        gauche.columnconfigure(0, weight=1, uniform="i")
        gauche.columnconfigure(1, weight=1, uniform="i")
        gauche.rowconfigure(0, weight=1)
        self.p_orig = PanneauImage(gauche, "Image initiale")
        self.p_orig.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        self.p_rest = PanneauImage(gauche, "Après compression puis décompression")
        self.p_rest.grid(row=0, column=1, sticky="nsew", padx=(5, 0))

        droite = tk.Frame(o, bg=FOND)
        droite.grid(row=0, column=1, sticky="nsew")
        droite.columnconfigure(0, weight=1, uniform="t")
        droite.columnconfigure(1, weight=1, uniform="t")
        droite.rowconfigure(2, weight=1)
        self.t_red, self.t_taille, self.t_psnr, self.t_ssim = (Tuile(droite, t, 230, compact=True) for t in (
            "RÉDUCTION", "TAILLE DU FICHIER", "PSNR", "SSIM"))
        for t, (r, c) in zip((self.t_red, self.t_taille, self.t_psnr, self.t_ssim), ((0, 0), (0, 1), (1, 0), (1, 1))):
            t.grid(row=r, column=c, sticky="ew", padx=(0, 10) if c == 0 else 0, pady=(0, 10))
        carte = Carte(droite, "Techniques utilisées")
        carte.grid(row=2, column=0, columnspan=2, sticky="nsew")
        self.lbl_gagnant = tk.Label(carte.corps, text="—", bg=CARTE, fg=ACCENT, font=(ui.POLICE, 16, "bold"),
                                    anchor="nw", justify="left", wraplength=520)
        self.lbl_gagnant.pack(fill="both", expand=True, pady=(6, 0))
        carte.corps.bind("<Configure>", lambda e: self.lbl_gagnant.configure(wraplength=max(200, e.width - 10)))
        self._raz_resultat()

    def _raz_resultat(self):
        self.p_orig.afficher(None)
        self.p_rest.afficher(None)
        for t in (self.t_red, self.t_taille, self.t_psnr, self.t_ssim):
            t.raz()
        self.lbl_gagnant.configure(text="—")

    def raz(self):
        self.table.delete(*self.table.get_children())
        self.table_val.delete(*self.table_val.get_children())
        self.lignes = []
        self._raz_resultat()
        self.prog.stop()
        self.prog.configure(mode="determinate", value=0)

    def definir_etat_boutons(self, actif):
        etat = "normal" if actif else "disabled"
        self.btn_go.configure(state=etat)
        self.btn_manuel.configure(state=etat)

    def afficher_etat(self, msg, val, maxi):
        self.lbl_statut.configure(text=msg)
        if maxi:
            self.prog.stop()
            self.prog.configure(mode="determinate", maximum=maxi, value=val)
        else:
            self.prog.configure(mode="indeterminate")
            self.prog.start(12)

    def afficher_info(self, _d):
        pass

    def afficher_ligne(self, c):
        self.lignes.append(c)
        valeurs, tag = _ligne_table(c)
        self.table.insert("", "end", values=valeurs, tags=(tag,))

    def afficher_classement(self, classees):
        self.table.delete(*self.table.get_children())
        premier = True
        for c in classees:
            valeurs, tag = _ligne_table(c, meilleur=premier and c.get("ok") and c.get("atteint"))
            if premier and c.get("ok") and c.get("atteint"):
                premier = False
            self.table.insert("", "end", values=valeurs, tags=(tag,))

    def afficher_validation(self, c):
        valeurs, tag = _ligne_table(c)
        self.table_val.insert("", "end", values=valeurs, tags=(tag,))

    def afficher_resultat(self, d):
        c = d["cand"]
        self.table_val.delete(*self.table_val.get_children())
        marque = False
        for v in sorted(d["valides"], key=mi.cle_rang):
            est = (not marque) and v["famille"] == c["famille"] and v["params"] == c["params"] and v.get("post") == c.get("post")
            marque = marque or est
            valeurs, tag = _ligne_table(v, meilleur=est and v["ok"] and v["atteint"])
            self.table_val.insert("", "end", values=valeurs, tags=(tag,))
        self.p_orig.afficher(vers_pil(d["original"]))
        self.p_rest.afficher(vers_pil(d["restaure"]))
        red = 100 * c["reduction"]
        self.t_red.maj(f"{fr(red, 1)} %", "objectif −70 % atteint ✔" if c["atteint"] else "objectif −70 % NON atteint",
                       VERT if c["atteint"] else ORANGE)
        self.t_taille.maj(mi.taille_lisible(c["taille"]), f"au lieu de {mi.taille_lisible(d['disque'])}", ENCRE)
        if c["identique"]:
            self.t_psnr.maj("+∞ dB", "sans perte : image identique", VERT)
            self.t_ssim.maj("1", "structure identique", VERT)
        else:
            self.t_psnr.maj(f"{fr(c['psnr'])} dB", f"seuil exigé : {mi.PSNR_MIN:.0f} dB", VERT if c["psnr"] >= mi.PSNR_MIN else ROUGE)
            self.t_ssim.maj(fr(c["ssim"], 4), f"seuil exigé : {mi.SSIM_MIN}", VERT if c["ssim"] >= mi.SSIM_MIN else ROUGE)
        self.lbl_gagnant.configure(text=mi.nom_combinaison(c))
        self.cahier.select(self.onglet2)

    def afficher_erreur(self, trace):
        messagebox.showerror("Erreur", trace[-1800:])

    def fin_execution(self, erreur):
        self.prog.stop()
        self.prog.configure(mode="determinate", value=0)
        self.definir_etat_boutons(True)
        self.lbl_statut.configure(text="Erreur." if erreur else "Terminé.")

    def captures(self):
        return [("comparaison", lambda: self.cahier.select(self.onglet1)),
                ("resultat", lambda: self.cahier.select(self.onglet2))]
