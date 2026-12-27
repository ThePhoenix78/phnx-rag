"""Serveur sans jeton par défaut, et protections. python essais/test_sans_session.py (aucun modèle nécessaire)"""
import json, os, socket, subprocess, sys, tempfile, time
from pathlib import Path
import httpx
R = Path(__file__).resolve().parents[1]; ko = 0
def ok(v, t):
    global ko; ko += not v; print("OK " if v else "KO ", t)
def lancer(dossier, *args, **env):
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    E = {k: v for k, v in os.environ.items() if k != "RAG_JETON"}; E.update(PYTHONUTF8="1", RAG_LLM_URL="http://127.0.0.1:9/v1", **env)
    p = subprocess.Popen([sys.executable, str(R / "rag.py"), "serveur", "--dossier", str(dossier), "--port", str(port), "--sans-ocr", "--sans-vecteurs", *args], env=E, stderr=subprocess.DEVNULL)
    u = "http://127.0.0.1:%d" % port
    for _ in range(120):
        try: httpx.get(u + "/acces"); break
        except httpx.HTTPError: time.sleep(.25)
    return p, u, port
D = Path(tempfile.mkdtemp(prefix="rag_libre_")); (D / "bail.txt").write_text("Le loyer est de 950 euros.", encoding="utf-8")
p, u, port = lancer(D)
try:
    ok(httpx.get(u + "/acces").json() == {"sessions": False}, "par défaut : sans session")
    r = httpx.get(u + "/knowledge", timeout=30); ok(r.status_code == 200 and len(r.json()["documents"]) == 1, "documents lus sans en-tête")
    ok(httpx.post(u + "/discussion", json={"message": "Bonjour"}, timeout=60).status_code != 401, "discussion sans en-tête")
    ok(httpx.get(u + "/").status_code == 200, "page servie")
    ok(httpx.get(u + "/knowledge", headers={"Host": "pirate.example:%d" % port}).status_code == 403, "autre nom de site : refusé")
    ok(httpx.get(u + "/knowledge", headers={"Origin": "https://pirate.example"}).status_code == 403, "page d'un autre site : refusée")
    ok(httpx.get(u + "/knowledge", headers={"Origin": "null"}).status_code == 403, "origine cachée : refusée")
    ok(httpx.post(u + "/knowledge/ask", content="{}", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403, "envoi depuis un autre site : refusé")
    ok(httpx.get(u + "/knowledge", headers={"Origin": u}).status_code == 200, "la page elle-même : acceptée")
    ok(httpx.get(u + "/knowledge", headers={"Authorization": "Bearer faux"}).status_code == 401, "jeton faux : refusé, pas ignoré")
finally: p.kill(); p.wait()
E2 = Path(tempfile.mkdtemp(prefix="rag_libre_")); (E2 / "RH").mkdir(); (E2 / "RH" / "a.txt").write_text("Secret 12.", encoding="utf-8")
p, u, _ = lancer(E2)
try:
    ok(httpx.get(u + "/knowledge", timeout=30).status_code == 200, "libre au départ")
    subprocess.run([sys.executable, str(R / "rag.py"), "compte", "--dossier", str(E2), "ajouter", "marie", "--acces", "RH"], env={**os.environ, "PYTHONUTF8": "1"}, stdout=subprocess.DEVNULL)
    ok(httpx.get(u + "/knowledge", timeout=30).status_code == 401 and httpx.get(u + "/acces").json()["sessions"], "compte créé en route : accès libre fermé aussitôt")
    (E2 / ".rag" / "utilisateurs.json").write_text("abîmé", encoding="utf-8"); ok(httpx.get(u + "/knowledge", timeout=30).status_code == 401, "fichier de comptes illisible : reste fermé")
finally: p.kill(); p.wait()
p, u, _ = lancer(D, "--sessions")
try: ok(httpx.get(u + "/acces").json()["sessions"] and httpx.get(u + "/knowledge").status_code == 401, "--sessions : jeton demandé")
finally: p.kill(); p.wait()
p, u, _ = lancer(D, RAG_JETON="x" * 24)
try: ok(httpx.get(u + "/knowledge").status_code == 401, "jeton fixé : protection gardée")
finally: p.kill(); p.wait()
(D / "RH").mkdir(); subprocess.run([sys.executable, str(R / "rag.py"), "compte", "--dossier", str(D), "ajouter", "marie", "--acces", "RH"], env={**os.environ, "PYTHONUTF8": "1"}, stdout=subprocess.DEVNULL)
p, u, _ = lancer(D)
try: ok(httpx.get(u + "/knowledge").status_code == 401, "comptes existants : protection gardée")
finally: p.kill(); p.wait()
p, u, _ = lancer(D, "--no-sessions")
try: ok(httpx.get(u + "/knowledge", timeout=30).status_code == 200, "--no-sessions explicite : ouvert")
finally: p.kill(); p.wait()
print("Terminé,", ko, "échec(s)"); sys.exit(bool(ko))
