"""Non-régression A1/A2, synthétique, sans moteur ni réseau."""
import json
import tracemalloc
import statistics
import pytest
import rag_plan as P


def dec(*texts):
    return P.decouper([{"title": f"T{i}", "text": t} for i, t in enumerate(texts)])


@pytest.mark.parametrize("a,b", [
    ("1 mW", "1 MW"), ("ABC-09", "AbC-09"), ("12 €", "12 $"),
    ("17/02", "17/03"), ("-2 %", "+2 %"), ("non valable", "valable"),
    ("A\t10\t\t20", "A\t10\t20\t"), ("0,50", "050"), ("FAC-14A", "FAC-14a"),
])
def test_distinct(a, b):
    ps = dec(a, b)
    assert P.uniques([0, 1], ps) == [0, 1]
    assert P.aussi_dans(0, ps) == []


def test_same_clauses_distinct_contracts():
    p = dec("# Délai\n30 jours.\n# Prix\n100 €", "# Délai\n30 jours.\n# Prix\n200 €")
    assert len(p) == 4 and P.uniques(range(4), p) == [0, 1, 2, 3]
    assert not P.aussi_dans(0, p)


def test_same_text_different_folders():
    p = P.decouper([{"title": "Contrat", "file": x, "text": "Article 1"} for x in ("X", "Y")])
    assert P.uniques([0, 1], p) == [0, 1]
    assert P.voisins(0, p) == {}


def test_separation_documents():
    p = dec("Début", "Fin")
    assert not P.voisins(0, p) and not P.voisins(1, p)
    p = P.decouper([{"title": "Même", "file": "m", "text": x} for x in ("Début", "Fin")])
    assert not P.voisins(0, p)


def test_same_heading():
    p = dec("# Détails\nAlpha\n# Détails\nBravo")
    assert p[0]["section"] == p[1]["section"] and not P.voisins(0, p)


def test_no_table_in_context():
    p = dec("Début\n|Nom|Qté|\n|---|---|\n|Pommes|3|\nFin")
    assert len(p) == 3 and all(not P.voisins(i, p) for i in range(3))


def test_reindex(monkeypatch):
    p = dec("Vente", "Vente")
    assert P.aussi_dans(0, p) == ["T1"]
    p[1]["text"] = "Achat"
    P.marquer_doublons(p)
    assert not P.aussi_dans(0, p) and not P.aussi_dans(1, p)
    monkeypatch.setenv("PHNX_RAG_DOUBLONS", "0")
    p = dec("Vente", "Vente")
    assert all("jumeaux" not in item for item in p)


def test_titles_and_scope():
    first = dec(*(["Vente"] * 9))
    assert P.aussi_dans(0, first) == ["T1", "T2", "T3", "T4", "T5"]
    assert P.aussi_dans(8, first) == ["T0", "T1", "T2", "T3", "T4"]
    second = P.decouper([dict(title=k, text="Vente") for k in ("X", "Y")])
    assert P.aussi_dans(0, second) == ["Y"]
    assert P.aussi_dans(0, first)[0] == "T1"


@pytest.mark.parametrize("names", [
    ["Atlas imaginaire", "Boreal invente"], ["Atlas", "Boreal", "Zeus"],
    ["Atlas", "Bor"], ["Atlas V9", "Boreal"], ["Atlas", "Atlas"],
])
def test_comparison_reject(names):
    assert P.elements_lus(json.dumps({"elements": names}), "Comparer Atlas et Boreal") == ([], "")


def test_real_names():
    q = "Comparer les contrats d’Atlas-7 et de Boréal de 2025 à 2026."
    names = ["Atlas-7", "Boréal"]
    assert P.elements_lus(json.dumps({"elements": names}), q)[0] == names
    assert P.sans_source(["Atlas-7"], [{"title": "Atlas-8"}]) == ["Atlas-7"]
    assert P.sans_source(["Atlas-7"], [{"apres": "Atlas-7"}]) == []


def mem(n, enabled):
    ps = [{"title": str(i), "text": "Texte identique"} for i in range(n)]
    tracemalloc.start()
    try:
        P.marquer_doublons(ps)
        size = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    if enabled:
        assert all(p["jumeaux"] is ps[0]["jumeaux"] for p in ps)
    else:
        assert all("jumeaux" not in p for p in ps)
    return size


@pytest.mark.parametrize("enabled", [False, True])
def test_memory(monkeypatch, enabled):
    monkeypatch.setenv("PHNX_RAG_DOUBLONS", str(int(enabled)))
    prev = None
    for n in (500, 1000, 2000, 4000, 8000, 16000):
        size, peak = map(statistics.median, zip(*(mem(n, enabled) for _ in range(3))))
        print("memory retained/peak", enabled, n, size, peak)
        if enabled and prev:
            assert size < prev * 2.5
        prev = size
        assert peak < 100 * n + 4096
