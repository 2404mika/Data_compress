"""Vue pour l'onglet Texte."""
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from modeles import modele_texte as mt
from . import composants_ui as ui
from .composants_ui import ACCENT, CARTE, ENCRE, FOND, ORANGE, VERT, Carte, Tuile, fr

COLONNES = (("combi", "Technique / Combinaison", 280, "w"), ("type", "Type", 105, "w"),
            ("taille", "Taille", 100, "e"), ("red", "Réduction", 95, "e"),
            ("integ", "Intégrité", 130, "w"), ("verdict", "Verdict", 350, "w"), ("temps", "Temps", 70, "e"))

CHOIX_TEXTE = [(lib, nom) for nom, lib, _tech, _ext in mt.TECHNIQUES_TEXTE]
CHOIX_POST = [("Aucun", None), ("7-Zip PPMd", "7z-ppmd"), ("7-Zip LZMA2", "7z-lzma2"),
              ("xz", "xz"), ("Bzip2", "bzip2"), ("Brotli texte", "brotli-texte"), ("LZ4", "lz4")]


def _ligne_table(c, meilleur=False):
    if c.get("indispo") or c.get("erreur"):
        return (c["nom_force"], "—", "—", "—", "—", mt.verdict(c), ""), "indispo"
    integ = "Exact (SHA-256)" if c["identique"] else "Différent"
    tag = "ko"
    if c["ok"] and c["atteint"]:
        tag = "meilleur" if meilleur else "ok"
    elif c["ok"]:
        tag = "partiel"
    return (mt.nom_combinaison(c), c["type"], mt.taille_lisible(c["taille"]),
            f"{fr(100 * c['reduction'], 1)} %", integ, mt.verdict(c, meilleur),
            f"{c['temps']:.2f} s".replace(".", ",")), tag


class VueTexte:
    def __init__(self, parent):
        self.cadre = ttk.Frame(parent)
        self.chemin = None
        self._on_lancer = None
        self._on_lancer_manuel = None

        self._carte_fichier()
        self.cahier = ttk.Notebook(self.cadre)
        self.cahier.pack(fill="both", expand=True, padx=14, pady=(0, 6))
        self.onglet1 = ttk.Frame(self.cahier, padding=(0, 12, 0, 0))
        self.onglet2 = ttk.Frame(self.cahier, padding=(0, 12, 0, 0))
        self.cahier.add(self.onglet1, text="  1. Comparaison des techniques  ")
        self.cahier.add(self.onglet2, text="  2. Meilleur résultat  ")
        self._onglet_comparaison()
        self._onglet_resultat()

        pied = ttk.Frame(self.cadre)
        pied.pack(fill="x", padx=14, pady=(0, 12))
        pied.columnconfigure(0, weight=1)
        self.prog = ttk.Progressbar(pied, mode="determinate", maximum=1)
        self.prog.grid(row=0, column=0, sticky="ew")
        self.lbl_statut = ttk.Label(pied, text="Sélectionne un fichier texte.", width=60, anchor="e")
        self.lbl_statut.grid(row=0, column=1, padx=(10, 0))

    def definir_actions(self, on_lancer, on_lancer_manuel):
        self._on_lancer = on_lancer
        self._on_lancer_manuel = on_lancer_manuel

    def _carte_fichier(self):
        carte = Carte(self.cadre, marge=12)
        carte.pack(fill="x", padx=14, pady=(8, 8))
        b = carte.corps
        b.columnconfigure(1, weight=1)

        ttk.Label(b, text="Texte", style="Gras.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 12))
        self.var_chemin = tk.StringVar(value="")
        ttk.Entry(b, textvariable=self.var_chemin, state="readonly").grid(row=0, column=1, sticky="ew")
        ttk.Button(b, text="Parcourir...", command=self._televerser).grid(row=0, column=2, padx=(8, 0))

        man = tk.Frame(b, bg=CARTE)
        man.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        ttk.Label(man, text="Choix manuel", style="Gras.TLabel").pack(side="left", padx=(0, 10))
        self.var_tech = tk.StringVar(value=CHOIX_TEXTE[0][0])
        ttk.Combobox(man, textvariable=self.var_tech, values=[x[0] for x in CHOIX_TEXTE],
                     width=34, state="readonly").pack(side="left")
        ttk.Label(man, text=" + ", style="Gras.TLabel").pack(side="left", padx=4)
        self.var_post = tk.StringVar(value=CHOIX_POST[0][0])
        ttk.Combobox(man, textvariable=self.var_post, values=[x[0] for x in CHOIX_POST],
                     width=14, state="readonly").pack(side="left", padx=(0, 10))
        self.btn_manuel = ttk.Button(man, text="Compresser avec ce choix", style="Secondaire.TButton",
                                     command=lambda: self._on_lancer_manuel() if self._on_lancer_manuel else None)
        self.btn_manuel.pack(side="left")

        self.btn_go = ttk.Button(b, text="Compresser", style="Accent.TButton",
                                 command=lambda: self._on_lancer() if self._on_lancer else None)
        self.btn_go.grid(row=0, column=3, rowspan=2, padx=(20, 0), sticky="ns")

    def _televerser(self):
        chemin = filedialog.askopenfilename(
            title="Choisir un fichier texte",
            filetypes=[("Texte", "*.txt *.csv *.json *.xml *.html *.md *.log *.py"), ("Tous les fichiers", "*.*")])
        if chemin:
            self.choisir(chemin)

    def choisir(self, chemin):
        self.chemin = chemin
        self.var_chemin.set(chemin)
        self.raz()
        self.lbl_statut.configure(text="Prêt.")

    def lire_choix_manuel(self):
        return dict(CHOIX_TEXTE)[self.var_tech.get()], dict(CHOIX_POST)[self.var_post.get()]

    def selectionner_onglet_comparaison(self):
        self.cahier.select(self.onglet1)

    def _onglet_comparaison(self):
        o = self.onglet1
        o.columnconfigure(0, weight=1)
        o.rowconfigure(0, weight=1)
        carte = Carte(o, "Comparaison des techniques sans perte", marge=10)
        carte.grid(row=0, column=0, sticky="nsew")
        cadre = tk.Frame(carte.corps, bg=CARTE)
        cadre.pack(fill="both", expand=True)
        self.table = ttk.Treeview(cadre, columns=[c[0] for c in COLONNES], show="headings", height=16)
        for cle, titre, larg, anc in COLONNES:
            self.table.heading(cle, text=titre)
            self.table.column(cle, width=larg, anchor=anc, stretch=(cle == "verdict"))
        sb = ttk.Scrollbar(cadre, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=sb.set)
        self.table.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.table.tag_configure("ok", background="#E6F4EC")
        self.table.tag_configure("meilleur", background="#CFE3FF", font=(ui.POLICE, 10, "bold"))
        self.table.tag_configure("partiel", background="#FFF3D6")
        self.table.tag_configure("ko", background="#FBE6E6")
        self.table.tag_configure("indispo", foreground="#8A94A3")

    def _onglet_resultat(self):
        o = self.onglet2
        o.columnconfigure(0, weight=3, uniform="c")
        o.columnconfigure(1, weight=2, uniform="c")
        o.rowconfigure(0, weight=1)

        gauche = tk.Frame(o, bg=FOND)
        gauche.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        gauche.columnconfigure(0, weight=1, uniform="t")
        gauche.columnconfigure(1, weight=1, uniform="t")
        gauche.rowconfigure(0, weight=1)
        c1 = Carte(gauche, "Aperçu texte initial", marge=10)
        c1.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        self.txt_orig = tk.Text(c1.corps, wrap="word", font=("Consolas", 9), bg="#FAFBFD", fg=ENCRE, relief="flat")
        self.txt_orig.pack(fill="both", expand=True)
        c2 = Carte(gauche, "Aperçu après compression + décompression", marge=10)
        c2.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        self.txt_rest = tk.Text(c2.corps, wrap="word", font=("Consolas", 9), bg="#FAFBFD", fg=ENCRE, relief="flat")
        self.txt_rest.pack(fill="both", expand=True)

        droite = tk.Frame(o, bg=FOND)
        droite.grid(row=0, column=1, sticky="nsew")
        droite.columnconfigure(0, weight=1, uniform="t")
        droite.columnconfigure(1, weight=1, uniform="t")
        droite.rowconfigure(2, weight=1)
        self.t_red, self.t_taille, self.t_integ, self.t_bpc = (Tuile(droite, t, 230, compact=True) for t in (
            "RÉDUCTION", "TAILLE DU FICHIER", "INTÉGRITÉ", "TAUX PAR OCTET"))
        for t, (r, c) in zip((self.t_red, self.t_taille, self.t_integ, self.t_bpc), ((0, 0), (0, 1), (1, 0), (1, 1))):
            t.grid(row=r, column=c, sticky="ew", padx=(0, 10) if c == 0 else 0, pady=(0, 10))
        carte = Carte(droite, "Techniques utilisées")
        carte.grid(row=2, column=0, columnspan=2, sticky="nsew")
        self.lbl_gagnant = tk.Label(carte.corps, text="—", bg=CARTE, fg=ACCENT, font=(ui.POLICE, 16, "bold"),
                                    anchor="nw", justify="left", wraplength=520)
        self.lbl_gagnant.pack(fill="both", expand=True, pady=(6, 0))
        carte.corps.bind("<Configure>", lambda e: self.lbl_gagnant.configure(wraplength=max(200, e.width - 10)))
        self._raz_resultat()

    def _raz_resultat(self):
        for w in (self.txt_orig, self.txt_rest):
            w.configure(state="normal")
            w.delete("1.0", "end")
            w.configure(state="disabled")
        for t in (self.t_red, self.t_taille, self.t_integ, self.t_bpc):
            t.raz()
        self.lbl_gagnant.configure(text="—")

    def raz(self):
        self.table.delete(*self.table.get_children())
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
        v, tag = _ligne_table(c)
        self.table.insert("", "end", values=v, tags=(tag,))

    def afficher_classement(self, classees):
        self.table.delete(*self.table.get_children())
        premier = True
        for c in classees:
            v, tag = _ligne_table(c, meilleur=premier and c.get("ok") and c.get("atteint"))
            if premier and c.get("ok") and c.get("atteint"):
                premier = False
            self.table.insert("", "end", values=v, tags=(tag,))

    def afficher_validation(self, _c):
        pass

    def afficher_resultat(self, d):
        c = d["cand"]
        for widget, txt in ((self.txt_orig, d["apercu_orig"]), (self.txt_rest, d["apercu_rest"])):
            widget.configure(state="normal")
            widget.delete("1.0", "end")
            widget.insert("1.0", txt)
            widget.configure(state="disabled")

        red = 100 * c["reduction"]
        self.t_red.maj(f"{fr(red, 1)} %", "objectif −70 % atteint ✔" if c["atteint"] else "objectif −70 % NON atteint",
                       VERT if c["atteint"] else ORANGE)
        self.t_taille.maj(mt.taille_lisible(c["taille"]), f"au lieu de {mt.taille_lisible(d['disque'])}", ENCRE)
        self.t_integ.maj("100 % exact", "SHA-256 identique ✔", VERT if c["identique"] else ORANGE)
        bpo = 8.0 * c["taille"] / max(1, d["disque"])
        self.t_bpc.maj(f"{fr(bpo, 2)} bits/oct.", f"ratio {fr(c['taille'] / d['disque'], 3)}", ENCRE)

        self.lbl_gagnant.configure(text=mt.nom_combinaison(c))
        self.cahier.select(self.onglet2)

    def afficher_erreur(self, trace):
        messagebox.showerror("Erreur Texte", trace[-1800:])

    def fin_execution(self, erreur):
        self.prog.stop()
        self.prog.configure(mode="determinate", value=0)
        self.definir_etat_boutons(True)
        self.lbl_statut.configure(text="Erreur." if erreur else "Terminé.")
