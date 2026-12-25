"""Adaptateur autonome : un simple dossier du disque remplace le Cloud de Phnx.
Compte « local » : tout le dossier. Autres comptes (droits.py) : seulement leurs sous-dossiers, relus à chaque appel.
Remplacez cette classe pour brancher le moteur sur un autre stockage : ce sont les seules méthodes qu'il utilise.
Un fichier retiré par le moteur est déplacé dans « .rag/corbeille », jamais effacé."""
import hashlib
import os
import shutil
import threading
import time
from pathlib import Path


class DriveError(Exception):
    def __init__(self, status, detail, payload=None):
        super().__init__(detail); self.status, self.detail, self.payload = status, detail, payload


def refuse_pending(item):
    return item


RACINE = "racine"


class FolderStore:
    def __init__(self, dossier, prive, droits=None):
        self.droits = droits
        self.d, self.prive = Path(dossier).resolve(), Path(prive).resolve()
        if not self.d.is_dir():
            raise SystemExit("Dossier introuvable : %s" % self.d)
        self.tmp_dir = str(self.prive / "tmp"); os.makedirs(self.tmp_dir, exist_ok=True)
        self._lock, self.a_change, self._ids = threading.RLock(), None, {RACINE: self.d}

    # --- lecture
    def _id(self, p):
        i = ("d_" if p.is_dir() else "f_") + hashlib.sha256(p.relative_to(self.d).as_posix().encode()).hexdigest()[:20]
        self._ids[i] = p
        return i

    def _item(self, p):
        s = p.stat(); dossier = p.is_dir()
        return {"id": self._id(p), "type": "folder" if dossier else "file", "name": p.name, "size": 0 if dossier else s.st_size,
                "modified": s.st_mtime_ns / 1e9, "parent": RACINE if p.parent == self.d else self._id(p.parent)}

    def _enfants(self, p):
        # jamais les fichiers cachés, le dossier privé du moteur, ni un lien ou une jonction (ils pourraient sortir du dossier)
        return [x for x in sorted(p.iterdir()) if not x.name.startswith((".", "~$")) and not x.is_symlink() and x.name.lower() != self.prive.name.lower()
                and x.resolve() == p.resolve() / x.name and (x.is_dir() or x.is_file())]

    def _acces(self, user):
        """None = tout ; sinon la liste de ses dossiers (vide = plus aucun droit)."""
        if user == "local" or self.droits is None:
            return None
        return [self.d.joinpath(*x.split("/")) for x in (self.droits.lire().get(user) or {}).get("dossiers", [])]

    def _voit(self, user, p):
        a = self._acces(user)
        return a is None or any(p == d or d in p.parents or p.is_dir() and p in d.parents for d in a)

    def _chemin(self, user, i):
        p = self._ids.get(i)
        if p is None or not p.exists() or p.resolve() != p or not self._voit(user, p):
            raise DriveError(404, "Fichier introuvable")              # même réponse : interdit ou inexistant
        return p

    def _ecrit(self, user, p, name=""):
        """Écrire : compte « local », ou droit d'écriture ET élément dans un de ses dossiers. Exception : la copie texte d'un PDF qu'il voit."""
        a = self._acces(user)
        if a is None:
            return
        dedans = any(p == d or d in p.parents for d in a)
        if not dedans or not (name.endswith(" (OCR).txt") or self.droits.lire()[user].get("ecrire")):
            raise DriveError(403, "Vous pouvez lire ces documents, pas les modifier.")

    def list(self, user, i=RACINE):
        with self._lock:
            out = []
            for x in self._enfants(self._chemin(user, i)):
                if not self._voit(user, x):
                    continue
                try:
                    out.append(self._item(x))
                except OSError:                       # disparu entre-temps
                    pass
            return {"items": out}

    def get(self, user, i):
        with self._lock:
            return self._item(self._chemin(user, i))

    def blob_path(self, user, i):
        return str(self._chemin(user, i))

    def ensure_folder(self, user, key, name, parent=RACINE):
        a = self._acces(user)
        return RACINE if a is None else next((self._id(d) for d in a if d.is_dir()), RACINE)      # nouveau document : dans son premier dossier

    def auto_folder(self, user, key):
        a = self._acces(user)
        return RACINE if self.d.is_dir() and (a is None or a) else None                          # sans droit : base vide, vecteurs effacés

    def accounts_with(self, key):
        return ["local"] + sorted(self.droits.lire() if self.droits else [])

    def _index(self, user):
        return {}

    def _in_trash(self, idx, i):
        return False

    def _signale(self):
        if self.a_change:
            for u in self.accounts_with("rag"):
                self.a_change(u)

    # --- écriture (page ou API « enregistrer », et copies de l'OCR)
    def add_file(self, user, name, parent, tmp):
        with self._lock:
            base = Path(Path(name).name); d = self._chemin(user, parent); self._ecrit(user, d, base.name); p = d / base; n = 2
            if p.exists() and base.name.endswith(" (OCR).txt"):       # un autre compte vient de faire lire le même PDF
                os.remove(tmp)
                return self._item(p)
            while p.exists():
                p = d / ("%s (%d)%s" % (base.stem, n, base.suffix)); n += 1
            shutil.move(tmp, p); self._signale()
            return self._item(p)

    def replace_content(self, user, i, tmp):
        with self._lock:
            p = self._chemin(user, i); self._ecrit(user, p); self._corbeille(p, copie=True); shutil.move(tmp, p); self._signale()
            return self._item(p)

    def update(self, user, i, name=None, parent=None):
        with self._lock:
            p = self._chemin(user, i); self._ecrit(user, p); q = p.with_name(Path(name).name)
            if q.exists():
                raise DriveError(409, "Ce nom existe déjà")
            p.rename(q); self._signale()
            return self._item(q)

    def delete(self, user, i):
        with self._lock:
            p = self._chemin(user, i); self._ecrit(user, p); self._corbeille(p); self._signale()
            return 1

    def _corbeille(self, p, copie=False):
        c = self.prive / "corbeille"; c.mkdir(parents=True, exist_ok=True)
        (shutil.copy2 if copie else shutil.move)(str(p), str(c / ("%d-%s" % (time.time_ns(), p.name))))

    # --- surveillance du dossier : remplace le signal du Cloud
    def surveiller(self, secondes=5):
        def signe():
            return sorted((str(x), x.stat().st_mtime_ns, x.stat().st_size) for x in self.d.rglob("*")
                          if x.is_file() and self.prive not in x.parents)

        def boucle():
            avant = None
            while True:
                try:
                    s = signe()
                    if avant is not None and s != avant:
                        self._signale()
                    avant = s
                except OSError:
                    pass
                time.sleep(secondes)
        threading.Thread(target=boucle, daemon=True, name="rag-dossier").start()
