"""Controleur de base : gestion du thread de calcul, de la file d'evenements et de la boucle UI."""
import queue
import threading
import traceback


class ControleurBase:
    """Relie une vue Tkinter a un modele de compression via une file thread-safe."""

    def __init__(self, racine, vue, dossier_sortie):
        self.racine = racine
        self.vue = vue
        self.dossier_sortie = dossier_sortie
        self.q = queue.Queue()
        self.thread = None
        self.racine.after(100, self._boucle)

    def est_occupe(self):
        return self.thread is not None and self.thread.is_alive()

    def _executer(self, fonction, *args):
        if self.est_occupe():
            return
        self.vue.raz()
        self.vue.definir_etat_boutons(False)
        evt = lambda genre, valeur: self.q.put((genre, valeur))
        self.thread = threading.Thread(
            target=self._travail,
            args=(fonction, args + (evt,), evt),
            daemon=True,
        )
        self.thread.start()

    def _travail(self, fonction, args, evt):
        try:
            fonction(*args)
            evt("fin", False)
        except Exception:
            evt("erreur", traceback.format_exc())
            evt("fin", True)

    def _boucle(self):
        try:
            for _ in range(80):
                genre, valeur = self.q.get_nowait()
                methode = getattr(self, "_ev_" + genre, None)
                if methode is not None:
                    methode(valeur)
        except queue.Empty:
            pass
        self.racine.after(100, self._boucle)

    def _ev_etat(self, v):
        self.vue.afficher_etat(*v)

    def _ev_info(self, d):
        self.vue.afficher_info(d)

    def _ev_ligne(self, c):
        self.vue.afficher_ligne(c)

    def _ev_classement(self, classees):
        self.vue.afficher_classement(classees)

    def _ev_validation(self, c):
        self.vue.afficher_validation(c)

    def _ev_resultat(self, d):
        self.vue.afficher_resultat(d)

    def _ev_erreur(self, trace):
        self.vue.afficher_erreur(trace)

    def _ev_fin(self, erreur):
        self.vue.fin_execution(erreur)
