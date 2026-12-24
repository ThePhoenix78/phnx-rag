"""Moteur PDF commun du site et du chat (sans MuPDF).

Toutes les opérations PDF du site passent par ce module : pypdfium2 (Apache/BSD), pypdf (BSD),
pikepdf (MPL-2.0), reportlab (BSD), pdfplumber (MIT). PyMuPDF n'est plus utilisé.

Fonctions : check(), render(), merge(), compress(), has_signature(), strip_metadata(), overlay().
Erreur métier : PdfRefused(message lisible).
"""
import io
import os

ENGINE = "libre"


class PdfRefused(Exception):
    pass


def _is_pdf(path):
    with open(path, "rb") as f:
        return b"%PDF-" in f.read(1024)


# ---------------------------------------------------------------- infos / contrôle
def check(path, max_pages=2000, what="ce PDF"):
    """Vérifie que le fichier est un PDF lisible, non chiffré, de 1 à max_pages pages. Renvoie le nombre de pages."""
    if not _is_pdf(path):
        raise PdfRefused("Ce fichier n’est pas un PDF.")
    else:
        import pypdfium2 as pdfium
        try:
            doc = pdfium.PdfDocument(path)
        except pdfium.PdfiumError as e:
            if "password" in str(e).lower():
                raise PdfRefused("PDF chiffré ou protégé par mot de passe : retirez la protection.")
            raise PdfRefused("PDF endommagé ou illisible.")
        try:
            n = len(doc)
        finally:
            doc.close()
        if _encrypted(path):
            raise PdfRefused("PDF chiffré ou protégé par mot de passe : retirez la protection.")
    if n < 1:
        raise PdfRefused("Ce PDF ne contient aucune page.")
    if n > max_pages:
        raise PdfRefused("Ce PDF dépasse %d pages." % max_pages)
    return n


def _encrypted(path):
    import pikepdf
    try:
        with pikepdf.open(path) as p:
            return p.is_encrypted
    except pikepdf.PasswordError:
        return True
    except Exception:
        return False


def page_count(path):
    return check(path, max_pages=10 ** 6)


# ---------------------------------------------------------------- rendu
def render(path, index=0, max_w=900, max_h=1400, max_zoom=4.0):
    """Image PIL (RGB) de la page index, réduite pour tenir dans max_w x max_h. Renvoie (image, n_pages, largeur_pt, hauteur_pt)."""
    import pypdfium2 as pdfium
    try:
        doc = pdfium.PdfDocument(path)
    except pdfium.PdfiumError:
        raise PdfRefused("PDF protégé ou illisible.")
    try:
        n = len(doc)
        page = doc[max(0, min(index, n - 1))]
        w, h = page.get_size()
        z = max(0.05, min(max_w / max(w, 1), max_h / max(h, 1), max_zoom))
        img = page.render(scale=z).to_pil().convert("RGB")
        page.close()
        return img, n, w, h
    finally:
        doc.close()


# ---------------------------------------------------------------- fusion
def merge(paths, out, on_progress=None, max_pages=2000):
    total = 0
    import pikepdf
    result = pikepdf.Pdf.new()
    opened = []
    try:
        for i, p in enumerate(paths):
            total += check(p, max_pages)
            if total > max_pages:
                raise PdfRefused("La fusion dépasse %d pages au total." % max_pages)
            try:
                src = pikepdf.open(p)
                opened.append(src)
                result.pages.extend(src.pages)
            except PdfRefused:
                raise
            except Exception:
                raise PdfRefused("Un des PDF n’a pas pu être fusionné (contenu endommagé).")
            if on_progress:
                on_progress(i + 1)
        result.save(out, compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
    finally:
        for s in opened:
            s.close()
    return total


# ---------------------------------------------------------------- signature / compression / métadonnées
def has_signature(path):
    import pikepdf
    with pikepdf.open(path) as p:
        acro = p.Root.get("/AcroForm")
        if acro is not None and int(acro.get("/SigFlags", 0)) > 0:
            return True
        for f in (acro.get("/Fields", []) if acro is not None else []):
            if f.get("/FT") == "/Sig":
                return True
    return False


def compress(src, out, max_pages=2000, jpeg_quality=80, max_px=2200):
    """Réécrit le PDF : flux recompressés, objets regroupés, grandes images JPEG/couleur réduites. Refuse un PDF signé."""
    n = check(src, max_pages)
    if has_signature(src):
        raise PdfRefused("La compression pourrait invalider une signature de ce PDF.")
    import pikepdf
    from pikepdf import PdfImage
    from PIL import Image
    with pikepdf.open(src) as pdf:
        seen = set()
        for page in pdf.pages:
            try:
                page.contents_coalesce()      # plusieurs flux de contenu -> un seul (mieux compressé)
            except Exception:
                pass
            for _name, raw in page.images.items():
                key = raw.objgen
                if key in seen:
                    continue
                seen.add(key)
                try:
                    if raw.get("/SMask") is not None or raw.get("/Mask") is not None:
                        continue      # transparence : on n'y touche pas
                    img = PdfImage(raw)
                    if img.bits_per_component != 8 or img.colorspace not in ("/DeviceRGB", "/DeviceGray"):
                        continue
                    pil = img.as_pil_image()
                    w, h = pil.size
                    big = max(w, h) > max_px
                    if not big and raw.get("/Filter") == "/DCTDecode":
                        continue
                    if big:
                        f = max_px / max(w, h)
                        pil = pil.resize((max(1, int(w * f)), max(1, int(h * f))), Image.LANCZOS)
                    pil = pil.convert("L" if img.colorspace == "/DeviceGray" else "RGB")
                    buf = io.BytesIO()
                    pil.save(buf, "JPEG", quality=jpeg_quality, optimize=True)
                    data = buf.getvalue()
                    if len(data) >= len(raw.read_raw_bytes()) and not big:
                        continue
                    raw.write(data, filter=pikepdf.Name.DCTDecode)
                    raw.Width, raw.Height = pil.size
                    raw.ColorSpace = pikepdf.Name("/DeviceGray" if pil.mode == "L" else "/DeviceRGB")
                    raw.BitsPerComponent = 8
                    for k in ("/DecodeParms", "/Decode"):
                        if k in raw:
                            del raw[k]
                except Exception:
                    continue
        pdf.remove_unreferenced_resources()
        pdf.save(out, compress_streams=True, recompress_flate=True,
                 object_stream_mode=pikepdf.ObjectStreamMode.generate)
    return n


def strip_metadata(raw_bytes):
    """PDF sans Info ni XMP. Lève une exception si illisible."""
    import pikepdf
    with pikepdf.open(io.BytesIO(raw_bytes)) as pdf:
        if "/Info" in pdf.trailer:
            del pdf.trailer["/Info"]
        if "/Metadata" in pdf.Root:
            del pdf.Root["/Metadata"]
        out = io.BytesIO()
        pdf.save(out, compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
        return out.getvalue()


# ---------------------------------------------------------------- dessin par-dessus des pages (moteur libre)
class Canvas:
    """Dessin en coordonnées « haut-gauche » (comme l'ancien code) sur une page de taille w x h points."""

    def __init__(self, w, h):
        from reportlab.pdfgen import canvas
        self.w, self.h = w, h
        self.buf = io.BytesIO()
        self.c = canvas.Canvas(self.buf, pagesize=(w, h))

    def text(self, x, y, s, size=9, bold=False, color=(0, 0, 0)):
        self.c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        self.c.setFillColorRGB(*color)
        self.c.drawString(x, self.h - y, str(s))

    def textbox(self, x0, y0, x1, y1, s, size=9, bold=False, color=(0, 0, 0), align=0):
        """Texte replié dans le cadre (coupé s'il déborde, comme insert_textbox)."""
        from reportlab.lib.utils import simpleSplit
        font = "Helvetica-Bold" if bold else "Helvetica"
        self.c.setFont(font, size)
        self.c.setFillColorRGB(*color)
        lines = []
        for para in str(s).split("\n"):
            lines += simpleSplit(para, font, size, max(1, x1 - x0)) or [""]
        lead = size * 1.2
        y = y0 + size
        for ln in lines:
            if y > y1 + 0.5:
                break
            if align == 1:
                self.c.drawCentredString((x0 + x1) / 2, self.h - y, ln)
            else:
                self.c.drawString(x0, self.h - y, ln)
            y += lead

    def rect(self, x0, y0, x1, y1, color=(0, 0, 0), width=0.5):
        self.c.setStrokeColorRGB(*color)
        self.c.setLineWidth(width)
        self.c.rect(x0, self.h - y1, x1 - x0, y1 - y0, stroke=1, fill=0)

    def image(self, x0, y0, x1, y1, png_bytes):
        from reportlab.lib.utils import ImageReader
        ir = ImageReader(io.BytesIO(png_bytes))
        iw, ih = ir.getSize()
        f = min((x1 - x0) / max(iw, 1), (y1 - y0) / max(ih, 1))
        w, h = iw * f, ih * f
        x = x0 + ((x1 - x0) - w) / 2
        y = y0 + ((y1 - y0) - h) / 2
        self.c.drawImage(ir, x, self.h - y - h, w, h, mask="auto")

    def finish(self):
        self.c.showPage()
        self.c.save()
        return self.buf.getvalue()


def page_sizes(path):
    """Taille affichée (largeur, hauteur) de chaque page, rotation comprise."""
    from pypdf import PdfReader
    out = []
    for p in PdfReader(path).pages:
        w, h = float(p.cropbox.width), float(p.cropbox.height)
        if (p.rotation or 0) % 180:
            w, h = h, w
        out.append((w, h))
    return out


def overlay(src, dst, drawings, extra_pages=(), metadata=None):
    """drawings : {index_page: octets PDF d'une page à poser par-dessus}. extra_pages : octets PDF d'une page ajoutée à la fin."""
    from pypdf import PdfReader, PdfWriter
    reader = PdfReader(src)
    writer = PdfWriter(clone_from=reader)
    for i, data in drawings.items():
        page = writer.pages[i]
        if (page.rotation or 0) % 360:
            page.transfer_rotation_to_content()
        cb = page.cropbox
        stamp = PdfReader(io.BytesIO(data)).pages[0]
        from pypdf import Transformation
        page.merge_transformed_page(stamp, Transformation().translate(float(cb.left), float(cb.bottom)))
    for data in extra_pages:
        writer.add_page(PdfReader(io.BytesIO(data)).pages[0])
    if metadata:
        writer.add_metadata(metadata)
    writer.compress_identical_objects()
    with open(dst, "wb") as f:
        writer.write(f)


# ---- Lecture (texte, images, rotation, rendu partiel) : utilisée par le RAG, la traduction et l'assistant IA ----

def open_doc(src):
    """Ouvre un PDF (chemin ou octets) avec pdfium. Lève PdfRefused si chiffré ou illisible."""
    import pypdfium2 as pdfium
    try:
        return pdfium.PdfDocument(src)
    except Exception as e:  # noqa: BLE001
        if "password" in str(e).lower():
            raise PdfRefused("PDF protégé par mot de passe.")
        raise PdfRefused("PDF illisible.")


def page_text(doc, i):
    """Texte d'une page (ordre de lecture de pdfium)."""
    page = doc[i]
    try:
        tp = page.get_textpage()
        try:
            return (tp.get_text_range() or "").replace("\r\n", "\n").replace("\r", "\n")
        finally:
            tp.close()
    finally:
        page.close()


def texts(src, max_pages=None):
    """Liste des textes de pages."""
    doc = open_doc(src)
    try:
        n = len(doc) if max_pages is None else min(len(doc), max_pages)
        return [page_text(doc, i) for i in range(n)]
    finally:
        doc.close()


def page_has_images(doc, i):
    import pypdfium2.raw as raw
    page = doc[i]
    try:
        return any(o.type == raw.FPDF_PAGEOBJ_IMAGE for o in page.get_objects(max_depth=2))
    finally:
        page.close()


def page_rotation(doc, i):
    page = doc[i]
    try:
        return int(page.get_rotation() or 0)
    finally:
        page.close()


def page_size(doc, i):
    """(largeur, hauteur) en points, rotation appliquée."""
    page = doc[i]
    try:
        w, h = page.get_size()
        if int(page.get_rotation() or 0) % 180:
            w, h = h, w
        return float(w), float(h)
    finally:
        page.close()


def render_page(doc, i, scale=None, long_side=None, region=None):
    """Image PIL RGB d'une page. region = (x0, y0, x1, y1) en fractions de la page (0-1)."""
    page = doc[i]
    try:
        w, h = page.get_size()
        if int(page.get_rotation() or 0) % 180:
            w, h = h, w
        crop = (0, 0, 0, 0)
        if region:
            x0, y0, x1, y1 = (max(0.0, min(1.0, float(v))) for v in region)
            if x1 > x0 and y1 > y0:
                crop = (x0 * w, (1 - y1) * h, (1 - x1) * w, y0 * h)   # gauche, bas, droite, haut (points)
        if scale is None:
            scale = (long_side or 1600) / max(w - crop[0] - crop[2], h - crop[1] - crop[3], 1)
        return page.render(scale=scale, crop=crop).to_pil().convert("RGB")
    finally:
        page.close()


def png_bytes(img):
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()


def extract_pages(src, dst, pages):
    """Nouveau PDF avec les pages choisies (index 0-based, dans l'ordre donné)."""
    import pikepdf
    with pikepdf.open(src) as pdf, pikepdf.Pdf.new() as out:
        for i in pages:
            out.pages.append(pdf.pages[i])
        out.save(dst)


def is_encrypted(path):
    try:
        return bool(_encrypted(path))
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- aides pour les tests (PDF d'essai)
def simple_pdf(pages, size=(595, 842), metadata=None, password=None):
    """PDF d'essai : pages = liste de listes de (x, y, texte[, taille]) en coordonnées haut-gauche (y = ligne de base).
    Une page vide = []. Taille par page : élément {"size": (w, h)} ; image : {"image": chemin|octets, "rect": (x0, y0, x1, y1)} (page entière par défaut). metadata : dict title/author/subject/creator.
    password : chiffrement AES-256 (pikepdf). Renvoie les octets."""
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=size)
    for items in pages or [[]]:
        w, h = size
        for it in items:
            if isinstance(it, dict) and it.get("size"):
                w, h = it["size"]
        c.setPageSize((w, h))
        for it in items:
            if isinstance(it, dict):
                if it.get("image") is not None:
                    from reportlab.lib.utils import ImageReader
                    img = it["image"]
                    img = ImageReader(io.BytesIO(img) if isinstance(img, (bytes, bytearray)) else img)
                    x0, y0, x1, y1 = it.get("rect") or (0, 0, w, h)
                    c.drawImage(img, x0, h - y1, x1 - x0, y1 - y0)
                continue
            x, y, s = it[0], it[1], it[2]
            fs = it[3] if len(it) > 3 else 11
            c.setFont("Helvetica", fs)
            c.drawString(x, h - y, str(s))
        c.showPage()
    if metadata:
        for k, fn in (("title", c.setTitle), ("author", c.setAuthor), ("subject", c.setSubject), ("creator", c.setCreator)):
            if metadata.get(k):
                fn(metadata[k])
    c.save()
    data = buf.getvalue()
    if password:
        import pikepdf
        with pikepdf.open(io.BytesIO(data)) as pdf:
            out = io.BytesIO()
            pdf.save(out, encryption=pikepdf.Encryption(owner=password, user=password, R=6))
            data = out.getvalue()
    return data


def page_images(src, i):
    """Rectangles (x0, y0, x1, y1, origine haut-gauche) des images de la page i."""
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw
    doc = open_doc(src)
    try:
        page = doc[i]
        h = page.get_height()
        out = [(l, h - t, r, h - b) for l, b, r, t in
               (o.get_bounds() for o in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE]))]
        page.close()
        return out
    finally:
        doc.close()

def metadata(src):
    """Métadonnées du document (clés en minuscules sans « / »)."""
    from pypdf import PdfReader
    f = io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else src
    m = PdfReader(f).metadata or {}
    return {str(k).lstrip("/").lower(): str(v) for k, v in m.items()}
