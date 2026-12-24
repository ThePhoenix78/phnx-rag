"""OCR automatique des PDF scannés du dossier RAG (service local Unlimited-OCR, port 40711).

Un PDF sans texte est envoyé au service OCR ; le texte reconnu est écrit à côté de lui sous
« <nom> (OCR).txt », que la base documentaire lit ensuite comme un document ordinaire.
Une lecture à la fois pour tout le serveur, 3 en attente par membre, 30 en attente au total ;
un échec n'est pas retenté tant que le PDF n'a pas changé.
"""
import json
import os
import re
import threading
import time

import httpx

OCR_URL = os.environ.get("CHAT_OCR_URL", "http://127.0.0.1:40711").rstrip("/")
OCR_KEY_FILE = os.environ.get("CHAT_OCR_KEY_FILE", r"H:\unlimited_ocr\service.key")
MAX_BYTES = 50 * 1024 * 1024
MAX_TEXT = 8 * 1024 * 1024
MAX_SECONDS = 30 * 60
PER_USER = 3
MAX_QUEUE = 30
KEEP = 3600                      # état gardé 1 h après la fin

_jobs = {}                       # (user, file, modified) -> état
_lock = threading.Lock()
_wake = threading.Event()
_worker = None


def ocr_name(pdf_name):
    stem = pdf_name[:-4] if pdf_name.lower().endswith(".pdf") else pdf_name
    return stem + " (OCR).txt"


def _key():
    try:
        with open(OCR_KEY_FILE, "r", encoding="utf-8") as f:
            k = f.read().strip()
        return k if len(k) >= 32 else None
    except OSError:
        return None


def state(user, file_id, modified):
    with _lock:
        job = _jobs.get((user, file_id, modified))
        return dict(job) if job else None


def queue(user, item, parent, blob, write, pages=None):
    """Ajoute un PDF scanné à la file. `write(user, parent, name, text)` crée la copie texte."""
    key = (user, item["id"], item.get("modified"))
    with _lock:
        now = time.time()
        for k in [k for k, v in _jobs.items() if v.get("ended") and now - v["ended"] > KEEP]:
            _jobs.pop(k, None)
        if key in _jobs:
            return dict(_jobs[key])
        waiting = [v for v in _jobs.values() if v["state"] in ("queued", "running")]
        if len(waiting) >= MAX_QUEUE or sum(1 for v in waiting if v["user"] == user) >= PER_USER:
            return {"state": "waiting"}           # file pleine : réessayé à la prochaine lecture de la base
        _jobs[key] = {"user": user, "state": "queued", "name": item["name"], "parent": parent,
                      "blob": blob, "write": write, "pages": list(pages or []), "created": now}
        _start()
        _wake.set()
        return dict(_jobs[key])


def _start():
    global _worker
    if _worker is None or not _worker.is_alive():
        _worker = threading.Thread(target=_loop, name="rag-ocr", daemon=True)
        _worker.start()


def _loop():
    while True:
        with _lock:
            todo = next(((k, v) for k, v in sorted(_jobs.items(), key=lambda kv: kv[1]["created"])
                         if v["state"] == "queued"), None)
            if todo:
                todo[1]["state"] = "running"
        if not todo:
            _wake.clear()
            if not _wake.wait(300):
                return
            continue
        key, job = todo
        try:
            text = _ocr(job["blob"], job["name"], job["pages"])
            job["write"](job["user"], job["parent"], ocr_name(job["name"]), text)
            result = {"state": "done"}
        except Exception as e:                    # une erreur n'arrête jamais la file
            result = {"state": "error", "error": str(e)[:200] if isinstance(e, ValueError)
                      else "Lecture OCR impossible."}
        with _lock:
            job.update(result, ended=time.time())
            for k in ("blob", "write"):
                job.pop(k, None)


def compose(pages, wanted):
    """Texte de la copie : pages lues avec leur confiance, et la liste franche de celles qui restent inconnues."""
    out, lost = [], []
    seen = {p.get("page"): p for p in pages if isinstance(p, dict)}
    for n in wanted or sorted(k for k in seen if isinstance(k, int)):
        p = seen.get(n) or {"etat": "erreur"}
        if p["etat"] in ("lu", "douteux"):
            c = p.get("confiance")
            note = "confiance %d %%" % c if isinstance(c, (int, float)) else "confiance inconnue"
            out.append("=== Page %d (lue par OCR, %s%s%s) ===\n%s" % (n, note, " : à vérifier" if p["etat"] == "douteux" else "", ", fin de page manquante" if p.get("tronque") else "", str(p.get("texte") or "").strip()))
        elif p["etat"] in ("illisible", "rien", "erreur"):
            lost.append(n)
    if not out:
        raise ValueError("Aucun texte lisible dans les pages scannées de ce PDF.")
    if lost:
        out.insert(0, "Pages scannées illisibles ou non lues, contenu inconnu : " + ", ".join(map(str, lost)) + ".")
    return "\n\n".join(out)


def _ocr(path, name, pages=None):
    key = _key()
    if not key:
        raise ValueError("Le service OCR local n'est pas configuré.")
    if os.path.islink(path) or not 0 < os.path.getsize(path) <= MAX_BYTES:
        raise ValueError("PDF de plus de 50 Mo : non lu.")
    deadline = time.monotonic() + MAX_SECONDS

    def left():
        rest = deadline - time.monotonic()
        if rest <= 0:
            raise ValueError("La lecture OCR a dépassé 30 minutes.")
        return min(120, rest)

    remote = None
    with httpx.Client(trust_env=False, follow_redirects=False, headers={"X-OCR-Key": key}) as client:
        try:
            with open(path, "rb") as f:
                res = client.post(OCR_URL + "/jobs", params={"name": "document.pdf", "output": "json", **({"pages": ",".join(map(str, pages))} if pages else {})},
                                  content=f.read(), timeout=left())
            if res.status_code != 200:
                raise ValueError("Le service OCR local est occupé ou indisponible.")
            remote = res.json().get("job")
            if not isinstance(remote, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", remote):
                remote = None
                raise ValueError("Réponse invalide du service OCR.")
            while True:
                st = client.get(OCR_URL + "/jobs/" + remote, timeout=left()).json().get("status")
                if st == "completed":
                    break
                if st == "error":
                    raise ValueError("La reconnaissance du texte a échoué.")
                if st not in ("queued", "processing", "running"):
                    raise ValueError("État OCR inconnu.")
                time.sleep(2)
                left()
            out = bytearray()
            with client.stream("GET", OCR_URL + "/jobs/" + remote + "/result", timeout=left()) as r:
                if r.status_code != 200:
                    raise ValueError("Résultat OCR indisponible.")
                for block in r.iter_bytes():
                    out += block
                    if len(out) > MAX_TEXT:
                        break
            if len(out) > MAX_TEXT:
                raise ValueError("Résultat OCR trop volumineux.")
            return compose(json.loads(out)["pages"], pages)
        except (httpx.HTTPError, KeyError, TypeError, AttributeError):
            raise ValueError("Le service OCR local est momentanément indisponible.") from None
        finally:
            if remote:
                try:
                    client.delete(OCR_URL + "/jobs/" + remote, timeout=5)
                except httpx.HTTPError:
                    pass
