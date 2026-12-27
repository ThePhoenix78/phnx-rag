"""Mode Discussion : une conversation suivie, qui cherche dans les documents quand il le faut.

Chaque message prend un chemin :
- documents   le message, redit en une question complète (« et lui ? » -> « Quel est le poste de Paul Martin ? »), passe par la
              recherche normale : mêmes sources, mêmes contrôles. Si les documents ne répondent pas, le modèle peut compléter avec ses
              connaissances ; ce complément est rendu à part et annoncé comme tel.
- discussion  bavardage, aide à l'écriture, reprise de ce qui a déjà été dit. Aucune recherche.

Modes : auto (le modèle choisit ; dans le doute, documents), documents (toujours chercher, jamais compléter), discussion (jamais chercher).
La conversation n'est gardée nulle part ici : l'appelant renvoie à chaque message le « fil » rendu la fois d'avant.
"""
import asyncio
import re

import httpx
import rag_file
import rag_langue
import rag_plan
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from rag_etat import etat
from rag_reponse import OCCUPE, respond, verifier_local
from rag_requete import field, payload

MODES = ("auto", "documents", "discussion")
FIL_MAX, TEXTE_MAX, CONTEXTE = 40, 8000, 24_000        # messages gardés, caractères par message, caractères relus par le modèle
CACHEE = "(Réponse tirée des documents, non relue en mode discussion.)"
AVIS = {
    "fr": "Complément tiré des connaissances du modèle, pas de vos documents. À vérifier.",
    "en": "Added from the model's own knowledge, not from your documents. Please check.",
    "es": "Complemento basado en los conocimientos del modelo, no en sus documentos. Compruébelo.",
    "de": "Ergänzung aus dem Wissen des Modells, nicht aus Ihren Dokumenten. Bitte prüfen.",
    "it": "Aggiunta basata sulle conoscenze del modello, non sui suoi documenti. Da verificare.",
    "pt": "Complemento com base nos conhecimentos do modelo, não nos seus documentos. A verificar.",
}

AIGUILLAGE = (
    "Tu aiguilles les messages d'un assistant qui peut chercher dans les documents de l'utilisateur. Tu ne réponds jamais au message. "
    "Écris une seule ligne, l'une de ces deux formes :\n"
    "DISCUSSION\n"
    "DOCUMENTS: la question complète\n"
    "DISCUSSION : salutation, remerciement, avis, calcul ou connaissance générale sans rapport avec l'utilisateur, aide à l'écriture, "
    "ou travail sur ce qui est déjà dans la conversation (résumer, traduire, raccourcir, mettre en mail ou en tableau).\n"
    "DOCUMENTS : tout ce qui demande un fait que ses documents pourraient contenir (personne, société, contrat, prix, date, règle, procédure, projet), "
    "y compris une précision nouvelle sur un sujet déjà abordé, le résumé ou l'explication d'un document qu'il nomme, "
    "ou un texte à écrire avec un fait qui n'est pas encore dans la conversation. Dans le doute, choisis DOCUMENTS.\n"
    "La question complète se comprend sans la conversation : remplace « il », « ce contrat », « et pour l'autre ? » par les noms exacts, et reprends le sujet. "
    "Exemple : après « Quel est le délai de livraison pour Tours ? », le message « et en août ? » devient « DOCUMENTS: Quel est le délai de livraison pour Tours en août ? ». "
    "N'ajoute rien, ne réponds pas. Écris la question dans la langue du dernier message, même si la conversation est dans une autre langue.")
CONVERSATION = (
    "Tu es l'assistant de l'utilisateur. Tu discutes naturellement, dans la langue de son dernier message, sans longueurs inutiles. "
    "Pour ce message, aucune recherche n'a été faite dans ses documents. Tu peux reprendre ce qui est écrit dans la conversation, tel quel : "
    "n'y change aucun nom, chiffre ni date, et n'ajoute aucun fait sur l'utilisateur, son organisation ou ses documents. "
    "S'il demande un tel fait et qu'il n'est pas dans la conversation, dis que tu ne l'as pas et propose de le chercher dans ses documents. "
    "N'écris pas de numéro de source.")
COMPLEMENT = (
    "Les documents de l'utilisateur ne répondent pas à sa question. Si c'est une question de connaissance générale, réponds-y brièvement, "
    "dans sa langue, sans parler de ses documents. Si elle porte sur un fait propre à l'utilisateur, à son organisation, à ses contacts, "
    "à ses contrats ou à ses projets, tu ne peux pas le savoir : écris seulement RIEN.")


def lire_fil(brut):
    """Conversation envoyée par l'appelant : forme contrôlée, les plus anciens messages oubliés."""
    if brut is None:
        return []
    if not isinstance(brut, list) or len(brut) > 400:
        raise HTTPException(400, "Conversation invalide.")
    fil = []
    for m in brut[-FIL_MAX:]:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant") or not isinstance(m.get("content"), str):
            raise HTTPException(400, "Conversation invalide.")
        if m["content"].strip():
            fil.append({"role": m["role"], "content": m["content"].strip()[:TEXTE_MAX], **({"documents": True} if m.get("documents") is True else {})})
    return fil


def pour_modele(fil, sans_documents=False):
    """Messages au format du modèle. En mode discussion, ce qui vient des documents n'est pas envoyé."""
    return [{"role": m["role"], "content": CACHEE if sans_documents and m.get("documents") else m["content"]} for m in fil]


def recents(fil, limite=CONTEXTE):
    """Les derniers messages qui tiennent dans la limite, en commençant par un message de l'utilisateur."""
    pris, total = [], 0
    for m in reversed(fil):
        total += len(m["content"])
        if total > limite:
            break
        pris.append(m)
    pris.reverse()
    while pris and pris[0]["role"] != "user":
        pris.pop(0)
    return pris


def sans_numeros(texte, sources):
    """« 950 euros [1] » -> « 950 euros (bail.docx) » : dans la suite de la conversation, le numéro ne voudrait plus rien dire."""
    def nom(m):
        titres = dict.fromkeys(sources[int(n) - 1]["title"] for n in re.findall(r"\d+", m[0]) if 0 < int(n) <= len(sources))
        return " (" + ", ".join(titres) + ")" if titres else ""
    return re.sub(r"\s*\[\d{1,3}(?:\s*[,;]\s*\d{1,3})*\](?:\s*,?\s*\[\d{1,3}\])*", nom, texte)


def aiguille(texte, message):
    """Lit la décision du modèle. Réponse incomprise : on cherche dans les documents, avec le message tel quel."""
    ligne = next((l.strip(" *`#-") for l in (texte or "").splitlines() if l.strip()), "")
    if re.match(r"DISCUSSION\b", ligne, re.I):
        return "discussion", message
    m = re.match(r"DOCUMENTS?\b\s*:?\s*(.*)", ligne, re.I)
    question = m[1].strip(' "«»*') if m else ""
    return "documents", question if 3 <= len(question) <= 2000 else message


SUITE = re.compile(r"(et|mais|ou|sinon|pourquoi|depuis quand|and|but|or|why|since when|what about|y|pero|und|aber)\b", re.I)


def rattacher(question, message, fil):
    """Le modèle a rendu « et le week-end ? » tel quel : la recherche ne saurait pas de quoi on parle. On remet la question d'avant devant."""
    avant = next((m["content"] for m in reversed(fil) if m["role"] == "user" and not SUITE.match(m["content"])), "")
    if question.strip(" ?.!").lower() != message.strip(" ?.!").lower() or len(message) > 80 or not SUITE.match(message) or not avant or len(avant) > 1500:
        return question
    return avant + " " + message


class Discussion:
    """Un message d'une conversation."""

    def __init__(self, library, local_model, endpoint, user, message, fil=(), mode="auto", suivi=""):
        self.library, self.local_model, self.endpoint, self.user = library, local_model, endpoint, user
        self.message, self.fil, self.mode, self.suivi = message, list(fil), mode, suivi

    async def _modele(self, messages, maxi, temperature, delai=90):
        """Un appel au modèle de discussion, à son tour dans la file."""
        verifier_local(self.endpoint)
        modele = self.local_model()
        if not modele:
            raise HTTPException(503, "Aucun assistant local activé.")
        etat().batisseur.question()

        async def action():
            async with httpx.AsyncClient(timeout=delai, trust_env=False) as client:
                r = await client.post(self.endpoint.rstrip("/") + "/chat/completions", json={
                    "model": modele, "messages": messages, "temperature": temperature, "max_tokens": maxi, "cache_prompt": False})
                r.raise_for_status()
                texte = r.json()["choices"][0]["message"]["content"]
                if not isinstance(texte, str) or not texte.strip():
                    raise ValueError()
                return texte.strip()
        ticket = None
        try:
            ticket = etat().file.entrer(self.user, self.suivi)
            return await rag_file.passer(etat().file.modele, ticket, "redaction", action)
        except rag_file.Occupe:
            raise HTTPException(503, OCCUPE)
        except (httpx.HTTPError, KeyError, ValueError, IndexError, TypeError):
            raise HTTPException(503, "Le modèle local est indisponible. Réessayez dans un instant.")
        finally:
            if ticket:
                etat().file.sortir(ticket)

    async def choisir(self):
        """(chemin, question complète)."""
        if self.mode == "discussion":
            return "discussion", self.message
        if self.mode == "documents" and not self.fil:                  # rien à compléter : pas d'appel de plus
            return "documents", self.message
        avant = "\n".join(("Utilisateur : " if m["role"] == "user" else "Assistant : ") + m["content"][:1500] for m in recents(self.fil, 8000)[-8:])
        vu = ("CONVERSATION\n" + avant + "\n\n" if avant else "") + "MESSAGE À AIGUILLER\n" + self.message + "\n\nLANGUAGE: if you write a complete question, write it in the language of this last message only, even if the conversation above is in another language: " + self.message[:300]
        try:
            texte = await self._modele([{"role": "system", "content": AIGUILLAGE}, {"role": "user", "content": vu}], 220, 0, 40)
        except HTTPException as e:
            if e.detail == OCCUPE:
                raise
            texte = ""                                                    # pas de décision : on cherche, comme dans tout autre doute
        chemin, question = aiguille(texte, self.message)
        return ("documents" if self.mode == "documents" else chemin), rattacher(question, self.message, self.fil)

    async def discuter(self):
        consignes = (await asyncio.to_thread(self.library.read, self.user))["instructions"]
        systeme = CONVERSATION + ("\nConsignes de l'utilisateur sur la forme des réponses : " + consignes[:4000] if consignes else "")
        texte = await self._modele([{"role": "system", "content": systeme}]
                                    + pour_modele(recents(self.fil + [{"role": "user", "content": self.message}]), self.mode == "discussion"), 1000, 0.3)
        return {"answer": texte, "sources": [], "enough": True, "check": None}

    async def completer(self, question):
        """Connaissances du modèle quand les documents n'ont rien. Facultatif : une panne ici ne perd pas la réponse."""
        try:
            texte = await self._modele([{"role": "system", "content": COMPLEMENT}, {"role": "user", "content": question}], 500, 0.2, 60)
        except HTTPException:
            return ""
        return "" if re.match(r"\W*rien\W*$", texte, re.I) or re.search(r"\bRIEN\b", texte) else texte

    def verifier(self, r, question):
        """Le contrôle habituel admet les nombres de la question. Celle-ci a pu être récrite : un nombre que personne n'a dit est à vérifier."""
        dit = "\n".join([m["content"] for m in self.fil] + [self.message])
        ecrits = rag_plan.controler(question, [], "")["nombres"]
        ajoutes = [n for n in rag_plan.controler(r["answer"], r["sources"], dit)["nombres"] if n in ecrits and n not in r["check"]["nombres"]]
        r["check"] = dict(r["check"], nombres=r["check"]["nombres"] + ajoutes)

    async def repondre(self):
        chemin, question = await self.choisir()
        complement, avis = "", AVIS[rag_langue.langue(self.message)]
        if chemin == "discussion":
            r = await self.discuter()
        else:
            r = await respond(self.library, self.local_model, self.endpoint, self.user, question, self.suivi)
            self.verifier(r, question)
            if self.mode == "auto" and not r["enough"]:
                complement = await self.completer(question)
        dit = (sans_numeros(r["answer"], r["sources"]) if chemin == "documents" else r["answer"]) + ("\n\n" + avis + "\n" + complement if complement else "")
        fil = (self.fil + [{"role": "user", "content": self.message}, {"role": "assistant", "content": dit[:TEXTE_MAX], **({"documents": True} if chemin == "documents" else {})}])[-FIL_MAX:]
        return {"answer": r["answer"], "origin": chemin, "question": question if chemin == "documents" else "", "complement": complement,
                "notice": avis if complement else "", "sources": r["sources"], "enough": r["enough"], "check": r["check"], "fil": fil}


def routes(user_dep, library, throttle, local_model, endpoint):
    """POST /discussion {"message", "fil", "mode", "suivi"} : réponse, origine, sources, et le fil à renvoyer au message suivant."""
    r = APIRouter()

    @r.post("/discussion")
    async def discussion(request: Request, response: Response, user=Depends(user_dep)):
        throttle(user)
        response.headers["Cache-Control"] = "private, no-store"
        corps = await payload(request, 1_500_000)
        message, mode, suivi = field(corps.get("message"), 2000), corps.get("mode", "auto"), corps.get("suivi")
        if mode not in MODES:
            raise HTTPException(400, "Mode inconnu : auto, documents ou discussion.")
        suivi = suivi if isinstance(suivi, str) and re.fullmatch(r"[\w-]{8,64}", suivi, re.A) else ""
        return await Discussion(library, local_model, endpoint, user["username"], message, lire_fil(corps.get("fil")), mode, suivi).repondre()
    return r
