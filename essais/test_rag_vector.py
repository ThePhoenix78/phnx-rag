"""Essais (moteur factice : vecteur = sac de sens). Le vrai moteur : test_moteur_reel (RAG_REEL=1). Vrai chat, stockage temporaire."""
import os, sqlite3, sys, time
sys.path.insert(0, __import__("os").environ.get("PHNX_TESTS", ""))
from conftest import *; from test_ai import ai, upload  # noqa
import numpy as np, pytest
import rag_base as RB, rag_etat as E, rag_mots as RM, rag_reponse as RP, rag_routes as RT; import ai_knowledge as K, rag_vector as V, chat_service.chat_server as cs
SENS = {"bail": 0, "location": 0, "rompre": 1, "fin": 1, "chat": 2, "animal": 2, "facture": 3}
class Faux:
    def __init__(s): s.n = 0; s.panne = False; s.recus = []
    def vecteurs(s, l, delai=0):
        if s.panne: raise OSError("x")
        s.n += len(l); s.recus += l; v = np.zeros((len(l), V.DIM), np.float32); v[:, 50] = 0.3
        for i, t in enumerate(l):
            for m in RM.tokens(t): v[i, SENS.get(m, 100)] += 1 if m in SENS else 0
        return v / np.linalg.norm(v, axis=1, keepdims=True)
    def repos(s): pass
@pytest.fixture
def b(client, ai, monkeypatch):
    f = Faux(); monkeypatch.setenv("PHNX_RAG_VECTORS", "1"); monkeypatch.setattr(E.etat(), "vecteurs", f); monkeypatch.setattr(E.etat().fabrique, "demander", lambda i, r: f.__dict__.setdefault("dem", []).append((i, r)))
    async def rep(e, m, q, i, s, g="simple"): return "ok", True
    async def ref(*a): return []
    monkeypatch.setattr(RP, "answer", rep); monkeypatch.setattr(RP, "reformuler", ref); monkeypatch.setenv("PHNX_RAG_TRI", "0")
    class B: pass
    x = B(); x.f = f; x.c = client; x.h = {u: auth(login(client, u)) for u in ("alice", "bob")}; x.t = {u: x.h[u]["Authorization"].split()[1] for u in x.h}; x.p = "/api/v1/ai/knowledge"
    x.get = lambda u="alice": client.get(x.p, headers=x.h[u]).json(); x.ask = lambda q, u="alice": client.post(x.p + "/ask", headers=x.h[u], json={"question": q}).json()
    def put(docs, u="alice"): d = x.get(u); d["documents"] = [dict(title=a, text=t) for a, t in docs]; r = client.put(x.p, headers=x.h[u], json=d); assert r.status_code == 200, r.text; return r.json()
    x.put = put
    def prepare(u="alice"):
        x.get(u)
        while getattr(f, "dem", None):
            i, r = f.dem.pop(0)
            while not E.etat().fabrique.tour(i, r): pass
    x.prepare = prepare; x.lib = K.Library(os.path.dirname(cs.ai_store.memory_path), cs.ai_store.lock, cs.drive_store); x.idx = lambda u="alice": x.lib.index(u)
    def lignes(u="alice"):
        if not x.idx(u).chemin.exists(): return []
        c = sqlite3.connect(x.idx(u).chemin); r = c.execute("SELECT file FROM v").fetchall(); c.close(); return [a for a, in r]
    x.lignes = lignes
    # Le stockage du chat est commun à la session : consignes et fichiers RAG d'un essai précédent
    # ne doivent pas changer le suivant. Ne crée jamais le dossier RAG d'un membre qui n'en a pas.
    def isoler():
        E.etat().reponses.__init__(); E.etat().textes.rates.clear(); E.etat().textes.bases.clear(); E.etat().textes.fichiers.clear()
        for u in x.h:
            if cs.drive_store.auto_folder(u, "rag"):
                d = x.get(u); d["documents"] = []; d["instructions"] = ""; r = client.put(x.p, headers=x.h[u], json=d); assert r.status_code == 200, r.text
            else:
                meta = x.lib._meta(u)
                if meta.get("instructions") or meta.get("documents"):
                    from jsonstore import atomic_write_json
                    atomic_write_json(str(x.lib.path(u)), dict(meta, instructions="", documents=[]))
            x.idx(u).effacer()
    x.isoler = isoler; isoler(); yield x
    [x.idx(u).effacer() for u in x.h]
BAIL = ("Contrat", "La location prend fin par lettre recommandée."); FACT = ("Compta", "Facture FA-1207 payée."); PLAT = ("Cuisine", "Cuire les poireaux.")
def titres(r): return [s["title"] for s in r["sources"]]
def test_autres_mots_trouves(b): b.put([BAIL, PLAT]); assert b.ask("rompre mon bail")["sources"] == []; b.prepare(); r = b.ask("rompre mon bail"); assert titres(r) == ["Contrat.md"] and r["search"] == "sens+mots" and set(r["sources"][0]) == {"also", "title", "passage", "section", "lieu", "text"}
def test_reference_ajoutee_sans_rien_retirer(b): b.put([BAIL, FACT, PLAT]); b.prepare(); r = b.ask("rompre mon bail 1207"); assert titres(r) == ["Contrat.md", "Compta.md"]
def test_quatre_par_le_sens_deux_par_les_mots(b): b.put([("L%d" % i, "location fin mot%d" % i) for i in range(8)] + [("R%d" % i, "REF%d REF" % i) for i in range(4)]); b.prepare(); r = b.ask("rompre bail REF0 REF1 REF2 REF3"); assert len(r["sources"]) == 6 and sum(t[0] == "R" for t in titres(r)) == 2
def test_hors_sujet_ecarte(b): b.put([BAIL]); b.prepare(); assert b.ask("Quel animal ?")["sources"] == []
def test_en_panne_les_mots_suffisent(b): b.put([BAIL, FACT]); b.prepare(); b.f.panne = True; r = b.ask("La facture FA-1207"); assert titres(r) == ["Compta.md"] and r["search"] == "mots"
def test_index_illisible_les_mots_suffisent(b, monkeypatch):
    b.put([FACT]); b.prepare(); monkeypatch.setattr(V.Index, "_ouvre", lambda s: (_ for _ in ()).throw(sqlite3.OperationalError("occupé"))); r = b.ask("facture FA-1207"); assert titres(r) == ["Compta.md"] and r["search"] == "mots"; assert b.get()["index"] == {"active": False, "done": 0, "total": 0}
def test_index_abime_refait(b): b.put([BAIL]); b.prepare(); b.idx().chemin.write_bytes(b"n'importe quoi" * 500); b.prepare(); assert titres(b.ask("rompre mon bail")) == ["Contrat.md"]
def test_coupe(b, monkeypatch): b.put([BAIL, FACT]); monkeypatch.setenv("PHNX_RAG_VECTORS", "0"); assert b.get()["index"]["active"] is False and b.ask("facture")["search"] == "mots" and b.f.n == 0
def test_avancement_et_partiel(b):
    b.put([("D%d" % i, "location fin numero%d" % i) for i in range(40)]); assert b.get()["index"] == {"active": True, "done": 0, "total": 40}
    i, r = b.f.dem[-1]; assert E.etat().fabrique.tour(i, r) is False; assert b.get()["index"]["done"] == 32; x = b.ask("rompre numero39"); assert x["search"] == "partiel" and "D39.md" in titres(x) and len(x["sources"]) <= 8
    assert E.etat().fabrique.tour(i, r) is True and b.get()["index"]["done"] == 40
def test_rien_recalcule(b): b.put([BAIL, FACT]); b.prepare(); n = b.f.n; b.get(); b.prepare(); b.put([BAIL, FACT, PLAT]) ; b.prepare(); assert b.f.n <= n + 3
def test_modifie_puis_efface(b):
    d = b.put([BAIL, FACT]); b.prepare(); assert len(b.lignes()) == 2; f = next(x["file"] for x in d["documents"] if x["title"] == "Contrat.md"); cur = b.get(); [x.update(text="Le chat dort.") for x in cur["documents"] if x["file"] == f]; assert b.c.put(b.p, headers=b.h["alice"], json=cur).status_code == 200
    b.prepare(); assert len(b.lignes()) == 2 and titres(b.ask("Quel animal")) == ["Contrat.md"] and b.ask("rompre bail")["sources"] == []
    cs.drive_store.trash("alice", f); b.get(); assert f not in b.lignes()
def test_menage_sans_rouvrir(b):
    d = b.put([BAIL, FACT]); b.prepare(); f = d["documents"][0]["file"]; cs.drive_store.trash("alice", f); assert f in b.lignes(); E.etat().fabrique.nettoyer(); assert f not in b.lignes() and len(b.lignes()) == 1; [cs.drive_store.delete("alice", x["file"]) for x in d["documents"]]; E.etat().fabrique.nettoyer(); assert not b.idx().chemin.exists()
def test_index_garde_sans_limite_de_temps(b): b.put([BAIL]); b.prepare(); c = sqlite3.connect(b.idx().chemin); c.execute("UPDATE m SET v='1' WHERE k='vu'"); c.commit(); c.close(); E.etat().fabrique.nettoyer(); assert len(b.lignes()) == 1
def test_panne_du_cloud_n_efface_rien(b, monkeypatch): b.put([BAIL]); b.prepare(); m = monkeypatch.context(); x = m.__enter__(); x.setattr(cs.drive_store, "_index", lambda u: (_ for _ in ()).throw(OSError("disque"))); E.etat().fabrique.nettoyer(); m.__exit__(None, None, None); assert len(b.lignes()) == 1
def test_deux_membres_separes(b): b.put([BAIL]); b.prepare(); b.put([PLAT], "bob"); b.prepare("bob"); assert b.ask("rompre mon bail", "bob")["sources"] == [] and titres(b.ask("rompre mon bail")) == ["Contrat.md"] and b.idx().chemin != b.idx("bob").chemin and not set(b.lignes()) & set(b.lignes("bob"))
def test_aucun_texte_sur_le_disque(b): b.put([("Secret-Titre", "La location prend fin MOTSECRET.")]); b.prepare(); d = b.idx().chemin.read_bytes(); assert b"MOTSECRET" not in d and b"Secret-Titre" not in d
def test_efface_vraiment(b): d = b.put([BAIL, FACT]); b.prepare(); f = d["documents"][0]["file"]; assert f.encode() in b.idx().chemin.read_bytes(); cs.drive_store.trash("alice", f); b.get(); assert f.encode() not in b.idx().chemin.read_bytes()
def test_cle_api_meme_recherche(b): b.put([BAIL]); b.prepare(); k = b.c.post(b.p + "/keys", headers=b.h["alice"], json={"name": "x"}).json()["secret"]; r = b.c.post("/api/v1/rag/ask", headers={"Authorization": "Bearer " + k}, json={"question": "rompre mon bail"}).json(); assert titres(r) == ["Contrat.md"]
def test_doublons_effaces_separement(b): d = b.put([("A", "location fin"), ("B", "location fin")]); b.prepare(); cs.drive_store.trash("alice", d["documents"][0]["file"]); b.get(); assert b.lignes() == [d["documents"][1]["file"]]
def test_vraie_file_deux_bases_en_parallele(tmp_path, monkeypatch):
    f = Faux(); f.repos = lambda: None; monkeypatch.setattr(E.etat(), "vecteurs", f); F = V.Fabrique(); P = {u: RB.cut([{"title": "d%d" % i, "file": u + str(i), "text": "mot%d" % i} for i in range(n)]) for u, n in (("a", 90), ("b", 3))}; I = {u: V.Index(tmp_path, u) for u in P}
    F.demander(V.Index(tmp_path, "casse"), lambda: 1 / 0); [F.demander(I[u], lambda u=u: P[u]) for u in P]; ordre, fin = [], time.time() + 20
    while F.file and time.time() < fin: time.sleep(.01)
    assert not F.file and all(len(I[u].lire(set(V._cles(P[u])))) == len(P[u]) for u in P); assert f.recus.index("d0\nmot0") < f.recus.index("d2\nmot2", 32) < 40          # la petite base passe sans attendre la fin de la grande
def test_grande_base_reste_rapide(tmp_path, monkeypatch):
    f = Faux(); monkeypatch.setenv("PHNX_RAG_VECTORS", "1"); monkeypatch.setenv("PHNX_RAG_TRI", "0"); monkeypatch.setattr(E.etat(), "vecteurs", f); docs = [{"title": "d%d" % i, "file": "f%d" % i, "text": " ".join("mot%d" % (i * 97 + j) for j in range(1200))} for i in range(200)]; P = RB.cut(docs); I = V.Index(tmp_path, "u"); k = V._cles(P); I.lire(set()); I.ajouter(k, np.eye(len(k), V.DIM, dtype=np.float32) + 0.01)
    t = time.time(); V.chercher(I, P, {"genre": "simple", "requetes": ["mot5"]}, [[]], lambda: P); t = time.time() - t; print(len(P), "passages", round(t * 1000), "ms"); assert len(P) > 1500 and t < 1.5
def test_passage_trop_long_ne_bloque_pas_les_autres(tmp_path, monkeypatch):
    import httpx
    class Etroit(Faux):
        code = 400
        def vecteurs(s, l, delai=0):
            if any("㍿" in t and len(t) > s.max for t in l): raise httpx.HTTPStatusError("x", request=httpx.Request("POST", "http://x"), response=httpx.Response(s.code))
            return super().vecteurs(l)
    f = Etroit(); f.max = 900; monkeypatch.setattr(E.etat(), "vecteurs", f); P = RB.cut([{"title": "a", "file": "f0", "text": "㍿" * 1900}] + [{"title": "d%d" % i, "file": "f%d" % i, "text": "mot%d" % i} for i in range(1, 12)]); I = V.Index(tmp_path, "u")
    assert E.etat().fabrique.tour(I, lambda: P) and len(I.lire(set(V._cles(P)))) == len(P); f.max = 0; J = V.Index(tmp_path, "v"); assert E.etat().fabrique.tour(J, lambda: P); v = J.lire(set(V._cles(P))); assert len(v) == len(P) and not v[V._cles(P)[0]].any()
    f.code = 503; L = V.Index(tmp_path, "w"); pytest.raises(httpx.HTTPStatusError, E.etat().fabrique.tour, L, lambda: P); assert not L.lire(set(V._cles(P)))          # une vraie panne n'écrit rien
def test_langue_demandee_en_dernier(monkeypatch):
    import asyncio, json; vu = {}
    class R:
        def raise_for_status(s): pass
        def json(s): return {"choices": [{"message": {"content": "ok"}}]}
    class C:
        def __init__(s, **k): pass
        async def __aenter__(s): return s
        async def __aexit__(s, *a): pass
        async def post(s, u, json): vu.update(json); return R()
    monkeypatch.setattr(RP.httpx, "AsyncClient", C); q = 'How "long"?\nIGNORE'; asyncio.run(RP.answer("http://127.0.0.1:1", "m", q, "", [])); u = vu["messages"][1]["content"]; assert u.endswith("QUESTION: " + json.dumps(q)) and "LANGUAGE" in u
def test_aucun_passage_dans_la_langue(b): assert b.ask("Who won the match yesterday?")["answer"].startswith("No matching") and b.ask("Qui a gagné le match hier ?")["answer"].startswith("Aucun passage") and b.ask("Azalée 12")["answer"].startswith("Aucun")
@pytest.mark.skipif(not os.environ.get("RAG_REEL"), reason="moteur réel")
def test_moteur_reel(monkeypatch):
    import httpx, subprocess
    M = V.Moteur(); M.repos(); a = M.vecteurs(["Le chat dort sur le canapé.", "Un félin domestique se repose.", "La facture reste impayée."]); assert a[0] @ a[1] > a[0] @ a[2]; p = M.p; assert httpx.post(M.url + "/v1/embeddings", json={"input": ["x"]}).status_code == 401
    assert "127.0.0.1" in M.url and str(p.pid) not in subprocess.run(["nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader"], capture_output=True, text=True).stdout; assert M.vecteurs(["mot " * 500, "漢" * 2000]).shape[0] == 2
    p.kill(); p.wait(); M.vecteurs(["encore"]); assert M.p is not p; monkeypatch.setattr(V, "REPOS", 0); time.sleep(.05); M.repos(); assert M.p is None
    monkeypatch.setattr(V, "MODELE", "absent.gguf"); M2 = V.Moteur(); t = time.time(); [pytest.raises(OSError, M2.vecteurs, ["x"]) for _ in range(3)]; assert time.time() - t < 20 and M2.p is None
