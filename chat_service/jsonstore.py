"""Persistance JSON robuste pour le service Chat application.

- Ecritures atomiques (fichier temporaire + os.replace) : un crash pendant l'ecriture
  ne peut plus tronquer ni effacer un fichier de donnees.
- Ecriture differee dans un thread dedie : la boucle asyncio ne touche plus le disque,
  et les rafales d'ecritures sur un meme fichier sont regroupees en une seule.
"""

import atexit
import base64
import json
import logging
import os
import secrets
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger("ChatJsonStore")

# --------------------------------------------------------------------------- #
# Chiffrement au repos (AES-256-GCM) des fichiers de messages
# --------------------------------------------------------------------------- #
# La cle est rangee hors du disque des donnees (par defaut dans le profil de l'utilisateur) :
# une copie ou un vol du dossier des donnees seul ne permet pas de lire les messages.
ENCRYPTED_MAGIC = b"CHATENC1"
_AAD = b"chat-application/json/v1"


class EncryptedDataError(RuntimeError):
    """Fichier chiffre illisible (cle absente ou differente) : jamais mis de cote ni ecrase."""


class _AtRestCipher:
    def __init__(self, key: bytes):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        self._aead = AESGCM(key)

    def encrypt(self, data: bytes) -> bytes:
        nonce = secrets.token_bytes(12)
        return ENCRYPTED_MAGIC + nonce + self._aead.encrypt(nonce, data, _AAD)

    def decrypt(self, blob: bytes) -> bytes:
        body = blob[len(ENCRYPTED_MAGIC):]
        return self._aead.decrypt(body[:12], body[12:], _AAD)


_cipher: Optional[_AtRestCipher] = None
_encrypted_dirs: List[str] = []


def default_key_file() -> str:
    root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(root, "ChatApplication", "storage.key")


def configure_encryption(directories: List[str], key_file: Optional[str] = None) -> Optional[str]:
    """Active le chiffrement des fichiers JSON situes dans `directories`. Retourne le chemin de la cle,
    ou None si le chiffrement est desactive (CHAT_STORAGE_ENCRYPTION=0)."""
    global _cipher, _encrypted_dirs
    if os.environ.get("CHAT_STORAGE_ENCRYPTION", "1") == "0":
        _cipher, _encrypted_dirs = None, []
        return None
    key_file = key_file or os.environ.get("CHAT_STORAGE_KEY_FILE") or default_key_file()
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as f:
            key = base64.b64decode(f.read().strip())
        if len(key) != 32:
            raise EncryptedDataError(f"Cle de chiffrement invalide : {key_file}")
    else:
        # Une nouvelle cle ne doit jamais remplacer une cle perdue : des fichiers deja chiffres
        # resteraient illisibles et seraient ecrases.
        for folder in directories:
            for name in (os.listdir(folder) if os.path.isdir(folder) else []):
                if name.endswith(".json") and is_encrypted_file(os.path.join(folder, name)):
                    raise EncryptedDataError(
                        f"Messages chiffres trouves dans {folder} mais cle introuvable ({key_file}). "
                        "Restaurez le fichier de cle avant de demarrer le serveur.")
        key = secrets.token_bytes(32)
        os.makedirs(os.path.dirname(key_file), exist_ok=True)
        atomic_write_text(key_file, base64.b64encode(key).decode("ascii"))
        logger.warning(f"[JsonStore] Nouvelle cle de chiffrement des messages creee : {key_file} (a sauvegarder !)")
    _cipher = _AtRestCipher(key)
    # Les dossiers s'ajoutent a ceux deja chiffres (plusieurs stockages dans un meme processus)
    _encrypted_dirs = sorted(set(_encrypted_dirs) | {os.path.normcase(os.path.abspath(d)) for d in directories})
    return key_file


def is_encrypted_file(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(len(ENCRYPTED_MAGIC)) == ENCRYPTED_MAGIC
    except OSError:
        return False


def _should_encrypt(path: str) -> bool:
    if _cipher is None:
        return False
    folder = os.path.normcase(os.path.dirname(os.path.abspath(path)))
    return folder in _encrypted_dirs


def atomic_write_bytes(path: str, data: bytes) -> None:
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    _replace_with_retry(tmp, path)


def _replace_with_retry(tmp: str, path: str) -> None:
    last_error: Optional[BaseException] = None
    for attempt in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as e:
            last_error = e
            time.sleep(0.05 * (attempt + 1))
    try:
        os.remove(tmp)
    except OSError:
        pass
    raise last_error  # type: ignore[misc]


def atomic_write_text(path: str, text: str) -> None:
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    last_error: Optional[BaseException] = None
    for attempt in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as e:
            # Windows : fichier cible momentanement ouvert (antivirus, sauvegarde, editeur)
            last_error = e
            time.sleep(0.05 * (attempt + 1))
    try:
        os.remove(tmp)
    except OSError:
        pass
    raise last_error  # type: ignore[misc]


def atomic_write_json(path: str, data: Any, indent: Optional[int] = None) -> None:
    if indent:
        text = json.dumps(data, ensure_ascii=False, indent=indent)
    else:
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if _should_encrypt(path):
        atomic_write_bytes(path, _cipher.encrypt(text.encode("utf-8")))
    else:
        atomic_write_text(path, text)


def lire_octets(path: str, attente: float = 2.0) -> bytes:
    """Lecture qui ne confond pas « absent » et « en cours de remplacement » : une absence n'est crue qu'apres 7 essais
    (~40 ms), un fichier occupe est reessaye 2 s puis l'erreur est transmise."""
    fin, pause, absent = time.monotonic() + attente, 0.002, 0
    while True:
        try:
            with open(path, "rb") as f:
                return f.read()
        except FileNotFoundError:
            absent += 1
            if absent >= 7:
                raise
        except OSError:
            if time.monotonic() >= fin:
                raise
        time.sleep(pause)
        pause = min(pause * 2, 0.02 if absent else 0.05)


def load_json(path: str, default_factory: Callable[[], Any], expected_type: Optional[type] = None) -> Any:
    """Charge un fichier JSON. Un fichier illisible est mis de cote, jamais ecrase en silence."""
    try:
        raw = lire_octets(path)
    except FileNotFoundError:
        return default_factory()
    if raw.startswith(ENCRYPTED_MAGIC):
        if _cipher is None:
            raise EncryptedDataError(f"{path} est chiffre mais aucune cle n'est configuree")
        try:
            raw = _cipher.decrypt(raw)
        except Exception:
            raise EncryptedDataError(f"{path} : dechiffrement impossible (cle differente ?)")
    try:
        data = json.loads(raw.decode("utf-8-sig"))
        if expected_type is not None and not isinstance(data, expected_type):
            raise ValueError(f"type inattendu {type(data).__name__}")
        return data
    except Exception as e:
        quarantine = f"{path}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}"
        try:
            os.replace(path, quarantine)
            logger.error(f"[JsonStore] Fichier illisible {path} ({e}) : mis de cote dans {quarantine}")
        except OSError:
            logger.error(f"[JsonStore] Fichier illisible {path} ({e}) et impossible a mettre de cote")
        return default_factory()


class JsonPersister:
    """Ecrit les fichiers JSON en arriere-plan en regroupant les ecritures rapprochees."""

    def __init__(self, delay: float = 0.1, name: str = "chat-json-persister"):
        self._delay = delay
        self._pending: Dict[str, Tuple[Callable[[], Any], Optional[int], Optional[Callable[[], None]]]] = {}
        self._cond = threading.Condition()
        self._write_lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._thread.start()
        atexit.register(self.flush)

    def schedule(self, path: str, snapshot: Callable[[], Any], indent: Optional[int] = None,
                 after_write: Optional[Callable[[], None]] = None) -> None:
        """Programme l'ecriture de `path`. `snapshot` est appele au moment de l'ecriture."""
        with self._cond:
            self._pending[path] = (snapshot, indent, after_write)
            self._cond.notify()

    def flush(self) -> None:
        """Ecrit immediatement tout ce qui est en attente (arret du serveur, tests)."""
        self._drain()

    def _run(self) -> None:
        while True:
            with self._cond:
                while not self._pending:
                    self._cond.wait()
            time.sleep(self._delay)
            if self._drain():
                time.sleep(1.0)

    def _drain(self) -> bool:
        """Retourne True si au moins une ecriture a echoue (elle sera retentee)."""
        with self._write_lock:
            with self._cond:
                batch, self._pending = self._pending, {}
            failed = {}
            for path, (snapshot, indent, after_write) in batch.items():
                try:
                    atomic_write_json(path, snapshot(), indent)
                except Exception as e:
                    logger.error(f"[JsonStore] Echec ecriture {path}: {e}")
                    failed[path] = (snapshot, indent, after_write)
                    continue
                if after_write is not None:
                    try:
                        after_write()
                    except Exception as e:
                        logger.error(f"[JsonStore] Erreur apres ecriture {path}: {e}")
            if failed:
                with self._cond:
                    for path, item in failed.items():
                        self._pending.setdefault(path, item)
            return bool(failed)


persister = JsonPersister()
