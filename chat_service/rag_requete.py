"""Contrôle de ce que l'utilisateur envoie : taille, forme, champs."""
import json

from fastapi import HTTPException


async def payload(request, limit):
    """Corps JSON d'une requête, lu sans jamais dépasser `limit` octets."""
    body = bytearray()
    async for part in request.stream():
        if len(body) + len(part) > limit:
            raise HTTPException(413, "Contenu trop volumineux.")
        body.extend(part)
    try:
        value = json.loads(body)
    except (ValueError, UnicodeError, RecursionError):
        raise HTTPException(400, "JSON invalide.")
    if not isinstance(value, dict):
        raise HTTPException(400, "Objet JSON attendu.")
    return value


def field(value, limit, empty=False):
    """Texte non vide (sauf `empty`) et pas trop long, sans espaces autour."""
    if not isinstance(value, str) or len(value) > limit or (not empty and not value.strip()):
        raise HTTPException(400, "Champ vide ou trop long.")
    return value.strip()
