# Moteur RAG de Phnx
Version 6 du 26/12/2026. Il répond à des questions à partir de vos documents, en local : recherche par le sens et par mots, second tri des passages, liens entre documents, réponse avec ses sources.

**Nouveau dans la version 6** : même comportement, code réorganisé pour être repris facilement. Le plan des fichiers est au début de `DOCUMENTATION.md`.

**Version 5**
- File d'attente : plusieurs personnes peuvent poser leurs questions ; chacune passe à son tour et voit sa place.
- Une question simple passe devant les étapes d'une longue question.
- `--paralleles 2` : deux demandes en même temps, si votre modèle de discussion sait le faire (`llama-server -np 2`). **Coupé par défaut.**
- Même question, mêmes documents : la réponse revient aussitôt. `--sans-cache` coupe cela ; `"neuf": true` refait la recherche.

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

## Avec ou sans modèles
L'OCR, la recherche par le sens et le second tri sont facultatifs. `python rag.py verifier` dit ce qui est actif.

| | Sans OCR | Avec OCR |
|---|---|---|
| **Sans BGE-M3** | texte des documents, recherche par mots | + pages scannées, recherche par mots |
| **Avec BGE-M3** | recherche par le sens et par mots | tout |

Le second tri (bge-reranker-v2-m3) s'ajoute à BGE-M3 : les meilleurs passages arrivent en tête, au prix de 2 à 5 secondes par question.

Sans OCR, les pages scannées sont signalées, avec leur numéro. Rien n'est bloqué : les autres pages du même PDF sont lues.

Les **liens entre documents** demandent le modèle de discussion, une seule fois par passage : environ 2 à 3 secondes chacun avec un modèle à 40 jetons par seconde, soit une heure pour 1 500 passages. `preparer --liens` les prépare et reprend où il en était ; `serveur --liens` le fait seul quand personne ne pose de question. Sans eux, les recherches enchaînées marchent quand même.

Un modèle ajouté plus tard est pris en compte au lancement suivant. `--sans-ocr`, `--sans-vecteurs`, `--sans-tri` et `--sans-enchainement` coupent l'un ou l'autre, même installé. `--sans-enchainement` coupe les recherches enchaînées : réponse plus rapide, mais moins complète quand il faut croiser plusieurs documents.

## Modèles à récupérer
| Quoi | Rôle | Où le mettre |
|---|---|---|
| `bge-m3-q8_0.gguf` (635 Mo, licence MIT), huggingface.co/ggml-org/bge-m3-Q8_0-GGUF | recherche par le sens, sur une carte NVIDIA avec 2 Go libres (trois fois plus rapide), sinon processeur | `modeles/`, ou `RAG_MODELE=chemin` |
| `bge-reranker-v2-m3-Q8_0.gguf` (636 Mo, licence Apache 2.0), huggingface.co/gpustack/bge-reranker-v2-m3-GGUF | second tri, sur une carte NVIDIA avec 2 Go libres, sinon processeur | `modeles/`, ou `RAG_TRI=chemin` ; `RAG_TRI_CARTE=processeur` pour ne jamais utiliser la carte |
| `llama-server` (llama.cpp, licence MIT), github.com/ggml-org/llama.cpp, version processeur suffisante, version CUDA pour un OCR plus rapide (essayé avec b13665) | fait tourner BGE-M3, le second tri et l'OCR | `llama.cpp/`, dans le PATH, ou `RAG_LLAMA=chemin` |
| `Unlimited-OCR-Q6_K.gguf` (2,6 Go) et `mmproj-Unlimited-OCR-F16.gguf` (0,8 Go), huggingface.co/sahilchachra/Unlimited-OCR-GGUF, conversion du modèle Unlimited-OCR de Baidu (licence MIT) | lit les pages scannées | `modeles/`, ou `RAG_OCR_MODELE` et `RAG_OCR_MMPROJ` |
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
| `--sans-cache` | ne garde aucune réponse |
| `liens --dossier D "nom"` | tout ce qui est relié à un nom, avec le document qui l'écrit |
| `chercher --dossier D "question"` | affiche les passages trouvés, sans modèle de discussion |
| `demander --dossier D "question"` | réponse rédigée, avec ses sources |
| `serveur --dossier D [--port 8765]` | API HTTP sur cette machine, préparation automatique quand le dossier change |
| `compte --dossier D ajouter NOM --acces "RH,Contrats" [--ecrire]` | compte limité à des sous-dossiers ; `liste`, `retirer NOM` |
| `evaluer --dossier D --questions q.json [--reponses]` | mesure la recherche sur vos questions ; `--reponses` ajoute le modèle de discussion |

L'API demande `Authorization: Bearer <jeton>`. Le jeton est affiché au lancement, ou fixé par `RAG_JETON`.
```
curl -H "Authorization: Bearer JETON" http://127.0.0.1:8765/knowledge
curl -X POST -H "Authorization: Bearer JETON" -d "{\"question\": \"Quel est le loyer ?\"}" http://127.0.0.1:8765/knowledge/ask
```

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
`.txt .md .csv .pdf .docx .xlsx .xlsm .pptx`. Anciens `.doc` : il faut le service LibreOffice de Phnx, non inclus ; ils sont signalés comme non lus.
Les images seules (photo JPG ou PNG) ne sont pas lues : mettez-les d'abord en PDF.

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
| `chat_service/droits.py`, `chat_service/lecture_simple.py` | comptes et droits ; lecture sans Landlock |
| `chat_service/drive.py`, `chat_service/security.py`, `feature_usage.py` | remplacements écrits pour cette version : un dossier du disque au lieu du Cloud, pas de quota |
| `interface-phnx/` | la page /ia de Phnx, pour référence : elle a besoin du site |
| `essais/` | `python -X utf8 essais/test_autonome.py` et `essais/test_droits.py` se lancent seuls (`test_autonome.py --reel` : avec les modèles) ; les autres demandent Phnx complet |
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
- Le code de Phnx n'a pas de licence déclarée : décidez-en avant de le redistribuer. Les bibliothèques gardent la leur.
