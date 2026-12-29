"""Archives lues sur place, avec les vrais lecteurs et un vrai dossier. Aucun modèle."""
import bz2, gzip, io, json, os, sys, tarfile, tempfile, threading, time, zipfile
from pathlib import Path
import pytest
R = Path(os.environ.get("RAG_RACINE") or Path(__file__).resolve().parents[1]); sys.path[:0] = [str(R), str(R / "chat_service")]
os.environ.update(PHNX_RAG_VECTORS="0", PHNX_RAG_GRAPH="0")
import ai_knowledge as K, rag_archive as A, rag_extract  # noqa: E402,E401
from drive import FolderStore  # noqa: E402


def word(t):
    import docx
    d = docx.Document(); d.add_paragraph(t); b = io.BytesIO(); d.save(b); return b.getvalue()


def pdf(t):
    from reportlab.pdfgen import canvas
    b = io.BytesIO(); c = canvas.Canvas(b); c.drawString(72, 700, t); c.save(); return b.getvalue()


def excel(t):
    import openpyxl
    w = openpyxl.Workbook(); w.active.append(["Produit", "Prix"]); w.active.append([t, 42]); b = io.BytesIO(); w.save(b); return b.getvalue()


CONTENU = {"notes/lisez.txt": "Le code du portail est tulipe.".encode(), "contrat.docx": word("Le préavis est de trois mois."), "plan.pdf": pdf("La chaudiere pese 214 kilos."),
           "prix.xlsx": excel("Vis inox"), "page.html": "<html><script>non()</script><h2>Horaires</h2><p>Ouvert à 9 h.</p></html>".encode(), "photo.jpg": b"\xff\xd8\xff"}


def zip_(contenu, **k):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for n, c in contenu.items():
            z.writestr(n, c)
    return b.getvalue()


def tar_(contenu, mode):
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode=mode) as t:
        for n, c in contenu.items():
            i = tarfile.TarInfo(n); i.size = len(c); t.addfile(i, io.BytesIO(c))
        l = tarfile.TarInfo("lien.txt"); l.type = tarfile.SYMTYPE; l.linkname = "/etc/passwd"; t.addfile(l)
    return b.getvalue()


@pytest.fixture
def base(tmp_path):
    K.etat() and __import__("rag_etat").nouveau()
    d = tmp_path / "docs"; d.mkdir(); s = FolderStore(d, d / ".rag"); return d, K.Library(d / ".rag", threading.RLock(), s)


def lire(lib, delai=60):
    fin = time.time() + delai
    while True:
        b = lib.read("local")
        if not b["ocr"] or time.time() > fin:
            return b
        time.sleep(.2)


@pytest.mark.parametrize("nom,octets", [("a.zip", zip_(CONTENU)), ("a.tar", tar_(CONTENU, "w")), ("a.tar.gz", tar_(CONTENU, "w:gz")), ("a.tgz", tar_(CONTENU, "w:gz")), ("a.tar.bz2", tar_(CONTENU, "w:bz2")), ("a.tar.xz", tar_(CONTENU, "w:xz"))], ids=["zip", "tar", "targz", "tgz", "tarbz2", "tarxz"])
def test_formats(base, nom, octets):
    d, lib = base; (d / nom).write_bytes(octets); b = lire(lib)
    t = {x["title"]: x["text"] for x in b["documents"]}
    assert set(t) == {nom + " › " + n for n in CONTENU if n != "photo.jpg"}
    assert "tulipe" in t[nom + " › notes/lisez.txt"] and "trois mois" in t[nom + " › contrat.docx"] and "214" in t[nom + " › plan.pdf"] and "=== Page 1" in t[nom + " › plan.pdf"]
    assert "42" in t[nom + " › prix.xlsx"] and t[nom + " › page.html"] == "## Horaires\nOuvert à 9 h."
    assert b["skipped"] == [nom + " › 1 fichier(s) d'un format non pris en charge"] and b["signe"]


def test_seul(base):
    d, lib = base; (d / "notes.txt.gz").write_bytes(gzip.compress("Le code est tulipe.".encode())); (d / "b.md.bz2").write_bytes(bz2.compress(b"# Titre\nTexte"))
    assert sorted(x["title"] for x in lire(lib)["documents"]) == ["b.md.bz2 › b.md", "notes.txt.gz › notes.txt"]


def test_ecran_et_enregistrement(base):
    d, lib = base; (d / "a.zip").write_bytes(zip_(CONTENU)); (d / "seul.txt").write_text("Autre", encoding="utf-8")
    e = lib.status("local", lire(lib)); a = [x for x in e["documents"] if x.get("inside")]
    assert len(e["documents"]) == 2 and a[0]["title"] == "a.zip" and a[0]["inside"] == 5 and a[0]["chars"] > 50 and "#" not in json.dumps([x["file"] for x in e["documents"]])
    envoi = {"version": e["version"], "instructions": "Sois bref", "documents": [{k: x.get(k) for k in ("title", "text", "file", "readonly")} for x in e["documents"]]}
    r = lib.save("local", envoi); assert (d / "a.zip").exists() and len(r["documents"]) == 6
    envoi.update(version=r["version"], documents=[x for x in envoi["documents"] if x["title"] != "a.zip"])
    assert len(lib.save("local", envoi)["documents"]) == 1 and not (d / "a.zip").exists() and not K.etat().archives.memoire


def test_question_cite_le_document(base):
    d, lib = base; (d / "a.zip").write_bytes(zip_(CONTENU)); import rag_plan
    s = K.search(lib, "local", lire(lib), rag_plan.plan("Quel est le code du portail ?"))[0]
    assert s[0]["title"] == "a.zip › notes/lisez.txt"


def test_rien_sur_le_disque(base, monkeypatch, tmp_path):
    d, lib = base; T = tmp_path / "tmp"; T.mkdir(); monkeypatch.setenv("TEMP", str(T)); monkeypatch.setenv("TMP", str(T)); monkeypatch.setenv("TMPDIR", str(T)); monkeypatch.setattr(tempfile, "tempdir", str(T))
    (d / "a.zip").write_bytes(zip_({"%d.docx" % i: word("numéro %d" % i) for i in range(60)})); vus, fin = set(), threading.Event()

    def guet():
        while not fin.is_set():
            vus.update(p.name for p in T.rglob("*") if p.is_file()); time.sleep(.002)
    f = threading.Thread(target=guet); f.start(); n = len(lire(lib)["documents"]); fin.set(); f.join()
    assert n == 60 and not {v for v in vus if not v.endswith(".py")}


def test_archives_pieges(base):
    d, lib = base
    (d / "bombe.zip").write_bytes(zip_({"gros.txt": b"0" * (60 * 1024 ** 2), "bon.txt": b"Bonjour tout le monde"})); (d / "casse.zip").write_bytes(b"PK\x03\x04rien"); (d / "vide.zip").write_bytes(zip_({}))
    (d / "sort.zip").write_bytes(zip_({"../../evade.txt": b"dehors", "abime.docx": b"pas un word", "dans.zip": zip_({"x.txt": b"x"})}))
    b = lire(lib); assert sorted(x["title"] for x in b["documents"]) == ["bombe.zip › bon.txt", "sort.zip › ../../evade.txt"] and not list(d.parent.rglob("evade.txt"))
    dit = "\n".join(b["skipped"]); assert "gros.txt : document de plus de 50 Mo" in dit and "casse.zip (archive abîmée" in dit and "vide.zip (archive vide" in dit and "abime.docx" in dit and "1 fichier(s) d'un format" in dit


def test_mot_de_passe(base):
    d, lib = base; o = bytearray(zip_({"secret.txt": b"x" * 40}))
    o[6] |= 1; i = o.index(b"PK\x01\x02"); o[i + 8] |= 1; (d / "p.zip").write_bytes(o)
    assert "protégé par mot de passe" in lire(lib)["skipped"][0] or "aucun" in lire(lib)["skipped"][0]


def test_limites(base, monkeypatch):
    d, lib = base; (d / "a.zip").write_bytes(zip_({"%03d.txt" % i: b"texte %d" % i for i in range(30)}))
    monkeypatch.setattr(A, "MAX_DOCS", 7); b = lire(lib); assert len(b["documents"]) == 7 and "lue en partie, 7 document(s) : limite" in b["skipped"][0]


def test_document_qui_tue_le_lecteur(base, monkeypatch):
    """Un document fait tomber le processus : il est nommé, les autres sont lus."""
    d, lib = base; (d / "a.zip").write_bytes(zip_({"1.txt": b"un", "2.txt": b"deux", "3.txt": b"trois"})); vrai = A._lancer; n = []

    def lancer(c, a, p):
        n.append(a[2])
        if len(n) == 1:
            import subprocess
            return subprocess.Popen([sys.executable, "-c", "import json;print(json.dumps({'n':0,'nom':'1.txt'}));print(json.dumps({'n':0,'texte':'un','avis':''}));print(json.dumps({'n':1,'nom':'2.txt'}))"], stdout=subprocess.PIPE), None
        return vrai(c, a, p)
    monkeypatch.setattr(A, "_lancer", lancer); b = lire(lib)
    assert [x["text"] for x in b["documents"]] == ["un", "trois"] and n == ["0", "2"] and "2.txt : trop long" in b["skipped"][0]


def test_grosse_archive_en_arriere_plan(base, monkeypatch):
    d, lib = base; (d / "a.zip").write_bytes(zip_(CONTENU)); monkeypatch.setattr(A, "ATTENTE", 0); signaux = []; lib.store.a_change = signaux.append
    b = lib.read("local"); assert b["ocr"][0]["kind"] == "archive" and b["ocr"][0]["state"] in ("queued", "running") and not b["documents"] and b["signe"] is None
    assert len(lire(lib)["documents"]) == 5 and signaux == ["local"]


def test_kiwix(base):
    W = pytest.importorskip("libzim.writer"); d, lib = base

    class Item(W.Item):
        def __init__(s, c, t, m, b): super().__init__(); s.c, s.t, s.m, s.b = c, t, m, b
        def get_path(s): return s.c
        def get_title(s): return s.t
        def get_mimetype(s): return s.m
        def get_contentprovider(s): return W.StringProvider(s.b)
        def get_hints(s): return {}
    with W.Creator(str(d / "biblio.zim")) as z:
        for i in range(12):
            z.add_item(Item("A%d" % i, "Article %d" % i, "text/html", ("<h1>Article %d</h1><p>Le secret %d est rangé.</p>" % (i, i)).encode()))
        z.add_item(Item("livres/pompe.pdf", "", "application/pdf", pdf("La pompe tourne."))); z.add_item(Item("i.png", "", "image/png", b"x")); z.add_redirection("vieux", "Vieux", "A1", {})
    b = lire(lib); t = {x["title"]: x["text"] for x in b["documents"]}
    assert len(t) == 13 and t["biblio.zim › Article 3.html"] == "# Article 3\nLe secret 3 est rangé." and "pompe" in t["biblio.zim › livres/pompe.pdf"] and not [x for x in b["skipped"] if x.startswith("biblio.zim ›")]
