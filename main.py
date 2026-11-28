"""Point d'entree principal (architecture MVC) : Compression de donnees."""
import argparse
import os
import sys
import tkinter as tk

DOSSIER = os.path.dirname(os.path.abspath(__file__))
if DOSSIER not in sys.path:
    sys.path.insert(0, DOSSIER)

from controleurs.controleur_audio import ControleurAudio        # noqa: E402
from controleurs.controleur_image import ControleurImage        # noqa: E402
from controleurs.controleur_texte import ControleurTexte        # noqa: E402
from controleurs.controleur_video import ControleurVideo        # noqa: E402
from vues import composants_ui as ui                            # noqa: E402
from vues.composants_ui import ACCENT, ACCENT_C, ACCENT_F, CARTE, ENCRE, FOND, GRIS  # noqa: E402
from vues.vue_audio import VueAudio                           # noqa: E402
from vues.vue_image import VueImage                           # noqa: E402
from vues.vue_texte import VueTexte                           # noqa: E402
from vues.vue_video import VueVideo                           # noqa: E402


def main():
    pa = argparse.ArgumentParser()
    pa.add_argument("--fichier", help="fichier à ouvrir au démarrage")
    pa.add_argument("--onglet", choices=("image", "texte", "audio", "video"), default="image",
                    help="onglet à afficher au démarrage")
    pa.add_argument("--auto", action="store_true", help="test : lance la comparaison tout de suite")
    pa.add_argument("--capture", help="test : préfixe des captures d'écran (puis ferme)")
    args = pa.parse_args()
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    racine = tk.Tk()
    racine.title("Compression de données")
    racine.geometry(f"1900x{os.environ.get('EXAMEN_HAUTEUR', 1030)}+0+0" if args.capture else "1450x960")
    racine.minsize(1200, 800)
    if not args.capture:
        try:
            racine.state("zoomed")
        except tk.TclError:
            pass
    ui.appliquer_style(racine)

    barre = tk.Frame(racine, bg=FOND)
    barre.pack(fill="x", padx=14, pady=(10, 0))

    conteneur = tk.Frame(racine, bg=FOND)
    conteneur.pack(fill="both", expand=True)

    dossier_res = os.path.join(DOSSIER, "resultats")
    vues = {
        "image": VueImage(conteneur),
        "video": VueVideo(racine, conteneur),
        "texte": VueTexte(conteneur),
        "audio": VueAudio(conteneur),
    }
    ctrl_image = ControleurImage(racine, vues["image"], dossier_res, args.fichier, args.auto, args.capture)
    ControleurVideo(racine, vues["video"], dossier_res)
    ControleurTexte(racine, vues["texte"], dossier_res)
    ControleurAudio(racine, vues["audio"], dossier_res)

    boutons = {}

    def choisir_onglet(cle):
        for v in vues.values():
            v.cadre.pack_forget()
        vues[cle].cadre.pack(fill="both", expand=True)
        for nom_b, btn in boutons.items():
            actif = (nom_b == cle) or (nom_b == "plus" and cle in ("texte", "audio"))
            btn.configure(bg=ACCENT if actif else "#DCE2EE", fg="#FFFFFF" if actif else GRIS)
        if cle == "texte":
            boutons["plus"].configure(text="⋯  Texte")
        elif cle == "audio":
            boutons["plus"].configure(text="⋯  Audio")
        else:
            boutons["plus"].configure(text="⋯")

    for cle, lib in (("image", "Image"), ("video", "Vidéo")):
        b = tk.Button(barre, text=lib, bd=0, relief="flat", cursor="hand2",
                      font=(ui.POLICE, 12, "bold"), padx=32, pady=8,
                      command=lambda c=cle: choisir_onglet(c))
        b.pack(side="left", padx=(0, 4))
        boutons[cle] = b

    menu_plus = tk.Menu(racine, tearoff=0, bg=CARTE, fg=ENCRE, activebackground=ACCENT_C,
                        activeforeground=ACCENT_F, font=(ui.POLICE, 11))
    menu_plus.add_command(label="  Texte  ", command=lambda: choisir_onglet("texte"))
    menu_plus.add_command(label="  Audio  ", command=lambda: choisir_onglet("audio"))

    def ouvrir_menu():
        bx = btn_plus.winfo_rootx()
        by = btn_plus.winfo_rooty() + btn_plus.winfo_height()
        menu_plus.tk_popup(bx, by)

    btn_plus = tk.Button(barre, text="⋯", bd=0, relief="flat", cursor="hand2",
                         font=(ui.POLICE, 12, "bold"), padx=18, pady=8, command=ouvrir_menu)
    btn_plus.pack(side="left")
    boutons["plus"] = btn_plus

    choisir_onglet(args.onglet)

    def capturer():
        from PIL import ImageGrab
        racine.attributes("-topmost", True)
        racine.lift()
        for nom, afficher in vues["image"].captures():
            afficher()
            racine.update()
            racine.after(500)
            racine.update()
            x, y = racine.winfo_rootx(), racine.winfo_rooty()
            ImageGrab.grab(bbox=(x, y, x + racine.winfo_width(), y + racine.winfo_height())).save(
                f"{args.capture}_{nom}.png")
        racine.destroy()

    ctrl_image.rappel_capture = capturer
    racine.mainloop()


if __name__ == "__main__":
    main()
