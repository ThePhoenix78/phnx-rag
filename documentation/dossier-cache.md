# Base documentaire : cache préparé en arrière-plan
agent-01 · 24/12/2026, demandé par le propriétaire. **Copie seulement, rien en service.**
| | En service | Avec ce lot |
|---|---|---|
| Préparation des vecteurs | à l'ouverture de /ia ou à la première question | seule, 3 s après la fin des changements dans le Cloud (60 s au plus), et une minute après le démarrage du chat |
| Document ajouté, changé, retiré | seuls ses passages sont calculés ou effacés, mais à la lecture suivante | pareil, sans attendre une lecture |
| Texte, passages, mots comptés | refaits à chaque question | gardés tant que rien ne change |
| Base pleine (1 537 passages), hors modèle | environ 270 ms | environ 100 ms |
| Index non utilisé depuis 30 jours | effacé | gardé |

- **Jamais périmé** : à chaque lecture, la liste du dossier (fichiers, noms, dates, tailles) est comparée. Le signal du Cloud ne sert qu'à préparer d'avance ; s'il manquait, la réponse resterait juste.
- **Où** : les vecteurs restent sur disque (un fichier par membre, sans texte). Le texte extrait reste en MÉMOIRE seulement (20 + 8 millions de caractères au plus pour tout le serveur) : pas de nouvelle copie des documents sur le disque. Après un redémarrage il se refait en arrière-plan.
- Fichier retiré : son texte quitte la mémoire et ses vecteurs le disque. Dossier RAG jeté ou compte supprimé : tout part.
- Corrigé au passage : un dossier RAG à la corbeille servait encore aux réponses.
- Conséquence : un PDF scanné posé dans le dossier RAG lance l'OCR local (T1000) sans ouvrir /ia.
- Non gardé, exprès : les réponses elles-mêmes (données privées, modèle qui change).

Fichiers : `ai_knowledge.py`, `rag_vector.py`, `drive.py`. Relance : chat. Retour arrière : remettre les trois fichiers.
Essais : `bash essai.sh` (`RAG_REEL=1` : vrai moteur), `python temoins.py`, `python mesure.py COPIE|service`.
Limites : mesure sur documents inventés. E02/E03 modifient aussi `ai_knowledge.py` : à reconstruire par-dessus.

## Révision 2, après le refus de revue-sonnet56 (fondé)
- Document illisible un instant (LibreOffice arrêté, antivirus) : il restait écarté. Maintenant ses vecteurs sont gardés, la base est relue après une minute, et le fond réessaie cinq fois.
- Compte supprimé pendant le calcul : rien n'est recréé. Ancienne base jamais recopiée : le fond n'y touche plus. Démarrage : une minute d'attente, puis une base à la fois.
- `PHNX_RAG_VECTORS=0` : pas de préparation en fond ; un texte retiré reste en mémoire jusqu'à la lecture suivante, sans jamais être servi.
- Mémoire : environ 120 Mo au plus. Essais : 70.

En service le 24/12/2026. Essais inverses (`temoins.py`) : passages mélangés entre deux exécutions, puis lot mis en ligne avant un passage complet ; 9 protections vérifiées sur 12 essayées, 3 à refaire (« signe montré », « mots recomptés », « panne gardée »), les dernières de la liste non passées. `construire.py` refuse maintenant (déjà posé) : repartir des sauvegardes `*.bak_20261224cache`.
