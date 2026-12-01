# Réveil EcoleDirecte

[![tests](https://github.com/louskyfly/reveil-ecoledirecte/actions/workflows/tests.yml/badge.svg)](https://github.com/louskyfly/reveil-ecoledirecte/actions/workflows/tests.yml)
[![licence: MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)

Une petite application locale qui lit ton emploi du temps **EcoleDirecte**, calcule l'heure
à laquelle tu dois te lever (en tenant compte de ta préparation et de ton trajet), puis
**sonne au bon moment**. Elle vérifie l'emploi du temps en continu : si un cours est
annulé, déplacé ou commence plus tard, l'heure du réveil est recalculée automatiquement.

```
heure de réveil = début du premier cours − préparation − trajet − marge
```

Exemple : cours à 08:00, 30 min de préparation, 15 min de trajet, 5 min de marge
→ réveil à **07:10**, départ à **07:40**.

![Aperçu de l'application](docs/apercu.jpg)

## Démarrage

1. Vérifie que **Python 3.10+** est installé (`py --version`).
2. Double-clique sur **`run.bat`** (ou lis `LISEZ-MOI.txt`).
3. Le navigateur s'ouvre sur <http://127.0.0.1:8765>.

L'app démarre en **mode démo** avec un emploi du temps fictif, pour tout tester sans compte.
Si elle tourne déjà, `run.bat` ouvre simplement la page existante au lieu de lancer un
deuxième serveur.

> **Ne double-clique pas sur `index.html` et ne lance pas `python -m http.server`.**
> L'application a besoin de son serveur Python (`run.py`) pour parler à EcoleDirecte,
> calculer le réveil et diffuser les changements. Un simple serveur de fichiers affiche
> la page mais laisse « Le serveur local ne répond pas ».

En ligne de commande :

```bash
py run.py
```

## Brancher ton compte EcoleDirecte

1. Ouvre **Réglages** (roue dentée en haut à droite).
2. Section **Compte EcoleDirecte** → **Mon compte**.
3. Saisis ton identifiant (souvent `prenom.nom`, parfois l'adresse e-mail) et ton
   mot de passe, puis **Connecter EcoleDirecte**.
4. Si EcoleDirecte demande une double authentification (question de sécurité au premier
   appareil), la question s'affiche : choisis la réponse et valide. L'appareil est ensuite
   mémorisé pour les prochaines connexions.

L'identifiant et le mot de passe restent **sur cet ordinateur**, dans
`data/config.json` (en clair : ne partage pas ce dossier). Rien n'est envoyé à un
serveur tiers. **Déconnecter** efface le mot de passe et l'appareil de confiance.

> L'API EcoleDirecte utilisée est une API non officielle (celle de l'application mobile).
> Elle peut changer sans préavis. Le login exige une poignée de main « GTK » : sans elle,
> EcoleDirecte répond « identifiant ou mot de passe invalide » même avec de bons codes.
> L'application la reproduit, ainsi que le QCM de double authentification.

## Ce que fait l'application

- **Réveil calculé** à partir du premier cours réel (les cours annulés sont ignorés).
- **Préparation, trajet, marge** réglables en direct : l'heure se met à jour instantanément.
- **Actualisation en continu** (toutes les 30 s à 10 min, réglable) : ajout, suppression,
  déplacement, changement de salle ou annulation → l'alerte est recalculée et l'événement
  apparaît dans « Changements ».
- **Mode heure fixe** si tu préfères un réveil à heure constante.
- **Jours de réveil** (lundi → dimanche).
- **Musique** : 4 sonneries intégrées (harpe, cloche, aube, réveil énergique) + tes propres
  fichiers audio. Volume réglable, bouton « Écouter ».
- **Répétition** (snooze) configurable, bouton « Arrêter » plein écran.
- **Notification système** et **maintien de l'écran allumé** (Wake Lock) en option.
- **Emploi du temps** jour par jour avec cours en cours, prochain cours, salles, professeurs.
- **Hors ligne** : le dernier emploi du temps reçu est conservé (`data/cache.json`) ;
  si EcoleDirecte est injoignable, le réveil continue avec ce cache.

## Musique personnelle

Dépose tes fichiers `.mp3`, `.wav`, `.ogg`, `.m4a`… dans :

```
data/music/
```

Ils apparaissent dans la liste **Réglages → Musique** après actualisation de la page.

## Fiabilité du réveil — à lire

Le réveil sonne **dans le navigateur**. Pour qu'il fonctionne vraiment :

1. **Garde l'onglet ouvert.** Tu peux l'installer comme application (Chrome/Edge →
   « Installer ») pour qu'il reste accessible.
2. **Laisse le serveur tourner** (la fenêtre `run.bat`). La fermer arrête le réveil.
3. **Clique sur « Activer le son »** après chaque ouverture de page : les navigateurs
   interdisent le son sans interaction. Le bouton passe à « Son activé ».
4. Le serveur **empêche Windows de se mettre en veille** pendant qu'il tourne
   (`--allow-sleep` pour désactiver). L'écran peut s'éteindre, le réveil sonnera quand même.
5. Vérifie que le **son du système** n'est pas coupé et que l'onglet n'est pas muet.
6. Utilise **« Tester l'alarme »** pour vérifier le son et le volume.

![Écran de réveil](docs/alarme.jpg)

### Utiliser le téléphone comme réveil

Sur le même Wi-Fi que le PC :

```bash
py run.py --host 0.0.0.0
```

Puis ouvre `http://ADRESSE-IP-DU-PC:8765` sur le téléphone. Garde l'écran allumé
(l'option Wake Lock aide) et le téléphone branché. Le son doit être activé sur la page.

> Sur téléphone, l'onglet doit rester au premier plan : un navigateur mobile met les
> pages en arrière-plan en veille. Pour un réveil 100 % fiable, garde le PC allumé.

## Réglages

| Réglage | Rôle |
| --- | --- |
| Préparation | Temps entre le réveil et le départ (douche, petit-déjeuner…) |
| Trajet | Temps de trajet jusqu'au lycée/collège |
| Marge | Sécurité en plus |
| Répéter | Durée du snooze |
| Déclencheur | Premier cours, ou heure fixe |
| Jours avec réveil | Jours où le réveil peut sonner |
| Musique / Volume | Sonnerie et niveau sonore |
| Actualisation | Fréquence de vérification de l'emploi du temps |
| Notifications | Notification système au moment du réveil |

## Dépannage

**« Identifiant et/ou mot de passe invalide » alors que les codes sont bons**
C'est le message trompeur d'EcoleDirecte. Vérifie d'abord :
- l'identifiant exact : certains comptes utilisent l'adresse e-mail plutôt que `prenom.nom` ;
- que les mêmes codes fonctionnent sur <https://www.ecoledirecte.com/login> (compte
  débloqué, captcha validé, établissement disponible) ;
- que ton établissement ne passe pas par un ENT (Mon Bureau Numérique, etc.), auquel cas
  la connexion directe à EcoleDirecte peut être refusée.

L'application effectue déjà la poignée de main **GTK** exigée par l'API ; sans elle, ce
même message apparaît pour des identifiants pourtant valides.

**La double authentification revient à chaque connexion**
L'appareil de confiance (`cn`/`cv`) est mémorisé après la première réponse au QCM.
Si le QCM revient, réponds à nouveau : le jeton est enregistré dans `data/config.json`.

**Compte parent avec plusieurs enfants**
L'application utilise le premier élève rattaché au compte.

**Toujours bloqué ?**
Double-clique sur **`diagnostic.bat`** : il teste la connexion étape par étape (jeton GTK,
login, QCM, récupération de l'emploi du temps) sans rien enregistrer, et affiche le code
d'erreur exact renvoyé par EcoleDirecte.

**« La connexion à EcoleDirecte a été interrompue »**
Le réseau (Wi-Fi de l'établissement, opérateur, pare-feu) bloque l'API. Essaie un autre
réseau, ou le partage de connexion du téléphone.

**Le réveil n'a pas sonné**
Onglet fermé ou serveur arrêté, son non activé, PC en veille, volume coupé, ou navigateur
ayant suspendu l'onglet. Ouvre les réglages pour vérifier l'heure calculée, puis teste.

**Le port 8765 est occupé**
Si c'est une autre instance de l'app, `run.bat` ouvre la page existante. Sinon elle choisit
automatiquement le port suivant et affiche l'adresse dans la console.

**J'ai lancé `python -m http.server` / ouvert `index.html`**
Ce n'est pas le bon lanceur : la page s'affiche mais les appels `/api/...` échouent.
Ferme cette page, double-clique sur `run.bat` et utilise l'adresse qu'il affiche.

**Le serveur se ferme tout de suite**
Lance `run.bat` depuis l'explorateur (pas `run.py`), pour garder la fenêtre ouverte et lire
l'erreur. Vérifie que Python 3.10+ est installé et que le dossier `data/` n'est pas en
lecture seule.

**Les accents s'affichent mal dans la console Windows**
Sans effet sur l'application : c'est uniquement l'encodage de la console.

## Tests

```bash
py -m unittest discover -s tests -v
```

26 tests couvrent le parsing des cours EcoleDirecte, le calcul du réveil, les cours
annulés, le mode heure fixe et la détection des changements.

## GitHub et déploiement

Dépôt : <https://github.com/louskyfly/reveil-ecoledirecte> — tests automatiques via GitHub
Actions à chaque envoi.

**GitHub Pages ne peut pas héberger cette application.** Elle a besoin d'un serveur Python
(proxy vers l'API EcoleDirecte, cache, SSE) et de tes identifiants. GitHub sert à versionner
le code, pas à le faire tourner. Si tu ouvres le dépôt via Pages, tu obtiendras une page
inerte : c'est normal.

Trois façons de l'utiliser :

- **En local (recommandé)** : `run.bat`, puis <http://127.0.0.1:8765>.
- **Sur ton réseau** (téléphone) : `py run.py --host 0.0.0.0`, puis l'IP du PC.
- **En Docker** sur un NAS ou un PC perso :

  ```bash
  docker build -t reveil-ecoledirecte .
  docker run -d --name reveil -p 8765:8765 -v reveil-data:/data reveil-ecoledirecte
  ```

> Ne déploie pas cette application sur un serveur public : ton mot de passe EcoleDirecte
> serait stocké sur ce serveur. Le mode local est le mode prévu.

Pour rendre le dépôt privé : `gh repo edit louskyfly/reveil-ecoledirecte --visibility private`.

## Structure

```
run.py                 lanceur
run.bat                lanceur Windows (double-clic)
LISEZ-MOI.txt          rappel de démarrage
diagnostic.py          test pas à pas de la connexion EcoleDirecte
diagnostic.bat         même test en double-clic
app/
  server.py            serveur HTTP local + SSE + blocage de la veille
  service.py           état, rafraîchissement, connexion, changements
  ecoledirecte.py      client de l'API EcoleDirecte
  schedule.py          normalisation des cours + calcul du réveil
  demo.py              emploi du temps de démonstration
  store.py             réglages et cache locaux
  static/              interface (HTML/CSS/JS, sans framework)
data/                  créé au premier lancement (config, cache, musique)
tests/                 tests unitaires
Dockerfile             image d'auto-hébergement
.github/workflows/     tests automatiques
```

## Vie privée

Tout tourne en local sur `127.0.0.1`. Aucune donnée n'est envoyée ailleurs qu'à
EcoleDirecte pour récupérer l'emploi du temps. Les réglages et le cache sont dans
`data/`, le mot de passe est stocké en clair dans `data/config.json` — protège ce dossier
comme tes identifiants.
