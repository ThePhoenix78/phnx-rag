"""Base documentaire privée. Recherche par le sens et par mots, locale ; réponses en lecture seule.

Ce module est la porte d'entrée : le reste du programme n'importe que lui. Le travail est réparti ainsi :
- rag_base     documents du membre : lecture, découpage, enregistrement
- rag_mots     recherche par mots
- rag_vector   recherche par le sens et second tri
- rag_graph    liens entre les noms (option)
- rag_plan     découpage, stratégie, contrôle des réponses
- rag_reponse  de la question à la réponse
- rag_file     file d'attente et réponses gardées
- rag_cles     clés d'API
- rag_routes   adresses web
- rag_etat     tout ce qui est partagé pendant que le programme tourne
"""
from rag_base import Library, cloud_document
from rag_cles import KeyStore
from rag_etat import etat
from rag_plan import decouper as cut
from rag_reponse import respond, search
from rag_routes import public_router, router
from security import RateLimiter

etat()          # créé dès le démarrage

__all__ = ["KeyStore", "Library", "RateLimiter", "cloud_document", "cut", "etat", "public_router", "respond", "router", "search"]
