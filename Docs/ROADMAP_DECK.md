# Plan — Astro-Deck (Portage natif dédié Steam Deck)

Fork dédié **Steam Deck (SteamOS)** basé sur [AstroHybrid (`imnotsharingmyname/pcportastrobot`)](https://github.com/imnotsharingmyname/pcportastrobot) et inspiré de l'expérience utilisateur clé-en-main de [Deck Galaxy (`touyoo0/deck-galaxy`)](https://github.com/touyoo0/deck-galaxy).

---

## 🎯 Expérience cible

1. **Desktop Mode (une seule fois)** : l'utilisateur télécharge et double-clique sur `AstroDeck-Setup-x86_64.AppImage`, choisit son fichier de jeu (`.pkg` PS5 natif, `.zar` ou dossier dump) et le dossier d'installation (SSD interne ou carte SD), puis clique **Installer**.
2. **Installation rapide (~2 min, sans `distrobox`)** : l'installeur télécharge le runtime Linux précompilé depuis les releases `touyoo0/Astro-Deck`, vérifie le SHA-256, extrait uniquement les fichiers de démarrage (~260 Mo), relinke `AstroBot` localement et **ajoute le jeu à Steam** avec ses artworks (`hero`, `grid`, `logo`, `icon`).
3. **Gaming Mode (100 % autonome)** : le jeu démarre sur une **page d'accueil 16:10 navigable à la manette** (*Jouer*, *Options*, *Trophées*, *Quoi de neuf / Mise à jour*, *Quitter*). Les mises à jour se téléchargent et s'appliquent directement depuis l'accueil sans toucher au `.pkg`/dump, aux sauvegardes ni aux mods.

---

## Phase 1 — Socle du fork & build Linux autonome (CI)

- [x] **1.1 Stratégie Git** : maintenir `origin` (`touyoo0/Astro-Deck`) et un remote `upstream` (`imnotsharingmyname/pcportastrobot`) pour récupérer facilement les correctifs jeu / Kyty / AnyPS5.
- [x] **1.2 CI/CD GitHub Actions** : produire automatiquement sur chaque release une archive runtime Linux autonome (`AstroDeck-runtime-vX.Y.Z-x86_64.tar.gz` + `.sha256`), compilée sur une base compatible SteamOS/Arch avec toutes les bibliothèques partagées (`.so`) bundlées (zéro paquet système supplémentaire requis sur SteamOS).
- [x] **1.3 Script d'entrée `astro-deck.sh`** (équivalent de `rogue-galaxy.sh`) : prépare l'environnement (`APS5_GPU_ENGINE=kyty`, `LD_LIBRARY_PATH`, `APS5_APP0_IMAGE`, routage audio PipeWire direct) et gère le lancement Gaming Mode / Gamescope.

---

## Phase 2 — Support natif `.pkg` PS5 sous Linux

*(Actuellement réservé à Windows dans AstroHybrid car `far-ps5pkg` utilise l'API Windows `BCrypt`.)*

- [x] **2.1 Portage crypto** : remplacer la couche Windows `BCrypt` de `3rdparty/ps5pkg` (`far-ps5pkg`) par **OpenSSL** (ou mbedTLS) sous Linux.
- [x] **2.2 Outil `ps5pkgx` Linux** : compiler `ps5pkgx` nativement sous Linux et l'inclure dans le bundle runtime.
- [x] **2.3 Streaming `/app0` natif** : activer le backend de lecture directe (`.pkg`, `.ffpfsc`, `.ffpfs`, `.ffpkg`, `.exfat`) dans le build Linux (`Tools/linux/`), afin que le Steam Deck lise le `.pkg` de 35 Go sur place sans extraction.
- [ ] **2.4 Validation** : vérifier ouverture, lecture de `param.json`, extraction des ~260 Mo de démarrage et streaming in-game depuis un `.pkg` PS5 sous Linux *(validé sur vecteurs crypto + image exFAT synthétique ; reste à valider avec un vrai `.pkg` Astro Bot sur matériel)*.

---

## Phase 3 — Optimisations matérielles & contrôles Steam Deck

Cible matérielle : **APU AMD Van Gogh (RDNA2, 4 cœurs / 8 threads Zen 2, 16 Go LPDDR5 unifiés, 1280×800 LCD 60 Hz / OLED 90 Hz)**.

- [x] **3.1 Mémoire (16 Go unifiés)** : borner l'arène mémoire guest AnyPS5/Kyty et les caches (spans Kraken/ZArchive, staging buffers Vulkan) pour éviter les crashs OOM / swaps agressifs sous SteamOS.
- [x] **3.2 CPU (4c/8t)** : calibrer `0002-linux-reserve-a-core-for-the-Kyty-CP-thread.patch` et limiter les threads d'arrière-plan (décompression, compilation de shaders) pour ne pas affamer le jeu ni le thread GPU.
- [x] **3.3 Profil GPU RDNA2 & 16:10** :
  - Sortie native **1280×800** (plein écran Gamescope sans bordures).
  - Presets internes adaptés au Deck : **540p** (défaut), **600p**, **720p** + upscaling **FSR**.
  - Frame pacing propre à **30 / 40 / 45 FPS** (LCD 60 Hz & OLED 90 Hz) et persistance du cache de pipelines RADV.
- [x] **3.4 Contrôles natifs Steam Deck** :
  - Mapping SDL / Steam Input prêt à l'emploi + **icônes boutons Xbox/Deck** activées par défaut.
  - Câblage du **gyroscope intégré** du Deck et du **micro intégré** (pour les mécaniques de souffle d'*Astro Bot*).
  - Correctif gants Twin-Frog (`APS5_PAD_TRIGGER_STATE=1`) activé par défaut.

---

## Phase 4 — Page d'accueil Gaming Mode & Auto-Updater

*(Architecture reprise de `deck-galaxy` : Home Screen + `update.sh`.)*

- [x] **4.1 Home Screen 16:10 manette-first** (adaptation de `AstroHybrid.App.Avalonia` ou frontend léger dédié Gaming Mode) :
  - Navigation 100 % manette (D-pad / stick / A / B), zéro souris requise.
  - Actions principales : **Jouer**, **Options** (profil perf Deck, résolution interne, limite FPS, contrôles/gyro, cheats, icônes boutons), **Trophées**, **Quitter**.
  - Panneau **« Quoi de neuf »** + bouton **Mettre à jour** dès qu'une nouvelle release `touyoo0/Astro-Deck` est détectée au démarrage.
- [x] **4.2 Auto-updater (`update.sh`)** :
  - Interroge l'API GitHub `touyoo0/Astro-Deck/releases`, télécharge `AstroDeck-runtime-*.tar.gz` + `.sha256` et vérifie l'empreinte.
  - Écrit l'avancement de manière atomique dans `build/update.progress` (`<fraction 0..1 ou -1> <message>` ou `error <message>`) pour l'affichage temps réel dans l'accueil.
  - Remplace uniquement le runtime/launcher et relinke si nécessaire, **sans jamais toucher** au `.pkg`/dump, aux sauvegardes (`_sd_mem`, `_sd`, `_trophy`) ni à `mods/`.

---

## Phase 5 — Installeur One-Click (`AstroDeck-Setup-x86_64.AppImage`)

*(Basé sur `installer/RogueGalaxy-Setup.py` de `deck-galaxy`.)*

- [x] **5.1 Script `installer/AstroDeck-Setup.py`** (Python 3 + GTK 4 / PyGObject, multilingue FR/EN/DE/ES/IT, détection automatique de la langue Steam) :
  - Étape 1 : sélection de la source (`.pkg`, `.zar` ou dossier dump) + dossier d'installation (interne ou carte SD) + validation rapide (`Check source`).
  - Étape 2 : téléchargement de la dernière release `AstroDeck-runtime` + vérification SHA-256, extraction des fichiers de démarrage et relink local avec barre de progression.
  - Étape 3 : ajout automatique dans Steam (`shortcuts.vdf`) avec artworks dédiés (`installer/art/steam/` : `hero`, `grid`, `logo`, `icon`) et paramètres de lancement Gaming Mode.
- [x] **5.2 Empaquetage AppImage** : workflow GitHub Actions construisant et publiant `AstroDeck-Setup-x86_64.AppImage` sur chaque release.

---

## Phase 6 — Playtest Steam Deck & Release v0.1.0

- [ ] **6.1 Test bout-en-bout sur Steam Deck** : installation via `AstroDeck-Setup-x86_64.AppImage` en Desktop Mode → bascule Gaming Mode → Home Screen → partie → mise à jour in-app.
- [x] **6.2 Tableau de playtest** dans `README.md` (galaxie par galaxie, réglages LCD 60 Hz & OLED 90 Hz, bugs connus).
- [ ] **6.3 Release `v0.1.0`** : publication de `AstroDeck-Setup-x86_64.AppImage` et `AstroDeck-runtime-v0.1.0-x86_64.tar.gz` (+ `.sha256`).
