# E03 · OCR et pages manquantes
agent-01 · 24/12/2026. **Préparée, non inscrite** : attend E02 (donc E01, B06). Copie seulement, posée sur E02. Documents inventés. Seuils réglés avec le vrai moteur le 24/12/2026 (accord du propriétaire).

## Constaté en service (`essais/constat.py`, moteur factice)
1. Une page qui échoue fait échouer **tout le document** : les autres pages, déjà lues, sont perdues.
2. Une page sans texte reconnu disparaît du résultat sans un mot. Un charabia est rendu comme un vrai texte.
3. PDF mélangé : ses pages scannées ne sont jamais lues, ni par l'assistant, ni par la base documentaire. (E02 les signale.)
4. Un scan portant un tampon ou un numéro numérique (15 caractères) passe pour une page déjà lue ; une page dont le texte est dessiné passe pour vide.

## Campagne avec le vrai moteur (T1000, 34 pages inventées, `preuves/campagne_gpu_1..3.txt`)
Elle a montré trois erreurs de ma première version, invisibles avec un moteur factice :
1. `top_logprobs: 0` : le moteur ne rendait AUCUNE confiance. Corrigé (1).
2. Mes seuils (75 et 50) annonçaient « lue, 83 % » une page totalement illisible. Réglés à 95 et 92.
3. **La confiance du modèle ne suffit pas** : sur des pages floues, il invente du chinois ou de l'anglais avec 93 à 100 % de confiance. La **netteté de l'image**, mesurée sans lui, décide maintenant en premier : trop floue, la page n'est pas envoyée ; peu nette, elle n'est jamais « lue » mais « à vérifier ».

Dernier passage, 12 pages neuves : les pages annoncées « lue » ont 100 % de mots justes ; les deux « à vérifier » 91 et 71 % ; illisibles : 68 % ou texte inventé auparavant. Temps : 15 à 17 s par page ; jusqu'à 2 min pour une page à l'envers (le modèle tourne en boucle dans le mauvais sens).
Pendant la mise au point, sept lectures ont été coupées net par le minuteur d'inactivité du service copié dans mon essai : sept essais à refaire, et une alerte de pilote « nvlddmkm 153 » pour plusieurs d'entre eux. Vérifié ensuite : la T1000 et l'assistant répondent normalement.

## Ce qui change
- **Repérage**, page par page : scan, scan avec tampon, texte dessiné, police illisible. Une page vraiment blanche, même scannée, n'est ni signalée ni envoyée.
- **Demande** : rien n'est lu sans demande dans un PDF mélangé. L'assistant voit « pages 2 à 4 NON LUES » et les demande avec `ocr="2-4"`. Un PDF entièrement scanné est lu d'office, comme aujourd'hui, 8 pages par appel ; la suite est annoncée.
- **Par page** : numéro, confiance, sens de lecture, coupure, erreur. Verdicts : lue, à vérifier, illisible, rien reconnu, vide, échec.
- **Page illisible** : signalée partout (lecture, recherche, base) ; son faux texte n'est jamais donné au modèle.
- **Sens** : page couchée reconnue par calcul, puis lue dans les deux sens ; à l'envers, essayée si la première lecture est mauvaise. 3 lectures au plus.
- Une page lue est gardée 90 jours dans l'espace du membre, jamais relue si le document n'a pas changé. Un échec se retente.
- Travail trop long : les pages déjà lues sont rendues, le reste est arrêté.

## Rien ne sort de la machine
Adresse fixe `127.0.0.1:40711`, sans mandataire ni redirection, non réglable (`test_rien_ne_sort_de_la_machine`). La clé du service reste côté Windows.

## Preuve demandée
| Attendu | Essai |
|---|---|
| Document mixte | `scans.mixte` : 10 pages (texte, scan net, couché, illisible, vide, scan blanc, tampon, dessin, photo, texte court) ; `test_document_mixte`, `test_pdf_mixte_complet` |
| Page illisible toujours signalée | les mêmes, plus recherche et base documentaire |
| Aucun OCR distant implicite | `test_rien_ne_sort…`, `test_rien_lu_sans_demande`, `test_demande_au_service` |
| Essais GPU à part | `campagne_gpu.py`, trois passages, refuse sans `--oui` |

Service et qualité 31, assistant 16, base documentaire 3 ; témoins rouges 32, contrôle vert. Rejoués : E02 12 et 5, suites voisines de l'assistant 113, `test_ai_knowledge` 8. Le vrai pont et le vrai service sont essayés ensemble, moteur factice.
Attentes changées dans deux essais existants : leur « scan » était une page toute blanche.

## Limites
- Les pages d'essai sont du texte français imprimé, flouté par calcul : ni vraies photos, ni manuscrit, ni tampons sur du texte. « Lue » reste une forte présomption, pas une certitude.
- « À vérifier » : jusqu'à un mot sur trois peut être faux. Le texte est donné avec cet avertissement.
- La reconnaissance des pages couchées est essayée sur du texte imprimé simulé, pas sur de vraies photos ni du manuscrit.
- Base documentaire : la copie « (OCR).txt » n'est pas refaite si le PDF change (déjà le cas) ; PDF de plus de 500 pages non lu par OCR (limite du service).
- Images dans un Word ou un PowerPoint : signalées, pas lues.
- Écran du Cloud (« Extraire le texte ») : les pages perdues sont écrites dans le fichier texte ; rien de nouveau à l'écran.
- Pendant la mise au point, un de mes essais a appelé par erreur le modèle principal en service (quatre images inventées, environ deux minutes). Les essais le bloquent désormais.

## Mise en ligne (accord requis)
`construire.py DOSSIER`. Ordre : `ocr` (service), pont, puis `ai` et `chat`. L'ancien chat et l'ancien pont marchent avec le nouveau service ; l'inverse non. Retour arrière : sauvegardes ; supprimer `ocr_qualite.py` et `ocr_pages.py`.
Rejouer : `TOUT=1 bash essai.sh`, `python temoins.py COPIE`.

## Note du 24/12/2026
Reconstruite et rejouée sur les fichiers EN SERVICE (F01, D02, recherche par le sens posés à 14 h 55) : service et qualité 31, assistant 16, branchement 12, suites voisines 113, base documentaire 16.

## Révision 2, après le refus de revue-sonnet56-e02e03 (24/12/2026)
| Défaut (tous fondés) | Correction |
|---|---|
| Le texte inventé d'une page illisible était écrit dans le PDF cherchable | couche invisible laissée vide pour cette page |
| 3 à 10 % de caractères abîmés : ni relecture, ni avis | jusqu'à 4 pages : relue sur l'image, comme en service ; au-delà : texte gardé avec un avertissement (la relecture s'arrête à 4 pages et perdrait la suite) |
| « I cannot read the text… » pris pour du texte | reconnu (anglais, français), page illisible |
| Une réponse ratée du service perdait les pages déjà lues | cinq essais, puis les pages lues sont rendues |
| Page « à vérifier » sans marque en sortie texte | marquée |

Nouveaux essais : `test_pdf_cherchable_sans_invention`, `test_refus_bavard`, `test_pont_reponse_ratee`, `test_texte_a_verifier_marque`, `test_police_peu_abimee`.
Limite gardée : une page « à vérifier » entre dans le PDF cherchable sans marque visible (le PDF n'a pas d'endroit pour le dire).

## Révision 3 (24/12/2026), après le refus de revue-sonnet56-e02e03 (fondé)
- Une vraie page courte commençant comme un refus (« Je ne peux pas venir lundi… ») était jetée. Son texte est maintenant gardé, avec la marque « à vérifier ». Seule une phrase courte, sans chiffre, qui parle de lire une image est écartée.
- La dernière lecture des pages est réessayée (4 fois) avant d'abandonner.
- Reste : certains refus du modèle, formulés autrement, passent encore pour du texte « à vérifier » ou « lu ».
Essais : 48 (service), 17 lots et 16 (assistant, base). **Révision 3 pas encore relue.**
