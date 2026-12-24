"""Recherche par le sens de la base documentaire (BGE-M3, licence MIT), entièrement locale.

- Moteur : llama-server sur le PROCESSEUR seul, boucle locale, port et clé tirés au hasard ; lancé à la demande, arrêté après
  5 min sans travail, tué avec le chat (Job Windows). Aucune carte graphique.
- Vecteurs : un fichier SQLite par membre, dans rag_vectors/. Aucun texte dedans : une empreinte du passage et ses nombres.
  Effacés dès que le passage disparaît (à chaque lecture, et au ménage horaire).
- Toute panne = recherche par mots seule : `chercher` ne lève jamais. PHNX_RAG_VECTORS=0 coupe tout.
"""
import glob
import hashlib
import json
import logging
import os
import re
import secrets
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import numpy as np

log = logging.getLogger("rag_vector")
MODELE = os.environ.get("CHAT_RAG_MODEL", r"H:\models\bge-m3\bge-m3-q8_0.gguf")
LLAMA = os.environ.get("CHAT_RAG_LLAMA", "")
LLAMA_ETAT = r"H:\llamacpp\updater\state.json"
VERSION = "bge-m3-q8:cls:titre:1"      # change si le modèle ou le découpage change : tout est recalculé
DIM = 1024
LOT = 4                                # une question n'attend jamais derrière plus d'un petit lot
REPOS = 300
MINI = 0.40                            # en dessous, le passage n'a rien à voir
PAR_SENS, PAR_MOTS = 4, 2
MENAGE = 3600
DEPART = 60                            # au démarrage du chat : laisser LibreOffice et le reste se lancer
CALME, CALME_MAX = 3, 60                 # après un changement du cloud : on attend 3 s de calme, 60 s au plus


def actif():
    return os.environ.get("PHNX_RAG_VECTORS", "1") != "0" and os.path.exists(MODELE)


def _exe():
    if LLAMA:
        return LLAMA
    try:
        with open(LLAMA_ETAT, encoding="utf-8") as f:
            p = json.load(f).get("last_good_executable") or ""
        if os.path.isfile(p):
            return p
    except (OSError, ValueError, AttributeError):
        pass
    c = sorted((p for p in glob.glob(r"H:\llamacpp\b*\llama-server.exe") if re.search(r"\\b\d+\\", p)),
               key=lambda p: int(re.search(r"\\b(\d+)\\", p).group(1)))
    if not c:
        raise OSError("llama-server introuvable")
    return c[-1]


class Moteur:
    def __init__(self):
        self.verrou = threading.Lock()
        self.p = self.job = self.url = self.cle = None
        self.en_cours, self.dernier, self.echec = 0, 0.0, 0.0

    def _arret(self):
        p, job, self.p, self.job, self.url = self.p, self.job, None, None, None
        if p and p.poll() is None:
            p.kill()
            p.wait(10)
        if job:
            job.close()

    def arreter(self):
        with self.verrou:
            self._arret()

    def _lancer(self):
        racine = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if racine not in sys.path:
            sys.path.insert(0, racine)
        from media_conversion import ResourceJob
        self._arret()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.cle = secrets.token_urlsafe(24)
        env = dict(os.environ, CUDA_VISIBLE_DEVICES="-1", LLAMA_API_KEY=self.cle)
        self.p = subprocess.Popen(
            [_exe(), "-m", MODELE, "--embedding", "--pooling", "cls", "-c", "8192", "-b", "2048", "-ub", "2048", "-np", "4",
             "-ngl", "0", "-t", "6", "--host", "127.0.0.1", "--port", str(port)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
        self.job = ResourceJob(3 * 1024 ** 3)
        self.job.attach(self.p)
        url, fin = "http://127.0.0.1:%d" % port, time.monotonic() + 45
        while time.monotonic() < fin:
            if self.p.poll() is not None:
                break
            try:
                if len(self._appel(url, ["essai"], 5)) == 1:
                    self.url = url
                    return
            except (httpx.HTTPError, ValueError, KeyError):
                time.sleep(0.25)
        self._arret()
        raise OSError("moteur de vecteurs non démarré")

    def _appel(self, url, textes, delai):
        with httpx.Client(timeout=delai, trust_env=False) as c:
            r = c.post(url + "/v1/embeddings", json={"input": textes}, headers={"Authorization": "Bearer " + self.cle})
        r.raise_for_status()
        v = np.array([x["embedding"] for x in sorted(r.json()["data"], key=lambda x: x["index"])], dtype=np.float32)
        if v.shape != (len(textes), DIM) or not np.isfinite(v).all():
            raise ValueError("vecteurs inattendus")
        n = np.linalg.norm(v, axis=1, keepdims=True)
        if (n == 0).any():
            raise ValueError("vecteur nul")
        return v / n

    def vecteurs(self, textes, delai=60):
        with self.verrou:
            if self.url is None or self.p is None or self.p.poll() is not None:
                if time.monotonic() - self.echec < 60 and self.echec:
                    raise OSError("moteur de vecteurs en échec récent")
                try:
                    self._lancer()
                    self.echec = 0.0
                except Exception:
                    self.echec = time.monotonic()
                    raise
            url = self.url
            self.en_cours += 1
        try:
            return self._appel(url, textes, delai)
        finally:
            with self.verrou:
                self.en_cours -= 1
                self.dernier = time.monotonic()

    def repos(self):
        with self.verrou:
            if self.p and not self.en_cours and time.monotonic() - self.dernier > REPOS:
                self._arret()


MOTEUR = Moteur()


def _surs(textes):
    """Vecteurs d'un lot. Un passage trop long pour le moteur (caractères rares) est raccourci, puis abandonné à la recherche par
    mots : il ne bloque jamais les autres. Une vraie panne remonte telle quelle."""
    try:
        return MOTEUR.vecteurs(textes, 120)
    except httpx.HTTPStatusError as e:
        if e.response.status_code not in (400, 413):
            raise
    if len(textes) > 1:
        return np.vstack([_surs([t]) for t in textes])
    if len(textes[0]) < 200:
        return np.zeros((1, DIM), dtype=np.float32)     # note de sens nulle : jamais choisi par le sens
    return _surs([textes[0][:len(textes[0]) // 2]])


def empreinte(titre, texte):
    return hashlib.sha256((VERSION + "\0" + titre + "\0" + texte).encode("utf-8", "replace")).digest()


class Index:
    """Vecteurs d'un membre. La clé contient le fichier : deux documents identiques ont chacun les leurs."""

    def __init__(self, dossier, user, epargnes=tuple):
        self.epargnes = epargnes                        # fichiers présents mais non lus en ce moment : leurs vecteurs restent
        self.dossier = Path(dossier) / "rag_vectors"
        self.chemin = self.dossier / (hashlib.sha256(user.lower().encode()).hexdigest() + ".sqlite3")
        self.user = user

    def _ouvre(self):
        self.dossier.mkdir(parents=True, exist_ok=True)
        try:
            return self._base()
        except sqlite3.DatabaseError as e:
            if isinstance(e, sqlite3.OperationalError):
                raise                                   # occupé : ce n'est pas un fichier abîmé
            self.effacer()                              # index abîmé : il se recalcule, rien n'est perdu
            return self._base()

    def _base(self):
        c = sqlite3.connect(self.chemin, timeout=10, isolation_level=None)
        try:
            c.execute("PRAGMA secure_delete=ON")
            c.execute("CREATE TABLE IF NOT EXISTS v(file TEXT, h BLOB, vec BLOB, PRIMARY KEY(file,h)) WITHOUT ROWID")
            c.execute("CREATE TABLE IF NOT EXISTS m(k TEXT PRIMARY KEY, v TEXT)")
            c.execute("INSERT OR REPLACE INTO m VALUES('user',?)", (self.user,))
            c.execute("SELECT count(*) FROM v").fetchone()
        except BaseException:
            c.close()
            raise
        return c

    def lire(self, voulus):
        """Vecteurs connus parmi `voulus` {(file, h)} ; ceux qui n'y sont plus sont effacés."""
        c = self._ouvre()
        try:
            c.execute("BEGIN IMMEDIATE")
            tout = {(f, bytes(h)): b for f, h, b in c.execute("SELECT file,h,vec FROM v")}
            epargnes = self.epargnes()
            c.executemany("DELETE FROM v WHERE file=? AND h=?", [k for k in tout if k not in voulus and k[0] not in epargnes])
            c.execute("INSERT OR REPLACE INTO m VALUES('vu',?)", (str(int(time.time())),))
            c.execute("COMMIT")
        finally:
            c.close()
        return {k: np.frombuffer(b, dtype=np.float16).astype(np.float32) for k, b in tout.items() if k in voulus and len(b) == DIM * 2}

    def ajouter(self, cles, vecs):
        c = self._ouvre()
        try:
            c.executemany("INSERT OR REPLACE INTO v VALUES(?,?,?)", [(f, h, v.astype(np.float16).tobytes()) for (f, h), v in zip(cles, vecs)])
        finally:
            c.close()

    def effacer(self):
        for s in ("", "-journal", "-wal", "-shm"):
            try:
                os.remove(str(self.chemin) + s)
            except FileNotFoundError:
                pass


def _cles(passages):
    return [(p["file"], empreinte(p["title"], p["text"])) for p in passages]


class Fabrique:
    """Une file pour tout le serveur, un membre à la fois par petits lots : une grosse base ne bloque pas les autres."""

    def __init__(self):
        self.verrou = threading.Lock()
        self.reveil = threading.Event()
        self.file = {}                                  # chemin -> (index, relire)
        self.fil = None
        self.stores = {}                                # dossier -> store (ménage)
        self.bases = {}                                 # dossier -> base documentaire
        self.change = {}                                # (dossier, compte) -> (premier signal, dernier signal)
        self.plus_tard = {}                             # (dossier, compte) -> (quand, essais) : un fichier n'a pas pu être lu
        self.departs = []                               # dossiers dont les comptes restent à passer en revue (démarrage)
        self.menage = 0.0

    def demander(self, index, relire):
        with self.verrou:
            self.file[str(index.chemin)] = (index, relire)
            self._fil()
        self.reveil.set()

    def surveiller(self, dossier, store, base=None):
        d = str(dossier)
        with self.verrou:
            nouveau = base is not None and self.stores.get(d) is not store
            self.stores[d] = store
            if nouveau:
                self.bases[d] = base
                self.departs.append((d, time.monotonic() + DEPART))
                store.a_change = lambda user: self.signaler(d, user)
            self._fil()

    def signaler(self, dossier, user):
        """Le cloud de ce membre a changé. Appelé sous le verrou du cloud : on note, rien d'autre."""
        t = time.monotonic()
        k = (dossier, user)
        self.change[k] = (self.change.get(k, (t, t))[0], t)
        self.reveil.set()

    def preparer(self):
        """Bases à remettre à jour, une fois le calme revenu. Rend le délai avant le prochain passage."""
        while self.departs and self.departs[0][1] <= time.monotonic():
            d = self.departs.pop(0)[0]
            try:
                for user in self.stores[d].accounts_with("rag"):
                    self.signaler(d, user)
            except Exception as e:
                log.warning("revue des bases impossible (%s)", type(e).__name__)
        t = time.monotonic()
        for k in [k for k, (quand, n) in self.plus_tard.items() if quand <= t]:
            self.change.setdefault(k, (0, 0))
        for k, (debut, fin) in list(self.change.items()):
            if t - fin < CALME and t - debut < CALME_MAX:
                continue
            if self.change.get(k) != (debut, fin):
                continue
            self.change.pop(k, None)
            essai = self.plus_tard.pop(k, (0, 0))[1] if debut == 0 else 0
            self.plus_tard.pop(k, None)
            try:
                r = self.bases[k[0]].preparer(k[1])
                if r and r[0].epargnes() and essai < 5:   # un fichier n'a pas pu être lu : nouvel essai dans une minute, cinq fois au plus
                    self.plus_tard[k] = (time.monotonic() + 65, essai + 1)
                if r and actif():
                    index, passages, relire = r
                    cles = set(_cles(passages))
                    if cles and len(index.lire(cles)) < len(cles):
                        self.demander(index, relire)
                    elif not cles and not index.epargnes() and index.chemin.exists():
                        index.effacer()
            except Exception as e:                      # la base se relira de toute façon à la prochaine question
                log.warning("préparation d'une base reportée (%s)", type(e).__name__)
            break                                       # une base à la fois : le calcul des autres avance entre deux
        return 1 if self.change else 30

    def _fil(self):
        if self.fil is None or not self.fil.is_alive():
            self.fil = threading.Thread(target=self._boucle, daemon=True, name="rag-vecteurs")
            self.fil.start()

    def en_attente(self, index):
        with self.verrou:
            return str(index.chemin) in self.file

    def _boucle(self):
        attente = 1
        while True:
            self.reveil.wait(attente)
            self.reveil.clear()
            attente = self.preparer()
            if attente < 30 and not self.file:
                time.sleep(attente)                     # beaucoup de changements d'affilée : pas plus d'un passage par seconde
            while True:
                with self.verrou:
                    if not self.file:
                        break
                    nom, (index, relire) = next(iter(self.file.items()))
                if self.change:
                    self.preparer()
                try:
                    fini = self.tour(index, relire)
                except Exception as e:                  # moteur ou base indisponible : redemandé à la prochaine lecture
                    log.warning("vecteurs non calculés (%s)", type(e).__name__)
                    fini = True
                with self.verrou:
                    x = self.file.pop(nom, None)
                    if x and not fini:
                        self.file[nom] = x              # à la fin de la file : chacun son tour
            MOTEUR.repos()
            if time.monotonic() - self.menage > MENAGE:
                self.menage = time.monotonic()
                self.nettoyer()

    def tour(self, index, relire, lots=8):
        """Relit la base (droits et fichiers du moment), calcule quelques lots. Vrai si tout est fait."""
        passages = relire()
        if not passages and not index.epargnes():       # base vidée, ou compte supprimé entre-temps
            if index.chemin.exists():
                index.effacer()
            return True
        cles = _cles(passages)
        connus = index.lire(set(cles))
        manque = list({k: p for k, p in zip(cles, passages) if k not in connus}.items())
        for i in range(0, min(len(manque), lots * LOT), LOT):
            m = manque[i:i + LOT]
            index.ajouter([k for k, _ in m], _surs([p["title"] + "\n" + p["text"] for _, p in m]))
        return len(manque) <= lots * LOT

    def nettoyer(self):
        """Fichier supprimé ou jeté : ses vecteurs partent aussi, même si le membre ne rouvre jamais sa base."""
        for dossier, store in list(self.stores.items()):
            for chemin in glob.glob(os.path.join(dossier, "rag_vectors", "*.sqlite3")):
                try:
                    c = sqlite3.connect(chemin, timeout=5, isolation_level=None)
                    try:
                        c.execute("PRAGMA secure_delete=ON")
                        m = dict(c.execute("SELECT k,v FROM m"))
                        fichiers = [f for f, in c.execute("SELECT DISTINCT file FROM v")]
                        morts = [f for f in fichiers if not _present(store, m["user"], f)]
                        c.executemany("DELETE FROM v WHERE file=?", [(f,) for f in morts])
                    finally:
                        c.close()
                    if len(morts) == len(fichiers):
                        Index(dossier, m["user"]).effacer()
                except Exception as e:
                    log.warning("ménage des vecteurs reporté (%s)", type(e).__name__)


def _present(store, user, fid):
    from drive import DriveError
    try:
        with store._lock:
            return not store._in_trash(store._index(user), store.get(user, fid)["id"])
    except DriveError as e:
        if e.status == 404:
            return False
        raise


FABRIQUE = Fabrique()


def etat(index, passages, relire):
    """Avancement pour l'écran ; lance le calcul de ce qui manque."""
    if not actif() or not passages:
        return {"active": actif(), "done": 0, "total": 0}
    try:
        cles = set(_cles(passages))
        n = len(index.lire(cles))
        if n < len(cles):
            FABRIQUE.demander(index, relire)
        return {"active": True, "done": n, "total": len(cles)}
    except Exception as e:
        log.warning("index des vecteurs illisible (%s)", type(e).__name__)
        return {"active": False, "done": 0, "total": 0}


def chercher(index, passages, question, par_mots, relire):
    """(passages retenus, "sens+mots" | "partiel" | "mots"). `par_mots` : passages classés par la recherche par mots, avec leur
    indication `rare`. Le sens choisit d'abord ; les mots AJOUTENT ce qu'ils sont seuls à trouver (numéro, nom), sans rien enlever."""
    seul = [dict(p) for p in par_mots[:4]]
    if not actif() or not passages:
        return seul, "mots"
    try:
        cles = _cles(passages)
        connus = index.lire(set(cles))
        if len(connus) < len(set(cles)):
            FABRIQUE.demander(index, relire)
        if not connus:
            return seul, "mots"
        q = MOTEUR.vecteurs([question], 20)[0]
        notes = sorted(((float(connus[k] @ q), -i) for i, k in enumerate(cles) if k in connus), reverse=True)
        pris = [-i for s, i in notes[:PAR_SENS] if s >= MINI]
        complet = len(connus) == len(set(cles))
        place = {(p["file"], p["passage"]): i for i, p in enumerate(passages)}
        for p in ([p for p in par_mots if p.get("rare")][:PAR_MOTS] if complet else par_mots[:4]):
            i = place[(p["file"], p["passage"])]
            if i not in pris:
                pris.append(i)
        return [passages[i] for i in pris[:PAR_SENS + (PAR_MOTS if complet else 4)]], "sens+mots" if complet else "partiel"
    except Exception as e:
        log.warning("recherche par le sens indisponible (%s)", type(e).__name__)
        return seul, "mots"
