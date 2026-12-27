"""Cache de la base documentaire : prêt en arrière-plan, jamais périmé, séparé par membre. Vrai chat, stockage temporaire, moteur factice."""
from rag_b4_fixture import isolated_rag_keys
import os, sys, time; sys.path.insert(0, os.path.dirname(__file__))
from test_rag_vector import *; from test_rag_vector import b as _b, Faux  # noqa
import rag_extract as X
S = lambda: cs.drive_store
@pytest.fixture
def f(monkeypatch, client, ai):
    """Fabrique neuve, sans fil : on fait passer le temps à la main."""
    F = V.Fabrique(); monkeypatch.setattr(F, "_fil", lambda: None); monkeypatch.setattr(E.etat(), "fabrique", F); monkeypatch.setattr(V, "CALME", 0); monkeypatch.setattr(V, "DEPART", 0); E.etat().textes.rates.clear(); E.etat().textes.bases.clear(); E.etat().textes.fichiers.clear(); yield F; S().a_change = None
def fond(F):
    """Ce que fait le fil : préparer, puis calculer."""
    F.preparer()
    for _ in range(20):
        if F.change: F.preparer()
    while F.file:
        n, (i, r) = next(iter(F.file.items())); fini = F.tour(i, r); x = F.file.pop(n, None)
        if not fini: F.file[n] = x
@pytest.fixture
def c(f, b, monkeypatch):
    monkeypatch.setattr(f, "demander", lambda i, r: f.file.__setitem__(str(i.chemin), (i, r))); b.F = f; b.fond = lambda: fond(f); b.lib = K.Library(b.lib.folder, cs.ai_store.lock, S()); return b
def depose(u, nom, texte):
    p = os.path.join(S().tmp_dir, "t.part"); open(p, "wb").write(texte if isinstance(texte, bytes) else texte.encode()); return S().add_file(u, nom, S().ensure_folder(u, "rag", "RAG"), p)["id"]
def compte(monkeypatch, objet, nom):
    n = []; v = getattr(objet, nom); monkeypatch.setattr(objet, nom, lambda *a, **k: (n.append(1), v(*a, **k))[1]); return n
def test_pret_sans_ouvrir_la_page(c):
    depose("alice", "Contrat.md", BAIL[1]); assert c.lignes() == []; c.fond(); assert len(c.lignes()) == 1 and titres(c.ask("rompre mon bail")) == ["Contrat.md"]
def test_ajout_et_retrait_sans_ouvrir(c):
    a = depose("alice", "A.md", BAIL[1]); c.fond(); x = depose("alice", "B.md", "Facture payée"); n = c.f.n; c.fond(); assert sorted(c.lignes()) == sorted([a, x]) and c.f.n == n + 1       # seul le nouveau est calculé
    S().trash("alice", a); c.fond(); assert c.lignes() == [x]; S().restore("alice", a); c.fond(); assert len(c.lignes()) == 2; S().delete("alice", a); S().delete("alice", x); c.fond(); assert c.lignes() == []
def test_contenu_remplace(c):
    a = depose("alice", "A.md", "Le chat dort"); c.fond(); assert c.ask("rompre bail")["sources"] == []; p = os.path.join(S().tmp_dir, "r.part"); open(p, "w", encoding="utf-8").write("bail a rompre"); S().replace_content("alice", a, p); r = c.ask("rompre bail"); assert "rompre" in r["sources"][0]["text"]; c.fond(); assert len(c.lignes()) == 1
def test_rien_relu_si_rien_ne_change(c, monkeypatch):
    depose("alice", "A.md", BAIL[1]); depose("alice", "t.csv", "nom;prix\nclou;12"); c.fond(); e = compte(monkeypatch, X, "extract"); d = compte(monkeypatch, RB, "cut"); m = compte(monkeypatch, RB, "comptes"); monkeypatch.setenv("CHAT_RAG_CACHE", "0"); n = c.f.n
    for _ in range(3): c.ask("rompre bail"); c.get()
    assert not e and not d and not m and c.f.n == n + 3                                                                     # trois questions, rien d'autre
def test_renommer_change_le_titre(c): a = depose("alice", "A.md", BAIL[1]); c.fond(); S().update("alice", a, name="Zed.md"); assert titres(c.ask("location recommandée")) == ["Zed.md"]; c.fond(); assert len(c.lignes()) == 1
def test_autre_membre(c):
    depose("alice", "A.md", BAIL[1]); depose("bob", "B.md", "Le bail de bob"); c.fond(); assert titres(c.ask("bail location", "bob")) == ["B.md"] and titres(c.ask("bail location")) == ["A.md"]
def test_sans_dossier_rag_rien_cree(c): S().mkdir("bob", "Vacances"); c.fond(); assert S().auto_folder("bob", "rag") is None and not c.idx("bob").chemin.exists()
def test_dossier_jete(c):
    depose("alice", "A.md", BAIL[1]); c.fond(); d = S().auto_folder("alice", "rag"); S().trash("alice", d); c.fond(); assert not c.idx().chemin.exists() and not E.etat().textes.bases and c.ask("location recommandée")["sources"] == []
    S().restore("alice", d); c.fond(); assert titres(c.ask("rompre bail")) == ["A.md"]
def test_au_demarrage(c, f):
    depose("alice", "A.md", BAIL[1]); f.change.clear(); E.etat().textes.bases.clear(); f.stores.clear(); K.Library(c.lib.folder, cs.ai_store.lock, S()); c.fond(); assert len(c.lignes()) == 1 and E.etat().textes.bases
def test_compte_supprime(c): depose("bob", "B.md", BAIL[1]); c.fond(); assert c.lignes("bob"); S().delete_user("bob"); c.fond(); assert not c.idx("bob").chemin.exists() and not any(k[1] == "bob" for k in E.etat().textes.bases)
def test_texte_retire_quitte_la_memoire(c): a = depose("alice", "t.csv", "nom;prix\nclou;12"); c.fond(); assert len(E.etat().textes.fichiers) == 1; S().trash("alice", a); c.fond(); assert not E.etat().textes.fichiers
def test_fichier_occupe_relu_ensuite(c, monkeypatch):
    depose("alice", "A.md", BAIL[1]); v = S().blob_path; monkeypatch.setattr(S(), "blob_path", lambda *a: (_ for _ in ()).throw(OSError("occupé"))); assert c.get()["skipped"] == ["A.md"]; monkeypatch.setattr(S(), "blob_path", v); assert c.get()["skipped"] == [] and len(c.get()["documents"]) == 1
def test_appelant_ne_peut_pas_abimer(c): depose("alice", "A.md", BAIL[1]); c.lib.read("alice")["documents"][0]["text"] = "FAUX"; assert c.lib.read("alice")["documents"][0]["text"] == BAIL[1] and "signe" not in c.get()
def test_memoire_bornee(c, monkeypatch):
    monkeypatch.setattr(RB, "MAX_BASES", 50); depose("alice", "A.md", "mot " * 11); depose("bob", "B.md", "mot " * 11); c.lib.read("alice"); c.lib.read("bob"); assert [k[1] for k in E.etat().textes.bases] == ["bob"]; assert len(c.lib.read("alice")["documents"]) == 1
def test_calme_attendu(c, f, monkeypatch): monkeypatch.setattr(V, "CALME", 100); depose("alice", "A.md", BAIL[1]); assert f.preparer() == 1 and f.change and not c.lignes(); monkeypatch.setattr(V, "CALME_MAX", 0); c.fond(); assert c.lignes()
def test_vrai_fil(client, ai, b, monkeypatch):
    F = V.Fabrique(); monkeypatch.setattr(E.etat(), "fabrique", F); monkeypatch.setattr(V, "CALME", 0.2); K.Library(b.lib.folder, cs.ai_store.lock, S()); depose("alice", "A.md", BAIL[1]); fin = time.time() + 15
    while not b.lignes() and time.time() < fin: time.sleep(0.1)
    S().a_change = None; assert b.lignes()
def test_coupe_garde_la_base(c, monkeypatch): monkeypatch.setenv("PHNX_RAG_VECTORS", "0"); depose("alice", "A.md", "facture 12"); c.fond(); assert not c.idx().chemin.exists() and titres(c.ask("facture")) == ["A.md"]
def panne_lecteur(monkeypatch, nom="t.csv"):
    v = X.extract
    def e(p, n):
        if n == nom: raise X.Unreadable("lecteur absent")
        return v(p, n)
    monkeypatch.setattr(X, "extract", e); return lambda: monkeypatch.setattr(X, "extract", v)
def test_lecteur_absent_un_instant(c, f, monkeypatch):
    depose("alice", "t.csv", "bail;rompre"); depose("alice", "A.md", "Le chat"); c.fond(); assert len(c.lignes()) == 2; E.etat().textes.fichiers.clear(); E.etat().textes.bases.clear(); ok = panne_lecteur(monkeypatch); f.signaler(*next(iter([(d, "alice") for d in f.bases]))); c.fond()
    assert len(c.lignes()) == 2 and c.get()["skipped"] == ["t.csv"] and f.plus_tard                                    # vecteurs gardés, nouvel essai prévu
    ok(); assert c.get()["skipped"] == ["t.csv"]; k = next(iter(f.plus_tard)); f.plus_tard[k] = (0, 1); [b.update(jusque=0) for b in E.etat().textes.bases.values()]; c.fond(); assert c.get()["skipped"] == [] and titres(c.ask("rompre bail")) == ["t.csv"] and not f.plus_tard
def test_fichier_vraiment_abime_essais_limites(c, f, monkeypatch):
    panne_lecteur(monkeypatch); depose("alice", "t.csv", "x;y")
    for _ in range(12):
        c.fond(); [b.update(jusque=0) for b in E.etat().textes.bases.values()]
        for k in list(f.plus_tard): f.plus_tard[k] = (0, f.plus_tard[k][1])
    assert not f.plus_tard and not f.change
def test_compte_supprime_pendant_le_calcul(c, f): depose("bob", "B.md", BAIL[1]); f.preparer(); (n, (i, r)), = f.file.items(); S().delete_user("bob"); assert f.tour(i, r) is True and S().auto_folder("bob", "rag") is None and not i.chemin.exists()
def test_ancienne_base_non_recopiee_en_fond(c, f):
    import json; p = c.lib.path("alice"); p.write_text(json.dumps({"version": "", "instructions": "", "documents": [{"title": "x", "text": "bail"}]}), encoding="utf-8"); S().ensure_folder("alice", "rag", "RAG"); c.fond(); d = S().auto_folder("alice", "rag"); assert S().list("alice", d)["items"] == [] and len(c.get()["documents"]) == 1
def test_demarrage_attend(c, f, monkeypatch): monkeypatch.setattr(V, "DEPART", 100); depose("alice", "A.md", "x"); f.change.clear(); f.stores.clear(); K.Library(c.lib.folder, cs.ai_store.lock, S()); f.preparer(); assert f.departs and not f.change
