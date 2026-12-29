"""Extraction de texte pour la base documentaire (RAG) : PDF, Word, tableurs, PowerPoint.

Fichiers du cloud du membre seulement ; aucune macro ni script exécuté (lecture du contenu).
Bornes : 50 Mo par fichier, 300 pages / feuilles / diapositives, 200 000 caractères en sortie.
"""
from pathlib import Path

MAX_BYTES = 50 * 1024 * 1024
MAX_OUT = 200_000
EXT = {".pdf", ".doc", ".docx", ".xlsx", ".xlsm", ".pptx", ".csv"}


class Unreadable(Exception):
    pass


def scans(path, name):
    """Pages d'un PDF qui demandent une reconnaissance de texte."""
    return _lu(path, name)["sans_texte"]


def _lu(path, name):
    """Texte d'un document par le lecteur commun (doc_lecture), dans un processus isolé et borné."""
    import os, sys
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)
    import doc_lecture
    try:
        return (doc_lecture.OUVRIER.lire if os.name == "nt" else doc_lecture.lire_isole)(str(path), name)
    except doc_lecture.Illisible as e:
        raise Unreadable(str(e)) from None


def texte(path, name):
    return mettre_en_texte(_lu(path, name))


def mettre_en_texte(r):
    """Document lu -> texte de la base."""
    import doc_lecture
    if r["format"] == "pdf":              # chaque page annoncée, pour citer la page ; rien du tout pour un scan sans texte
        out, page = [], None
        for lieu, t, genre, _ in r["blocs"]:
            if genre in ("page", "champ") and t.strip() and not doc_lecture._illisible(t):
                n = lieu.split("/")[0].partition(":")[2]
                if n != page:
                    page = n
                    out.append("=== Page %s ===" % n)
                out.append(t)
        return "\n".join(out)
    t = doc_lecture.rendre(r)
    return doc_lecture.entete(r) + t if t.strip() else ""         # ce qui n'est pas lu est dit aussi dans la base


def decode(raw):
    """Texte .txt/.md, quel que soit son encodage courant (UTF-8, UTF-16, Windows)."""
    import os, sys
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)
    import doc_lecture
    try:
        return doc_lecture.decoder(raw)[0]
    except doc_lecture.Illisible as e:
        raise Unreadable(str(e)) from None


def extract(path, name):
    ext = Path(name).suffix.lower()
    if ext not in EXT:
        raise Unreadable("format non pris en charge")
    if Path(path).stat().st_size > MAX_BYTES:
        raise Unreadable("fichier de plus de 50 Mo")
    if ext == ".doc":
        import tempfile
        import lo_convert
        try:
            with tempfile.TemporaryDirectory(prefix="rag-word-") as tmp:
                dest = str(Path(tmp) / "lecture.docx")
                lo_convert.read_word_copy(str(path), dest)
                return extract(dest, "lecture.docx")
        except Unreadable:
            raise
        except Exception:
            raise Unreadable("conversion Word impossible") from None
    text = texte(path, name)
    return text[:MAX_OUT]
