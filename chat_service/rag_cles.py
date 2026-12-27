"""Clés d'API de la base documentaire : une clé ne donne accès qu'à la base de son propriétaire."""
import hashlib
import secrets
import time
from pathlib import Path

from fastapi import HTTPException
from jsonstore import atomic_write_json, load_json

KEY_PREFIX = "rag_"
MAX_KEYS = 5
DAILY_LIMIT = 200
KEY_DAYS = {30, 90, 365}


def key_digest(secret):
    """Empreinte gardée à la place de la clé."""
    return hashlib.sha256(secret.encode()).hexdigest()


class KeyStore:
    """Clés d'API limitées à la base documentaire. Seule l'empreinte SHA-256 est gardée."""

    def __init__(self, folder, lock):
        self.path = str(Path(folder) / "knowledge-keys.json")
        self.lock = lock

    def _read(self):
        return load_json(self.path, dict, dict)

    def list(self, user):
        """Clés du membre, sans leur secret."""
        today = time.strftime("%Y-%m-%d")
        rows = [dict(id=key["id"], name=key["name"], prefix=key["prefix"], created=key["created"], last_used=key.get("last"),
                     expires=key.get("expires"), expired=bool(key.get("expires") and key["expires"] < time.time()),
                     today=key.get("count", 0) if key.get("day") == today else 0, total=key.get("total", 0))
                for key in self._read().values() if key["user"] == user.lower()]
        return sorted(rows, key=lambda row: row["created"])

    def create(self, user, name, days=90):
        """Nouvelle clé. Le secret n'est rendu que cette fois."""
        if days not in KEY_DAYS:
            raise HTTPException(400, "Durée de validité : 30, 90 ou 365 jours.")
        secret = KEY_PREFIX + secrets.token_urlsafe(32)
        with self.lock:
            data = self._read()
            if sum(1 for key in data.values() if key["user"] == user.lower()) >= MAX_KEYS:
                raise HTTPException(400, "Maximum de 5 clés. Révoquez-en une avant d’en créer une autre.")
            row = dict(user=user.lower(), id=secrets.token_hex(6), name=name, prefix=secret[:10],
                       created=int(time.time()), expires=int(time.time()) + days * 86400)
            data[key_digest(secret)] = row
            atomic_write_json(self.path, data)
        return dict(secret=secret, id=row["id"], name=name, prefix=row["prefix"], created=row["created"],
                    expires=row["expires"])

    def revoke(self, user, key_id):
        """Supprime une clé du membre ; 404 si elle est à quelqu'un d'autre."""
        with self.lock:
            data = self._read()
            found = [digest for digest, key in data.items() if key["user"] == user.lower() and key["id"] == key_id]
            if not found:
                raise HTTPException(404, "Clé introuvable.")
            del data[found[0]]
            atomic_write_json(self.path, data)

    def rendre(self, secret, jour=None):
        """Question refusée faute de place : l'appel du jour n'est pas compté."""
        with self.lock:
            data = self._read()
            row = data.get(key_digest(secret))
            if row and row.get("total", 0) > 0:
                # Une réponse terminée après minuit ne doit pas libérer une place du lendemain.
                if jour is None or row.get("day") == jour:
                    row["count"] = max(0, row.get("count", 0) - 1)
                row["total"] -= 1
                atomic_write_json(self.path, data)

    def verifier(self, secret, user):
        """Une clé expirée ou révoquée pendant le calcul ne peut plus recevoir le résultat."""
        with self.lock:
            row = self._read().get(key_digest(secret))
            if (not row or row["user"] != user or
                    (row.get("expires") and row["expires"] < time.time())):
                raise HTTPException(401, "Clé d'API expirée ou révoquée.")

    def use(self, secret, avec_jour=False):
        """Valide la clé et compte l'appel du jour. Renvoie le membre."""
        if not secret.startswith(KEY_PREFIX) or len(secret) > 100:
            raise HTTPException(401, "Clé d'API invalide.")
        digest = key_digest(secret)
        with self.lock:
            data = self._read()
            row = data.get(digest)
            if not row:
                raise HTTPException(401, "Clé d'API invalide ou révoquée.")
            if row.get("expires") and row["expires"] < time.time():
                raise HTTPException(401, "Clé d'API expirée. Créez-en une nouvelle.")
            today = time.strftime("%Y-%m-%d")
            if row.get("day") != today:
                row.update(day=today, count=0)
            if row["count"] >= DAILY_LIMIT:
                raise HTTPException(429, "Limite quotidienne de 200 questions atteinte pour cette clé.")
            row["count"] += 1
            row["total"] = row.get("total", 0) + 1
            row["last"] = int(time.time())
            atomic_write_json(self.path, data)
        return (row["user"], today) if avec_jour else row["user"]
