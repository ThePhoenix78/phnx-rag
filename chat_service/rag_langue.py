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


def _autre_alphabet(texte):
    lettres = [c for c in texte if c.isalpha()]
    return bool(lettres) and sum(ord(c) > 0x24F for c in lettres) > len(lettres) / 2


def _points(texte):
    mots = re.findall(r"[a-zà-ÿœ]+(?:'è)?", texte)
    return {l: sum(m in connus for m in mots) + 1.5 * any(s in texte for s in _SIGNES.get(l, "")) for l, connus in _MOTS.items()}


def langue(texte, defaut="fr"):
    """fr, en, es, de, it ou pt. Autre alphabet : en. Rien de reconnu, ou égalité : `defaut`."""
    texte = texte.lower().replace("’", "'")
    if _autre_alphabet(texte):
        return "en"
    points = _points(texte)
    mieux = max(points.values())
    gagnants = [l for l, n in points.items() if n == mieux]
    return gagnants[0] if mieux and len(gagnants) == 1 else defaut


NOMS = {"fr": "French", "en": "English", "es": "Spanish", "de": "German", "it": "Italian", "pt": "Portuguese"}
_NOM_DE_LANGUE = (r"(?:fran[çc]ais|french|anglais|english|ingl[ée]s|espagnol|spanish|espa[ñn]ol|allemand|german|deutsch|italien|italian|italiano|portugais|portuguese|portugu[êe]s"
                  r"|chinois|chinese|japonais|japanese|arabe|arabic|russe|russian|n[ée]erlandais|dutch)")
_CONSIGNE = re.compile(r"\b(?:" + _NOM_DE_LANGUE + r"|langues?|languages?|bilingue|bilingual|tradui\w*|translat\w*)\b", re.I)
_DEMANDE = re.compile(r"\b(?:en|in|into|auf|em)\s+" + _NOM_DE_LANGUE + r"\b|\btradui\w*|\btranslat\w*", re.I)


def attendue(question, consignes=""):
    """Langue que la réponse doit avoir, si elle est sûre ; None sinon, ou quand le membre en demande une lui-même : le modèle suit alors la demande."""
    if _CONSIGNE.search(consignes or "") or _DEMANDE.search(question) or _autre_alphabet(question):
        return None
    points = sorted(((n, l) for l, n in _points(question.lower().replace("’", "'")).items()), reverse=True)
    (premier, trouvee), (second, _) = points[:2]
    return trouvee if premier - second >= 1 else None


def mauvaise(reponse, voulue):
    """La réponse est nettement écrite dans une autre langue que `voulue`. Les citations entre guillemets ne comptent pas ; dans le doute, faux."""
    if not voulue or not reponse:
        return False
    texte = re.sub(r"«[^»]{0,400}»|“[^”]{0,400}”|\"[^\"\n]{0,400}\"", " ", reponse).lower().replace("’", "'")
    points = _points(texte)
    autre = max(points, key=points.get)
    return autre != voulue and points[autre] >= 4 and points[autre] >= 1.5 * points[voulue] + 2


RIEN = {
    "fr": "Aucun passage correspondant dans votre base documentaire.",
    "en": "No matching passage in your document base.",
    "es": "Ningún pasaje correspondiente en su base de documentos.",
    "de": "Keine passende Stelle in Ihren Dokumenten.",
    "it": "Nessun passaggio corrispondente nei suoi documenti.",
    "pt": "Nenhuma passagem correspondente nos seus documentos.",
}
