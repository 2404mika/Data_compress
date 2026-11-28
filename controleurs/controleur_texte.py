"""Controleur pour la compression de fichiers texte (sans perte)."""
from tkinter import messagebox

from modeles import modele_texte as mt
from .controleur_base import ControleurBase


class ControleurTexte(ControleurBase):
    def __init__(self, racine, vue, dossier_sortie):
        super().__init__(racine, vue, dossier_sortie)
        vue.definir_actions(self.lancer, self.lancer_manuel)

    def lancer(self):
        if self.est_occupe():
            return
        chemin = self.vue.chemin
        if not chemin:
            messagebox.showinfo("Texte", "Sélectionne d'abord un fichier texte.")
            return
        self.vue.selectionner_onglet_comparaison()
        self._executer(mt.comparer, chemin, self.dossier_sortie)

    def lancer_manuel(self):
        if self.est_occupe():
            return
        chemin = self.vue.chemin
        if not chemin:
            messagebox.showinfo("Texte", "Sélectionne d'abord un fichier texte.")
            return
        nom, post = self.vue.lire_choix_manuel()
        self._executer(mt.compresser_manuel, chemin, self.dossier_sortie, nom, post)
