# E02 · Lecture multi-format
agent-01 · 24/12/2026. **Préparée, non inscrite** : attend E01, qui attend B06. Copie seulement ; aucun fichier de membre, aucun modèle, aucun GPU.

## Inventaire : trois lecteurs différents
| Lecteur | Sert à | Bibliothèques |
|---|---|---|
| `opencode/service/doc_reader.py` | lecture par l'assistant, documents longs | python-docx, openpyxl, python-pptx, pdfium, pdfplumber |
| `opencode/service/document_query.py` | recherche et comparaison | les mêmes, code à part |
| `chat_service/rag_extract.py` | base documentaire | les mêmes, code à part |

Anciens formats (.doc .xls .ppt .odt .rtf…) : convertis par LibreOffice, service local déjà séparé, inchangé.

## Constaté EN SERVICE, sur fichiers témoins (`preuves/constat_*.txt`)
| Fichier | Lu par l'assistant | Jamais signalé |
|---|---|---|
| Word | **5 sur 14** | ajouts du suivi de modifications, champs de formulaire, zones de texte, notes, commentaires, en-têtes, tableaux imbriqués |
| Excel | 6 sur 10 | commentaires ; date, pourcentage et monnaie bruts |
| PowerPoint | 5 sur 7 | textes dans un groupe |
| PDF | 2 sur 3 | champs remplis |
| Texte UTF-16 (Bloc-notes) | 0 | dit « binaire » |

Base documentaire, en plus : textes Windows (cp1252) ignorés, CSV à point-virgule mal lu. Fichier vide, abîmé ou protégé : message technique incompréhensible (« Package not found at /tmp/… »).

## Ce qui change
- Un seul lecteur, `doc_lecture.py`, pour les trois usages. Chaque morceau garde son emplacement : page, paragraphe, ligne, feuille et cellule, diapositive et bloc, note.
- Tout ce qui n'est pas lu est **dit en tête du texte** : page scannée, image, graphique, formule sans résultat, feuille masquée, passage coupé.
- Défaut dit précisément : vide, abîmé, protégé par mot de passe, binaire, mauvaise extension, archive piégée. Aucun chemin interne montré.
- Unités gardées : 07/03/2026, 8.5 %, 1234.5 XPF. Retraits suivis exclus, ajouts inclus et signalés.

## Isolement
- Assistant (Linux) : processus à part, Landlock et seccomp. Un lecteur piégé ne lit aucun autre fichier, n'écrit rien, ne lance rien, ne joint pas le réseau (`test_isole`). Bac indisponible = refus, jamais de repli.
- Base documentaire (Windows) : processus à part, mémoire bornée, sans les variables d'environnement du chat. **Il garde les droits du compte** : moins fort que sous Linux.
- Bornes : 50 Mo, 3 Gio, 150 s (60 s pour la base). 0,25 s par document ; 200 petits fichiers en 1,4 s ; 160 000 cases en 3,2 s.

## Preuve demandée
Comparaison aux témoins : `corpus.py`, contenu connu, présence ET emplacement. **73 contrôles sur 73** sous Linux et Windows (`preuves/essai_*.txt`). Vide, chiffré, défectueux : 21 cas, aucun contenu inventé.
- Branchement : 12 essais (Linux), 5 (vrai chat). Témoins rouges : 27, contrôle vert.
- Suites existantes : 15 de l'assistant, résultats identiques avant et après (un échec ancien, le même). Chat 29/29.
- `test_document_query.py` : 5 attentes changées (portée plus large, messages plus clairs, colonnes au-delà de 128 lues).
- S'empile sur `agent-rag-vecteurs` et F01 (`--sur`) : vérifié.

## Limites
- Le texte des images, scans et graphiques n'est pas lu : E03.
- Monnaie et pourcentages : point décimal, format approché. Formats exotiques rendus bruts.
- Zones de texte et notes : placées à la fin, avec leur emplacement.
- La base documentaire n'affiche pas encore la RAISON d'un fichier non lu : E05.
- Pas essayé avec le vrai modèle : le texte rendu garde la présentation actuelle, un peu plus long.

## Mise en ligne (accord requis)
`construire.py DOSSIER` ; `doc_lecture.py` identique dans F:/video et F:/opencode/service. Relances : ai, chat. Retour arrière : sauvegardes, supprimer `doc_lecture.py`.
Rejouer : `essai.sh`, `suites.sh` (15 min), `chat.sh`, `temoins.sh`.

## Note du 24/12/2026
Reconstruite et rejouée sur les fichiers EN SERVICE (F01, D02, recherche par le sens posés à 14 h 55) : 73 témoins de lecture, suites de l'assistant identiques à celles du service, chat 34/34 avec la recherche par le sens en place.

## Révision 2, après le refus de revue-sonnet56-e02e03 (24/12/2026)
Erreur de la note précédente : « suites identiques » était écrit alors que ma relance avait été coupée avant la fin. Refaite en entier (`preuves/suites_*.txt`).
| Défaut (tous fondés) | Correction |
|---|---|
| PDF de plus de 2000 pages : plus aucun texte | jusqu'à 5000 pages ; au-delà, le début reste lu et la coupure est dite |
| Une forme PowerPoint sans géométrie refusait toute la présentation | reconnue par son type XML ; les formes récentes (`AlternateContent`) sont lues aussi |
| `.md` avec `%PDF-`, CSV commençant par `MZ`, texte commençant par `GIF89a` refusés | un nom de texte ET un contenu de texte suffisent ; un vrai binaire renommé reste refusé |
| « 1234567 k » au lieu de 1235 k | échelle appliquée, valeur exacte donnée à côté |
| Avis perdus dans la base documentaire | placés en tête du texte indexé (pas pour les PDF : leurs pages manquantes sont suivies à part, E03) |
| Cases seulement colorées comptées | ignorées |
| Équations, symboles, annotations, fichiers joints, feuilles graphiques, contenu importé | lus, ou dits non lus |
| Guillemet jamais fermé dans un CSV | lu ligne par ligne, et dit |
| Un octet abîmé rendait tous les accents illisibles | l'UTF-8 est gardé, le caractère perdu est dit |

Essais : `test_revue2.py` (`PHNX_LECTURE=<copie>/video`). Ne pas livrer E02 sans E03 : une page faite de tracés y serait dite « vide ».
Reste : CSV à une colonne contenant des virgules découpé ; UTF-16 japonais sans marque refusé (dit).
