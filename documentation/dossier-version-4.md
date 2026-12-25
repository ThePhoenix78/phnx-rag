# RAG version 4 (25/12/2026) : croiser plusieurs documents

## Point de départ
Mesuré sur 34 documents inventés d'un bureau d'études, mêlés à 32 autres : quand la réponse demandait de relier deux documents, la version 3 ne réunissait tous les passages nécessaires que dans 41 % des cas.

## Première idée, abandonnée
Un graphe consulté à chaque question : 59 % à deux documents, aucun gain à trois, et une recherche deux fois plus longue. La cause était ailleurs : dans un compte rendu, la phrase utile ne nomme pas le projet ; seul le titre du document le fait.

## Ce qui a été retenu
1. Chaque passage garde le sujet de son document, pour la recherche, l'extraction et la réponse.
2. La recherche simple reste la première étape, inchangée.
3. Réponse incomplète : le modèle propose lui-même une ou deux recherches avec les noms lus ; deux tours au plus.
4. Le graphe intervient dans ces recherches enchaînées, et pour les listes.

## Mesures
Réponses rédigées par Mistral 5 Nano (local) ; justesse jugée à l'aveugle par une autre IA.
| | Version 3 | Version 4 |
|---|---|---|
| Deux documents à croiser : tous les passages réunis | 41 % | 86 % |
| Trois documents | 30 % | 80 % |
| Listes réparties dans 4 documents | 62 % | 88 % |
| Questions simples | 100 % | 100 % |
| Réponses justes sur 60 | 36 | 50 |
| Réponses fausses sur 60 | 4 | 1 |
| Ancien jeu de 90 questions : réponses justes | 88 | 89 |
| Temps médian, question simple | 7,5 s | 7,7 s |
| Temps médian, deux puis trois documents | 9 et 10 s (souvent sans réponse) | 23 et 37 s |
| Information absente des documents | 8 s | environ 35 s |

Le jugement a été fait juste avant les dernières corrections de robustesse ; les passages réunis ont été remesurés après. Les réglages ont été choisis sur ces mêmes jeux : attendez un peu moins sur vos documents.

Extraction du graphe : 2,5 secondes par passage, une seule fois. 462 passages : 624 noms, 883 liens.

## Le graphe apporte-t-il quelque chose ? Mesuré à part
| Tous les passages réunis | Avec graphe | Sans graphe |
|---|---|---|
| Deux documents | 86 % | 86 % |
| Trois documents | 80 % | 80 % |
| Listes (8 questions) | 88 % | 75 % |
| Questions simples | 100 % | 100 % |
| Durée médiane | 23,4 s | 20,2 s |

Une question de mieux sur 52 : le gain de la version 4 vient des recherches enchaînées et du sujet gardé dans chaque passage. Le graphe est donc **coupé par défaut** et reste une option (`--liens`), utile surtout pour voir ce qui est relié à un nom.

## Donner plus de passages au modèle
Avec 10, 14 et 20 passages au lieu de 6, 8 et 12 : 56 réponses justes sur 60 dans les deux cas. Valeurs par défaut gardées ; réglable avec `RAG_SOURCES`.

## Vitesse des vecteurs
1,3 passage par seconde sur processeur chargé, 4,1 sur une petite carte (T1000) ; vecteurs identiques à 0,05 % près.

## Vérifications
Deux relectures indépendantes, tous les défauts trouvés corrigés ou expliqués ; 192 essais ; 38 protections retirées une à une, chacune fait échouer un essai.

## Non fait
Résumés par groupes de documents, exploration visuelle du graphe, vecteurs par nom, correction manuelle d'un lien.
