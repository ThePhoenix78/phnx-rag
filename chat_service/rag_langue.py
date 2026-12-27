"""Langue d'une question, pour les quelques phrases fixes du moteur. Les réponses rédigées, elles, suivent la langue de la question par la consigne donnée au modèle."""
import re

_MOTS = {
    "fr": "que quel quelle quels quelles quand ou où qui pourquoi comment est sont le la les un une des du mon ma mes notre nos votre vos je nous vous il elle y combien puis faut dois avec pour dans sur et au aux ce cette",
    "en": "what when where who whom which why how is are was were do does did can could should must the my our your i we you it there any many much long and of for to in on this that",
    "es": "qué cuál cuáles cuándo dónde quién quiénes cómo cuánto cuánta es son el la los las un una del al mi mis nuestro su yo nosotros usted para por con en y de este esta hay puedes me",
    "de": "was wann wo wer wen wem welche welcher welches warum wie ist sind war der die das den dem ein eine einen mein unser ihr ich wir sie es und für mit in auf von zu viel viele hoch gibt kann",
    "it": "che cosa quale quali quando dove chi perché come quanto quanta è sono il lo la gli le un una del della mio nostro io noi lei per con in e di questo questa c'è puoi mi costa",
    "pt": "que qual quais quando onde quem porquê por como quanto quanta é são o a os as um uma do da dos das meu nosso eu nós você para com em e de este esta há pode me não",
}
_MOTS = {langue: set(mots.split()) for langue, mots in _MOTS.items()}
_SIGNES = {"es": "¿¡ñ", "de": "ßäöü", "pt": "ãõ", "it": "ìò", "fr": "çœêû"}


def langue(texte, defaut="fr"):
    """fr, en, es, de, it ou pt. Autre alphabet : en. Rien de reconnu, ou égalité : `defaut`."""
    texte = texte.lower().replace("’", "'")
    lettres = [c for c in texte if c.isalpha()]
    if lettres and sum(ord(c) > 0x24F for c in lettres) > len(lettres) / 2:
        return "en"
    mots = re.findall(r"[a-zà-ÿœ]+(?:'è)?", texte)
    points = {l: sum(m in connus for m in mots) + 1.5 * any(s in texte for s in _SIGNES.get(l, "")) for l, connus in _MOTS.items()}
    mieux = max(points.values())
    gagnants = [l for l, n in points.items() if n == mieux]
    return gagnants[0] if mieux and len(gagnants) == 1 else defaut


RIEN = {
    "fr": "Aucun passage correspondant dans votre base documentaire.",
    "en": "No matching passage in your document base.",
    "es": "Ningún pasaje correspondiente en su base de documentos.",
    "de": "Keine passende Stelle in Ihren Dokumenten.",
    "it": "Nessun passaggio corrispondente nei suoi documenti.",
    "pt": "Nenhuma passagem correspondente nos seus documentos.",
}
