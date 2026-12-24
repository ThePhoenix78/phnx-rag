# Fonctionnement du moteur

## Vue d'ensemble
```
documents -> lecture (doc_lecture) -> passages de 160 mots -> BGE-M3 -> 1024 nombres par passage -> SQLite
question  -> BGE-M3 -> 4 passages les plus proches  --+
question  -> mots rares (numéro, nom) -> 2 au plus  --+-> modèle de discussion -> réponse + sources [1] [2]
```

## 1. Lecture : `doc_lecture.py`, `rag_extract.py`
- Dans un processus séparé, mémoire et temps bornés, rien d'exécuté (macros comprises).
- Lit aussi les notes, commentaires, champs, zones de texte et modifications suivies de Word.
- Ce qui n'a pas pu être lu est dit dans le texte, jamais caché.
- Page scannée : repérée page par page, puis lue par l'OCR s'il est installé (voir 1 bis), sinon signalée.

## 1 bis. Pages scannées : `rag_ocr.py`, `ocr_local.py`, `ocr_qualite.py`
1. `rag_ocr` tient la file : un PDF à la fois, seulement les pages sans texte.
2. La page devient une image. Page blanche ou trop floue : le modèle n'est pas appelé, car il inventerait un texte en se disant sûr de lui.
3. `llama-server` lit l'image avec Unlimited-OCR. Page couchée ou retournée : d'autres sens sont essayés, trois lectures au plus.
4. Verdict selon la netteté et la confiance : lu, à vérifier, ou illisible.
5. Le texte est écrit dans « nom (OCR).txt », lu ensuite comme un document ordinaire.

Le moteur démarre à la première page, sur 127.0.0.1 avec une clé tirée au hasard, et s'arrête à la fin ou après 5 minutes. Sous Windows, il s'arrête aussi si le programme est tué. Moteur en échec : le document est signalé, le reste continue.

## 2. Découpage : `ai_knowledge.cut`
160 mots par passage, un nouveau tous les 140 mots. Les 20 mots communs évitent de couper une phrase entre deux passages. 2 000 caractères au plus.

## 3. Vecteurs : `rag_vector.py`
- BGE-M3 transforme « titre + passage » en 1 024 nombres. Deux textes de sens proche donnent des nombres proches, même avec d'autres mots ou une autre langue.
- Vecteurs ramenés à la longueur 1 : la ressemblance est un simple produit (cosinus).
- Moteur : `llama-server` sur processeur (6 fils, priorité basse), port et clé tirés au hasard, lancé à la demande, arrêté après 5 minutes.
- Stockage : un fichier SQLite par utilisateur. Une ligne = identifiant du fichier, empreinte SHA-256 du passage, vecteur en demi-précision (2 048 octets). Aucun texte.
- Une empreinte connue n'est pas recalculée : ajouter un document ne calcule que ses passages.
- Pas de base vectorielle externe : pour quelques milliers de passages, comparer tout est exact et assez rapide.
- Un vecteur reste une donnée privée : avec le même modèle, un tiers pourrait deviner une partie du sens.

## 4. Recherche : `ai_knowledge.search`, `rag_vector.chercher`
1. Par le sens : les 4 meilleurs passages, ressemblance de 0,40 au moins (`MINI`).
2. Par mots : fréquence du mot dans le passage, rareté dans la base. Ajoute 2 passages au plus, seulement si un mot rare correspond.
3. Vecteurs incomplets : mode « partiel », 8 passages au plus. Moteur en panne ou absent : mots seulement, sans erreur.

## 5. Réponse : `ai_knowledge.answer`
- Le modèle reçoit la question, les consignes et les passages. Il doit citer ses sources et dire quand la réponse n'y est pas.
- Les passages sont présentés comme des données, jamais comme des ordres. Cela réduit le risque d'un document piégé, sans l'annuler.
- Réponse dans la langue de la question. Aucun passage trouvé : phrase fixe, sans appel au modèle.
- Adresse du modèle refusée si elle n'est pas locale.

## 6. Cache en arrière-plan
| Donnée | Où | Refaite quand |
|---|---|---|
| Vecteurs | disque (SQLite) | le passage change |
| Texte extrait | mémoire, 20 millions de caractères au plus | le fichier change, ou au redémarrage |
| Passages et mots comptés | mémoire, 8 millions de caractères au plus | un nom, une date ou une taille change |

- Un changement du dossier est signalé, puis traité après 3 secondes de calme (60 au plus).
- À chaque question, la liste des fichiers est revérifiée : une réponse ne vient pas d'un document retiré.
- Fichier illisible un instant : ses vecteurs sont gardés, nouvel essai une minute plus tard, cinq fois au plus.

## API HTTP
| Route | Rôle |
|---|---|
| `GET /knowledge` | documents, fichiers non lus, avancement de l'index |
| `PUT /knowledge` | remplace consignes et documents texte. **Un document absent de la liste envoyée est retiré** (mis dans `.rag/corbeille`) |
| `POST /knowledge/ask` `{"question"}` | `{"answer", "sources", "search"}` ; `search` : `sens+mots`, `partiel` ou `mots` |
| `GET, POST /knowledge/keys`, `DELETE /knowledge/keys/{id}` | clés `rag_…` pour une application, limitées aux questions ; affichées une seule fois |
| `POST /rag/ask` | même question, avec une clé `rag_…` |

## Brancher un autre stockage
Réécrire la classe de `chat_service/drive.py`. Méthodes utilisées : `list`, `get`, `blob_path`, `ensure_folder`, `auto_folder`, `accounts_with`, `add_file`, `replace_content`, `update`, `delete`, `tmp_dir`, plus `a_change(utilisateur)` à appeler après chaque changement. Pour plusieurs utilisateurs, le stockage doit vérifier lui-même à qui appartient chaque fichier.

## Mesures (Phnx, documents inventés)
| Bon passage trouvé, sur 40 questions | Mots | Sens | Les deux |
|---|---|---|---|
| Jeu 1 | 18 | 39 | 40 |
| Jeu 2, documents qui se ressemblent | 33 | 36 | 40 |

Environ 0,25 s par question pour le vecteur, 0,35 s par passage à préparer (processeur). Des documents réels peuvent donner de moins bons résultats.

## Limites connues
- Le modèle ne voit que quelques passages : bon pour une question précise, faible pour « résume tout ».
- Un texte sans espaces (japonais, chinois) est mal découpé.
- Le seuil 0,40 a été choisi sur le premier jeu d'essai.
