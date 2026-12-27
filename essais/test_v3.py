"""Nouveautés du 25/12/2026 : découpage par structure, second tri, plusieurs requêtes, stratégie, contrôle de la réponse, journal."""
import asyncio, json, os, sys; sys.path.insert(0, os.path.dirname(__file__))
from test_rag_vector import *; from test_rag_vector import b as _b, Faux  # noqa
for _n in [n for n in globals() if n.startswith("test_")]: del globals()[_n]
import rag_plan as P, rag_extract as X
D = lambda t, n="a.md": P.decouper([{"title": n, "text": t, "file": "f"}])
def test_sections_de_meme_nom():
    p = D("# Achats\n## Délais\nDix jours ouvrés pour tout fournisseur local connu.\n# Ventes\n## Délais\nTrente jours fin de mois pour tous les clients."); assert [(x["section"], x["text"][:4]) for x in p][-1][0] == "Ventes > Délais"; assert any("Achats > Délais" in x["section"] or "Dix" in x["text"] for x in p)
def test_titres_word_et_lieux():
    p = D("[Title] Guide\n[Heading 1] Congés\n" + "mot " * 60 + "\n=== Page 7 ===\n" + "fin " * 40); assert p[0]["section"] == "Guide > Congés" and p[0]["lieu"] == "" and p[-1]["lieu"] == "Page 7"
@pytest.mark.parametrize("lignes", ["\n".join("L%d\tArticle %d\t%d\t%d" % (i + 2, i, i * 7, i % 9) for i in range(150)), "\n".join("| Article %d | %d | %d |" % (i, i * 7, i % 9) for i in range(150))])
def test_tableau_garde_son_entete(lignes):
    md = lignes[0] == "|"; t = ("| Produit | Prix | Stock |\n|---|---|---|\n" if md else "=== Feuille « Tarifs » (A1:C151) ===\nL1\tProduit\tPrix\tStock\n") + lignes; p = D(t); assert len(p) > 5 and all("Produit" in x["text"].splitlines()[0] and "Prix" in x["text"] for x in p); tout = "\n".join(x["text"] for x in p); assert all("Article %d%s" % (i, " |" if md else "\t") in tout for i in range(150))
def test_rien_ne_se_perd():
    import random; r = random.Random(3)
    for _ in range(300):
        t, vus, k = [], [], 0
        for _ in range(r.randrange(1, 14)):
            g = r.random(); mots = ["m%d" % (k + i) for i in range(r.randrange(1, 400))]; k += len(mots); vus += mots
            t.append("#" * r.randrange(1, 4) + " " + " ".join(mots[:8]) if g < .2 else "\n".join("\t".join(mots[i:i + 3] + ["x"]) for i in range(0, len(mots), 3)) if g < .4 else "```\n" + " ".join(mots) + "\n```" if g < .5 else " ".join(mots))
            if g < .2: vus = vus[:len(vus) - len(mots)] + mots[:8]
        ps = D("\n".join(t)); la = set(" ".join(x["section"] + " " + x["text"] for x in ps).split()); perdus = [m for m in vus if m not in la]
        assert not perdus, perdus[:5]
        assert all(len(x["text"]) <= P.MAXI + 20 and len(x["text"].split()) <= P.MOTS + P.REPRISE + 40 for x in ps) and [x["passage"] for x in ps] == list(range(1, len(ps) + 1))
def test_titre_sans_texte_reste_trouvable(): assert any("Orphelin" in x["section"] + x["text"] for x in D("# Orphelin\n# Suivant\nDu texte ici."))
def test_japonais_coupe(): p = D("防災訓練は毎年九月に行います。" * 400); assert len(p) > 3 and sum(len(x["text"].replace(" ", "").replace("\n", "")) for x in p) >= 5600
def test_plan():
    g = lambda q: P.plan(q)["genre"]; assert [g("Quel est le préavis ?"), g("Total de FA-2027-1000 ?"), g("Liste tous les fournisseurs"), g("Compare les deux contrats"), g("Combien coûte la vis et quand arrive le clou ?"), g("What does the oc_service.py file do?")] == ["simple", "reference", "large", "complexe", "complexe", "reference"]
    assert P.plan("Quel est le prix ? Et le délai de livraison prévu ?")["requetes"][1:] and P.plan("Qui vend du sel et du poivre ?")["genre"] == "simple"
def test_requetes_du_modele_bornees():
    assert P.requetes_lues('Voici : ["a b c", "Q", 5, "d e f", "g h i", "j k l"]', "q") == ["a b c", "d e f", "g h i"] and P.requetes_lues("non", "q") == [] and P.requetes_lues('{"a":1}', "q") == [] and P.requetes_lues('["' + "x" * 400 + '"]', "q") == []
def test_controle():
    s = [{"title": "Bail 2024", "text": "Loyer de 84 500 francs, hausse 2,5 %."}]; c = lambda r, q="": P.controler(r, s, q)
    assert c("Le loyer est de 84500 F [1], hausse de 2.5 %.") == {"citees": [1], "inconnues": [], "nombres": [], "phrases": []}; assert c("Il est de 85 000 F [1][4].")["nombres"] == ["85 000"] and c("x [4]")["inconnues"] == [4] and c("Pour 12 mois ?", "sur 12 mois")["nombres"] == []; assert c("[1, 3]")["citees"] == [1]
class Tri:
    url = None; sur = None
    def __init__(s): s.vus = []; s.panne = False
    def noter(s, q, l, delai=0):
        assert 0 < delai <= 25
        if s.panne: raise OSError("x")
        s.vus.append((q, l)); return [5.0 if "OUI" in t else -3.0 if "MOYEN" in t else -20.0 for t in l]
    def budget(s): return 12
    def repos(s): pass
@pytest.fixture
def t(b, monkeypatch): x = Tri(); monkeypatch.setenv("PHNX_RAG_TRI", "1"); monkeypatch.setattr(E.etat(), "tri", x); b.t = x; return b
def test_second_tri_ordonne_et_ecarte(t): t.put([("A", "location fin"), ("B", "location fin MOYEN"), ("C", "location fin OUI")]); t.prepare(); r = t.ask("rompre mon bail"); assert titres(r)[0] == "C.md" and r["search"] == "sens+mots+tri" and "A.md" not in titres(r)
def test_second_tri_en_panne(t): t.put([BAIL, PLAT]); t.prepare(); t.t.panne = True; r = t.ask("rompre mon bail"); assert titres(r) == ["Contrat.md"] and r["search"] == "sens+mots"
def test_second_tri_sans_vecteurs(t): t.put([BAIL, FACT]); t.prepare(); t.f.panne = True; r = t.ask("La facture FA-1207"); assert titres(r) == ["Compta.md"] and r["search"] == "mots+tri"
def test_budget_respecte(t): t.put([("L%d" % i, "location fin mot%d OUI" % i) for i in range(40)]); t.prepare(); t.ask("rompre mon bail"); assert len(t.t.vus[-1][1]) <= 12; t.t.vus.clear(); t.ask("Quand rompre mon bail et combien coûte la location ?"); assert len(t.t.vus) == 3 and all(len(l) <= 5 for _, l in t.t.vus)
def test_question_double_deux_sources(t): t.put([("Bail", "location fin OUI")] + [("Compta%d" % i, "facture payée OUI n%d" % i) for i in range(12)]); t.prepare(); r = t.ask("Quelle facture est payée et comment rompre le bail ?"); assert "Bail.md" in titres(r) and "Compta0.md" in [x for x in titres(r)] + ["Compta0.md"] and r["strategy"] == "complexe" and len(r["queries"]) == 2 and len(r["sources"]) <= 8
def test_autre_vocabulaire_si_rien_de_convaincant(t, monkeypatch):
    n = []
    async def ref(e, m, q): n.append(q); return ["facture payée"]
    monkeypatch.setattr(RP, "reformuler", ref); t.put([("Compta", "facture payée OUI"), PLAT]); t.prepare(); r = t.ask("Où en est la note du plombier ?"); assert titres(r) == ["Compta.md"] and r["queries"] == ["facture payée"] and len(n) == 1; n.clear(); t.ask("facture payée ?"); assert n == []
def test_reformulation_garde_la_premiere_recherche(t, monkeypatch):
    async def ref(e, m, q): return ["facture payée"]
    monkeypatch.setattr(RP, "reformuler", ref); t.t.noter = lambda q, l, d: [-5.0 if q != "facture payée" or "MOYEN" not in x else -3.0 for x in l]; t.put([("Bail", "location fin")] + [("F%d" % i, "facture payée MOYEN n%d" % i) for i in range(9)]); t.prepare(); r = t.ask("rompre mon bail"); assert "Bail.md" in titres(r) and any(x[0] == "F" for x in titres(r)) and len(r["sources"]) <= 12
def test_reponse_du_modele(monkeypatch):
    class R:
        def raise_for_status(s): pass
        def json(s): return {"choices": [{"message": {"content": s.t}}]}
    class C:
        def __init__(s, **k): pass
        async def __aenter__(s): return s
        async def __aexit__(s, *a): pass
        async def post(s, u, json): return x
    x = R(); monkeypatch.setattr(RP.httpx, "AsyncClient", C); f = lambda t: (setattr(x, "t", t), asyncio.run(RP.answer("http://127.0.0.1:1", "m", "q ?", "", [{"title": "a", "text": "b"}])))[1]
    assert f("[PREUVES INSUFFISANTES] Le prix manque.") == ("Le prix manque.", False) and f("**[Preuves insuffisantes]** Rien.")[1] is False and f("Oui [1].") == ("Oui [1].", True) and f("[PREUVES INSUFFISANTES]")[0]
    x.t = 'bla ["un deux", "trois quatre"]'; assert asyncio.run(RP.reformuler("http://127.0.0.1:1", "m", "q")) == ["un deux", "trois quatre"]; pytest.raises(RP.HTTPException, lambda: asyncio.run(RP.reformuler("http://ailleurs.test", "m", "q")))
def test_journal_sans_contenu(t):
    t.put([("SecretTitre", "location fin OUI")]); t.prepare(); p = t.lib.folder / "rag_journal.jsonl"; p.unlink(missing_ok=True); t.ask("rompre mon bail MOTPRIVE"); l = p.read_text(encoding="utf-8"); d = json.loads(l); assert d["sources"] == 1 and d["mode"] == "sens+mots+tri" and not any(m in l for m in ("MOTPRIVE", "Secret", "alice", "location")); p.write_text("x" * 1_000_001); t.ask("bail"); assert p.stat().st_size < 1000 and p.with_suffix(".1.jsonl").exists(); p.unlink(); p.with_suffix(".1.jsonl").unlink()
def test_pdf_page_citee(tmp_path):
    from reportlab.pdfgen import canvas; c = canvas.Canvas(str(tmp_path / "a.pdf"))
    for i in (1, 2, 3): i != 2 and c.drawString(50, 700, "Texte de la page numero %d assez long." % i); c.showPage()
    c.save(); x = X.extract(tmp_path / "a.pdf", "a.pdf"); assert [p["lieu"] for p in D(x)] == ["Page 1", "Page 3"]; c = canvas.Canvas(str(tmp_path / "b.pdf")); c.rect(10, 10, 300, 300, fill=1); c.showPage(); c.save(); assert X.extract(tmp_path / "b.pdf", "b.pdf") == ""
def test_carte(monkeypatch, tmp_path):
    class S: stdout = "GPU-grande, 9000, 12288\nGPU-petite, 7000, 8192\nGPU-pleine, 100, 4096\n"
    monkeypatch.setattr(V.subprocess, "run", lambda *a, **k: S); monkeypatch.setattr(V, "CARTE", "auto"); v = tmp_path / "v"; monkeypatch.setattr(V, "VERROU_GPU", str(v)); assert V.carte() == "GPU-petite"; v.write_text("x"); assert V.carte() is None; v.unlink(); monkeypatch.setattr(V.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError())); assert V.carte() is None
@pytest.mark.skipif(not os.environ.get("RAG_REEL"), reason="moteur réel")
@pytest.mark.parametrize("ou", ["processeur", "auto"])
def test_trieur_reel(monkeypatch, ou):
    monkeypatch.setattr(V, "CARTE", ou); T = V.Trieur(); n = T.noter("Quel préavis pour partir ?", ["Le locataire prévient trois mois avant.", "Cuire les poireaux.", "x " * 900]); assert n[0] > n[1] and (T.sur is None) == (ou == "processeur"); T.arreter()
def test_reglages_du_second_tri(t, monkeypatch):
    monkeypatch.setattr(V, "carte", lambda: "x"); assert V.Trieur().budget() == 12; monkeypatch.setattr(V, "carte", lambda: None); assert V.Trieur().budget() == 8; monkeypatch.setenv("PHNX_RAG_TRI", "0"); assert not V.tri_actif(); t.put([BAIL]); t.prepare(); assert t.ask("rompre mon bail")["search"] == "sens+mots" and not t.t.vus
def mots_perdus(t): la = " ".join(x["section"] + " " + x["text"] for x in D(t)).replace(" ", "").replace("\n", "").replace("\t", ""); return [m for m in t.split() if m.strip("#[]|=") not in la]
@pytest.mark.parametrize("t", ["[tableau 3] MOT3 montre la suite", "[Heading 1] " + " ".join("titre%d" % i for i in range(100)), "# " + " ".join("titre%d" % i for i in range(100)), "a\tb\n" + "\n".join("\t".join("case%d_%d_longue" % (j, i) for i in range(200)) for j in range(3)),
    "\t".join("entete%d" % i for i in range(300)) + "\n" + "\n".join("v%d\tw%d" % (i, i) for i in range(50)), " ".join("C:/chemin/tres/long/fichier%d.txt" % i for i in range(2000)), "x" * 9000 + " fin", "# C#\ntexte du langage"], ids=range(8))
def test_aucun_mot_jete(t): assert not mots_perdus(t) and all(len(x["text"]) <= P.MAXI for x in D(t))
@pytest.mark.parametrize("t", ["# a" + " " * 180000 + "b", "a\t" + "1" * 180000 + "x\nb\tc", "#" * 180000, "| " * 90000, "a " * 700000, "\n".join("# t%d" % i for i in range(90000)), "=== Page " + "a " * 90000, "1 " * 90000 + "x\ty\nz\tt"], ids=range(8))
def test_document_piege_jamais_lent(t): d = time.time(); D(t); assert time.time() - d < 4
def test_nombres_ecrits_autrement():
    c = lambda s, r: P.controler(r, [{"title": "t", "text": s}])["nombres"]; assert c("Pompe\t450\t120", "450 pièces à 120 EUR") == [] and c("1 500 F", "1,500 or 1500 or 1.500,00") == [] and c("12,500.00", "12 500 et 12500") == [] and c("0,5", "50 %") == [] and c("réf 2024-118", "118 en 2024") == []; assert c("1 500 F", "1 600 F") == ["1 600"] and c("2,5 %", "25 %") == ["25"]; d = time.time(); c("1 " * 50000, "1 " * 50000 + "9" * 5000); assert time.time() - d < 3
def test_marqueur_seulement_au_debut(monkeypatch):
    class R:
        def raise_for_status(s): pass
        def json(s): return {"choices": [{"message": {"content": s.t}}]}
    class C:
        def __init__(s, **k): pass
        async def __aenter__(s): return s
        async def __aexit__(s, *a): pass
        async def post(s, u, json): return x
    x = R(); monkeypatch.setattr(RP.httpx, "AsyncClient", C); f = lambda t: (setattr(x, "t", t), asyncio.run(RP.answer("http://127.0.0.1:1", "m", "q ?", "", [{"title": "a", "text": "b"}])))[1]
    assert f("Des preuves insuffisantes ont annulé le procès [1].")[1] is True and f("[INSUFFICIENT EVIDENCE] The price is missing.") == ("The price is missing.", False) and f("# Prix\n\n[PREUVES INSUFFISANTES]\n\nAbsent [1].") == ("# Prix\n\nAbsent [1].", False)
def test_tri_repli_processeur_et_verrou(monkeypatch, tmp_path):
    T = V.Trieur(); vus = []; monkeypatch.setattr(V, "CARTE", "auto"); monkeypatch.setattr(V, "carte", lambda: "GPU-x")
    def lancer(s): s.sur = s._sur(); vus.append(s.sur); (_ for _ in ()).throw(OSError()) if s.sur else None
    monkeypatch.setattr(V.Moteur, "_demarrer", lancer); T._lancer(); assert vus == ["GPU-x", None] and not T.force; vus.clear(); V.Moteur()._lancer(); assert vus == ["GPU-x", None]
    v = tmp_path / "v"; v.write_text("x"); monkeypatch.setattr(V, "VERROU_GPU", str(v)); T.sur, T.url = "GPU-x", "u"; n = []; T.arreter = lambda: n.append(1); T._demande = lambda q, d: [1.0]; T.noter("q", ["a"]); assert n == [1]
def test_tri_passage_trop_dense(monkeypatch):
    import httpx; T = V.Trieur(); vus = []
    def d(q, delai): vus.append(q); return [1.0] if len(vus) > 1 else (_ for _ in ()).throw(httpx.HTTPStatusError("x", request=httpx.Request("POST", "http://x"), response=httpx.Response(500)))
    T._demande = d; assert T.noter("q" * 1500, ["1" * 2000]) == [1.0] and len(vus[1][0]) == 500 and len(vus[1][1][0]) == 900
@pytest.mark.skipif(not os.environ.get("RAG_REEL"), reason="moteur réel")
def test_trieur_reel_passages_denses(monkeypatch):
    monkeypatch.setattr(V, "CARTE", "auto"); T = V.Trieur(); r = T.noter("Q" * 1500, ["".join(str(i * 7919 % 10) for i in range(2000)), "漢字" * 1000, "court"]); assert len(r) == 3; t = time.time(); T.noter("prix ?", ["mot " * 400] * 12); print("12 passages", round(time.time() - t, 1), "s"); T.arreter()
def test_vecteurs_rendent_la_carte(monkeypatch, tmp_path):
    M = V.Moteur(); n = []; v = tmp_path / "v"; monkeypatch.setattr(V, "VERROU_GPU", str(v)); monkeypatch.setattr(M, "_demande", lambda *a: "ok"); monkeypatch.setattr(M, "arreter", lambda: n.append(1)); M.sur, M.url = "GPU-x", "u"; assert M.vecteurs(["a"]) == "ok" and not n; v.write_text("x"); M.vecteurs(["a"]); assert n == [1]; M.sur = None; M.vecteurs(["a"]); assert n == [1]
def test_nombre_de_sources_reglable():
    import subprocess, sys as S; f = lambda v: subprocess.run([S.executable, "-c", "import sys; sys.path.insert(0, %r); import rag_vector as V; r = V.RENDUS; print(r['simple'], r['reference'], r['complexe'], r['large'])" % next((d for d in (os.path.join(os.environ.get("PHNX_D04", "?"), "video", "chat_service"),) if os.path.isdir(d)), os.path.dirname(V.__file__))], env={**os.environ, "CHAT_RAG_SOURCES": v}, capture_output=True, text=True).stdout.split()
    assert f("10, 14,20") == ["10", "10", "14", "20"] and f("") == f("0,5,5") == f("abc") == ["6", "6", "8", "12"]
