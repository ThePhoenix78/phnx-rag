# RAG version 3, en service le 25/12/2026 à 4 h 29
Demande du propriétaire : appliquer d'abord en production, puis produire le zip V3.

## Ce qui change
1. Découpage par titres, pages et tableaux (en-tête répété). 2. Second tri `bge-reranker-v2-m3` (T1000, sinon processeur). 3. Stratégie selon la question, plusieurs recherches si besoin. 4. Reformulation par le modèle, une fois. 5. Page et section citées, nombres et citations contrôlés, refus explicite. 6. Journal technique sans contenu.

## Mesures (180 questions, vrai modèle Qwen4, réponses jugées à l'aveugle par une session Sonnet 5.6)
| | Ancien | Nouveau |
|---|---|---|
| Documents de bureau inventés : preuves trouvées | 92 % | 100 % |
| idem : réponses justes sur 90 | 80 | 90 |
| 27 vrais documents Phnx : preuves trouvées | 73 % | 85 % |
| idem : réponses justes sur 90 | 77 | 81 |
| idem : réponses fausses sur 90 | 4 | 2 |
| Temps médian, bureau / Phnx | 7,4 s / 12,2 s | 9,2 s / 17,6 s |

Après ce jugement, un correctif (garder la première recherche après reformulation) a réparé une des deux réponses fausses ; les 90 questions n'ont pas été rejugées.
Les réglages ont été choisis sur ces mêmes jeux : attendre un peu moins ailleurs.

## Preuves
`test_v3.py` 42, `test_cache.py` 46, `test_rag_vector.py` 24, `test_ai_knowledge_v3.py` 8, vrais moteurs 4, `temoins.py` 17 témoins rouges, écran 36/36 sous 3 moteurs (`preuves/`). Relecture indépendante : `revue-sonnet56/REVUE.md`, 7 points corrigés. Jugements : `jugement/`, `sorties/`.

## Retour arrière
Sans second tri : `PHNX_RAG_TRI=0`. Complet : remettre les `Journal/**/*.bak_20261225rag3`, supprimer `chat_service/rag_plan.py`, relancer `chat` (les vecteurs se recalculent seuls).

## Limites
- 12 passages au plus : une liste ou un résumé ne couvre pas tous les documents.
- « À vérifier » signale aussi un nombre calculé par le modèle.
- Question faible ou complexe : 20 à 25 s. Après un redémarrage du chat, les vieux `.doc` sont reconvertis (environ 8 minutes pour 166 documents, déjà le cas avant).
- Ne pas supprimer `H:/models/bge-reranker`.
