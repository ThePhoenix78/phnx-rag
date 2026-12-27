"""Recherche par le sens (BGE-M3, licence MIT) et second tri (bge-reranker-v2-m3, licence Apache 2.0), entièrement locaux.

- Moteur : llama-server sur une petite carte graphique si elle a de la place (trois fois plus rapide), sinon processeur ; boucle locale, port et clé tirés au hasard ; lancé à la demande, arrêté après
  5 min sans travail, tué avec le chat (Job Windows).
- Vecteurs : un fichier SQLite par membre, dans rag_vectors/. Aucun texte dedans : une empreinte du passage et ses nombres.
  Effacés dès que le passage disparaît (à chaque lecture, et au ménage horaire).
- Second tri : même principe, avec moins de passages sur processeur. Facultatif.
- Toute panne = recherche par mots seule : `chercher` ne lève jamais. PHNX_RAG_VECTORS=0 coupe tout.
"""
import glob
import hashlib
import json
import logging
import os
import re
import shutil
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

import rag_plan
from rag_etat import etat as etat_partage

log = logging.getLogger("rag_vector")
ICI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELE = os.environ.get("CHAT_RAG_MODEL") or os.path.join(ICI, "modeles", "bge-m3-q8_0.gguf")
LLAMA = os.environ.get("CHAT_RAG_LLAMA", "")
TRI = os.environ.get("CHAT_RAG_TRI") or os.path.join(ICI, "modeles", "bge-reranker-v2-m3-Q8_0.gguf")
CARTE = os.environ.get("CHAT_RAG_CARTE", "auto")          # second tri : auto, processeur, ou identifiant d'une carte
VERROU_GPU = os.environ.get("CHAT_RAG_VERROU_GPU", "")
CARTE_LIBRE = 2000                     # Mio libres demandés (le second tri en prend environ 550)
VERSION = "bge-m3-q8:cls:structure:3"      # change si le modèle ou le découpage change : tout est recalculé
DIM = 1024
LOT = 4                                # une question n'attend jamais derrière plus d'un petit lot
REPOS = 300
MINI = 0.40                            # en dessous, le passage n'a rien à voir
PAR_SENS, PAR_MOTS = 4, 2             # sans second tri
CANDIDATS = {"carte": 12, "processeur": 8}       # passages relus par le second tri ; au-delà de 12 : plus lent, pas meilleur (mesuré)
RENDUS = {"simple": 6, "reference": 6, "complexe": 8, "large": 12, "comparaison": 12}
_r = re.fullmatch(r"(\d{1,2}),(\d{1,2}),(\d{1,2})", os.environ.get("CHAT_RAG_SOURCES", "").replace(" ", ""))
if _r and all(1 <= int(x) <= 30 for x in _r.groups()):           # facultatif : passages donnés au modèle, « simple,complexe,liste »
    RENDUS.update(zip(("simple", "complexe", "large"), map(int, _r.groups())), reference=int(_r[1]))
ECART = 6.0                            # un passage bien moins pertinent que le meilleur n'aide pas la réponse
DUREE_TRI = 25                         # secondes
MENAGE = 3600
DEPART = 60                            # au démarrage du chat : laisser LibreOffice et le reste se lancer
CALME, CALME_MAX = 3, 60                 # après un changement du cloud : on attend 3 s de calme, 60 s au plus


def actif():
    """La recherche par le sens est allumée et son modèle est là."""
    return os.environ.get("PHNX_RAG_VECTORS", "1") != "0" and os.path.exists(MODELE)


def _exe():
    """Programme llama-server : réglage, sinon dossier llama.cpp à côté du programme, sinon PATH."""
    if LLAMA:
        return LLAMA
    c = sorted(p for p in glob.glob(os.path.join(ICI, "llama.cpp", "**", "llama-server*"), recursive=True) if p.endswith(("llama-server", "llama-server.exe")))
    exe = c[-1] if c else shutil.which("llama-server")
    if not exe:
        raise OSError("llama-server introuvable")
    return exe


def tri_actif():
    """Le second tri est allumé et son modèle est là."""
    return actif() and os.environ.get("PHNX_RAG_TRI", "1") != "0" and os.path.exists(TRI)


def carte():
    """La plus petite carte NVIDIA qui a assez de place, ou None (processeur). Jamais pendant un banc ou une génération."""
    if CARTE == "processeur" or os.path.exists(VERROU_GPU):
        return None
    if CARTE != "auto":
        return CARTE
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=uuid,memory.free,memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        l = [(int(t), u) for u, f, t in (x.split(", ") for x in r.stdout.strip().splitlines()) if int(f) >= CARTE_LIBRE]
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return min(l)[1] if l else None


class Moteur:
    """Un modèle dans son propre programme : lancé à la première demande, arrêté quand il ne sert plus."""

    def __init__(self):
        self.verrou = threading.Lock()
        self.p = self.job = self.url = self.cle = self.sur = None
        self.en_cours, self.dernier, self.echec = 0, 0.0, 0.0

    OPTIONS = ("--embedding", "--pooling", "cls")

    def _modele(self):
        return MODELE

    force = False

    def _sur(self):
        return None if self.force else carte()

    def _essai(self, url):
        return len(self._appel(url, ["essai"], 5)) == 1

    def _arret(self):
        """Tue le programme. Appelé sous le verrou."""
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
        """Démarre sur la carte si possible, sinon une fois sur le processeur."""
        try:
            self._demarrer()
        except OSError:
            if CARTE != "auto" or self.sur is None:
                raise
            self.force = True                          # la carte n'a pas pu : une fois sur le processeur
            try:
                self._demarrer()
            finally:
                self.force = False

    def _rendre(self):
        """Un banc ou une génération vient de réserver les cartes : on la rend ; relancé sur le processeur."""
        if self.sur and self.url and os.path.exists(VERROU_GPU):
            self.arreter()

    def _demarrer(self):
        racine = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if racine not in sys.path:
            sys.path.insert(0, racine)
        from media_conversion import ResourceJob
        self._arret()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.cle = secrets.token_urlsafe(24)
        self.sur = self._sur()
        env = dict(os.environ, CUDA_VISIBLE_DEVICES=self.sur or "-1", LLAMA_API_KEY=self.cle)
        self.p = subprocess.Popen(
            [_exe(), "-m", self._modele(), *self.OPTIONS, "-c", "8192", "-b", "2048", "-ub", "2048", "-np", "4",
             "-ngl", "99" if self.sur else "0", "-t", "6", "--host", "127.0.0.1", "--port", str(port)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
        self.job = ResourceJob((4 if self.sur else 3) * 1024 ** 3)
        self.job.attach(self.p)
        url, fin = "http://127.0.0.1:%d" % port, time.monotonic() + 45
        while time.monotonic() < fin:
            if self.p.poll() is not None:
                break
            try:
                if self._essai(url):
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
        """Un vecteur par texte, de longueur 1."""
        self._rendre()
        return self._demande(textes, delai)

    def _demande(self, quoi, delai):
        """Lance le programme au besoin, puis lui envoie la demande. Une panne récente n'est pas réessayée avant une minute."""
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
            return self._appel(url, quoi, delai)
        finally:
            with self.verrou:
                self.en_cours -= 1
                self.dernier = time.monotonic()

    def repos(self):
        """Arrête le programme après REPOS secondes sans travail."""
        with self.verrou:
            if self.p and not self.en_cours and time.monotonic() - self.dernier > REPOS:
                self._arret()


class Trieur(Moteur):
    """Second tri : lit ensemble la question et chaque passage, donc juge bien mieux qu'une distance entre vecteurs."""
    OPTIONS = ("--reranking",)

    def _modele(self):
        return TRI

    def _essai(self, url):
        return len(self._appel(url, ("essai", ["essai"]), 5)) == 1

    def _appel(self, url, quoi, delai):
        question, textes = quoi
        with httpx.Client(timeout=delai, trust_env=False) as c:
            r = c.post(url + "/v1/rerank", json={"query": question[:1500], "documents": textes}, headers={"Authorization": "Bearer " + self.cle})
        r.raise_for_status()
        out = [None] * len(textes)
        for x in r.json()["results"]:
            out[x["index"]] = float(x["relevance_score"])
        if any(v is None or not np.isfinite(v) for v in out):
            raise ValueError("notes inattendues")
        return out

    def noter(self, question, textes, delai=30):
        """Une note par texte : plus elle est haute, mieux il répond à la question."""
        self._rendre()
        try:
            return self._demande((question, textes), delai)
        except httpx.HTTPStatusError:                  # passage trop dense pour le moteur : début de chaque passage seulement
            return self._demande((question[:500], [t[:900] for t in textes]), delai)

    def budget(self):
        """Nombre de passages à relire, selon la vitesse de la machine."""
        return CANDIDATS["carte" if (self.sur if self.url else carte()) else "processeur"]


def _surs(textes):
    """Vecteurs d'un lot. Un passage trop long pour le moteur (caractères rares) est raccourci, puis abandonné à la recherche par
    mots : il ne bloque jamais les autres. Une vraie panne remonte telle quelle."""
    try:
        return etat_partage().vecteurs.vecteurs(textes, 120)
    except httpx.HTTPStatusError as e:
        if e.response.status_code not in (400, 413):
            raise
    if len(textes) > 1:
        return np.vstack([_surs([t]) for t in textes])
    if len(textes[0]) < 200:
        return np.zeros((1, DIM), dtype=np.float32)     # note de sens nulle : jamais choisi par le sens
    return _surs([textes[0][:len(textes[0]) // 2]])


def empreinte(titre, texte):
    """Identifie un passage sans garder son texte."""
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
            for essai in range(20):
                try:
                    os.remove(str(self.chemin) + s)
                    break
                except FileNotFoundError:
                    break
                except PermissionError:                # lu à cet instant par un autre fil (Windows) : on attend qu'il finisse
                    if essai == 19:
                        raise
                    time.sleep(0.1)


def _cles(passages):
    return [(p["file"], empreinte(p["title"], rag_plan.contenu(p))) for p in passages]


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
        """Met une base dans la file de calcul. `relire` rend ses passages du moment."""
        with self.verrou:
            self.file[str(index.chemin)] = (index, relire)
            self._fil()
        self.reveil.set()

    def surveiller(self, dossier, store, base=None):
        """Prépare les bases de ce dossier dès que leur cloud change."""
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
            etat_partage().vecteurs.repos()
            etat_partage().tri.repos()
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
            index.ajouter([k for k, _ in m], _surs([rag_plan.contenu(p) for _, p in m]))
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
    """Le fichier est encore dans le cloud, hors corbeille."""
    from drive import DriveError
    try:
        with store._lock:
            return not store._in_trash(store._index(user), store.get(user, fid)["id"])
    except DriveError as e:
        if e.status == 404:
            return False
        raise


def etat(index, passages, relire):
    """Avancement pour l'écran ; lance le calcul de ce qui manque."""
    if not actif() or not passages:
        return {"active": actif(), "done": 0, "total": 0}
    try:
        cles = set(_cles(passages))
        n = len(index.lire(cles))
        if n < len(cles):
            etat_partage().fabrique.demander(index, relire)
        return {"active": True, "done": n, "total": len(cles)}
    except Exception as e:
        log.warning("index des vecteurs illisible (%s)", type(e).__name__)
        return {"active": False, "done": 0, "total": 0}


def _sans_tri(par_sens, par_mots, genre):
    """Choix sans second tri : le sens d'abord ; les mots AJOUTENT ce qu'ils sont seuls à trouver (numéro, nom), sans rien enlever."""
    choisis, une_requete = [], len(par_sens) == 1
    for sens, mots in zip(par_sens, par_mots):
        combien = (8 if genre == "large" else PAR_SENS) if une_requete else 3
        if sens:
            seuls = [i for i, rare in mots if rare and i not in sens[:combien]]
            lot = sens[:combien] + seuls[:PAR_MOTS if une_requete else 1]
        else:
            lot = [i for i, _ in mots[:combien]]
        choisis += [i for i in lot if i not in choisis]
    return choisis[:RENDUS[genre] + 1]


def chercher(index, passages, plan, par_mots, relire):
    """Rend (choix, mode, infos). `par_mots` : pour chaque requête du plan, [(indice du passage, mot rare ?)] du meilleur au moins bon.
    choix : [(indice, note du second tri ou None)]. mode : « sens+mots+tri », « sens+mots », « partiel » ou « mots ». Ne lève jamais."""
    genre, requetes, infos = plan["genre"], plan["requetes"], {}
    debut = time.monotonic()
    par_sens, mode = _par_le_sens(index, passages, requetes, relire)
    infos["ms_sens"] = round((time.monotonic() - debut) * 1000)
    if mode == "partiel":                          # vecteurs incomplets : les mots comptent autant
        par_mots = [[(i, True) for i, _ in mots[:4]] + mots[4:] for mots in par_mots]
    par_sens = [rag_plan.uniques(sens, passages) for sens in par_sens]                # un texte présent dans plusieurs documents ne prend qu'une place
    par_mots = [[x for x in mots if x[0] in gardes] for mots in par_mots for gardes in [set(rag_plan.uniques([i for i, _ in mots], passages))]]
    if tri_actif() and passages and any(par_sens + par_mots):
        debut = time.monotonic()
        try:
            notes = _second_tri(passages, requetes, par_sens, par_mots, genre, debut + DUREE_TRI)
            infos.update(ms_tri=round((time.monotonic() - debut) * 1000), relus=sum(map(len, notes)))
            return _choisir(notes, genre, passages), mode + "+tri", infos
        except Exception as e:
            log.warning("second tri indisponible (%s)", type(e).__name__)
    return [(i, None) for i in rag_plan.uniques(_sans_tri(par_sens, par_mots, genre), passages)], mode, infos


def _par_le_sens(index, passages, requetes, relire):
    """Pour chaque requête, les 24 passages les plus proches par le sens. Rend (listes, mode)."""
    aucun = [[] for _ in requetes]
    if not actif() or not passages:
        return aucun, "mots"
    try:
        cles = _cles(passages)
        connus = index.lire(set(cles))
        complet = len(connus) == len(set(cles))
        if not complet:
            etat_partage().fabrique.demander(index, relire)
        if not connus:
            return aucun, "mots"
        rangs = [i for i, cle in enumerate(cles) if cle in connus]
        matrice = np.stack([connus[cles[i]] for i in rangs])
        listes = []
        for vecteur in etat_partage().vecteurs.vecteurs(requetes, 20):
            proximites = matrice @ vecteur
            listes.append([rangs[j] for j in np.argsort(-proximites, kind="stable")[:24] if proximites[j] >= MINI])
        return listes, "sens+mots" if complet else "partiel"
    except Exception as e:
        log.warning("recherche par le sens indisponible (%s)", type(e).__name__)
        return aucun, "mots"


def _second_tri(passages, requetes, par_sens, par_mots, genre, limite):
    """Notes de chaque requête : [{indice du passage: note}]. Lève TimeoutError après `limite` : la réponse se fera sans second tri."""
    tri = etat_partage().tri
    part = max(5, tri.budget() // len(requetes)) if genre != "large" else tri.budget() * 3 // 2
    notes = []
    for requete, sens, mots in zip(requetes, par_sens, par_mots):
        a_relire = rag_plan.uniques(dict.fromkeys(sens[:part * 2 // 3] + [i for i, _ in mots]), passages)[:part]      # deux tiers par le sens, le reste par les mots
        reste = limite - time.monotonic()
        if a_relire and reste < 1:
            raise TimeoutError
        notes.append(dict(zip(a_relire, tri.noter(requete, [rag_plan.contenu(passages[i]) for i in a_relire], reste))) if a_relire else {})
    return notes


def _choisir(notes, genre, passages):
    """Meilleurs passages de chaque requête, à tour de rôle, sans ceux qui sont très loin derrière le meilleur de leur requête."""
    listes, sommet = [], max((note for par_passage in notes for note in par_passage.values()), default=0)
    for par_passage in notes:
        classes = sorted(par_passage.items(), key=lambda x: -x[1])
        listes.append([x for x in classes if x[1] >= max(classes[0][1] - ECART, sommet - 1.5 * ECART)])
    choisis = {}
    for rang in range(max(map(len, listes), default=0)):
        for classes in listes:
            if rang < len(classes) and len(choisis) < RENDUS[genre] and rag_plan.uniques([classes[rang][0]], passages, choisis) and classes[rang][0] not in choisis:
                indice, note = classes[rang]
                choisis[indice] = note
    return list(choisis.items())
