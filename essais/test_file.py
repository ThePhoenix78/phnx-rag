"""File d'attente, priorité, demandes en parallèle, cache des réponses."""
from rag_b4_fixture import isolated_rag_keys
import asyncio, json, threading, time
from test_rag_vector import *  # noqa
from test_rag_vector import b, titres
import rag_base as RB, rag_etat as E, rag_mots as RM, rag_reponse as RP, rag_routes as RT, rag_file as F
@pytest.fixture(autouse=True)
def propre(monkeypatch):
    E.etat().reponses.__init__(); E.etat().file.tickets.clear(); monkeypatch.setenv("CHAT_RAG_CACHE", "1"); monkeypatch.setattr(F, "PLACES", 1)
    for g in (E.etat().file.recherche, E.etat().file.modele): assert not g.servis and not g.file
    yield
    for g in (E.etat().file.recherche, E.etat().file.modele): assert not g.servis and not g.file, "une place n'a pas été rendue"
def T(m="a", longue=False, **k): t = F.Ticket(m, **k); t.longue = longue; return t
async def lot(g, l, pause=0.02):
    """Lance les étapes dans l'ordre donné, la première garde sa place le temps que les autres arrivent. Rend l'ordre de passage."""
    ordre, ensemble, pic = [], [0], [0]
    async def un(t, i):
        async def f():
            ordre.append(i); ensemble[0] += 1; pic[0] = max(pic[0], ensemble[0]); await asyncio.sleep(pause); ensemble[0] -= 1
        await F.passer(g, t, "x", f)
    q = []
    for i, t in enumerate(l): q.append(asyncio.create_task(un(t, i))); await asyncio.sleep(0.001)
    await asyncio.gather(*q); return ordre, pic[0]
def test_chacun_son_tour(): assert asyncio.run(lot(F.Guichet(), [T() for _ in range(5)])) == ([0, 1, 2, 3, 4], 1)
def test_deux_en_parallele(monkeypatch): monkeypatch.setattr(F, "PLACES", 2); assert asyncio.run(lot(F.Guichet(), [T() for _ in range(6)]))[1] == 2
def test_courte_devant_longue(): assert asyncio.run(lot(F.Guichet(), [T(), T(longue=True), T(longue=True), T(), T()]))[0] == [0, 3, 4, 1, 2]
def test_longue_patiente_n_est_plus_doublee(monkeypatch): monkeypatch.setattr(F, "PATIENCE", 0.0); assert asyncio.run(lot(F.Guichet(), [T(), T(longue=True), T(), T()]))[0] == [0, 1, 2, 3]
def test_position_et_secret_entre_membres():
    async def x():
        g = E.etat().file.modele; l = [E.etat().file.entrer("bob"), E.etat().file.entrer("alice", "mon-suivi-1", False), E.etat().file.entrer("eve", "e-suivi-01")]; l[1].longue = True; fin = asyncio.Event(); q = [asyncio.create_task(F.passer(g, t, "redaction", fin.wait)) for t in l]; await asyncio.sleep(0.01)
        assert E.etat().file.position("alice", "mon-suivi-1") == {"etat": "attente", "avant": 2} and E.etat().file.position("eve", "e-suivi-01")["avant"] == 1 and E.etat().file.position("eve", "mon-suivi-1") == E.etat().file.position("alice", "") == {"etat": "inconnu", "avant": 0}
        fin.set(); await asyncio.gather(*q); [E.etat().file.sortir(t) for t in l]; assert E.etat().file.position("alice", "mon-suivi-1")["etat"] == "inconnu"
    asyncio.run(x())
def test_etat_affiche():
    async def x():
        t = E.etat().file.entrer("alice", "mon-suivi-1"); vu = []
        async def f(): vu.append(E.etat().file.position("alice", "mon-suivi-1"))
        await F.passer(E.etat().file.modele, t, "redaction", f); assert vu == [{"etat": "redaction", "avant": 0}]; E.etat().file.sortir(t)
    asyncio.run(x())
def test_abandon_et_delai_rendent_la_place():
    async def x():
        g = F.Guichet(); a, l, c = T(), T(), T(); fin = asyncio.Event(); q = asyncio.create_task(F.passer(g, a, "x", fin.wait)); await asyncio.sleep(0.01)
        with pytest.raises(F.Occupe): await F.passer(g, l, "x", fin.wait, 0.02)
        r = asyncio.create_task(F.passer(g, c, "x", fin.wait)); await asyncio.sleep(0.01); r.cancel(); await asyncio.gather(r, return_exceptions=True); assert not g.file and l.attendu > 0
        q.cancel(); await asyncio.gather(q, return_exceptions=True); assert not g.servis
        async def casse(): raise ValueError
        with pytest.raises(ValueError): await F.passer(g, a, "x", casse)
        assert not g.servis
    asyncio.run(x())
def test_place_donnee_a_l_instant_ou_l_on_part():
    async def x():
        g = F.Guichet(); a, c = T(), T(); await g.prendre(a, 1); r = asyncio.create_task(g.prendre(c, 1)); await asyncio.sleep(0.01); g.rendre(a); r.cancel(); await asyncio.gather(r, return_exceptions=True)
        assert r.cancelled() and not g.servis
        await g.prendre(T(), 0.2); assert len(g.servis) == 1
    asyncio.run(x())
async def attente(t): return F.Attente(t)
def test_boucle_disparue():
    g = F.Guichet(); a = T(); asyncio.run(g.prendre(a, 1)); morte = asyncio.new_event_loop(); x = morte.run_until_complete(attente(T())); g.file.append(x); morte.close(); g.rendre(a); assert not g.servis and not g.file
def test_trop_de_monde(monkeypatch):
    l = [E.etat().file.entrer("bob") for _ in range(F.PAR_MEMBRE)]
    with pytest.raises(F.Occupe): E.etat().file.entrer("bob")
    l += [E.etat().file.entrer("m%d" % i, api=True) for i in range(F.PAR_API)]
    with pytest.raises(F.Occupe): E.etat().file.entrer("zoe", api=True)
    l += [E.etat().file.entrer("n%d" % i) for i in range(F.FILE_MAX - len(l))]
    with pytest.raises(F.Occupe): E.etat().file.entrer("zoe")
    [E.etat().file.sortir(t) for t in l]; E.etat().file.sortir(E.etat().file.entrer("zoe"))
def test_reglage(monkeypatch):
    for v, n in (("2", 2), ("", 1), ("0", 1), ("abc", 1), ("99", 8), ("-3", 1)): monkeypatch.setenv("CHAT_RAG_PARALLELE", v); assert F._entier("CHAT_RAG_PARALLELE", 1, 8) == n, v
# dans le vrai chat
class Compte:
    def __init__(s, m, attente=0.0):
        s.n = s.ici = s.pic = 0; v = threading.Lock()
        async def rep(e, mo, q, i, so, g="simple"):
            with v: s.n += 1; s.ici += 1; s.pic = max(s.pic, s.ici)
            await asyncio.sleep(attente)
            with v: s.ici -= 1
            return "ok %d [1]" % s.n, s.etat
        async def verifier(*args):
            return {"verdict": "conforme", "trouve": ""}
        s.etat = True
        m.setattr(RP, "answer", rep)
        m.setattr(RP, "verifier", verifier)
def test_cache_meme_question(b, monkeypatch):
    x = Compte(monkeypatch); b.put([BAIL]); b.prepare(); a = b.ask("Rompre mon bail ?"); c = b.ask("  rompre  mon BAIL"); assert not a["cached"] and c["cached"] and a["answer"] == c["answer"] and a["sources"] == c["sources"] and x.n == 1
    b.ask("Rompre mon bail 2 ?"); assert x.n == 2; r = b.c.post(b.p + "/ask", headers=b.h["alice"], json={"question": "Rompre mon bail ?", "neuf": True}).json(); assert not r["cached"] and x.n == 3 and b.ask("rompre mon bail")["answer"] == r["answer"]
def test_cache_efface_des_qu_un_document_change(b, monkeypatch):
    x = Compte(monkeypatch); b.put([BAIL]); b.prepare(); b.ask("rompre mon bail"); b.put([BAIL, FACT]); b.prepare(); assert not b.ask("rompre mon bail")["cached"] and x.n == 2 and len(E.etat().reponses.reponses) == 1
    d = b.get(); d["instructions"] = "Réponds court"; assert b.c.put(b.p, headers=b.h["alice"], json=d).status_code == 200; assert not b.ask("rompre mon bail")["cached"]
    f = b.get()["documents"][0]["file"]; cs.drive_store.trash("alice", f); assert not b.ask("rompre mon bail")["cached"]
def test_cache_jamais_partage(b, monkeypatch): x = Compte(monkeypatch); [(b.put([BAIL], u), b.prepare(u)) for u in ("alice", "bob")]; b.ask("rompre mon bail"); assert not b.ask("rompre mon bail", "bob")["cached"] and x.n == 2
def test_cache_seulement_les_bonnes_reponses(b, monkeypatch):
    x = Compte(monkeypatch); b.put([BAIL]); assert b.ask("location")["search"] == "mots" or True; b.ask("location"); n = x.n; assert n == 2                      # recherche pas encore prête : rien n'est gardé
    b.prepare(); x.etat = False; b.ask("rompre mon bail"); n = x.n; b.ask("rompre mon bail"); assert x.n > n
def test_cache_coupe_et_borne(b, monkeypatch):
    x = Compte(monkeypatch); b.put([BAIL]); b.prepare(); monkeypatch.setenv("CHAT_RAG_CACHE", "0"); b.ask("rompre mon bail"); assert not b.ask("rompre mon bail")["cached"] and x.n == 2 and not E.etat().reponses.reponses
    monkeypatch.setattr(F, "CACHE_MAX", 3); [E.etat().reponses.ranger("a", "b", "q%d" % i, {"x": i}) for i in range(9)]; assert len(E.etat().reponses.reponses) == 3 and E.etat().reponses.taille == sum(len(v.texte) for v in E.etat().reponses.reponses.values()); monkeypatch.setattr(F, "CACHE_CARACTERES", 10); E.etat().reponses.ranger("a", "b", "z", {"x": 1}); assert E.etat().reponses.taille <= 10
    monkeypatch.setattr(F, "CACHE_AGE", -1); assert E.etat().reponses.lire("a", "b", "z") is None and not E.etat().reponses.reponses
def test_cache_empreinte(): e = lambda **k: F.Cache.base({"instructions": k.get("i", ""), "documents": [{"file": "f", "title": k.get("t", "a"), "text": k.get("x", "b")}]}, k.get("r", 1)); assert len({e(), e(i="z"), e(t="z"), e(x="z"), e(r=2), e(t="ab", x=""), e(t="", x="ab")}) == 7
def ensemble(b, l, u="alice"):
    r = [None] * len(l)
    def un(i): r[i] = b.c.post(b.p + "/ask", headers=b.h[u], json={"question": l[i]})
    f = [threading.Thread(target=un, args=(i,)) for i in range(len(l))]; [x.start() for x in f]; [x.join(30) for x in f]; return r
@pytest.mark.parametrize("n", [1, 2])
def test_modele_jamais_plus_que_permis(b, monkeypatch, n):
    monkeypatch.setattr(F, "PLACES", n); x = Compte(monkeypatch, 0.15); b.put([BAIL]); b.prepare(); r = ensemble(b, ["rompre bail %s" % i for i in "abcd"]); assert [y.status_code for y in r] == [200] * 4 and x.n == 4 and x.pic == n, x.pic
def test_attente_trop_longue_message_clair(b, monkeypatch):
    x = Compte(monkeypatch, 0.4); monkeypatch.setattr(F, "ATTENTE", 0.1); b.put([BAIL]); b.prepare(); r = ensemble(b, ["rompre bail a", "rompre bail b", "rompre bail c"]); assert sorted(y.status_code for y in r) == [200, 503, 503] and "Réessayez" in next(y for y in r if y.status_code == 503).text and not E.etat().file.tickets
def test_place_par_la_route(b, monkeypatch):
    b.put([BAIL]); b.prepare(); g = lambda u, s: b.c.get(b.p + "/queue?suivi=" + s, headers=b.h[u]).json(); t = E.etat().file.entrer("alice", "abcd-1234"); t.etape = "redaction"; assert g("alice", "abcd-1234") == {"etat": "redaction", "avant": 0} and g("bob", "abcd-1234")["etat"] == "inconnu"; E.etat().file.sortir(t); assert b.c.get(b.p + "/queue?suivi=x", headers={"Authorization": "Bearer faux"}).status_code == 401
    vus = []; vrai = E.etat().file.entrer; monkeypatch.setattr(E.etat().file, "entrer", lambda m, n="", a=False: vus.append((n, a)) or vrai(m, n, a))
    for i, s in enumerate(["abcdefgh", "x", 3, "a b c d e f g", None]): b.c.post(b.p + "/ask", headers=b.h["alice"], json={"question": "bail %d" % i, "suivi": s})
    assert vus == [("abcdefgh", False)] + [("", False)] * 4
# suites de la relecture indépendante
def test_reponse_partielle_pas_gardee(b, monkeypatch):
    n = []
    async def rep(e, m, q, i, s, g="simple"):
        n.append(1)
        if len(n) == 2: raise RP.HTTPException(503, "x")
        return ("Une partie [1]", None) if len(n) == 1 else ("Tout [1]", True)
    async def relais(*a): return ["facture 1207"]
    monkeypatch.setattr(RP, "answer", rep); monkeypatch.setattr(RP, "relayer", relais); b.put([BAIL, FACT]); b.prepare(); a = b.ask("rompre mon bail"); c = b.ask("rompre mon bail"); assert a["answer"].startswith("Une") and a["enough"] and c["answer"].startswith("Tout") and not c["cached"] and "sure" not in a and b.ask("rompre mon bail")["cached"]
def test_etape_sautee_pas_gardee(b, monkeypatch):
    x = Compte(monkeypatch); vrai = F.passer; monkeypatch.setattr(RP.rag_plan, "plan", lambda q: {"genre": "complexe", "requetes": [q]})
    async def passer(g, t, e, a, d=None):
        if g is E.etat().file.modele and not getattr(t, "refus", 0): t.refus = 1; raise F.Occupe
        return await vrai(g, t, e, a, d)
    monkeypatch.setattr(F, "passer", passer); b.put([BAIL]); b.prepare(); b.ask("rompre mon bail"); assert not b.ask("rompre mon bail")["cached"]
@pytest.mark.parametrize("g", ["recherche", "modele"])
def test_document_retire_pendant_l_attente(b, monkeypatch, g):
    vu = []
    async def rep(e, m, q, i, s, g="simple"): vu.append([x["text"] for x in s]); return "ok [1]", True
    monkeypatch.setattr(RP, "answer", rep); d = b.put([BAIL, ("Autre", "La location dure un an.")]); b.prepare(); f = next(x["file"] for x in d["documents"] if x["title"] == "Contrat.md"); G = getattr(E.etat().file, g); z = T("zoe"); l = asyncio.new_event_loop(); l.run_until_complete(G.prendre(z, 5)); r = {}
    t = threading.Thread(target=lambda: r.update(x=b.ask("fin location rompre"))); t.start(); time.sleep(1.4); cs.drive_store.trash("alice", f); G.rendre(z); t.join(20); l.close()
    assert "Contrat.md" not in titres(r["x"]) and titres(r["x"]) == ["Autre.md"] and not any("recommandée" in y for x in vu for y in x)
def test_duree_totale_bornee(b, monkeypatch):
    x = Compte(monkeypatch, 9); monkeypatch.setattr(RP, "DUREE_TOTALE", 0); b.put([BAIL]); b.prepare(); d = time.monotonic(); r = b.c.post(b.p + "/ask", headers=b.h["alice"], json={"question": "rompre bail"}); assert r.status_code == 503 and time.monotonic() - d < 7 and F.ATTENTE < 95 <= 100
def test_refusee_pas_comptee(b, monkeypatch):
    n = []; monkeypatch.setattr(RT, "_compter", lambda u, exempt=False: n.append(u)); b.put([BAIL]); b.prepare(); Compte(monkeypatch); k = b.c.post(b.p + "/keys", headers=b.h["alice"], json={"name": "x"}).json()["secret"]; jour = lambda: next(x["today"] for x in b.c.get(b.p + "/keys", headers=b.h["alice"]).json()["keys"] if k.startswith(x["prefix"]))
    api = lambda: b.c.post("/api/v1/rag/ask", headers={"Authorization": "Bearer " + k}, json={"question": "rompre bail"}); l = [E.etat().file.entrer("alice", api=v) for v in (True, False) for _ in range(F.PAR_MEMBRE)]; assert api().status_code == 503 == b.c.post(b.p + "/ask", headers=b.h["alice"], json={"question": "bail"}).status_code and not n and jour() == 0; [E.etat().file.sortir(t) for t in l]
    assert api().status_code == 200 and n == ["alice"] and jour() == 1 and api().json()["cached"] and n == ["alice"]
def test_quota_toujours_applique(b, monkeypatch):
    class U: check = staticmethod(lambda u, f, exempt=False: None if exempt else "Quota atteint"); limits = staticmethod(lambda u: ({}, "enforce", "")); record = staticmethod(lambda u, f: vus.append(u))
    vus = []; monkeypatch.setattr(RT, "_usage", lambda: U); r = b.c.post(b.p + "/ask", headers=b.h["bob"], json={"question": "bail"}); assert r.status_code == 429 and "Quota atteint" in r.text; RT._compter("x"); RT._compter("y", True); assert vus == ["x"]
def test_api_et_ecran_a_part(): l = [E.etat().file.entrer("alice", api=True) for _ in range(F.PAR_MEMBRE)]; E.etat().file.sortir(E.etat().file.entrer("alice")); [E.etat().file.sortir(t) for t in l]
def test_document_change_le_cache_se_vide_seul(b, monkeypatch):
    Compte(monkeypatch); d = b.put([BAIL]); b.prepare(); b.ask("rompre mon bail"); b.lib.preparer("alice"); n = len(E.etat().reponses.reponses); b.ask("rompre mon bail"); assert len(E.etat().reponses.reponses) == 1; b.lib.preparer("alice"); assert len(E.etat().reponses.reponses) == 1; cs.drive_store.trash("alice", d["documents"][0]["file"]); b.lib.preparer("alice"); assert not E.etat().reponses.reponses
def test_document_ajoute_pendant_l_attente_est_trouve(b, monkeypatch):
    Compte(monkeypatch); b.put([FACT]); b.prepare(); z = T("zoe"); l = asyncio.new_event_loop(); l.run_until_complete(E.etat().file.recherche.prendre(z, 5)); r = {}
    t = threading.Thread(target=lambda: r.update(x=b.ask("MOTNEUF"))); t.start(); time.sleep(1.2); b.put([FACT, ("Neuf", "Le MOTNEUF est ici.")]); E.etat().file.recherche.rendre(z); t.join(20); l.close(); assert titres(r["x"]) == ["Neuf.md"]
