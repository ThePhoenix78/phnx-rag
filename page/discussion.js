'use strict';
const $ = id => document.getElementById(id), zone = $('fil');
// Page en français si le navigateur est en français, en anglais sinon. Les réponses, elles, suivent la langue de chaque question.
const EN = {
  "Ce jeton contient un caractère impossible : copiez-le de nouveau.": "This token contains an invalid character: copy it again.",
  "Nouvelle conversation.": "New conversation.",
  "D’après vos documents": "From your documents",
  "Vos documents ne suffisent pas": "Your documents are not enough",
  "Discussion, sans recherche dans vos documents": "Conversation, your documents were not searched",
  "Question cherchée : ": "Question searched: ",
  "À vérifier, absent des passages : ": "To check, not found in the passages: ",
  " sources": " sources",
  " source": " source",
  "Je réfléchis…": "Thinking…",
  " questions passent avant la vôtre…": " questions are ahead of yours…",
  "Une question passe avant la vôtre…": "One question is ahead of yours…",
  "Je cherche dans vos documents…": "Searching your documents…",
  "J’écris…": "Writing…",
  "Jeton refusé.": "Token refused.",
  "Réponse impossible.": "No answer possible.",
  "Serveur injoignable.": "Server unreachable.",
  "Vos documents": "Your documents",
  "Mode ": "Mode ",
  "Discussion + documents (automatique)": "Conversation + documents (automatic)",
  "Documents seulement (RAG)": "Documents only (RAG)",
  "Discussion seulement": "Conversation only",
  "Nouvelle": "New",
  " conversation": " conversation",
  "Changer de ": "Change ",
  "jeton": "token",
  "Envoyer": "Send",
  "Jeton d'accès": "Access token",
  "Continuer": "Continue",
  "Discutez librement, ou posez une question sur vos documents. L'assistant cherche dedans quand il le faut et montre ses sources.": "Chat freely, or ask a question about your documents. The assistant searches them when needed and shows its sources.",
  "Il est affiché au lancement du serveur, ou donné avec votre compte.": "It is shown when the server starts, or given with your account.",
  "Votre message (Entrée pour envoyer)": "Your message (Enter to send)",
  "Votre message": "Your message",
  "Nouvelle conversation": "New conversation",
  "Changer de jeton": "Change token",
  "Mode": "Mode",
  "Discussion avec vos documents": "Conversation with your documents"
};
const anglais = !(navigator.language || 'fr').toLowerCase().startsWith('fr');
const T = t => anglais && EN[t] || t;
if (anglais) {
  document.documentElement.lang = 'en';
  document.title = T(document.title);
  const noeuds = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (noeuds.nextNode()) if (EN[noeuds.currentNode.data]) noeuds.currentNode.data = T(noeuds.currentNode.data);
  document.querySelectorAll('[aria-label],[placeholder]').forEach(e => ['aria-label', 'placeholder'].forEach(a => { if (e.hasAttribute(a)) e.setAttribute(a, T(e.getAttribute(a))); }));
}
let jeton = sessionStorage.getItem('rag-jeton') || '', fil = [], tour = 0, enCours = false, libre = false;     // la conversation reste dans cette page

function el(nom, classe, texte) {
  const n = document.createElement(nom);
  if (classe) n.className = classe;
  if (texte !== undefined) n.textContent = texte;
  return n;
}
function gras(noeud, texte) {                                   // **gras** seulement ; le reste est affiché tel quel, jamais interprété
  texte.split(/\*\*([^*\n]+)\*\*/).forEach((t, i) => noeud.append(i % 2 ? el('strong', '', t) : t));
}
function bas() { zone.scrollTop = zone.scrollHeight; }
function occuper(oui) { enCours = oui; $('ok').disabled = oui; }
function demander(faux) {
  $('faux').textContent = faux || '';
  $('jeton').value = '';
  if (!$('acces').open) $('acces').showModal();
}
$('acces').addEventListener('close', () => {
  const v = $('jeton').value.trim();
  if (!v) return;
  if (!/^[\x21-\x7e]+$/.test(v)) { demander(T('Ce jeton contient un caractère impossible : copiez-le de nouveau.')); return; }
  if (v !== jeton) recommencer();                               // un autre compte ne voit ni ne renvoie la conversation du précédent
  jeton = v; sessionStorage.setItem('rag-jeton', v); $('texte').focus();
});

function recommencer() {
  tour++; fil = []; occuper(false);
  zone.textContent = '';
  zone.append(el('p', 'vide', T('Nouvelle conversation.')));
}

function montrer(carte, r, message) {
  carte.textContent = '';
  const doc = r.origin === 'documents';
  carte.append(el('p', 'origine', doc ? (r.enough ? T('D’après vos documents') : T('Vos documents ne suffisent pas')) : T('Discussion, sans recherche dans vos documents')));
  if (doc && r.question && r.question !== message) carte.append(el('p', 'origine', T('Question cherchée : ') + r.question));
  const corps = el('div', 'corps');
  gras(corps, r.answer);
  carte.append(corps);
  const douteux = r.check ? r.check.nombres.concat(r.check.inconnues.map(n => '[' + n + ']')) : [];
  if (douteux.length) carte.append(el('p', 'origine erreur', T('À vérifier, absent des passages : ') + douteux.join(', ')));
  if (r.complement) {
    const a = el('div', 'avis corps');
    a.append(el('strong', '', r.notice));
    gras(a, r.complement);
    carte.append(a);
  }
  if (r.sources.length) {
    const d = el('details');
    d.append(el('summary', '', r.sources.length + (r.sources.length > 1 ? T(' sources') : T(' source'))));
    r.sources.forEach((s, i) => d.append(el('strong', '', '[' + (i + 1) + '] ' + [s.title, s.lieu, s.section].filter(Boolean).join(', ')), el('p', '', s.text)));
    carte.append(d);
  }
}

async function envoyer(message) {
  const mien = ++tour, suivi = 'd-' + crypto.randomUUID(), moi = el('div', 'moi', message), carte = el('div', 'lui', T('Je réfléchis…'));
  zone.querySelector('.vide')?.remove();
  zone.append(moi, carte);
  bas();
  occuper(true);
  const entetes = Object.assign({'Content-Type': 'application/json'}, libre ? {} : {Authorization: 'Bearer ' + jeton});
  const place = setInterval(async () => {
    try {
      const p = await (await fetch('/knowledge/queue?suivi=' + suivi, {headers: entetes})).json();
      if (carte.dataset.fini) return;
      if (p.etat === 'attente') carte.textContent = p.avant > 1 ? p.avant + T(' questions passent avant la vôtre…') : T('Une question passe avant la vôtre…');
      else if (p.etat === 'recherche') carte.textContent = T('Je cherche dans vos documents…');
      else if (p.etat === 'redaction') carte.textContent = T('J’écris…');
    } catch { /* simple indication */ }
  }, 1500);
  try {
    const rep = await fetch('/discussion', {method: 'POST', headers: entetes, body: JSON.stringify({message, fil, mode: $('mode').value, suivi})});
    const r = await rep.json().catch(() => ({}));
    if (mien !== tour) return;                                  // nouvelle conversation entre-temps
    if (rep.status === 401) {
      moi.remove(); carte.remove(); $('texte').value = message;
      demander(T('Jeton refusé.'));
    } else if (!rep.ok) {
      carte.textContent = '';
      carte.append(el('p', 'erreur', typeof r.detail === 'string' ? r.detail : T('Réponse impossible.')));
      if (!$('texte').value) $('texte').value = message;
    } else { fil = r.fil; montrer(carte, r, message); }
  } catch {
    if (mien === tour) { carte.textContent = ''; carte.append(el('p', 'erreur', T('Serveur injoignable.'))); if (!$('texte').value) $('texte').value = message; }
  } finally {
    carte.dataset.fini = '1';
    clearInterval(place);
    if (mien === tour) { occuper(false); bas(); $('texte').focus(); }
  }
}

$('envoi').addEventListener('submit', e => {
  e.preventDefault();
  const m = $('texte').value.trim();
  if (!m || enCours) return;
  if (!libre && !jeton) { demander(); return; }
  $('texte').value = '';
  envoyer(m);
});
$('texte').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); $('envoi').requestSubmit(); } });
$('neuf').addEventListener('click', () => { recommencer(); $('texte').focus(); });
$('compte').addEventListener('click', () => demander());
// Serveur lancé sans sessions (cas courant) : aucun jeton à donner.
fetch('/acces').then(r => r.json()).then(r => { libre = r.sessions === false; }).catch(() => {}).then(() => {
  $('compte').hidden = libre;
  if (!libre && !jeton) demander();
});
