import { driveContext } from './site-drive-context.js?v=1';
const el = id => document.getElementById('kb-' + id);
let responseEpoch = 0;
async function request(...args) {
  const epoch = responseEpoch;
  try {
    const result = await driveContext.request(...args);
    if (epoch !== responseEpoch) throw new Error('Session expirée. Reconnectez-vous.');
    return result;
  }
  catch (err) {
    // Les réponses et les citations mémorisées sont réservées au compte actuel.
    if (err.status === 401 || err.status === 403) {
      responseEpoch++;
      history.length = 0;
      montree = '';
      for (const key of ['result', 'history-box']) el(key).hidden = true;
      for (const key of ['answer', 'sources', 'avis', 'history', 'liens-liste', 'requetes-liste']) el(key).replaceChildren();
      if (err.status === 401) err.message = 'Session expirée. Reconnectez-vous.';
    }
    throw err;
  }
}
let version = '', loaded = false, dirty = false;
function status(message, retry) {
  const region = el('status');
  region.textContent = message;
  if (retry) region.append(action('Réessayer', retry));
}
function busy(form, active, label) {
  form.inert = active;
  form.setAttribute('aria-busy', String(active));
  const button = form.querySelector('button[type=submit]');
  if (!button.dataset.label) button.dataset.label = button.textContent;
  button.disabled = active;
  button.textContent = active ? label : button.dataset.label;
}
function markDirty() { dirty = true; el('save-state').textContent = 'Modifications à enregistrer'; }
function addDoc(title = '', text = '', file = '', readonly = false) {
  const box = document.createElement('details');
  box.className = 'kb-document'; box.open = !title; box.dataset.file = file; if (readonly) box.dataset.readonly = '1';
  const legend = document.createElement('summary');
  legend.setAttribute('data-no-i18n', '');
  legend.textContent = title || 'Nouveau document';
  box.append(legend);
  for (const [tag, caption, value, limit] of [['input', 'Titre', title, 150], ['textarea', 'Contenu', text, 180000]]) {
    const label = document.createElement('label'), field = document.createElement(tag);
    label.textContent = caption;
    if (tag === 'input') field.type = 'text'; else field.rows = 4;
    field.maxLength = limit; field.required = true; field.value = value;
    if (tag === 'input') field.addEventListener('input', () => { legend.textContent = field.value.trim() || 'Nouveau document'; });
    if (readonly) { field.readOnly = true; if (tag === 'textarea' && !value) field.placeholder = 'Base volumineuse : ouvrez ce fichier depuis le cloud pour le lire.'; }
    label.append(field); box.append(label);
  }
  if (readonly) { const n = document.createElement('p'); n.className = 'kb-hint'; n.textContent = 'Texte extrait du fichier (PDF, Word, tableur, présentation ou archive) : modifiable depuis le cloud.'; box.append(n); }
  const remove = document.createElement('button');
  remove.type = 'button'; remove.textContent = 'Retirer ce document';
  remove.onclick = () => {
    if (box.dataset.file && !confirm('Retirer « ' + (legend.textContent) + ' » ? Le fichier sera supprimé du dossier RAG de votre cloud à l’enregistrement.')) return;
    box.remove(); markDirty();
  };
  box.append(remove); el('docs').append(box);
}
const VIEWS = {'#rag': 'ask', '#sources': 'sources', '#api': 'api'};
function setView(view) {
  el('page').dataset.view = view;
  document.querySelectorAll('.kb-views a').forEach(link => {
    if (link.dataset.view === view) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  if (view === 'sources') el('settings').open = true;
  if (view === 'api') loadKeys();
  if (view !== 'ask' && matchMedia('(min-width: 700px)').matches)
    (view === 'api' ? el('api-card') : document.querySelector('.kb-library')).scrollIntoView({block: 'start', behavior: 'smooth'});
}
function mode(kb) {
  el('page').hidden = !kb; el('conversation').hidden = kb;
  el('open').setAttribute('aria-pressed', String(kb)); el('chat').setAttribute('aria-pressed', String(!kb));
}
el('chat').onclick = () => mode(false);
const KINDS = {pdf:'PDF', doc:'Word', docx:'Word', xlsx:'Excel', xlsm:'Excel', csv:'CSV', pptx:'PowerPoint', md:'Texte', txt:'Texte', zip:'Archive', tar:'Archive', tgz:'Archive', tbz2:'Archive', txz:'Archive', gz:'Archive', bz2:'Archive', xz:'Archive', zim:'Archive'};
const kindOf = name => KINDS[(String(name).split('.').pop() || '').toLowerCase()] || 'Texte';
const kchars = n => n < 1000 ? n + ' car.' : Math.round(n / 1000) + ' k car.';
function row(kind, cls, title, meta, off) {
  const li = document.createElement('li'), badge = document.createElement('span'), name = document.createElement('span'), m = document.createElement('span');
  if (off) li.className = 'kb-ov-off';
  badge.className = 'kb-type ' + cls; badge.textContent = kind;
  name.className = 'kb-ov-name'; name.textContent = title; name.title = title;
  m.className = 'kb-ov-meta'; m.textContent = meta;
  li.append(badge, name, m); return li;
}
function overview(base) {
  const docs = base.documents || [], skipped = base.skipped || [];
  let used = 0;
  const rows = docs.map(d => {
    const n = d.chars ?? (d.text || '').length; used += n;
    const kind = kindOf(d.title);
    return row(kind, 'kb-type-' + kind.toLowerCase(), d.title, (d.inside ? d.inside + (d.inside > 1 ? ' documents · ' : ' document · ') : '') + kchars(n) + (d.readonly ? ' · lecture seule' : ''));
  });
  const ocrLabel = { queued: 'OCR en cours…', running: 'OCR en cours…', waiting: 'OCR en attente', error: 'OCR impossible' };
  for (const o of base.ocr || []) rows.push(o.kind === 'archive' ? row('Archive', 'kb-type-off', o.name, o.done ? 'lecture en cours : ' + o.done + ' document(s) lus' : 'lecture en attente…') : row('OCR', 'kb-type-off', o.name, (ocrLabel[o.state] || 'OCR') + (o.error ? ' : ' + o.error : ''), o.state === 'error'));
  for (const path of skipped) rows.push(row('!', 'kb-type-off', path, path.includes(' › ') ? 'à savoir' : 'non lu', true));
  el('overview').replaceChildren(...rows);
  const pct = Math.min(100, Math.round(used / 20000000 * 100));
  el('meter-fill').style.width = pct + '%';
  el('meter-fill').dataset.level = pct > 90 ? 'high' : pct > 70 ? 'mid' : 'low';
  el('meter-text').textContent = docs.length + (docs.length > 1 ? ' documents · ' : ' document · ') + kchars(used);
  el('empty').hidden = docs.length > 0;
  suggestions(docs);
}
function suggestions(docs) {
  const box = el('suggest'); box.replaceChildren();
  if (!docs.length) return;
  const first = docs[0].title.replace(/\.[^.]+$/, '');
  for (const q of ['Résume l’ensemble de mes documents en 5 points.', 'Que dit « ' + first + ' » ?', 'Quelles dates ou échéances apparaissent dans mes documents ?']) {
    const b = document.createElement('button'); b.type = 'button'; b.className = 'kb-chip'; b.textContent = q;
    b.onclick = () => { el('question').value = q; el('question').focus(); };
    box.append(b);
  }
}
function renderAnswer(target, text, cards) {
  target.replaceChildren();
  for (const part of String(text).replace(/\[\d{1,2}(?:\s*[,;]\s*\d{1,2})+\]/g, g => '[' + g.slice(1, -1).split(/\s*[,;]\s*/).join('][') + ']').split(/(\[\d{1,2}\])/)) {
    const m = /^\[(\d{1,2})\]$/.exec(part);
    const card = m && cards[Number(m[1]) - 1];
    if (!card) { target.append(part); continue; }
    const b = document.createElement('button'); b.type = 'button'; b.className = 'kb-cite'; b.textContent = m[1];
    b.title = relation('Voir la source') + ' ' + m[1]; b.setAttribute('aria-label', relation('Voir la source') + ' ' + m[1]);
    b.onclick = () => { card.open = true; card.querySelector('summary').focus({preventScroll: true}); card.scrollIntoView({block: 'nearest', behavior: 'instant'}); card.classList.add('kb-flash'); setTimeout(() => card.classList.remove('kb-flash'), 1200); };
    target.append(b);
  }
}
function sourceCards(sources) {
  return sources.map((s, i) => {
    const details = document.createElement('details'), summary = document.createElement('summary'), num = document.createElement('span'), badge = document.createElement('span'), name = document.createElement('span'), p = document.createElement('p');
    details.className = 'kb-src'; num.className = 'kb-src-num'; num.textContent = i + 1;
    const kind = kindOf(s.title); badge.className = 'kb-type kb-type-' + kind.toLowerCase(); badge.textContent = kind;
    name.textContent = [s.title, s.lieu || relation('passage') + ' ' + s.passage, s.section].filter(Boolean).join(' · '); p.textContent = s.text;
    summary.append(num, badge, name); details.append(summary);
    // Le contexte reste distinct du passage qui porte le numéro de citation.
    if (s.avant || s.apres) {
      for (const [title, value] of [['Passage précédent', s.avant], ['Extrait cité', s.text], ['Passage suivant', s.apres]]) {
        if (typeof value !== 'string' || !value.trim()) continue;
        const label = document.createElement('strong'), body = document.createElement('p');
        label.className = 'kb-source-label'; label.textContent = relation(title);
        if (value === s.text) body.className = 'kb-excerpt';
        body.textContent = value; details.append(label, body);
      }
    } else details.append(p);
    if (Array.isArray(s.also) && s.also.length) {
      const aussi = document.createElement('p'), t = document.createElement('span'), noms = document.createElement('span');
      aussi.className = 'kb-also'; t.textContent = relation('Même texte dans :'); noms.setAttribute('data-no-i18n', ''); noms.textContent = ' ' + s.also.join(', ');
      aussi.append(t, noms); details.append(aussi);
    }
    return details;
  });
}
// Les relations viennent du serveur en français : affichées dans la langue de la page
const relation = t => (window.phnxPhrases && window.phnxPhrases.tr(t)) || t;
const history = [];
const checkLabels = new Map([
  ['to_check', 'Une relecture automatique signale un point à vérifier dans les passages.'],
]);
function showResult(question, res) {
  montree = question;
  el('question').value = question;
  const cards = sourceCards(res.sources);
  el('sources').replaceChildren(...cards);
  renderAnswer(el('answer'), res.answer, cards);
  el('mode').hidden = !sens || !/^(mots|partiel)/.test(res.search || '');
  const c = res.check || {}, faux = [...(c.nombres || []), ...(c.inconnues || []).map(n => '[' + n + ']')];
  const avis = [];
  // Aucun statut ne garantit une réponse exacte : seul un point à vérifier est annoncé.
  if (checkLabels.has(c.status)) avis.push([checkLabels.get(c.status), '']);
  if (res.enough === false) avis.push(['Vos documents ne suffisent pas pour répondre avec certitude.', '']);
  if (faux.length) avis.push(['À vérifier, absent des passages trouvés :', ' ' + faux.join(', ')]);
  if (res.enough !== false && res.sources.length && c.citees && !c.citees.length) avis.push(['Cette réponse ne cite aucune source : vérifiez-la dans les passages.', '']);
  el('avis').replaceChildren(...avis.map(([t, plus]) => { const p = document.createElement('p'), s = document.createElement('span'); s.textContent = t; p.append(s); if (plus) { const v = document.createElement('span'); v.setAttribute('data-no-i18n', ''); v.textContent = plus; p.append(v); } return p; }));
  el('avis').hidden = !avis.length;
  const req = res.queries || [];
  el('requetes').hidden = !req.length;
  el('requetes-liste').replaceChildren(...req.map(q => { const li = document.createElement('li'); li.textContent = q; return li; }));
  const liens = res.links || [];
  el('liens').hidden = !liens.length;
  el('liens-liste').replaceChildren(...liens.map(l => {
    const li = document.createElement('li'); let lu = document.createElement('span');
    lu.textContent = l.de + ' → ' + relation(l.relation) + ' → ' + l.vers + ' ';
    li.append(lu); renderAnswer(lu = document.createElement('span'), '[' + l.source + ']', cards); li.append(lu);
    return li;
  }));
  el('cache').hidden = !res.cached;
  el('result').hidden = false;
}
// Place dans la file, demandée pendant que la question attend sa réponse
function suivre(suivi) {
  let fini = false, minuteur = 0;
  const tour = async () => {
    try {
      const e = await request('GET', '/knowledge/queue?suivi=' + suivi);
      if (fini) return;
      if (e.etat === 'attente') status(e.avant === 1 ? '1 question avant la vôtre' : e.avant + ' questions avant la vôtre');
      else if (e.etat === 'redaction') status('Rédaction de la réponse…');
      else if (e.etat === 'recherche') status('Recherche dans votre base…');
    } catch (err) { /* la place n'est qu'une information : la question continue */ }
    if (!fini) minuteur = setTimeout(tour, 1500);
  };
  minuteur = setTimeout(tour, 600);
  return () => { fini = true; clearTimeout(minuteur); };
}
let montree = '';                      // question dont la réponse est à l'écran
async function poser(neuf) {
  if (neuf) el('question').value = montree;
  if (dirty) { location.hash = 'sources'; status('Enregistrez vos modifications avant de poser la question.'); el('form').querySelector('button[type=submit]').focus(); return; }
  busy(el('ask'), true, 'Recherche en cours…'); el('result').hidden = true; status('Recherche dans votre base…');
  const suivi = Array.from(crypto.getRandomValues(new Uint8Array(12)), x => x.toString(16).padStart(2, '0')).join(''), arreter = suivre(suivi);
  try {
    const q = el('question').value, res = await request('POST', '/knowledge/ask', neuf ? {question:q, suivi, neuf} : {question:q, suivi});
    arreter(); showResult(q, res); pushHistory(q, res); status('');
  } catch (err) { arreter(); status(err.message); } finally { busy(el('ask'), false); }
}
function pushHistory(question, res) {
  history.unshift({question, res});
  if (history.length > 10) history.pop();
  el('history-box').hidden = history.length < 2;
  el('history-count').textContent = '· ' + (history.length - 1);
  el('history').replaceChildren(...history.slice(1).map(h => {
    const li = document.createElement('li'), b = document.createElement('button');
    b.type = 'button'; b.textContent = h.question; b.onclick = () => showResult(h.question, h.res);
    li.append(b); return li;
  }));
}
// Préparation de la recherche par le sens : avancement, et rien du tout quand elle est prête
function indexState(base) {
  const x = base.index || {}, left = x.active && x.total > x.done;
  el('index').hidden = !left;
  if (left) { el('index-text').textContent = Math.floor(x.done / x.total * 100) + ' %'; el('index-bar').max = x.total; el('index-bar').value = x.done; }
  return left;
}
// Liens entre documents : ce qui est lu, et tout ce qui est relié à un nom
function graphState(base) {
  const g = base.graph || {};
  el('graphe').hidden = !g.active;
  if (!g.active) return;
  el('graphe-text').textContent = Math.floor(g.done / Math.max(1, g.total) * 100) + ' %';
  el('graphe-bar').max = g.total; el('graphe-bar').value = g.done;
  el('graphe-noms').textContent = g.names; el('graphe-liens').textContent = g.links;
}
el('nom-form').addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.currentTarget;
  busy(form, true, 'Recherche…');
  el('nom-liste').replaceChildren(); el('nom-vide').textContent = '';
  try {
    const r = await request('GET', '/knowledge/links?name=' + encodeURIComponent(el('nom').value.trim()));
    if (!r.liens.length) el('nom-vide').textContent = 'Aucun lien trouvé pour ce nom.';
    el('nom-liste').replaceChildren(...r.liens.map(l => {
      const li = document.createElement('li'), t = document.createElement('span'), d = document.createElement('small');
      t.textContent = l.de + ' → ' + relation(l.relation) + ' → ' + l.vers; d.textContent = [l.document, l.lieu].filter(Boolean).join(' · ');
      li.append(t, d); return li;
    }));
  } catch (e) { el('nom-vide').textContent = e.message; }
  busy(form, false);
});
let sens = true;   // faux si la recherche par le sens est coupée : rien à signaler alors
const pending = base => (base.ocr || []).some(o => o.state !== 'error') || (base.index && base.index.active && base.index.total > base.index.done);
function showBase(base) {
  sens = !base.index || base.index.active;
  indexState(base);
  graphState(base);
  overview(base);
  version = base.version; el('instructions').value = base.instructions;
  el('docs').replaceChildren(); base.documents.forEach(d => addDoc(d.title, d.text, d.file || '', !!d.readonly));
  el('stat-docs').textContent = base.documents.length;
  if (base.folder) el('folder-link').href = '/cloud?folder=' + encodeURIComponent(base.folder);
  const skipped = base.skipped || [];
  el('skipped').hidden = !skipped.length;
  el('skipped').textContent = skipped.length ? 'Non lus (format non pris en charge, fichier abîmé, vide ou au-delà de la limite) : ' + skipped.join(', ') : '';
  clearTimeout(ocrTimer);
  if (pending(base)) ocrTimer = setTimeout(pollOcr, 15000);
}
// PDF scannés : une copie texte « (OCR).txt » est créée à côté ; la liste se met à jour seule
let ocrTimer = 0;
async function pollOcr() {
  if (document.hidden) { ocrTimer = setTimeout(pollOcr, 15000); return; }
  try {
    const base = await request('GET', '/knowledge');
    if (dirty) { overview(base); indexState(base); if (pending(base)) ocrTimer = setTimeout(pollOcr, 15000); }
    else showBase(base);
  } catch (e) { ocrTimer = setTimeout(pollOcr, 30000); }
}
async function loadLibrary() {
  mode(true);
  if (loaded || el('open').disabled) return;
  status('Chargement…');
  el('open').disabled = true; el('form').inert = true; el('ask').inert = true;
  try {
    const base = await request('GET', '/knowledge');
    version = base.version; el('instructions').value = base.instructions;
    showBase(base);
    loaded = true; el('settings').open = true;
    status('');
  } catch (e) { status(e.message, loadLibrary); }
  finally { el('open').disabled = false; el('form').inert = !loaded; el('ask').inert = !loaded; }
};
el('form').oninput = () => { markDirty(); };
el('add').onclick = () => { try { addDoc(); markDirty(); el('docs').lastElementChild.querySelector('input').focus(); } catch (e) { status(e.message); } };
el('file').onchange = async e => {
  const f = e.target.files[0]; if (!f) return;
  try {
    if (!/\.(txt|md)$/i.test(f.name) || f.size > 720000) throw Error('Choisissez un fichier texte UTF-8 de 180 000 caractères maximum.');
    const text = new TextDecoder('utf-8', {fatal:true}).decode(await f.arrayBuffer());
    if (!text.trim() || text.length > 180000) throw Error('Le fichier est vide ou trop long.');
    addDoc(f.name, text); markDirty(); status('Document ajouté. Enregistrez la base.');
  } catch (err) { status(err.message); }
  e.target.value = '';
};
el('form').onsubmit = async e => {
  e.preventDefault(); busy(el('form'), true, 'Enregistrement…');
  try {
    const documents = [...el('docs').children].map(box => ({title:box.querySelector('input').value,text:box.dataset.readonly ? '' : box.querySelector('textarea').value,file:box.dataset.file||'',readonly:!!box.dataset.readonly}));
    const saved = await request('PUT', '/knowledge', {version, instructions:el('instructions').value, documents});
    showBase(saved); dirty = false; el('save-state').textContent = ''; status('Base enregistrée.');
  } catch (err) { status(err.message); } finally { busy(el('form'), false); }
};
el('ask').onsubmit = e => { e.preventDefault(); poser(false); };
el('refaire').onclick = () => poser(true);
const countDocs = () => {
  const n = el('docs').children.length;
  el('count').textContent = n ? '· ' + n + (n === 1 ? ' document' : ' documents') : '· Aucun document';
};
new MutationObserver(countDocs).observe(el('docs'), {childList:true});
countDocs();
el('local').onclick = () => el('file').click();
const picker = el('picker');
let folderRequest = 0;
function action(label, handler) {
  const button = document.createElement('button');
  button.type = 'button'; button.textContent = label; button.title = label; button.onclick = handler;
  return button;
}
async function browse(trail) {
  const serial = ++folderRequest;
  el('path').replaceChildren(...trail.map((folder,i) => action(folder.name, () => browse(trail.slice(0,i+1)))));
  el('list').textContent = 'Chargement…';
  try {
    const data = await driveContext.drive('GET','/items?folder=' + encodeURIComponent(trail[trail.length-1].id));
    if (serial !== folderRequest) return;
    const rows = [];
    for (const item of data.items) {
      if (item.type === 'folder') rows.push(action('Dossier · ' + item.name, () => browse([...trail,item])));
      else if (item.type === 'file' && /\.(md|txt)$/i.test(item.name)) rows.push(action(item.name, async () => {
        const attempt = ++folderRequest;
        el('list').textContent = 'Import en cours…';
        try {
          const doc = await request('POST','/knowledge/import',{id:item.id});
          if (attempt !== folderRequest) return;
          addDoc(doc.title,doc.text); markDirty(); picker.close();
          status('Document ajouté. Enregistrez la base pour l’interroger.');
        } catch (e) { if (attempt === folderRequest) el('list').textContent = e.message; }
      }));
    }
    rows.forEach(row => row.setAttribute('data-no-i18n',''));
    el('list').replaceChildren(...(rows.length ? rows : ['Aucun dossier ni fichier .txt ou .md ici.']));
  } catch (e) { if (serial === folderRequest) el('list').replaceChildren(e.message, action('Réessayer', () => browse(trail))); }
}
el('cloud').onclick = () => { picker.showModal(); browse([{name:'Mon cloud',id:'root'}]); };
el('close').onclick = () => picker.close();
picker.addEventListener('close', () => { folderRequest++; });
function syncLocation() {
  const view = VIEWS[location.hash];
  if (view) { loadLibrary(); setView(view); } else mode(false);
}
el('chat').addEventListener('click', () => { if (location.hash) location.hash = ''; });
el('open').onclick = () => { if (VIEWS[location.hash]) syncLocation(); else location.hash = 'rag'; };
el('page').addEventListener('focusin', e => {
  if (matchMedia('(pointer: coarse)').matches && e.target.matches('textarea,input[type=text]'))
    e.target.scrollIntoView({block:'center'});
});
document.querySelector('.phnx-skip[href="#content"]')?.addEventListener('click', event => {
  event.preventDefault();
  document.getElementById('content').focus();
});
window.addEventListener('hashchange',syncLocation);

// --- API : clés rag_… et exemples -------------------------------------------
const endpoint = (location.hostname.startsWith('msg.') || !location.hostname.includes('.') || /^[\d.]+$/.test(location.hostname) ? location.origin
  : 'https://msg.' + location.hostname.replace(/^www\./, '')) + '/api/v1/rag/ask';
el('endpoint').textContent = endpoint;
async function copy(text, button) {
  try { await navigator.clipboard.writeText(text); }
  catch {
    const area = document.createElement('textarea');
    area.value = text; area.setAttribute('readonly', ''); area.className = 'kb-offscreen';
    document.body.append(area); area.select(); document.execCommand('copy'); area.remove();
  }
  const label = button.dataset.label || button.textContent;
  button.dataset.label = label; button.textContent = 'Copié';
  setTimeout(() => { button.textContent = label; }, 1500);
}
el('copy-endpoint').onclick = e => copy(endpoint, e.currentTarget);
const Q = 'Que disent mes documents sur les horaires ?';
const EXAMPLES = {
  curl: k => `curl -X POST ${endpoint} \\
  -H "Authorization: Bearer ${k}" \\
  -H "Content-Type: application/json" \\
  -d '{"question": "${Q}"}'`,
  js: k => `// Côté serveur (Node 18+). Clé dans une variable d'environnement : ${k}
const res = await fetch("${endpoint}", {
  method: "POST",
  headers: {
    "Authorization": "Bearer " + process.env.PHNX_RAG_KEY,
    "Content-Type": "application/json"
  },
  body: JSON.stringify({ question: "${Q}" })
});
const { answer, sources } = await res.json();
console.log(answer);`,
  py: k => `# Clé dans une variable d'environnement : ${k}
import os, requests

res = requests.post(
    "${endpoint}",
    headers={"Authorization": "Bearer " + os.environ["PHNX_RAG_KEY"]},
    json={"question": "${Q}"},
    timeout=90,
)
res.raise_for_status()
data = res.json()
print(data["answer"])
for s in data["sources"]:
    print(s["title"], s["lieu"] or s["passage"], s["section"])`
};
let exampleKind = 'curl', exampleKey = 'rag_VOTRE_CLE';
function renderExample() {
  el('example').textContent = EXAMPLES[exampleKind](exampleKey);
  document.querySelectorAll('.kb-ex-tabs button').forEach(b => b.setAttribute('aria-selected', String(b.dataset.ex === exampleKind)));
}
document.querySelectorAll('.kb-ex-tabs button').forEach(b => { b.onclick = () => { exampleKind = b.dataset.ex; renderExample(); }; });
el('copy-example').onclick = e => copy(el('example').textContent, e.currentTarget);
renderExample();
const fmtDate = t => t ? new Date(t * 1000).toLocaleString(window.phnxLocale ? window.phnxLocale() : undefined,
  {dateStyle: 'short', timeStyle: 'short'}) : 'jamais';
let keysLoaded = false, keyLimit = 200, keyMax = 5;
async function loadKeys(force) {
  if (keysLoaded && !force) return;
  el('keys').textContent = 'Chargement…';
  try {
    const data = await request('GET', '/knowledge/keys');
    keysLoaded = true; keyLimit = data.daily_limit; keyMax = data.max_keys;
    el('daily').textContent = keyLimit;
    el('key-count').textContent = '· ' + data.keys.length + ' / ' + keyMax;
    el('stat-keys').textContent = data.keys.filter(k => !k.expired).length;
    el('key-form').querySelector('button[type=submit]').disabled = data.keys.length >= keyMax;
    if (!data.keys.length) {
      const empty = document.createElement('li');
      empty.className = 'kb-empty'; empty.textContent = 'Aucune clé pour le moment.';
      el('keys').replaceChildren(empty); return;
    }
    el('keys').replaceChildren(...data.keys.map(k => {
      const li = document.createElement('li'), info = document.createElement('div'), name = document.createElement('strong'),
        meta = document.createElement('small'), code = document.createElement('code');
      name.textContent = k.name; name.setAttribute('data-no-i18n', '');
      code.textContent = k.prefix + '…'; code.setAttribute('data-no-i18n', '');
      const badge = document.createElement('span');
      badge.className = 'kb-badge' + (k.expired ? ' kb-badge-off' : '');
      badge.textContent = k.expired ? 'Expirée' : 'Active';
      meta.append(code, ' · expire le ' + fmtDate(k.expires) + ' · dernier appel : ' + fmtDate(k.last_used)
        + ' · aujourd’hui ' + k.today + ' / ' + keyLimit);
      const head = document.createElement('span'); head.className = 'kb-key-head'; head.append(name, badge);
      info.append(head, meta);
      li.append(info, action('Révoquer', async () => {
        if (!confirm('Révoquer la clé « ' + k.name + ' » ? Les applications qui l’utilisent ne pourront plus interroger votre base.')) return;
        try { await request('DELETE', '/knowledge/keys/' + encodeURIComponent(k.id)); status('Clé révoquée.'); loadKeys(true); }
        catch (e) { status(e.message); }
      }));
      return li;
    }));
  } catch (e) { el('keys').replaceChildren(e.message, action('Réessayer', () => loadKeys(true))); }
}
el('key-form').onsubmit = async e => {
  e.preventDefault(); busy(el('key-form'), true, 'Création…');
  try {
    const k = await request('POST', '/knowledge/keys', {name: el('key-name').value, days: Number(el('key-days').value)});
    el('new-secret').textContent = k.secret; el('new-key').hidden = false; el('key-name').value = '';
    exampleKey = k.secret; renderExample();
    el('copy-secret').focus();
  } catch (err) { status(err.message); } finally { busy(el('key-form'), false); if (keysLoaded) loadKeys(true); }
};
el('copy-secret').onclick = e => copy(el('new-secret').textContent, e.currentTarget);
el('hide-key').onclick = () => {
  el('new-key').hidden = true; el('new-secret').textContent = '';
  exampleKey = 'rag_VOTRE_CLE'; renderExample(); el('key-name').focus();
};
syncLocation();
