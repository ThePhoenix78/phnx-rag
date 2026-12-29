"""Base documentaire d'un membre : les fichiers du dossier « RAG » de son cloud, lus, découpés et gardés en mémoire."""
import hashlib
import json
import os
import secrets
import tempfile
import threading
import time
from collections import OrderedDict
from pathlib import Path

import rag_archive
import rag_extract
import rag_graph
import rag_ocr
import rag_plan
import rag_vector
from drive import DriveError, refuse_pending
from fastapi import HTTPException
from jsonstore import atomic_write_json, load_json
from rag_etat import etat
from rag_mots import comptes
from rag_requete import field

MAX_CHARS = 180_000            # caractères d'un document modifiable ici
RAG_KEY = "rag"
RAG_FOLDER = "RAG"
TEXT_EXT = {".md", ".txt"}
MAX_TOTAL = 20_000_000         # caractères par base : protège la mémoire du serveur. Aucune limite au nombre de documents
MAX_SAISIE = 5_000_000         # caractères des documents modifiables ici, par enregistrement
ALLEGE = 1_500_000             # au-delà, le texte des fichiers en lecture seule n'est plus envoyé à la page : sa longueur suffit
REESSAI = 60                   # secondes : une base où un fichier n'a pas pu être lu est relue ensuite
MAX_CACHE, MAX_BASES = 40_000_000, 25_000_000      # caractères gardés en mémoire ; les moins utilisés partent d'abord
cut = rag_plan.decouper            # même découpage pour les deux recherches


def cle_fichier(user, item):
    """Un fichier remplacé change de date ou de taille : son ancien texte ne sert plus."""
    return user, Path(item["name"]).suffix.lower(), item["id"], item.get("modified"), item.get("size")


def regrouper(docs):
    """Pour l'écran : une archive est une seule ligne, avec le nombre de ses documents. Elle se retire en entier."""
    sortie, archives = [], {}
    for d in docs:
        if not d.get("archive"):
            sortie.append(d)
            continue
        fichier = d["file"].partition("#")[0]
        ligne = archives.get(fichier)
        if ligne is None:
            ligne = archives[fichier] = {"title": d["archive"], "text": "", "file": fichier, "readonly": True, "modified": d["modified"], "chars": 0, "inside": 0}
            sortie.append(ligne)
        ligne["chars"] += len(d["text"])
        ligne["inside"] += 1
    return sortie


class Textes:
    """Textes gardés en mémoire pour ne pas relire les fichiers à chaque question. Rien sur le disque."""

    def __init__(self):
        self.verrou = threading.Lock()
        self.fichiers = OrderedDict()         # clé du fichier -> (texte, pages scannées)
        self.bases = OrderedDict()            # (dossier, compte) -> base prête : {"signe", "docs", "skipped", "morceaux", "comptes", "jusque"}
        self.rates = {}                       # (dossier, compte) -> fichiers présents mais non lus (abîmés, ou lecteur absent un instant) : leurs vecteurs sont gardés

    @staticmethod
    def _borner(memoire, taille, maxi):
        """Les moins utilisés partent d'abord. Appelé sous le verrou."""
        total = sum(map(taille, memoire.values()))
        while total > maxi and len(memoire) > 1:
            total -= taille(memoire.popitem(last=False)[1])

    def fichier(self, cle, lire):
        """Texte d'un fichier : gardé, ou lu maintenant par `lire`."""
        with self.verrou:
            deja = self.fichiers.get(cle)
            if deja is not None:
                self.fichiers.move_to_end(cle)
                return deja
        lu = lire()
        with self.verrou:
            self.fichiers[cle] = lu
            self._borner(self.fichiers, lambda x: len(x[0]), MAX_CACHE)
        return lu

    def base(self, compte, signe):
        """(documents, fichiers non lus) si la base gardée est encore la bonne, sinon None."""
        with self.verrou:
            base = self.bases.get(compte)
            if not base or base["signe"] != signe or time.monotonic() >= base["jusque"]:
                return None
            self.bases.move_to_end(compte)
            return [dict(d) for d in base["docs"]], list(base["skipped"])

    def ranger(self, user, compte, signe, docs, ignores, rates, utiles):
        """Garde la base lue. `signe` absent : elle n'est pas complète, la prochaine question la relira. `utiles` : fichiers toujours là."""
        etat().archives.garder(user, utiles)
        with self.verrou:
            self.rates[compte] = rates
            for cle in [cle for cle in self.fichiers if cle[0].lower() == user.lower() and cle not in utiles]:
                del self.fichiers[cle]                                     # fichier retiré ou remplacé : son texte part aussi
            if signe is None:
                self.bases.pop(compte, None)
                return
            self.bases[compte] = {"signe": signe, "docs": [dict(d) for d in docs], "skipped": list(ignores), "morceaux": None, "comptes": None,
                                  "jusque": time.monotonic() + REESSAI if rates else float("inf")}
            self.bases.move_to_end(compte)
            self._borner(self.bases, lambda base: sum(len(d["text"]) for d in base["docs"]), MAX_BASES)

    def passages(self, compte, signe):
        """(passages, mots comptés) déjà prêts pour cette version de la base, sinon None."""
        with self.verrou:
            base = self.bases.get(compte)
            if base and signe and base["signe"] == signe and base["morceaux"] is not None:
                return base["morceaux"], base["comptes"]
        return None

    def ranger_passages(self, compte, signe, morceaux, mots):
        with self.verrou:
            base = self.bases.get(compte)
            if base and signe and base["signe"] == signe:
                base.update(morceaux=morceaux, comptes=mots)

    def oublier(self, dossier, user):
        """Plus aucun texte de ce membre en mémoire."""
        etat().archives.garder(user)
        with self.verrou:
            self.bases.pop((str(dossier), user.lower()), None)
            self.rates.pop((str(dossier), user.lower()), None)
            for cle in [cle for cle in self.fichiers if cle[0].lower() == user.lower()]:
                del self.fichiers[cle]


class Library:
    """Base documentaire d'un membre. Avec un cloud (`store`), les documents SONT les fichiers .txt/.md du dossier
    « RAG » du cloud du membre (créé et retrouvé par le serveur) ; seules les consignes restent ici. Rien d'autre
    du cloud n'est lu."""

    def __init__(self, folder, lock, store=None):
        """`folder` : dossier des données ; `lock` : verrou partagé ; `store` : cloud des membres."""
        self.folder = Path(folder)
        self.lock = lock
        self.store = store
        if store is not None and rag_vector.actif():
            etat().fabrique.surveiller(self.folder, store, self)
            etat().batisseur.surveiller(self.folder, store)

    def _compte(self, user):
        return str(self.folder), user.lower()

    def index(self, user):
        """Vecteurs du membre."""
        return rag_vector.Index(self.folder, user, lambda: etat().textes.rates.get(self._compte(user), ()))

    def graphe(self, user):
        """Liens entre les noms, si l'option est allumée."""
        return rag_graph.Graphe(self.folder, user, lambda: etat().textes.rates.get(self._compte(user), ()))

    def passages(self, user):
        """Pour le calcul en arrière-plan : ne recrée jamais le dossier d'un compte supprimé."""
        if self.store is not None and self.store.auto_folder(user, RAG_KEY) is None:
            return []
        return self.prets(user, self.read(user))[0]

    def prets(self, user, base):
        """(passages, mots comptés) de la base lue : gardés tant qu'elle ne change pas."""
        compte, signe = self._compte(user), base.get("signe")
        deja = etat().textes.passages(compte, signe)
        if deja:
            return deja
        morceaux = cut(base["documents"])
        mots = comptes(morceaux)
        etat().textes.ranger_passages(compte, signe, morceaux, mots)
        return morceaux, mots

    def preparer(self, user):
        """En arrière-plan, après un changement du cloud : relit la base si elle a changé. Rend le `relire` à indexer, ou None."""
        folder = self.store.auto_folder(user, RAG_KEY)
        if folder is None:                       # pas de dossier RAG, ou dossier jeté : rien à garder
            etat().reponses.oublier(user)
            etat().textes.oublier(self.folder, user)
            for fichier in (self.index(user), self.graphe(user)):
                if fichier.chemin.exists():
                    fichier.effacer()
            return None
        meta = self._meta(user)
        if meta.get("documents") and not meta.get("cloud"):
            return None                          # ancienne base pas encore recopiée dans le Cloud : seulement quand le membre l'ouvre
        base = self.read(user)
        etat().reponses.version(user, base.get("signe"))
        morceaux, relire = self.prets(user, base)[0], lambda: self.passages(user)
        graphe = self.graphe(user)
        if not morceaux and graphe.chemin.exists() and not graphe.epargnes():
            graphe.effacer()
        rag_graph.etat(graphe, morceaux, relire)
        return (self.index(user), morceaux, relire)

    def status(self, user, base):
        """Base telle que l'écran la montre, avec l'avancement des préparations."""
        base = dict(base)
        morceaux = self.prets(user, base)[0]
        base.pop("signe", None)
        base["documents"] = regrouper(base["documents"])
        lourd = sum(len(d["text"]) for d in base["documents"]) > ALLEGE
        base["documents"] = [dict(d, chars=d.get("chars", len(d["text"])), text="" if lourd and d.get("readonly") else d["text"]) for d in base["documents"]]
        return dict(base, index=rag_vector.etat(self.index(user), morceaux, lambda: self.passages(user)),
                    graph=rag_graph.etat(self.graphe(user), morceaux, lambda: self.passages(user)))

    def path(self, user):
        digest = hashlib.sha256(user.lower().encode()).hexdigest()
        return self.folder / ("knowledge-" + digest + ".json")

    def _meta(self, user):
        return load_json(str(self.path(user)), lambda: {"version": "", "instructions": "", "documents": []}, dict)

    def rag_folder(self, user):
        """Dossier « RAG » du membre, créé au besoin."""
        return self.store.ensure_folder(user, RAG_KEY, RAG_FOLDER)

    def _write(self, user, folder, title, text, item_id=None):
        """Crée un document dans le cloud, ou remplace `item_id`."""
        name = title if Path(title).suffix.lower() in TEXT_EXT else title + ".md"
        fd, tmp = tempfile.mkstemp(suffix=".part", dir=self.store.tmp_dir)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(text.encode("utf-8"))
            if item_id:
                return self.store.replace_content(user, item_id, tmp)["id"]
            return self.store.add_file(user, name, folder, tmp)["id"]
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

    def _lister(self, user, folder):
        """Fichiers du dossier RAG et de ses sous-dossiers (8 niveaux, 5 000 dossiers), rangés par chemin."""
        fichiers, a_voir, vus = [], [(folder, "")], set()
        while a_voir and len(vus) < 5000:
            dossier, prefixe = a_voir.pop(0)
            if dossier in vus:
                continue
            vus.add(dossier)
            for item in self.store.list(user, dossier)["items"]:
                if item["type"] == "folder" and prefixe.count("/") < 8:
                    a_voir.append((item["id"], prefixe + item["name"] + "/"))
                elif item["type"] == "file" and not item.get("collect_pending"):
                    fichiers.append(dict(item, path=prefixe + item["name"], parent=dossier))
        return sorted(fichiers, key=lambda item: item["path"].lower())

    @staticmethod
    def _signature(folder, fichiers):
        """Change dès qu'un nom, une date ou une taille change dans le dossier."""
        return hashlib.sha256(json.dumps([folder] + [[f["id"], f["path"], f["parent"], f.get("modified"), f.get("size")] for f in fichiers]).encode()).hexdigest()

    def _lire_fichier(self, user, item):
        """(texte, pages scannées). Lève OSError, DriveError, UnicodeError ou Unreadable."""
        extension = Path(item["name"]).suffix.lower()
        chemin = self.store.blob_path(user, item["id"])
        if extension in rag_extract.EXT:
            return etat().textes.fichier(cle_fichier(user, item), lambda: (
                rag_extract.extract(chemin, item["name"]), rag_extract.scans(chemin, item["name"]) if extension == ".pdf" else []))
        with open(chemin, "rb") as f:
            return rag_extract.decode(f.read(4 * MAX_CHARS + 4)), []

    def _pages_scannees(self, user, item, scans, noms):
        """Pages sans texte d'un PDF : copie texte créée par l'OCR local à côté du PDF, avec CES pages seulement ; les autres viennent du PDF.
        Rend l'avancement à montrer, ou None si la copie existe déjà."""
        if (item["parent"], rag_ocr.ocr_name(item["name"]).lower()) in noms:
            return None
        travail = rag_ocr.queue(user, item, item["parent"], self.store.blob_path(user, item["id"]), self._ocr_write, scans)
        return {"file": item["id"], "name": item["path"], "state": travail["state"], "error": travail.get("error", ""), "pages": scans[:500]}

    def _archive(self, user, item):
        """Documents d'une archive lue sur place : (documents, avis), ou l'avancement si elle se lit encore. Lève Unreadable."""
        chemin = self.store.blob_path(user, item["id"])

        def fini():
            signal = getattr(self.store, "a_change", None)
            if signal:
                signal(user)                                   # la base se relit et ses vecteurs se calculent
        lu = etat().archives.demander(cle_fichier(user, item), chemin, item["name"], fini)
        if "state" in lu:
            return {"file": item["id"], "name": item["path"], "state": lu["state"], "error": "", "pages": [], "kind": "archive", "done": lu["done"]}
        docs = [{"title": rag_archive.titre(item["name"], nom), "text": texte, "archive": item["name"][:150], "modified": item.get("modified"), "readonly": True,
                 "file": "%s#%s" % (item["id"], hashlib.sha256(("%d/%s" % (n, nom)).encode()).hexdigest()[:16])} for n, nom, texte in lu["docs"]]
        return docs, lu["avis"]

    def _files(self, user, folder):
        """(documents, fichiers non lus, pages en cours d'OCR, signature ou None si la base n'est pas complète)."""
        fichiers = self._lister(user, folder)
        signe, compte = self._signature(folder, fichiers), self._compte(user)
        deja = etat().textes.base(compte, signe)               # rien n'a bougé dans le dossier : la base déjà lue est la bonne. Vérifié à CHAQUE lecture.
        if deja:
            return deja[0], deja[1], [], signe
        noms = {(f["parent"], f["name"].lower()) for f in fichiers}
        docs, ignores, ocr, total = [], [], [], 0
        complete, utiles, rates = True, set(), set()
        for item in fichiers:
            extension = Path(item["name"]).suffix.lower()
            office = extension in rag_extract.EXT
            if rag_archive.est_archive(item["name"]) and total < MAX_TOTAL:
                utiles.add(cle_fichier(user, item))
                try:
                    lu = self._archive(user, item)
                except (OSError, DriveError, rag_extract.Unreadable) as erreur:
                    complete = complete and not isinstance(erreur, (OSError, DriveError))
                    rates.add(item["id"])
                    ignores.append("%s (%s)" % (item["path"], erreur) if isinstance(erreur, rag_extract.Unreadable) else item["path"])
                    continue
                if isinstance(lu, dict):
                    rates.add(item["id"])                      # ses anciens vecteurs restent pendant la lecture
                    ocr.append(lu)
                    continue
                ignores += ["%s › %s" % (item["path"], avis) for avis in lu[1]]
                gardes = 0
                for doc in lu[0]:
                    if total + len(doc["text"]) > MAX_TOTAL:
                        ignores.append("%s › %d document(s) au-delà de la limite de la base" % (item["path"], len(lu[0]) - gardes))
                        break
                    total += len(doc["text"])
                    gardes += 1
                    docs.append(doc)
                continue
            if (extension not in TEXT_EXT and not office) or total >= MAX_TOTAL:
                ignores.append(item["path"])
                continue
            if office:
                utiles.add(cle_fichier(user, item))
            try:
                texte, scans = self._lire_fichier(user, item)
            except (OSError, UnicodeError, DriveError, rag_extract.Unreadable) as erreur:
                complete = complete and not isinstance(erreur, (OSError, DriveError))     # fichier occupé un instant : à relire la prochaine fois
                rates.add(item["id"])
                ignores.append(item["path"])
                continue
            if scans:
                avancement = self._pages_scannees(user, item, scans, noms)
                if avancement:
                    ocr.append(avancement)
                if len("".join(texte.split())) < 10:
                    continue
            texte = texte[:min(MAX_TOTAL - total, MAX_TOTAL if office else MAX_CHARS)]
            if not texte.strip():
                ignores.append(item["path"])
                continue
            total += len(texte)
            docs.append({"title": item["name"][:150], "text": texte, "file": item["id"], "modified": item.get("modified"), "readonly": office})
        complete = complete and not ocr
        etat().textes.ranger(user, compte, signe if complete else None, docs, ignores, rates, utiles)
        return docs, ignores, ocr, signe if complete else None

    def _ocr_write(self, user, parent, name, text):
        self._write(user, parent, name, text[:MAX_CHARS])

    def _migrate(self, user, meta):
        """Ancienne base (documents dans le JSON) : recopiés une fois dans le dossier RAG."""
        if not meta.get("documents") or meta.get("cloud"):
            return meta
        folder = self.rag_folder(user)
        for doc in meta["documents"]:
            self._write(user, folder, doc["title"], doc["text"])
        meta = dict(meta, documents=[], cloud=True)
        atomic_write_json(str(self.path(user)), meta)
        return meta

    def read(self, user, locked=False):
        """Base du membre, à jour : les droits et les fichiers sont revérifiés à chaque appel. `locked` : le verrou est déjà pris."""
        meta = self._meta(user)
        if self.store is None:
            return meta
        try:
            if locked:
                meta = self._migrate(user, meta)
            else:
                with self.lock:
                    meta = self._migrate(user, meta)
            folder = self.rag_folder(user)
            jete = self.store.auto_folder(user, RAG_KEY) is None        # dossier RAG à la corbeille : ses documents ne servent plus
            docs, skipped, ocr, signe = ([], [], [], None) if jete else self._files(user, folder)
        except DriveError as e:
            raise HTTPException(e.status, e.detail)
        stamp = json.dumps([meta.get("version"), [(d["file"], d["modified"]) for d in docs]])
        return {"version": hashlib.sha256(stamp.encode()).hexdigest()[:24], "instructions": meta.get("instructions", ""),
                "documents": [{k: d[k] for k in ("title", "text", "file", "readonly", "modified", "archive") if k in d} for d in docs],
                "skipped": skipped, "folder": folder, "ocr": ocr, "signe": signe}

    def save(self, user, data):
        """Enregistre les consignes et les documents envoyés par l'écran. 409 si la base a changé entre-temps."""
        instructions, checked = self._controler(data)
        with self.lock:
            current = self.read(user, locked=True)
            if current["version"] != data.get("version"):
                raise HTTPException(409, "La base a changé (peut-être depuis le cloud). Rechargez-la avant de modifier.")
            meta = dict(self._meta(user), version=secrets.token_hex(12), instructions=instructions)
            if self.store is None:
                meta["documents"] = checked
            else:
                try:
                    self._synchroniser(user, current, checked)
                except DriveError as e:
                    raise HTTPException(e.status, e.detail)
                meta.update(documents=[], cloud=True)
            atomic_write_json(str(self.path(user)), meta)
        return self.read(user)

    @staticmethod
    def _controler(data):
        """(consignes, documents) envoyés par l'écran, vérifiés."""
        instructions = field(data.get("instructions"), 4000, True)
        docs = data.get("documents")
        if not isinstance(docs, list):
            raise HTTPException(400, "Documents invalides.")
        checked = []
        for doc in docs:
            if not isinstance(doc, dict):
                raise HTTPException(400, "Document invalide.")
            if doc.get("readonly") and isinstance(doc.get("file"), str):
                checked.append({"title": field(doc.get("title"), 150), "text": "", "file": doc["file"][:64], "readonly": True})
                continue
            item = {"title": field(doc.get("title"), 150), "text": field(doc.get("text"), MAX_CHARS)}
            if isinstance(doc.get("file"), str) and doc["file"]:
                item["file"] = doc["file"][:64]
            checked.append(item)
        if sum(len(d["text"]) for d in checked) > MAX_SAISIE:
            raise HTTPException(413, "Trop de texte en une fois : déposez les fichiers dans le dossier RAG de votre cloud.")
        return instructions, checked

    def _synchroniser(self, user, current, checked):
        """Reporte dans le cloud ce que le membre a changé à l'écran : textes, titres, ajouts et retraits."""
        folder, old, kept = current["folder"], {d["file"]: d for d in regrouper(current["documents"])}, set()
        for doc in checked:
            fid = doc.get("file") if doc.get("file") in old else None
            if not fid:
                self._write(user, folder, doc["title"], doc["text"])
                continue
            kept.add(fid)
            if not old[fid].get("readonly") and old[fid]["text"] != doc["text"]:
                self._write(user, folder, doc["title"], doc["text"], fid)
            if old[fid]["title"] != doc["title"]:
                self.store.update(user, fid, name=doc["title"])
        for fid in old.keys() - kept:
            self.store.delete(user, fid)


def cloud_document(store, username, item_id):
    """Texte d'un fichier .txt ou .md du cloud du membre, pour l'ajouter à la base."""
    try:
        item = refuse_pending(store.get(username, item_id))
        title = item["name"]
        if item["type"] != "file" or Path(title).suffix.lower() not in {".md", ".txt"}:
            raise HTTPException(400, "Choisissez un fichier .txt ou .md.")
        if item.get("size", 0) > 4 * MAX_CHARS + 3:
            raise HTTPException(413, "Ce fichier dépasse la capacité de la base.")
        with open(store.blob_path(username, item_id), "rb") as f:
            raw = f.read(4 * MAX_CHARS + 4)
        text = field(raw.decode("utf-8-sig"), MAX_CHARS)
        return {"title": title[:150], "text": text}
    except DriveError as e:
        raise HTTPException(e.status, e.detail)
    except UnicodeError:
        raise HTTPException(400, "Ce document doit être encodé en UTF-8.")
    except FileNotFoundError:
        raise HTTPException(404, "Fichier introuvable.")
