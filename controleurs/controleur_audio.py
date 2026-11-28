"""Controleur pour la compression de fichiers audio."""
from tkinter import messagebox

from modeles import modele_audio as ma
from .controleur_base import ControleurBase


class ControleurAudio(ControleurBase):
    def __init__(self, racine, vue, dossier_sortie):
        super().__init__(racine, vue, dossier_sortie)
        vue.definir_actions(self.lancer, self.lancer_manuel)

    def lancer(self):
        if self.est_occupe():
            return
        chemin = self.vue.chemin
        if not chemin:
            messagebox.showinfo("Audio", "Sélectionne d'abord un fichier audio.")
            return
        self.vue.selectionner_onglet_comparaison()
        self._executer(ma.comparer, chemin, self.dossier_sortie)

    def lancer_manuel(self):
        if self.est_occupe():
            return
        chemin = self.vue.chemin
        if not chemin:
            messagebox.showinfo("Audio", "Sélectionne d'abord un fichier audio.")
            return
        choix, post = self.vue.lire_choix_manuel()
        self._executer(
            lambda ch, ds, c, p, evt: ma.compresser_manuel(ch, ds, c, p, evt, None),
            chemin,
            self.dossier_sortie,
            choix,
            post,
        )
