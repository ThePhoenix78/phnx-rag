# Moteur RAG de Phnx
Version 2 du 24/12/2026 : lecture des pages scannées (OCR) incluse. Il répond à des questions à partir de vos documents, en local, avec deux recherches : par le sens et par mots.
**Aucun modèle d'IA n'est inclus** : voir « Modèles à récupérer ».

## Démarrage
Python 3.11 ou plus, 64 bits (essayé sous Windows, Python 3.12).
```
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
venv\Scripts\python rag.py verifier
venv\Scripts\python rag.py chercher --dossier C:\MesDocuments "Comment rompre le bail ?"
```

## Avec ou sans modèles
L'OCR et la recherche par le sens sont facultatifs et indépendants. `python rag.py verifier` dit ce qui est actif.

| | Sans OCR | Avec OCR |
|---|---|---|
| **Sans BGE-M3** | texte des documents, recherche par mots | + pages scannées, recherche par mots |
| **Avec BGE-M3** | recherche par le sens et par mots | tout |

Sans OCR, les pages scannées sont signalées, avec leur numéro. Rien n'est bloqué : les autres pages du même PDF sont lues.
Un modèle ajouté plus tard est pris en compte au lancement suivant. `--sans-ocr` et `--sans-vecteurs` coupent l'un ou l'autre, même installé.

## Modèles à récupérer
| Quoi | Rôle | Où le mettre |
|---|---|---|
| `bge-m3-q8_0.gguf` (635 Mo, licence MIT), huggingface.co/ggml-org/bge-m3-Q8_0-GGUF | recherche par le sens, sur processeur | `modeles/`, ou `RAG_MODELE=chemin` |
| `llama-server` (llama.cpp, licence MIT), github.com/ggml-org/llama.cpp, version processeur suffisante, version CUDA pour un OCR plus rapide (essayé avec b13665) | fait tourner BGE-M3 et l'OCR | `llama.cpp/`, dans le PATH, ou `RAG_LLAMA=chemin` |
| `Unlimited-OCR-Q6_K.gguf` (2,6 Go) et `mmproj-Unlimited-OCR-F16.gguf` (0,8 Go), huggingface.co/sahilchachra/Unlimited-OCR-GGUF, conversion du modèle Unlimited-OCR de Baidu (licence MIT) | lit les pages scannées | `modeles/`, ou `RAG_OCR_MODELE` et `RAG_OCR_MMPROJ` |
| Un modèle de discussion au choix, servi par une API compatible OpenAI sur la même machine | rédige la réponse (`demander`) | `RAG_LLM_URL` (défaut `http://127.0.0.1:8080/v1`) et `RAG_LLM_MODELE` |

Empreinte SHA-256 attendue de BGE-M3 : `aa473d51f451a22f0fcf39ba3330c14bed38a385712b1113440f69df4047a173`.
Pour l'OCR : `a9994800e005190197a4cc5c0b54a88db5c6aba6f6dca48a27992ea2e1c0b3b3` (modèle) et `4f28c295e1fcf67a97488e356f2b4372da4702b77fdfad0fa138b5821325743c` (mmproj).
Phnx utilise Qwen4-35B pour rédiger. L'adresse du modèle doit être locale : le moteur refuse d'envoyer vos documents ailleurs.

## Commandes
| Commande | Effet |
|---|---|
| `verifier` | dit ce qui manque |
| `preparer --dossier D` | lit les documents et les pages scannées, calcule les vecteurs. À relancer après un ajout |
| `chercher --dossier D "question"` | affiche les passages trouvés, sans modèle de discussion |
| `demander --dossier D "question"` | réponse rédigée, avec ses sources |
| `serveur --dossier D [--port 8765]` | API HTTP sur cette machine, préparation automatique quand le dossier change |

L'API demande `Authorization: Bearer <jeton>`. Le jeton est affiché au lancement, ou fixé par `RAG_JETON`.
```
curl -H "Authorization: Bearer JETON" http://127.0.0.1:8765/knowledge
curl -X POST -H "Authorization: Bearer JETON" -d "{\"question\": \"Quel est le loyer ?\"}" http://127.0.0.1:8765/knowledge/ask
```

## Formats
`.txt .md .csv .pdf .docx .xlsx .xlsm .pptx`. Anciens `.doc` : il faut le service LibreOffice de Phnx, non inclus ; ils sont signalés comme non lus.
Les images seules (photo JPG ou PNG) ne sont pas lues : mettez-les d'abord en PDF.

## Pages scannées
- `preparer` et `serveur` les lisent. `chercher` et `demander` n'attendent jamais l'OCR.
- Le texte lu est écrit à côté du PDF : « nom (OCR).txt », avec la confiance de chaque page. Il n'est pas relu ensuite, et vous pouvez le corriger. Si le PDF change, supprimez cette copie puis relancez `preparer`.
- Une page trop floue est annoncée illisible, jamais inventée. L'écriture manuscrite n'a pas été essayée.
- Carte graphique : `RAG_OCR_CARTE=auto` (défaut) prend une carte NVIDIA avec 5,6 Go libres, sinon le processeur. Autres valeurs : `processeur`, ou l'identifiant d'une carte.
- Service OCR de Phnx déjà installé : `CHAT_OCR_URL` et `CHAT_OCR_KEY_FILE`.
Limites : 200 documents, 50 Mo par fichier, 1,5 million de caractères au total.

## Contenu
| Dossier ou fichier | Contenu |
|---|---|
| `rag.py` | commande et serveur autonomes |
| `chat_service/ai_knowledge.py`, `rag_vector.py`, `rag_extract.py`, `rag_ocr.py`, `lo_convert.py`, `jsonstore.py`, `doc_lecture.py`, `pdf_engine.py`, `media_conversion.py`, `analysis_jail.py` | le moteur en service sur Phnx. Une seule ligne change : `doc_lecture.py` accepte un « venv » Windows |
| `chat_service/ocr_qualite.py` | contrôle de qualité de l'OCR, identique à celui du service OCR de Phnx |
| `chat_service/ocr_local.py` | OCR sans service à installer, écrit pour cette version |
| `chat_service/drive.py`, `chat_service/security.py`, `feature_usage.py` | remplacements écrits pour cette version : un dossier du disque au lieu du Cloud, pas de quota |
| `interface-phnx/` | la page /ia de Phnx, pour référence : elle a besoin du site |
| `essais/` | `python -X utf8 essais/test_autonome.py` se lance seul (`--reel` : avec BGE-M3) ; les autres demandent Phnx complet |
| `documentation/` | dossiers de conception et mesures |

Le moteur crée un dossier caché `.rag` dans vos documents : vecteurs, réglages, corbeille. Le supprimer remet tout à zéro, sans toucher aux documents.

## Limites de cette version
- Un seul utilisateur. Le serveur n'écoute que sur 127.0.0.1 : ne l'ouvrez pas tel quel sur Internet.
- Hors de Windows, la limite de mémoire du moteur de vecteurs n'est pas appliquée. Linux et macOS n'ont pas été essayés.
- Le code de Phnx n'a pas de licence déclarée : décidez-en avant de le redistribuer. Les bibliothèques gardent la leur.
