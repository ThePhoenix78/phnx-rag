"""Qualité d'une page lue par OCR : encre, sens, confiance, verdict. Processeur seulement. Posé à côté de service.py (service OCR local).

Verdicts : lu · douteux (texte rendu, à vérifier) · illisible (texte NON rendu) · rien (de l'encre, aucun texte reconnu) · vide · natif · erreur · annule
Seuils calés sur le vrai modèle (campagne_gpu.py, 24/12/2026) : il annonce 83, 99 et même 100 % sur
des pages illisibles dont il invente le texte. La netteté de l'image, mesurée ici sans lui, décide donc en premier."""
import math
import re

LU, DOUTEUX = 95, 92            # confiance en %, moyenne des probabilités du modèle
FLOU, NET = 0.12, 0.155          # netteté : en dessous de FLOU, rien n'est lu ; en dessous de NET, jamais « lu » (mieux que « à vérifier »)
ENCRE = 0.0008                  # part de points tracés sous laquelle une page est blanche


def _gris(im, cote=700):
    import numpy as np
    g = im.convert("L")
    g.thumbnail((cote, cote))
    return np.asarray(g, dtype="float32")


def _traces(im):
    import numpy as np
    a = _gris(im)
    fond = float(np.bincount((a / 8).astype("int32").ravel(), minlength=33).argmax()) * 8 + 4
    return abs(a - fond) > 40                                # par rapport au ton dominant : marche aussi pour un négatif (blanc sur noir)


def encre(im):
    """Part de points nettement différents du fond."""
    return float(_traces(im).mean())


def couchee(im):
    """Vrai si les lignes d'écriture sont verticales (page tournée d'un quart de tour). Ne dit pas dans quel sens."""
    import numpy as np
    s = _traces(im).astype("float32")
    if s.mean() < ENCRE:
        return False
    h, l = s.shape
    s = s[int(h * .03):int(h * .97) or 1, int(l * .03):int(l * .97) or 1]
    lignes, cols = np.diff(s.mean(1)), np.diff(s.mean(0))
    return bool((cols ** 2).mean() > 2.0 * (lignes ** 2).mean())


def nettete(im):
    """Raideur des contours, 0 (flou total) à environ 0,45 (net). Comparée au contraste de chaque petite zone : la taille du texte, le gris
    du papier et le grain ne la changent presque pas."""
    import numpy as np
    from PIL import ImageFilter
    g = im.convert("L")
    g.thumbnail((1800, 1800))
    a = np.asarray(g.filter(ImageFilter.GaussianBlur(1)), dtype="float32")
    bas, haut = np.percentile(a, [0.1, 99.9])
    h, l = a.shape[0] // 24, a.shape[1] // 24
    if haut - bas < 20 or not h or not l:
        return 0.0
    t = a[:h * 24, :l * 24].reshape(h, 24, l, 24).transpose(0, 2, 1, 3).reshape(-1, 24, 24)
    ampleur = t.max((1, 2)) - t.min((1, 2))
    pente = np.maximum(abs(np.diff(t, axis=1)).max((1, 2)), abs(np.diff(t, axis=2)).max((1, 2)))
    utile = ampleur > 0.3 * (haut - bas)
    if utile.sum() < 5:
        utile = ampleur >= np.sort(ampleur)[-5:][0]
    return float(np.median(pente[utile] / np.maximum(ampleur[utile], 1)))


def confiance(choix):
    """Confiance 0-100 d'une réponse de llama-server demandée avec logprobs, ou None."""
    try:
        l = [float(t["logprob"]) for t in choix["logprobs"]["content"] if t.get("logprob") is not None]
    except (KeyError, TypeError, ValueError):
        return None
    return round(100 * sum(math.exp(min(0.0, x)) for x in l) / len(l)) if l else None


AVEU = re.compile(r"\[[^\]]{0,40}(unreadable|illegible|illisible|indistinct)", re.I)      # le modèle avoue ne pas lire, puis invente la suite


# Phrase du modèle au lieu du texte de la page. Une vraie lettre peut commencer pareil (« Je ne peux pas venir lundi ») : on garde donc le texte, « à vérifier »,
# sauf s'il ne parle QUE de lire une image, sans aucun chiffre, en une phrase ou deux.
IMAGE = re.compile(r"(?i)\b(?:read|extract|lire|blurr\w*|flou\w*|illisible|illegible|unreadable|legible|image)\b")
REFUS = re.compile(r"(?i)^\W*(?:(?:i['’]?m |i am )?(?:sorry|unable to)|i (?:cannot|can['’]?t|could ?n['’]?t|am not able)|(?:the|this) (?:image|page|text|document|content)[^.]{0,40}(?:is|appears|seems)[^.]{0,25}(?:blurr|unread|illegib|blank|empty|too |not (?:clear|legible|readable))"
                   r"|no (?:readable |visible |legible )?text|je (?:ne (?:peux|parviens|vois)|suis désolé)|(?:l['’]image|la page|le texte)[^.]{0,30}(?:flou|illisible|vide)|aucun texte (?:lisible|visible))")


def charabia(texte):
    """Vrai si le texte n'a pas l'allure d'un texte : signes isolés ou même motif en boucle."""
    t = re.sub(r"\s+", " ", texte)
    utiles = sum(c.isalnum() for c in t)
    if len(t) >= 20 and utiles < len(t) * 0.35:
        return True
    if AVEU.search(t[:300]):
        return True
    mots = t.lower().split()
    return len(mots) >= 30 and len(set(mots)) < len(mots) * 0.1


def juger(texte, conf, tronque, a_encre):
    utiles = sum(c.isalnum() for c in texte)
    if not utiles:
        return "rien" if a_encre else "vide"
    phrase = re.sub(r"\s+", " ", texte)
    bavard = len(texte) < 400 and REFUS.match(phrase)
    if bavard and len(texte) < 160 and IMAGE.search(phrase) and not any(c.isdigit() for c in texte):
        return "illisible"
    if (conf is not None and conf < DOUTEUX) or charabia(texte) or (conf is None and utiles < 10):
        return "illisible"
    return "lu" if conf is not None and conf >= LU and not tronque and not bavard else "douteux"


def _ecriture(texte):
    """« latin » ou « autre », ou None si trop peu de lettres pour le dire."""
    l = [c for c in texte if c.isalpha()]
    return None if len(l) < 20 else "latin" if sum(ord(c) < 0x250 for c in l) * 2 > len(l) else "autre"


def droit(box, angle):
    """Cadre (0..999) lu sur l'image tournée de `angle` degrés (sens horaire) -> cadre sur la page affichée."""
    if not box or not angle:
        return box
    x0, y0, x1, y1 = box
    return {90: (y0, 999 - x1, y1, 999 - x0), 180: (999 - x1, 999 - y1, 999 - x0, 999 - y0), 270: (999 - y1, x0, 999 - y0, x1)}[angle]


ORDRE = {"lu": 3, "douteux": 2, "illisible": 1, "rien": 0}


def lire_page(im, lire):
    """`lire(image)` -> (blocs, confiance, tronque). Essaie d'autres sens si la page est couchée ou mal lue ; garde le meilleur (3 lectures au plus)."""
    if encre(im) < ENCRE:
        return {"etat": "vide", "texte": "", "blocs": [], "confiance": None, "rotation": 0, "tronque": False}
    net = nettete(im)
    if net < FLOU:                                           # le modèle inventerait un texte, parfois avec 100 % de confiance
        return {"etat": "illisible", "texte": "", "blocs": [], "confiance": None, "rotation": 0, "tronque": False}
    meilleur, vues = None, set()
    for angle in ((90, 270, 0) if couchee(im) else (0, 180) if net >= NET else (0,)):
        tourne = im.rotate(-angle, expand=True) if angle else im
        blocs, conf, tronque = lire(tourne)
        texte = "\n\n".join(t for _c, _b, t in blocs)
        r = {"etat": juger(texte, conf, tronque, True), "texte": texte, "blocs": [(c, droit(b, angle), t) for c, b, t in blocs], "confiance": conf, "rotation": angle, "tronque": tronque}
        if net < NET and r["etat"] == "lu":
            r["etat"] = "douteux"
        ecr = _ecriture(texte)
        if net < NET and vues and ecr and vues != {ecr}:                   # retournée, la page change d'alphabet : texte inventé
            r["etat"] = "illisible"
        if ecr:
            vues.add(ecr)
        if meilleur is None or (ORDRE[r["etat"]], r["confiance"] or 0) > (ORDRE[meilleur["etat"]], meilleur["confiance"] or 0):
            meilleur = r
        if r["etat"] == "lu" or (r["etat"] == "douteux" and angle == 0):
            break
    return meilleur
