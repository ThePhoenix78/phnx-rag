"""Recherche par mots : simple, immédiate, toujours disponible. Trouve les noms et les numéros que la recherche par le sens rate."""
import math
import re
import unicodedata
from collections import Counter

STOP = set("a au aux avec ce ces dans de des du en est et la le les l d un une pour que quel quelle quels quelles qui sur sont the and of is what".split())


def tokens(text):
    """Mots utiles d'un texte : sans accents, sans majuscules, sans petits mots."""
    folded = unicodedata.normalize("NFKD", text.casefold())
    words = re.findall(r"[a-z0-9]+", "".join(c for c in folded if not unicodedata.combining(c)))
    return [word for word in words if word not in STOP]


def comptes(morceaux):
    """Mots de chaque passage : ne dépend pas de la question, donc gardé avec la base."""
    mots_par_passage, passages_par_mot = [], Counter()
    for passage in morceaux:
        mots = Counter(tokens(passage["text"]))
        for mot in set(tokens(passage["title"] + " " + passage.get("sujet", "") + " " + passage["section"])):
            mots[mot] += 1
        passages_par_mot.update(mots.keys())
        mots_par_passage.append(mots)
    return mots_par_passage, passages_par_mot


def retrieve(prets, question, limit=24):
    """[(indice du passage, mot rare ?)], du meilleur au moins bon. Mot rare = un nom, un numéro que presque aucun autre passage ne contient."""
    cherches = set(tokens(question))
    mots_par_passage, passages_par_mot = prets
    total, classes = len(mots_par_passage), []
    for indice, mots in enumerate(mots_par_passage):
        communs = cherches & mots.keys()
        if communs:
            note = sum(math.log1p((total - passages_par_mot[m] + 0.5) / (passages_par_mot[m] + 0.5)) * mots[m] / (mots[m] + 1.2) for m in communs)
            classes.append((note, indice, any(passages_par_mot[m] <= max(2, total // 50) for m in communs)))
    return [(indice, rare) for _, indice, rare in sorted(classes, key=lambda x: (-x[0], x[1]))[:limit]]
