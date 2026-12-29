# Fonctionnement du moteur

## Vue d'ensemble
```
documents -> lecture -> passages (titres, tableaux, pages) -> BGE-M3 -> 1 024 nombres par passage -> SQLite
question  -> stratégie (simple, référence, liste, complexe) -> 1 à 4 recherches
             chacune : par le sens + par mots -> second tri -> meilleurs passages
          -> modèle de discussion -> réponse + sources -> contrôle des nombres et des citations
                 | réponse incomplète : une ou deux recherches de plus, avec les noms trouvés et les liens entre documents
en fond   : passages -> modèle de discussion -> liens vérifiés (« Nordex fournit Primavera ») -> SQLite
```

## Où est quoi
| Fichier de `chat_service/` | Rôle |
|---|---|
| `ai_knowledge.py` | porte d'entrée : le reste du programme n'importe que lui |
| `rag_base.py` | documents : lecture du dossier, découpage, enregistrement, textes en mémoire |
| `rag_plan.py` | découpage en passages, stratégie selon la question, contrôle des réponses |
| `rag_mots.py` | recherche par mots |
| `rag_vector.py` | recherche par le sens et second tri |
| `rag_graph.py` | liens entre les noms (option) |
| `rag_reponse.py` | de la question à la réponse ; `Parcours` suit une question, étape par étape |
| `rag_file.py` | file d'attente et réponses gardées |
| `rag_cles.py`, `rag_routes.py`, `rag_requete.py` | clés d'API, adresses web, contrôle des demandes |
| `rag_etat.py` | tout ce qui est partagé pendant que le programme tourne, au même endroit |
| `rag_archive.py` | archives lues sur place, dans un processus séparé |
| `rag_extract.py`, `rag_ocr.py`, `doc_lecture.py` | lecture des formats et pages scannées |
| `discussion.py` | mode Discussion : choix du chemin, conversation, complément |

Pour changer un comportement : la stratégie est dans `rag_plan.plan`, le choix des passages dans `rag_vector.chercher`, la consigne donnée au modèle dans `rag_reponse.answer`.
Aucune variable globale changeante dans ces modules, sauf `rag_etat` : un essai peut remplacer `etat().vecteurs`, ou tout recommencer avec `rag_etat.nouveau()`.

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
- Chaque passage garde le sujet du document, c'est-à-dire sa première ligne quand c'est un titre. « Les combles sont relevés au scanner SC-01 » se retrouve ainsi avec le nom du projet, écrit seulement en tête du compte rendu.
- Texte : 160 mots par passage, 20 mots répétés quand un même texte est coupé, 2 000 caractères au plus.
- Tableau : 90 mots par passage, et chaque morceau répète la ligne d'en-tête. Une valeur garde donc le nom de sa colonne.
- Rien n'est jeté : un texte trop long devient plusieurs passages. Japonais et chinois sont coupés au nombre de caractères.

## 3. Vecteurs : `rag_vector.py`
- BGE-M3 transforme « titre du document + sujet + section + passage » en 1 024 nombres. Deux textes de sens proche donnent des nombres proches, même avec d'autres mots ou une autre langue.
- Vecteurs ramenés à la longueur 1 : la ressemblance est un simple produit (cosinus).
- Moteur : `llama-server` sur une petite carte graphique si elle a 2 Go libres, sinon sur processeur (6 fils, priorité basse), port et clé tirés au hasard, lancé à la demande, arrêté après 5 minutes.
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

## 5. Recherche et second tri : `rag_reponse.search`, `rag_vector.chercher`
1. Par le sens : ressemblance de 0,40 au moins. Par mots : fréquence dans le passage, rareté dans la base.
2. Les meilleurs des deux listes (12 sur carte graphique, 8 sur processeur) passent au second tri, `bge-reranker-v2-m3`. Il lit la question et le passage ensemble, donc juge mieux qu'une distance.
3. Un passage loin derrière le meilleur est écarté : moins de bruit pour le modèle.
4. Secours : second tri absent, en panne ou trop lent (25 s), recherche sens + mots. BGE-M3 absent, mots seulement. Vecteurs incomplets, mode « partiel ». Jamais d'erreur.

## 5 bis. Réponse : `rag_reponse.answer`, `rag_plan.controler`
- Le modèle doit citer ses sources, signaler deux documents qui se contredisent, et lire un tableau par son en-tête.
- Documents insuffisants : il doit le dire (`enough: false`). Le refus vient du modèle : une note de tri ne suffit pas à le décider (mesuré).
- Contrôle sans modèle : numéros de source inexistants et nombres absents des passages sont rendus dans `check`. Un nombre calculé par le modèle (une différence, un total) y figure aussi : c'est « à vérifier », pas « faux ».
- Les passages sont présentés comme des données, jamais comme des ordres. Cela réduit le risque d'un document piégé, sans l'annuler.
- Réponse dans la langue de la question. Adresse du modèle refusée si elle n'est pas locale.

## 5 bis 2. Relecture et copies : `rag_controle`, `Parcours.relire`, `rag_plan.marquer_doublons`
- Une réponse qui hésite (« aucun passage ne précise », « cependant »…) est relue : le modèle refait la recherche dans les passages, puis donne un avis (`conforme`, `fausse`, `incomplete`, `doute_inutile`). Les réponses nettes ne sont pas relues : la relecture n'y donnait que de fausses alertes.
- Si l'avis n'est pas « conforme », la réponse est réécrite une fois. La première est gardée si la seconde est partielle, sans source, ou si le temps manque.
- `check.status` : `not_applicable`, `checked`, `reviewed`, `to_check`, `unavailable`, `disabled`. Aucun ne garantit une réponse exacte.
- Deux documents au texte strictement identique ne prennent qu'une place ; `also` donne les autres titres. Même titre dans deux dossiers : pas regroupés.
- « Compare A et B » : une recherche par élément nommé. « Lequel de nos contrats… » : aucun nom, donc 12 passages au lieu de 8.
- Une base modifiée pendant le calcul : la réponse est gardée si les documents cités n'ont pas changé, sinon erreur 409.

## 5 ter. Recherches enchaînées : `rag_reponse.Parcours`
Trois niveaux, du plus rapide au plus complet :
| Niveau | Quand | Ce qui se passe |
|---|---|---|
| Recherche simple | toujours en premier | sections 4 et 5, rien de plus |
| Liste | « où sert Robustra ? », « tous les fournisseurs » | s'ajoute un court extrait de chaque autre passage qui cite ce nom, 24 au plus, sans modèle ni second tri |
| Plusieurs étapes | le modèle dit qu'il manque une information | il propose une ou deux recherches avec les noms lus (« Géo-Sonde contact téléphone ») ; les passages trouvés et ceux du graphe s'ajoutent, 14 au plus ; il répond de nouveau. Deux tours au plus |

Les passages cités dans la première réponse sont gardés. Rien de nouveau trouvé : on s'arrête et le manque est dit.

## 5 quater. Graphe de connaissances (option) : `rag_graph.py`
- **Coupé par défaut** : `PHNX_RAG_GRAPH=1` l'allume. Les recherches enchaînées marchent sans lui ; `PHNX_RAG_CHAINE=0` les coupe. Nombre de passages : `CHAT_RAG_SOURCES=simple,complexe,liste`.
- **Extraction** : le modèle lit deux passages d'un même document à la fois et rend des liens [qui, type, relation, quoi, type]. Six types (personne, organisation, projet, produit, lieu, événement) et onze relations. Un nom qui n'est pas dans le passage, son titre ou son sujet est écarté : le modèle ne peut pas inventer un nom.
- **Preuve** : un lien est rangé avec l'empreinte de son passage. Passage modifié ou document retiré : ses liens partent. Le même lien écrit ailleurs reste.
- **Incrémental** : seuls les passages nouveaux sont lus. Réponse illisible trois fois : passage abandonné, le reste continue.
- **Noms** : « M. Jean Dupont », « DUPONT Jean », « J. Dupont » sont réunis si une seule personne correspond ; « Nordex SARL » et « Nordex » aussi. Dans le doute, ils restent séparés. La réunion se fait à la lecture, jamais dans le fichier. Les liens affichés gardent le nom tel qu'il est écrit.
- **Mentions** : un nom connu est aussi cherché, sans modèle, dans tous les passages (20 000 au plus).
- **Parcours** : trois liens au plus depuis les noms de la question ou de la recherche enchaînée. Un nom présent dans plus de 25 passages ne relie rien : ce serait l'entreprise elle-même.
- **Choix** : les passages atteints sont jugés par le second tri, avec le trajet qui y mène. Un passage ajouté vient avec ceux qui écrivent ce trajet.
- **Priorité** : l'extraction attend que le modèle soit au repos et s'interrompt dès qu'une question arrive.
- **Contradictions** : le graphe ne tranche pas. Les deux passages arrivent au modèle, qui doit donner les deux versions.
- Pas de base de graphe externe : SQLite suffit pour ces volumes. Résumés par groupes de documents : non faits.

## 6. Cache en arrière-plan
| Donnée | Où | Refaite quand |
|---|---|---|
| Vecteurs | disque (SQLite) | le passage change |
| Liens entre noms | disque (SQLite), avec les noms en clair | le passage change |
| Texte extrait | mémoire, 40 millions de caractères au plus | le fichier change, ou au redémarrage |
| Passages et mots comptés | mémoire, 25 millions de caractères au plus | un nom, une date ou une taille change |

- Un changement du dossier est signalé, puis traité après 3 secondes de calme (60 au plus).
- À chaque question, la liste des fichiers est revérifiée : une réponse ne vient pas d'un document retiré.
- Fichier illisible un instant : ses vecteurs sont gardés, nouvel essai une minute plus tard, cinq fois au plus.

## 6 bis. File d'attente et réponses gardées : `rag_file.py`
- Deux guichets, `RECHERCHE` et `MODELE`, de `CHAT_RAG_PARALLELE` places chacun (1 par défaut). Ordre : questions courtes et étapes qui attendent depuis 15 secondes, puis ordre d'arrivée.
- La place est rendue après chaque étape, même en cas d'erreur ou d'abandon.
- Cache en mémoire : la clé contient le compte, la question, et l'empreinte des documents, des consignes, du modèle et des réglages. `CHAT_RAG_CACHE=0` le coupe.
- Détail et mesures : `documentation/dossier-version-5.md`.

## 7. Comptes et droits : `droits.py`, `drive.py`
Le stockage vérifie les droits à chaque lecture, pas seulement l'API : recherche, vecteurs, liens et réponses ne peuvent partir que de fichiers visibles par ce compte. Liens et jonctions sont ignorés. Un compte recréé sous le même nom ne retrouve ni les clés ni les consignes de l'ancien.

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
| `GET /knowledge` | documents, fichiers non lus, avancement de l'index (`index`) et des liens (`graph`) |
| `PUT /knowledge` | remplace consignes et documents texte. **Un document absent de la liste envoyée est retiré** (mis dans `.rag/corbeille`) |
| `GET /knowledge/queue?suivi=NOM` | `etat` (`attente`, `recherche`, `redaction`, `inconnu`) et `avant`, nombre de questions avant la vôtre |
| `POST /knowledge/ask` `{"question", "suivi", "neuf"}` (les deux derniers facultatifs) | `answer`, `sources` (`title`, `passage`, `section`, `lieu`, `text`), `search` (`sens+mots`, `partiel` ou `mots`, suivi de `+tri`, puis de `+liens`), `strategy`, `queries`, `enough`, `check`, `links` (`de`, `relation`, `vers`, `source` : numéro du passage) |
| `GET /knowledge/links?name=...` | tout ce qui est relié à un nom |
| `GET, POST /knowledge/keys`, `DELETE /knowledge/keys/{id}` | clés `rag_…` pour une application, limitées aux questions ; affichées une seule fois |
| `POST /rag/ask` | même question, avec une clé `rag_…` |

## Brancher un autre stockage
Réécrire la classe de `chat_service/drive.py`. Méthodes utilisées : `list`, `get`, `blob_path`, `ensure_folder`, `auto_folder`, `accounts_with`, `add_file`, `replace_content`, `update`, `delete`, `tmp_dir`, plus `a_change(utilisateur)` à appeler après chaque changement. C'est lui qui doit vérifier à qui appartient chaque fichier.

## Mesures de la version 3 (celles de la version 4 : `documentation/dossier-version-4.md`)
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
- Une liste s'appuie sur les passages trouvés et sur 24 courts extraits au plus : elle peut rester incomplète sur une grande base.
- Le contrôle porte sur les nombres et les citations, pas sur le sens des phrases.
- Réglages (seuils, nombre de passages) choisis sur les deux jeux mesurés ci-dessus : vérifiez sur vos documents avec `evaluer`.
- Liens : relevés par un modèle, donc incomplets. Une question à trois documents n'aboutit pas toujours.
- Après une mise à jour depuis une version précédente, les vecteurs sont recalculés une fois ; la recherche par mots répond en attendant.

## Mode Discussion : `discussion.py`
```
message + conversation -> aiguillage (1 appel court) -> discussion : réponse du modèle, sans recherche
                                                     -> documents  : question complète -> moteur habituel -> rien ? complément annoncé à part
```
- L'aiguillage redit aussi la question en entier (« et son numéro ? » -> « Quel est le numéro de Paul Martin ? »), car la recherche ne voit pas la conversation. Décision incomprise : recherche, avec le message tel quel.
- Le moteur documentaire ne reçoit jamais la conversation : ses réponses ne s'appuient que sur les passages trouvés.
- Dans le fil, « [1] » est remplacé par le nom du document : le numéro ne vaudrait plus rien au message suivant.
- Le fil revient de l'appelant à chaque message : forme et tailles contrôlées, rôle « system » refusé, 40 messages gardés, environ 24 000 caractères relus.
- Consignes données au modèle : `AIGUILLAGE`, `CONVERSATION`, `COMPLEMENT`, en tête du fichier.
