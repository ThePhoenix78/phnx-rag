"""Adresses web de la base documentaire. Ici : droits, débit, quotas et forme des demandes ; le travail est fait ailleurs."""
import asyncio
import os
import re

import rag_graph
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from rag_base import cloud_document
from rag_cles import DAILY_LIMIT, KEY_DAYS, MAX_KEYS, key_digest
from rag_etat import etat
from rag_reponse import respond
from rag_requete import field, payload
from security import RateLimiter


def _quota(user, exempt=False):
    """Quota « Questions sur vos documents » du forfait : 429 avec un message clair si atteint (le compte compte aussi les questions par API)."""
    message = _usage().check(user, "rag", exempt=exempt)
    if message:
        raise HTTPException(429, message)


def _compter(user, exempt=False):
    """Une question répondue compte ; une question refusée, ou dont la réponse était gardée, ne compte pas."""
    compteurs = _usage()
    if not exempt and compteurs.limits(user)[1] != "off":
        compteurs.record(user, "rag")


def _usage():
    """Compteurs du forfait, dans le dossier du site."""
    import sys
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)
    import feature_usage
    return feature_usage


def public_router(library, keys, local_model, endpoint):
    """Route des applications externes : clé rag_… dans Authorization: Bearer."""
    routes = APIRouter()
    limiter = RateLimiter(rate=0.1, burst=6)
    failures = RateLimiter(rate=1 / 60, burst=10)

    def ip_of(request):
        host = request.client.host if request.client else ""
        if host in {"127.0.0.1", "::1"}:
            host = request.headers.get("x-real-ip", host)
        return host[:64]

    @routes.post("/ask")
    async def ask(request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        auth = request.headers.get("authorization", "")
        secret = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if not secret:
            raise HTTPException(401, "Clé d'API requise : Authorization: Bearer rag_…")
        if not limiter.allow(key_digest(secret)):
            raise HTTPException(429, "Trop de questions, patientez quelques secondes.")
        question = field((await payload(request, 16_384)).get("question"), 2000)
        try:
            reservation = asyncio.create_task(asyncio.to_thread(keys.use, secret, True))
            try:
                user, jour = await asyncio.shield(reservation)
            except asyncio.CancelledError:
                # Le travail disque déjà démarré se termine même si le client part.
                try:
                    _, jour = await reservation
                except HTTPException:
                    pass
                else:
                    await asyncio.to_thread(keys.rendre, secret, jour)
                raise
        except HTTPException as e:
            if e.status_code == 401 and not failures.allow("bad:" + ip_of(request)):
                raise HTTPException(429, "Trop de clés refusées depuis cette adresse. Réessayez plus tard.")
            raise
        facturer = False
        try:
            await asyncio.to_thread(_quota, user)
            out = await respond(library, local_model, endpoint, user, question, api=True)
            await asyncio.to_thread(keys.verifier, secret, user)
            if not out["cached"]:
                # Une fois lancé, le débit du compte et celui de la clé restent solidaires.
                debit = asyncio.create_task(asyncio.to_thread(_compter, user))
                try:
                    await asyncio.shield(debit)
                except asyncio.CancelledError:
                    await debit
                    facturer = True
                    raise
                facturer = True
            return out
        finally:
            if not facturer:
                await asyncio.shield(asyncio.to_thread(keys.rendre, secret, jour))

    return routes


def router(user_dep, library, throttle, local_model, endpoint, store, keys=None):
    """Routes d'un membre connecté : sa base, ses questions, sa place dans la file, ses clés."""
    routes = APIRouter()
    etat().batisseur.configurer(local_model, endpoint)

    @routes.get("/knowledge/links")
    async def links(response: Response, name: str = "", user=Depends(user_dep)):
        """Ce qui est relié à un nom, avec le document qui l'écrit."""
        throttle(user)
        response.headers["Cache-Control"] = "private, no-store"
        name = field(name, 120)

        def chercher():
            membre = user["username"]
            return rag_graph.explorer(library.graphe(membre), library.passages(membre), name) if rag_graph.actif() else None
        return await asyncio.to_thread(chercher) or {"nom": None, "genre": None, "liens": []}

    @routes.get("/knowledge")
    async def get(response: Response, user=Depends(user_dep)):
        response.headers["Cache-Control"] = "private, no-store"
        return await asyncio.to_thread(lambda: library.status(user["username"], library.read(user["username"])))

    @routes.put("/knowledge")
    async def put(request: Request, user=Depends(user_dep)):
        throttle(user)
        data = await payload(request, 24_000_000)
        return await asyncio.to_thread(lambda: library.status(user["username"], library.save(user["username"], data)))

    @routes.post("/knowledge/import")
    async def from_cloud(request: Request, user=Depends(user_dep)):
        throttle(user)
        item_id = field((await payload(request, 1024)).get("id"), 64)
        return await asyncio.to_thread(cloud_document, store, user["username"], item_id)

    @routes.post("/knowledge/ask")
    async def ask(request: Request, user=Depends(user_dep)):
        throttle(user)
        corps = await payload(request, 16_384)
        question, suivi = field(corps.get("question"), 2000), corps.get("suivi")
        suivi = suivi if isinstance(suivi, str) and re.fullmatch(r"[\w-]{8,64}", suivi, re.A) else ""
        exempt = bool(user.get("super_admin") and (user.get("admin") or user.get("is_admin")))
        await asyncio.to_thread(_quota, user["username"], exempt)
        out = await respond(library, local_model, endpoint, user["username"], question, suivi, corps.get("neuf") is True)
        if not out["cached"]:
            await asyncio.to_thread(_compter, user["username"], exempt)
        return out

    @routes.get("/knowledge/queue")
    async def queue(response: Response, suivi: str = "", user=Depends(user_dep)):
        """Place d'une question en cours : état (attente, recherche, redaction) et nombre de questions avant elle."""
        response.headers["Cache-Control"] = "private, no-store"
        return etat().file.position(user["username"], suivi[:64])

    if keys is not None:
        @routes.get("/knowledge/keys")
        async def key_list(response: Response, user=Depends(user_dep)):
            response.headers["Cache-Control"] = "private, no-store"
            return {"keys": await asyncio.to_thread(keys.list, user["username"]),
                    "daily_limit": DAILY_LIMIT, "max_keys": MAX_KEYS, "days": sorted(KEY_DAYS)}

        @routes.post("/knowledge/keys")
        async def key_create(request: Request, response: Response, user=Depends(user_dep)):
            throttle(user)
            response.headers["Cache-Control"] = "private, no-store"
            body = await payload(request, 1024)
            name = field(body.get("name"), 60)
            days = body.get("days", 90)
            return await asyncio.to_thread(keys.create, user["username"], name, days if isinstance(days, int) else 0)

        @routes.delete("/knowledge/keys/{key_id}")
        async def key_revoke(key_id: str, user=Depends(user_dep)):
            await asyncio.to_thread(keys.revoke, user["username"], key_id[:20])
            return {"ok": True}

    return routes
