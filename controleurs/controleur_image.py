"""Controleur pour la compression d'images."""
from tkinter import messagebox

from modeles import modele_image as mi
from .controleur_base import ControleurBase


class ControleurImage(ControleurBase):
    def __init__(self, racine, vue, dossier_sortie, fichier=None, auto=False, capture=None):
        super().__init__(racine, vue, dossier_sortie)
        self.capture = capture
        self.rappel_capture = None
        vue.definir_actions(self.lancer, self.lancer_manuel)
        if fichier:
            vue.choisir(fichier)
            if auto:
                racine.after(500, self.lancer)

    def lancer(self):
        if self.est_occupe():
            return
        chemin = self.vue.chemin
        if not chemin:
            messagebox.showinfo("Image", "Sélectionne d'abord une image.")
            return
        self.vue.selectionner_onglet_comparaison()
        self._executer(mi.comparer, chemin, self.dossier_sortie)

    def lancer_manuel(self):
        if self.est_occupe():
            return
        chemin = self.vue.chemin
        if not chemin:
            messagebox.showinfo("Image", "Sélectionne d'abord une image.")
            return
        choix, post = self.vue.lire_choix_manuel()
        self._executer(
            lambda ch, ds, c, p, evt: mi.compresser_manuel(
                ch, ds, c, p, evt, qualite=None, couleurs=None, djvu_db=None
            ),
            chemin,
            self.dossier_sortie,
            choix,
            post,
        )

    def _ev_fin(self, erreur):
        super()._ev_fin(erreur)
        if self.capture and self.rappel_capture:
            self.racine.after(300 if erreur else 900, self.racine.destroy if erreur else self.rappel_capture)
