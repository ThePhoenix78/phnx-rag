"""File d'attente et cache des réponses de la base documentaire.

- Deux guichets : la recherche (vecteurs et second tri) et le modèle de discussion. Chacun sert CHAT_RAG_PARALLELE demandes à la fois :
  1 par défaut ; 2 ou plus seulement si le modèle de discussion sait répondre à plusieurs demandes (llama-server -np 2).
- Une question ne garde un guichet que le temps d'une étape. Entre deux étapes d'une longue question, une question courte passe devant ;
  une étape qui attend depuis PATIENCE secondes n'est plus doublée.
- Chacun voit combien de questions passent avant la sienne. Rien n'est écrit sur le disque.
- Cache : même membre, même question, mêmes documents et mêmes consignes. En mémoire seulement. CHAT_RAG_CACHE=0 le coupe.
"""
import asyncio
import hashlib
import itertools
import json
import os
import re
import threading
import time
from collections import OrderedDict, namedtuple


def _entier(nom, defaut, maxi):
    """Réglage entier lu dans l'environnement, entre 1 et `maxi`."""
    valeur = os.environ.get(nom, "")
    return min(maxi, max(1, int(valeur))) if re.fullmatch(r"\d{1,3}", valeur) else defaut


PLACES = _entier("CHAT_RAG_PARALLELE", 1, 8)
PATIENCE = 15.0                # secondes : au-delà, une étape longue n'est plus doublée par les questions courtes
ATTENTE = 75.0                 # attente la plus longue pour une question, toutes étapes confondues ; ensuite, message clair
FILE_MAX, PAR_MEMBRE, PAR_API = 24, 4, 12          # questions en même temps : en tout, par membre (écran et clés d'API à part), et par clés d'API
CACHE_MAX, CACHE_CARACTERES, CACHE_AGE = 300, 8_000_000, 24 * 3600
_ordre = itertools.count(1)
Gardee = namedtuple("Gardee", "base texte quand")


class Occupe(Exception):
    """Trop de monde, ou attente trop longue."""


class Ticket:
    """Une question en cours. `longue` : elle laisse passer les questions courtes."""
    def __init__(self, membre, nom="", api=False):
        self.membre, self.nom, self.api, self.rang = membre, nom, api, next(_ordre)
        self.longue, self.etape, self.attendu, self.sautee = False, "attente", 0.0, False


class Attente:
    """Une question devant un guichet."""
    def __init__(self, ticket):
        self.ticket, self.depuis = ticket, time.monotonic()
        self.boucle = asyncio.get_running_loop()
        self.appel = self.boucle.create_future()       # terminé quand son tour arrive
        self.servie = False

    def ordre(self, maintenant):
        """Courtes et patientes d'abord, puis l'ordre d'arrivée des questions."""
        return self.ticket.longue and maintenant - self.depuis < PATIENCE, self.ticket.rang


class Guichet:
    """Sert quelques demandes à la fois. Utilisable depuis plusieurs boucles asyncio."""
    def __init__(self, places=None):
        self.places, self.verrou, self.servis, self.file = places, threading.Lock(), [], []

    def _appeler(self):
        """Donne les places libres. Appelé sous le verrou."""
        while self.file and len(self.servis) < (self.places or PLACES):
            maintenant = time.monotonic()
            attente = min(self.file, key=lambda a: a.ordre(maintenant))
            self.file.remove(attente)
            self.servis.append(attente.ticket)
            attente.servie = True
            try:
                attente.boucle.call_soon_threadsafe(lambda appel=attente.appel: appel.done() or appel.set_result(None))
            except RuntimeError:                       # la question n'existe plus : sa place revient aux autres
                self.servis.remove(attente.ticket)

    def avant(self, ticket):
        """Questions servies avant celle-ci, ou None si elle n'attend pas ici."""
        with self.verrou:
            maintenant = time.monotonic()
            mienne = next((a for a in self.file if a.ticket is ticket), None)
            if mienne is None:
                return None
            devant = {t.rang for t in self.servis} | {a.ticket.rang for a in self.file if a.ordre(maintenant) < mienne.ordre(maintenant)}
            return len(devant - {ticket.rang})

    async def prendre(self, ticket, delai):
        """Attend une place, `delai` secondes au plus (Occupe ensuite). La place est à rendre avec `rendre`."""
        attente = Attente(ticket)
        with self.verrou:
            self.file.append(attente)
            self._appeler()
        try:
            await asyncio.wait_for(asyncio.shield(attente.appel), max(0.01, delai))
        except BaseException as erreur:                # délai passé ou question abandonnée
            with self.verrou:
                if attente.servie:
                    if ticket in self.servis:
                        self.servis.remove(ticket)
                elif attente in self.file:
                    self.file.remove(attente)
                self._appeler()
            if isinstance(erreur, asyncio.TimeoutError):
                raise Occupe
            raise
        finally:
            ticket.attendu += time.monotonic() - attente.depuis

    def rendre(self, ticket):
        """Libère la place et appelle la question suivante."""
        with self.verrou:
            if ticket in self.servis:
                self.servis.remove(ticket)
            self._appeler()


async def passer(guichet, ticket, etape, action, delai=None):
    """Attend son tour, fait une étape, rend la place quoi qu'il arrive."""
    await guichet.prendre(ticket, ATTENTE - ticket.attendu if delai is None else delai)
    ticket.etape = etape
    try:
        return await action()
    finally:
        guichet.rendre(ticket)
        ticket.etape = "attente"


class File:
    """Les questions en cours et les deux guichets par où elles passent."""
    def __init__(self):
        self.recherche, self.modele = Guichet(), Guichet()
        self.tickets, self.verrou = {}, threading.Lock()

    def entrer(self, membre, nom="", api=False):
        """Prend un ticket ; Occupe si trop de questions sont déjà là. Les applications ne peuvent pas remplir la file à elles seules."""
        with self.verrou:
            en_cours = list(self.tickets.values())
            if len(en_cours) >= FILE_MAX or sum(t.membre == membre and t.api == api for t in en_cours) >= PAR_MEMBRE or api and sum(t.api for t in en_cours) >= PAR_API:
                raise Occupe
            ticket = Ticket(membre, nom, api)
            self.tickets[ticket.rang] = ticket
            return ticket

    def sortir(self, ticket):
        """La question est finie, répondue ou non."""
        with self.verrou:
            self.tickets.pop(ticket.rang, None)

    def position(self, membre, nom):
        """Pour l'écran : {"etat", "avant"}. Un membre ne voit que ses propres questions."""
        with self.verrou:
            ticket = next((t for t in reversed(self.tickets.values()) if nom and t.nom == nom and t.membre == membre), None)
        if ticket is None:
            return {"etat": "inconnu", "avant": 0}
        avant = next((n for n in (self.recherche.avant(ticket), self.modele.avant(ticket)) if n is not None), None)
        if avant:
            return {"etat": "attente", "avant": avant}
        return {"etat": ticket.etape if ticket.etape != "attente" else "recherche", "avant": 0}


class Cache:
    """Réponses déjà données. Clé : (compte, empreinte de la question) ; valeur : `Gardee`."""

    def __init__(self):
        self.reponses, self.verrou, self.taille, self.signes = OrderedDict(), threading.Lock(), 0, {}

    @staticmethod
    def actif():
        return os.environ.get("CHAT_RAG_CACHE", "1") != "0"

    @staticmethod
    def base(base, reglages):
        """Empreinte de tout ce qui peut changer la réponse : consignes, documents, dates, modèle et réglages."""
        empreinte = hashlib.sha256(json.dumps([base["instructions"], reglages], ensure_ascii=False, default=str).encode())
        for doc in base["documents"]:
            for valeur in (doc.get("file"), doc.get("title"), doc.get("date"), doc.get("modified"), doc.get("text")):
                octets = str(valeur or "").encode("utf-8", "replace")
                empreinte.update(b"%d:" % len(octets) + octets)
        return empreinte.hexdigest()

    @staticmethod
    def question(question):
        """Majuscules, espaces et ponctuation finale ne changent pas une question ; tout le reste compte."""
        simple = re.sub(r"[\s?.!…]+$", "", " ".join(question.split())).lower()
        return hashlib.sha256(simple.encode("utf-8", "replace")).hexdigest()

    def _oter(self, cle):
        self.taille -= len(self.reponses.pop(cle).texte)

    def oublier(self, membre):
        """Plus aucune réponse de ce membre en mémoire."""
        with self.verrou:
            for cle in [cle for cle in self.reponses if cle[0].lower() == membre.lower()]:
                self._oter(cle)

    def version(self, membre, signe):
        """Appelé en arrière-plan après un changement du dossier : les réponses d'avant ne restent pas en mémoire."""
        with self.verrou:
            compte = membre.lower()
            if self.signes.get(compte) != signe or signe is None:
                self.signes[compte] = signe
                for cle in [cle for cle in self.reponses if cle[0].lower() == compte]:
                    self._oter(cle)

    def lire(self, membre, base, question):
        """Réponse gardée pour cette question et cette version des documents, ou None."""
        voulue = (membre, self.question(question))
        with self.verrou:
            perimees = [cle for cle, gardee in self.reponses.items() if cle[0] == membre and gardee.base != base or time.time() - gardee.quand > CACHE_AGE]
            for cle in perimees:                       # un document a changé : tout ce qui date d'avant s'efface
                self._oter(cle)
            gardee = self.reponses.get(voulue)
            if gardee is None:
                return None
            self.reponses.move_to_end(voulue)
            return json.loads(gardee.texte)

    def ranger(self, membre, base, question, reponse):
        """Garde une réponse ; les moins utilisées partent quand la mémoire prévue est pleine."""
        texte, cle = json.dumps(reponse, ensure_ascii=False), (membre, self.question(question))
        if len(texte) > 200_000:
            return
        with self.verrou:
            if cle in self.reponses:
                self._oter(cle)
            self.reponses[cle] = Gardee(base, texte, time.time())
            self.taille += len(texte)
            while len(self.reponses) > CACHE_MAX or self.taille > CACHE_CARACTERES:
                self._oter(next(iter(self.reponses)))
