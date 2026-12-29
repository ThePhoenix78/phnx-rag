<img src="page/logo.png" alt="Logo" width="120">

# Moteur RAG de Phnx
Version 7.3 du 28/12/2026. Il répond à des questions à partir de vos documents, en local : recherche par le sens et par mots, second tri des passages, liens entre documents, réponse avec ses sources.

**Nouveau dans la version 7.3**
- **Archives lues sur place** : `.zip`, `.tar`, `.gz` et bibliothèques Kiwix `.zim`, sans rien décompresser sur le disque. Voir « Archives ».
- **Langue de la réponse** : si le modèle répond quand même dans une autre langue que la question, la réponse est traduite, avec les mêmes chiffres et les mêmes sources.

**Nouveau dans la version 7**
- **Mode Discussion** : une vraie conversation, qui cherche dans vos documents quand il le faut.
- **Rédaction plus sûre d'elle** : la réponse est donnée dès la première phrase, sans doute inutile.
- **Relecture** : une réponse qui hésite est relue, et réécrite si un passage répond mieux. Aucune relecture ne garantit une réponse exacte.
- **Comparaisons** : chaque élément comparé a sa propre recherche.
- **Copies** : deux documents au texte strictement identique ne prennent qu'une place ; les autres titres sont cités.
- **Sans jeton par défaut** sur cette machine. `--sessions` remet les jetons.

Relecture et comparaisons s'éteignent séparément : `--no-relecture`, `--no-comparaisons`. Le regroupement des copies est toujours actif. `--voisins` montre aussi au modèle le texte avant et après chaque passage : éteint par défaut, car nos essais n'ont montré aucun gain pour 49 % de texte en plus.

Nos mesures, sur des documents inventés avec Mistral 5 Nano : 83 % de réponses justes en version 6, 88 à 90 % en version 7. La relecture ajoute 2,5 secondes en moyenne, surtout sur les réponses hésitantes.

**Version 6** : même comportement, code réorganisé pour être repris facilement. Le plan des fichiers est au début de `DOCUMENTATION.md`.

**Version 5**
- File d'attente : plusieurs personnes peuvent poser leurs questions ; chacune passe à son tour et voit sa place.
- Une question simple passe devant les étapes d'une longue question.
- `--paralleles 2` : deux demandes en même temps, si votre modèle de discussion sait le faire (`llama-server -np 2`). **Coupé par défaut.**
- Même question, mêmes documents : la réponse revient aussitôt. `--no-cache` coupe cela ; `"neuf": true` refait la recherche.

**Version 4**
- Questions qui demandent de croiser plusieurs documents : si la première réponse est incomplète, une ou deux recherches s'enchaînent avec les noms trouvés (« qui appeler chez l'éditeur du logiciel de ce projet ? »).
- Graphe de connaissances **en option, coupé par défaut** : personnes, sociétés, projets, produits et lieux reliés d'un document à l'autre. Ajoutez `--liens` à une commande, ou `RAG_LIENS=1`. Nos mesures : presque aucun gain sur les réponses, et une préparation longue.
- Chaque passage garde le sujet de son document : une phrase d'un compte rendu reste rattachée à son projet.
- Une question simple reste traitée comme avant, sans attente de plus.
- Plus de limite à 200 documents.

**Déjà là** : second tri, découpage qui suit les titres et les tableaux, page et section citées, nombres vérifiés, refus clair quand les documents ne suffisent pas, comptes avec droits par dossier, outil de mesure, Linux.
**Aucun modèle d'IA n'est inclus** : voir « Modèles à récupérer ».

## Démarrage
Python 3.11 ou plus, 64 bits. Essayé sous Windows 10 et Ubuntu 24.04, Python 3.12.

Windows :
```
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
venv\Scripts\python rag.py verifier
venv\Scripts\python rag.py chercher --dossier exemple/docs "Quel est le prix 2025 de ART-2012 ?"
```
Linux et macOS :
```
python3 -m venv venv
venv/bin/python -m pip install -r requirements.txt
venv/bin/python rag.py verifier
```

## Discuter
```
python rag.py serveur --dossier D        puis ouvrez l'adresse affichée
python rag.py discuter --dossier D       la même chose dans le terminal
```
Il faut un modèle de discussion (voir « Modèles à récupérer »). **Changer de mode**, à tout moment et sans perdre la conversation :

| Mode | Ce qu'il fait | Dans la page | Au lancement du terminal | Pendant la conversation |
|---|---|---|---|---|
| Discussion + documents (par défaut) | discute, et cherche dans vos documents quand il le faut | menu Mode, en haut à droite | rien, ou `--mode auto` | `/auto` |
| Documents seulement (RAG) | cherche toujours, ne complète jamais avec ses connaissances | menu Mode | `--mode rag` | `/rag` |
| Discussion seulement | ne cherche jamais | menu Mode | `--mode discussion` | `/discussion` |

Pour une seule question sans conversation, en RAG : `python rag.py demander --dossier D "question"`. Par l'API : `"mode": "auto"`, `"documents"` ou `"discussion"`.

La réponse suit la langue de votre question. La page est en français ou en anglais, selon le navigateur ; le terminal est en français.

- Il suit la conversation : après « Qui dirige l'atelier ? », « et son numéro ? » suffit. On peut aussi demander « résume » ou « fais-en un mail ».
- Chaque réponse dit d'où elle vient. Celles tirées de vos documents gardent leurs sources et leurs contrôles. Si votre message a été complété pour la recherche, la question cherchée est montrée.
- Si vos documents ne répondent pas à une question de culture générale, le modèle peut compléter avec ses connaissances. C'est affiché à part, avec un avertissement. Pour un fait qui vous est propre, il est chargé de ne rien compléter.
- Hors de vos documents, le modèle peut se tromper : vérifiez.
- La conversation n'est écrite nulle part : elle disparaît quand la page est fermée. Les droits de chaque compte restent les mêmes.
- En automatique, choisir le chemin demande un court appel de plus au modèle à chaque message.

## Avec ou sans modèles
L'OCR, la recherche par le sens et le second tri sont facultatifs. `python rag.py verifier` dit ce qui est actif.

| | Sans OCR | Avec OCR |
|---|---|---|
| **Sans BGE-M3** | texte des documents, recherche par mots | + pages scannées, recherche par mots |
| **Avec BGE-M3** | recherche par le sens et par mots | tout |

Le second tri (bge-reranker-v2-m3) s'ajoute à BGE-M3 : les meilleurs passages arrivent en tête, au prix de 2 à 5 secondes par question.

Sans OCR, les pages scannées sont signalées, avec leur numéro. Rien n'est bloqué : les autres pages du même PDF sont lues.

Les **liens entre documents** demandent le modèle de discussion, une seule fois par passage : environ 2 à 3 secondes chacun avec un modèle à 40 jetons par seconde, soit une heure pour 1 500 passages. `preparer --liens` les prépare et reprend où il en était ; `serveur --liens` le fait seul quand personne ne pose de question. Sans eux, les recherches enchaînées marchent quand même.

Un modèle ajouté plus tard est pris en compte au lancement suivant. `--no-ocr`, `--no-vecteurs`, `--no-tri` et `--no-enchainement` coupent l'un ou l'autre, même installé. `--no-enchainement` coupe les recherches enchaînées : réponse plus rapide, mais moins complète quand il faut croiser plusieurs documents.

## Modèles à récupérer
| Quoi | Rôle | Où le mettre |
|---|---|---|
| `bge-m3-q8_0.gguf` (635 Mo), huggingface.co/ggml-org/bge-m3-Q8_0-GGUF | recherche par le sens, sur une carte NVIDIA avec 2 Go libres (trois fois plus rapide), sinon processeur | `modeles/`, ou `RAG_MODELE=chemin` |
| `bge-reranker-v2-m3-Q8_0.gguf` (636 Mo), huggingface.co/gpustack/bge-reranker-v2-m3-GGUF | second tri, sur une carte NVIDIA avec 2 Go libres, sinon processeur | `modeles/`, ou `RAG_TRI=chemin` ; `RAG_TRI_CARTE=processeur` pour ne jamais utiliser la carte |
| `llama-server` (llama.cpp), github.com/ggml-org/llama.cpp, version processeur suffisante, version CUDA pour un OCR plus rapide (essayé avec b13665) | fait tourner BGE-M3, le second tri et l'OCR | `llama.cpp/`, dans le PATH, ou `RAG_LLAMA=chemin` |
| `Unlimited-OCR-Q6_K.gguf` (2,6 Go) et `mmproj-Unlimited-OCR-F16.gguf` (0,8 Go), huggingface.co/sahilchachra/Unlimited-OCR-GGUF, conversion du modèle Unlimited-OCR de Baidu | lit les pages scannées | `modeles/`, ou `RAG_OCR_MODELE` et `RAG_OCR_MMPROJ` |
| Un modèle de discussion au choix, servi par une API compatible OpenAI sur la même machine | rédige la réponse (`demander`) | `RAG_LLM_URL` (défaut `http://127.0.0.1:8080/v1`) et `RAG_LLM_MODELE` |

Empreinte SHA-256 attendue de BGE-M3 : `aa473d51f451a22f0fcf39ba3330c14bed38a385712b1113440f69df4047a173`.
Pour le second tri : `a43c7c9b11a4c1517e5bf95151960e1621d1b72f7a493364b01e386cf1aaa1d3`.
Pour l'OCR : `a9994800e005190197a4cc5c0b54a88db5c6aba6f6dca48a27992ea2e1c0b3b3` (modèle) et `4f28c295e1fcf67a97488e356f2b4372da4702b77fdfad0fa138b5821325743c` (mmproj).
Phnx utilise Mistral 5 Nano, et avant lui Qwen4-35B, pour rédiger. `RAG_SOURCES=10,14,20` : nombre de passages donnés au modèle pour une question simple, complexe ou une liste (6, 8 et 12 par défaut ; 30 au plus). Nos essais n'ont pas montré de meilleures réponses au-delà des valeurs par défaut. `RAG_LIENS_CALME` : secondes sans question avant que le serveur lise un passage pour les liens (120). L'adresse du modèle doit être locale : le moteur refuse d'envoyer vos documents ailleurs.

## Commandes
| Commande | Effet |
|---|---|
| `verifier` | dit ce qui manque |
| `preparer --dossier D` | lit les documents et les pages scannées, calcule les vecteurs. À relancer après un ajout |
| `--liens`, avec `preparer`, `demander`, `evaluer` ou `serveur` | allume le graphe ; `preparer`  relie les noms d'un document à l'autre |
| `--paralleles N`, avec `serveur` | N demandes au modèle en même temps (1 par défaut, 8 au plus) ; ou `RAG_PARALLELE=N` |
| `--no-cache` | ne garde aucune réponse |
| `liens --dossier D "nom"` | tout ce qui est relié à un nom, avec le document qui l'écrit |
| `chercher --dossier D "question"` | affiche les passages trouvés, sans modèle de discussion |
| `demander --dossier D "question"` | réponse rédigée, avec ses sources |
| `discuter --dossier D [--mode auto\|documents\|discussion]` | conversation dans le terminal ; `/neuf` recommence, `/fin` quitte |
| `serveur --dossier D [--port 8765] [--sessions]` | page de discussion et API HTTP sur cette machine, préparation automatique quand le dossier change |
| `compte --dossier D ajouter NOM --acces "RH,Contrats" [--ecrire]` | compte limité à des sous-dossiers ; `liste`, `retirer NOM` |
| `evaluer --dossier D --questions q.json [--reponses]` | mesure la recherche sur vos questions ; `--reponses` ajoute le modèle de discussion |

Par défaut (`--no-sessions`), ni jeton ni connexion : ouvrez la page, ou appelez l'API directement.
```
curl http://127.0.0.1:8765/knowledge
curl -X POST -d "{\"question\": \"Quel est le loyer ?\"}" http://127.0.0.1:8765/knowledge/ask
curl -X POST -d "{\"message\": \"Bonjour\", \"mode\": \"auto\"}" http://127.0.0.1:8765/discussion
```
`/discussion` rend un `fil` : renvoyez-le tel quel avec le message suivant. Les clés d'application (`rag_…`) n'y donnent pas accès.

**Avec ou sans jeton**
- `--no-sessions` (par défaut) : toute personne ou tout programme de cette machine lit et modifie la base. Le serveur n'écoute que sur 127.0.0.1 et refuse les demandes venues d'un autre site ouvert dans le navigateur. Ne le placez pas derrière un accès public.
- `--sessions` : chaque demande porte `Authorization: Bearer <jeton>`. Le jeton est affiché au lancement, ou fixé par `RAG_JETON`.
- Si `RAG_JETON` est défini ou si des comptes existent, `--sessions` s'applique sans avoir à l'écrire : une protection déjà en place n'est jamais levée en silence. Un compte créé pendant que le serveur tourne ferme aussitôt l'accès libre.
- **Mise à jour depuis une version 6 ou plus ancienne :** elles demandaient toujours un jeton. Ajoutez `--sessions` pour garder ce comportement, surtout si le serveur est joint par un tunnel ou un relais.

## Plusieurs utilisateurs
```
python rag.py compte --dossier D ajouter marie --acces "RH,Contrats/2026"
```
- Le jeton s'affiche une seule fois. Seule son empreinte est gardée, dans `.rag/utilisateurs.json`.
- Marie ne trouve, ne lit et ne cite que ces dossiers et leurs sous-dossiers. Sans `--ecrire`, elle ne modifie rien.
- Un droit retiré l'est à la demande suivante, sans redémarrer. Ajouter un compte existant change ses droits et son jeton.
- Les vecteurs, les liens, les consignes et les clés d'API sont séparés par compte : un lien ne révèle jamais un document interdit. Un document vu par deux comptes est donc préparé deux fois.
- Le jeton du serveur (`RAG_JETON`) voit tout : ne le partagez pas. Toute personne qui a accès au disque voit aussi les fichiers.

## Formats
`.txt .md .csv .pdf .docx .xlsx .xlsm .pptx`. Aussi les archives, voir plus bas. Anciens `.doc` : il faut le service LibreOffice de Phnx, non inclus ; ils sont signalés comme non lus.
Les images seules (photo JPG ou PNG) ne sont pas lues : mettez-les d'abord en PDF.

## Archives
`.zip .tar .tar.gz .tgz .tar.bz2 .tar.xz .gz .bz2 .xz`, et `.zim` (Kiwix) après `pip install libzim`. Pas de `.rar` ni de `.7z`.

- Posez l'archive dans le dossier, sans l'ouvrir. Chaque document est lu en mémoire, un par un, dans un processus séparé et borné. Rien n'est écrit sur le disque.
- Une réponse cite le document intérieur : « archive.zip › dossier/contrat.pdf », avec sa page.
- Formats lus à l'intérieur : `.pdf .docx .xlsx .xlsm .pptx .csv .txt .md .html`. Une archive dans une archive n'est pas ouverte.
- Limites : 5 000 documents par archive (`CHAT_RAG_ARCHIVE_DOCS`), 50 Mo et 200 000 caractères par document, 30 minutes, 20 millions de caractères pour toute la base. Si une bibliothèque Kiwix dépasse, les documents pris sont répartis dans toute la bibliothèque. Ce qui manque est dit.
- Un PDF scanné dans une archive est signalé, pas lu : l'OCR écrit son texte à côté du PDF, ce qui est impossible ici. Sortez-le de l'archive.
- Une archive est relue à chaque commande : avec une grosse archive, préférez `serveur`, qui la garde en mémoire.

## Pages scannées
- `preparer` et `serveur` les lisent. `chercher` et `demander` n'attendent jamais l'OCR.
- Le texte lu est écrit à côté du PDF : « nom (OCR).txt », avec la confiance de chaque page. Il n'est pas relu ensuite, et vous pouvez le corriger. Si le PDF change, supprimez cette copie puis relancez `preparer`.
- Une page trop floue est annoncée illisible, jamais inventée. L'écriture manuscrite n'a pas été essayée.
- Carte graphique : `RAG_OCR_CARTE=auto` (défaut) prend une carte NVIDIA avec 5,6 Go libres, sinon le processeur. Autres valeurs : `processeur`, ou l'identifiant d'une carte.
- Service OCR de Phnx déjà installé : `CHAT_OCR_URL` et `CHAT_OCR_KEY_FILE`.
Limites : aucun nombre maximal de documents ; 50 Mo par fichier, 20 millions de caractères au total (environ 2 000 à 3 000 documents Word), pour protéger la mémoire. Ordre de grandeur : 8 minutes de lecture pour 700 documents Word, puis, pour les vecteurs, 1 à 2 passages par seconde sur processeur ou 4 sur une petite carte graphique.

## Contenu
| Dossier ou fichier | Contenu |
|---|---|
| `rag.py` | commande et serveur autonomes |
| `chat_service/ai_knowledge.py`, `rag_*.py`, `lo_convert.py`, `jsonstore.py`, `doc_lecture.py`, `pdf_engine.py`, `media_conversion.py`, `analysis_jail.py` | le moteur en service sur Phnx. Deux adaptations : `doc_lecture.py` accepte un « venv » Windows, `media_conversion.py` arrête les moteurs avec le programme hors de Windows |
| `chat_service/ocr_qualite.py` | contrôle de qualité de l'OCR, identique à celui du service OCR de Phnx |
| `chat_service/ocr_local.py` | OCR sans service à installer, écrit pour cette version |
| `chat_service/discussion.py`, `page/` | mode Discussion et sa page, écrits pour cette version |
| `chat_service/droits.py`, `chat_service/lecture_simple.py` | comptes et droits ; lecture sans Landlock |
| `chat_service/drive.py`, `chat_service/security.py`, `feature_usage.py` | remplacements écrits pour cette version : un dossier du disque au lieu du Cloud, pas de quota |
| `interface-phnx/` | la page /ia de Phnx, pour référence : elle a besoin du site |
| `essais/` | `python -X utf8 essais/test_autonome.py` et `essais/test_droits.py`, `essais/test_discussion.py` se lancent seuls (`--reel` sur le premier et le dernier : avec les modèles) ; les autres demandent Phnx complet |
| `exemple/` | 32 documents inventés et 90 questions pour `evaluer` ; `exemple/liens` : 34 documents et 60 questions à croiser |
| `documentation/` | dossiers de conception et mesures |

Le moteur crée un dossier caché `.rag` dans vos documents : vecteurs, liens, réglages, corbeille. Le supprimer remet tout à zéro, sans toucher aux documents.

## Limites de cette version
- Le serveur n'écoute que sur 127.0.0.1. Pour d'autres machines, placez devant lui un serveur web avec HTTPS.
- Linux : essayé sur processeur, avec BGE-M3 et le second tri. L'OCR et les cartes graphiques n'y ont pas été essayés.
- macOS : prévu, **jamais essayé**. La lecture des documents y est moins isolée : n'y mettez que des documents de confiance.
- Linux : il faut Landlock (noyau 6.2 ou plus) pour isoler la lecture. Sinon, `RAG_LECTURE_SIMPLE=1` l'accepte sans.
- Hors de Windows, la limite de mémoire des moteurs n'est pas appliquée.
- Liens : les noms sont relevés par un modèle de langage, qui peut en oublier ou se tromper de relation. Ils servent à trouver des passages, jamais de preuve.
