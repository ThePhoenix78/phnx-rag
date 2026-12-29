"""Tout ce que le moteur documentaire partage pendant qu'il tourne, au même endroit : modèles chargés, travaux de fond, file d'attente, mémoires.

Les autres modules n'ont plus de variable globale changeante : ils demandent `etat()`. Un essai peut en remplacer une partie, ou tout
recommencer avec `nouveau()`.
"""
import threading

_VERROU = threading.RLock()
_courant = None


class Etat:
    def __init__(self):
        import rag_archive
        import rag_base                      # importés ici : ces modules se servent eux-mêmes de `etat()`
        import rag_file
        import rag_graph
        import rag_vector
        self.vecteurs = rag_vector.Moteur()            # modèle qui calcule les vecteurs
        self.tri = rag_vector.Trieur()                 # modèle du second tri
        self.fabrique = rag_vector.Fabrique()          # calcul des vecteurs en arrière-plan
        self.batisseur = rag_graph.Batisseur()         # extraction des liens en arrière-plan (option)
        self.vues = rag_graph.Vues()                   # graphes prêts à parcourir
        self.file = rag_file.File()                    # qui passe, et dans quel ordre
        self.reponses = rag_file.Cache()               # réponses déjà données
        self.textes = rag_base.Textes()                # documents lus et découpés
        self.archives = rag_archive.Archives()         # archives lues sur place
        self.verrou_journal = threading.Lock()


def etat():
    """L'état du moteur, créé une seule fois."""
    global _courant
    if _courant is None:
        with _VERROU:
            if _courant is None:
                _courant = Etat()
    return _courant


def nouveau():
    """Remplace tout l'état. Pour les essais : les travaux de fond déjà lancés gardent l'ancien."""
    global _courant
    with _VERROU:
        _courant = Etat()
    return _courant
