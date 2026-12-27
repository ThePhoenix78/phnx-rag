"""Client du service de conversion LibreOffice (réglage CHAT_LO_URL) pour le cloud et l'assistant IA.

Le service est local et protege par sa cle (X-LO-Key, fichier service.key). Les resultats sont gardes dans un cache
(dossier lo_cache, nom = empreinte du contenu + format cible) : un meme document n'est converti qu'une fois, quel que
soit le membre ; le cache est purge (3 jours, 1 Go) a l'ecriture. Ici : aucune regle d'acces — c'est l'appelant qui
verifie que le membre a le droit de lire le fichier.
"""
import asyncio
import threading
import hashlib
import logging
import os
import secrets
import shutil
import time
from typing import Dict, Optional

import httpx

logger = logging.getLogger("chat.lo")

LO_URL = os.environ.get("CHAT_LO_URL", "http://127.0.0.1:40721")
LO_KEY_FILE = os.environ.get("CHAT_LO_KEY_FILE", "")
LO_MAX = 200 * 1024 ** 2
CACHE_TTL = 3 * 24 * 3600
CACHE_MAX_BYTES = 1024 ** 3
WAIT_MAX = 330                      # le service tranche a 120 s ; marge pour la file d'attente

WRITER = {"doc", "docx", "docm", "dot", "dotx", "odt", "ott", "rtf", "wpd", "wps"}
CALC = {"xls", "xlsx", "xlsm", "xlsb", "xlt", "xltx", "ods", "ots", "csv"}
IMPRESS = {"ppt", "pptx", "pptm", "pps", "ppsx", "pot", "potx", "odp", "otp"}
OTHER = {"pub"}
LO_ALL = WRITER | CALC | IMPRESS | OTHER
# Fichiers que LibreOffice convertit en PDF avec une meilleure fidelite que l'outil des editeurs
PDF_EXTS = (WRITER | CALC | IMPRESS) - {"txt"}
# Anciens formats : convertibles en format moderne (menu « Convertir en .docx/.xlsx/.pptx »)
MODERN_OF = {"doc": "docx", "dot": "docx", "wpd": "docx", "wps": "docx", "xls": "xlsx", "xlt": "xlsx", "xlsb": "xlsx",
             "ppt": "pptx", "pps": "pptx", "pot": "pptx"}
# Formats que les editeurs du navigateur ne savent pas ouvrir et qu'on previsualise en PDF
PREVIEW_ONLY = {"wpd", "wps", "pub", "xlsb", "dot", "dotx", "ott", "ots", "otp", "xlt", "xltx", "pot", "potx", "pps", "ppsx", "pptm"}

_locks: Dict[str, asyncio.Lock] = {}
_slots = asyncio.Semaphore(4)
_last_prune = [0.0]


class LoError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def family(ext: str) -> Optional[str]:
    ext = ext.lower().lstrip(".")
    for name, group in (("writer", WRITER), ("calc", CALC), ("impress", IMPRESS), ("other", OTHER)):
        if ext in group:
            return name
    return None


def modern_target(ext: str) -> Optional[str]:
    return MODERN_OF.get(ext.lower().lstrip("."))


def key() -> Optional[str]:
    try:
        with open(LO_KEY_FILE, "r", encoding="utf-8") as f:
            k = f.read().strip()
        return k if len(k) >= 32 else None
    except OSError:
        return None


def cache_dir() -> str:
    from storage import chat_storage
    path = os.path.join(chat_storage.base_dir, "lo_cache")
    os.makedirs(path, exist_ok=True)
    return path


def file_digest(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for piece in iter(lambda: f.read(1024 * 1024), b""):
            h.update(piece)
    return h.hexdigest()


def prune_cache() -> None:
    now = time.time()
    if now - _last_prune[0] < 600:
        return
    _last_prune[0] = now
    try:
        entries = []
        for n in os.listdir(cache_dir()):
            p = os.path.join(cache_dir(), n)
            st = os.stat(p)
            entries.append((st.st_mtime, st.st_size, p))
        entries.sort()
        total = sum(e[1] for e in entries)
        for mtime, size, p in entries:
            if now - mtime > CACHE_TTL or total > CACHE_MAX_BYTES:
                try:
                    os.remove(p)
                    total -= size
                except OSError:
                    pass
    except OSError:
        pass


def _detail(res) -> str:
    try:
        d = res.json().get("detail")
    except ValueError:
        d = None
    return d if isinstance(d, str) else f"Erreur du service de conversion ({res.status_code})"


async def convert(src: str, name: str, to: str, cache_key: Optional[str] = None) -> str:
    """Convertit le fichier `src` (nom d'origine `name`, pour l'extension) vers `to` (pdf, docx, xlsx, pptx, png).
    Renvoie le chemin du resultat DANS LE CACHE (a copier, jamais a deplacer ni supprimer). Leve LoError."""
    ext = os.path.splitext(name)[1].lower().lstrip(".")
    if ext not in LO_ALL:
        raise LoError(400, "Format non pris en charge par LibreOffice")
    if os.path.getsize(src) > LO_MAX:
        raise LoError(413, "Fichier trop volumineux pour la conversion (200 Mo au plus)")
    k = key()
    if not k:
        raise LoError(503, "La conversion LibreOffice n'est pas disponible sur ce serveur")
    digest = cache_key or await asyncio.to_thread(file_digest, src)
    ck = hashlib.sha256(f"{digest}|{ext}|{to}".encode()).hexdigest()[:40]
    out = os.path.join(cache_dir(), f"{ck}.{to}")
    lock = _locks.setdefault(ck, asyncio.Lock())
    try:
        async with lock:
            if os.path.isfile(out) and os.path.getsize(out) > 0:
                os.utime(out, None)
                return out
            async with _slots:
                await _run(src, name, to, k, out)
            prune_cache()
            return out
    finally:
        if not lock.locked():
            _locks.pop(ck, None)


async def _run(src: str, name: str, to: str, k: str, out: str) -> None:
    headers = {"X-LO-Key": k}

    async def chunks():
        f = await asyncio.to_thread(open, src, "rb")
        try:
            while True:
                piece = await asyncio.to_thread(f.read, 1024 * 1024)
                if not piece:
                    return
                yield piece
        finally:
            await asyncio.to_thread(f.close)
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            res = await client.post(f"{LO_URL}/jobs", params={"name": name, "to": to}, content=chunks(),
                                    headers={**headers, "Content-Type": "application/octet-stream"})
            if res.status_code != 200:
                raise LoError(503 if res.status_code in (403, 503) else (res.status_code if res.status_code in (400, 413) else 502), _detail(res))
            job = res.json()["job"]
            started = time.time()
            while True:
                if time.time() - started > WAIT_MAX:
                    raise LoError(504, "La conversion a pris trop de temps")
                await asyncio.sleep(0.4 if time.time() - started < 10 else 1.5)
                st = await client.get(f"{LO_URL}/jobs/{job}", headers=headers, timeout=20)
                if st.status_code != 200:
                    raise LoError(502, _detail(st))
                data = st.json()
                if data.get("status") == "completed":
                    break
                if data.get("status") == "error":
                    raise LoError(422, data.get("error") or "Conversion impossible")
            tmp = out + f".{secrets.token_hex(4)}.part"
            try:
                async with client.stream("GET", f"{LO_URL}/jobs/{job}/result", headers=headers, timeout=300) as got:
                    if got.status_code != 200:
                        raise LoError(502, "Résultat de la conversion introuvable")
                    f = await asyncio.to_thread(open, tmp, "wb")
                    try:
                        async for piece in got.aiter_bytes():
                            await asyncio.to_thread(f.write, piece)
                    finally:
                        await asyncio.to_thread(f.close)
                if not os.path.getsize(tmp):
                    raise LoError(422, "Conversion vide")
                os.replace(tmp, out)
            finally:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            try:
                await client.delete(f"{LO_URL}/jobs/{job}", headers=headers, timeout=10)
            except httpx.HTTPError:
                pass
    except httpx.HTTPError as e:
        logger.warning("Service LibreOffice injoignable : %r", e)
        raise LoError(503, "Le service de conversion LibreOffice est momentanément indisponible")


async def convert_to_copy(src: str, name: str, to: str, dest_dir: str, cache_key: Optional[str] = None) -> str:
    """Comme convert() mais renvoie une COPIE dans dest_dir (que l'appelant peut deplacer, par ex. drive_store.add_file)."""
    cached = await convert(src, name, to, cache_key)
    copy = os.path.join(dest_dir, f"lo_{secrets.token_hex(10)}.{to}")
    await asyncio.to_thread(shutil.copyfile, cached, copy)
    return copy


# Worker synchrone du RAG, sans partager les verrous asyncio du serveur.
_word_reader = threading.BoundedSemaphore(2)


def read_word_copy(src, dest):
    if not _word_reader.acquire(timeout=5):
        raise LoError(503, "Conversion occupée")
    try:
        k = key()
        if not k or os.path.getsize(src) > LO_MAX:
            raise LoError(503, "Conversion impossible")
        asyncio.run(_run(src, "lecture.doc", "docx", k, dest))
    finally:
        _word_reader.release()
