"""Controleur pour la compression de videos."""
from tkinter import messagebox

from modeles import modele_video as mv
from .controleur_base import ControleurBase


class ControleurVideo(ControleurBase):
    def __init__(self, racine, vue, dossier_sortie):
        super().__init__(racine, vue, dossier_sortie)
        vue.definir_actions(self.lancer, self.lancer_manuel)

    def lancer(self):
        if self.est_occupe():
            return
        chemin = self.vue.chemin
        if not chemin:
            messagebox.showinfo("Vidéo", "Sélectionne d'abord une vidéo.")
            return
        self.vue.selectionner_onglet_comparaison()
        self._executer(mv.comparer, chemin, self.dossier_sortie)

    def lancer_manuel(self):
        if self.est_occupe():
            return
        chemin = self.vue.chemin
        if not chemin:
            messagebox.showinfo("Vidéo", "Sélectionne d'abord une vidéo.")
            return
        cv, ca, post = self.vue.lire_choix_manuel()
        self._executer(
            lambda ch, ds, v, a, p, evt: mv.compresser_manuel(ch, ds, v, a, p, evt, None),
            chemin,
            self.dossier_sortie,
            cv,
            ca,
            post,
        )
