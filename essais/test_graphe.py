"""Graphe de connaissances : extraction validée, noms réunis sans erreur, ajout de passages, effacement, repos du modèle, droits. Modèle factice."""
import json, os, sqlite3, sys, threading, time; sys.path.insert(0, os.path.dirname(__file__))
from test_rag_vector import *; from test_rag_vector import b as _b, Faux  # noqa
for _n in [n for n in globals() if n.startswith("test_")]: del globals()[_n]
import rag_graph as G, rag_plan as P, httpx
VRAI = RP.answer
def psg(*l): return [{"title": t, "text": x, "file": t, "passage": i, "section": "", "lieu": "", "date": 0} for i, (t, x) in enumerate(l)]
ATLAS = [("cr.md", "Le projet Atlas utilise Primavera pour son planning."), ("contrat.md", "Nordex fournit Primavera à toute la société."), ("annuaire.md", "Léa Roy travaille pour Nordex, poste 412."), ("cantine.md", "Le menu du mardi change.")]
LIENS = {"cr.md": [("Atlas", "projet", "UTILISE", "Primavera", "produit")], "contrat.md": [("Nordex", "organisation", "FOURNIT", "Primavera", "produit")], "annuaire.md": [("Léa Roy", "personne", "TRAVAILLE_POUR", "Nordex", "organisation")]}
@pytest.fixture
def g(tmp_path, monkeypatch):
    monkeypatch.setenv("PHNX_RAG_GRAPH", "1"); monkeypatch.setenv("PHNX_RAG_VECTORS", "0"); E.etat().vues.vues.clear(); x = G.Graphe(tmp_path, "alice")
    def remplir(ps, liens=LIENS):
        x.lire(set(G.cles(ps)))
        for k, p in zip(G.cles(ps), ps): x.noter(k, liens.get(p["title"], []), "m")
    x.remplir = remplir; return x
R = lambda d, ps: G.lire_reponse(json.dumps(d, ensure_ascii=False), ps)
def test_reponse_verifiee():
    ps = psg(ATLAS[0]); ok = ["Atlas", "projet", "UTILISE", "Primavera", "produit"]
    assert R({"1": [ok, ok]}, ps) == [[tuple(ok)]]
    for faux in (["Zeus", "projet", "UTILISE", "Primavera", "produit"], ["Atlas", "dieu", "UTILISE", "Primavera", "produit"], ["Atlas", "projet", "UTILISE"], ["Atlas", "projet", "UTILISE", 5, "produit"], ["planning", "produit", "UTILISE", "Atlas", "projet"], ["Atlas", "projet", "LIE_A", "Projet Atlas", "projet"], ["Prima", "produit", "LIE_A", "Atlas", "projet"], "x", None): assert R({"1": [faux]}, ps) == [[]], faux
    assert R({"1": [["Atlas", "projet", "DÉTRUIT", "Primavera", "produit"]]}, ps)[0][0][2] == "LIE_A"
    assert G.lire_reponse("désolé", ps) is None and G.lire_reponse("[1]", ps) is None and G.lire_reponse('{"1": 5}', ps) == [[]] and G.lire_reponse("{}", ps) == [[]] and G.lire_reponse(None, ps) is None
def test_titre_du_document_admis(): assert R({"1": [["Iris", "projet", "UTILISE", "Paie", "produit"]]}, psg(("fiche Iris.md", "Paie est retenu.")))[0]
def V_(*l): return G.Vue([(i, *x) for i, x in enumerate(l)])
def test_noms_reunis_sans_erreur():
    p = lambda n: (n, "personne", "DIRIGE", "Atlas", "projet"); n = lambda *l: len({k for k, t in V_(*map(p, l)).genre.items() if t == "personne"})
    assert n("Jean Dupont", "DUPONT Jean", "M. Jean Dupont", "J. Dupont", "Dupont") == 1
    assert n("Jean Dupont", "Julie Dupont", "J. Dupont") == 3 and n("Jean Dupont", "Julie Dupont", "Dupont") == 3 and n("Jean Dupont", "Paul Dupont", "J. Dupont") == 2 and n("Jean Dupont", "Jean") == 2 and n("Marie Martin", "Martin Leroy", "Martin") == 2
def test_societe_avec_ou_sans_sarl(): v = V_(("Nordex SARL", "organisation", "FOURNIT", "Paie", "produit"), ("la société Nordex", "organisation", "FOURNIT", "Badge", "produit")); assert len(v.ou["nordex", ""]) == 2
def test_nom_ambigu_ignore(): v = V_(("Jean Dupont", "personne", "DIRIGE", "Atlas", "projet"), ("Julie Dupont", "personne", "DIRIGE", "Iris", "projet")); assert len(v.dans("Que fait Dupont ?")) == 2 and v.dans("Que fait Julie Dupont ?") == [("julie dupont", "personne")] and v.dans("Qui dirige l'Atlas ?") == [("atlas", "")]
def test_dans_le_doute_deux_noeuds():
    p = lambda *l: len({k for k in V_(*[(n, "personne", "DIRIGE", "Atlas", "projet") for n in l]).genre if k[1] == "personne"}); o = lambda *l: V_(*[(n, "organisation", "FOURNIT", "Vis", "produit") for n in l]).ou
    assert p("Thomas Martin", "Martin Thomas") == 2 and p("Thomas MARTIN", "Martin Thomas") == 1 and p("M. Jean Dupont", "Mme Dupont") == 2 and p("Mme Anne Dupont", "Mme Dupont") == 1
    assert len(o("Nordex SA", "Nordex SAS")) == 3 and len(o("Nordex SA", "Nordex")) == 2; v = V_(("Orange", "organisation", "FOURNIT", "Vis", "produit"), ("Orange", "lieu", "LIE_A", "Rhône", "lieu")); assert len(v.dans("Orange ?")) == 2
def test_trois_documents_relies(g):
    ps = psg(*ATLAS); g.remplir(ps); a, t, i = G.completer(g, ps, "Qui appeler chez le fournisseur du logiciel d'Atlas ?", [0]); assert [x for x, _ in a] == [1, 2] and i["graphe"] == 1.0
def test_etapes_du_trajet_jointes(g, monkeypatch):
    monkeypatch.setattr(V, "tri_actif", lambda: True); ps = psg(*ATLAS); g.remplir(ps); vus = []
    def relire(q, l): vus.extend(l); return [3.0 if "412" in x else -9.0 for x in l]
    a, t, i = G.completer(g, ps, "Poste du contact pour le logiciel d'Atlas ?", [], relire); assert [x for x, _ in a] == [0, 1, 2] and list(t) == [2]; assert "Nordex fournit Primavera" in next(x for x in vus if "412" in x)
    m = G.liens_montres(t, {0: 1, 1: 2, 2: 3}); assert [(x["de"], x["relation"], x["vers"], x["source"]) for x in m] == [("Atlas", "utilise", "Primavera", 1), ("Nordex", "fournit", "Primavera", 2)]
def test_hors_sujet_non_ajoute(g, monkeypatch): monkeypatch.setattr(V, "tri_actif", lambda: True); ps = psg(*ATLAS); g.remplir(ps); assert G.completer(g, ps, "Atlas ?", [0], lambda q, l: [-9.0] * len(l))[0] == []
def test_panne_sans_effet(g, monkeypatch):
    monkeypatch.setattr(V, "tri_actif", lambda: True); ps = psg(*ATLAS); g.remplir(ps)
    def boum(q, l): raise OSError("x")
    assert G.completer(g, ps, "Atlas ?", [], boum)[0] == []; g.chemin.write_bytes(b"abime" * 999); E.etat().vues.vues.clear(); assert G.completer(g, ps, "Atlas ?", [])[0] == [] and G.inventaire(g, ps, "Liste les projets", []) == []
def test_nom_partout_ne_relie_rien(g):
    ps = psg(*[("d%d.md" % i, "Kerlann utilise Outil%d." % i) for i in range(40)]); g.remplir(ps, {"d%d.md" % i: [("Kerlann", "organisation", "UTILISE", "Outil%d" % i, "produit")] for i in range(40)}); v = G.vue(g, ps)[0]; assert {i for i, d, _ in v.chemins([("outil3", "")], 3)} == {3}
def test_document_supprime_emporte_ses_liens_pas_ceux_des_autres(g):
    ps = psg(*ATLAS, ("bis.md", "Primavera est fourni par Nordex.")); g.remplir(ps, dict(LIENS, **{"bis.md": [("Nordex", "organisation", "FOURNIT", "Primavera", "produit")]})); reste = [p for p in ps if p["title"] != "contrat.md"]; v = G.vue(g, reste)[0]; assert any(x[0] == ("primavera", "") for x in v.voisins["nordex", ""]); c = sqlite3.connect(g.chemin); assert c.execute("SELECT count(*) FROM lien WHERE file='contrat.md'").fetchone()[0] == 0 and c.execute("SELECT count(*) FROM lien WHERE file='bis.md'").fetchone()[0] == 1; c.close()
def test_document_non_lu_garde_ses_liens(g): ps = psg(*ATLAS); g.remplir(ps); g.epargnes = lambda: ("contrat.md",); g.lire(set(G.cles(ps[:1]))); c = sqlite3.connect(g.chemin); assert {f for f, in c.execute("SELECT DISTINCT file FROM lien")} == {"cr.md", "contrat.md"}; c.close()
def test_inventaire(g):
    ps = psg(*[("d%d.md" % i, "Note.\nNordex%d fournit des vis." % i) for i in range(30)], ("c.md", "Bois Clair est client de Sel."))
    g.remplir(ps, dict({"d%d.md" % i: [("Nordex%d" % i, "organisation", "FOURNIT", "Vis", "produit")] for i in range(30)}, **{"c.md": [("Bois Clair", "organisation", "CLIENT_DE", "Sel", "organisation")]}))
    l = G.inventaire(g, ps, "Liste tous les fournisseurs", [0, 1]); assert len(l) == 24 and all("fournit" in t and t in ps[i]["text"] and i > 1 for i, t in l) and G.inventaire(g, ps, "Liste les retards", []) == [] and [i for i, _ in G.inventaire(g, ps, "Liste tous les clients", [])] == [30]
class Mod:
    def __init__(s, m): s.recus = []; m.setattr(G, "extraire", s); s.rep = lambda p: LIENS.get(p["title"], [])
    def __call__(s, e, m, ps, delai=0, stop=None): s.recus.append([p["title"] for p in ps]); r = [s.rep(p) for p in ps]; return None if None in r else r
def bat(): x = G.Batisseur(); x.configurer(lambda: "m", "http://127.0.0.1:1/v1"); return x
def test_construction_seulement_ce_qui_change(g, monkeypatch):
    m, ps, x = Mod(monkeypatch), psg(*ATLAS), bat()
    while not x.tour(g, lambda: ps): pass
    assert sum(map(len, m.recus)) == 4; m.recus.clear(); assert x.tour(g, lambda: ps) and not m.recus; ps2 = psg(*ATLAS[:3], ("cantine.md", "Le menu du jeudi change.")); assert x.tour(g, lambda: ps2) and m.recus == [["cantine.md"]]
def test_reponse_illisible_abandonnee_apres_deux_essais(g, monkeypatch):
    m, ps, x = Mod(monkeypatch), psg(*ATLAS), bat(); m.rep = lambda p: None if p["title"] == "cr.md" else LIENS.get(p["title"], []); n = 0
    while not x.tour(g, lambda: ps): n += 1; assert n < 12
    v, faits, total = G.vue(g, ps); assert faits == total == 4 and ("nordex", "") in v.voisins and ("atlas", "") not in v.voisins
def test_passage_impossible_n_arrete_pas_les_autres(g, monkeypatch):
    ps, x, n = psg(*ATLAS), bat(), 0
    def e(u, m, l, delai=0, stop=None):
        if any(p["title"] == "cr.md" for p in l): raise httpx.ReadTimeout("x")
        return [LIENS.get(p["title"], []) for p in l]
    monkeypatch.setattr(G, "extraire", e)
    while not x.tour(g, lambda: ps): n += 1; assert n < 15
    assert G.vue(g, ps)[1] == 4 and ("nordex", "") in G.vue(g, ps)[0].voisins
def test_moteur_arrete_rien_n_est_compte(g, monkeypatch):
    ps, x = psg(*ATLAS), bat()
    def e(*a, **k): raise httpx.ConnectError("x")
    monkeypatch.setattr(G, "extraire", e)
    with pytest.raises(httpx.ConnectError): x.tour(g, lambda: ps)
    assert G.vue(g, ps)[1] == 0
def test_question_interrompt_l_extraction(g, monkeypatch):
    ps, x = psg(*ATLAS), bat()
    def e(u, m, l, delai=0, stop=None): x.question(); assert stop(); raise G.Interrompu
    monkeypatch.setattr(G, "extraire", e); assert x.tour(g, lambda: ps) is False and g.lire(set(G.cles(ps)))[0] == {}
def test_un_document_par_demande(g, monkeypatch):
    ps = psg(("a.md", "un"), ("b.md", "trois"), ("a.md", "deux")); m, x = Mod(monkeypatch), bat()
    while not x.tour(g, lambda: ps): pass
    assert m.recus == [["a.md", "a.md"], ["b.md"]]
def test_retire_pendant_l_appel(g, monkeypatch):
    ps, x = psg(*ATLAS), bat(); vie = [ps]; monkeypatch.setattr(G, "extraire", lambda u, m, l, delai=0, stop=None: (vie.__setitem__(0, []), g.effacer(), [LIENS.get(p["title"], []) for p in l])[2]); x.tour(g, lambda: vie[0]); assert not g.chemin.exists(); g.noter(G.cles(ps)[0], [], "m"); assert not g.chemin.exists()
def test_effacer_base_ouverte(g): ps = psg(*ATLAS); g.remplir(ps); d = sqlite3.connect(g.chemin); d.execute("SELECT 1 FROM lien").fetchone(); g.effacer(); d.close(); assert not g.chemin.exists() or g.lire(set(G.cles(ps))) == ({}, [])
def test_bons_passages_gardes_quand_la_place_manque(g, monkeypatch):
    monkeypatch.setattr(G, "CANDIDATS", 12)
    monkeypatch.setattr(V, "tri_actif", lambda: True); ps = psg(*[x for i in range(4) for x in (("p%d.md" % i, "Atlas utilise Outil%d." % i), ("q%d.md" % i, "Fab%d fournit Outil%d." % (i, i)), ("r%d.md" % i, "Fab%d se trouve à Ville%d BON." % (i, i)))])
    g.remplir(ps, {k: v for i in range(4) for k, v in {"p%d.md" % i: [("Atlas", "projet", "UTILISE", "Outil%d" % i, "produit")], "q%d.md" % i: [("Fab%d" % i, "organisation", "FOURNIT", "Outil%d" % i, "produit")], "r%d.md" % i: [("Fab%d" % i, "organisation", "SITUE_A", "Ville%d" % i, "lieu")]}.items()})
    a, t, _ = G.completer(g, ps, "Atlas", [], lambda q, l: [3.0 if "BON" in x else -9.0 for x in l]); assert len(a) == 8 and {2, 5, 8, 11} <= {i for i, _ in a}
def test_inventaire_montre_le_passage_du_role(g): ps = psg(("a.md", "Nordex se trouve à Lyon."), ("b.md", "Nordex fournit les vis.")); g.remplir(ps, {"a.md": [("Nordex", "organisation", "SITUE_A", "Lyon", "lieu")], "b.md": [("Nordex", "organisation", "FOURNIT", "Vis", "produit")]}); assert G.inventaire(g, ps, "Liste les fournisseurs", []) == [(1, "Nordex fournit les vis.")]
def test_flux_lu_et_ferme(monkeypatch):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    ps, vu = psg(ATLAS[0]), {}
    class H(BaseHTTPRequestHandler):
        def do_POST(s):
            vu.update(json.loads(s.rfile.read(int(s.headers["content-length"])))); s.send_response(200); s.end_headers()
            for m in ['{"1":[["Atlas","projet",', '"UTILISE","Primavera","produit"]]}']: s.wfile.write(("data: " + json.dumps({"choices": [{"delta": {"content": m}}]}) + "\n\n").encode())
            s.wfile.write(b"data: [DONE]\n\n")
        def log_message(s, *a): pass
    h = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=h.serve_forever, daemon=True).start(); u = "http://127.0.0.1:%d/v1" % h.server_port
    assert G.extraire(u, "m", ps) == [LIENS["cr.md"]] and vu["stream"] is True
    with pytest.raises(G.Interrompu): G.extraire(u, "m", ps, stop=lambda: True)
    h.shutdown()
def test_base_vide_efface(g): ps = psg(*ATLAS); g.remplir(ps); assert bat().tour(g, lambda: []) and not g.chemin.exists()
@pytest.fixture
def srv(monkeypatch, tmp_path):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    e = {"/health": {"service": "strata"}, "/v1/status": {"loaded": True, "activity": {"requests": 5, "in_flight": 0}}, "/v1/models": {"data": [{"id": "m"}]}, "/slots": []}
    class H(BaseHTTPRequestHandler):
        def do_GET(s): b = json.dumps(e[s.path.split("?")[0]]).encode(); s.send_response(200); s.end_headers(); s.wfile.write(b)
        def log_message(s, *a): pass
    h = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=h.serve_forever, daemon=True).start(); monkeypatch.setattr(V, "VERROU_GPU", str(tmp_path / "verrou")); x = bat(); x.endpoint = "http://127.0.0.1:%d/v1" % h.server_port; x.autre -= 9999; e["x"] = x; e["verrou"] = tmp_path / "verrou"; yield e; h.shutdown()
def test_attend_que_le_modele_soit_libre(srv):
    x, s = srv["x"], srv["/v1/status"]; assert x.libre(); x.miens = 1; s["activity"]["requests"] = 6; assert x.libre(); s["activity"]["requests"] = 7; assert not x.libre(); x.autre -= 9999; s["activity"]["in_flight"] = 1; assert not x.libre(); s["activity"]["in_flight"] = 0; x.autre -= 9999; assert x.libre(); x.question(); assert not x.libre(); x.autre -= 9999; s["loaded"] = False; assert not x.libre(); s["loaded"] = True; srv["verrou"].write_text("x"); assert not x.libre()
def test_attend_aussi_avec_llama(srv):
    x = srv["x"]; srv["/health"] = {"status": "ok"}; assert x.libre(); srv["/v1/models"] = {"data": [{"id": "m", "status": {"value": "unloaded"}}]}; assert not x.libre(); srv["/v1/models"] = {"data": [{"id": "autre", "status": {"value": "loaded"}}]}; assert not x.libre(); srv["/v1/models"] = {"data": [{"id": "m", "status": {"value": "loaded"}}]}; srv["/slots"] = [{"is_processing": True}]; assert not x.libre()
@pytest.fixture
def c(b, monkeypatch):
    dem = []; monkeypatch.setenv("PHNX_RAG_GRAPH", "1"); monkeypatch.setattr(E.etat().batisseur, "demander", lambda g, r: dem.append((g, r))); m = Mod(monkeypatch); b.m = m
    def graphe(u="alice"):
        b.get(u); x = bat()
        while dem:
            g, r = dem.pop()
            while not x.tour(g, r): pass
    def scenario(rel, *reps):
        """Réponses successives du modèle, et recherches enchaînées qu'il propose."""
        l, vus, b.rel = list(reps), [], []
        async def rep(e, m, q, i, s, g="simple"): vus.append([x["title"] for x in s]); a, t = l.pop(0) if len(l) > 1 else l[0]; return t, a
        async def relais(e, m, q, s, manque, faites): b.rel.append((manque, list(faites))); return [x for x in rel if x not in faites]
        monkeypatch.setattr(RP, "answer", rep); monkeypatch.setattr(RP, "relayer", relais); return vus
    b.scenario = scenario; b.graphe = graphe; b.ch = lambda u="alice": b.lib.graphe(u).chemin; yield b
    for u in b.h: b.lib.graphe(u).effacer()
DOC = [(a[:-3], t) for a, t in ATLAS]
def test_dans_le_vrai_chat(c):
    c.put(DOC); e = c.get()["graph"]; assert e["active"] and e["done"] == 0 and e["total"] == 4; c.graphe(); e = c.get()["graph"]; assert (e["done"], e["names"], e["links"]) == (4, 4, 3)
    c.scenario(["logiciel Atlas"], (None, "Atlas [1]"), (True, "ok [2]")); r = c.ask("planning Atlas"); assert "contrat.md" in titres(r) and r["search"].endswith("+liens") and r["links"][0]["de"] == "Atlas" and set(r["sources"][0]) == {"also", "title", "passage", "section", "lieu", "text"}
    l = c.c.get(c.p + "/links?name=Nordex", headers=c.h["alice"]).json(); assert l["nom"] == "Nordex" and {(x["de"], x["vers"]) for x in l["liens"]} == {("Nordex", "Primavera"), ("Léa Roy", "Nordex")}
def test_reponse_complete_aucun_detour(c): c.put(DOC); c.graphe(); v = c.scenario(["Nordex"], (True, "ok [1]")); r = c.ask("planning Atlas"); assert len(v) == 1 and not c.rel and r["queries"] == [] and titres(r) == ["cr.md"]
def test_recherche_enchainee(c):
    c.put(DOC); v = c.scenario(["Primavera fournit"], (False, "Il manque le fournisseur"), (True, "Nordex [2]")); r = c.ask("planning Atlas"); assert v == [["cr.md"], ["cr.md", "contrat.md"]] and r["answer"] == "Nordex [2]" and r["enough"] and r["queries"] == ["Primavera fournit"] and c.rel[0] == ("Il manque le fournisseur", ["planning Atlas"]) and r["check"]["citees"] == [2]
def test_deux_detours_au_plus(c, monkeypatch):
    c.put(DOC + [("e%d" % i, "étape%d suivante" % i) for i in range(5)]); v = c.scenario([], (False, "non")); n = []
    async def relais(*a): n.append(1); return ["étape%d" % len(n)]
    monkeypatch.setattr(RP, "relayer", relais); r = c.ask("planning Atlas"); assert len(n) == 2 and len(v) == 3 and r["enough"] is False and len(r["queries"]) == 2
def test_rien_a_chercher_on_s_arrete(c): c.put(DOC); v = c.scenario([], (False, "non")); r = c.ask("planning Atlas"); assert len(v) == 1 and not r["enough"]
def test_partie_de_reponse(c): c.put(DOC); c.scenario([], (None, "Une partie [1]")); assert c.ask("planning Atlas")["enough"] is True
def test_sans_graphe_les_detours_restent(c, monkeypatch): c.put(DOC); c.graphe(); v = c.scenario(["Primavera fournisseur"], (False, "non"), (True, "Nordex [2]")); monkeypatch.setenv("PHNX_RAG_GRAPH", "0"); r = c.ask("planning Atlas"); assert len(v) == 2 and r["enough"] and r["queries"] and r["links"] == [] and "+liens" not in r["search"]
def test_detours_coupes_le_graphe_reste(c, monkeypatch): c.put(DOC); c.graphe(); v = c.scenario(["Primavera"], (False, "non")); monkeypatch.setenv("PHNX_RAG_CHAINE", "0"); c.ask("planning Atlas"); assert len(v) == 1 and c.get()["graph"]["active"]
def test_detours_coupes(c, monkeypatch): c.put(DOC); v = c.scenario(["Primavera"], (False, "non")); monkeypatch.setenv("PHNX_RAG_CHAINE", "0"); c.ask("planning Atlas"); assert len(v) == 1 and not c.rel
def test_sujet_du_document(c):
    t = "Compte rendu, chantier Tilleuls\n" + "mot " * 400 + "\nLe scanner SC-01 relève les combles."; p = P.decouper([{"title": "cr.txt", "text": t, "file": "f"}]); assert p[0]["sujet"] == "" and p[-1]["sujet"] == "Compte rendu, chantier Tilleuls" and "Tilleuls" in P.contenu(p[-1])
    assert R({"1": [["Tilleuls", "projet", "UTILISE", "SC-01", "produit"]]}, p[-1:])[0]; assert P.sujet("un long paragraphe " * 20) == "" and P.sujet("a\tb\nc\td") == "" and P.sujet("# FAQ", "FAQ.md") == "" and P.sujet("=== Page 1 ===\nBail 2024") == "Bail 2024" and P.sujet("") == ""
    c.put([("cr", t)]); assert titres(c.ask("Tilleuls scanner"))[0] == "cr.md"
@pytest.mark.parametrize("brut,attendu,etat", [("[INCOMPLET] Une partie [1].", "Une partie [1].", None), ("**[INCOMPLETE]** Half.", "Half.", None), ("Voici. [INCOMPLET] Reste.", "Voici.\n\nReste.", None), ("[PREUVES INSUFFISANTES] Non.", "Non.", False), ("[PREUVES INSUFFISANTS] Non.", "Non.", False), ("Tout [1].", "Tout [1].", True), ("Le dossier est incomplet.", "Le dossier est incomplet.", True), ("Partiel ou total, le loyer reste dû.", "Partiel ou total, le loyer reste dû.", True)])
def test_marqueurs(brut, attendu, etat):
    import asyncio; from http.server import BaseHTTPRequestHandler, HTTPServer
    class H(BaseHTTPRequestHandler):
        def do_POST(s): s.rfile.read(int(s.headers["content-length"])); b = json.dumps({"choices": [{"message": {"content": brut}}]}).encode(); s.send_response(200); s.end_headers(); s.wfile.write(b)
        def log_message(s, *a): pass
    h = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=h.serve_forever, daemon=True).start()
    try: assert asyncio.run(VRAI("http://127.0.0.1:%d/v1" % h.server_port, "m", "q", "", [])) == (attendu, etat)
    finally: h.shutdown()
def test_liste_d_un_nom_cite_partout(g):
    ps = psg(("a.md", "Le projet Atlas utilise Robustra."), *[("d%d.md" % i, "Remplissage. " * 30 + "\nLe chantier %d est calculé avec ROBUSTRA ici." % i) for i in range(5)]); g.remplir(ps, {"a.md": [("Atlas", "projet", "UTILISE", "Robustra", "produit")]})
    l = G.inventaire(g, ps, "Sur quels chantiers sert Robustra ?", [0, 2]); assert [i for i, _ in l] == [1, 3, 4, 5] and all("ROBUSTRA" in t and len(t) <= 260 and t in ps[i]["text"] for i, t in l)
def test_ligne_technique_retiree():
    f = lambda t: P.suites(t, "q"); assert f('Il manque le téléphone [1].\n\nRECHERCHES: ["Nordex contact", "Nordex téléphone"]') == ("Il manque le téléphone [1].", ["Nordex contact", "Nordex téléphone"]) and f("Non.\n**RECHERCHES :** []") == ("Non.", []) and f("Rien de plus [1].") == ("Rien de plus [1].", None)
    assert f('Non [1].\n\nRECHERCHES: [\n  ["Géo-Sonde téléphone contact"],\n  ["fiche SV-1"]\n]') == ("Non [1].", ["Géo-Sonde téléphone contact", "fiche SV-1"]) and f("Non.\nRECHERCHES: « Nordex contact »") == ("Non.", ["Nordex contact"]) and f('Non.\nRECHERCHES: ["q"]') == ("Non.", [])
    assert f('Non.\nRECHERCHES: ["recherche", "SV-12", "Nordex contact"]')[1] == ["SV-12", "Nordex contact"]
    assert f('x\nRECHERCHES: ```json\n["a b c"]\n```') == ("x", ["a b c"]) and f("SEARCHES: [cassé") [1] in ([], None) and f("Les recherches: deux [1] sont finies.")[1] is None and f("Bilan.\nRecherches : trois ans.")[1] is None and f("Bilan.\nRECHERCHES: trois ans de travaux.")[1] is None
def test_suite_ecrite_dans_la_reponse(c): c.put(DOC); v = c.scenario(["jamais demandé"], (False, 'Il manque qui fournit.\nRECHERCHES: ["Nordex fournit"]'), (True, "Nordex [2]")); r = c.ask("planning Atlas"); assert not c.rel and r["queries"] == ["Nordex fournit"] and r["answer"] == "Nordex [2]" and v[1][:2] == ["cr.md", "contrat.md"]
def test_aucune_suite_possible(c): c.put(DOC); v = c.scenario(["x"], (False, "Absent.\nRECHERCHES: []")); r = c.ask("planning Atlas"); assert not c.rel and len(v) == 1 and r["answer"] == "Absent." and not r["enough"]
def test_panne_au_second_tour_garde_la_premiere(c, monkeypatch):
    c.put(DOC); c.scenario(["Primavera fournit"], (None, "Partie utile [1]")); un = RP.answer; n = []
    async def rep(*a):
        n.append(1)
        if len(n) > 1: raise RP.HTTPException(503, "x")
        return await un(*a)
    monkeypatch.setattr(RP, "answer", rep); r = c.ask("planning Atlas"); assert r["answer"] == "Partie utile [1]" and titres(r) == ["cr.md"] and len(n) == 2
def test_trop_long_au_second_tour(c, monkeypatch):
    import asyncio; c.put(DOC); c.scenario(["Primavera fournit"], (None, "Partie utile [1]")); un = RP.answer; n = []
    async def rep(*a):
        n.append(1)
        if len(n) > 1: await asyncio.sleep(30)
        return await un(*a)
    monkeypatch.setattr(RP, "answer", rep); monkeypatch.setattr(RP, "DUREE_MAX", 4); t = time.time(); r = c.ask("planning Atlas"); assert r["answer"] == "Partie utile [1]" and time.time() - t < 12
def test_partie_jamais_remplacee_par_rien(c): c.put(DOC); c.scenario(["Primavera fournit"], (None, "Partie utile [1]"), (False, "Rien.")); r = c.ask("planning Atlas"); assert r["answer"] == "Partie utile [1]" and titres(r) == ["cr.md"]
def test_moteur_en_panne_passage_garde(g, monkeypatch):
    ps, x = psg(*ATLAS), bat()
    def e(*a, **k): raise httpx.HTTPStatusError("x", request=None, response=httpx.Response(code[0]))
    monkeypatch.setattr(G, "extraire", e)
    for code in ([503], [500], [429], [404]):
        with pytest.raises(httpx.HTTPStatusError): x.tour(g, lambda: ps)
    assert G.vue(g, ps)[1] == 0; code = [400]
    for _ in range(20): x.tour(g, lambda: ps)
    assert G.vue(g, ps)[1] == 4
def test_texte_legitime_garde(): f = lambda t: P.suites(t, "q", False); assert f("Bilan.\nRECHERCHES: [1] trois ans de travaux [2].")[1] is None and f('RECHERCHES: "sols" et "eau" ont été menées [1].') == ('RECHERCHES: "sols" et "eau" ont été menées [1].', None) and f('Oui [1].\nRECHERCHES: ["a b"]')[0] == "Oui [1]."
def test_sujet_pas_une_salutation(): assert P.sujet("Bonjour,\nCompte rendu du chantier Iris\nTexte") == "Compte rendu du chantier Iris" and P.sujet("CONFIDENTIEL\nBail du local Nord\nx") == "Bail du local Nord" and P.sujet("De : a@b.fr\nÀ : c\nDate : 3\nBonjour") == "" and P.sujet("Compte rendu, projet Iris\nx") == "Compte rendu, projet Iris" and P.sujet("Demande de congés\nx") == "Demande de congés"
def test_quelles_questions_sont_des_listes(): assert all(map(G.liste, ("Sur quels chantiers sert Robustra ?", "Quelles sont nos sociétés, quelles entreprises ?", "Où Acoustique Delta intervient-il ?"))) and not any(map(G.liste, ("Quels numéros composer pour Nordex ?", "Où est le siège ?", "Quelles vis pour le bois ?")))
def test_grosse_base_page_allegee(c, monkeypatch):
    c.put(DOC); d = c.get()["documents"]; assert all(x["chars"] == len(x["text"]) for x in d); monkeypatch.setattr(RB, "ALLEGE", 10); b = c.lib.read("alice"); b["documents"][0]["readonly"] = True; e = c.lib.status("alice", b)["documents"]; assert e[0]["text"] == "" and e[0]["chars"] > 0 and e[1]["text"] and b["documents"][0]["text"]
def test_reponse_reduite_a_un_numero():
    import asyncio; from http.server import BaseHTTPRequestHandler, HTTPServer; n = []
    class H(BaseHTTPRequestHandler):
        def do_POST(s): n.append(s.rfile.read(int(s.headers["content-length"]))); b = json.dumps({"choices": [{"message": {"content": "[1] [2]" if len(n) == 1 else "Dix jours [1]."}}]}).encode(); s.send_response(200); s.end_headers(); s.wfile.write(b)
        def log_message(s, *a): pass
    h = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=h.serve_forever, daemon=True).start()
    try: assert asyncio.run(VRAI("http://127.0.0.1:%d/v1" % h.server_port, "m", "q", "", [])) == ("Dix jours [1].", True) and len(n) == 2 and "toutes lettres" in json.loads(n[1])["messages"][1]["content"]
    finally: h.shutdown()
def test_un_membre_ne_voit_pas_l_autre(c): c.put(DOC); c.graphe(); assert c.c.get(c.p + "/links?name=Nordex", headers=c.h["bob"]).json()["liens"] == [] and c.get("bob")["graph"]["names"] == 0 and c.ch("alice") != c.ch("bob") and c.get()["graph"]["names"] == 4
def test_document_retire_disparait(c): c.put(DOC); c.graphe(); d = c.get(); d["documents"] = [x for x in d["documents"] if x["title"] != "contrat.md"]; assert c.c.put(c.p, headers=c.h["alice"], json=d).status_code == 200; assert c.c.get(c.p + "/links?name=Primavera", headers=c.h["alice"]).json()["liens"][0]["de"] == "Atlas"; d = sqlite3.connect(c.ch()); assert d.execute("SELECT count(*) FROM lien").fetchone()[0] == 2; d.close()
def test_coupe(c, monkeypatch): c.put(DOC); c.graphe(); monkeypatch.setenv("PHNX_RAG_GRAPH", "0"); r = c.ask("planning Atlas"); assert titres(r) == ["cr.md"] and r["links"] == [] and not c.get()["graph"]["active"] and c.c.get(c.p + "/links?name=Nordex", headers=c.h["alice"]).json()["liens"] == []
def test_journal_sans_contenu(c): c.put(DOC); c.graphe(); c.scenario(["Primavera fournisseur"], (False, "rien"), (True, "Nordex [2]")); c.ask("planning Atlas"); t = (c.lib.folder / "rag_journal.jsonl").read_text(encoding="utf-8").splitlines()[-1]; assert not any(m in t for m in ("Atlas", "Primavera", "Nordex", "cr.md")) and "ajoutes" in t and '"relais": 1' in t
def test_graphe_coupe_par_defaut(monkeypatch): monkeypatch.delenv("PHNX_RAG_GRAPH", raising=False); monkeypatch.delenv("PHNX_RAG_CHAINE", raising=False); assert not G.actif() and G.enchaine()
