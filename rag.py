"""Moteur RAG de Phnx, version autonome.

  python rag.py verifier                          ce qui est installé, ce qui manque
  python rag.py preparer   --dossier DOCS         lit les documents, les pages scannées (OCR), et calcule les vecteurs
  python rag.py chercher   --dossier DOCS "question"   passages trouvés (aucun modèle de discussion nécessaire)
  python rag.py demander   --dossier DOCS "question"   réponse rédigée, avec ses sources
  python rag.py serveur    --dossier DOCS [--port 8765]  API HTTP locale + préparation automatique

L'OCR et la recherche par le sens sont facultatifs et indépendants : sans leur modèle, ou avec --sans-ocr et --sans-vecteurs, le reste marche.

Réglages (variables d'environnement) : RAG_MODELE, RAG_LLAMA, RAG_OCR_MODELE, RAG_OCR_MMPROJ, RAG_OCR_LLAMA, RAG_OCR_CARTE, RAG_LLM_URL,
RAG_LLM_MODELE, RAG_JETON. Voir LISEZMOI.md."""
import argparse
import asyncio
import importlib.util
import os
import secrets
import shutil
import sys
import threading
import time
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path[:0] = [str(ICI), str(ICI / "chat_service")]


def reglages():
    os.environ["CHAT_RAG_MODEL"] = os.environ.get("RAG_MODELE") or str(ICI / "modeles" / "bge-m3-q8_0.gguf")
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


def verifier():
    exe = reglages(); ok = True
    print("Python %s" % sys.version.split()[0])
    for m in ("numpy", "httpx", "fastapi", "uvicorn", "cryptography", "docx", "openpyxl", "pptx", "lxml", "pypdfium2", "pypdf", "pikepdf", "reportlab", "PIL"):
        if importlib.util.find_spec(m) is None:
            ok = False; print("  MANQUE  module %s (pip install -r requirements.txt)" % m)
    import ocr_local as O
    def ligne(present, quoi, sinon):
        print("  %s %s" % ("ok     " if present else "ABSENT ", quoi + ("" if present else " : " + sinon)))
    ligne(ok, "lecture des documents et recherche par mots", "pip install -r requirements.txt")
    ligne(sens_pret(), "recherche par le sens", "il manque " + " et ".join(n for n, k in (("BGE-M3", "CHAT_RAG_MODEL"), ("llama-server", "CHAT_RAG_LLAMA")) if not os.path.isfile(os.environ[k])) + " ; la recherche par mots reste active")
    ligne(O.disponible(), "OCR des pages scannées" + (" (%s)" % ("carte graphique" if O.carte() else "processeur") if O.disponible() else ""), "il manque " + ", ".join(O.manque()) + " ; ces pages sont signalées comme non lues")
    return 0 if ok else 1


def ouvrir(dossier, ocr=True, vecteurs=True, lire_scans=True):
    """`lire_scans` : faux pour une simple question, qui ne doit pas attendre des minutes d'OCR."""
    reglages()
    import ai_knowledge as K, ocr_local as O, rag_ocr as R, rag_vector as V
    from drive import FolderStore
    if not vecteurs or not sens_pret():
        os.environ["PHNX_RAG_VECTORS"] = "0"
    externe = bool(os.environ.get("CHAT_OCR_URL"))                          # service OCR de Phnx déjà installé ailleurs
    if not externe:
        O.reglage["dire"] = lambda t: print("  " + t, file=sys.stderr, flush=True); R._ocr = O.ocr
    pourquoi = ("OCR désactivé (--sans-ocr)" if not ocr else "OCR non installé (python rag.py verifier)" if not externe and not O.disponible()
                else "pas encore lue(s) : python rag.py preparer" if not lire_scans else "")
    if pourquoi:
        R.queue = lambda *a, **k: {"state": "error", "error": pourquoi}
    prive = Path(dossier).resolve() / ".rag"; prive.mkdir(exist_ok=True)
    V.DEPART = 0
    s = FolderStore(dossier, prive); return K, V, s, K.Library(prive, threading.RLock(), s)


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
    while passages and not V.FABRIQUE.tour(idx, lambda: lib.passages("local")):
        print("  vecteurs... %d s" % (time.time() - t), file=sys.stderr)
    return base


def modele():
    return os.environ.get("RAG_LLM_MODELE") or "local"


def llm():
    return os.environ.get("RAG_LLM_URL") or "http://127.0.0.1:8080/v1"


def serveur(K, V, store, lib, port):
    import uvicorn
    from fastapi import FastAPI, Header, HTTPException
    jeton = os.environ.get("RAG_JETON") or secrets.token_urlsafe(24)
    if len(jeton) < 16:
        raise SystemExit("RAG_JETON : 16 caractères au moins.")
    if not os.environ.get("RAG_JETON"):
        print("Jeton de cette session : " + jeton, file=sys.stderr)

    def membre(authorization: str = Header("")):
        if not secrets.compare_digest(authorization.encode(), ("Bearer " + jeton).encode()):
            raise HTTPException(401, "En-tête requis : Authorization: Bearer <jeton>")
        return {"username": "local"}
    app = FastAPI(title="RAG", docs_url=None, redoc_url=None, openapi_url=None); debit = K.RateLimiter(rate=1, burst=20)

    def frein(user):
        if not debit.allow(user["username"]):
            raise HTTPException(429, "Trop de demandes, patientez un instant.")
    cles = K.KeyStore(lib.folder, lib.lock)
    app.include_router(K.router(membre, lib, frein, modele, llm(), store, cles))
    app.include_router(K.public_router(lib, cles, modele, llm()), prefix="/rag")
    store.surveiller(); store._signale()
    print("http://127.0.0.1:%d/knowledge  (cette machine seulement)" % port, file=sys.stderr)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("action", choices=["verifier", "preparer", "chercher", "demander", "serveur"]); a.add_argument("question", nargs="?")
    a.add_argument("--dossier"); a.add_argument("--port", type=int, default=8765)
    a.add_argument("--sans-ocr", action="store_true"); a.add_argument("--sans-vecteurs", action="store_true"); x = a.parse_args()
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8", errors="replace")
    if x.action == "verifier":
        return verifier()
    if not x.dossier or x.action in ("chercher", "demander") and not x.question:
        a.error("--dossier est requis, et une question pour chercher ou demander")
    K, V, store, lib = ouvrir(x.dossier, not x.sans_ocr, not x.sans_vecteurs, x.action in ("preparer", "serveur"))
    import ocr_local as O
    try:
        if x.action == "serveur":
            return serveur(K, V, store, lib, x.port)
        base = preparer(K, V, lib)
        if x.action == "chercher":
            trouves, mode = K.search(lib, "local", base, x.question); print("Recherche : " + mode)
            for i, p in enumerate(trouves, 1):
                print("\n[%d] %s, passage %d\n%s" % (i, p["title"], p["passage"], p["text"]))
        elif x.action == "demander":
            try:
                r = asyncio.run(K.respond(lib, modele, llm(), "local", x.question))
            except K.HTTPException as e:
                print("Réponse impossible : %s\nAdresse du modèle : %s (RAG_LLM_URL)" % (e.detail, llm()), file=sys.stderr); return 2
            print(r["answer"]); print("\nSources :"); [print("  [%d] %s, passage %d" % (i, s["title"], s["passage"])) for i, s in enumerate(r["sources"], 1)]
    finally:
        V.MOTEUR.arreter(); O.MOTEUR.arreter()
    return 0


if __name__ == "__main__":
    sys.exit(main())
