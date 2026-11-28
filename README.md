# Compression de données

Application Python (architecture **MVC**, interface Tkinter) permettant de compresser des fichiers **Image**, **Vidéo**, **Texte** et **Audio** avec un objectif de **réduction d'au moins 70 %** par rapport à la taille sur disque, tout en respectant des contraintes strictes de fidélité :

- **Texte** : compression **sans perte obligatoire** (vérification octet à octet et empreinte `SHA-256`).
- **Image, Audio, Vidéo** : compression **sans perte**, ou **avec perte** sous réserve de respecter **`PSNR ≥ 35 dB`** et **`SSIM ≥ 0,95`** après décompression réelle (aller-retour sur disque).

---

## Remarque sur les résultats Image (AVIF et JPEG XL)

Pour la compression d'image, les techniques **AVIF** et **JPEG XL** fonctionnent toutes les deux très bien et atteignent toutes les deux les objectifs de taille (−70 %) et de qualité (`PSNR ≥ 35 dB` et `SSIM ≥ 0,95`).  
Dans l'onglet **« 2. Meilleur résultat »**, **le système affiche uniquement le meilleur résultat retenu** selon l'ordre de classement (qualité maximale parmi les combinaisons conformes pour l'image), tandis que l'ensemble des techniques et leurs scores comparatifs restent visibles dans le tableau **« 1. Comparaison des combinaisons »**.

---

## Fonctionnalités

1. **Comparaison automatique (`Compresser`)** :
   - Évalue en parallèle toutes les combinaisons applicables au type de fichier (codecs dédiés, compresseurs généraux et post-compression).
   - Effectue une phase d'exploration rapide (extrait représentatif pour les gros fichiers), puis valide les meilleures combinaisons sur le fichier complet avant d'enregistrer et de vérifier le fichier final dans `resultats/`.
2. **Choix manuel (`Compresser avec ce choix`)** :
   - Permet de sélectionner directement une technique ou une combinaison (`Codec + Post-compresseur`) sans relancer toute la comparaison.
3. **Interface épurée** :
   - Onglets principaux **Image** et **Vidéo**, plus menu **`⋯`** pour accéder à **Texte** et **Audio**.
   - Aperçu miniature carré dès la sélection d'une image ou d'une vidéo, et comparaison visuelle/sonore avant/après décompression.

---

## Techniques intégrées

- **Images** : `AVIF`, `JPEG XL`, `PNG-8`, `DjVu` *(optionnel, nécessite DjVuLibre `c44`/`ddjvu`)*
- **Vidéo** : `H.265 (libx265)`, `VP9 (libvpx-vp9)`, `VP8 (libvpx)`
- **Audio** : `Opus`, `AC-3`, `WMA`, `DTS`, `AMR` (`AMR-WB` / `AMR-NB`)
- **Compresseurs généraux sans perte** : `7-Zip` (`LZMA2`, `PPMd`), `xz`, `Bzip2`, `Brotli`, `LZ4`

---

## Architecture MVC

```text
data_compress/
├── main.py                 # Point d'entrée de l'application
├── lancer.bat              # Lanceur Windows (utilise le venv du projet)
├── requirements.txt        # Dépendances Python
├── .gitignore              # Exclut __pycache__/, resultats/, etc.
├── modeles/                # Algorithmes de compression, métriques MSE/PSNR/SSIM, I/O
│   ├── compresseurs.py
│   ├── metriques.py
│   ├── modele_image.py
│   ├── modele_texte.py
│   ├── modele_audio.py
│   └── modele_video.py
├── vues/                   # Interface graphique Tkinter et composants réutilisables
│   ├── composants_ui.py
│   ├── vue_image.py
│   ├── vue_texte.py
│   ├── vue_audio.py
│   └── vue_video.py
└── controleurs/            # Orchestration threads, file d'événements, liaison Vue <-> Modèle
    ├── controleur_base.py
    ├── controleur_image.py
    ├── controleur_texte.py
    ├── controleur_audio.py
    └── controleur_video.py
```

---

## Installation et lancement

### 1. Dépendances Python (Python 3.10+)

```powershell
python -m pip install -r requirements.txt
```

*(Note : `ffmpeg` est embarqué automatiquement via le paquet `imageio-ffmpeg`.)*

### 2. Lancer l'application

- Sous Windows, double-cliquer sur **`lancer.bat`**, ou exécuter depuis `data_compress/` :

```powershell
..\compression_sans_perte_img\.venv\Scripts\python.exe main.py
```

Option pour ouvrir directement un onglet précis :

```powershell
..\compression_sans_perte_img\.venv\Scripts\python.exe main.py --onglet video
```
