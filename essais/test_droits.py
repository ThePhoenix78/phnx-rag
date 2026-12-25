"""Plusieurs comptes et droits par dossier : python -X utf8 essais/test_droits.py (aucun modèle nécessaire)"""
import json, os, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path
R = Path(__file__).resolve().parents[1]; D = Path(tempfile.mkdtemp(prefix="rag_droits_")); E = {**os.environ, "PYTHONUTF8": "1", "RAG_JETON": "essai-" + "x" * 20, "RAG_LLAMA": "absent", "RAG_MODELE": "absent", "RAG_OCR_MODELE": "absent"}
sys.path[:0] = [str(R), str(R / "chat_service")]
def rag(*a): p = subprocess.run([sys.executable, str(R / "rag.py"), *a], capture_output=True, text=True, encoding="utf-8", env=E); return p.returncode, p.stdout, p.stderr
def ok(v, quoi): print("OK " if v else "KO ", quoi); ok.ko += not v
ok.ko = 0
for f, t in {"RH/salaires.md": "Le salaire de Paul est de 4100 euros.", "RH/prive/dossier.md": "Dossier disciplinaire numero 77.", "Ventes/tarifs.md": "Le tarif du chene est de 90 euros.", "Ventes 2/autre.md": "Tarif confidentiel du hetre 55 euros.", "racine.md": "Note de la direction : fusion prevue."}.items(): p = D / f; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(t, encoding="utf-8")
def compte(*a): return rag("compte", "--dossier", str(D), *a)
c, s, e = compte("ajouter", "Marie", "--acces", "RH", "--ecrire"); marie = s.split()[-1]; ok(c == 0 and len(marie) == 32, "compte créé, jeton montré"); c, s, e = compte("ajouter", "bob", "--acces", "Ventes"); bob = s.split()[-1]
f = D / ".rag/utilisateurs.json"; ok(marie not in f.read_text() and bob not in f.read_text(), "aucun jeton sur le disque, seulement son empreinte")
for mauvais in ("../dehors", ".rag", "C:/Windows", "/etc", "Absent", "", "RH/../Ventes"): ok(compte("ajouter", "x", "--acces", mauvais)[0] == 2, "dossier refusé : %r" % mauvais)
ok(compte("ajouter", "local", "--acces", "RH")[0] == 2, "nom réservé refusé"); ok("marie : RH (peut modifier)" in compte("liste")[1] and "bob : Ventes (lecture)" in compte("liste")[1], "liste des comptes")
import httpx
with socket.socket() as k: k.bind(("127.0.0.1", 0)); port = k.getsockname()[1]
u = "http://127.0.0.1:%d" % port; H = lambda j: {"Authorization": "Bearer " + j}; p = subprocess.Popen([sys.executable, str(R / "rag.py"), "serveur", "--dossier", str(D), "--port", str(port)], env=E)
def base(j): return httpx.get(u + "/knowledge", headers=H(j), timeout=60)
def titres(j): return sorted(x["title"] for x in base(j).json()["documents"])
def demander(j, q, k="/knowledge/ask"): return httpx.post(u + k, headers=H(j), json={"question": q}, timeout=60)
try:
    for _ in range(100):
        try: httpx.get(u + "/knowledge"); break
        except httpx.HTTPError: time.sleep(.25)
    ok(titres(E["RAG_JETON"]) == ["autre.md", "dossier.md", "racine.md", "salaires.md", "tarifs.md"], "compte principal : tout"); ok(titres(marie) == ["dossier.md", "salaires.md"], "Marie : seulement RH et ses sous-dossiers"); ok(titres(bob) == ["tarifs.md"], "Bob : seulement Ventes, pas « Ventes 2 »")
    r = demander(bob, "Quel est le salaire de Paul ?").json(); ok(r.get("sources") == [] and "4100" not in json.dumps(r), "question de Bob sur RH : rien"); ok(base("faux" * 8).status_code == 401, "jeton inconnu refusé")
    b = base(bob).json(); b["documents"] = []; ok(httpx.put(u + "/knowledge", headers=H(bob), json=b).status_code == 403 and (D / "Ventes/tarifs.md").exists(), "Bob ne peut pas supprimer"); m = base(marie).json(); secret = next(x["file"] for x in base(E["RAG_JETON"]).json()["documents"] if x["title"] == "tarifs.md")
    ok(httpx.post(u + "/knowledge/import", headers=H(marie), json={"id": secret}).status_code == 404, "identifiant d'un fichier d'un autre dossier : introuvable"); m["documents"].append({"title": "neuf.md", "text": "Ajout de Marie."}); r = httpx.put(u + "/knowledge", headers=H(marie), json=m, timeout=60); ok(r.status_code == 200 and (D / "RH/neuf.md").exists() and not (D / "neuf.md").exists(), "Marie ajoute dans RH, jamais ailleurs"); ok("neuf.md" not in titres(bob), "  invisible pour Bob")
    k = httpx.post(u + "/knowledge/keys", headers=H(marie), json={"name": "appli", "days": 30}).json()["secret"]; ok(httpx.get(u + "/knowledge/keys", headers=H(bob)).json()["keys"] == [], "clés de Marie invisibles pour Bob"); ok(demander(k, "zzz", "/rag/ask").status_code in (200, 503), "clé de Marie acceptée")
    compte("ajouter", "bob", "--acces", "RH/prive"); ok(base(bob).status_code == 401, "nouveau jeton : l'ancien ne marche plus"); compte("retirer", "marie"); ok(base(marie).status_code == 401, "compte retiré : refusé tout de suite"); ok(demander(k, "zzz", "/rag/ask").status_code in (401, 429), "  sa clé aussi")
    compte("ajouter", "marie", "--acces", "Ventes 2"); ok(demander(k, "zzz", "/rag/ask").status_code in (401, 429), "  compte recréé : l'ancienne clé reste morte")
    if os.name == "nt": lien = subprocess.run(["cmd", "/c", "mklink", "/J", str(D / "Ventes 2/pont"), str(D / "RH")], capture_output=True).returncode == 0
    else: os.symlink(D / "RH", D / "Ventes 2/pont"); lien = True
    j = compte("ajouter", "zoe", "--acces", "Ventes 2")[1].split()[-1]; ok(titres(j) == ["autre.md"], "lien vers un dossier interdit : ignoré" + ("" if lien else " (lien impossible sur ce disque)"))
    f.write_text("{abime", encoding="utf-8"); ok(base(bob).status_code in (401, 429) and base(E["RAG_JETON"]).status_code == 200, "fichier des comptes abîmé : plus personne, sauf le compte principal")
finally:
    if os.name == "nt": subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
    p.kill(); p.wait(); time.sleep(.5); shutil.rmtree(D, ignore_errors=True)
print("Terminé, %d échec(s)" % ok.ko); sys.exit(bool(ok.ko))
