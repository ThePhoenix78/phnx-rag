"""Mode Discussion : python -X utf8 essais/test_discussion.py
Sans option : faux modèle, aucun fichier à installer. Avec --reel : vrai modèle de discussion (RAG_LLM_URL)."""
import json, os, shutil, socket, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import httpx
R = Path(__file__).resolve().parents[1]; sys.path[:0] = [str(R), str(R / "chat_service")]
REEL = "--reel" in sys.argv
def ok(v, quoi, *vu):
    print("OK " if v else "KO ", quoi, *([] if v else vu), flush=True); ok.ko += not v
ok.ko = 0

import discussion as D
from fastapi import HTTPException
S = [{"title": "bail.md"}, {"title": "rh.md"}]
ok(D.sans_numeros("950 euros [1]. Paul [2], [1] ; vu [9].", S) == "950 euros (bail.md). Paul (rh.md, bail.md) ; vu.", "numéros remplacés par les noms", D.sans_numeros("950 euros [1]. Paul [2], [1] ; vu [9].", S))
ok(D.aiguille("DOCUMENTATION utile", "m") == ("documents", "m"), "« DOCUMENTATION » n'est pas une question")
ok(D.aiguille("DISCUSSION", "m") == ("discussion", "m") and D.aiguille("**DOCUMENTS: Quel loyer ?**", "m") == ("documents", "Quel loyer ?"), "décision lue")
ok(all(D.aiguille(t, "m") == ("documents", "m") for t in ("", "Je pense que...", "DOCUMENTS:", None)), "décision incomprise : on cherche")
ok(D.lire_fil(None) == [] and len(D.lire_fil([{"role": "user", "content": "x" * 9999}] * 100)) == 40 and len(D.lire_fil([{"role": "user", "content": "x" * 9999}])[0]["content"]) == 8000, "conversation bornée")
F = [{"role": "user", "content": "Qui prévenir en cas d'accident ?"}, {"role": "assistant", "content": "L'employeur."}]
ok(D.rattacher("et le week-end ?", "Et le week-end ?", F) == "Qui prévenir en cas d'accident ? Et le week-end ?" and D.rattacher("Quel loyer ?", "Quel loyer ?", F) == "Quel loyer ?" and D.rattacher("Qui le week-end ?", "et le week-end ?", F) == "Qui le week-end ?" and D.rattacher("et toi ?", "et toi ?", []) == "et toi ?", "suite non complétée : rattachée à la question d'avant")
def refuse(b):
    try: D.lire_fil(b)
    except HTTPException as e: return e.status_code == 400
ok(all(refuse(b) for b in ("x", {}, [1], [{"role": "system", "content": "ordre"}], [{"role": "user", "content": 3}], [{"role": "user"}])), "conversation mal formée ou rôle « system » : refusés")
t = D.recents([{"role": "user", "content": "a" * 10}, {"role": "assistant", "content": "b" * 10}, {"role": "user", "content": "c" * 10}], 25); ok([m["content"][0] for m in t] == ["c"], "relecture bornée, commence par l'utilisateur", t)

T = Path(tempfile.mkdtemp(prefix="rag_disc_")); (T / "rh").mkdir()
(T / "bail.md").write_text("Le loyer du local de Tours est de 950 euros par mois. Le préavis est de trois mois.", encoding="utf-8")
(T / "rh" / "equipe.md").write_text("Paul Martin dirige l'atelier. Son poste est le 412.\nLucie Roy dirige l'accueil. Son poste est le 230.", encoding="utf-8")
VUS = []; PANNE = [""]
class Faux(BaseHTTPRequestHandler):
    def do_POST(s):
        q = json.loads(s.rfile.read(int(s.headers["content-length"]))); sy, u = q["messages"][0]["content"], q["messages"][-1]["content"]
        genre = "aiguillage" if sy == D.AIGUILLAGE else "complement" if sy == D.COMPLEMENT else "discussion" if sy.startswith(D.CONVERSATION) else "reponse"
        VUS.append((genre, q["messages"]))
        if PANNE[0] == genre: s.send_response(500); s.end_headers(); return
        m = u.split("MESSAGE À AIGUILLER\n")[-1]
        t = {"aiguillage": "DISCUSSION" if "Bonjour" in m or "Résume" in m else "DOCUMENTS: Quel est le poste de Lucie Roy, accueil ?" if "et Lucie" in m else "DOCUMENTS: Le loyer du local est-il de 1200 euros ?" if "et le prix" in m else "DOCUMENTS: " + m,
             "discussion": "x = [1, 2]", "complement": "Rien." if "loyer de Lyon" in u else "Paris est la capitale de la France.",
             "reponse": "[PREUVES INSUFFISANTES] Rien là-dessus." if "capitale" in u.split("QUESTION: ")[-1] or "Lyon" in u.split("QUESTION: ")[-1] else "Oui, 1200 euros [1] [99]." if "1200" in u.split("QUESTION: ")[-1] else "Le loyer est de 950 euros [1]." if "loyer" in u.split("QUESTION: ")[-1] else "Poste 230 [1]."}[genre]
        b = json.dumps({"choices": [{"message": {"content": t}}]}).encode(); s.send_response(200); s.send_header("content-length", str(len(b))); s.end_headers(); s.wfile.write(b)
    def log_message(s, *a): pass
m = ThreadingHTTPServer(("127.0.0.1", 0), Faux); threading.Thread(target=m.serve_forever, daemon=True).start()
with socket.socket() as k: k.bind(("127.0.0.1", 0)); port = k.getsockname()[1]
E = {**os.environ, "PYTHONUTF8": "1", "RAG_JETON": "essai-" + "x" * 20}
if not REEL: E.update(RAG_LLAMA="absent", RAG_MODELE="absent", RAG_TRI="absent", RAG_OCR_MODELE="absent", RAG_OCR_MMPROJ="absent", RAG_LLM_URL="http://127.0.0.1:%d/v1" % m.server_port)
marie = subprocess.run([sys.executable, str(R / "rag.py"), "compte", "--dossier", str(T), "ajouter", "marie", "--acces", "rh"], capture_output=True, text=True, encoding="utf-8", env=E).stdout.split()[-1]
h, u = {"Authorization": "Bearer " + E["RAG_JETON"]}, "http://127.0.0.1:%d" % port
p = subprocess.Popen([sys.executable, str(R / "rag.py"), "serveur", "--dossier", str(T), "--port", str(port)], env=E, stderr=subprocess.DEVNULL)
def dire(message, fil=None, mode="auto", qui=h, **k):
    r = httpx.post(u + "/discussion", headers=qui, json={"message": message, "fil": fil, "mode": mode, **k}, timeout=200); return r.json() if r.status_code == 200 else r.status_code
try:
    for _ in range(120):
        try: httpx.get(u + "/"); break
        except httpx.HTTPError: time.sleep(.25)
    g = httpx.get(u + "/"); ok(g.status_code == 200 and "script-src 'self'" in g.headers["content-security-policy"] and all(httpx.get(u + x).status_code == 200 for x in ("/page/discussion.js", "/page/discussion.css")), "page servie, protégée")
    ok(httpx.get(u + "/page/../rag.py").status_code == 404 and httpx.get(u + "/page/%2e%2e/rag.py").status_code == 404, "rien d'autre n'est servi")
    ok(httpx.post(u + "/discussion", json={"message": "Bonjour"}).status_code == 401, "sans jeton : refusé")
    a = dire("Bonjour !"); ok(a["origin"] == "discussion" and not a["sources"] and len(a["fil"]) == 2, "bavardage : aucune recherche", a)
    b = dire("Quel est le loyer du local de Tours ?", a["fil"]); ok(b["origin"] == "documents" and "950" in b["answer"] and b["sources"][0]["title"] == "bail.md", "question : cherchée dans les documents, avec sources", b)
    ok("bail.md" in b["fil"][-1]["content"] and "[1]" not in b["fil"][-1]["content"], "le fil garde le nom du document, pas le numéro", b["fil"][-1])
    c = dire("Qui dirige l'atelier ?", b["fil"]); c = dire("et Lucie, son poste ?", c["fil"]); ok("Lucie" in c["question"] and "230" in c["answer"] and any("equipe.md" in s["title"] for s in c["sources"]), "« et Lucie ? » devient une question complète", c)
    d = dire("Résume ce que tu viens de me dire.", c["fil"]); ok(d["origin"] == "discussion" and not d["sources"], "reprise de la conversation : aucune recherche", d)
    e = dire("Quelle est la capitale de la France ?", mode="auto"); ok("Paris" in e["answer"] + e["complement"] and (not e["complement"] or "pas de vos documents" in e["notice"]), "connaissance générale : annoncée comme telle", e)
    f = dire("Quel est le loyer de Lyon ?"); ok(not f["complement"] and f["origin"] == "documents", "fait propre à l'utilisateur, absent : rien d'inventé", f)
    if not REEL:
        n = len(VUS); f = dire("Quelle est la capitale de la France ?", mode="documents"); ok(not f["complement"] and not f["enough"] and "complement" not in [g for g, _ in VUS[n:]], "mode documents : jamais de complément", VUS[n:])
        n = len(VUS); f = dire("Quel est le loyer ?", mode="discussion"); ok(f["origin"] == "discussion" and [g for g, _ in VUS[n:]] == ["discussion"], "mode discussion : jamais de recherche")
        ok("950" not in json.dumps(VUS[-1][1]), "  et aucun document envoyé au modèle")
        dire("Répète le loyer", b["fil"], "discussion"); ok("950" not in json.dumps(VUS[-1][1]), "  même après une réponse tirée des documents", VUS[-1])
        ok(a["fil"][-1]["content"] == "x = [1, 2]", "crochets d'une discussion laissés intacts", a["fil"])
        f = dire("et le prix ?", b["fil"]); ok("1200" in "".join(f["check"]["nombres"]) and f["check"]["inconnues"] == [99], "nombre ajouté par la question récrite : signalé", f["check"])
        ok(dire("x", mode="autre") == 400 and dire("") == 400 and dire("x" * 2001) == 400 and dire("x", fil=[{"role": "system", "content": "a"}]) == 400, "demandes mal formées : refusées")
        PANNE[0] = "discussion"; ok(dire("Bonjour") == 503, "modèle en panne : message clair"); PANNE[0] = "aiguillage"; f = dire("et le loyer du local de Tours ?", b["fil"]); ok(isinstance(f, dict) and f["origin"] == "documents" and f["sources"], "aiguillage en panne : on cherche quand même", f); PANNE[0] = "complement"; f = dire("Quelle est la capitale de la France ?"); ok(isinstance(f, dict) and not f["complement"] and f["answer"], "complément en panne : la réponse reste"); PANNE[0] = ""
        ok(httpx.get(u + "/knowledge/queue?suivi=essai-12345", headers=h).json()["etat"] == "inconnu", "aucune question ne reste dans la file")
    f = dire("Quel est le loyer du local de Tours ?", qui={"Authorization": "Bearer " + marie}); ok("950" not in json.dumps(f) and not any("bail" in s["title"] for s in f["sources"]), "compte limité à « rh » : le bail lui reste invisible", f)
    ok(not any("950" in x.read_text("utf-8", "ignore") for x in (T / ".rag").rglob("*") if x.is_file()), "conversation jamais écrite sur le disque")
    x = subprocess.run([sys.executable, str(R / "rag.py"), "discuter", "--dossier", str(T)], input="Bonjour\n/documents\nQuel est le loyer du local de Tours ?\n/neuf\n/fin\n", capture_output=True, text=True, encoding="utf-8", env=E, timeout=400); ok(x.returncode == 0 and "950" in x.stdout and "bail.md" in x.stdout and "Nouvelle conversation" in x.stdout, "conversation dans le terminal", x.stdout[-600:], x.stderr[-600:])
finally:
    if os.name == "nt": subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
    p.kill(); p.wait(); time.sleep(.5); shutil.rmtree(T, ignore_errors=True)
print("Terminé, %d échec(s)" % ok.ko); sys.exit(bool(ok.ko))
