"""Comptes et droits de la version autonome : .rag/utilisateurs.json.
Chaque compte a un jeton (seule son empreinte est gardée), une liste de sous-dossiers, et le droit d'écrire ou non."""
import hashlib
import json
import os
import re
import secrets
import threading
from pathlib import Path, PurePosixPath

NOM = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}")


class Droits:
    def __init__(self, prive, racine):
        self.f, self.racine, self._v, self._t, self._l = Path(prive) / "utilisateurs.json", Path(racine).resolve(), {}, None, threading.Lock()

    def lire(self):
        """Relu dès que le fichier change : un droit retiré l'est tout de suite, sans redémarrer. Fichier illisible = plus personne."""
        with self._l:
            try:
                s = os.stat(self.f); t = (s.st_mtime_ns, s.st_size)
            except FileNotFoundError:
                return {}
            if t != self._t:
                try:
                    v = json.loads(self.f.read_text(encoding="utf-8"))
                    self._v = {u: x for u, x in v.items() if NOM.fullmatch(u) and u != "local" and isinstance(x, dict) and all(self._propre(d) == d for d in x.get("dossiers", []))}
                except (OSError, ValueError, AttributeError, TypeError):
                    self._v = {}
                self._t = t
            return self._v

    @staticmethod
    def _propre(d):
        p = PurePosixPath(str(d).strip().replace("\\", "/").strip("/"))
        if not p.parts or any(x in ("..", ".") or x.startswith(".") or ":" in x for x in p.parts):
            raise ValueError("Dossier invalide : %s" % d)
        return p.as_posix()

    def _ecrire(self, v):
        t = self.f.with_name("utilisateurs.%s.tmp" % secrets.token_hex(4))
        t.write_text(json.dumps(v, ensure_ascii=False, indent=1), encoding="utf-8")
        if os.name == "posix":
            os.chmod(t, 0o600)
        os.replace(t, self.f)

    def ajouter(self, nom, dossiers, ecrire=False):
        """Crée le compte, ou change ses droits et son jeton. Rend le jeton, montré une seule fois."""
        nom = nom.strip().lower()
        if not NOM.fullmatch(nom) or nom == "local":
            raise ValueError("Nom : lettres sans accent, chiffres, - et _, 32 au plus. « local » est réservé.")
        l = [self._propre(d) for d in dossiers if str(d).strip()]
        if not l:
            raise ValueError("Indiquez au moins un sous-dossier : --acces \"RH,Contrats\"")
        for d in l:
            if not self.racine.joinpath(*d.split("/")).is_dir():
                raise ValueError("Sous-dossier introuvable : %s" % d)
        jeton = secrets.token_urlsafe(24)
        self._ecrire({**self.lire(), nom: {"jeton": hashlib.sha256(jeton.encode()).hexdigest(), "dossiers": l, "ecrire": bool(ecrire)}})
        return jeton

    def retirer(self, nom):
        v = dict(self.lire())
        if v.pop(nom.strip().lower(), None) is None:
            raise ValueError("Compte inconnu : %s" % nom)
        self._ecrire(v)

    def compte(self, jeton):
        e, trouve = hashlib.sha256(jeton.encode()).hexdigest(), None
        for u, x in self.lire().items():
            if secrets.compare_digest(str(x.get("jeton", "")), e):
                trouve = u
        return trouve
