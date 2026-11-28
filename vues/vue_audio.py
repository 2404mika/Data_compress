"""Vue pour l'onglet Audio."""
import os
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from modeles import modele_audio as ma
from . import composants_ui as ui
from .composants_ui import ACCENT, CARTE, ENCRE, FOND, ORANGE, ROUGE, VERT, Carte, Onde, PanneauImage, Tuile, fr, vers_pil

try:
    import winsound
except ImportError:
    winsound = None

COLONNES = (("combi", "Combinaison de techniques", 270, "w"), ("type", "Type", 95, "w"),
            ("taille", "Taille", 90, "e"), ("red", "Réduction", 85, "e"),
            ("psnr", "PSNR spec.", 90, "e"), ("ssim", "SSIM spec.", 85, "e"), ("snr", "SNR onde", 85, "e"),
            ("verdict", "Verdict", 320, "w"), ("temps", "Temps", 65, "e"))

CHOIX_AUDIO = [
    ("Opus", "opus"),
    ("AC-3", "ac3"),
    ("WMA", "wmav2"),
    ("DTS", "dts"),
    ("AMR-WB (parole)", "amr_wb"),
    ("AMR-NB (parole)", "amr_nb"),
    ("7-Zip PPMd (octets)", "7z-ppmd"),
    ("7-Zip LZMA2 (octets)", "7z-lzma2"),
    ("xz Delta ×4 (PCM)", "xz-delta4"),
    ("xz (octets)", "xz"),
    ("Bzip2 (octets)", "bzip2"),
    ("Brotli (octets)", "brotli"),
    ("LZ4 (octets)", "lz4"),
]

CHOIX_POST = [("Aucun", None), ("7-Zip PPMd", "7z-ppmd"), ("7-Zip LZMA2", "7z-lzma2"),
              ("xz", "xz"), ("Bzip2", "bzip2"), ("Brotli", "brotli"), ("LZ4", "lz4")]


def _ligne_table(c, meilleur=False):
    if c.get("indispo") or c.get("erreur"):
        return (c["nom_force"], "—", "—", "—", "—", "—", "—", ma.verdict(c), ""), "indispo"
    psnr = "+∞" if c["identique"] else fr(c["psnr"])
    snr = "+∞" if c["identique"] else fr(c.get("snr", 0.0))
    tag = "ko"
    if c["ok"] and c["atteint"]:
        tag = "meilleur" if meilleur else "ok"
    elif c["ok"]:
        tag = "partiel"
    return (ma.nom_combinaison(c), c["type"], ma.taille_lisible(c["taille"]),
            f"{fr(100 * c['reduction'], 1)} %", psnr, fr(c["ssim"], 4), snr, ma.verdict(c, meilleur),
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


class VueAudio:
    def __init__(self, parent):
        self.cadre = ttk.Frame(parent)
        self.chemin = None
        self.tmp_orig = os.path.join(tempfile.gettempdir(), "examen_audio_orig.wav")
        self.tmp_rest = os.path.join(tempfile.gettempdir(), "examen_audio_rest.wav")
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
        self.lbl_statut = ttk.Label(pied, text="Sélectionne un fichier audio.", width=60, anchor="e")
        self.lbl_statut.grid(row=0, column=1, padx=(10, 0))

    def definir_actions(self, on_lancer, on_lancer_manuel):
        self._on_lancer = on_lancer
        self._on_lancer_manuel = on_lancer_manuel

    def _carte_fichier(self):
        carte = Carte(self.cadre, marge=12)
        carte.pack(fill="x", padx=14, pady=(8, 8))
        b = carte.corps
        b.columnconfigure(1, weight=1)

        ttk.Label(b, text="Audio", style="Gras.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 12))
        self.var_chemin = tk.StringVar(value="")
        ttk.Entry(b, textvariable=self.var_chemin, state="readonly").grid(row=0, column=1, sticky="ew")
        ttk.Button(b, text="Parcourir...", command=self._televerser).grid(row=0, column=2, padx=(8, 0))

        man = tk.Frame(b, bg=CARTE)
        man.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        ttk.Label(man, text="Choix manuel", style="Gras.TLabel").pack(side="left", padx=(0, 10))
        self.var_codec = tk.StringVar(value=CHOIX_AUDIO[0][0])
        ttk.Combobox(man, textvariable=self.var_codec, values=[x[0] for x in CHOIX_AUDIO],
                     width=22, state="readonly").pack(side="left")
        ttk.Label(man, text=" + ", style="Gras.TLabel").pack(side="left", padx=4)
        self.var_post = tk.StringVar(value=CHOIX_POST[0][0])
        ttk.Combobox(man, textvariable=self.var_post, values=[x[0] for x in CHOIX_POST],
                     width=13, state="readonly").pack(side="left", padx=(0, 10))
        self.btn_manuel = ttk.Button(man, text="Compresser avec ce choix", style="Secondaire.TButton",
                                     command=lambda: self._on_lancer_manuel() if self._on_lancer_manuel else None)
        self.btn_manuel.pack(side="left")

        self.btn_go = ttk.Button(b, text="Compresser", style="Accent.TButton",
                                 command=lambda: self._on_lancer() if self._on_lancer else None)
        self.btn_go.grid(row=0, column=3, rowspan=2, padx=(20, 0), sticky="ns")

    def _televerser(self):
        chemin = filedialog.askopenfilename(
            title="Choisir un audio",
            filetypes=[("Audio", "*.wav *.flac *.mp3 *.ogg *.m4a *.aac"), ("Tous les fichiers", "*.*")])
        if chemin:
            self.choisir(chemin)

    def choisir(self, chemin):
        self.chemin = chemin
        self.var_chemin.set(chemin)
        self.raz()
        self.lbl_statut.configure(text="Prêt.")

    def lire_choix_manuel(self):
        return dict(CHOIX_AUDIO)[self.var_codec.get()], dict(CHOIX_POST)[self.var_post.get()]

    def selectionner_onglet_comparaison(self):
        self.cahier.select(self.onglet1)

    def _onglet_comparaison(self):
        o = self.onglet1
        o.columnconfigure(0, weight=1)
        o.rowconfigure(0, weight=3)
        o.rowconfigure(1, weight=1)
        carte_e = Carte(o, "Exploration : toutes les techniques audio (sur extrait central 30 s si > 45 s)", marge=10)
        carte_e.grid(row=0, column=0, sticky="nsew")
        cadre, self.table = _creer_table(carte_e.corps, 12)
        cadre.pack(fill="both", expand=True)
        carte_v = Carte(o, "Validation des meilleures combinaisons sur l'audio entier", marge=10)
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
        gauche.columnconfigure(0, weight=1, uniform="s")
        gauche.columnconfigure(1, weight=1, uniform="s")
        gauche.rowconfigure(2, weight=1)

        self.onde_orig = Onde(gauche, "Forme d'onde initiale")
        self.onde_orig.grid(row=0, column=0, sticky="ew", padx=(0, 5), pady=(0, 6))
        self.onde_rest = Onde(gauche, "Après compression puis décodage")
        self.onde_rest.grid(row=0, column=1, sticky="ew", padx=(5, 0), pady=(0, 6))

        ecoute = tk.Frame(gauche, bg=FOND)
        ecoute.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        self.btn_ec_orig = ttk.Button(ecoute, text="🔊 Écouter l'original", command=lambda: self._ecouter(self.tmp_orig), state="disabled")
        self.btn_ec_orig.pack(side="left", padx=(0, 8))
        self.btn_ec_rest = ttk.Button(ecoute, text="🔊 Écouter compressé", command=lambda: self._ecouter(self.tmp_rest), state="disabled")
        self.btn_ec_rest.pack(side="left", padx=(0, 8))
        self.btn_stop = ttk.Button(ecoute, text="⏹ Arrêter", command=self._arreter_son, state="disabled")
        self.btn_stop.pack(side="left")

        self.spec_orig = PanneauImage(gauche, "Spectrogramme initial (0..Nyquist)")
        self.spec_orig.grid(row=2, column=0, sticky="nsew", padx=(0, 5))
        self.spec_rest = PanneauImage(gauche, "Spectrogramme restauré")
        self.spec_rest.grid(row=2, column=1, sticky="nsew", padx=(5, 0))

        droite = tk.Frame(o, bg=FOND)
        droite.grid(row=0, column=1, sticky="nsew")
        droite.columnconfigure(0, weight=1, uniform="t")
        droite.columnconfigure(1, weight=1, uniform="t")
        droite.rowconfigure(2, weight=1)
        self.t_red, self.t_taille, self.t_psnr, self.t_ssim = (Tuile(droite, t, 230, compact=True) for t in (
            "RÉDUCTION", "TAILLE DU FICHIER", "PSNR SPECTRAL", "SSIM SPECTRAL"))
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
        self._arreter_son()
        for b in (self.btn_ec_orig, self.btn_ec_rest, self.btn_stop):
            b.configure(state="disabled")
        self.onde_orig.definir("Forme d'onde initiale", None, 32768.0, ACCENT)
        self.onde_rest.definir("Après compression puis décodage", None, 32768.0, VERT)
        self.spec_orig.afficher(None)
        self.spec_rest.afficher(None)
        for t in (self.t_red, self.t_taille, self.t_psnr, self.t_ssim):
            t.raz()
        self.lbl_gagnant.configure(text="—")

    def raz(self):
        self.table.delete(*self.table.get_children())
        self.table_val.delete(*self.table_val.get_children())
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

    def afficher_validation(self, c):
        v, tag = _ligne_table(c)
        self.table_val.insert("", "end", values=v, tags=(tag,))

    def afficher_resultat(self, d):
        c = d["cand"]
        self.table_val.delete(*self.table_val.get_children())
        marque = False
        for v in sorted(d["valides"], key=ma.cle_rang):
            est = (not marque) and v["famille"] == c["famille"] and v["params"] == c["params"] and v.get("post") == c.get("post")
            marque = marque or est
            vals, tag = _ligne_table(v, meilleur=est and v["ok"] and v["atteint"])
            self.table_val.insert("", "end", values=vals, tags=(tag,))

        orig, rest, rate = d["orig"], d["rest"], d["rate"]
        self.onde_orig.definir("Forme d'onde initiale (canal G)", orig[:, 0], 32768.0, ACCENT)
        self.onde_rest.definir("Après compression puis décodage", rest[:, 0], 32768.0, VERT)
        self.spec_orig.afficher(vers_pil(ma.spectrogramme_rgb(orig)))
        self.spec_rest.afficher(vers_pil(ma.spectrogramme_rgb(rest)))
        ma.ecrire_wav(self.tmp_orig, orig, rate)
        ma.ecrire_wav(self.tmp_rest, rest, rate)
        if winsound is not None:
            for b in (self.btn_ec_orig, self.btn_ec_rest, self.btn_stop):
                b.configure(state="normal")

        red = 100 * c["reduction"]
        self.t_red.maj(f"{fr(red, 1)} %", "objectif −70 % atteint ✔" if c["atteint"] else "objectif −70 % NON atteint",
                       VERT if c["atteint"] else ORANGE)
        self.t_taille.maj(ma.taille_lisible(c["taille"]), f"au lieu de {ma.taille_lisible(d['disque'])}", ENCRE)
        if c["identique"]:
            self.t_psnr.maj("+∞ dB", "sans perte : signal identique", VERT)
            self.t_ssim.maj("1", "spectre identique", VERT)
        else:
            self.t_psnr.maj(f"{fr(c['psnr'])} dB", f"onde {fr(c['psnr_onde'])} dB · SNR {fr(c['snr'])} dB",
                            VERT if c["psnr"] >= ma.PSNR_MIN else ROUGE)
            self.t_ssim.maj(fr(c["ssim"], 4), f"SSIM 1D {fr(c['ssim_onde'], 4)} · LSD {fr(c['lsd'])} dB",
                            VERT if c["ssim"] >= ma.SSIM_MIN else ROUGE)

        self.lbl_gagnant.configure(text=ma.nom_combinaison(c))
        self.cahier.select(self.onglet2)

    def _ecouter(self, chemin):
        if winsound and os.path.exists(chemin):
            winsound.PlaySound(chemin, winsound.SND_FILENAME | winsound.SND_ASYNC)

    def _arreter_son(self):
        if winsound:
            winsound.PlaySound(None, 0)

    def afficher_erreur(self, trace):
        messagebox.showerror("Erreur Audio", trace[-1800:])

    def fin_execution(self, erreur):
        self.prog.stop()
        self.prog.configure(mode="determinate", value=0)
        self.definir_etat_boutons(True)
        self.lbl_statut.configure(text="Erreur." if erreur else "Terminé.")
