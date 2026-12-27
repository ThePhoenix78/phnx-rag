# Relecture indépendante RAG v3

> Relecture faite avant les corrections. Les points 1 à 6 sont corrigés, ainsi que ceux du point 7, sauf la limite de questions simultanées.

**Verdict : défauts à corriger (1, 2, 3, 4 avant mise en service).**
Essais (ce dossier) : essai_decoupe.py, essai_decoupe2.py, essai_divers.py, essai_droits.py, essai_controle.py. Sans modèle ni GPU.
A = clone externe du moteur (chemin masqué) ; B = la copie de travail (mêmes fichiers moteur, donc mêmes défauts).

## 1. GRAVE : un document peut figer tout le chat (expressions quadratiques)
rag_plan.py:11 (`_TITRES[0]`) et :12 (`_NUM`).
Preuve : « # a » + 30 000 espaces + « b » : 7,4 s, l'autre fil bloqué 7,3 s (GIL). 20 000 : 2,6 s, donc x4 quand on double : environ 4 min à 180 000.
Case de tableau de 20 000 chiffres suivis d'une lettre : 7,9 s. Se répète à chaque relecture de la base (question, préparation de fond).
Correction : titre = `^(#{1,6})\s+(\S.*)$` puis `rstrip(" #")`, et ne tester que si len(ligne) <= 300 ; `_NUM` seulement si len(case) <= 40.

## 2. GRAVE : du texte n'entre dans aucun passage
a) rag_plan.py:72 : toute ligne commençant par « [tableau » est jetée. Preuve : « [tableau 3] MOT3 montre » : 3/3 mots perdus.
   Correction : n'écarter que les repères exacts (`[tableau]`, `[tableau : N lignes x M colonnes]`, `[fin du tableau]`).
b) rag_plan.py:126 (`x[1][:120]`) : un « titre » long (paragraphe en style Titre, ligne « # ... ») : 87/100 mots perdus.
   Correction : au-delà de 120 caractères, le traiter comme du texte.
c) rag_plan.py:104 (`texte[:MAXI]`) avec :131-149 : ligne de tableau large : 238/600 perdus ; en-tête de 2000 car. : toutes les lignes perdues (essai_divers).
   Correction : `poser` doit découper en plusieurs passages, jamais tronquer ; en-tête répété plafonné (ex. 600 car.).
d) Même troncature pour les mots longs (chemins, URL) : mots de 16 car. 484/2000 perdus, texte technique environ 10 %. En partie ancien (la version en service coupe aussi à 2000). La correction c) règle aussi ce cas.

## 3. GRAVE (B) : recréer un compte du même nom redonne vie aux anciennes clés d'API
droits.py:71 (`retirer`) laisse knowledge-keys.json et les consignes ; rag.py `Cles.use` ne vérifie que le nom.
Preuve (essai_droits) : retirer paul, ajouter un autre « paul » sur Direction : l'ancienne clé rag_ lit secret.txt.
Correction : `retirer` (et `ajouter` sur nom inconnu) révoque les clés et efface les consignes ; ou identifiant de compte aléatoire gardé dans la clé.

## 4. MOYEN : « À vérifier » signale à tort les chiffres des tableaux et les formats anglais
rag_plan.py:221-224 : `\s` comprend tabulation et saut de ligne, les cases voisines sont collées.
Preuve : source « Pompe<tab>450<tab>120 », réponse « 450 pièces à 120 EUR » : 450 et 120 signalés.
Aussi « 1,500 » (anglais) pour « 1 500 », « 12 500 » pour « 12,500.00 », « 50 % » pour « 0,5 ». La langue de réponse suit la question, donc fréquent.
Correction : ne coller que sur espace, U+00A0, U+202F, apostrophe (pas \t ni \n) ; accepter un nombre présent sous l'une OU l'autre lecture (avant et après collage ; virgule = décimale ou milliers).

## 5. MOYEN (B, Windows/NTFS), lu dans le code, non prouvé (F: ne permet pas les jonctions)
drive.py `_enfants` : `is_symlink()` est faux pour une jonction. Une jonction RH/x -> Direction (dans la racine) passe `is_relative_to`, et `_voit` juge le chemin apparent : le compte RH lirait Direction.
Correction : refuser si `os.path.isjunction(x)` ou si `x.resolve() != x` (à la casse près) ; même contrôle dans `_chemin`.

## 6. MOYEN, non prouvé (demande le vrai modèle)
rag_vector.py:133-134 : `-c 8192 -np 4` = environ 2048 jetons par paire au second tri ; question (1500 car.) + section + 2000 car. denses (chiffres, CJK) peuvent dépasser. Une seule paire refusée annule tout le tri (:429-438), sans le repli par moitiés de `_surs`.
Correction : borner question + passage envoyés au tri (ou -c 16384), et essayer avec un passage de chiffres.

## 7. MINEUR
- Carte graphique : un échec au démarrage sur GPU ne retombe jamais sur le processeur (réessai GPU toutes les 60 s) ; `gpu_bench.lock` posé après le lancement laisse le moteur sur la carte jusqu'à 5 min d'inactivité (rag_vector.py:73, :106).
- Durées cumulées possibles : 12 s + vecteurs 20 s + 4 tris de 30 s + réponse 90 s, au-delà de la limite usuelle d'un proxy (100 s) ; et `/knowledge/ask` (membre) n'a pas de limite de simultanéité. Mettre un budget total.
- ai_knowledge.py:431 : « preuves insuffisantes » cherché n'importe où dans les 60 premiers caractères (faux « insuffisant ») ; le marqueur peut être traduit par le modèle à cause de la consigne de langue (dire « sans le traduire »).
- `search` vaut désormais « sens+mots+tri » : un client d'API qui compare à « sens+mots » est surpris ; le documenter.

## Vérifié sans défaut trouvé
Cache `_BASES`, textes et index séparés par compte ; signature recalculée à chaque lecture (droit retiré = effet immédiat) ; casse Windows des dossiers correcte ; journal sans question, réponse ni nom ; reformulation sans accès aux documents ; CJK sans perte ; nouvelle VERSION = recalcul avec repli sur les mots.
Non vérifié : moteurs réels, interface à l'écran, essais existants non rejoués.
