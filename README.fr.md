<p align="center"><img src="icon.png" width="96" alt="Icône de Prompt Queue"></p>

<h1 align="center">Prompt Queue</h1>

<p align="center">
Une app Windows pour préparer, classer et envoyer tes demandes à Claude — à la main sur claude.ai,
ou automatiquement par l'API officielle d'Anthropic (file d'attente, boucles, planification, budget de jetons).
<br><br>
<a href="README.md">English</a> · <b>Français</b>
</p>

> **Projet non officiel, sans lien avec Anthropic et non approuvé par Anthropic.** « Claude » est une marque
> d'Anthropic, PBC. L'envoi automatique passe par l'API officielle d'Anthropic avec **ta propre clé API** — l'app
> n'automatise jamais le site claude.ai ni l'application Claude Desktop.

---

## Fonctions

- **Banque de demandes** — titre, instructions, priorité (haute, normale, basse), notes, pièces jointes,
  recherche et filtres, ordre manuel, dupliquer, mettre en pause.
- **Deux façons d'envoyer**
  - **Manuelle (gratuite, sans clé)** — *Copier et ouvrir claude.ai* : les instructions sont copiées, claude.ai
    s'ouvre, tu colles et tu envoies.
  - **Automatique (clé API)** — les demandes partent une à la fois par l'API d'Anthropic, et chaque réponse est
    enregistrée.
- **Fils de conversation** — envoie une demande dans un nouveau fil ou continue un fil existant ; lis, copie et
  exporte les réponses en Markdown.
- **Mode boucle** — après chaque réponse, l'app renvoie un message de relance (ex. `continue`) dans le même fil,
  jusqu'à une **phrase d'arrêt** (ex. `[FIN]`), un nombre maximum ou la fin du budget de la semaine. Une boucle en
  pause reprend là où elle s'était arrêtée.
- **Budget de jetons par semaine** — l'envoi s'arrête quand il est atteint ; les demandes restent en attente.
- **Planification hebdomadaire** — envoi automatique de la file le jour et à l'heure choisis (avec rattrapage si
  l'ordi était fermé).
- **Pièces jointes** — images (PNG, JPG, GIF, WebP), PDF, fichiers texte et code.
- **Nouvel essai automatique** en cas de surcharge ou de limite (429, 529), messages clairs si la clé est invalide
  ou le crédit épuisé.
- **10 langues** — English, 中文, हिन्दी, Español, العربية (de droite à gauche), Français, বাংলা, Português, Русский,
  Bahasa Indonesia. Choisie automatiquement selon Windows au premier lancement.
- Icône dans la barre d'état, démarrage avec Windows, export JSON, sauvegarde de la base.
- Ta clé API est **chiffrée avec ton compte Windows** (DPAPI) et n'est envoyée qu'à `api.anthropic.com`.

## Installation (Windows 10 / 11)

1. Installe **Python 3.10 ou plus récent** depuis [python.org](https://www.python.org/downloads/) en cochant
   **« Add python.exe to PATH »**.
   *(La version du Microsoft Store marche aussi, mais la barre des tâches peut afficher l'icône de Python.)*
2. Télécharge ce dépôt : **Code → Download ZIP**, puis extrais-le (par exemple dans `Documents\Prompt Queue`).
3. Double-clique sur **`install.bat`**. Il crée un environnement Python privé, installe ce qu'il faut et ouvre
   l'app. Il crée aussi les raccourcis *Prompt Queue* sur le Bureau et dans le menu Démarrer.
4. Les fois suivantes, utilise le raccourci du Bureau (ou `start.bat`).

Au premier lancement, choisis ta langue et colle ta clé API si tu en as une.

## Obtenir une clé API (pour l'envoi automatique)

1. Crée un compte sur la [Console Anthropic](https://console.anthropic.com/) et ajoute du crédit.
2. Va dans **Settings → API keys** et crée une clé (`sk-ant-…`).
3. Dans Prompt Queue : **Paramètres → Clé API et modèle**, colle la clé, clique **Tester la clé**.
   La liste des modèles disponibles est lue depuis ton compte.

L'API est **payée à l'usage**, séparément des forfaits Claude Pro et Max. Fixe un **budget de jetons par semaine**
dans Paramètres pour garder le contrôle des coûts.

## Utiliser les boucles

Les boucles servent quand Claude travaille par lots (« voici les 10 premiers… dis *continue* pour la suite »).

1. Dans la demande, coche **Mode boucle**.
2. Message de relance : `continue`.
3. Phrase d'arrêt : par exemple `[FIN]` — et ajoute dans tes instructions :
   *« Quand tout est terminé, écris [FIN]. »*
4. Au besoin, fixe un nombre maximum de relances.

Chaque relance renvoie l'historique du fil : une longue boucle consomme de plus en plus de jetons en entrée. La mise
en cache est activée automatiquement pour réduire ce coût.

## Données et confidentialité

Tout reste dans le dossier `data` à côté de l'app : la base (demandes, fils, réponses), les pièces jointes, les
exports et le journal. Rien n'est envoyé ailleurs, sauf tes demandes vers `api.anthropic.com` quand tu utilises
l'envoi automatique. Supprime le dossier `data` pour remettre l'app à zéro.

## Questions fréquentes

**La barre des tâches affiche le logo Python.** Installe Python depuis python.org au lieu du Microsoft Store,
relance `install.bat`, détache l'ancienne icône et épingle l'app de nouveau.

**Windows SmartScreen me met en garde contre install.bat.** C'est un simple script texte — clic droit → *Modifier*
pour le lire avant de le lancer.

**Est-ce que l'app peut utiliser mon forfait Claude Pro ou Max au lieu de l'API ?** Non. Les conditions
d'Anthropic interdisent d'automatiser le site claude.ai ou l'application de bureau ; l'app n'automatise donc que par
l'API officielle. Pour utiliser ton forfait, sers-toi du bouton manuel *Copier et ouvrir claude.ai*.

## Lancer les tests

```
.venv\Scripts\python.exe tests\test_core.py
```

Les tests utilisent un faux serveur d'API local — aucune clé ni connexion nécessaire.

## Désinstaller

Supprime le dossier de l'app, ainsi que les raccourcis *Prompt Queue* du Bureau et du menu Démarrer
(et `PromptQueue.bat` dans le dossier Démarrage si tu as activé *Démarrer avec Windows*).

## Licence

[MIT](LICENSE)
