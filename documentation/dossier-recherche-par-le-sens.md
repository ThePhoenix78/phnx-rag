# Base documentaire : recherche par le sens ET par les mots
agent-01 · 23/12/2026. Demandé par le propriétaire (« intègre BGE-M3 et garde les 2 méthodes »). **Copie seulement, rien en service.** À relire avant mise en ligne.

## Comment
- Le sens (BGE-M3) choisit jusqu'à 4 passages ; les mots en AJOUTENT 2 au plus, seulement si un mot rare correspond (numéro, nom). Ils n'enlèvent rien au choix par le sens. Par rapport à la recherche actuelle, un passage qui ne partage qu'un mot courant avec la question (« semaine ») peut ne plus être retenu.
- Moteur : llama-server sur le processeur (6 fils, priorité basse, 3 Gio au plus), boucle locale, port et clé tirés au hasard. Lancé à la demande, arrêté après 5 min, tué avec le chat. Aucune carte graphique, aucun nouveau service.
- Un fichier SQLite par membre (`ai_state/rag_vectors/`) : empreintes et nombres, nom du compte et identifiants de fichiers ; ni texte ni titre. Des vecteurs restent des données privées : un tiers qui aurait le fichier ET le modèle pourrait deviner une partie du sens.
- Effacement : à la lecture suivante de la base, sinon au ménage horaire (fichier jeté, supprimé). Base non ouverte depuis 30 jours : index effacé, recalculé au besoin. Hors sauvegarde du chat (`ai_state` exclu).
- Préparation par petits lots, chacun son tour entre membres. Pendant ce temps, la recherche par mots répond, et l'écran le dit.
- Panne du moteur, index abîmé ou occupé : recherche par mots, jamais d'erreur. Couper : `PHNX_RAG_VECTORS=0` puis relance de chat.

## Mesures (`preuves/mesure.txt`, `preuves/reponses.txt`), documents inventés
| Bon passage envoyé au modèle | Mots (service) | Sens seul | Les deux |
|---|---|---|---|
| Jeu 1 (40 questions) | 18 | 39 | 40 |
| Jeu 2, documents qui se ressemblent (40) | 33 | 36 | 40 |
- Question : 241 ms (médiane). Préparation : 0,35 s par passage ; base pleine (~1 700 passages) : environ 10 min, une fois.
- Vrai modèle : 28 réponses sur 28 appuyées sur le bon document, 8 refus sur 8 questions sans réponse (relu par moi). Un ajout relevé : « avec accusé de réception » n'est pas dans le document.
- Le seuil MINI = 0,40 a été choisi en voyant le jeu 1. Mes jeux restent plus faciles que de vrais documents.

## Langue de la réponse (ajout demandé le 23/12)
- Avant : 10 réponses sur 20 dans la langue de la question ; 7 questions anglaises sur 8 avaient une réponse en français. Après : 20 sur 20, sept langues (`preuves/langue.txt` affiche 19 : son compteur prend une courte réponse allemande pour de l'anglais, relue).
- La règle de langue passe en dernier, avec la question. Une langue exigée dans les consignes du membre l'emporte (essayé).
- Phrase fixe « aucun passage » : français ou anglais seulement.
- `preuves/reponses.txt` date d'avant cet ajout : les 28 questions n'ont pas été rejouées, seulement 20 de `langue.txt`, dont 2 sans réponse (refus corrects).

## Contre-expertise (la relecture, 24/12/2026) : VALIDE avec réserves, traitées
- Un passage trop long pour le moteur (caractères rares) bloquait toute la préparation du membre : il est maintenant raccourci, au pire laissé à la recherche par mots.
- La page disait « n'était pas prête » quand la recherche par le sens est coupée exprès : corrigé.
- « Rien n'est retiré » était trop fort : précisé plus haut.
Ces trois corrections n'ont pas été relues.

## Essais
25 (vrai chat, stockage temporaire, vrai moteur compris), 20 témoins rouges et contrôle vert, écran 20/20 sous Chrome, Firefox et WebKit, `test_ai_knowledge` et `test_ai` 29/29.

## Constaté, non traité ici
- Un texte sans espaces (japonais, chinois) reste un seul passage, coupé à 2 000 caractères : déjà le cas en service.
- API : jusqu'à 6 sources au lieu de 4 (8 pendant la préparation) ; `search` et `index` ajoutés.

## Mise en ligne (accord requis)
1. `construire.py DOSSIER` (refuse si un passage a changé), sauvegardes `Journal/`, poser les 9 fichiers. F01 `ai_knowledge.py.diff` s'applique par-dessus : vérifié.
2. Augmenter la version du catalogue EN (`phnx-i18n.js`). Relance : **chat** seulement.
3. Le modèle doit rester à l'endroit indiqué par le réglage ; une version de llama.cpp doit rester installée.
Retour arrière : remettre les sauvegardes (pages et catalogues compris), supprimer `rag_vector.py` et `ai_state/rag_vectors`, relancer chat.
Rejouer : `RAG_REEL=1 bash essai.sh`, `python temoins.py COPIE`, `node ecran.cjs COPIE firefox`, `python mesure/mesure2.py COPIE`.
