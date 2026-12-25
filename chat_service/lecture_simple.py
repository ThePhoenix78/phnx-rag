"""Lecture des documents sans la prison Linux (Landlock) : macOS, ou Linux ancien avec RAG_LECTURE_SIMPLE=1.
Processus séparé, sans secrets, temps et mémoire bornés ; mais il garde vos droits sur le disque : moins sûr face à un document piégé."""
import json
import os
import subprocess
import sys

import doc_lecture as L


def _bornes():
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (L.DELAI, L.DELAI))
    try:
        resource.setrlimit(resource.RLIMIT_AS, (2 * L.MEMOIRE, 2 * L.MEMOIRE))
    except (ValueError, OSError):                 # macOS n'applique pas toujours cette limite
        pass


def lire(chemin, nom=None):
    ext = os.path.splitext(nom or chemin)[1].lower()
    try:
        p = subprocess.run([sys.executable, "-X", "utf8", os.path.join(os.path.dirname(os.path.abspath(L.__file__)), "doc_lecture.py"), os.path.abspath(chemin), "x" + ext],
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=L.DELAI + 10, preexec_fn=_bornes, start_new_session=True,
                           env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": "/nonexistent"})
        r = json.loads(p.stdout)
    except subprocess.TimeoutExpired:
        raise L.Illisible("Lecture trop longue : arrêtée.") from None
    except ValueError:
        raise L.Illisible("Lecture arrêtée : document trop long ou trop complexe à analyser.") from None
    if r.get("erreur"):
        raise L.Illisible(r["erreur"])
    return r


def installer():
    """Vrai si la lecture simple est utilisée."""
    if os.name == "posix" and (sys.platform == "darwin" or os.environ.get("RAG_LECTURE_SIMPLE") == "1"):
        L.lire_isole = lire
        return True
    return False
