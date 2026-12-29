"""Lecture commune des documents : Word, Excel, PowerPoint, PDF, tableurs texte, textes. LECTURE SEULE, rien d'exécuté.

lire(chemin) -> {"blocs": [[lieu, texte, genre, extra]], "avis": [...], "format": ..., "coupe": bool}
- `lieu` : page:2, paragraph:3, table:1/row:2/cell:1, sheet:Ventes/cell:A2, slide:1/shape:2/paragraph:1, line:4, row:3, header:1, footer:1, note:2,
  comment:1, textbox:1, page:3/field:nom. `dire(lieu)` le dit en français.
- `avis` : tout ce qui n'a PAS été lu ou demande prudence. Un document n'est jamais rendu incomplet en silence.
- Illisible : le fichier ne peut pas être lu ; le message dit précisément pourquoi.

L'analyse tourne dans un processus séparé (lire_isole) : sans réseau et sans autre fichier sous Linux (Landlock + seccomp), mémoire et temps bornés
partout.
"""
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

MAX_BYTES = 50 * 1024 ** 2
MAX_ZIP, MAX_MEMBRE = 300 * 1024 ** 2, 150 * 1024 ** 2
MAX_PAGES = 5000                                            # PDF
MAX_PARTS, MAX_CELLULES, MAX_BLOCS = 2000, 300_000, 400_000
MAX_TEXTE = 20_000_000
DELAI, MEMOIRE = 150, 3 * 1024 ** 3
WORD, EXCEL, PPT = {".docx", ".docm", ".dotx"}, {".xlsx", ".xlsm", ".xltx"}, {".pptx", ".ppsx", ".pptm", ".potx"}
NOMS = {"word": "un document Word", "excel": "un classeur Excel", "ppt": "une présentation PowerPoint", "pdf": "un PDF", "odf": "un document OpenDocument",
        "image": "une image", "zip": "une archive", "ole": "un document Office ancien (97-2003)", "exe": "un programme"}


class Illisible(Exception):
    pass


def _source(chemin):
    """Un chemin tel quel, ou un document déjà en mémoire (octets : membre d'une archive)."""
    return io.BytesIO(chemin) if isinstance(chemin, bytes) else chemin


def _flux(chemin):
    return io.BytesIO(chemin) if isinstance(chemin, bytes) else open(chemin, "rb")


# ---------------------------------------------------------------- lieux
_MOTS = {"page": "page", "paragraph": "paragraphe", "table": "tableau", "cell": "cellule", "slide": "diapositive", "shape": "bloc", "line": "ligne",
         "row": "ligne", "header": "en-tête", "footer": "pied de page", "note": "note", "comment": "commentaire", "textbox": "zone de texte",
         "sheet": "feuille", "field": "champ", "notes": "commentaires de l'orateur", "ocr": "lue par OCR, confiance", "part": "suite"}


def dire(lieu):
    m = re.fullmatch(r"sheet:(.*)/cell:([A-Z]+\d+)(/comment)?", lieu, re.S)
    if m:
        return "feuille « %s », cellule %s%s" % (m[1], m[2], " (commentaire)" if m[3] else "")
    return ", ".join((_MOTS.get(p.partition(":")[0], p.partition(":")[0]) + " " + p.partition(":")[2]).strip() for p in lieu.split("/"))


# ---------------------------------------------------------------- reconnaissance du vrai format
def _est_texte(t):
    """Début de fichier sans octet nul ni caractère de commande : les vrais PDF (octets hauts), images, archives et programmes n'y ressemblent pas."""
    if b"\0" in t or sum(c < 9 or 13 < c < 32 for c in t) > len(t) * 0.02:
        return False
    try:
        t.decode("utf-8")
        return True
    except UnicodeDecodeError as x:
        return x.start >= len(t) - 3 or t[:5] != b"%PDF-"


def _nature(chemin, texte_attendu=False):
    with _flux(chemin) as f:
        t = f.read(8192)
    if texte_attendu and _est_texte(t):                      # « MZ;Maputo », « GIF89a est un format », « ```\n%PDF-1.4 »
        return "texte"
    if t[:4] == b"%PDF" or b"%PDF-" in t[:1024]:
        return "pdf"
    if t[:4] == b"PK\x03\x04" or t[:4] == b"PK\x05\x06":
        try:
            with zipfile.ZipFile(_source(chemin)) as z:
                n = set(z.namelist())
                if "word/document.xml" in n:
                    return "word"
                if "xl/workbook.xml" in n:
                    return "excel"
                if "ppt/presentation.xml" in n:
                    return "ppt"
                if "content.xml" in n and "mimetype" in n:
                    return "odf"
        except (zipfile.BadZipFile, OSError, ValueError):
            return "zip-abime"
        return "zip"
    if t[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "ole"
    if t[:2] == b"MZ" or t[:4] == b"\x7fELF":
        return "exe"
    if t[:8] == b"\x89PNG\r\n\x1a\n" or t[:3] == b"\xff\xd8\xff" or t[:6] in (b"GIF87a", b"GIF89a") or (t[:4] == b"RIFF" and t[8:12] == b"WEBP"):
        return "image"
    return "texte"


def _ole_chiffre(chemin):
    with _flux(chemin) as f:
        b = f.read(MAX_BYTES)
    return "EncryptedPackage".encode("utf-16-le") in b


def _controle_zip(chemin):
    try:
        with zipfile.ZipFile(_source(chemin)) as z:
            l = z.infolist()
            if len(l) > 20000 or sum(i.file_size for i in l) > MAX_ZIP or any(
                    i.file_size > MAX_MEMBRE or (i.file_size >= 1024 ** 2 and i.file_size > max(1, i.compress_size) * 300) for i in l):
                raise Illisible("Fichier anormalement volumineux une fois décompressé : lecture refusée par sécurité.")
            for i in l:
                if i.filename.endswith((".xml", ".rels")):
                    with z.open(i) as f:
                        if b"<!DOCTYPE" in f.read(4096).replace(b"\0", b""):       # UTF-16 compris
                            raise Illisible("Document Office anormal (définitions externes interdites) : lecture refusée par sécurité.")
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError, RuntimeError, EOFError):
        raise Illisible("Fichier abîmé ou incomplet : il ne s'ouvre pas.") from None


class _Doc:
    def __init__(self, fmt):
        self.format, self.blocs, self.avis, self.n, self.coupe = fmt, [], [], 0, False

    def plein(self):
        return self.coupe

    def bloc(self, lieu, texte, genre="texte", **extra):
        if self.coupe:
            return
        if self.n + len(texte) > MAX_TEXTE or len(self.blocs) >= MAX_BLOCS:
            texte, self.coupe = texte[:max(0, MAX_TEXTE - self.n)], True
            self.dit("Document trop long : la lecture s'arrête à %s. La suite n'est pas lue." % dire(lieu))
        self.n += len(texte)
        self.blocs.append([lieu, texte, genre, extra])

    def dit(self, m):
        if m not in self.avis:
            self.avis.append(m)

    def rendu(self):
        return {"format": self.format, "blocs": self.blocs, "avis": self.avis, "coupe": self.coupe}


# ---------------------------------------------------------------- Word
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"


def _word(chemin):
    import docx
    d = docx.Document(_source(chemin))
    D = _Doc("word")
    zones, styles, suivi, images, ou = [], {}, [0, 0], [0], [""]      # ou : endroit en cours, pour situer les zones de texte
    try:
        styles = {s.style_id: s.name for s in d.styles}
    except Exception:  # noqa: BLE001
        pass

    def texte(el):
        """Texte visible : ajouts suivis, liens, champs de formulaire compris ; retraits suivis et codes de champ exclus."""
        out = []

        def va(e):
            for c in e:
                t = c.tag
                if not isinstance(t, str):
                    continue
                if t in (_W + "del", _W + "moveFrom"):
                    suivi[1] += 1
                elif t == _W + "txbxContent":
                    zones.append((ou[0], c))
                elif t == _MC + "AlternateContent":
                    ch = c.find(_MC + "Choice")
                    va(ch if ch is not None else c)
                elif t == _W + "t" or t == "{http://schemas.openxmlformats.org/officeDocument/2006/math}t":      # équations : à plat
                    out.append(c.text or "")
                elif t == _W + "tab":
                    if c.getparent().tag == _W + "r":
                        out.append("\t")
                elif t in (_W + "br", _W + "cr"):
                    out.append("\n")
                elif t == _W + "sym":
                    out.append("[symbole]")
                elif t == _W + "altChunk":
                    D.dit("Contenu importé d'un autre fichier (altChunk) : non lu.")
                elif t == _W + "noBreakHyphen":
                    out.append("-")
                elif t in (_W + "footnoteReference", _W + "endnoteReference"):
                    out.append("[note%s %s]" % (" de fin" if "end" in t else "", c.get(_W + "id")))
                elif t in (_W + "instrText", _W + "delText", _W + "pPr", _W + "rPr", _W + "sdtPr", _W + "tbl"):
                    continue
                else:
                    if t in (_W + "ins", _W + "moveTo"):
                        suivi[0] += 1
                    elif t.endswith("}blip"):
                        images[0] += 1
                    va(c)
        va(el)
        return "".join(out)

    compte = {"paragraph": 0, "table": 0}

    def cellule(tc):
        l = []
        for c in _enfants(tc):
            if c.tag == _W + "p":
                l.append(texte(c))
            elif c.tag == _W + "tbl":
                l.append(" / ".join(" ; ".join(cellule(x) for x in _cells(r)) for r in _rows(c)))
        return "\n".join(x for x in l if x.strip())

    def _enfants(el):
        for c in el:
            if c.tag in (_W + "sdt",):
                s = c.find(_W + "sdtContent")
                if s is not None:
                    yield from _enfants(s)
            elif c.tag in (_W + "ins", _W + "moveTo", _W + "customXml", _W + "smartTag"):
                yield from _enfants(c)
            else:
                yield c

    def _rows(t):
        return [r for r in _enfants(t) if r.tag == _W + "tr"]

    def _cells(r):
        return [c for c in _enfants(r) if c.tag == _W + "tc"]

    def corps(el, prefixe=""):
        for c in _enfants(el):
            if D.plein():
                return
            if c.tag == _W + "altChunk":
                D.dit("Contenu importé d'un autre fichier (altChunk) : non lu.")
            elif c.tag == _W + "p":
                compte["paragraph"] += not prefixe
                ou[0] = "paragraph:%d/" % compte["paragraph"]
                st = c.find(_W + "pPr/" + _W + "pStyle")
                st = styles.get(st.get(_W + "val"), "") if st is not None else ""
                D.bloc(prefixe or "paragraph:%d" % compte["paragraph"], texte(c), "paragraphe", style="" if st == "Normal" else st)
            elif c.tag == _W + "tbl":
                compte["table"] += 1
                ou[0] = "table:%d/" % compte["table"]
                n, lignes = compte["table"], _rows(c)
                for i, r in enumerate(lignes, 1):
                    col = 0
                    for k, tc in enumerate(_cells(r), 1):
                        pr = tc.find(_W + "tcPr")
                        span = pr.find(_W + "gridSpan") if pr is not None else None
                        vm = pr.find(_W + "vMerge") if pr is not None else None
                        span = int(span.get(_W + "val") or 1) if span is not None else 1
                        if vm is None or vm.get(_W + "val") == "restart":
                            D.bloc("%stable:%d/row:%d/cell:%d" % (prefixe and prefixe + "/", n, i, k), cellule(tc), "cellule", col=col, lignes=len(lignes), t=n, l=i)
                        col += min(max(span, 1), 200)

    corps(d.element.body)
    ou[0] = ""
    vus = set()
    for k, s in enumerate(d.sections, 1):
        for genre, objs in (("header", (s.header, s.first_page_header, s.even_page_header)), ("footer", (s.footer, s.first_page_footer, s.even_page_footer))):
            for o in objs:
                if o.is_linked_to_previous or id(o.part) in vus:
                    continue
                vus.add(id(o.part))
                t = "\n".join(x for x in (texte(p) for p in o._element.iter(_W + "p")) if x.strip())
                if t:
                    D.bloc("%s:%d" % (genre, k), t, "annexe")
    from lxml import etree
    lecteur = etree.XMLParser(resolve_entities=False, no_network=True)
    for rel in d.part.rels.values():
        if rel.is_external:
            continue
        g = rel.reltype.rsplit("/", 1)[-1]
        if g in ("footnotes", "endnotes", "comments"):
            racine = etree.fromstring(rel.target_part.blob, lecteur)
            for i, n in enumerate(racine, 1):
                if n.get(_W + "type") in ("separator", "continuationSeparator", "continuationNotice"):
                    continue
                t = "\n".join(x for x in (texte(p) for p in n.iter(_W + "p")) if x.strip())
                if t:
                    D.bloc(("comment:%d" % i) if g == "comments" else "note:%s%s" % (n.get(_W + "id"), " (fin)" if g == "endnotes" else ""), t, "annexe")
    i = 0
    while i < len(zones) and i < 5000:                       # une zone peut en contenir une autre
        t = "\n".join(x for x in (texte(p) for p in zones[i][1] if p.tag == _W + "p") if x.strip())
        i += 1
        if t:
            D.bloc("%stextbox:%d" % (zones[i - 1][0], i), t, "annexe")
    if suivi[0] or suivi[1]:
        D.dit("Modifications suivies non acceptées : les ajouts sont inclus dans le texte, les passages retirés ne le sont pas.")
    if images[0]:
        D.dit("%d image(s) dans le document : leur contenu n'est pas lu." % images[0])
    return D


# ---------------------------------------------------------------- Excel
def _valeur(v, f):
    """Valeur telle que le tableur l'affiche, à peu près : dates, pourcentages, monnaie."""
    import datetime
    if v is None:
        return ""
    if isinstance(v, bool):
        return "VRAI" if v else "FAUX"
    if isinstance(v, datetime.datetime):
        return v.strftime("%d/%m/%Y" if not (v.hour or v.minute or v.second) else "%d/%m/%Y %H:%M:%S" if v.second else "%d/%m/%Y %H:%M")
    if isinstance(v, datetime.date):
        return v.strftime("%d/%m/%Y")
    if isinstance(v, (datetime.time, datetime.timedelta)):
        return str(v)
    if isinstance(v, (int, float)):
        f = (f or "").split(";")[0]
        nu = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", f)
        if "%" in nu:
            return "%s%%" % ("%.15g" % float("%.12g" % (v * 100)))
        m = re.search(r'\[\$([^\-\]]+)', f) or re.search(r'"\s*([^"\d\s][^"\d]{0,8}?)\s*"', f) or re.search(r'([€$£¥])', nu)
        s = "%.15g" % v if isinstance(v, float) else str(v)
        ech = re.search(r"[0#?](,+)[^0#?,]*$", nu)            # « #,##0,"k" » : le tableur divise par mille à chaque virgule finale
        exact = ""
        if ech:
            dec = re.search(r"\.([0#?]+)", nu)
            s, exact = "%.*f" % (len(dec[1]) if dec else 0, v / 1000 ** len(ech[1])), " (valeur exacte %s)" % s
        u = m[1].strip() if m else ""
        if u and re.search(r"[\w:]$", u) and re.search(r"[0#?]", f) and f.find(u) < re.search(r"[0#?]", f).start() and "[$" not in f:
            return u + " " + s + exact                       # « "Total : "0 »
        return s + (" " + u if u else "") + exact
    return str(v)


def _excel(chemin):
    import openpyxl
    D = _Doc("excel")
    vals = openpyxl.load_workbook(io.BytesIO(_flux(chemin).read()), data_only=True, keep_links=False)
    forms = openpyxl.load_workbook(io.BytesIO(_flux(chemin).read()), data_only=False, keep_links=False)
    vues, sans, objets = 0, 0, 0
    for ws in vals.worksheets:
        if D.plein():
            break
        wf = forms[ws.title]
        if ws.sheet_state != "visible":
            D.dit("Feuille masquée « %s » : lue aussi." % ws.title)
        D.bloc("sheet:%s" % ws.title, "", "feuille", dim=ws.dimensions, cachee=ws.sheet_state != "visible")
        objets += len(getattr(ws, "_charts", ())) + len(getattr(ws, "_images", ()))
        for (l, c), cel in sorted(wf._cells.items()):
            if cel.value is None and cel.comment is None:       # case vide seulement mise en forme
                continue
            vues += 1
            if vues > MAX_CELLULES:
                D.coupe = True
                D.dit("Classeur trop grand : lecture arrêtée après %d cellules, à la feuille « %s », ligne %d. La suite n'est pas lue." % (MAX_CELLULES, ws.title, l))
                break
            f, com = cel.value, cel.comment
            formule = "=" + str(f.text or "").lstrip("=") if hasattr(f, "text") and hasattr(f, "ref") else f if isinstance(f, str) and cel.data_type == "f" else ""
            v = ws._cells.get((l, c))
            t = _valeur(v.value if v is not None else None, cel.number_format)
            if formule and (v is None or v.value is None):
                sans += 1
                t = "?"
            lieu = "sheet:%s/cell:%s" % (ws.title, cel.coordinate)
            if t or formule:
                D.bloc(lieu, t + (" (%s)" % formule if formule else ""), "case", l=l, c=c)
            if com is not None and (com.text or "").strip():
                D.bloc(lieu + "/comment", com.text.strip(), "annexe")
    objets += len(getattr(vals, "chartsheets", ()))
    if sans:
        D.dit("%d formule(s) sans résultat enregistré (affichées « ? ») : ouvrir puis enregistrer le fichier dans un tableur pour les calculer." % sans)
    if objets:
        D.dit("%d graphique(s) ou image(s) : non lus." % objets)
    return D


# ---------------------------------------------------------------- PowerPoint
def _ppt(chemin):
    from pptx import Presentation
    from pptx.util import Emu  # noqa: F401
    D = _Doc("ppt")
    P = Presentation(_source(chemin))
    images = graph = 0
    for n, s in enumerate(P.slides, 1):
        if n > MAX_PARTS or D.plein():
            D.coupe = True
            D.dit("Présentation trop longue : lecture arrêtée avant la diapositive %d." % n)
            break
        cachee = s._element.get("show") == "0"
        if cachee:
            D.dit("Diapositive %d masquée : lue aussi." % n)
        D.bloc("slide:%d" % n, "", "diapositive", cachee=cachee)
        titre = s.shapes.title
        titre = titre.shape_id if titre is not None else None

        def formes(l, prefixe, prof=0):
            nonlocal images, graph
            for k, f in enumerate(l, 1):
                p = "%s/shape:%s" % ("slide:%d" % n, prefixe + str(k))
                if hasattr(f, "shapes"):
                    if prof < 20:
                        formes(f.shapes, prefixe + str(k) + ".", prof + 1)
                    continue
                if getattr(f, "has_text_frame", False) and f.has_text_frame:
                    for i, g in enumerate(f.text_frame.paragraphs, 1):
                        if g.text.strip():
                            D.bloc("%s/paragraph:%d" % (p, i), g.text.replace("\x0b", "\n"), "titre" if f.shape_id == titre and not prefixe else "point")
                if getattr(f, "has_table", False) and f.has_table:
                    for i, r in enumerate(f.table.rows, 1):
                        for j, c in enumerate(r.cells, 1):
                            if not c.is_spanned:
                                D.bloc("slide:%d/table:%s/row:%d/cell:%d" % (n, prefixe + str(k), i, j), c.text, "cellule", col=j - 1, t=prefixe + str(k), l=i, lignes=0)
                if str(f._element.tag).endswith("}pic"):       # sans shape_type : il échoue sur une forme sans géométrie
                    images += 1
                if getattr(f, "has_chart", False) and f.has_chart:
                    graph += 1
                for r in f._element.iter("{http://schemas.openxmlformats.org/drawingml/2006/diagram}relIds"):
                    from lxml import etree
                    x = etree.fromstring(s.part.related_part(r.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}dm")).blob, etree.XMLParser(resolve_entities=False, no_network=True))
                    t = ["".join(a.text or "" for a in q.iter("{http://schemas.openxmlformats.org/drawingml/2006/main}t")) for q in x.iter("{http://schemas.openxmlformats.org/drawingml/2006/main}p")]
                    D.bloc(p, "\n".join(z for z in t if z.strip()), "point")
        formes(s.shapes, "")
        for k, alt in enumerate(s._element.iter(_MC + "AlternateContent"), 1):          # formes récentes, que la bibliothèque saute
            ch = alt.find(_MC + "Choice")
            for i, g in enumerate((ch if ch is not None else alt).iter("{http://schemas.openxmlformats.org/drawingml/2006/main}p"), 1):
                t = "".join(a.text or "" for a in g.iter("{http://schemas.openxmlformats.org/drawingml/2006/main}t"))
                if t.strip():
                    D.bloc("slide:%d/shape:autre %d/paragraph:%d" % (n, k, i), t, "point")
        if s.has_notes_slide and s.notes_slide.notes_text_frame is not None and s.notes_slide.notes_text_frame.text.strip():
            D.bloc("slide:%d/notes" % n, s.notes_slide.notes_text_frame.text.strip(), "annexe")
    if images or graph:
        D.dit("%d image(s) et %d graphique(s) : non lus." % (images, graph))
    return D


# ---------------------------------------------------------------- PDF
def _plages(l):
    out, l = [], sorted(l)
    for n in l:
        if out and out[-1][1] == n - 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(str(a) if a == b else "%d à %d" % (a, b) for a, b in out)


PEU, COUVRE = 200, 0.55           # une image qui couvre la page et moins de 200 caractères : un scan avec un tampon ou un numéro


def _aspect(doc, i):
    """(part de la page couverte par des images, page blanche une fois dessinée). Sans bibliothèque de calcul : histogramme de Pillow."""
    import pypdfium2.raw as raw
    page = doc[i]
    try:
        l, h = page.get_size()
        c = 0.0
        for o in page.get_objects(max_depth=4):
            if o.type == raw.FPDF_PAGEOBJ_IMAGE:
                x0, y0, x1, y1 = o.get_bounds()
                c += max(0, min(x1, l) - max(x0, 0)) * max(0, min(y1, h) - max(y0, 0))
        im = page.render(scale=min(1.0, 700 / max(l, h, 1))).to_pil().convert("L")
    finally:
        page.close()
    g = im.histogram()
    fond = max(range(0, 256, 8), key=lambda v: sum(g[v:v + 8])) + 4      # ton dominant : papier blanc, gris ou négatif
    return min(1.0, c / max(1.0, l * h)), sum(x for v, x in enumerate(g) if abs(v - fond) > 40) < sum(g) * 0.0008


def _illisible(t):
    """Texte intégré sans valeur : police mal encodée, page par page."""
    u = [c for c in t if not c.isspace()]
    return len(u) >= 20 and sum(c == "\ufffd" or 0xE000 <= ord(c) <= 0xF8FF or ord(c) >= 0xF0000 for c in u) > len(u) * 0.1


def dit_a_lire(pages):
    return "Page(s) %s : scan ou dessin sans texte exploitable, contenu NON LU. Il faut la reconnaissance de texte (OCR) locale ou regarder la page." % _plages(pages)


def _pdf(chemin):
    import pdf_engine as E
    D = _Doc("pdf")
    try:
        doc = E.open_doc(chemin)
    except E.PdfRefused as e:
        raise Illisible("PDF protégé par mot de passe : il faut une copie sans mot de passe." if "mot de passe" in str(e) else "PDF abîmé ou incomplet : il ne s'ouvre pas.") from None
    try:
        import pdfplumber
        plomb = pdfplumber.open(_source(chemin))
    except Exception:  # noqa: BLE001
        plomb = None
    images, vides, rates, codes = [], [], [], []
    try:
        n = len(doc)
        for i in range(min(n, MAX_PAGES)):
            try:
                t = E.page_text(doc, i).strip()
            except Exception:  # noqa: BLE001
                t = ""
                rates.append(i + 1)
            if _illisible(t):
                codes.append(i + 1)
                images.append(i + 1)
            elif len(t) < PEU and i + 1 not in rates:
                try:
                    couvert, blanche = _aspect(doc, i)
                    if not t and blanche:
                        vides.append(i + 1)
                    elif not t or couvert >= COUVRE:           # texte dessiné, scan, ou scan avec seulement un tampon numérique
                        images.append(i + 1)
                except Exception:  # noqa: BLE001
                    images.append(i + 1)
            D.bloc("page:%d" % (i + 1), t, "page")
            if plomb is not None and i < 300 and t:
                try:
                    for k, rows in enumerate(plomb.pages[i].extract_tables(), 1):
                        if rows and len(rows) > 1:
                            D.bloc("page:%d/table:%d" % (i + 1, k), "\n".join("\t".join("" if c is None else str(c).replace("\n", " ") for c in r) for r in rows), "tableau")
                    plomb.pages[i].close()
                except Exception:  # noqa: BLE001
                    pass
        trop = n > MAX_PAGES
    finally:
        doc.close()
        if plomb is not None:
            plomb.close()
    try:
        import pikepdf
        with pikepdf.open(_source(chemin)) as p:
            if "/Names" in p.Root and "/EmbeddedFiles" in p.Root.Names:
                D.dit("Fichier(s) joint(s) à l'intérieur de ce PDF : non lus.")
            for i, pg in enumerate(p.pages[:MAX_PAGES], 1):
                for a in pg.get("/Annots", []):
                    if a.get("/Subtype") in ("/FreeText", "/Text", "/Highlight", "/Underline", "/StrikeOut", "/Square", "/Circle", "/Stamp") and str(a.get("/Contents") or "").strip():
                        D.bloc("page:%d/comment:%s" % (i, "annotation"), str(a["/Contents"]).replace("\r", "\n").strip(), "annexe")
                        continue
                    if a.get("/Subtype") != "/Widget":
                        continue
                    x = a if "/V" in a or "/Parent" not in a else a["/Parent"]
                    v = x.get("/V")
                    if v is not None and not isinstance(v, (pikepdf.Dictionary, pikepdf.Stream)) and str(v).strip() not in ("", "/Off"):
                        D.bloc("page:%d/field:%s" % (i, re.sub(r"[/:\s]+", " ", str(x.get("/T") or a.get("/T") or "?"))[:60]), str(v).lstrip("/"), "champ")
    except Exception:  # noqa: BLE001
        D.dit("Champs de formulaire et annotations du PDF : non vérifiés.")
    if images:
        D.dit(dit_a_lire(images))
    if codes:
        D.dit("Page(s) %s : le texte enregistré est illisible (police mal encodée), ne pas s'y fier." % _plages(codes))
    if vides:
        D.dit("Page(s) %s : vide(s)." % _plages(vides))
    if trop:                                                 # dit après la lecture : `coupe` arrête l'ajout des blocs
        D.coupe = True
        D.dit("PDF de %d pages : seules les %d premières sont lues." % (n, MAX_PAGES))
    if rates:
        D.dit("Page(s) %s : lecture impossible, contenu inconnu." % _plages(rates))
    D.blocs.sort(key=lambda b: int(re.match(r"page:(\d+)", b[0])[1]))
    D.sans_texte = images
    return D


# ---------------------------------------------------------------- textes
def decoder(b):
    """(texte, encodage). Illisible si le contenu est binaire."""
    for m, e in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe\0\0", "utf-32"), (b"\0\0\xfe\xff", "utf-32"), (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if b.startswith(m):
            return b.decode(e, "replace"), e
    t = b[:4096]
    if b"\0" in t:
        for e, k in (("utf-16-le", 1), ("utf-16-be", 0)):    # UTF-16 sans marque : un octet nul sur deux
            if len(t) > 8 and t[k::2].count(0) > len(t) * 0.4 and t[1 - k::2].count(0) == 0:
                return b.decode(e, "replace"), e
        raise Illisible("Fichier binaire : ce n'est pas un texte lisible.")
    try:
        return b.decode("utf-8"), "utf-8"
    except UnicodeDecodeError as x:
        if x.start >= len(b) - 3 and x.start:                # lecture coupée au milieu du dernier caractère
            return b[:x.start].decode("utf-8"), "utf-8"
        if sum(c < 9 or 13 < c < 32 for c in t) > len(t) * 0.02:
            raise Illisible("Fichier binaire : ce n'est pas un texte lisible.") from None
        r = b.decode("utf-8", "replace")
        if sum(c > "\x7f" for c in r) > 20 * r.count("\ufffd") and r.count("\ufffd") < 50:      # de l'UTF-8 avec quelques octets abîmés, pas du Windows
            return r, "utf-8"
        return b.decode("cp1252", "replace"), "cp1252"


def separateur(texte, ext):
    if ext == ".tsv":
        return "\t"
    nu = re.sub(r'"[^"]*"', "", texte[:20000])
    l = [x for x in nu.splitlines() if x.strip()][:20]
    def note(s):
        n = [x.count(s) for x in l]
        return (min(n) > 0, min(n) == max(n) and n and n[0] > 0, sum(n))
    return max(";\t,|", key=note) if l else ","


def _texte(chemin, ext):
    with _flux(chemin) as f:
        t, enc = decoder(f.read(MAX_BYTES))
    D = _Doc("texte")
    if "\ufffd" in t[:200000]:
        D.dit("Certains caractères sont illisibles (encodage %s abîmé)." % enc)
    if ext in (".csv", ".tsv"):
        D.format = "csv"
        csv.field_size_limit(MAX_BYTES)
        s = separateur(t, ext)
        lire_csv = lambda **k: csv.reader(io.StringIO(t, newline=""), delimiter=s, **k)
        try:
            quote = {}
            if t.count('"') % 2 and any(x.count("\n") >= 2 for r in lire_csv() for x in r):
                quote = {"quoting": csv.QUOTE_NONE}         # guillemet jamais fermé : il avalerait les lignes suivantes
                D.dit("Guillemet non fermé dans ce tableur texte : lu ligne par ligne, guillemets laissés tels quels.")
            for i, r in enumerate(lire_csv(**quote), 1):
                D.bloc("row:%d" % i, "\t".join(x.replace("\r\n", " ").replace("\n", " ").replace("\t", " ") for x in r), "ligne")
        except csv.Error:
            raise Illisible("Tableur texte mal formé.") from None
        return D
    if ext in (".html", ".htm"):
        from html.parser import HTMLParser
        lignes, saute = {}, [0]

        class H(HTMLParser):
            def handle_starttag(self, t, a):
                saute[0] += t in ("script", "style", "template", "noscript")

            def handle_endtag(self, t):
                if t in ("script", "style", "template", "noscript") and saute[0]:
                    saute[0] -= 1

            def handle_data(self, d):
                if not saute[0] and d.strip():
                    for k, x in enumerate(d.split("\n")):
                        if x.strip():
                            lignes.setdefault(self.getpos()[0] + k, []).append(x.strip())
        H(convert_charrefs=True).feed(t)
        for n in sorted(lignes):
            D.bloc("line:%d" % n, " ".join(lignes[n]).replace("\xa0", " "), "ligne")
        D.dit("Page web : texte visible seulement (ni scripts, ni styles, ni images).")
        return D
    for i, x in enumerate(t.replace("\r\n", "\n").replace("\r", "\n").split("\n"), 1):
        D.bloc("line:%d" % i, x, "ligne")
    return D


# ---------------------------------------------------------------- entrée
def lire(chemin, nom=None):
    """Analyse dans CE processus. Préférer lire_isole. `chemin` : fichier, ou octets d'un document déjà en mémoire (`nom` alors obligatoire)."""
    ext = os.path.splitext(nom or chemin)[1].lower()
    taille = len(chemin) if isinstance(chemin, bytes) else os.path.getsize(chemin)
    if taille == 0:
        raise Illisible("Fichier vide (0 octet) : il n'y a rien à lire.")
    if taille > MAX_BYTES:
        raise Illisible("Fichier de plus de 50 Mo : trop volumineux pour la lecture.")
    veut = "word" if ext in WORD else "excel" if ext in EXCEL else "ppt" if ext in PPT else "pdf" if ext == ".pdf" else "texte"
    nat = _nature(chemin, veut == "texte")
    if nat == "zip-abime" or (veut != "texte" and nat in ("texte", "zip") and veut != nat):
        raise Illisible("Fichier abîmé ou incomplet : il ne s'ouvre pas." if veut != "texte" or nat == "zip-abime" else "")
    if nat == "ole":
        if _ole_chiffre(chemin):
            raise Illisible("Document protégé par mot de passe : il faut une copie sans mot de passe.")
        raise Illisible("Document Office ancien (97-2003) nommé « %s » : à convertir avant lecture." % ext)
    if nat in ("image", "exe", "zip", "odf"):
        raise Illisible("Ce fichier est en réalité %s, pas un texte.%s" % (NOMS[nat], " Fichier binaire." if nat == "exe" else ""))
    if nat in ("word", "excel", "ppt"):
        _controle_zip(chemin)
    try:
        D = {"word": _word, "excel": _excel, "ppt": _ppt, "pdf": _pdf}[nat](chemin) if nat != "texte" else _texte(chemin, ext)
    except (Illisible, MemoryError):
        raise
    except Exception as e:  # noqa: BLE001
        raise Illisible("Fichier abîmé : lecture impossible (%s)." % type(e).__name__) from None
    if nat != veut:
        D.avis.insert(0, "Ce fichier est en réalité %s malgré son nom « %s »." % (NOMS[nat], ext))
    if not any(b[1].strip() for b in D.blocs):
        D.avis.insert(0, "Aucun texte dans ce fichier." + ("" if len(D.avis) else " Il s'ouvre, mais il est vide."))
    r = D.rendu()
    r["sans_texte"] = getattr(D, "sans_texte", [])
    return r


def _processus(args, entree, sortie):
    """Windows : analyseur dans un processus à part, mémoire bornée, tué avec son parent, sans les secrets de l'environnement."""
    ici = os.path.dirname(os.path.abspath(__file__))
    if ici not in sys.path:
        sys.path.insert(0, ici)
    from media_conversion import ResourceJob
    env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA")}
    p = subprocess.Popen([sys.executable, "-X", "utf8", "-B", os.path.join(ici, "doc_lecture.py")] + args, stdin=entree, stdout=sortie, stderr=subprocess.DEVNULL, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    job = ResourceJob(MEMOIRE, 2 if sys.prefix != sys.base_prefix else 1)      # un « venv » Windows lance deux processus
    job.attach(p)
    return p, job


def lire_isole(chemin, nom=None):
    """Même résultat, dans un processus séparé et borné. Aucun repli non isolé."""
    ici = os.path.dirname(os.path.abspath(__file__))
    moi = os.path.join(ici, "doc_lecture.py")
    nom = "x" + os.path.splitext(nom or chemin)[1].lower()
    job = None
    with tempfile.TemporaryDirectory(prefix="lecture-") as prive:
        if os.name == "posix":
            # Copie privée du code et du document : Landlock ne sait pas autoriser un fichier des disques Windows (9p)
            jail = os.path.join(ici, "analysis_jail.py")
            for f in ("doc_lecture.py", "pdf_engine.py"):
                shutil.copyfile(os.path.join(ici, f), os.path.join(prive, f))
            moi, copie = os.path.join(prive, "doc_lecture.py"), os.path.join(prive, "document")
            shutil.copyfile(chemin, copie)
            lit = [sys.executable, sys.prefix + "/pyvenv.cfg", sys.prefix + "/lib", prive]
            cmd = [sys.executable, "-I", jail] + [x for p in lit if os.path.exists(p) for x in ("--read", p)] + ["--cpu", str(DELAI), "--", sys.executable, "-I", moi, copie, nom]
            p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True, env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": "/nonexistent"})
        else:
            p, job = _processus([chemin, nom], subprocess.DEVNULL, subprocess.PIPE)
        tue = []

        def stop():
            tue.append(1)
            if os.name == "posix":
                import signal
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                    return
                except OSError:
                    pass
            p.kill()
        import threading
        garde = threading.Timer(DELAI, stop)
        garde.daemon = True
        garde.start()
        try:
            b = p.stdout.read(MAX_TEXTE * 8 + 1)
        finally:
            garde.cancel()
            trop = bool(tue)
            stop()
            p.wait()
            p.stdout.close()
            if job:
                job.close()
        if trop:
            raise Illisible("Lecture trop longue : arrêtée après %d secondes." % DELAI)
    try:
        r = json.loads(b)
    except ValueError:
        raise Illisible("Lecture isolée indisponible ou arrêtée (mémoire ou document trop complexe).") from None
    if r.get("erreur"):
        raise Illisible(r["erreur"])
    return r


class Ouvrier:
    """Windows : un même processus isolé lit plusieurs documents à la suite (ouvrir une base de 200 fichiers ne lance pas 200 processus).
    Un document qui le bloque ou le tue ne fait échouer que lui : le suivant repart avec un processus neuf. Arrêté après une minute sans travail."""
    REPOS = 60

    def __init__(self):
        import threading
        self.verrou, self.p, self.job, self.fil = threading.Lock(), None, None, None

    def _arret(self):
        p, job, self.p, self.job = self.p, self.job, None, None
        if p:
            p.kill()
            p.wait()
            p.stdin.close()
            p.stdout.close()
        if job:
            job.close()

    def arreter(self):
        with self.verrou:
            self._arret()

    def lire(self, chemin, nom):
        import threading
        with self.verrou:
            if self.fil:
                self.fil.cancel()
            try:
                for reprise in (False, True):
                    neuf = self.p is None or self.p.poll() is not None
                    if neuf:
                        self._arret()
                        self.p, self.job = _processus(["--suite"], subprocess.PIPE, subprocess.PIPE)
                    tue = []
                    garde = threading.Timer(60, lambda p=self.p: (tue.append(1), p.kill()))      # plus court : les autres membres attendent leur tour
                    garde.daemon = True
                    garde.start()
                    try:
                        self.p.stdin.write((json.dumps([os.path.abspath(chemin), "x" + os.path.splitext(nom)[1].lower()]) + "\n").encode())
                        self.p.stdin.flush()
                        n = self.p.stdout.readline(32)
                        r = json.loads(self.p.stdout.read(int(n)) if n.strip().isdigit() and int(n) <= MAX_TEXTE * 8 else b"")
                        break
                    except (OSError, ValueError):
                        self._arret()
                        if neuf or tue or reprise:                  # processus ancien déjà mort : un seul nouvel essai, avec un neuf
                            raise Illisible("Lecture arrêtée : document trop long ou trop complexe à analyser.") from None
                    finally:
                        garde.cancel()
            finally:
                self.fil = threading.Timer(self.REPOS, self._repos)
                self.fil.daemon = True
                self.fil.start()
        if r.get("erreur"):
            raise Illisible(r["erreur"])
        return r

    def _repos(self):
        if self.verrou.acquire(blocking=False):
            try:
                self._arret()
            finally:
                self.verrou.release()


OUVRIER = Ouvrier()
_CACHE = {}


def lire_garde(chemin, nom=None):
    """lire_isole, avec les 4 derniers documents gardés en mémoire (relecture par tranches)."""
    s = os.stat(chemin)
    k = (os.path.realpath(chemin), s.st_mtime_ns, s.st_size, os.path.splitext(nom or chemin)[1].lower())
    if k not in _CACHE:
        r = lire_isole(chemin, nom)
        while len(_CACHE) >= 4:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[k] = r
    return _CACHE[k]


# ---------------------------------------------------------------- texte suivi, pour le modèle
def rendre(r):
    """Texte à plat, repères compris (« === Page 2 === », « L4 », « [tableau…] »). Sans les avis : voir `entete`."""
    out, i, B = [], 0, r["blocs"]
    fin = {"header": "[en-tête] ", "footer": "[pied de page] ", "comment": "[commentaire] ", "textbox": "[zone de texte] "}
    while i < len(B):
        lieu, t, g, x = B[i]
        if g == "cellule":
            j, lignes = i, {}
            while j < len(B) and B[j][2] == "cellule" and B[j][3]["t"] == x["t"]:
                lignes.setdefault(B[j][3]["l"], {})[B[j][3]["col"]] = B[j][1].replace("\n", " ")
                j += 1
            larg = max(max(c) for c in lignes.values()) + 1
            out.append("[tableau : %d lignes x %d colonnes]" % (max(x["lignes"], len(lignes)), larg))
            out += ["\t".join(c.get(k, "") for k in range(max(c) + 1)) for _, c in sorted(lignes.items())]
            out.append("[fin du tableau]")
            i = j
            continue
        if g == "case":
            j, c = i, {}
            while j < len(B) and B[j][2] in ("case", "annexe") and B[j][3].get("l", x["l"]) == x["l"]:
                if B[j][2] == "case":
                    c[B[j][3]["c"]] = B[j][1].replace("\n", " ").replace("\t", " ")
                else:
                    k = max(c) if c else 1
                    c[k] = c.get(k, "") + " [commentaire : %s]" % B[j][1].replace("\n", " ")
                j += 1
            out.append("L%d\t" % x["l"] + "\t".join(c.get(k, "") for k in range(1, max(c) + 1)))
            i = j
            continue
        if g == "page":
            out.append(("\n" if out else "") + "=== Page %s ===" % lieu.split(":")[1])
            if t:
                out.append(t)
        elif g == "ocr":
            out.append(("\n" if out else "") + t)
        elif g == "tableau":
            out.append("[tableau]\n" + t)
        elif g == "champ":
            out.append("[champ « %s »] %s" % (lieu.split("field:")[1], t))
        elif g == "feuille":
            out.append("=== Feuille « %s » (%s)%s ===" % (lieu[6:], x["dim"], " MASQUÉE" if x["cachee"] else ""))
        elif g == "diapositive":
            out.append("=== Diapositive %s%s ===" % (lieu.split(":")[1], " (masquée)" if x["cachee"] else ""))
        elif g == "titre":
            out.append("Titre : " + t)
        elif g == "point":
            out.append("- " + t)
        elif g == "paragraphe":
            if t.strip():
                out.append(("[%s] " % x["style"] if x.get("style") else "") + t)
        elif g == "annexe":
            c = lieu.split("/")[-1].split(":")[0]
            out.append(("Notes : " if c == "notes" else "[note %s] " % lieu[5:] if c == "note" else fin.get(c, "")) + t)
        else:
            out.append(t)
        i += 1
    return "\n".join(out)


def entete(r):
    return "".join("(À savoir : %s)\n" % a for a in r["avis"])


if __name__ == "__main__":
    if os.name == "posix":
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MEMOIRE, MEMOIRE))
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import mimetypes
    mimetypes.knownfiles = []                                # openpyxl le consulte ; /etc est fermé ici

    def un(chemin, nom):
        try:
            res = lire(chemin, nom)
        except Illisible as e:
            res = {"erreur": str(e)}
        except MemoryError:
            res = {"erreur": "Document trop lourd à analyser : lecture arrêtée."}
        except OSError:
            res = {"erreur": "Fichier inaccessible pour le moment."}
        return json.dumps(res, ensure_ascii=False).encode("utf-8", "replace")
    S = sys.stdout.buffer
    if sys.argv[1] == "--suite":
        sys.stdout = sys.stderr                              # une bibliothèque bavarde ne doit pas casser l'échange
        for ligne in sys.stdin.buffer:
            b = un(*json.loads(ligne))
            S.write(b"%d\n" % len(b) + b)
            S.flush()
    else:
        S.write(un(sys.argv[1], sys.argv[2]))
