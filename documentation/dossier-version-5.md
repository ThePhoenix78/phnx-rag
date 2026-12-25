# RAG version 5 (25/12/2026) : plusieurs personnes à la fois

## Ce qui change
1. **File d'attente.** Deux guichets : la recherche (vecteurs et second tri), puis le modèle de discussion. Une question ne garde un guichet que le temps d'une étape. Pendant que le modèle rédige pour l'un, la recherche avance pour l'autre.
2. **Place affichée.** `GET /knowledge/queue?suivi=NOM` dit combien de questions passent avant. Chacun ne voit que les siennes.
3. **Questions courtes d'abord.** Entre deux étapes d'une question à croiser, une question simple passe devant. Une étape qui attend depuis 15 secondes n'est plus doublée.
4. **Deux demandes ou plus en parallèle, en option.** `--paralleles 2` ou `RAG_PARALLELE=2`. Coupé par défaut.
5. **Réponses gardées.** Même compte, même question, mêmes documents et mêmes consignes : réponse immédiate. En mémoire seulement, 24 heures au plus.

## Régler le parallélisme
Le modèle de discussion doit savoir répondre à deux demandes. Avec llama.cpp : `llama-server -m modele.gguf -np 2 -c 32768`. Le contexte est partagé entre les deux : comptez 16 000 jetons par demande. Si votre moteur n'en sert qu'une, laissez 1 : la file fait déjà passer chacun à son tour.
Les deux demandes se partagent la carte : chacune est plus lente, mais personne n'attend la fin de l'autre.

## Mesures (documents inventés)
Mistral 5 Nano, une demande à la fois, questions simples posées au même instant :
| Personnes | Dernière réponse | Une réponse toutes les |
|---|---|---|
| 1 | 6,7 s | 6,7 s |
| 3 | 17,2 s | 5,7 s |
| 5 | 32,5 s | 6,5 s |

Un petit modèle (Gemma 4 E2B, `-np 2`) sur une petite carte, trois personnes : 64 s avec une place, 54 s avec deux. À cinq, le gain n'est pas établi : 59 s et deux erreurs avec une place, 68 s sans erreur avec deux. Le parallélisme n'a pas été éprouvé avec un gros modèle.

## Ce qui n'est jamais gardé
Une réponse « preuves insuffisantes », ou donnée pendant que la recherche par le sens se prépare encore.

## Limites choisies
24 questions en même temps en tout, 4 par compte, 12 par les clés d'API (4 par compte aussi, comptées à part) ; 75 secondes d'attente au plus, 95 en tout, puis un message clair. Une question refusée ou reprise du cache ne compte pas dans les quotas.
