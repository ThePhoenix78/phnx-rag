import sys; sys.path.insert(0, __import__("os").environ.get("PHNX_TESTS", ""))
from conftest import *
from test_ai import ai  # noqa: F401
import ai_knowledge as kb
import rag_base, rag_etat, rag_mots, rag_reponse, rag_routes  # noqa: F401


def test_max_docs_cap():
    assert not hasattr(kb, 'MAX_DOCS')


def test_private_knowledge(client, ai, monkeypatch):
    path = "/api/v1/ai/knowledge"
    assert client.get(path).status_code in (401, 403)
    alice, bob = auth(login(client, "alice")), auth(login(client, "bob"))
    base = client.get(path, headers=alice).json()
    base.update(instructions="Réponds en français.", documents=[
        {"title":"Procédure", "text":"Le code de validation du dossier Azalée est LUNE-798."},
        {"title":"Cuisine", "text":"Faire revenir les poireaux."}])
    saved = client.put(path, headers=alice, json=base)
    assert saved.status_code == 200
    assert client.put(path, headers=alice, json=base).status_code == 409
    assert client.get(path, headers=bob).json()["documents"] == []
    async def reply(endpoint, model, question, instructions, sources, genre='simple'):
        assert model and instructions == base["instructions"]
        assert [s["title"] for s in sources] == ["Procédure.md"]
        return "LUNE-798 [1]", True
    monkeypatch.setattr(rag_reponse, "answer", reply)
    data = {"question":"Quel code pour Azalee ?","user":"alice"}
    assert client.post(path+"/ask", headers=bob, json=data).json()["sources"] == []
    res = client.post(path+"/ask", headers=alice, json=data).json()
    assert res["answer"] == "LUNE-798 [1]" and res["sources"][0]["passage"] == 1
    clear = saved.json()
    clear.update(documents=[], instructions="")
    assert client.put(path, headers=alice, json=clear).status_code == 200
    assert client.post(path+"/ask", headers=alice, json=data).json()["sources"] == []


def test_instructions_only_and_bounds(client, ai, monkeypatch):
    path = "/api/drive/ai/knowledge"
    headers = auth(login(client, "alice"))
    base = dict(version=client.get(path, headers=headers).json()["version"], documents=[], instructions="Le nom du projet est Phare.")
    assert client.put(path, headers=headers, json={**base, "documents":[{"title":"X","text":"a"*180001}]}).status_code == 400
    assert client.put(path, headers=headers, json=base).status_code == 200
    async def reply(endpoint, model, question, instructions, sources, genre='simple'):
        assert instructions == base["instructions"] and sources == []
        return "Phare", True
    monkeypatch.setattr(rag_reponse, "answer", reply)
    assert client.post(path+"/ask", headers=headers, json={"question":"Quel nom ?"}).json()["answer"] == "Phare"


def test_import_private_cloud_source(client, ai):
    from test_ai import upload
    path = "/api/v1/ai/knowledge"
    assert client.post(path+"/import", json={"id":"unused"}).status_code in (401, 403)
    alice, bob = login(client, "alice"), login(client, "bob")
    item = upload(client, alice, "guide.md", b"Test documentaire")
    data = {"id": item["id"], "username": "alice"}
    assert client.post(path+"/import", headers=auth(bob), json=data).status_code == 404
    assert client.post(path+"/import", headers=auth(alice), json=data).json() == {"title":"guide.md", "text":"Test documentaire"}
    assert client.get(path, headers=auth(alice)).json()["documents"] == []
    binary = upload(client, alice, "invalide.txt", b"\xff")
    assert client.post(path+"/import", headers=auth(alice), json={"id":binary["id"]}).status_code == 400


def test_rag_api_keys(client, ai, monkeypatch):
    path, public = "/api/v1/ai/knowledge", "/api/v1/rag/ask"
    alice, bob = auth(login(client, "alice")), auth(login(client, "bob"))
    base = client.get(path, headers=alice).json()
    base.update(instructions="", documents=[{"title": "Procédure", "text": "Le code Azalée est LUNE-798."}])
    assert client.put(path, headers=alice, json=base).status_code == 200
    created = client.post(path + "/keys", headers=alice, json={"name": "Mon appli"}).json()
    secret = created["secret"]
    assert secret.startswith("rag_")
    listed = client.get(path + "/keys", headers=alice).json()["keys"]
    assert len(listed) == 1 and "secret" not in listed[0] and secret not in str(listed)
    assert client.get(path + "/keys", headers=bob).json()["keys"] == []
    async def reply(endpoint, model, question, instructions, sources, genre='simple'):
        return "LUNE-798 [1]", True
    monkeypatch.setattr(rag_reponse, "answer", reply)
    q = {"question": "Quel code pour Azalee ?"}
    assert client.post(public, json=q).status_code == 401
    assert client.post(public, json=q, headers={"Authorization": "Bearer rag_faux"}).status_code == 401
    res = client.post(public, json=q, headers={"Authorization": "Bearer " + secret})
    assert res.status_code == 200 and res.json()["answer"] == "LUNE-798 [1]"
    assert client.get(path + "/keys", headers=alice).json()["keys"][0]["today"] == 1
    bob_key = client.post(path + "/keys", headers=bob, json={"name": "B"}).json()["secret"]
    assert client.post(public, json=q, headers={"Authorization": "Bearer " + bob_key}).json()["sources"] == []
    assert client.delete(path + "/keys/" + created["id"], headers=bob).status_code == 404
    assert client.delete(path + "/keys/" + created["id"], headers=alice).status_code == 200
    assert client.post(public, json=q, headers={"Authorization": "Bearer " + secret}).status_code == 401
    for i in range(5):
        assert client.post(path + "/keys", headers=alice, json={"name": str(i)}).status_code == 200
    assert client.post(path + "/keys", headers=alice, json={"name": "trop"}).status_code == 400


def test_rag_cloud_folder_and_isolation(client, ai, monkeypatch):
    from test_ai import upload
    path, public = "/api/v1/ai/knowledge", "/api/v1/rag/ask"
    alice = login(client, "alice")
    base = client.get(path, headers=auth(alice)).json()
    folder = base["folder"]
    listing = client.get("/api/drive/items", headers=auth(alice)).json()["items"]
    rag = [i for i in listing if i["id"] == folder]
    assert rag and rag[0]["name"] == "RAG" and rag[0]["special"] == "rag"
    # document hors du dossier RAG : jamais lu
    upload(client, alice, "secret.txt", b"Le coffre ouvre avec SOLEIL-42.")
    # document déposé dans le dossier RAG depuis le cloud : lu
    upload(client, alice, "guide.md", b"Le code Azalee est LUNE-798.", parent=folder)
    upload(client, alice, "photo.png", b"x", parent=folder)
    sub = client.post("/api/drive/folders", headers=auth(alice), json={"name": "Clients", "parent": folder})
    assert sub.status_code == 200, sub.text
    upload(client, alice, "faq.txt", b"Livraison sous 48 h.", parent=sub.json()["id"])
    base = client.get(path, headers=auth(alice)).json()
    assert sorted(d["title"] for d in base["documents"]) == ["faq.txt", "guide.md"] and base["skipped"] == ["photo.png"]
    # écrit depuis /ia : fichier créé dans le dossier RAG
    base["documents"].append({"title": "Horaires", "text": "Ouvert de 8 h à 17 h."})
    saved = client.put(path, headers=auth(alice), json=base).json()
    names = [i["name"] for i in client.get("/api/drive/items?folder=" + folder, headers=auth(alice)).json()["items"]]
    assert "Horaires.md" in names
    seen = []
    async def reply(endpoint, model, question, instructions, sources, genre='simple'):
        seen.extend(s["text"] for s in sources)
        return "ok", True
    monkeypatch.setattr(rag_reponse, "answer", reply)
    for k in client.get(path + "/keys", headers=auth(alice)).json()["keys"]:
        client.delete(path + "/keys/" + k["id"], headers=auth(alice))
    key = client.post(path + "/keys", headers=auth(alice), json={"name": "A", "days": 30}).json()
    assert "expires" in key, key
    assert key["expires"] - key["created"] == 30 * 86400
    h = {"Authorization": "Bearer " + key["secret"]}
    client.post(public, json={"question": "coffre SOLEIL"}, headers=h)
    assert not any("SOLEIL" in t for t in seen)
    # la clé RAG n'ouvre rien d'autre du compte
    for url in ("/api/v1/drive/items", "/api/drive/items", "/api/v1/ai/knowledge", "/api/v1/me"):
        assert client.get(url, headers=h).status_code in (401, 403, 404)
    assert client.post(path + "/keys", headers=auth(alice), json={"name": "x", "days": 7}).status_code == 400
    # suppression depuis /ia = fichier retiré du dossier RAG
    saved["documents"] = [d for d in saved["documents"] if d["title"] != "Horaires.md"]
    assert client.put(path, headers=auth(alice), json=saved).status_code == 200
    names = [i["name"] for i in client.get("/api/drive/items?folder=" + folder, headers=auth(alice)).json()["items"]]
    assert "Horaires.md" not in names and "guide.md" in names


def test_rag_reads_office_formats(client, ai):
    import io
    from test_ai import upload
    import docx, openpyxl, pptx, pdf_engine
    path = "/api/v1/ai/knowledge"
    alice = login(client, "alice")
    folder = client.get(path, headers=auth(alice)).json()["folder"]

    def save(make):
        buf = io.BytesIO(); make(buf); return buf.getvalue()
    d = docx.Document(); d.add_paragraph("Code Word MERLE-11"); t = d.add_table(1, 2); t.cell(0, 0).text = "Tableau"; t.cell(0, 1).text = "CELL-22"
    wb = openpyxl.Workbook(); wb.active["A1"] = "Tarif"; wb.active["B1"] = "PRIX-33"
    p = pptx.Presentation(); s = p.slides.add_slide(p.slide_layouts[5]); s.shapes.title.text = "Diapo HIBOU-44"
    pdfb = pdf_engine.simple_pdf([[(72, 72, "Contrat PDF RENARD-55")]])
    upload(client, alice, "a.docx", save(d.save), parent=folder)
    upload(client, alice, "b.xlsx", save(wb.save), parent=folder)
    upload(client, alice, "c.pptx", save(p.save), parent=folder)
    upload(client, alice, "d.pdf", pdfb, parent=folder)
    upload(client, alice, "e.docx", b"pas un zip", parent=folder)
    base = client.get(path, headers=auth(alice)).json()
    text = {x["title"]: x["text"] for x in base["documents"]}
    for name, word in (("a.docx", "MERLE-11"), ("a.docx", "CELL-22"), ("b.xlsx", "PRIX-33"), ("c.pptx", "HIBOU-44"), ("d.pdf", "RENARD-55")):
        assert word in text[name], (name, text.get(name))
    assert all(x["readonly"] for x in base["documents"]) and "e.docx" in base["skipped"]
    # enregistrer depuis /ia ne réécrit pas les fichiers extraits
    before = {i["name"]: i.get("size") for i in client.get("/api/drive/items?folder=" + folder, headers=auth(alice)).json()["items"]}
    for x in base["documents"]:
        x["text"] = "modifié"
    assert client.put(path, headers=auth(alice), json=base).status_code == 200
    after = {i["name"]: i.get("size") for i in client.get("/api/drive/items?folder=" + folder, headers=auth(alice)).json()["items"]}
    assert before == after


def test_rag_ocr_scanned_pdf(client, ai, monkeypatch):
    import time, pdf_engine, rag_ocr
    from test_ai import upload
    path = "/api/v1/ai/knowledge"
    alice, bob = login(client, "alice"), login(client, "bob")
    folder = client.get(path, headers=auth(alice)).json()["folder"]
    calls = []
    def fake(blob, name, pages=None):
        assert pages == [1]
        calls.append(name); return "Facture scannée numéro CHOUETTE-77"
    monkeypatch.setattr(rag_ocr, "_ocr", fake)
    from PIL import Image
    import io
    img = io.BytesIO(); Image.linear_gradient("L").save(img, "PNG")
    upload(client, alice, "scan.pdf", pdf_engine.simple_pdf([[{"image": img.getvalue()}]]), parent=folder)
    base = client.get(path, headers=auth(alice)).json()
    assert base["ocr"] and base["ocr"][0]["name"] == "scan.pdf"
    for _ in range(50):
        names = [i["name"] for i in client.get("/api/drive/items?folder=" + folder, headers=auth(alice)).json()["items"]]
        if "scan (OCR).txt" in names:
            break
        time.sleep(0.1)
    base = client.get(path, headers=auth(alice)).json()
    assert base["ocr"] == [] and any("CHOUETTE-77" in d["text"] for d in base["documents"])
    assert calls == ["scan.pdf"]
    assert client.get(path, headers=auth(bob)).json()["documents"] == []
