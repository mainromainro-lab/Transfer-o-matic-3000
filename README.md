# TRANSFER-O-MATIC 3000

Vide tes cartes SD de drone FPV en vitesse après une session et range tes rushs proprement, sans réfléchir.

> **Bêta privée.** Merci de ne pas diffuser l'appli ni ce dépôt. C'est un premier jet : des bugs sont possibles, remonte-les (voir en bas).

---

## 1. Installer

1. Va dans **[Releases](../../releases)** (colonne de droite) et ouvre la version la plus récente.
2. Dans **Assets**, télécharge `TRANSFER-O-MATIC-3000-windows.zip`.
3. Dézippe-le où tu veux (ex. `Documents\TRANSFER-O-MATIC 3000`). Garde tout le dossier ensemble.
4. Lance `TRANSFER-O-MATIC 3000.exe`. Fais un raccourci sur le bureau si tu veux.

Pas besoin d'installer Python. Il faut Windows 10 ou 11.

**Windows affiche « Windows a protégé votre ordinateur » ?** C'est normal, l'exe n'est pas signé : clique **Informations complémentaires** › **Exécuter quand même**.

**Erreur « Python.Runtime » au lancement ?** Clic droit sur le zip téléchargé › **Propriétés** › coche **Débloquer** › **OK**, puis redézippe-le.

## 2. Premier lancement

- Accepte l'écran d'avertissement de la bêta.
- Dans **Réglages**, choisis ton **dossier des rushs** (là où tout sera rangé).
- Dans **Matériel**, déclare tes **frames** et leur **VTX** (O3, O4, O4 Pro…). Branche une fois chaque unité : l'appli lit son n° de série et la reconnaîtra ensuite toute seule.
- Tout est mémorisé.

## 3. Après une session de vol

| Étape | Ce que tu fais |
|---|---|
| **01 Dépôt** | Branche tes cartes **une par une** (VTX DJI en USB, carte SD, action cam). Clique **Déposer**. Quand c'est marqué « déposée », débranche et passe à la suivante. Téléphone, GoPro ou vieux rushs : **Déposer depuis un dossier**. Pas vu ta carte ? **Actualiser**. Quand tout est là : **Tout est déposé, organiser**. |
| **02 Session** | Les jours qui se suivent sont regroupés. Coche le ou les **spots** et donne un **nom de session** (mot-clé repère). Coupe ou fusionne si besoin. |
| **03 Tri** | Clips d'action cam : coche la catégorie (B-roll, face cam, vol sur le drone, stick cam). Survole une vignette pour faire défiler la vidéo. |
| **04 Aperçu** | Vérifie l'arborescence avant de valider. Tu peux revenir en arrière, tes saisies sont gardées. |
| **05 Rangement** | L'appli range tout. Le dépôt se vide tout seul. |

Résultat : un dossier par session, du type `AAAA_MM_JJ SPOT FRAME nom de session`, avec les rushs drone dans `RUSH FPV`, triés dans l'ordre et numérotés par vol.

### Sécurité
- L'appli **copie seulement** : elle ne déplace, ne renomme et n'efface **jamais rien** sur tes cartes. Tu les vides toi-même, quand tu veux.
- Chaque fichier copié est relu et comparé à l'original (empreinte SHA-256) avant d'être validé.
- Les fichiers déjà importés sont repérés : pas de doublon si tu rebranches une carte pas vidée.
- Coupure (carte retirée, appli fermée) : rien n'est perdu, redépose et seuls les fichiers manquants sont copiés.

## 4. Mettre à jour

1. Télécharge le nouveau zip dans **[Releases](../../releases)**.
2. Ferme l'appli, supprime l'ancien dossier et dézippe le nouveau à la place.

Tes réglages, frames et l'historique des imports sont gardés : ils sont stockés à part, dans `%APPDATA%\TransferOMatic\`.

Pour être prévenu des nouvelles versions : bouton **Watch** en haut de cette page › **Custom** › **Releases**.

## 5. Bug ou idée ?

Dans l'appli : bouton **?** en haut à droite › **Bug ou idée ?**. Le formulaire s'ouvre avec le rapport de diagnostic déjà rempli. Joins une capture si tu peux.

Limites connues et détails : voir [LISEZMOI.txt](LISEZMOI.txt).

---

## Pour Romain : publier une nouvelle version

1. Mets le nouveau code dans le dépôt (et `VERSION` dans `core.py`).
2. **Releases** › **Draft a new release** › tag `vX.Y.Z-beta` (ex. `v0.7.1-beta`) › coche **Set as a pre-release** › **Publish**.
3. GitHub compile l'exe tout seul (~5 min, onglet **Actions**) et l'ajoute à la release.

Inviter un testeur : **Settings** › **Collaborators** › **Add people** (il lui faut un compte GitHub gratuit).

En local : `lancer.bat` pour tester, `compiler.bat` pour fabriquer l'exe à la main.

© 2026 Romain (KRIV). Tous droits réservés. Reproduction et diffusion interdites sans accord écrit.
