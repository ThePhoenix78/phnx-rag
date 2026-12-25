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
from collections import OrderedDict


def _entier(nom, defaut, maxi):
    v = os.environ.get(nom, "")
    return min(maxi, max(1, int(v))) if re.fullmatch(r"\d{1,3}", v) else defaut


PLACES = _entier("CHAT_RAG_PARALLELE", 1, 8)
PATIENCE = 15.0                # secondes : au-delà, une étape longue n'est plus doublée par les questions courtes
ATTENTE = 75.0                 # attente la plus longue pour une question, toutes étapes confondues ; ensuite, message clair
FILE_MAX, PAR_MEMBRE, PAR_API = 24, 4, 12          # questions en même temps : en tout, par membre (écran et clés d'API à part), et par clés d'API
CACHE_MAX, CACHE_CARACTERES, CACHE_AGE = 300, 8_000_000, 24 * 3600
_ordre = itertools.count(1)


class Occupe(Exception):
    """Trop de monde, ou attente trop longue."""


class Ticket:
    """Une question en cours. `longue` : elle laisse passer les questions courtes."""
    def __init__(self, membre, nom="", api=False):
        self.membre, self.nom, self.api, self.rang = membre, nom, api, next(_ordre)
        self.longue, self.etape, self.attendu, self.sautee = False, "attente", 0.0, False


class Guichet:
    def __init__(self, places=None):
        self.places, self.verrou, self.servis, self.file = places, threading.Lock(), [], []

    def _suivant(self, m):
        """Ordre de passage : courtes et patientes d'abord, puis l'ordre d'arrivée des questions."""
        return min(self.file, key=lambda a: self._cle(a, m))

    @staticmethod
    def _cle(a, m):
        return (a[0].longue and m - a[1] < PATIENCE, a[0].rang)

    def _appeler(self):
        while self.file and len(self.servis) < (self.places or PLACES):
            a = self._suivant(time.monotonic())
            self.file.remove(a)
            self.servis.append(a[0])
            a[4].append(1)
            try:
                a[2].call_soon_threadsafe(lambda f=a[3]: f.done() or f.set_result(None))
            except RuntimeError:                       # la question n'existe plus : sa place revient aux autres
                self.servis.remove(a[0])

    def avant(self, t):
        """Questions servies avant celle-ci, ou None si elle n'attend pas ici."""
        with self.verrou:
            m = time.monotonic()
            moi = next((a for a in self.file if a[0] is t), None)
            return None if moi is None else len({x.rang for x in self.servis} | {a[0].rang for a in self.file if self._cle(a, m) < self._cle(moi, m)} - {t.rang})

    async def prendre(self, t, delai):
        boucle = asyncio.get_running_loop()
        a = (t, time.monotonic(), boucle, boucle.create_future(), [])
        with self.verrou:
            self.file.append(a)
            self._appeler()
        try:
            await asyncio.wait_for(asyncio.shield(a[3]), max(0.01, delai))
        except BaseException as e:                     # délai passé ou question abandonnée
            with self.verrou:
                if a[4]:
                    if t in self.servis:
                        self.servis.remove(t)
                elif a in self.file:
                    self.file.remove(a)
                self._appeler()
            if isinstance(e, asyncio.TimeoutError):
                raise Occupe
            raise
        finally:
            t.attendu += time.monotonic() - a[1]

    def rendre(self, t):
        with self.verrou:
            if t in self.servis:
                self.servis.remove(t)
            self._appeler()


RECHERCHE, MODELE = Guichet(), Guichet()
_SUIVI, _VERROU = {}, threading.Lock()


def entrer(membre, nom="", api=False):
    """Prend un ticket ; Occupe si trop de questions sont déjà là. Les applications ne peuvent pas remplir la file à elles seules."""
    with _VERROU:
        l = list(_SUIVI.values())
        if len(l) >= FILE_MAX or sum(x.membre == membre and x.api == api for x in l) >= PAR_MEMBRE or api and sum(x.api for x in l) >= PAR_API:
            raise Occupe
        t = Ticket(membre, nom, api)
        _SUIVI[t.rang] = t
        return t


def sortir(t):
    with _VERROU:
        _SUIVI.pop(t.rang, None)


async def passer(guichet, t, etape, action, delai=None):
    """Attend son tour, fait une étape, rend la place quoi qu'il arrive."""
    await guichet.prendre(t, ATTENTE - t.attendu if delai is None else delai)
    t.etape = etape
    try:
        return await action()
    finally:
        guichet.rendre(t)
        t.etape = "attente"


def position(membre, nom):
    """Pour l'écran : {"etat", "avant"}. Un membre ne voit que ses propres questions."""
    with _VERROU:
        t = next((x for x in reversed(_SUIVI.values()) if nom and x.nom == nom and x.membre == membre), None)
    if t is None:
        return {"etat": "inconnu", "avant": 0}
    n = next((v for v in (RECHERCHE.avant(t), MODELE.avant(t)) if v is not None), None)
    return {"etat": "attente", "avant": n} if n else {"etat": t.etape if t.etape != "attente" else "recherche", "avant": 0}


class Cache:
    def __init__(self):
        self.d, self.verrou, self.taille, self.signes = OrderedDict(), threading.Lock(), 0, {}

    @staticmethod
    def actif():
        return os.environ.get("CHAT_RAG_CACHE", "1") != "0"

    @staticmethod
    def base(base, reglages):
        """Empreinte de tout ce qui peut changer la réponse : consignes, documents, dates, modèle et réglages."""
        h = hashlib.sha256(json.dumps([base["instructions"], reglages], ensure_ascii=False, default=str).encode())
        for x in base["documents"]:
            for v in (x.get("file"), x.get("title"), x.get("date"), x.get("text")):
                b = str(v or "").encode("utf-8", "replace")
                h.update(b"%d:" % len(b) + b)
        return h.hexdigest()

    @staticmethod
    def question(q):
        """Majuscules, espaces et ponctuation finale ne changent pas une question ; tout le reste compte."""
        return hashlib.sha256(re.sub(r"[\s?.!…]+$", "", " ".join(q.split())).lower().encode("utf-8", "replace")).hexdigest()

    def _oter(self, k):
        self.taille -= self.d.pop(k)[2]

    def oublier(self, membre):
        with self.verrou:
            for k in [k for k in self.d if k[0].lower() == membre.lower()]:
                self._oter(k)

    def version(self, membre, signe):
        """Appelé en arrière-plan après un changement du dossier : les réponses d'avant ne restent pas en mémoire."""
        if self.signes.get(membre.lower()) != signe or signe is None:
            self.signes[membre.lower()] = signe
            self.oublier(membre)

    def lire(self, membre, base, question):
        with self.verrou:
            for k in [k for k, v in self.d.items() if k[0] == membre and v[0] != base or time.time() - v[3] > CACHE_AGE]:
                self._oter(k)                          # un document a changé : tout ce qui date d'avant s'efface
            v = self.d.get((membre, self.question(question)))
            if v is None:
                return None
            self.d.move_to_end((membre, self.question(question)))
            return json.loads(v[1])

    def ranger(self, membre, base, question, reponse):
        t, k = json.dumps(reponse, ensure_ascii=False), (membre, self.question(question))
        if len(t) > 200_000:
            return
        with self.verrou:
            if k in self.d:
                self._oter(k)
            self.d[k] = (base, t, len(t), time.time())
            self.taille += len(t)
            while len(self.d) > CACHE_MAX or self.taille > CACHE_CARACTERES:
                self._oter(next(iter(self.d)))


CACHE = Cache()
