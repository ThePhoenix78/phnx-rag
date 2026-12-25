# Fonctionnement du moteur

## Vue d'ensemble
```
documents -> lecture -> passages (titres, tableaux, pages) -> BGE-M3 -> 1 024 nombres par passage -> SQLite
question  -> stratégie (simple, référence, liste, complexe) -> 1 à 4 recherches
             chacune : par le sens + par mots -> second tri -> meilleurs passages
          -> modèle de discussion -> réponse + sources -> contrôle des nombres et des citations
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

## 2. Découpage : `rag_plan.decouper`
- Suit la structure : un passage ne mélange jamais deux sections. Il garde ses titres (« Achats > Délais ») et son lieu (page, feuille, diapositive).
- Texte : 160 mots par passage, 20 mots répétés quand un même texte est coupé, 2 000 caractères au plus.
- Tableau : 90 mots par passage, et chaque morceau répète la ligne d'en-tête. Une valeur garde donc le nom de sa colonne.
- Rien n'est jeté : un texte trop long devient plusieurs passages. Japonais et chinois sont coupés au nombre de caractères.

## 3. Vecteurs : `rag_vector.py`
- BGE-M3 transforme « titre du document + section + passage » en 1 024 nombres. Deux textes de sens proche donnent des nombres proches, même avec d'autres mots ou une autre langue.
- Vecteurs ramenés à la longueur 1 : la ressemblance est un simple produit (cosinus).
- Moteur : `llama-server` sur processeur (6 fils, priorité basse), port et clé tirés au hasard, lancé à la demande, arrêté après 5 minutes.
- Stockage : un fichier SQLite par utilisateur. Une ligne = identifiant du fichier, empreinte SHA-256 du passage, vecteur en demi-précision (2 048 octets). Aucun texte.
- Une empreinte connue n'est pas recalculée : ajouter un document ne calcule que ses passages.
- Pas de base vectorielle externe : pour quelques milliers de passages, comparer tout est exact et assez rapide.
- Un vecteur reste une donnée privée : avec le même modèle, un tiers pourrait deviner une partie du sens.

## 4. Stratégie : `rag_plan.plan`
Des règles simples, sans modèle, donc immédiates.
| Question | Recherches | Passages rendus |
|---|---|---|
| simple, ou avec une référence (numéro, nom de fichier) | 1 | 6 au plus |
| complexe : deux questions en une, comparaison, question longue | la question et 3 sous-questions au plus | 8 au plus |
| liste, résumé, « tous les... » | 1, plus large | 12 au plus |

Question complexe non découpable, ou aucun passage convaincant : le modèle de discussion propose 2 ou 3 autres formulations, une seule fois.

## 5. Recherche et second tri : `ai_knowledge.search`, `rag_vector.chercher`
1. Par le sens : ressemblance de 0,40 au moins. Par mots : fréquence dans le passage, rareté dans la base.
2. Les meilleurs des deux listes (12 sur carte graphique, 8 sur processeur) passent au second tri, `bge-reranker-v2-m3`. Il lit la question et le passage ensemble, donc juge mieux qu'une distance.
3. Un passage loin derrière le meilleur est écarté : moins de bruit pour le modèle.
4. Secours : second tri absent, en panne ou trop lent (25 s), recherche sens + mots. BGE-M3 absent, mots seulement. Vecteurs incomplets, mode « partiel ». Jamais d'erreur.

## 5 bis. Réponse : `ai_knowledge.answer`, `rag_plan.controler`
- Le modèle doit citer ses sources, signaler deux documents qui se contredisent, et lire un tableau par son en-tête.
- Documents insuffisants : il doit le dire (`enough: false`). Le refus vient du modèle : une note de tri ne suffit pas à le décider (mesuré).
- Contrôle sans modèle : numéros de source inexistants et nombres absents des passages sont rendus dans `check`. Un nombre calculé par le modèle (une différence, un total) y figure aussi : c'est « à vérifier », pas « faux ».
- Les passages sont présentés comme des données, jamais comme des ordres. Cela réduit le risque d'un document piégé, sans l'annuler.
- Réponse dans la langue de la question. Adresse du modèle refusée si elle n'est pas locale.

## 6. Cache en arrière-plan
| Donnée | Où | Refaite quand |
|---|---|---|
| Vecteurs | disque (SQLite) | le passage change |
| Texte extrait | mémoire, 20 millions de caractères au plus | le fichier change, ou au redémarrage |
| Passages et mots comptés | mémoire, 8 millions de caractères au plus | un nom, une date ou une taille change |

- Un changement du dossier est signalé, puis traité après 3 secondes de calme (60 au plus).
- À chaque question, la liste des fichiers est revérifiée : une réponse ne vient pas d'un document retiré.
- Fichier illisible un instant : ses vecteurs sont gardés, nouvel essai une minute plus tard, cinq fois au plus.

## 7. Comptes et droits : `droits.py`, `drive.py`
Le stockage vérifie les droits à chaque lecture, pas seulement l'API : recherche, vecteurs et réponses ne peuvent partir que de fichiers visibles par ce compte. Liens et jonctions sont ignorés. Un compte recréé sous le même nom ne retrouve ni les clés ni les consignes de l'ancien.

## 8. Journal : `.rag/rag_journal.jsonl`
Une ligne par question : date, empreinte du compte, stratégie, nombre de sources, durées, meilleure note, preuves suffisantes ou non. Jamais la question, la réponse ni un nom. 2 fichiers de 1 Mo au plus.

## 9. Mesurer sur vos documents : `rag.py evaluer`
```
[{"q": "Quel est le préavis ?", "preuves": [["bail.pdf", "trois mois"]]}, {"q": "Question sans réponse", "preuves": []}]
```
Une preuve est un extrait exact qui doit se trouver dans un passage rendu (`&&` sépare plusieurs morceaux du même passage). Essai fourni :
```
python rag.py evaluer --dossier exemple/docs --questions exemple/questions.json
```

## API HTTP
| Route | Rôle |
|---|---|
| `GET /knowledge` | documents, fichiers non lus, avancement de l'index |
| `PUT /knowledge` | remplace consignes et documents texte. **Un document absent de la liste envoyée est retiré** (mis dans `.rag/corbeille`) |
| `POST /knowledge/ask` `{"question"}` | `answer`, `sources` (`title`, `passage`, `section`, `lieu`, `text`), `search` (`sens+mots`, `partiel` ou `mots`, suivi de `+tri`), `strategy`, `queries`, `enough`, `check` |
| `GET, POST /knowledge/keys`, `DELETE /knowledge/keys/{id}` | clés `rag_…` pour une application, limitées aux questions ; affichées une seule fois |
| `POST /rag/ask` | même question, avec une clé `rag_…` |

## Brancher un autre stockage
Réécrire la classe de `chat_service/drive.py`. Méthodes utilisées : `list`, `get`, `blob_path`, `ensure_folder`, `auto_folder`, `accounts_with`, `add_file`, `replace_content`, `update`, `delete`, `tmp_dir`, plus `a_change(utilisateur)` à appeler après chaque changement. C'est lui qui doit vérifier à qui appartient chaque fichier.

## Mesures (Phnx, 25/12/2026)
180 questions, dont 18 sans réponse dans les documents. Réponses rédigées par Qwen4-35B, jugées à l'aveugle par une autre IA.
| | Version 2 | Version 3 |
|---|---|---|
| 32 documents de bureau inventés (`exemple/`) : preuves trouvées | 92 % | 100 % |
| idem : bon passage en tête (MRR) | 0,72 | 0,95 |
| idem : réponses justes sur 90 | 80 | 90 |
| 27 vrais documents techniques : preuves trouvées | 73 % | 85 % |
| idem : bon passage en tête (MRR) | 0,53 | 0,72 |
| idem : réponses justes sur 90 | 77 | 81 |
| idem : réponses fausses sur 90 | 4 | 2 |
| Temps médian par question, réponse comprise | 7 et 12 s | 9 et 18 s |

Second tri de 12 passages : environ 4 s sur une carte T1000. Les réglages ont été choisis sur ces mêmes documents : attendez un peu moins sur les vôtres.

## Limites connues
- Le modèle ne voit que 12 passages au plus : une liste ou un résumé porte sur les passages trouvés, pas sur tous les documents.
- Le contrôle porte sur les nombres et les citations, pas sur le sens des phrases.
- Réglages (seuils, nombre de passages) choisis sur les deux jeux mesurés ci-dessus : vérifiez sur vos documents avec `evaluer`.
- Après une mise à jour depuis la version 2, les vecteurs sont recalculés une fois ; la recherche par mots répond en attendant.
