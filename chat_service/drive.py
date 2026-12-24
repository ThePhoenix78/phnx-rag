"""Adaptateur autonome : un simple dossier du disque remplace le Cloud de Phnx. Un seul utilisateur.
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
    def __init__(self, dossier, prive):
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
        return [x for x in sorted(p.iterdir()) if not x.name.startswith((".", "~$")) and not x.is_symlink() and x.resolve() != self.prive
                and x.resolve().is_relative_to(self.d) and (x.is_dir() or x.is_file())]

    def _chemin(self, i):
        p = self._ids.get(i)
        if p is None or not p.exists():
            raise DriveError(404, "Fichier introuvable")
        return p

    def list(self, user, i=RACINE):
        with self._lock:
            out = []
            for x in self._enfants(self._chemin(i)):
                try:
                    out.append(self._item(x))
                except OSError:                       # disparu entre-temps
                    pass
            return {"items": out}

    def get(self, user, i):
        with self._lock:
            return self._item(self._chemin(i))

    def blob_path(self, user, i):
        return str(self._chemin(i))

    def ensure_folder(self, user, key, name, parent=RACINE):
        return RACINE

    def auto_folder(self, user, key):
        return RACINE if self.d.is_dir() else None

    def accounts_with(self, key):
        return ["local"]

    def _index(self, user):
        return {}

    def _in_trash(self, idx, i):
        return False

    def _signale(self):
        if self.a_change:
            self.a_change("local")

    # --- écriture (page ou API « enregistrer », et copies de l'OCR)
    def add_file(self, user, name, parent, tmp):
        with self._lock:
            base = Path(Path(name).name); d = self._chemin(parent); p = d / base; n = 2
            while p.exists():
                p = d / ("%s (%d)%s" % (base.stem, n, base.suffix)); n += 1
            shutil.move(tmp, p); self._signale()
            return self._item(p)

    def replace_content(self, user, i, tmp):
        with self._lock:
            p = self._chemin(i); self._corbeille(p, copie=True); shutil.move(tmp, p); self._signale()
            return self._item(p)

    def update(self, user, i, name=None, parent=None):
        with self._lock:
            p = self._chemin(i); q = p.with_name(Path(name).name)
            if q.exists():
                raise DriveError(409, "Ce nom existe déjà")
            p.rename(q); self._signale()
            return self._item(q)

    def delete(self, user, i):
        with self._lock:
            self._corbeille(self._chemin(i)); self._signale()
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
