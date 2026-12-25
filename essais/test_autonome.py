"""Essai de la version autonome : python -X utf8 essais/test_autonome.py
Sans option : aucun modèle. Avec --reel : avec et sans OCR, vecteurs et second tri (modèles installés)."""
import os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
R = Path(__file__).resolve().parents[1]; D = Path(tempfile.mkdtemp(prefix="rag_essai_")); E = {**os.environ, "PYTHONUTF8": "1"}      # RAG_MODELE, RAG_TRI... : voir LISEZMOI
if "--reel" not in sys.argv: E.update(RAG_LLAMA="absent", RAG_MODELE="absent", RAG_TRI="absent", RAG_OCR_MODELE="absent", RAG_OCR_MMPROJ="absent", RAG_OCR_LLAMA="absent")
def rag(*a): p = subprocess.run([sys.executable, str(R / "rag.py"), *a], capture_output=True, text=True, encoding="utf-8", env=E); return p.returncode, p.stdout, p.stderr
def ok(v, quoi):
    print("OK " if v else "KO ", quoi); ok.ko += not v
ok.ko = 0
import docx, openpyxl
d = docx.Document(); d.add_paragraph("La location prend fin par lettre recommandée, avec un préavis de trois mois."); d.save(D / "bail.docx")
w = openpyxl.Workbook(); w.active.append(["Facture", "Montant"]); w.active.append(["FA-1207", 84500]); w.save(D / "compta.xlsx")
(D / "sous").mkdir(); (D / "sous" / "recette.md").write_text("Cuire les poireaux vingt minutes.", encoding="utf-8"); (D / "casse.pdf").write_bytes(b"pas un pdf")
from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfgen import canvas
def scan(*lignes):
    im = Image.new("RGB", (1240, 1754), "white"); g = ImageDraw.Draw(im); f = ImageFont.load_default(34)
    for i, l in enumerate(lignes): g.text((110, 140 + i * 62), l, fill=(20, 20, 20), font=f)
    p = D.parent / (D.name + ".png"); im.save(p); return p
p = scan("Contrat de maintenance", "Le technicien passe chaque semestre pour entretenir la chaudiere.", "Reference du dossier : MX-5521.", "Cout annuel : 640 euros, payable en mars.", "Signature du client et du prestataire en derniere page.")
c = canvas.Canvas(str(D / "contrat.pdf"), pagesize=(595, 842)); c.drawString(60, 780, "Conditions generales : garantie de deux ans sur les pieces."); c.showPage(); c.drawImage(str(p), 0, 0, 595, 842); c.save(); p.unlink()
c, s, e = rag("chercher", "--dossier", str(D), "facture FA-1207"); ok(c == 0 and "compta.xlsx" in s and "84500" in s.replace(" ", ""), "Excel trouvé par numéro"); ok("casse.pdf" in e, "fichier abîmé signalé")
ok("contrat.pdf p. 2" in e and "MX-5521" not in s, "page scannée signalée comme non lue"); c, s, e = rag("chercher", "--dossier", str(D), "garantie pièces"); ok("contrat.pdf" in s, "l'autre page du même PDF est lue")
c, s, e = rag("chercher", "--dossier", str(D), "poireaux"); ok("recette.md" in s, "sous-dossier lu")
if "--reel" in sys.argv:
    LU = D / "contrat (OCR).txt"
    def recherche(q, *o): return rag("chercher", "--dossier", str(D), q, *o)
    shutil.rmtree(D / ".rag"); c, s, e = rag("preparer", "--dossier", str(D), "--sans-ocr", "--sans-vecteurs"); ok(c == 0 and not LU.exists() and "désactivé" in e and not (D / ".rag/rag_vectors").exists(), "sans OCR ni vecteurs"); ok("Recherche : mots" in recherche("MX-5521", "--sans-vecteurs")[1] or "[1]" not in recherche("MX-5521", "--sans-vecteurs")[1], "  mots seulement")
    c, s, e = rag("preparer", "--dossier", str(D), "--sans-ocr"); ok(c == 0 and not LU.exists(), "vecteurs sans OCR"); c, s, e = recherche("Comment rompre mon bail ?"); ok("sens+mots" in s and "[1] bail.docx" in s, "  trouvé par le sens, sans mot commun"); ok("python rag.py preparer" in e, "  scan : dit comment le lire")
    t = time.time(); c, s, e = rag("preparer", "--dossier", str(D), "--sans-vecteurs"); ok(c == 0 and LU.exists() and "5521" in LU.read_text(encoding="utf-8"), "OCR sans vecteurs : page scannée lue (%d s)" % (time.time() - t)); print("     " + e.strip().replace("\n", "\n     "))
    c, s, e = recherche("MX-5521", "--sans-vecteurs"); ok("Recherche : mots" in s and "contrat" in s and "640" in s, "  trouvée par mots"); ok("scannée" not in e, "  plus rien à signaler")
    t = time.time(); c, s, e = rag("preparer", "--dossier", str(D)); ok(c == 0 and "OCR :" not in e, "OCR et vecteurs : scan pas relu (%d s)" % (time.time() - t)); c, s, e = recherche("Quand vient le réparateur du chauffage ?"); ok("sens+mots" in s and "contrat (OCR).txt" in s, "  page scannée trouvée par le sens")
    if "ok      second tri" in rag("verifier")[1]:
        c, s, e = recherche("Quand vient le réparateur du chauffage ?"); ok("sens+mots+tri" in s and "[1] contrat (OCR).txt" in s, "second tri : bon passage en tête"); c, s, e = recherche("Quand vient le réparateur du chauffage ?", "--sans-tri"); ok("Recherche : sens+mots\n" in s, "  --sans-tri")
        c, s, e = rag("evaluer", "--dossier", str(R / "exemple/docs"), "--questions", str(R / "exemple/questions.json")); m = {l.split()[0]: l.split()[1] for l in s.splitlines() if l.startswith(("rappel", "MRR", "temps"))}; ok(c == 0 and float(m.get("rappel", 0)) > .9, "exemple mesuré : %s" % s[s.find("question(s)"):].replace("\n", " ; ")); shutil.rmtree(R / "exemple/docs/.rag", ignore_errors=True)
    LU.unlink()
c, s, e = rag("evaluer", "--dossier", str(D), "--questions", str(R / "exemple/questions.json"), "--sans-vecteurs"); ok(c == 0 and "82 question(s)" in s, "outil de mesure")
c, s, e = rag("demander", "--dossier", str(D), "xylophone ?"); ok("Aucun passage" in s or "--reel" in sys.argv, "hors sujet : pas d'invention")
import httpx, socket
with socket.socket() as k: k.bind(("127.0.0.1", 0)); port = k.getsockname()[1]
E["RAG_JETON"] = "essai-" + "x" * 20; h = {"Authorization": "Bearer " + E["RAG_JETON"]}; u = "http://127.0.0.1:%d" % port; p = subprocess.Popen([sys.executable, str(R / "rag.py"), "serveur", "--dossier", str(D), "--port", str(port)], env=E)
try:
    for _ in range(80):
        try: r = httpx.get(u + "/knowledge"); break
        except httpx.HTTPError: time.sleep(.25)
    ok(r.status_code == 401, "sans jeton : refusé"); b = httpx.get(u + "/knowledge", headers=h, timeout=60).json(); N = len(b["documents"]); ok(N == 4, "quatre documents"); ok(b["ocr"] and b["ocr"][0]["pages"] == [2], "page scannée annoncée par l'API")
    (D / "neuf.txt").write_text("Le code du portail est 4471.", encoding="utf-8"); ok(any(x["title"] == "neuf.txt" for x in httpx.get(u + "/knowledge", headers=h, timeout=60).json()["documents"]), "document ajouté vu aussitôt")
    (D / "neuf.txt").unlink(); ok(len(httpx.get(u + "/knowledge", headers=h, timeout=60).json()["documents"]) == N, "document retiré oublié")
    k = httpx.post(u + "/knowledge/keys", headers=h, json={"name": "appli", "days": 30}).json(); cle = next(v for v in k.values() if isinstance(v, str) and v.startswith("rag_") and len(v) > 30); r = httpx.post(u + "/rag/ask", headers={"Authorization": "Bearer " + cle}, json={"question": "xylophone zzz"}, timeout=60); ok(r.status_code == 200 or r.status_code == 503, "clé d'application acceptée"); ok(httpx.get(u + "/knowledge", headers={"Authorization": "Bearer " + cle}).status_code == 401, "clé d'application limitée aux questions")
    b = httpx.get(u + "/knowledge", headers=h, timeout=60).json(); b["documents"] = [x for x in b["documents"] if x["title"] != "recette.md"]; r = httpx.put(u + "/knowledge", headers=h, json=b, timeout=60); ok(r.status_code == 200 and not (D / "sous/recette.md").exists() and any("recette" in x.name for x in (D / ".rag/corbeille").iterdir()), "retrait par l'API : fichier mis à la corbeille")
finally:
    if os.name == "nt": subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)        # un « venv » lance deux processus
    p.kill(); p.wait(); time.sleep(.5); shutil.rmtree(D, ignore_errors=True)
print("Terminé, %d échec(s)" % ok.ko); sys.exit(bool(ok.ko))
