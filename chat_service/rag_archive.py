"""Archives de la base documentaire : lues sur place, sans rien décompresser sur le disque.

Formats : .zip, .tar (aussi .tar.gz, .tar.bz2, .tar.xz), .gz, .bz2, .xz, et .zim (bibliothèques Kiwix) si le module `libzim` est installé.
Chaque document est ouvert en mémoire, lu, puis oublié avant le suivant. Tout se passe dans un processus à part, borné en mémoire et en
temps : une archive piégée ne touche ni le serveur, ni le disque. Les noms trouvés dans une archive ne servent jamais de chemin.

Lancé directement (`rag_archive.py chemin nom bornes depuis`), ce fichier EST ce processus : une ligne JSON par document.
"""
import json
import os
import re
import sys
import threading
import time
from collections import OrderedDict

EXT = (".zip", ".tar", ".tgz", ".tbz2", ".txz", ".gz", ".bz2", ".xz", ".zim")
LUS = {".pdf", ".docx", ".xlsx", ".xlsm", ".pptx", ".csv", ".txt", ".md", ".html", ".htm"}       # formats lus à l'intérieur
MAX_DOCS = int(os.environ.get("CHAT_RAG_ARCHIVE_DOCS") or 5000)      # documents par archive
MAX_CARACTERES = 20_000_000                                         # même limite que la base
MAX_MEMBRE, MAX_LU = 50 * 1024 ** 2, 4 * 1024 ** 3                  # octets : un document, puis toute l'archive
MAX_VUS = 2_000_000                                                 # entrées parcourues
DUREE, SILENCE = 1800, 120                                          # secondes : l'archive entière, puis un seul document
ATTENTE = 6                                                         # secondes : une petite archive est lue tout de suite, une grosse en arrière-plan
MAX_MEMOIRE = 40_000_000                                            # caractères gardés ; les archives les moins utilisées partent d'abord
MAX_AVIS = 40


def est_archive(nom):
    return nom.lower().endswith(EXT)


def titre(archive, interieur):
    """« archive.zip › dossier/fichier.pdf », en gardant la fin du chemin, qui nomme le document."""
    a = archive if len(archive) <= 50 else archive[:36] + "…" + archive[-13:]
    i = interieur if len(interieur) <= 95 else "…" + interieur[-94:]
    return a + " › " + i


# ---------------------------------------------------------------- dans le processus à part
class _Illisible(Exception):
    pass


def _borne(flux):
    b = flux.read(MAX_MEMBRE + 1)
    if len(b) > MAX_MEMBRE:
        raise _Illisible("document de plus de 50 Mo")
    return b


def _zip(chemin):
    import zipfile
    with zipfile.ZipFile(chemin) as z:
        def lire(i):
            if i.flag_bits & 1:
                raise _Illisible("protégé par mot de passe")
            with z.open(i) as f:
                return _borne(f)
        for i in z.infolist():
            if not i.is_dir():
                yield i.filename, lambda i=i: lire(i)


def _tar(chemin):
    import tarfile
    with tarfile.open(chemin, "r:*") as t:
        for m in t:
            if m.isfile():                       # ni lien, ni périphérique
                yield m.name, lambda m=m: _borne(t.extractfile(m))


def _seul(chemin, nom):
    """Un seul fichier compressé : « notes.txt.gz »."""
    import bz2
    import gzip
    import lzma
    ouvrir = {".gz": gzip.open, ".bz2": bz2.open, ".xz": lzma.open}[os.path.splitext(nom)[1].lower()]

    def lire():
        with ouvrir(chemin, "rb") as f:
            return _borne(f)
    yield os.path.splitext(nom)[0], lire


def _zim(chemin):
    """Bibliothèque Kiwix. Au-delà des limites, les documents pris sont répartis dans toute la bibliothèque, pas seulement au début."""
    from math import gcd
    try:
        from libzim.reader import Archive
    except ImportError:
        raise _Illisible("bibliothèque Kiwix : il manque le module « libzim »") from None
    a = Archive(chemin)
    n = a.all_entry_count
    entree = getattr(a, "get_entry_by_id", None) or a._get_entry_by_id      # nommée autrement avant libzim 4
    pas = max(1, int(n * 0.6180339887))
    while gcd(pas, n) != 1:
        pas += 1
    neuf, fiche = a.has_new_namespace_scheme, set(a.metadata_keys)       # la fiche de la bibliothèque (titre, auteur, date) n'est pas un document
    suffixes = {"text/html": ".html", "application/pdf": ".pdf", "text/plain": ".txt"}

    def lire(piece):
        if piece.size > MAX_MEMBRE:
            raise _Illisible("document de plus de 50 Mo")
        return bytes(piece.content)
    for k in range(n):
        e = entree(k * pas % n)
        if e.is_redirect:
            continue
        piece = e.get_item()
        suffixe = suffixes.get(piece.mimetype.partition(";")[0].strip())
        chemin_interne = e.path if neuf else e.path[2:]
        if suffixe and not (piece.mimetype.startswith("text/plain") and (e.path in fiche if neuf else e.path.startswith("M/"))):
            nom = (e.title or chemin_interne).strip() if suffixe == ".html" else chemin_interne
            yield nom if nom.lower().endswith(suffixe) else nom + suffixe, lambda p=piece: lire(p)


def _membres(chemin, nom):
    n = nom.lower()
    if n.endswith(".zim"):
        return _zim(chemin)
    if n.endswith(".zip"):
        return _zip(chemin)
    import tarfile
    if n.endswith((".gz", ".bz2", ".xz")) and ".tar." not in n:
        try:
            with tarfile.open(chemin, "r:*"):
                pass
        except tarfile.TarError:
            return _seul(chemin, nom)
    return _tar(chemin)


def page_web(code):
    """Texte d'une page web, avec ses titres et ses tableaux."""
    from html.parser import HTMLParser
    sortie, tait = [], [0]
    muets = {"script", "style", "template", "noscript", "nav", "svg", "math"}
    blocs = {"p", "div", "li", "tr", "br", "table", "ul", "ol", "dt", "dd", "blockquote", "section", "article", "pre", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "title"}

    class Page(HTMLParser):
        def handle_starttag(self, balise, attributs):
            tait[0] += balise in muets
            if not tait[0] and balise in blocs:
                sortie.append("\n" + ("#" * int(balise[1]) + " " if re.fullmatch("h[1-6]", balise) else "- " if balise == "li" else ""))
            elif not tait[0] and balise in ("td", "th"):
                sortie.append(" | ")

        def handle_endtag(self, balise):
            if balise in muets:
                tait[0] = max(0, tait[0] - 1)
            elif not tait[0] and balise in blocs:
                sortie.append("\n")

        def handle_data(self, donnees):
            if not tait[0]:
                sortie.append(re.sub(r"\s+", " ", donnees))
    page = Page(convert_charrefs=True)
    page.feed(code)
    page.close()
    lignes = (ligne.strip(" |\xa0") for ligne in "".join(sortie).split("\n"))
    return "\n".join(ligne for ligne in lignes if ligne and not re.fullmatch(r"[#\-\s]+", ligne))


def _texte(donnees, extension):
    """(texte, avis) d'un document gardé en mémoire."""
    import doc_lecture
    import rag_extract
    try:
        if extension in (".html", ".htm"):
            texte = page_web(doc_lecture.decoder(donnees)[0])
        elif extension in (".txt", ".md"):
            texte = doc_lecture.decoder(donnees)[0]
        else:
            lu = doc_lecture.lire(donnees, "x" + extension)
            texte = rag_extract.mettre_en_texte(lu)
            pages = lu["sans_texte"]
            if pages and len("".join(texte.split())) < 10:
                raise _Illisible("PDF scanné : sortez-le de l'archive pour qu'il soit lu par l'OCR")
            if pages:
                return texte, "%d page(s) scannée(s) non lue(s)" % len(pages)
        if len(texte) > rag_extract.MAX_OUT:
            return texte, "seulement les %d 000 premiers caractères" % (rag_extract.MAX_OUT // 1000)
        return texte, ""
    except doc_lecture.Illisible as e:
        raise _Illisible(str(e)) from None


def _travail(chemin, nom, bornes, depuis):
    canal = sys.stdout.buffer
    sys.stdout = sys.stderr                      # une bibliothèque bavarde ne doit pas casser l'échange

    def dire(**ligne):
        canal.write(json.dumps(ligne, ensure_ascii=False).encode("utf-8", "replace") + b"\n")
        canal.flush()
    import mimetypes

    import rag_extract
    mimetypes.knownfiles = []                    # openpyxl le consulte ; /etc est fermé sous Linux
    lu = 0
    try:
        for n, (interieur, lire) in enumerate(_membres(chemin, nom)):
            interieur = re.sub(r"[\x00-\x1f\x7f]", "", interieur.replace("\\", "/")).strip("/ ")
            fin = interieur.rsplit("/", 1)[-1]
            if n < depuis or not fin or fin.startswith((".", "~$")) or interieur.startswith("__MACOSX/"):
                continue
            if n >= MAX_VUS or lu > MAX_LU or not bornes["docs"]:
                return dire(fin="limite")
            extension = os.path.splitext(fin)[1].lower()
            if extension not in LUS:
                dire(n=n, autre=1)
                continue
            dire(n=n, nom=interieur)             # annoncé avant d'être ouvert : s'il bloque ce processus, on saura lequel sauter
            try:
                donnees = lire()
                lu += len(donnees)
                texte, avis = _texte(donnees, extension)
                del donnees
            except _Illisible as e:
                dire(n=n, erreur=str(e))
                continue
            except MemoryError:
                raise
            except Exception as e:  # noqa: BLE001
                dire(n=n, erreur="abîmé ou illisible (%s)" % type(e).__name__)
                continue
            texte = texte[:rag_extract.MAX_OUT]
            if not texte.strip():
                dire(n=n, erreur="aucun texte")
                continue
            if len(texte) > bornes["caracteres"]:
                return dire(fin="limite")
            bornes["caracteres"] -= len(texte)
            bornes["docs"] -= 1
            dire(n=n, texte=texte, avis=avis)
        dire(fin="complet")
    except _Illisible as e:
        dire(fin="erreur", erreur=str(e))
    except MemoryError:
        os._exit(3)
    except Exception as e:  # noqa: BLE001
        dire(fin="erreur", erreur="archive abîmée ou incomplète (%s)" % type(e).__name__)


# ---------------------------------------------------------------- côté serveur
def _lancer(chemin, arguments, prive):
    """Processus de lecture, sans secrets. (processus, groupe Windows)."""
    import shutil
    import subprocess

    import doc_lecture
    racine, moi = os.path.dirname(os.path.abspath(doc_lecture.__file__)), os.path.abspath(__file__)
    if os.name == "nt":
        from media_conversion import ResourceJob
        gardes = ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA")
        env = {k: v for k, v in os.environ.items() if k.upper() in gardes}
        env["PYTHONPATH"] = os.pathsep.join((racine, os.path.dirname(moi)))
        p = subprocess.Popen([sys.executable, "-X", "utf8", "-B", moi, chemin] + arguments, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        groupe = ResourceJob(doc_lecture.MEMOIRE, 2 if sys.prefix != sys.base_prefix else 1)       # un « venv » Windows lance deux processus
        groupe.attach(p)
        return p, groupe
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": "/nonexistent"}
    if doc_lecture.lire_isole.__module__ != "doc_lecture":            # sans prison Linux (macOS, ou réglage explicite) : bornes seulement
        import lecture_simple
        env["PYTHONPATH"] = os.pathsep.join((racine, os.path.dirname(moi)))
        return subprocess.Popen([sys.executable, "-X", "utf8", "-B", moi, chemin] + arguments, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, env=env, preexec_fn=lecture_simple._bornes, start_new_session=True), None
    for f in (os.path.join(racine, "doc_lecture.py"), os.path.join(racine, "pdf_engine.py"), moi, os.path.join(os.path.dirname(moi), "rag_extract.py")):
        shutil.copyfile(f, os.path.join(prive, os.path.basename(f)))
    ouverts = [p for p in (sys.executable, sys.prefix + "/pyvenv.cfg", sys.prefix + "/lib", prive, chemin) if os.path.exists(p)]
    return subprocess.Popen([sys.executable, "-I", os.path.join(racine, "analysis_jail.py")] + [x for p in ouverts for x in ("--read", p)]
                            + ["--cpu", "600", "--", sys.executable, "-I", os.path.join(prive, os.path.basename(moi)), chemin] + arguments,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, start_new_session=True), None


def _tuer(p):
    if os.name == "posix":
        import signal
        try:
            os.killpg(p.pid, signal.SIGKILL)
            return
        except OSError:
            pass
    p.kill()


def lire(chemin, nom, avance=lambda n: None):
    """{"docs": [(numéro, nom, texte)], "avis": [...]}. Lève rag_extract.Unreadable si rien ne peut être lu."""
    import tempfile

    import rag_extract
    chemin = os.path.abspath(chemin)
    docs, avis, autres, manques, depuis, arret = [], [], 0, 0, 0, None
    limite = time.monotonic() + DUREE

    def noter(texte):
        nonlocal manques
        manques += 1
        if len(avis) < MAX_AVIS:
            avis.append(texte)
    for _ in range(12):                                       # un document qui tue le lecteur est sauté : on reprend au suivant
        reste = {"docs": MAX_DOCS - len(docs), "caracteres": MAX_CARACTERES - sum(len(d[2]) for d in docs)}
        en_cours, fin, debut = None, None, depuis
        with tempfile.TemporaryDirectory(prefix="archive-") as prive:         # seulement le code du lecteur, sous Linux ; jamais les documents
            p, groupe = _lancer(chemin, ["x" + _suffixe(nom) if not nom.lower().endswith((".gz", ".bz2", ".xz")) else os.path.basename(nom), json.dumps(reste), str(depuis)], prive)
            vie = [time.monotonic()]
            stop = threading.Event()

            def surveiller():
                while not stop.wait(1):
                    if time.monotonic() - vie[0] > SILENCE or time.monotonic() > limite:
                        _tuer(p)
                        return
            threading.Thread(target=surveiller, daemon=True, name="rag-archive-garde").start()
            try:
                for ligne in p.stdout:
                    vie[0] = time.monotonic()
                    try:
                        x = json.loads(ligne)
                    except ValueError:
                        break
                    if "fin" in x:
                        fin = x
                        break
                    depuis = x["n"] + 1
                    if "autre" in x:
                        autres += 1
                    elif "nom" in x:
                        en_cours = x["nom"]
                    elif "erreur" in x:
                        noter("%s : %s" % (en_cours, x["erreur"]))
                        en_cours = None
                    elif "texte" in x:
                        docs.append((x["n"], en_cours, x["texte"]))
                        if x["avis"]:
                            noter("%s : %s" % (en_cours, x["avis"]))
                        en_cours = None
                        avance(len(docs))
            finally:
                stop.set()
                _tuer(p)
                p.wait()
                p.stdout.close()
                if groupe:
                    groupe.close()
        if fin or time.monotonic() > limite:
            arret = fin or {"fin": "limite"}
            break
        if en_cours is None and depuis > debut:               # arrêté entre deux documents (temps de calcul épuisé) : on reprend
            continue
        if en_cours is None:
            arret = {"fin": "erreur", "erreur": "lecture arrêtée (archive trop complexe, ou système sans protection)"}
            break
        noter("%s : trop long ou trop complexe à analyser" % en_cours)
    arret = arret or {"fin": "erreur", "erreur": "trop de documents bloquent la lecture"}
    if arret["fin"] == "erreur" and not docs:
        raise rag_extract.Unreadable(arret["erreur"])
    if manques > len(avis):
        avis.append("et %d autre(s) document(s) non lu(s) ou lus en partie" % (manques - len(avis)))
    if autres:
        avis.append("%d fichier(s) d'un format non pris en charge" % autres)
    if arret["fin"] != "complet":
        avis.insert(0, "lue en partie, %d document(s) : %s" % (len(docs), "limite atteinte" if arret["fin"] == "limite" else arret["erreur"]))
    if not docs:
        raise rag_extract.Unreadable(avis[0] if avis else "archive vide")
    return {"docs": docs, "avis": avis}


def _suffixe(nom):
    return next(e for e in sorted(EXT, key=len, reverse=True) if nom.lower().endswith(e))


class Archives:
    """Archives lues, gardées en mémoire. Une seule lecture à la fois pour tout le serveur ; les autres attendent leur tour."""

    def __init__(self):
        self.verrou, self.tour = threading.Lock(), threading.Lock()
        self.memoire = OrderedDict()             # clé -> (résultat ou erreur, quand)
        self.travaux = {}                        # clé -> {"lus", "fini", "commence"}

    def demander(self, cle, chemin, nom, fini, attente=None):
        """Résultat s'il est prêt, sinon l'avancement {"state", "done"} : la lecture continue en arrière-plan et appelle `fini()`."""
        with self.verrou:
            deja = self.memoire.get(cle)
            if deja and not (isinstance(deja[0], Exception) and time.monotonic() - deja[1] > 60):
                self.memoire.move_to_end(cle)
                if isinstance(deja[0], Exception):
                    raise deja[0]
                return deja[0]
            travail = self.travaux.get(cle)
            nouveau = travail is None
            if nouveau:
                travail = self.travaux[cle] = {"lus": 0, "fini": threading.Event(), "commence": False, "tard": False}
                threading.Thread(target=self._lire, args=(cle, chemin, nom, travail, fini), daemon=True, name="rag-archive").start()
        if nouveau and travail["fini"].wait(ATTENTE if attente is None else attente):
            with self.verrou:
                pret = self.memoire.get(cle)
            if pret:
                if isinstance(pret[0], Exception):
                    raise pret[0]
                return pret[0]
        travail["tard"] = True
        if travail["fini"].is_set() and cle in self.memoire:
            return self.demander(cle, chemin, nom, fini)
        return {"state": "running" if travail["commence"] else "queued", "done": travail["lus"]}

    def _lire(self, cle, chemin, nom, travail, fini):
        import rag_extract
        with self.tour:
            travail["commence"] = True
            try:
                resultat = lire(chemin, nom, lambda n: travail.update(lus=n))
            except rag_extract.Unreadable as e:
                resultat = e
            except Exception as e:  # noqa: BLE001
                resultat = rag_extract.Unreadable("lecture impossible (%s)" % type(e).__name__)
        with self.verrou:
            if cle in self.travaux:              # sinon : fichier retiré pendant la lecture, rien à garder
                self.memoire[cle] = (resultat, time.monotonic())
                poids = lambda r: 0 if isinstance(r[0], Exception) else sum(len(d[2]) for d in r[0]["docs"])      # noqa: E731
                total = sum(map(poids, self.memoire.values()))
                while total > MAX_MEMOIRE and len(self.memoire) > 1:
                    total -= poids(self.memoire.popitem(last=False)[1])
            self.travaux.pop(cle, None)
        travail["fini"].set()
        if travail["tard"] and fini:
            fini()

    def garder(self, user, utiles=()):
        """Oublie les archives de ce membre qui ne sont plus dans sa base."""
        with self.verrou:
            for memoire in (self.memoire, self.travaux):
                for cle in [c for c in memoire if c[0].lower() == user.lower() and c not in utiles]:
                    del memoire[cle]


if __name__ == "__main__":
    ici = os.path.dirname(os.path.abspath(__file__))
    for dossier in (os.path.dirname(ici), ici):
        if dossier not in sys.path:
            sys.path.insert(0, dossier)
    if os.name == "posix":
        import resource

        import doc_lecture
        try:
            resource.setrlimit(resource.RLIMIT_AS, (2 * doc_lecture.MEMOIRE,) * 2)       # une bibliothèque Kiwix est projetée en mémoire
        except (ValueError, OSError):
            pass
    _travail(sys.argv[1], sys.argv[2], json.loads(sys.argv[3]), int(sys.argv[4]))
