import os,sys,asyncio,json
R0=os.path.dirname(os.path.dirname(os.path.abspath(__file__)));sys.path[:0]=[R0,os.path.join(R0,"chat_service")]
import rag_langue as L,rag_reponse as R
def test_attendue():
    for q,v in (("What drove operating margin change as of FY2022 for 3M?","en"),("Quel est le délai de préavis du bail ?","fr"),("3M capex 2022 ?",None),("Réponds en anglais : quel est le prix ?",None),("Translate the notice clause",None),
                ("本合同的期限是多久？",None),("Wie lange ist die Kündigungsfrist?","de"),("",None)):assert L.attendue(q)==v,q
    for c in ("Réponds toujours en anglais","Always answer in French","langue : espagnol"):assert L.attendue("What is the price of the lease?",c) is None
    assert L.attendue("What is the price of the lease?","Sois bref et cite les articles")=="en"
def test_mauvaise():
    fr="Le délai de préavis est de trois mois pour le locataire et de six mois dans les autres cas [1]."
    assert L.mauvaise(fr,"en") and not L.mauvaise(fr,"fr") and not L.mauvaise(fr,None) and not L.mauvaise("$1,577 million [1]","fr")
    assert not L.mauvaise('The clause says «le délai de préavis est de trois mois pour le locataire et dans les autres cas» and it is binding on the tenant [1].',"en")
def test_meme_contenu():
    assert R.meme_contenu("1 749 M$ en 2022 [1][2]","$1,749M in 2022 [2] [1]") and not R.meme_contenu("1 749 [1]","1 748 [1]") and not R.meme_contenu("5 [1]","5 [2]") and not R.meme_contenu("5 [1]","5")
class P(R.Parcours):
    def __init__(s,texte,q="What is the notice period of the lease?",cons="",ecoule=1):
        s.texte,s.question,s.base,s.mesures=texte,q,{"instructions":cons},{};s.endpoint=s.model="x";s._e=ecoule;s.ticket=type("T",(),{"sautee":False})()
    def ecoule(s):return s._e
    async def _au_modele(s,a):return await a()
FR="Le délai de préavis est de 3 mois pour le locataire et de 6 mois dans les autres cas [1]."
def passe(p,rendu,monkeypatch):
    vu=[]
    async def t(*a):vu.append(a);return rendu
    monkeypatch.setattr(R,"traduire",t);asyncio.run(p.bonne_langue());return p,len(vu)
def test_filet(monkeypatch):
    EN="The notice period is 3 months for the tenant and 6 months in the other cases [1]."
    p,n=passe(P(FR),EN,monkeypatch);assert p.texte==EN and n==1 and not p.ticket.sautee
    for r in (None,EN.replace("6","5"),EN.replace("[1]",""),FR):
        p,n=passe(P(FR),r,monkeypatch);assert p.texte==FR and p.ticket.sautee,r        # jamais pire, jamais gardée
    for x in (P(EN),P(FR,"Quel est le délai de préavis du bail ?"),P(FR,cons="Réponds en français")):
        p,n=passe(x,EN,monkeypatch);assert n==0 and not p.ticket.sautee
    p,n=passe(P(FR,ecoule=80),EN,monkeypatch);assert n==0 and p.texte==FR and p.ticket.sautee
