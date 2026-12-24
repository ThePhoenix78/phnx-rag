"""Lecture des pages scannées, dans cette version autonome : Unlimited-OCR servi par llama-server.

Même lecture et même contrôle de qualité (ocr_qualite.py) que le service OCR de Phnx, sans service à installer :
moteur lancé à la première page à lire, sur 127.0.0.1, port et clé tirés au hasard, arrêté à la fin ou après 5 minutes.
Carte graphique si une a assez de mémoire libre, processeur sinon (plus lent : de quelques secondes à plusieurs minutes par page).
Modèle ou llama-server absent : `disponible()` le dit, rien ne plante, les pages scannées sont signalées comme non lues.
"""
import base64
import io
import os
import re
import secrets
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import httpx

import ocr_qualite

DPI = 150                       # le modèle ramène l'image à 1024 points
MEMOIRE_CARTE = 5600            # Mio libres demandés
JETONS = 6000
REPOS = 300
PAGES = 500
BLOC = re.compile(r"^\s*(?:<\|det\|>\s*)?([a-z_]+)\s*\[([\d.,\s]+)\]\s?(?:<\|/det\|>)?(.*)$")
reglage = {"modele": "", "projecteur": "", "llama": "", "carte": "auto", "dire": lambda t: None}


def manque():
    """Ce qui empêche de lire les scans, en clair. Liste vide = prêt."""
    return [n for n, k in (("modèle OCR", "modele"), ("projecteur mmproj de l'OCR", "projecteur"), ("llama-server", "llama"))
            if not (reglage[k] and os.path.isfile(reglage[k]))]


def disponible():
    return not manque()


def carte():
    """Identifiant de la carte à utiliser, "defaut" (carte non NVIDIA demandée) ou None pour le processeur."""
    c = reglage["carte"]
    if c == "processeur":
        return None
    if c != "auto":
        return c
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=uuid,memory.free", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        l = [(int(m), u) for u, m in (x.split(", ") for x in r.stdout.strip().splitlines())]
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    m, u = max(l, default=(0, None))
    return u if m >= MEMOIRE_CARTE else None


class Moteur:
    def __init__(self):
        self.verrou, self.p, self.job, self.url, self.cle, self.dernier = threading.RLock(), None, None, None, None, 0.0
        self.journal, self.veille = None, False

    def arreter(self):
        with self.verrou:
            p, job, self.p, self.job, self.url = self.p, self.job, None, None, None
            if p and p.poll() is None:
                p.kill(); p.wait(20)
            if job:
                job.close()
            if self.journal:
                self.journal.close(); self.journal = None

    def _demarrer(self, c):
        from media_conversion import ResourceJob
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
        self.cle = secrets.token_urlsafe(24); env = dict(os.environ, LLAMA_API_KEY=self.cle)
        if c != "defaut":
            env["CUDA_VISIBLE_DEVICES"] = c or "-1"
        cmd = [reglage["llama"], "-m", reglage["modele"], "--mmproj", reglage["projecteur"], "-c", "8192", "-np", "1", "--no-cache-prompt", "--temp", "0",
               "-ngl", "99" if c else "0", "--host", "127.0.0.1", "--port", str(port)] + ([] if c else ["--no-mmproj-offload"])
        self.journal = tempfile.TemporaryFile()
        self.p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=self.journal, stderr=self.journal, env=env, cwd=os.path.dirname(os.path.abspath(reglage["llama"])),
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
        self.job = ResourceJob(); self.job.memory_bytes = 16 * 1024 ** 3; self.job.attach(self.p)       # arrêté avec ce programme, même tué
        fin = time.monotonic() + 300
        while time.monotonic() < fin and self.p.poll() is None:
            try:
                if httpx.get("http://127.0.0.1:%d/health" % port, timeout=3, trust_env=False).status_code == 200:
                    self.url = "http://127.0.0.1:%d" % port
                    return True
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        self.arreter()
        return False

    def pret(self):
        if self.url and self.p and self.p.poll() is None:
            return
        self.arreter(); c = carte()
        reglage["dire"]("OCR : chargement du modèle (%s)" % ("carte graphique" if c else "processeur"))
        if not self._demarrer(c) and not (c and reglage["carte"] == "auto" and self._demarrer(None)):
            raise ValueError("Le moteur OCR n'a pas démarré. Vérifiez le modèle et la version de llama-server.")
        self.dernier = time.monotonic()
        if not self.veille:
            self.veille = True
            threading.Thread(target=self._veiller, daemon=True, name="ocr-repos").start()

    def _veiller(self):
        while True:
            time.sleep(30)
            with self.verrou:
                if self.p and time.monotonic() - self.dernier > REPOS:
                    self.arreter()

    def lire(self, im):
        """Image -> (blocs, confiance, réponse coupée)."""
        b = io.BytesIO(); im.save(b, "PNG")
        with self.verrou:
            self.pret()
            r = httpx.post(self.url + "/v1/chat/completions", timeout=1800, trust_env=False, headers={"Authorization": "Bearer " + self.cle}, json={
                "messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()}},
                                                          {"type": "text", "text": "document parsing."}]}],
                "temperature": 0, "max_tokens": JETONS, "cache_prompt": False, "logprobs": True, "top_logprobs": 1})      # 0 = aucune confiance rendue
            self.dernier = time.monotonic()
        r.raise_for_status(); c = r.json()["choices"][0]
        return blocs(c["message"]["content"] or ""), ocr_qualite.confiance(c), c.get("finish_reason") == "length"


MOTEUR = Moteur()


def blocs(brut):
    """Réponse du modèle -> [(genre, cadre, texte)], sans les répétitions où il lui arrive de boucler."""
    l = []
    for ligne in brut.splitlines():
        m = BLOC.match(ligne.rstrip())
        if m:
            l.append([m[1], None, [m[3].strip()]])
        elif ligne.strip():
            if not l:
                l.append(["text", None, []])
            l[-1][2].append(ligne.rstrip())
    out, vus, suite, avant = [], set(), 0, None
    for genre, cadre, lignes in l:
        t = "\n".join(lignes).strip(); k = " ".join(t.lower().split())
        if genre == "image" or not t:
            continue
        suite = suite + 1 if k == avant else 0; avant = k
        if suite >= 2:
            break
        if k in vus and len(k) > 3:
            continue
        vus.add(k); out.append((genre, cadre, t))
    return out


def ocr(chemin, nom, pages=None):
    """Remplace rag_ocr._ocr : rend le texte de la copie « (OCR).txt », page par page, avec confiance et pages non lues."""
    import pypdfium2
    import rag_ocr
    if not disponible():
        raise ValueError("OCR non installé : " + ", ".join(manque()) + ".")
    if os.path.islink(chemin) or not 0 < os.path.getsize(chemin) <= rag_ocr.MAX_BYTES:
        raise ValueError("PDF de plus de 50 Mo : non lu.")
    lues, rates = [], 0
    doc = pypdfium2.PdfDocument(chemin)
    try:
        voulues = [n for n in (pages or range(1, len(doc) + 1)) if 1 <= n <= len(doc)][:PAGES]
        for i, n in enumerate(voulues, 1):
            reglage["dire"]("OCR : %s, page %d (%d sur %d)" % (nom, n, i, len(voulues)))
            page = doc[n - 1]
            try:
                w, h = page.get_size(); im = page.render(scale=min(DPI / 72, 6000 / max(w, h, 1))).to_pil().convert("RGB")
                lues.append(dict(ocr_qualite.lire_page(im, MOTEUR.lire), page=n)); rates = 0
            except (httpx.HTTPError, KeyError, IndexError, pypdfium2.PdfiumError):
                lues.append({"page": n, "etat": "erreur"}); rates += 1
                if rates >= 3:
                    raise ValueError("Le moteur OCR échoue sur trois pages de suite.")
            finally:
                page.close()
    finally:
        doc.close()
    return rag_ocr.compose(lues, voulues)
