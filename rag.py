"""Moteur RAG de Phnx, version autonome.

  python rag.py verifier                          ce qui est installé, ce qui manque
  python rag.py preparer   --dossier DOCS         lit les documents, les pages scannées (OCR), et calcule les vecteurs
  python rag.py preparer   --dossier DOCS --liens   en plus, relie les noms d'un document à l'autre (le modèle de discussion lit chaque passage une fois)
  python rag.py liens      --dossier DOCS "nom"     tout ce qui est relié à un nom, avec le document qui l'écrit
  python rag.py chercher   --dossier DOCS "question"   passages trouvés (aucun modèle de discussion nécessaire)
  python rag.py demander   --dossier DOCS "question"   réponse rédigée, avec ses sources
  python rag.py discuter   --dossier DOCS [--mode auto|documents|discussion]   conversation : bavardage et questions sur les documents
  python rag.py serveur    --dossier DOCS [--port 8765]  API HTTP locale + préparation automatique
  python rag.py compte     --dossier DOCS ajouter NOM --acces "RH,Contrats" [--ecrire]   compte limité à des sous-dossiers
  python rag.py compte     --dossier DOCS liste | retirer NOM
  python rag.py evaluer    --dossier DOCS --questions q.json [--reponses]   mesure la recherche sur vos propres questions

OCR, recherche par le sens, second tri et recherches enchaînées sont facultatifs : sans leur modèle, ou avec --no-ocr, --no-vecteurs, --no-tri, --no-enchainement, le reste marche.
Le graphe de liens est coupé par défaut : ajoutez --liens à chaque commande, ou RAG_LIENS=1.

Réglages (variables d'environnement) : RAG_MODELE, RAG_LLAMA, RAG_TRI, RAG_TRI_CARTE, RAG_OCR_MODELE, RAG_OCR_MMPROJ, RAG_OCR_LLAMA, RAG_OCR_CARTE, RAG_LLM_URL,
RAG_LLM_MODELE, RAG_LIENS, RAG_LIENS_CALME, RAG_SOURCES, RAG_PARALLELE, RAG_JETON. Voir LISEZMOI.md."""
import argparse
import asyncio
import importlib.util
import os
import re
import secrets
import shutil
import sys
import threading
import time
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path[:0] = [str(ICI), str(ICI / "chat_service")]


# améliorations de la version 7 : allumées par défaut, chacune s'éteint (--no-relecture, ou PHNX_RAG_RELECTURE=0)
OPTIONS = {"relecture": ("RELECTURE", "ne relit pas les réponses hésitantes"),
           "comparaisons": ("COMPARE", "ne cherche pas séparément chaque élément comparé")}


def reglages():
    os.environ["CHAT_RAG_MODEL"] = os.environ.get("RAG_MODELE") or str(ICI / "modeles" / "bge-m3-q8_0.gguf")
    os.environ["CHAT_RAG_TRI"] = os.environ.get("RAG_TRI") or str(ICI / "modeles" / "bge-reranker-v2-m3-Q8_0.gguf")
    os.environ["CHAT_RAG_CARTE"] = os.environ.get("RAG_TRI_CARTE") or "auto"
    os.environ.setdefault("CHAT_RAG_VERROU_GPU", "")
    os.environ["CHAT_RAG_GRAPHE_CALME"] = os.environ.get("RAG_LIENS_CALME") or "120"       # secondes sans question avant de lire un passage
    os.environ["CHAT_RAG_SOURCES"] = os.environ.get("RAG_SOURCES") or ""       # « 10,14,20 » : plus de passages donnés au modèle
    exe = os.environ.get("RAG_LLAMA") or shutil.which("llama-server") or ""
    if not exe:
        exe = next((str(p) for p in (ICI / "llama.cpp").rglob("llama-server*") if p.suffix in ("", ".exe")), "") if (ICI / "llama.cpp").is_dir() else ""
    os.environ["CHAT_RAG_LLAMA"] = exe or "llama-server-absent"
    os.environ.setdefault("CHAT_LO_KEY_FILE", str(ICI / "libreoffice.key"))       # sans LibreOffice, un ancien .doc est annoncé comme non lu
    import ocr_local as O
    m = sorted((ICI / "modeles").glob("*[Oo][Cc][Rr]*.gguf")) if (ICI / "modeles").is_dir() else []
    O.reglage.update(modele=os.environ.get("RAG_OCR_MODELE") or next((str(p) for p in m if "mmproj" not in p.name.lower()), ""),
                     projecteur=os.environ.get("RAG_OCR_MMPROJ") or next((str(p) for p in m if "mmproj" in p.name.lower()), ""),
                     llama=os.environ.get("RAG_OCR_LLAMA") or exe, carte=os.environ.get("RAG_OCR_CARTE") or "auto")
    return exe


def sens_pret():
    return all(os.path.isfile(os.environ[k]) for k in ("CHAT_RAG_MODEL", "CHAT_RAG_LLAMA"))


def tri_pret():
    return sens_pret() and os.path.isfile(os.environ["CHAT_RAG_TRI"])


def lecture():
    """Protection utilisée pour ouvrir les documents : (possible, explication)."""
    if os.name == "nt":
        return True, "processus séparé, mémoire bornée"
    import lecture_simple
    if lecture_simple.installer():
        return True, "processus séparé, sans prison Landlock : n'y mettez que des documents de confiance"
    import tempfile, doc_lecture
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.txt"); open(p, "w").write("essai")
        try:
            doc_lecture.lire_isole(p); return True, "processus séparé, sans accès au disque ni au réseau (Landlock)"
        except doc_lecture.Illisible:
            return False, "ce système n'a pas Landlock (Linux 6.2 ou plus) ; RAG_LECTURE_SIMPLE=1 l'accepte sans, pour des documents de confiance"


def verifier():
    exe = reglages(); ok = True
    print("Python %s, %s" % (sys.version.split()[0], sys.platform))
    for m in ("numpy", "httpx", "fastapi", "uvicorn", "cryptography", "docx", "openpyxl", "pptx", "lxml", "pypdfium2", "pypdf", "pikepdf", "reportlab", "PIL"):
        if importlib.util.find_spec(m) is None:
            ok = False; print("  MANQUE  module %s (pip install -r requirements.txt)" % m)
    import ocr_local as O
    def ligne(present, quoi, sinon):
        print("  %s %s" % ("ok     " if present else "ABSENT ", quoi + ("" if present else " : " + sinon)))
    ligne(ok, "lecture des documents et recherche par mots", "pip install -r requirements.txt")
    if ok:
        possible, comment = lecture(); ok = ok and possible
        ligne(possible, "protection à la lecture" + (" (%s)" % comment if possible else ""), comment)
    ligne(sens_pret(), "recherche par le sens", "il manque " + " et ".join(n for n, k in (("BGE-M3", "CHAT_RAG_MODEL"), ("llama-server", "CHAT_RAG_LLAMA")) if not os.path.isfile(os.environ[k])) + " ; la recherche par mots reste active")
    import rag_vector as V
    ligne(tri_pret(), "second tri des passages" + (" (%s)" % ("carte graphique" if V.carte() else "processeur, plus lent") if tri_pret() else ""), "il manque bge-reranker-v2-m3 (et BGE-M3) ; la recherche marche sans, un peu moins bien classée")
    ligne(O.disponible(), "OCR des pages scannées" + (" (%s)" % ("carte graphique" if O.carte() else "processeur") if O.disponible() else ""), "il manque " + ", ".join(O.manque()) + " ; ces pages sont signalées comme non lues")
    return 0 if ok else 1


def ouvrir(dossier, ocr=True, vecteurs=True, lire_scans=True, tri=True, liens=False, enchaine=True, paralleles=0, cache=True):
    """`lire_scans` : faux pour une simple question, qui ne doit pas attendre des minutes d'OCR."""
    reglages()
    if paralleles or os.environ.get("RAG_PARALLELE"):
        os.environ["CHAT_RAG_PARALLELE"] = str(paralleles or os.environ["RAG_PARALLELE"])
    if not cache:
        os.environ["CHAT_RAG_CACHE"] = "0"
    import ai_knowledge as K, ocr_local as O, rag_ocr as R, rag_vector as V
    from drive import FolderStore
    from droits import Droits
    import lecture_simple
    lecture_simple.installer()
    if not tri:
        os.environ["PHNX_RAG_TRI"] = "0"
    os.environ["PHNX_RAG_GRAPH"] = "1" if liens else "0"
    if not enchaine:
        os.environ["PHNX_RAG_CHAINE"] = "0"
    if not vecteurs or not sens_pret():
        os.environ["PHNX_RAG_VECTORS"] = "0"
    externe = bool(os.environ.get("CHAT_OCR_URL"))                          # service OCR de Phnx déjà installé ailleurs
    if not externe:
        O.reglage["dire"] = lambda t: print("  " + t, file=sys.stderr, flush=True); R._ocr = O.ocr
    pourquoi = ("OCR désactivé (--no-ocr)" if not ocr else "OCR non installé (python rag.py verifier)" if not externe and not O.disponible()
                else "pas encore lue(s) : python rag.py preparer" if not lire_scans else "")
    if pourquoi:
        R.queue = lambda *a, **k: {"state": "error", "error": pourquoi}
    prive = Path(dossier).resolve() / ".rag"; prive.mkdir(exist_ok=True)
    V.DEPART = 0
    s = FolderStore(dossier, prive, Droits(prive, dossier)); return K, V, s, K.Library(prive, threading.RLock(), s)


def preparer(K, V, lib):
    base = lib.read("local")
    while any(o["state"] in ("queued", "running", "waiting") for o in base["ocr"]):       # l'OCR écrit « nom (OCR).txt » à côté du PDF
        time.sleep(1); base = lib.read("local")
    passages = lib.prets("local", base)[0]
    print("%d document(s), %d passage(s)" % (len(base["documents"]), len(passages)), file=sys.stderr)
    for n in base["skipped"]:
        print("  non lu : " + n, file=sys.stderr)
    for o in base["ocr"]:
        p = o.get("pages") or []
        print("  page(s) scannée(s) non lue(s), %s%s : %s" % (o["name"], " p. " + ", ".join(map(str, p[:12])) + ("…" if len(p) > 12 else "") if p else "", o["error"]), file=sys.stderr)
    if not V.actif():
        print("Recherche par mots seulement (python rag.py verifier).", file=sys.stderr); return base
    idx, t = lib.index("local"), time.time()
    while passages and not K.etat().fabrique.tour(idx, lambda: lib.passages("local")):
        print("  vecteurs... %d s" % (time.time() - t), file=sys.stderr)
    return base


def relier(lib):
    """Lit chaque passage nouveau avec le modèle de discussion et note les liens entre noms. Peut être interrompu : reprend où il en était."""
    import httpx, rag_graph as G, rag_reponse
    from fastapi import HTTPException
    b, g, relire, t = G.Batisseur(), lib.graphe("local"), lambda: lib.passages("local"), time.time()
    b.configurer(modele, llm())
    if not G.actif():
        return
    import ai_knowledge as K
    try:
        rag_reponse.verifier_local(llm())
        while True:
            fini = b.tour(g, relire)
            v, faits, total = G.vue(g, relire())
            print("  liens : %d/%d passages, %d noms, %d liens, %d s" % (faits, total, len(v.genre), sum(map(len, v.voisins.values())) // 2, time.time() - t), file=sys.stderr, flush=True)
            if fini:
                return
    except (httpx.HTTPError, HTTPException) as e:
        print("Liens non préparés, modèle de discussion injoignable ou non local (%s, RAG_LLM_URL) : %s" % (llm(), type(e).__name__), file=sys.stderr)


def ou(p):
    return ", ".join(x for x in (p["title"], p["lieu"] or "passage %d" % p["passage"], p["section"]) if x)


def modele():
    return os.environ.get("RAG_LLM_MODELE") or "local"


def llm():
    return os.environ.get("RAG_LLM_URL") or "http://127.0.0.1:8080/v1"


def page(app):
    """La page de discussion. Elle ne contient aucune donnée : tout passe par l'API, avec le jeton."""
    from fastapi.responses import FileResponse
    E = {"Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
         "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-cache"}
    for adresse, nom, genre in (("/", "discussion.html", "text/html"), ("/page/discussion.js", "discussion.js", "text/javascript"), ("/page/discussion.css", "discussion.css", "text/css"),
                                  ("/page/logo.png", "logo.png", "image/png"), ("/page/favicon.png", "favicon.png", "image/png")):
        app.add_api_route(adresse, lambda nom=nom, genre=genre: FileResponse(ICI / "page" / nom, media_type=genre, headers=E), methods=["GET"], response_model=None)


MODES = {"auto": "auto", "documents": "documents", "rag": "documents", "discussion": "discussion"}
NOMS = {"auto": "discussion + documents", "documents": "documents seulement", "discussion": "discussion seulement"}


def discuter(lib, mode):
    """Conversation dans le terminal. Rien n'est écrit sur le disque."""
    import discussion
    from fastapi import HTTPException
    fil, propre = [], lambda t: re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", t)          # un document ne doit pas pouvoir piloter le terminal
    print("Changer de mode : /auto (discussion + documents)   /rag (documents seulement)   /discussion (sans documents)\n/neuf recommence, /fin quitte.")
    while True:
        try:
            dit = input("\nVous (%s) > " % NOMS[mode]).strip()
        except (EOFError, KeyboardInterrupt):
            print(); return 0
        if dit in ("/fin", "/quit", "/exit"):
            return 0
        if dit == "/neuf":
            fil = []; print("Nouvelle conversation."); continue
        if dit[:1] == "/":
            voulu = MODES.get(dit[1:].lower())
            if voulu:
                mode = voulu; print("Mode : " + NOMS[mode])
            else:
                print("Commande inconnue. /auto, /rag, /discussion, /neuf ou /fin.")
            continue
        if not dit:
            continue
        if len(dit) > 2000:
            print("Message trop long : 2 000 caractères au plus."); continue
        try:
            r = asyncio.run(discussion.Discussion(lib, modele, llm(), "local", dit, fil, mode).repondre())
        except HTTPException as e:
            print("Réponse impossible : %s\nAdresse du modèle : %s (RAG_LLM_URL)" % (e.detail, llm())); continue
        except KeyboardInterrupt:
            print("\nRéponse abandonnée."); continue
        fil = r["fil"]
        print("\n(%s)" % ("discussion, sans recherche" if r["origin"] == "discussion" else "d'après vos documents" if r["enough"] else "vos documents ne suffisent pas"))
        if r["question"] not in ("", dit):
            print(propre("Question cherchée : " + r["question"]))
        print(propre(r["answer"])); c = r["check"]
        if c and (c["nombres"] or c["inconnues"]):
            print("\nÀ vérifier, absent des passages : " + ", ".join(c["nombres"] + ["[%d]" % i for i in c["inconnues"]]))
        if r["complement"]:
            print(propre("\n%s\n%s" % (r["notice"], r["complement"])))
        if r["sources"]:
            print("\nSources :"); [print(propre("  [%d] %s" % (i, ou(s)))) for i, s in enumerate(r["sources"], 1)]


def origin_refusee(origine, permis):
    return origine is not None and origine.lower() not in {"http://" + h for h in permis}


def serveur(K, V, store, lib, port, sessions=None):
    import uvicorn
    from fastapi import FastAPI, Header, HTTPException, Request
    from fastapi.responses import JSONResponse
    auto = sessions is None
    if auto:                                                           # sans précision : libre, sauf si un jeton ou des comptes ont été créés pour protéger les documents
        sessions = bool(os.environ.get("RAG_JETON") or store.droits.f.exists())       # même illisible : un fichier de comptes signifie qu'on voulait protéger
        if sessions:
            print("Un jeton ou des comptes existent : accès par jeton. --no-sessions pour l'ouvrir à toute personne utilisant cette machine.", file=sys.stderr)
    elif not sessions and store.droits.f.exists():
        print("Attention : --no-sessions donne accès à tous les documents, y compris ceux réservés à certains comptes.", file=sys.stderr)
    jeton = os.environ.get("RAG_JETON") or secrets.token_urlsafe(24)
    if len(jeton) < 16:
        raise SystemExit("RAG_JETON : 16 caractères au moins.")
    if sessions and not os.environ.get("RAG_JETON"):
        print("Jeton de cette session : " + jeton, file=sys.stderr)

    refus = K.RateLimiter(rate=0.5, burst=20)

    def membre(request: Request, authorization: str = Header("")):
        if not sessions and not authorization:
            if auto and store.droits.f.exists():                          # un compte vient d'être créé : l'accès libre s'arrête aussitôt
                raise HTTPException(401, "Des comptes existent maintenant : donnez votre jeton, ou relancez le serveur avec --sessions.")
            return {"username": "local"}
        donne = authorization[7:].strip()[:200] if authorization.lower().startswith("bearer ") else ""
        user = "local" if secrets.compare_digest(donne.encode(), jeton.encode()) else store.droits.compte(donne) if donne else None
        if user is None:
            raise HTTPException(*((401, "En-tête requis : Authorization: Bearer <jeton>") if refus.allow("refus") else (429, "Trop de jetons refusés, patientez.")))
        if user != "local" and request.method == "PUT" and not store.droits.lire()[user].get("ecrire"):
            raise HTTPException(403, "Ce compte peut lire les documents, pas les modifier.")
        return {"username": user}
    app = FastAPI(title="RAG", docs_url=None, redoc_url=None, openapi_url=None); debit = K.RateLimiter(rate=1, burst=20)
    permis = {h + p for h in ("127.0.0.1", "localhost") for p in ([":%d" % port] + ([""] if port == 80 else []))}

    @app.middleware("http")
    async def meme_machine(request, suite):
        """Sans jeton, un site ouvert dans le navigateur de cette machine ne doit pas pouvoir lire ni modifier les documents."""
        origine = request.headers.get("origin")
        if not sessions and (request.headers.get("host", "").lower() not in permis or origin_refusee(origine, permis) or request.headers.get("sec-fetch-site") in ("cross-site", "same-site") and request.method != "GET"):
            return JSONResponse({"detail": "Demande venue d'une autre page : refusée."}, 403)
        return await suite(request)

    @app.get("/acces")
    def acces():
        return {"sessions": sessions or auto and store.droits.f.exists()}

    def frein(user):
        if not debit.allow(user["username"]):
            raise HTTPException(429, "Trop de demandes, patientez un instant.")

    class Cles(K.KeyStore):
        def use(self, secret, avec_jour=False):
            lu = super().use(secret, avec_jour); self._present(lu[0] if avec_jour else lu)
            return lu

        def verifier(self, secret, user):
            super().verifier(secret, user); self._present(user)

        def _present(self, user):
            if user != "local" and user not in store.droits.lire():
                raise HTTPException(401, "Clé d'API invalide ou révoquée.")            # compte retiré : ses clés aussi
    cles = Cles(lib.folder, lib.lock)
    app.include_router(K.router(membre, lib, frein, modele, llm(), store, cles))
    import discussion
    app.include_router(discussion.routes(membre, lib, frein, modele, llm()))
    page(app)
    app.include_router(K.public_router(lib, cles, modele, llm()), prefix="/rag")
    if not sessions:
        print("Accès libre sur cette machine, sans jeton. --sessions pour demander un jeton (c'était le cas avant la version 7).", file=sys.stderr)
    store.surveiller(); store._signale()
    print("Discussion : http://127.0.0.1:%d/   API : /knowledge, /discussion  (cette machine seulement)" % port, file=sys.stderr)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


def compte(a, dossier):
    from droits import Droits
    prive = Path(dossier).resolve() / ".rag"; prive.mkdir(exist_ok=True); d = Droits(prive, dossier)
    reglages()
    import ai_knowledge as K

    def oublier(nom):
        """Un compte recréé sous le même nom ne retrouve ni les clés, ni les consignes de l'ancien."""
        lib = K.Library(prive, threading.RLock()); lib.path(nom).unlink(missing_ok=True); cles = K.KeyStore(prive, lib.lock)
        for k in cles.list(nom):
            cles.revoke(nom, k["id"])
    try:
        nom = (a.nom or "").strip().lower()
        if a.question in ("ajouter", "retirer") and nom and nom != "local" and (a.question == "retirer" or nom not in d.lire()):
            oublier(nom)
        if a.question == "ajouter" and a.nom:
            j = d.ajouter(a.nom, (a.acces or "").split(","), a.ecrire); print("Compte %s prêt. Jeton, montré une seule fois :\n%s" % (a.nom.lower(), j))
        elif a.question == "retirer" and a.nom:
            d.retirer(a.nom); print("Compte %s retiré, ses jetons et ses clés ne marchent plus." % a.nom.lower())
        else:
            for u, x in sorted(d.lire().items()):
                print("%s : %s%s" % (u, ", ".join(x["dossiers"]), " (peut modifier)" if x.get("ecrire") else " (lecture)"))
    except ValueError as e:
        print(e, file=sys.stderr); return 2
    return 0


def evaluer(K, lib, base, fichier, reponses):
    """Questions : [{"q": "...", "preuves": [["fichier.pdf", "extrait exact"], ...]}]. Une preuve est trouvée si l'extrait est dans un passage rendu.
    « && » sépare plusieurs morceaux à trouver dans le même passage. Une question sans preuve attend « preuves insuffisantes »."""
    import json, rag_plan
    N = lambda t: " ".join(re.sub(r"[|\t;]", " ", t).split()).lower()
    a, lignes, refus = lambda s, e: s["title"] == e[0] and all(N(m) in N(s["section"] + "\n" + s["text"]) for m in e[1].split("&&")), [], []
    for q in json.loads(Path(fichier).read_text(encoding="utf-8")):
        t = time.time(); preuves = q.get("preuves") or []
        if reponses:
            r = asyncio.run(K.respond(lib, modele, llm(), "local", q["q"])); s = r["sources"]
            if not preuves:
                refus.append(not r["enough"])
        else:
            s = K.search(lib, "local", base, rag_plan.plan(q["q"]))[0]
        t = time.time() - t
        if preuves:
            ok = [any(a(x, e) for x in s) for e in preuves]; bons = [any(a(x, e) for e in preuves) for x in s]
            lignes.append((sum(ok) / len(ok), sum(bons) / max(1, len(bons)), 1 / (bons.index(True) + 1) if True in bons else 0, t))
            if not all(ok):
                print("  manque : " + q["q"])
    n = max(1, len(lignes)); ds = sorted(x[3] for x in lignes) or [0]
    print("%d question(s)\nrappel %.3f (part des preuves trouvées)\nprécision %.3f (part de passages utiles)\nMRR %.3f (1 = bon passage en tête)\ntemps médian %.1f s, pire %.1f s"
          % (len(lignes), sum(x[0] for x in lignes) / n, sum(x[1] for x in lignes) / n, sum(x[2] for x in lignes) / n, ds[len(ds) // 2], ds[-1]))
    if refus:
        print("sans preuve : %d refus sur %d" % (sum(refus), len(refus)))


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("action", choices=["verifier", "preparer", "chercher", "demander", "discuter", "liens", "serveur", "compte", "evaluer"]); a.add_argument("question", nargs="?"); a.add_argument("nom", nargs="?")
    a.add_argument("--acces"); a.add_argument("--ecrire", action="store_true"); a.add_argument("--questions"); a.add_argument("--reponses", action="store_true"); a.add_argument("--no-tri", "--sans-tri", dest="sans_tri", action="store_true")
    a.add_argument("--mode", choices=tuple(MODES), default="auto", help="discuter : auto = discussion + documents, rag (ou documents) = documents seulement, discussion = sans documents"); a.add_argument("--dossier"); a.add_argument("--port", type=int, default=8765); a.add_argument("--voisins", action="store_true", help="montre aussi au modèle le texte avant et après chaque passage (éteint : aucun gain mesuré)")
    g = a.add_mutually_exclusive_group(); g.add_argument("--no-sessions", dest="sessions", action="store_false", default=None, help="serveur sans jeton (par défaut)"); g.add_argument("--sessions", dest="sessions", action="store_true", help="serveur protégé par jeton, un par utilisateur")
    a.add_argument("--no-ocr", "--sans-ocr", dest="sans_ocr", action="store_true"); a.add_argument("--no-vecteurs", "--sans-vecteurs", dest="sans_vecteurs", action="store_true"); a.add_argument("--liens", action="store_true"); a.add_argument("--no-liens", "--sans-liens", dest="sans_liens", action="store_true"); a.add_argument("--no-enchainement", "--sans-enchainement", dest="sans_enchainement", action="store_true"); a.add_argument("--no-cache", "--sans-cache", dest="sans_cache", action="store_true"); [a.add_argument("--no-" + o, dest="sans_" + o, action="store_true", help=h) for o, (_, h) in OPTIONS.items()]; a.add_argument("--paralleles", type=int, default=0, choices=range(0, 9), metavar="N"); x = a.parse_intermixed_args()
    for f in (sys.stdin, sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8", errors="replace")
    if x.action == "verifier":
        return verifier()
    if not x.dossier or x.action in ("chercher", "demander", "liens") and not x.question or x.action == "evaluer" and not x.questions:
        a.error("--dossier est requis, et une question pour chercher ou demander, un nom pour liens, ou --questions pour evaluer")
    if x.action == "compte":
        return compte(x, x.dossier)
    if x.voisins:
        os.environ["PHNX_RAG_CONTEXTE"] = "1"
    for o, (nom, _) in OPTIONS.items():
        if getattr(x, "sans_" + o):
            os.environ["PHNX_RAG_" + nom] = "0"
    K, V, store, lib = ouvrir(x.dossier, not x.sans_ocr, not x.sans_vecteurs, x.action in ("preparer", "serveur"), not x.sans_tri, (x.liens or x.action == "liens" or os.environ.get("RAG_LIENS") == "1") and not x.sans_liens, not x.sans_enchainement, x.paralleles, not x.sans_cache and x.action != "evaluer")
    import ocr_local as O
    from fastapi import HTTPException
    try:
        if x.action == "serveur":
            return serveur(K, V, store, lib, x.port, x.sessions)
        if x.action == "liens":
            import rag_graph as G
            r = G.explorer(lib.graphe("local"), lib.passages("local"), x.question) if G.actif() else None
            if not r or not r["liens"]:
                print("Aucun lien pour ce nom. Les liens se préparent avec : python rag.py preparer --dossier D --liens"); return 1
            print(r["nom"] + " (" + r["genre"] + ")")
            for l in r["liens"]:
                print("  %s — %s — %s   [%s]" % (l["de"], l["relation"], l["vers"], ", ".join(z for z in (l["document"], l["lieu"]) if z)))
            return 0
        base = preparer(K, V, lib)
        if x.action == "preparer" and x.liens:
            relier(lib)
        if x.action == "chercher":
            import rag_plan
            trouves, mode, _ = K.search(lib, "local", base, rag_plan.plan(x.question)); print("Recherche : " + mode)
            for i, p in enumerate(trouves, 1):
                print("\n[%d] %s\n%s" % (i, ou(p), p["text"]))
        elif x.action == "evaluer":
            evaluer(K, lib, base, x.questions, x.reponses)
        elif x.action == "discuter":
            return discuter(lib, MODES[x.mode])
        elif x.action == "demander":
            try:
                r = asyncio.run(K.respond(lib, modele, llm(), "local", x.question))
            except HTTPException as e:
                print("Réponse impossible : %s\nAdresse du modèle : %s (RAG_LLM_URL)" % (e.detail, llm()), file=sys.stderr); return 2
            print(r["answer"]); c = r["check"]
            if not r["enough"]:
                print("\nAttention : vos documents ne suffisent pas pour répondre avec certitude.")
            if c["nombres"] or c["inconnues"]:
                print("\nÀ vérifier, absent des passages : " + ", ".join(c["nombres"] + ["[%d]" % i for i in c["inconnues"]]))
            print("\nSources :"); [print("  [%d] %s" % (i, ou(s))) for i, s in enumerate(r["sources"], 1)]
    finally:
        K.etat().vecteurs.arreter(); K.etat().tri.arreter(); O.MOTEUR.arreter()
    return 0


if __name__ == "__main__":
    sys.exit(main())
