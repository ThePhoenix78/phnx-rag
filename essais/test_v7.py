"""Version 7 : doublons, texte voisin, comparaisons, phrases contrôlées. Modèle factice."""
import os,sys,json,asyncio; sys.path.insert(0, os.path.dirname(__file__))
from test_rag_vector import *; from test_rag_vector import b as _b, Faux  # noqa
for _n in [n for n in globals() if n.startswith("test_")]: del globals()[_n]
import rag_plan as P
def D(*l): return P.decouper([{"title": t, "text": x, "file": t} for t, x in l])
def src(**k): return dict(dict(title="a.md", passage=1, text="Le loyer est de 900 euros.", file="a.md", section="", lieu="", rang=0), **k)
@pytest.fixture(autouse=True)
def neuf(monkeypatch):
    for o in ("DOUBLONS", "CONTEXTE", "COMPARE", "RELECTURE"): monkeypatch.delenv("PHNX_RAG_" + o, raising=False)
    monkeypatch.setenv("PHNX_RAG_CONTEXTE", "1")

# doublons
def test_doublon_exact_seulement():
    ps = D(("a.md", "Le loyer est de 900 euros."), ("copie.md", "Le loyer est de 900 euros."), ("b.md", "Le loyer est de 901 euros."))
    assert P.uniques([0, 1, 2], ps) == [0, 2] and P.uniques([1, 0, 2], ps) == [1, 2] and P.uniques([1, 2], ps, [0]) == [2]
    assert P.aussi_dans(0, ps) == ["copie.md"] and P.aussi_dans(2, ps) == []
def test_doublons_coupes(monkeypatch): ps = D(("a.md", "Un texte."), ("b.md", "Un texte.")); monkeypatch.setenv("PHNX_RAG_DOUBLONS", "0"); assert P.uniques([0, 1], ps) == [0, 1] and P.aussi_dans(0, ps) == []
def test_copie_ne_prend_pas_la_place(b):
    texte = "Le bail du local prévoit un loyer de 900 euros par mois."
    b.put([("copie%d.md" % i, texte) for i in range(9)] + [("avenant.md", "Avenant au bail : le loyer passe à 950 euros.")])
    s = b.ask("loyer du bail")["sources"]; assert sum(texte == x["text"] for x in s) == 1 and "avenant.md" in [x["title"] for x in s]
    assert len(next(x for x in s if x["text"] == texte)["also"]) == 5

# texte voisin
def test_voisins_meme_section_seulement():
    long = " ".join("Phrase numéro %d du contrat." % i for i in range(120))
    ps = D(("a.md", "# Un\n" + long + "\n# Deux\nAutre section."), ("b.md", "Autre document."))
    deux = next(i for i, p in enumerate(ps) if p["text"].startswith("Autre section"))
    assert deux >= 3 and set(P.voisins(1, ps)) == {"avant", "apres"} and set(P.voisins(0, ps)) == {"apres"} and P.voisins(deux, ps) == {} and P.voisins(deux + 1, ps) == {}
    v = P.voisins(1, ps); assert all(len(x) <= P.VOISIN for x in v.values()) and v["apres"].endswith(".") and v["avant"].startswith("Phrase") and v["avant"] in ps[0]["text"] and v["apres"] in ps[2]["text"]
def test_tableau_sans_voisin(): ps = D(("t.md", "|Nom|Prix|\n|---|---|\n" + "\n".join("|Article %d avec un nom assez long|%d euros|" % (i, i) for i in range(60)))); assert len(ps) > 2 and P.voisins(1, ps) == {}
def test_voisin_eteint_par_defaut(monkeypatch): monkeypatch.delenv("PHNX_RAG_CONTEXTE"); assert P.voisins(1, D(("a.md", " ".join("Mot%d." % i for i in range(600))))) == {}
def test_voisin_deja_source_non_repete():
    l = RP._montrer([src(rang=4, apres="suite"), src(rang=5, avant="début", apres="fin")]); assert "apres" not in l[0] and "avant" not in l[1] and l[1]["apres"] == "fin"
def test_nombre_du_voisin_connu(): assert P.controler("Le délai est de 45 jours [1].", [src(avant="Délai de 45 jours.")])["nombres"] == []

# comparaisons
E_ = lambda *l, quoi="durée": json.dumps({"elements": list(l), "quoi": quoi})
def test_elements_lus():
    q = "Quelle différence entre le contrat Robustra et le contrat Hydrovia ?"
    assert P.elements_lus("Voici : " + E_("contrat Robustra", "contrat Hydrovia"), q) == (["contrat Robustra", "contrat Hydrovia"], "durée")
    for faux in ("", "non", "{", "[1]", E_("Robustra"), E_("Zeus", "Apollon"), E_("Robustra", "robustra"), '{"elements": 5}', '{"elements": [5, null]}', None): assert P.elements_lus(faux, q) == ([], ""), faux
def test_sans_source(): assert P.sans_source(["Robustra", "Hydrovia"], [src(text="Contrat Robustra")]) == ["Hydrovia"] and P.sans_source(["Robustra"], [src(title="contrat_robustra.pdf", text="x")]) == [] and P.sans_source(["2024", "2025"], [src(text="bilan 2025")]) == ["2024"]
def modele(b, monkeypatch, lu):
    vus = []
    async def comparer(e, m, q): return lu
    async def rep(e, m, q, i, s, g="simple", elements=()): vus.append((g, list(elements), [x["title"] for x in s])); return "ok [1]", True
    async def phrases(*a): return {"verdict": "conforme", "trouve": ""}
    monkeypatch.setattr(RP, "comparer", comparer); monkeypatch.setattr(RP, "answer", rep); monkeypatch.setattr(RP, "verifier", phrases); return vus
def test_une_recherche_par_element(b, monkeypatch):
    b.put([("r%d.md" % i, "Contrat Robustra, durée, point %d." % i) for i in range(20)] + [("h.md", "Hydrovia : engagement de trois ans.")])
    v = modele(b, monkeypatch, (["Robustra", "Hydrovia"], "durée du contrat")); r = b.ask("Quelle différence de durée du contrat entre Robustra et Hydrovia ?")
    assert v[0][0] == "comparaison" and v[0][1] == ["Robustra", "Hydrovia"] and "h.md" in v[0][2] and r["strategy"] == "comparaison" and any("Hydrovia" in q for q in r["queries"])
def test_comparaison_sans_noms_comme_avant(b, monkeypatch):
    b.put([("a.md", "Contrats comparés.")]); v = modele(b, monkeypatch, ([], "")); vu = []
    async def ref(e, m, q, *a, **k): vu.append(q); return []
    monkeypatch.setattr(RP, "reformuler", ref); b.ask("Compare nos contrats"); assert vu and v[0][:2] == ("comparaison", [])
def test_question_simple_sans_appel(b, monkeypatch):
    b.put([("a.md", "Le loyer est de 900 euros.")]); v = modele(b, monkeypatch, None)
    async def non(*a): raise AssertionError("appel inutile")
    monkeypatch.setattr(RP, "comparer", non); b.ask("Montant du loyer ?"); assert v

# relecture
import chat_server as cs
import rag_controle as C
@pytest.mark.parametrize("t,v", [("Le loyer est de 900 € [1].", False), ("Aucun passage ne donne le loyer.", True), ("Il est de 900 €, mais ce n’est pas confirmé : il manque la date.", True), ("The passages do not specify the rent.", True), ("Les deux contrats [1] et [2] durent un an.", False), ("", False)])
def test_hesite(t, v): assert C.hesite(t) is v
@pytest.mark.parametrize("t", ["", "oui", "[]", "{}", '{"verdict": "ok", "trouve": "x"}', '{"verdict": "conforme"}', '{"trouve": "x"}', '{"verdict": "fausse", "trouve": 3}', "{" * 5000])
def test_avis_illisible(t): assert C.lire(t) is None
def test_avis_lu(): assert C.lire('```json\n{"demande": "a", "trouve": "Passage 1 :\n900", "verdict": "fausse"}\n```') == {"verdict": "fausse", "trouve": "Passage 1 : 900"} and len(C.lire('{"trouve": "%s", "verdict": "fausse"}' % ("a" * 5000))["trouve"]) == 900
def relu(b, monkeypatch, avis, seconde=("Le loyer est de 900 € [1].", True), premiere=("Aucun passage ne donne le loyer [1].", True)):
    b.put([("a.md", "Le loyer est de 900 euros.")]); b.prepare(); vus = []
    async def rep(e, m, q, i, s, g="simple", **k): vus.append(k.get("remarque", "")); return seconde if k.get("remarque") else premiere
    async def ver(*a):
        vus.append("avis")
        if isinstance(avis, Exception): raise avis
        return avis
    async def rien(*a): return []
    monkeypatch.setattr(RP, "answer", rep); monkeypatch.setattr(RP, "verifier", ver); monkeypatch.setattr(RP, "relayer", rien); return b.ask("loyer ?"), vus
A = {"verdict": "incomplete", "trouve": "Passage 1 : 900 euros"}
def test_reecrite(b, monkeypatch): monkeypatch.setenv("CHAT_RAG_CACHE", "1"); r, v = relu(b, monkeypatch, A); assert "900 €" in r["answer"] and r["check"]["status"] == "reviewed" and len(v) == 3 and "Passage 1 : 900 euros" in v[2]; assert b.ask("loyer ?")["cached"]
def test_conforme_inchangee(b, monkeypatch): r, v = relu(b, monkeypatch, {"verdict": "conforme", "trouve": ""}); assert "Aucun passage" in r["answer"] and r["check"]["status"] == "checked" and len(v) == 2
def test_avis_perdu(b, monkeypatch): r, v = relu(b, monkeypatch, None); assert "Aucun passage" in r["answer"] and r["check"]["status"] == "unavailable" and len(v) == 2
def test_seconde_moins_bonne(b, monkeypatch): monkeypatch.setenv("CHAT_RAG_CACHE", "1"); r, v = relu(b, monkeypatch, A, ("Rien.", False)); assert "Aucun passage" in r["answer"] and r["check"]["status"] == "to_check"; assert not b.ask("loyer ?")["cached"]
def test_seconde_en_panne(b, monkeypatch):
    from fastapi import HTTPException
    b.put([("a.md", "Le loyer est de 900 euros.")]); b.prepare()
    async def rep(e, m, q, i, s, g="simple", **k):
        if k.get("remarque"): raise HTTPException(503, "x")
        return "Aucun passage ne donne le loyer [1].", True
    async def ver(*a): return A
    monkeypatch.setattr(RP, "answer", rep); monkeypatch.setattr(RP, "verifier", ver); r = b.ask("loyer ?"); assert "Aucun passage" in r["answer"] and r["check"]["status"] == "to_check"
def test_reponse_nette_pas_relue(b, monkeypatch): r, v = relu(b, monkeypatch, A, premiere=("Le loyer est de 900 € [1].", True)); assert v == [""] and r["check"]["status"] == "not_applicable"
def test_refus_pas_relu(b, monkeypatch): r, v = relu(b, monkeypatch, A, premiere=("Aucun passage ne le dit.", False)); assert "avis" not in v and r["enough"] is False
def test_relecture_coupee(b, monkeypatch): monkeypatch.setenv("PHNX_RAG_RELECTURE", "0"); r, v = relu(b, monkeypatch, A); assert v == [""] and r["check"]["status"] == "disabled"
def test_pas_le_temps(b, monkeypatch): monkeypatch.setattr(RP, "RELECTURE_MIN", 999); r, v = relu(b, monkeypatch, A); assert v == [""] and "Aucun passage" in r["answer"]

@pytest.mark.parametrize("seconde", [("Le loyer est de 900 € [1].", None), ("Le loyer est de 900 €.", True), ("Le loyer est de 900 € [9].", True)])
def test_seconde_ni_partielle_ni_sans_source(b, monkeypatch, seconde): r, v = relu(b, monkeypatch, A, seconde); assert "Aucun passage" in r["answer"] and r["check"]["status"] == "to_check"
def test_avis_perdu_pas_garde(b, monkeypatch): monkeypatch.setenv("CHAT_RAG_CACHE", "1"); relu(b, monkeypatch, None); assert not b.ask("loyer ?")["cached"]
def change(b, monkeypatch, apres):
    b.put([("a.md", "Le loyer est de 900 euros."), ("b.md", "Autre sujet.")]); b.prepare(); n = []
    async def rep(e, m, q, i, s, g="simple", **k):
        n.append(1)
        if len(n) == 1: await asyncio.to_thread(apres, b)
        return "Le loyer est de 900 € [1].", True
    monkeypatch.setattr(RP, "answer", rep); return b.c.post(b.p + "/ask", headers=b.h["alice"], json={"question": "loyer ?"}), n
def test_autre_document_change_reponse_gardee(b, monkeypatch): r, n = change(b, monkeypatch, lambda b: cs.drive_store.trash("alice", next(d["file"] for d in b.get()["documents"] if d["title"] == "b.md"))); assert r.status_code == 200 and "900 €" in r.json()["answer"] and len(n) == 1
def test_document_cite_change_reponse_refusee(b, monkeypatch): r, n = change(b, monkeypatch, lambda b: b.put([("a.md", "Le loyer est de 950 euros.")])); assert r.status_code == 409 and "900" not in r.text
def test_intactes():
    d = lambda f, t: {"file": f, "title": f, "modified": 1, "text": t}; s = [{"file": "a"}]; B = lambda *l, i="": {"documents": list(l), "instructions": i}
    assert RP.intactes(s, B(d("a", "x"), d("b", "y")), B(d("a", "x"))) and not RP.intactes(s, B(d("a", "x")), B(d("a", "z"))) and not RP.intactes(s, B(d("a", "x")), B()) and not RP.intactes(s, B(d("a", "x")), B(d("a", "x"), i="autre"))

import rag_langue as L
@pytest.mark.parametrize("t,l", [("Quel est le loyer ?", "fr"), ("What is the rent?", "en"), ("¿Cuál es el alquiler?", "es"), ("Wie hoch ist die Miete?", "de"), ("Qual è la capitale dell'Australia?", "it"), ("Quanto costa l’affitto?", "it"), ("Qual é o valor do aluguel?", "pt"), ("家賃はいくらですか", "en"), ("ART-2012", "fr"), ("Loyer Tours", "fr"), ("", "fr")])
def test_langue(t, l): assert L.langue(t) == l and RP.rien(t) == L.RIEN[l]
