// Nextevents — logique de la page de contrôle (webui.html)

// notifications et confirmations stylées — remplacent alert() et
// confirm() natifs (bloquants, hors charte)
function toast(msg, ok){
  const t = document.createElement('div');
  t.className = 'toast' + (ok === false ? ' err' : '');
  t.textContent = msg;
  document.getElementById('toasts').appendChild(t);
  setTimeout(() => t.remove(), ok === false ? 6500 : 3500);
}
// confirmation modale → Promise<bool> (await-able, contrairement à
// confirm() qui gèle tout l'onglet)
function askConfirm(msg){
  return new Promise(res => {
    const box = document.getElementById('confirm_box');
    const ok = document.getElementById('confirm_ok');
    const no = document.getElementById('confirm_no');
    document.getElementById('confirm_msg').textContent = msg;
    box.style.display = 'flex';
    const onkey = e => { if (e.key === 'Escape') done(false); };
    const done = v => {
      box.style.display = 'none';
      ok.onclick = no.onclick = box.onclick = null;
      document.removeEventListener('keydown', onkey);
      res(v);
    };
    ok.onclick = () => done(true);
    no.onclick = () => done(false);
    box.onclick = e => { if (e.target === box) done(false); };
    document.addEventListener('keydown', onkey);
  });
}

// fetch → JSON uniforme : réseau coupé ou HTTP ≠ 2xx → throw ; un
// {ok:false} métier reste à la charge de l'appelant (message dédié)
async function api(url, opts = {}){
  const init = {method: opts.method || 'GET'};
  if (opts.body !== undefined){
    init.method = opts.method || 'POST';
    init.headers = {'Content-Type':'application/json'};
    init.body = typeof opts.body === 'string'
      ? opts.body : JSON.stringify(opts.body);
  }
  const r = await fetch(url, init);
  if (!r.ok) throw new Error('HTTP ' + r.status);
  return r.json();
}

// onglets — panneau actif persisté en localStorage
document.querySelectorAll('.tabs button').forEach(b => {
  b.addEventListener('click', () => {
    document.querySelectorAll('.tabs button')
      .forEach(x => x.classList.toggle('active', x === b));
    document.querySelectorAll('.tabpanel').forEach(p =>
      p.classList.toggle('active', p.id === 'tab_' + b.dataset.tab));
    localStorage['tab'] = b.dataset.tab;
    if (b.dataset.tab === 'today')
      requestAnimationFrame(fitTodayPreview);
  });
});
if (localStorage['tab'])
  document.querySelector(
    `.tabs button[data-tab="${localStorage['tab']}"]`)?.click();
// sections pliables : état persisté en localStorage
document.querySelectorAll('details.card[id]').forEach(d => {
  const k = 'sec_' + d.id;
  if (localStorage[k] !== undefined) d.open = localStorage[k] === '1';
  d.addEventListener('toggle',
    () => localStorage[k] = d.open ? '1' : '0');
});
// champs en cours d'édition : ne pas les écraser au rafraîchissement auto
// (limité aux réglages — les champs de la diapo du jour ne sont pas
// envoyés par save(), ils ne doivent pas allumer le bouton)
const dirty = new Set();
function updSavebar(){
  const b = document.getElementById('btn_save');
  b.classList.toggle('dirty', dirty.size > 0);
  b.textContent = dirty.size ? '● Enregistrer les réglages'
                             : 'Enregistrer les réglages';
}
// (les champs du diaporama — #tab_gal — s'auto-sauvent via
// saveSlideshow : ils ne doivent pas allumer le bouton non plus)
document.querySelectorAll(
  '#tab_cfg input,#tab_cfg select,#tab_cfg textarea').forEach(el => {
  const mark = () => { dirty.add(el.id); updSavebar(); };
  el.addEventListener('input', mark);
  el.addEventListener('change', mark);
});
// Catégories : une case par catégorie connue (renvoyée par /api/status)
// + champ « autres slugs » pour les pages catégorie non listées. La
// valeur canonique reste la liste de slugs à virgules (hidden
// #gen_categories) — aucune case cochée et extras vide = 5 vitrine.
function setCats(v, cats){
  const box = document.getElementById('cat_boxes');
  if (!box) return;
  if (!box.childElementCount){
    cats.forEach(c => {
      const cb = document.createElement('input');
      cb.type = 'checkbox'; cb.id = 'cat_' + c.slug;
      cb.dataset.slug = c.slug;
      cb.addEventListener('change', syncCats);
      const lb = document.createElement('label');
      lb.className = 'cat'; lb.title = c.slug;
      lb.append(cb, document.createTextNode(' ' + c.label));
      box.appendChild(lb);
    });
  }
  if (dirty.has('gen_categories') ||
      dirty.has('gen_categories_extra')) return;
  const known = new Set(cats.map(c => c.slug));
  const vals = (v || '').split(',').map(x => x.trim()).filter(Boolean);
  box.querySelectorAll('input[type=checkbox]').forEach(cb =>
    cb.checked = vals.includes(cb.dataset.slug));
  const ex = document.getElementById('gen_categories_extra');
  if (ex !== document.activeElement)
    ex.value = vals.filter(x => !known.has(x)).join(', ');
  document.getElementById('gen_categories').value = v || '';
}
function syncCats(){
  const vals = [...document.querySelectorAll('#cat_boxes input:checked')]
    .map(cb => cb.dataset.slug);
  const extra = document.getElementById('gen_categories_extra').value
    .split(',').map(x => x.trim()).filter(Boolean);
  document.getElementById('gen_categories').value =
    [...vals, ...extra].join(', ');
  dirty.add('gen_categories'); updSavebar();
}
document.getElementById('gen_categories_extra')
  .addEventListener('input', syncCats);

// Détection des séries éditoriales (pages série du site + keywords
// OpenAgenda) — les clés déjà présentes dans series_map ne sont pas
// reproposées
async function detectSeries(){
  const box = document.getElementById('series_detect');
  const acts = document.getElementById('series_detect_acts');
  const msg = document.getElementById('series_msg');
  box.style.display = 'none'; acts.style.display = 'none';
  const btn = document.getElementById('detectbtn');
  btn.disabled = true;
  msg.textContent = 'détection en cours — ~1 min (pages du site + OpenAgenda)…';
  let r;
  try {
    r = await api('/api/series/detect', {method:'POST'});
  } catch(e){ msg.textContent = 'échec : ' + e;
    btn.disabled = false; return; }
  btn.disabled = false;
  if (!r.ok){ msg.textContent = 'échec : ' + (r.error || '?'); return; }
  const ta = document.getElementById('series_map');
  const known = new Set(
    [...ta.value.matchAll(/^\s*([^=#]+?)\s*=/gm)].map(m => m[1]));
  const fresh = r.series.filter(s => !known.has(s.key));
  msg.textContent = fresh.length
    ? r.series.length + ' série(s) détectée(s), ' + fresh.length +
      ' nouvelle(s) — cocher puis ajouter :'
    : 'aucune nouvelle série détectée';
  if (!fresh.length) return;
  box.innerHTML = '';
  fresh.forEach(s => {
    const cb = document.createElement('input');
    cb.type = 'checkbox'; cb.checked = true;
    cb.dataset.k = s.key; cb.dataset.l = s.label;
    const lb = document.createElement('label');
    lb.className = 'cat'; lb.title = s.key;
    lb.append(cb, document.createTextNode(' ' + s.label));
    box.appendChild(lb);
  });
  box.style.display = 'grid';
  acts.style.display = 'flex';
}
function addDetected(){
  const ta = document.getElementById('series_map');
  const lines = [...document.querySelectorAll(
    '#series_detect input:checked')]
    .map(cb => cb.dataset.k + ' = ' + cb.dataset.l);
  if (lines.length){
    ta.value = (ta.value.replace(/\s+$/, '') + '\n' +
                lines.join('\n') + '\n').replace(/^\n/, '');
    dirty.add('series_map'); updSavebar();
    rowsFromMap();
  }
  closeDetect();
}
function closeDetect(){
  document.getElementById('series_detect').style.display = 'none';
  document.getElementById('series_detect_acts').style.display = 'none';
  document.getElementById('series_msg').textContent = '';
}

// ——— éditeur structuré des séries ———
// Le textarea #series_map (format « slug = Libellé | logo ») reste la
// valeur canonique — sauvegarde, dirty, refresh inchangés ; les lignes
// ci-dessous sont sa surface d'édition principale.
function seriesRows(){
  return document.getElementById('series_map').value.split('\n')
    .map(l => {
      const t = l.trim();
      if (!t || t.startsWith('#') || !t.includes('=')) return null;
      const [k, rest] = [l.slice(0, l.indexOf('=')),
                         l.slice(l.indexOf('=') + 1)];
      const [label, logo] = [rest.split('|')[0].trim(),
                             (rest.split('|')[1] || '').trim()];
      return {key: k.trim(), label, logo};
    }).filter(Boolean);
}
function syncSeriesMap(){
  // lignes → textarea : lignes entièrement vides ignorées ; les lignes
  // non structurées du texte actuel (commentaires, lignes avancées
  // sans '=') sont conservées en fin de bloc
  const ta = document.getElementById('series_map');
  const kept = ta.value.split('\n')
    .map(l => l.trim())
    .filter(t => t && (t.startsWith('#') || !t.includes('=')));
  const lines = [...document.querySelectorAll('#series_rows .srow')]
    .map(r => {
      const k = r.querySelector('.skey').value.trim();
      const l = r.querySelector('.slabel').value.trim();
      const g = r.dataset.logo || '';
      if (!k && !l) return null;
      return k + ' = ' + l + (g ? ' | ' + g : '');
    }).filter(Boolean);
  ta.value = [...lines, ...kept].join('\n');
  dirty.add('series_map'); updSavebar();
}
function renderRowLogo(row){
  const b = row.querySelector('.slogo');
  const g = row.dataset.logo || '';
  b.textContent = g ? '◉ ' + g.split('/').pop() : 'logo…';
  b.classList.toggle('has', !!g);
  b.title = g ? g + ' — cliquer pour remplacer' : 'associer un logo';
}
let _logoRow = null;   // ligne ciblée par l'upload en cours
function addSeriesRow(key='', label='', logo=''){
  const row = document.createElement('div');
  row.className = 'srow';
  row.dataset.logo = logo || '';
  const k = document.createElement('input');
  k.className = 'skey'; k.value = key; k.placeholder = 'slug-ou-keyword';
  const l = document.createElement('input');
  l.className = 'slabel'; l.value = label; l.placeholder = 'Libellé affiché';
  const g = document.createElement('button');
  g.type = 'button'; g.className = 'ghost sm slogo';
  g.onclick = () => {
    if (!k.value.trim()){
      document.getElementById('logo_up_msg').textContent =
        'remplir d\'abord l\'identifiant de la série';
      return;
    }
    _logoRow = row;
    document.getElementById('logo_up').click();
  };
  const x = document.createElement('button');
  x.type = 'button'; x.className = 'ghost sm sdel'; x.textContent = '×';
  x.title = 'retirer la série';
  x.onclick = () => { row.remove(); syncSeriesMap(); };
  k.addEventListener('input', syncSeriesMap);
  l.addEventListener('input', syncSeriesMap);
  row.append(k, l, g, x);
  document.getElementById('series_rows').appendChild(row);
  renderRowLogo(row);
}
function rowsFromMap(){
  // textarea → lignes (chargement des réglages, édition texte, ajouts
  // détectés) — les lignes sont reconstruites entièrement
  const box = document.getElementById('series_rows');
  box.innerHTML = '';
  seriesRows().forEach(rw => addSeriesRow(rw.key, rw.label, rw.logo));
}
// l'édition texte (détails replié) resynchronise les lignes au blur —
// pas à chaque frappe, sinon le focus sauterait à la reconstruction
document.getElementById('series_map')
  .addEventListener('change', rowsFromMap);

async function uploadLogo(inp){
  const f = inp.files[0]; inp.value = '';
  const msg = document.getElementById('logo_up_msg');
  if (!f) return;
  const row = _logoRow; _logoRow = null;
  if (!row){
    msg.textContent = 'aucune ligne ciblée — utiliser le bouton ' +
      '« logo… » de la série';
    return;
  }
  msg.textContent = 'envoi…';
  const fd = new FormData(); fd.append('file', f);
  let r;
  try {
    r = await (await fetch('/api/series/logo',
      {method:'POST', body:fd})).json();
  } catch(e){ msg.textContent = 'échec : ' + e; return; }
  if (!r.ok){ msg.textContent = 'échec : ' + (r.error || '?'); return; }
  // le logo rejoint la ligne — le format texte est régénéré
  row.dataset.logo = r.name;
  renderRowLogo(row);
  syncSeriesMap();
  msg.textContent = r.name + ' associé à « ' +
    (row.querySelector('.slabel').value ||
     row.querySelector('.skey').value) + ' »';
}

function setVal(id, v){
  const el = document.getElementById(id);
  if (!el || dirty.has(id) || el === document.activeElement) return;
  el.value = v;
}
function setChecked(id, v){
  const el = document.getElementById(id);
  if (!el || dirty.has(id) || el === document.activeElement) return;
  el.checked = !!v;
}
let _gridSig = '', _logTxt = '', _wasRunning = false;
async function refresh(){
  let s;
  try { s = await api('/api/status'); }
  catch(e){ return; }  // serveur coupé : on réessaiera au prochain tick
  setVal('interval', s.settings.interval_min);
  setVal('sched_times', s.settings.sched_times);
  setVal('maxev', s.settings.max_events);
  setVal('data_source', s.settings.data_source);
  setVal('oa_agenda', s.settings.oa_agenda);
  document.getElementById('oa_api_key').placeholder =
    s.settings.has_oa_key ? '(enregistrée — vide = inchangée)'
                          : '(vide = export legacy déprécié)';
  setCats(s.settings.gen_categories, s.categories || []);
  setVal('next_label', s.settings.next_label);
  setVal('series_map', s.settings.series_map);
  // les lignes suivent le textarea sauf si l'utilisateur édite —
  // setVal n'a pas touché le champ dirty, les lignes non plus
  if (!dirty.has('series_map')) rowsFromMap();
  setVal('specs_show', s.settings.specs_show);
  setVal('spec_drops', s.settings.spec_drops);
  setVal('spec_over', s.settings.spec_overrides);
  setVal('res', s.settings.resolution);
  setChecked('gen_ls', s.settings.gen_landscape);
  setChecked('gen_pt', s.settings.gen_portrait);
  setVal('ftp_host', s.settings.ftp_host);
  setVal('ftp_port', s.settings.ftp_port);
  setVal('ftp_path', s.settings.ftp_path);
  setVal('ftp_user', s.settings.ftp_user);
  setChecked('ftp_tls', s.settings.ftp_tls);
  setChecked('ftp_ls', s.settings.ftp_send_landscape);
  setChecked('ftp_pt', s.settings.ftp_send_portrait);
  document.getElementById('ftp_pass').placeholder =
    s.settings.has_pass ? '(enregistré — vide = inchangé)' : '(non défini)';
  setVal('smb_host', s.settings.smb_host);
  setVal('smb_share', s.settings.smb_share);
  setVal('smb_path', s.settings.smb_path);
  setVal('smb_user', s.settings.smb_user);
  setChecked('smb_ls', s.settings.smb_send_landscape);
  setChecked('smb_pt', s.settings.smb_send_portrait);
  document.getElementById('smb_pass').placeholder =
    s.settings.has_smb_pass ? '(enregistré — vide = inchangé)' : '(non défini)';
  setVal('out_dir', s.settings.out_dir);
  setVal('local_dir', s.settings.local_dir);
  setVal('ss_delay', s.settings.ss_delay);
  setVal('ss_transition', s.settings.ss_transition);
  setVal('ss_tdur', s.settings.ss_tdur);
  setVal('ss_delay_p', s.settings.ss_delay_p);
  setVal('ss_transition_p', s.settings.ss_transition_p);
  setVal('ss_tdur_p', s.settings.ss_tdur_p);
  // le journal s'ouvre au lancement d'une génération (l'utilisateur
  // peut toujours le refermer — on ne force qu'au front montant)
  if (s.running && !_wasRunning)
    document.getElementById('sec_log').open = true;
  _wasRunning = s.running;
  const el = document.getElementById('status');
  const last = s.last_run ? new Date(s.last_run*1000).toLocaleString('fr-FR') : 'jamais';
  const hb = document.getElementById('hbadge');
  hb.className = 'hbadge' + (s.running ? ' run' : s.last_error ? ' err' : '');
  hb.textContent = s.running ? '⏳ génération en cours'
    : s.last_error ? '⚠ erreur — voir journal'
    : s.slides.length + ' diapos · ' + last;
  hb.title = s.last_error || '';
  el.className = 'status ' + (s.running ? 'run' : s.last_error ? 'err' : 'ok');
  el.textContent = s.running ? '⏳ génération en cours…'
    : (s.last_error ? '⚠ '+s.last_error+' — ' : '') +
      s.slides.length+' diapos · dernière génération : '+last;
  document.getElementById('btn_run').disabled = s.running;
  document.getElementById('btn_run').textContent =
    s.running ? '⏳ génération…' : 'Générer maintenant';
  // tableau de bord : prochaine exécution + destinations actives
  const chip = (id, on, lbl) => {
    const c = document.getElementById(id);
    c.textContent = (on ? '● ' : '○ ') + lbl;
    c.classList.toggle('on', on);
  };
  chip('d_next', !!s.next_run, s.next_run
    ? 'prochaine génération ' +
      new Date(s.next_run * 1000).toLocaleString('fr-FR',
        {day:'2-digit', month:'2-digit', hour:'2-digit',
         minute:'2-digit'})
    : 'pas de génération planifiée');
  chip('d_ftp', !!s.settings.ftp_host,
    'FTP' + (s.settings.ftp_host ? ' ' + s.settings.ftp_host : ''));
  chip('d_smb', !!(s.settings.smb_host && s.settings.smb_share),
    'SMB' + (s.settings.smb_host ? ' ' + s.settings.smb_host : ''));
  chip('d_local', !!s.settings.local_dir,
    'copie' + (s.settings.local_dir ? ' ' + s.settings.local_dir : ''));
  chip('d_series', (s.series_options || []).length > 0,
    (s.series_options || []).length + ' série(s) suivie(s)');
  const logTxt = s.log.join('\n') || '—';
  if (logTxt !== _logTxt){
    _logTxt = logTxt;
    document.getElementById('log').textContent = logTxt;
  }
  const esc = t => t.replace(/&/g,'&amp;').replace(/</g,'&lt;')
                    .replace(/>/g,'&gt;');
  const meta = s.slide_meta || {};
  // la galerie n'est reconstruite que quand la liste change — sinon le
  // refresh de 3 s recrée les boutons ↻ en plein clic (double regen)
  const sp = s.slides_portrait || [];
  const gridSig = JSON.stringify(s.slides) + '|' +
    JSON.stringify(sp) + '|' + JSON.stringify(meta);
  if (gridSig !== _gridSig){
    const first = !_gridSig;
    _gridSig = gridSig;
    const cell = (n, sub) =>
      `<div class="cell"><a href="/slides/${sub||''}${n}" target="_blank">
        <img loading="lazy" src="/slides/${sub||''}${n}"></a>
       <div class="caption" title="${n}">${esc(meta[n] || prettyName(n))}</div>
       <div class="acts">
         <button data-regen="${n}"
           title="Re-rendre le PNG depuis le HTML">↻</button>
         <button data-del="${n}" title="Supprimer la diapo">✕</button>
       </div></div>`;
    document.getElementById('grid').innerHTML =
      s.slides.map(n => cell(n, 'events/')).join('') ||
      '<p class="empty">Aucune diapo — lancez ' +
      '« Générer maintenant » pour scraper le programme.</p>';
    document.getElementById('card_p').style.display =
      sp.length ? '' : 'none';
    document.getElementById('grid_p').innerHTML =
      sp.map(n => cell(n, 'portrait/')).join('');
    // la liste des événements reflète la dernière génération
    if (!first) todayEvents = [];
  }
  // tant qu'aucun événement n'a été chargé on réessaie à chaque
  // refresh — sinon la liste restait vide après la 1re génération
  // (le <option> placeholder faisait passer options.length à 1)
  if (!todayEvents.length) loadTodayEvents();
  // séries connues (series_map + tables par défaut) pour le choix
  // manuel quand l'événement n'est pas dans la liste
  const ssel = document.getElementById('t_series_sel');
  // reconstruit si les séries suivies ont changé (réglages modifiés
  // entre deux refresh) — la sélection courante est préservée
  const sig = JSON.stringify(s.series_options || []);
  if (ssel && sig !== ssel.dataset.sig){
    ssel.dataset.sig = sig;
    const cur = ssel.value;
    ssel.innerHTML = '<option value="">— aucune —</option>';
    (s.series_options || []).forEach(l => {
      const o = document.createElement('option');
      o.value = l; o.textContent = l;
      ssel.appendChild(o);
    });
    if (cur) ssel.value = cur;
  }
  // l'aperçu reste si un live-preview srcdoc est affiché, même quand
  // le fichier ouvert n'existe pas encore sur le disque
  fetch('/today/' + todayFile + '.html', {method:'HEAD'})
    .then(r => showTodayTools(r.ok || !!t_frame().srcdoc))
    .catch(() => {});
  refreshQrTab();
  refreshTodayGallery();
}
// slide-AAAA-MM-JJ-HHhMM-slug.png → "04/10 · 16h00 · le cueilleur de moire"
function prettyName(n){
  const m = n.match(/^slide-\d{4}-(\d{2})-(\d{2})-(\d{2})h(\d{2})-(.+)\.png$/);
  if (!m) return n;
  return `${m[2]}/${m[1]} · ${m[3]}h${m[4]} · ${m[5].replace(/-/g,' ')}`;
}
async function run(){
  try { await api('/api/run',{method:'POST'}); } catch(e){}
  refresh();
}

// actions galerie (délégation — les boutons sont recréés au refresh)
document.addEventListener('click', async ev => {
  const regen = ev.target.closest('[data-regen]');
  const del = ev.target.closest('[data-del]');
  if (regen) {
    regen.disabled = true; regen.textContent = '…';
    try {
      const r = await api(
        `/api/slides/${regen.dataset.regen}/regen`, {method:'POST'});
      if (r.error) toast('Régénération : ' + r.error, false);
    } catch(e){ toast('Régénération : ' + e, false); }
    refresh();
  } else if (del) {
    if (!await askConfirm(`Supprimer ${del.dataset.del} ?\n` +
        'PNG + HTML, paysage et portrait — elle reviendra à la ' +
        'prochaine génération si l\'événement est toujours au ' +
        'programme.')) return;
    del.disabled = true;
    let r;
    try {
      r = await api(`/api/slides/${del.dataset.del}`,
                    {method:'DELETE'});
    } catch(e){ r = {error: String(e)}; del.disabled = false; }
    if (r.error) toast('Suppression : ' + r.error, false);
    refresh();
  }
});

// ——— diapo du jour ———
const BG_CHOICES = [
  ['#141414','Encre'],['#302f2e','Anthracite'],['#363129','Jaune nuit'],
  ['#2b2e2c','Vert nuit'],['#312a28','Terre nuit'],['#313134','Bleu nuit'],
  ['#3d1813','Rouge nuit'],['#16203f','Marine (séries)']];
let todayBg = BG_CHOICES[0][0];
// le fond marine posé automatiquement quand une série est choisie est
// défait si l'événement/série suivant n'en a pas — un choix manuel
// de l'utilisateur n'est jamais écrasé
let bgAuto = false;
// puits « couleur libre » — input color natif masqué, ouvert par la
// pastille « + » ; un choix hors palette est un choix manuel comme
// les autres (bgAuto ne l'écrase pas)
const _bgPicker = document.createElement('input');
_bgPicker.type = 'color';
_bgPicker.style.cssText = 'position:absolute;width:0;height:0;' +
  'opacity:0;pointer-events:none';
_bgPicker.oninput = () => { todayBg = _bgPicker.value; bgAuto = false;
  buildBgPalette(); liveTodayPreview(); };
// hors de #t_bg : buildBgPalette vide le conteneur à chaque rebuild —
// détacher l'input pendant que son colorpicker est ouvert le casse
document.body.appendChild(_bgPicker);
function buildBgPalette(){
  const box = document.getElementById('t_bg');
  box.innerHTML = '';
  BG_CHOICES.forEach(([v,name]) => {
    const b = document.createElement('button');
    b.type = 'button'; b.title = name;
    b.style.cssText = 'width:42px;height:42px;border-radius:50%;' +
      'cursor:pointer;padding:0;background:'+v+';border:3px solid ' +
      (v===todayBg ? '#f6e3bb' : 'rgba(239,234,230,.15)') +
      ';box-shadow:' + (v===todayBg ? '0 0 0 2px #f6e3bb' : 'none');
    b.onclick = () => { todayBg = v; bgAuto = false;
      buildBgPalette(); liveTodayPreview(); };
    box.appendChild(b);
  });
  // la pastille libre porte la couleur courante quand elle ne vient
  // pas de la palette — sinon un « + » qui ouvre le colorpicker
  const custom = !BG_CHOICES.some(([v]) => v === todayBg);
  const b = document.createElement('button');
  b.type = 'button'; b.title = 'Couleur libre…';
  b.style.cssText = 'width:42px;height:42px;border-radius:50%;' +
    'cursor:pointer;padding:0;color:#bfbbb8;font-size:22px;' +
    'line-height:1;background:' +
    (custom ? todayBg : 'rgba(239,234,230,.07)') +
    ';border:3px solid ' +
    (custom ? '#f6e3bb' : 'rgba(239,234,230,.15)') +
    ';box-shadow:' + (custom ? '0 0 0 2px #f6e3bb' : 'none');
  b.textContent = custom ? '' : '+';
  b.onclick = () => _bgPicker.click();
  box.appendChild(b);
  _bgPicker.value = todayBg;
}
buildBgPalette();
// série effective : celle de l'événement choisi, sinon la série choisie
// manuellement (événement hors liste — généré entre deux runs)
function effectiveSeries(){
  const ev = todayEvents.find(e => e.i == t_ev.value) || {};
  return ev.series || document.getElementById('t_series_sel').value;
}
function refreshSeriesBadge(){
  const s = effectiveSeries();
  document.getElementById('t_series').textContent =
    s ? 'Série : '+s+' — modèle com appliqué' : '';
}
let todayEvents = [];
// position d'un événement par rapport à aujourd'hui, d'après le spec
// Date « JJ/MM/AA … » ou « Du JJ/MM/AA au JJ/MM/AA » → today|up|past
function evDay(d){
  d = d || '';
  const t = new Date();
  const iso = t.getFullYear() + '-' +
    String(t.getMonth()+1).padStart(2,'0') + '-' +
    String(t.getDate()).padStart(2,'0');
  const r = d.match(
    /(\d{2})\/(\d{2})\/(\d{2})\s*au\s*(\d{2})\/(\d{2})\/(\d{2})/);
  if (r){
    const a = `20${r[3]}-${r[2]}-${r[1]}`, b = `20${r[6]}-${r[5]}-${r[4]}`;
    return a <= iso && iso <= b ? 'today' : iso < a ? 'up' : 'past';
  }
  const m = d.match(/(\d{2})\/(\d{2})\/(\d{2})/);
  if (!m) return 'up';
  const a = `20${m[3]}-${m[2]}-${m[1]}`;
  return a === iso ? 'today' : a > iso ? 'up' : 'past';
}
async function loadTodayEvents(){
  try {
    todayEvents = await api('/api/today/events');
  } catch(e){ return; }
  const sel = document.getElementById('t_ev');
  // restauration par identité (date|titre), pas par index : une
  // régénération peut réordonner la liste
  const prevKey = sel.selectedIndex >= 0
    ? (sel.options[sel.selectedIndex].dataset.k || '') : '';
  sel.innerHTML = '';
  const ph = document.createElement('option');
  ph.value = '';
  ph.textContent = todayEvents.length
    ? '— choisir un événement —'
    : '— aucun événement (lancez une génération) —';
  sel.appendChild(ph);
  const groups = [
    ['Aujourd\u2019hui', todayEvents.filter(e => evDay(e.date) === 'today')],
    ['À venir', todayEvents.filter(e => evDay(e.date) === 'up')],
    ['Passés', todayEvents.filter(e => evDay(e.date) === 'past')],
  ];
  for (const [label, evs] of groups){
    if (!evs.length) continue;
    const g = document.createElement('optgroup');
    g.label = label;
    for (const e of evs){
      const o = document.createElement('option');
      o.value = e.i;
      o.dataset.k = (e.date || '') + '|' + (e.title || '');
      o.textContent = [e.date, e.tag, e.title]
        .filter(Boolean).join(' · ');
      g.appendChild(o);
    }
    sel.appendChild(g);
  }
  if (prevKey){
    const m = [...sel.options].find(o => o.dataset.k === prevKey);
    sel.value = m ? m.value : '';
  }
  // sélection restaurée : le badge série reflète le choix d'emblée
  refreshSeriesBadge();
}
// échappement pour interpolation dans innerHTML (attribut entre
// guillemets) — les données viennent du scraping, pas de confiance
const _escAttr = s => String(s).replace(/&/g,'&amp;')
  .replace(/"/g,'&quot;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
function addSpeaker(name, qual){
  const d = document.createElement('div');
  d.className = 'row';
  d.innerHTML =
    `<input class="spk_name" placeholder="Nom Prénom" style="width:230px"
      value="${_escAttr(name)}">
     <input class="spk_qual" placeholder="Qualité (fonction, affiliation…)"
      style="flex:1" value="${_escAttr(qual)}">
     <button class="ghost" style="padding:6px 12px"
      onclick="this.parentNode.remove()">×</button>`;
  document.getElementById('t_speakers').appendChild(d);
}
// sélection précédente — à restaurer si l'utilisateur annule un
// changement d'événement qui perdrait des retouches
let _lastEvSel = '';
async function prefillToday(){
  const sel = document.getElementById('t_ev');
  const i = sel.value;
  if (i === ''){ _lastEvSel = i; return; }
  if ((previewDirty || srcDirty) &&
      !await askConfirm('Des retouches ne sont pas enregistrées — ' +
          'choisir un autre événement les abandonne. Continuer ?')){
    sel.value = _lastEvSel;
    return;
  }
  _lastEvSel = i;
  let e;
  try { e = await api('/api/today/event/'+i); }
  catch(err){ return; }          // index périmé après régénération
  if (e.error) return;
  // la série de l'événement l'emporte sur le choix manuel
  if (e.series) document.getElementById('t_series_sel').value = '';
  refreshSeriesBadge();
  if (e.series) { todayBg = '#16203f'; bgAuto = true; buildBgPalette(); }
  else if (bgAuto) {
    todayBg = BG_CHOICES[0][0]; bgAuto = false; buildBgPalette();
  }
  // nouvel événement = nouvelle session d'édition : l'aperçu repart
  // des champs — choisir un événement est le geste explicite qui fait
  // quitter la diapo existante ouverte dans l'éditeur
  previewDirty = false; srcDirty = false; editingFile = null;
  document.getElementById('t_title').value = e.title || '';
  document.getElementById('t_sub').value = '';
  document.getElementById('t_mod').value = e.moderator || '';
  document.getElementById('t_note').value = e.note || '';
  document.getElementById('t_access').value = e.access || '';
  document.getElementById('t_access_hint').textContent =
    (e.access_venue||[]).length
      ? 'Sur place : '+e.access_venue.join(' · ') : '';
  document.getElementById('t_speakers').innerHTML = '';
  (e.speakers||[]).forEach(s => addSpeaker(s.name||'', s.quality||''));
  if (!(e.speakers||[]).length) addSpeaker('','');
  document.getElementById('t_desc').textContent =
    e.desc_long || e.desc || '—';
  liveTodayPreview();
}
// champs du formulaire → payload commun (générer / live-preview)
function collectToday(){
  const ev = todayEvents.find(e => e.i == t_ev.value) || {};
  const speakers = [...document.querySelectorAll('#t_speakers .row')]
    .map(r => ({name: r.querySelector('.spk_name').value,
                quality: r.querySelector('.spk_qual').value}))
    .filter(s => s.name.trim());
  return {title:t_title.value, subtitle:t_sub.value,
    moderator:t_mod.value, speakers, note:t_note.value,
    access:t_access.value,
    tag:ev.tag||'', color:ev.color||null, bg:todayBg,
    // spec Date de l'événement : base du nommage slide-* côté serveur
    date:ev.date||'',
    series:ev.series||document.getElementById('t_series_sel').value};
}
// live-preview : HTML généré côté serveur injecté dans l'iframe (srcdoc)
// — rien n'est écrit, rendu ou poussé avant « Générer »
// previewDirty : l'utilisateur a retouché l'aperçu (contentEditable /
// barre de formatage) sans enregistrer — le live-preview ne doit pas
// écraser ces retouches, il suspend juste sa mise à jour
// srcDirty : le textarea « Source HTML » diffère du fichier sur disque
let previewDirty = false, srcDirty = false;
// l'aperçu a deux rôles exclusifs : brouillon des champs (srcdoc) ou
// éditeur d'un fichier today/ existant. editingFile = stem du fichier
// affiché, null en mode brouillon. Une diapo ouverte depuis la
// galerie n'est jamais remplacée par les champs — seule celle qui
// vient d'être générée depuis ces mêmes champs (lastGenStem) suit
// encore le formulaire
let editingFile = null, lastGenStem = null;
// zones éditables : data-ed marque les textes retouchables dans les
// templates (titre, sous-titre, noms/qualités, pied de page, phrase
// QR). Le sélecteur de repli couvre les diapos générées avant le
// marquage — mêmes zones, sans l'attribut
const _ED_SEL = '[data-ed]';
const _ED_SEL_LEGACY = 'h1,.subtitle,.speaker .name,.speaker .qual,' +
  '.mod-line,.note-line,.access-line,.qr-text';
function _dirtyEdit(){
  previewDirty = true;
  document.getElementById('t_gen').textContent =
    'aperçu : retouches en cours — « Enregistrer les retouches » ' +
    'pour publier';
}
function armPreviewEdit(){
  const d = t_frame().contentDocument;
  if (!d || !d.body) return;
  // sans styleWithCSS, Chromium produit <font>/<b> présentationnels
  // au lieu de styles inline — HTML sauvegardé sale
  try { d.execCommand('styleWithCSS', false, true); } catch(e){}
  // édition bornée aux zones de texte : pastille, filigranes, filets,
  // images QR/logos restent intouchables — un Ctrl+A/Suppr ne peut
  // pas vider la diapo ni casser la charpente du layout
  if (!d.getElementById('edui')){
    const st = d.createElement('style');
    st.id = 'edui';
    st.textContent =
      '[data-ed],[data-edl]{caret-color:#e3c2b7;outline-offset:3px;' +
      'border-radius:4px}' +
      '[data-ed]:hover,[data-edl]:hover{' +
      'outline:1.5px dashed rgba(227,194,183,.55)}' +
      '[data-ed]:focus,[data-edl]:focus{' +
      'outline:1.5px solid rgba(227,194,183,.95)}';
    d.head.appendChild(st);
  }
  const zones = d.querySelectorAll(_ED_SEL);
  (zones.length ? zones : d.querySelectorAll(_ED_SEL_LEGACY))
    .forEach(z => {
      if (!z.hasAttribute('data-ed')) z.setAttribute('data-edl', '');
      z.contentEditable = 'true';
      // collage/dépot : texte brut uniquement — sinon un copié
      // Word/web injecte fontes, couleurs, liens et images distantes
      // dans la diapo
      z.addEventListener('paste', e => {
        e.preventDefault();
        const t = e.clipboardData && e.clipboardData.getData('text/plain');
        if (t) try { d.execCommand('insertText', false, t); } catch(e){}
      });
      z.addEventListener('drop', e => e.preventDefault());
    });
  d.body.addEventListener('input', _dirtyEdit);
}
let _prevTimer = null;
function liveTodayPreview(){
  clearTimeout(_prevTimer);
  _prevTimer = setTimeout(async () => {
    if (todaySrcMode) return;
    // une génération est en cours : l'aperçu n'écrase pas son statut
    if (document.getElementById('t_genbtn').disabled) return;
    if (previewDirty){
      document.getElementById('t_gen').textContent =
        'aperçu : retouches en cours — « Enregistrer les retouches » ' +
        'pour publier';
      return;
    }
    // une diapo existante est ouverte dans l'éditeur : les champs
    // décrivent la prochaine génération, pas ce fichier — sinon un
    // formulaire rempli d'un autre événement écraserait l'aperçu (et
    // « Enregistrer » écrirait ces données dans le mauvais fichier)
    if (editingFile && todayBase() !== lastGenStem){
      document.getElementById('t_gen').textContent =
        '« ' + editingFile + ' » ouverte — les champs décrivent la ' +
        'prochaine génération, pas cette diapo';
      return;
    }
    const d = collectToday();
    if (!d.title.trim()) return;
    let r;
    try {
      r = await api('/api/today/preview',{method:'POST', body:d});
    } catch(e){ return; }
    if (!r.ok) return;
    // la génération a pu démarrer pendant le fetch
    if (document.getElementById('t_genbtn').disabled) return;
    const f = t_frame();
    if (r.html === f.dataset.lastHtml) return;  // pas de reload si identique
    f.dataset.lastHtml = r.html;
    const p = document.getElementById('t_prev');
    if (p.style.display === 'none'){
      p.dataset.loaded = '1';   // srcdoc prime : pas de chargement fichier
      showTodayTools(true);
    }
    p.style.opacity = '0';      // fondu plutôt que flash noir au rechargement
    f.onload = () => {
      p.style.opacity = '1';    // d'abord réafficher : une erreur dans
      armPreviewEdit();         // armPreviewEdit ne laisse pas l'aperçu noir
    };
    editingFile = null;   // l'aperçu n'est plus le fichier disque
    f.removeAttribute('src');
    f.srcdoc = r.html;
    // filet de sécurité : si l'événement load du srcdoc ne tire pas
    // (navigation src→srcdoc dans certains navigateurs), l'aperçu ne
    // reste pas figé à opacity:0 — il a son contenu, il doit se voir
    setTimeout(() => { p.style.opacity = '1'; }, 1500);
    // la srcdoc affichée n'est pas le fichier poussé : le statut le dit
    document.getElementById('t_gen').textContent =
      'aperçu — non envoyée';
  }, 700);
}
// « change » seulement : la preview se rafraîchit quand on quitte le
// champ (pas à chaque frappe — change se déclenche au blur)
['t_ev','t_title','t_sub','t_mod','t_note','t_access'].forEach(id =>
  document.getElementById(id)
    .addEventListener('change', liveTodayPreview));
document.getElementById('t_speakers')
  .addEventListener('change', liveTodayPreview);
// série choisie à la main (événement hors liste) : badge, fond marine
// et live-preview — n'a d'effet que si l'événement choisi n'a pas
// déjà une série (l'événement l'emporte)
document.getElementById('t_series_sel')
  .addEventListener('change', () => {
    const ev = todayEvents.find(e => e.i == t_ev.value) || {};
    if (!ev.series){
      const v = document.getElementById('t_series_sel').value;
      if (v){ todayBg = '#16203f'; bgAuto = true; }
      else if (bgAuto){ todayBg = BG_CHOICES[0][0]; bgAuto = false; }
      buildBgPalette();
    }
    refreshSeriesBadge();
    liveTodayPreview();
  });
async function genToday(){
  // régénérer recrée une diapo propre depuis les champs : des
  // retouches en cours (aperçu ou source) seraient perdues
  if ((previewDirty || srcDirty) &&
      !await askConfirm('Des retouches ne sont pas enregistrées — ' +
                        'régénérer depuis les champs les abandonne. ' +
                        'Continuer ?'))
    return;
  const btn = document.getElementById('t_genbtn');
  const el = document.getElementById('t_gen');
  btn.disabled = true;
  // un aperçu debouncé ne doit pas réafficher « non envoyée » après
  // une génération réussie
  clearTimeout(_prevTimer);
  el.textContent = 'génération…';
  let r;
  try {
    r = await api('/api/today',{method:'POST', body:collectToday()});
  } catch(e){ r = {error: String(e)}; }
  finally {
    btn.disabled = false;
  }
  el.textContent = r.ok ? 'générée ✓ envoyée sur les partages'
    : 'échec : '+(r.errors||[r.error||'erreur']).join(' ; ');
  if (r.ok){
    // le fichier disque est la nouvelle référence — la diapo
    // générée s'ouvre dans l'éditeur (fichier nommé, pas index) ;
    // les champs la décrivent encore : leurs retouches peuvent la
    // prévisualiser
    previewDirty = false; srcDirty = false;
    lastGenStem = r.stem || 'index';
    document.getElementById('t_prev').dataset.loaded = '1';
    await setTodayBase(lastGenStem);
  }
}

// ——— aperçu + retouche WYSIWYG de la diapo du jour ———
// L'aperçu iframe (same-origin) passe en contentEditable : les textes
// s'éditent en place. « Source HTML » expose le code brut à la place.
function t_frame(){ return document.getElementById('t_frame'); }
// barre de formatage : mousedown empêché pour préserver la sélection
// dans l'iframe (sinon le clic sur un bouton la perd)
function fmt(cmd, val){
  const w = t_frame().contentWindow;
  w.focus();
  // pas de previewDirty ici : l'événement input le pose si la commande
  // a réellement modifié le document — un clic sans sélection ne doit
  // pas salir la diapo
  w.document.execCommand(cmd, false, val || null);
}
// taille relative : ±10 % sur la zone éditable sous le curseur (le
// « texte » que voit l'utilisateur), pas un span autour de la
// sélection — évite les spans imbriqués et les structures découpées
function fontSizeStep(dir){
  const w = t_frame().contentWindow;
  const sel = w.getSelection();
  const node = sel && sel.anchorNode;
  const el = node &&
    (node.nodeType === 3 ? node.parentElement : node);
  const z = el && el.closest('[data-ed],[data-edl]');
  if (!z) return;
  const cur = parseFloat(w.getComputedStyle(z).fontSize) || 32;
  z.style.fontSize =
    Math.max(8, Math.round(cur * (dir > 0 ? 1.1 : 0.9))) + 'px';
  _dirtyEdit();
}
document.querySelectorAll('#t_fmt button').forEach(b => {
  b.addEventListener('mousedown', e => e.preventDefault());
  b.addEventListener('click', () => {
    if (b.dataset.cmd) fmt(b.dataset.cmd);
    else if (b.dataset.size)
      fontSizeStep(b.dataset.size === 'up' ? 1 : -1);
    else if (b.dataset.color) fmt('foreColor', b.dataset.color);
  });
});
function showTodayTools(on){
  ['t_savebtn','t_srcbtn','t_full','t_fmt','t_hint','t_delbtn']
    .forEach(id =>
    document.getElementById(id).style.display =
      on && !(id === 't_fmt' && todaySrcMode) ? '' : 'none');
  const p = document.getElementById('t_prev');
  // en mode source l'aperçu reste caché même si le refresh réaffiche
  // la boîte à outils
  p.style.display = on && !todaySrcMode ? '' : 'none';
  document.getElementById('t_empty').style.display =
    on ? 'none' : '';
  if (on){
    if (!p.dataset.loaded){
      p.dataset.loaded = '1';
      loadTodayPreview();
    }
    requestAnimationFrame(fitTodayPreview);
  }
  if (!on) delete p.dataset.loaded;
}
// today/ contient des diapos nommées par événement (slide-*.html,
// ordre alphabétique = chronologie) + leurs compagnons -qr (slide
// série). todayFile = stem du fichier ouvert dans l'éditeur ;
// todayBase() = sa diapo de base ; le compagnon QR de « index »
// garde le nom historique « qr ».
let todayFile = 'index';
function todayBase(){
  return todayFile === 'qr' ? 'index'
       : todayFile.endsWith('-qr') ? todayFile.slice(0, -3)
       : todayFile;
}
function qrStem(base){ return base === 'index' ? 'qr' : base + '-qr'; }
// f = 'index' (diapo) ou 'qr' (compagnon série de la diapo ouverte)
async function setTodayFile(f){
  const target = f === 'qr' ? qrStem(todayBase()) : todayBase();
  if (target !== todayFile && (previewDirty || srcDirty) &&
      !await askConfirm('Des retouches ne sont pas enregistrées — ' +
                        'changer de diapo les abandonne. Continuer ?'))
    return;
  previewDirty = false; srcDirty = false;
  todayFile = target;
  document.getElementById('tf_index').classList.toggle('on', f==='index');
  document.getElementById('tf_qr').classList.toggle('on', f==='qr');
  document.getElementById('t_full').href = '/today/' + target + '.html';
  if (todaySrcMode) await toggleTodaySrc();
  loadTodayPreview();
}
// ouvre une diapo nommée dans l'éditeur (galerie ✎ ou fin de
// génération) — même garde-fou que pour le changement diapo/QR
async function setTodayBase(stem){
  if (stem !== todayBase() && (previewDirty || srcDirty) &&
      !await askConfirm('Des retouches ne sont pas enregistrées — ' +
                        'changer de diapo les abandonne. Continuer ?'))
    return;
  previewDirty = false; srcDirty = false;
  todayFile = stem;
  document.getElementById('tf_index').classList.add('on');
  document.getElementById('tf_qr').classList.remove('on');
  document.getElementById('t_full').href = '/today/' + stem + '.html';
  if (todaySrcMode) await toggleTodaySrc();
  showTodayTools(true);
  loadTodayPreview();
  refreshQrTab();
  _tgalSig = ''; refreshTodayGallery();   // resurligne la diapo ouverte
}
function refreshQrTab(){
  fetch('/today/' + qrStem(todayBase()) + '.html', {method:'HEAD'})
    .then(r => {
      document.getElementById('t_files').style.display =
        r.ok ? '' : 'none';
    }).catch(() => {});
}
// ——— galerie des diapos du jour (dossier today/) ———
let _tgalSig = '';
async function refreshTodayGallery(){
  let j;
  try { j = await api('/api/today/files'); } catch(e){ return; }
  const files = j.files || [];
  // mtime dans la signature : un re-rendu (↻/enregistrer) change la
  // vignette et force le rebuild — le ?t= casse le cache navigateur
  const sig = JSON.stringify(files) + '|' + todayFile;
  if (sig === _tgalSig) return;
  _tgalSig = sig;
  const esc = s => String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;')
                            .replace(/>/g,'&gt;');
  document.getElementById('t_grid').innerHTML = files.map(f =>
    `<div class="cell${f.stem === todayBase() ? ' on' : ''}">
      <a href="/today/${f.stem}.html" target="_blank">
        <img loading="lazy" src="/slides/today/${f.stem}.png?t=${f.mtime}"></a>
      <div class="caption" title="${f.stem}.png">${esc(
        prettyName(f.stem + '.png'))}${f.has_qr ? ' · QR' : ''}</div>
      <div class="acts">
        <button data-tedit="${f.stem}" title="Éditer dans l'aperçu">✎</button>
        <button data-tregen="${f.stem}"
          title="Re-rendre le PNG depuis le HTML">↻</button>
        <button data-tdel="${f.stem}" title="Supprimer la diapo">✕</button>
      </div></div>`).join('') ||
    '<p class="empty">Aucune diapo du jour — « Générer et envoyer » ' +
    'en écrit une nommée d\'après l\'événement.</p>';
}
document.getElementById('t_grid').addEventListener('click', async e => {
  const b = e.target.closest('button');
  if (!b) return;
  if (b.dataset.tedit) await setTodayBase(b.dataset.tedit);
  else if (b.dataset.tregen){
    b.disabled = true;
    const stem = b.dataset.tregen;
    let r;
    try { r = await api('/api/today/' + stem + '/regen',
                        {method:'POST'}); }
    catch(err){ r = {error: String(err)}; }
    b.disabled = false;
    if (r && !r.ok) toast('Re-rendu : ' + (r.error || '?'), false);
    _tgalSig = ''; refreshTodayGallery();
    if (stem === todayBase()) loadTodayPreview();
  }
  else if (b.dataset.tdel) await delTodayStem(b.dataset.tdel);
});
async function delTodayStem(stem){
  if (!await askConfirm('Supprimer « ' + stem + ' » ?\nSes fichiers ' +
      'sont supprimés en local puis sur les partages à la synchro.'))
    return;
  let r;
  try { r = await api('/api/today/' + stem, {method:'DELETE'}); }
  catch(e){ r = {error: String(e)}; }
  if (!r.ok){
    toast('Suppression : ' + (r.error || '?'), false);
    return;
  }
  if (stem === todayBase() || qrStem(todayBase()) === stem){
    todayFile = 'index';          // la diapo ouverte vient de partir
    editingFile = null;
    showTodayTools(false);
  }
  _tgalSig = ''; refreshTodayGallery();
}
// l'aperçu remplit la colonne : la diapo fait 1920×1080 fixe, on adapte
// l'échelle à la largeur dispo (le conteneur garde le ratio 16/9) —
// le zoom « Ajuster » alterne avec des échelles fixes qui rendent
// l'aperçu scrollable pour éditer à taille lisible
function fitTodayPreview(){
  const p = document.getElementById('t_prev');
  if (!p || p.style.display === 'none' || !p.clientWidth) return;
  const z = (document.getElementById('t_zoom') || {}).value || 'fit';
  const s = z === 'fit' ? p.clientWidth / 1920 : +z;
  t_frame().style.transform = 'scale(' + s + ')';
  // hors ajustement : la diapo dépasse — le conteneur devient scrollable
  const fit = z === 'fit';
  p.style.aspectRatio = fit ? '16/9' : '';
  p.style.overflow = fit ? 'hidden' : 'auto';
  p.style.height = fit ? '' : '420px';
}
// getElementById peut renvoyer null si le navigateur sert un
// webui.html périmé depuis son cache — un TypeError ici arrêterait
// toute la suite du script
const _zoomSel = document.getElementById('t_zoom');
if (_zoomSel) _zoomSel.addEventListener('change', fitTodayPreview);
window.addEventListener('resize', fitTodayPreview);
// quitter la page avec des retouches non enregistrées : le navigateur
// demande confirmation plutôt que de les perdre silencieusement
window.addEventListener('beforeunload', e => {
  if (previewDirty || srcDirty){
    e.preventDefault();
    e.returnValue = '';
  }
});
function loadTodayPreview(){
  const f = t_frame();
  previewDirty = false;
  editingFile = todayFile;      // l'aperçu redevient le fichier disque
  // un éventuel fondu srcdoc interrompu ne doit pas laisser le
  // chargement fichier invisible
  document.getElementById('t_prev').style.opacity = '1';
  delete f.dataset.lastHtml;    // la source redevient le fichier disque
  // cache-bust : index.html vient d'être réécrit
  f.onload = armPreviewEdit;
  f.removeAttribute('srcdoc');   // srcdoc primerait sur src sinon
  f.src = '/today/' + todayFile + '.html?t=' + Date.now();
  // recharge aussi la source pour rester sync si on bascule
  api('/api/today/html?f=' + todayFile).then(j => {
    if (j.ok){
      document.getElementById('t_html').value = j.html;
      srcDirty = false;
      syncHl();
    }
  }).catch(() => {});
}
// sérialise l'aperçu pour l'écriture disque : clone du document —
// les artefacts d'édition (contenteditable, style des contours
// injecté dans <head>) ne partent pas vers les partages
function serializePreview(){
  const d = t_frame().contentDocument;
  if (!d || !d.documentElement) return null;
  const c = d.documentElement.cloneNode(true);
  const ui = c.querySelector('#edui');
  if (ui) ui.remove();
  c.querySelectorAll('[contenteditable],[data-edl]')
    .forEach(z => {
      z.removeAttribute('contenteditable');
      // zone marquée à la volée (diapo d'avant data-ed) : le marquage
      // devient définitif dans le fichier sauvegardé
      if (z.hasAttribute('data-edl')){
        z.setAttribute('data-ed', '');
        z.removeAttribute('data-edl');
      }
    });
  return '<!DOCTYPE html>\n' + c.outerHTML;
}
// ——— éditeur source embarqué : textarea transparent sur <pre> coloré ———
function hlHtml(src){
  const esc = src.replace(/&/g,'&amp;').replace(/</g,'&lt;')
                 .replace(/>/g,'&gt;');
  return esc
    .replace(/(&lt;!--[\s\S]*?--&gt;)/g, '<span class="cm">$1</span>')
    .replace(/(&lt;!doctype[^&]*?&gt;)/gi, '<span class="dt">$1</span>')
    .replace(/(&lt;\/?)([\w-]+)((?:(?!&gt;)[\s\S])*?)(\/?&gt;)/g,
      (m, o, t, a, c) =>
        `<span class="tg">${o}${t}</span>` +
        a.replace(/([\w.-]+)(=)("[^"]*")?/g,
          (mm, n, e, v) => `<span class="at">${n}</span>${e}` +
            (v ? `<span class="st">${v}</span>` : '')) +
        `<span class="tg">${c}</span>`);
}
function syncHl(){
  const ta = document.getElementById('t_html');
  document.getElementById('t_hlcode').innerHTML = hlHtml(ta.value) + '\n';
  const hl = document.getElementById('t_hl');
  hl.scrollTop = ta.scrollTop;
  hl.scrollLeft = ta.scrollLeft;
}
document.getElementById('t_html').addEventListener('input', () => {
  srcDirty = true; syncHl();
});
document.getElementById('t_html').addEventListener('scroll', syncHl);
let todaySrcMode = false;
async function toggleTodaySrc(){
  // entrer en mode source remplace le textarea par un snapshot de
  // l'aperçu — des modifs non enregistrées seraient perdues
  if (!todaySrcMode && srcDirty &&
      !await askConfirm('La source a été modifiée sans être ' +
          'enregistrée — la remplacer par le contenu de l\'aperçu ?'))
    return;
  todaySrcMode = !todaySrcMode;
  document.getElementById('t_prev').style.display =
    todaySrcMode ? 'none' : '';
  document.getElementById('t_fmt').style.display =
    todaySrcMode ? 'none' : '';
  document.getElementById('t_codebox').style.display =
    todaySrcMode ? '' : 'none';
  document.getElementById('t_srcbtn').textContent =
    todaySrcMode ? 'Aperçu éditable' : 'Source HTML';
  if (todaySrcMode){
    // snapshot de l'aperçu courant → la source reflète les retouches
    const h = serializePreview();
    if (h) document.getElementById('t_html').value = h;
    // les retouches vivent désormais dans le textarea — plus
    // « d'aperçu modifié » distinct à protéger
    previewDirty = false;
    srcDirty = false;
    syncHl();
  } else if (srcDirty){
    // quitter le mode source avec des modifs non enregistrées :
    // l'aperçu reste celui du fichier — on le signale
    document.getElementById('t_edit').textContent =
      'source modifiée — non enregistrée';
  }
}
async function saveTodayHtml(){
  const el = document.getElementById('t_edit');
  const btn = document.getElementById('t_savebtn');
  el.textContent = 'enregistrement…';
  btn.disabled = true;
  let h;
  if (todaySrcMode){
    h = document.getElementById('t_html').value;
  } else {
    if (!editingFile && !t_frame().srcdoc){
      el.textContent = 'aperçu vide — génère d\'abord la diapo';
      btn.disabled = false;
      return;
    }
    h = serializePreview();
    if (h === null){
      el.textContent = 'aperçu vide — génère d\'abord la diapo';
      btn.disabled = false;
      return;
    }
  }
  let f = todayFile;
  if (!editingFile){
    // brouillon (aperçu srcdoc) : la diapo décrite par les champs
    // n'a pas encore de fichier — on la génère pour connaître son
    // stem, sinon les retouches s'écriraient dans la diapo d'un
    // autre événement restée ouverte dans l'éditeur
    let g;
    try {
      g = await api('/api/today', {method:'POST', body:collectToday()});
    } catch(e){ g = {error: String(e)}; }
    if (!g || !g.ok){
      el.textContent = 'enregistrement : ' +
        ((g && g.errors) || [(g && g.error) || 'erreur']).join(' ; ');
      btn.disabled = false;
      return;
    }
    f = lastGenStem = g.stem || 'index';
    todayFile = f;
    document.getElementById('tf_index').classList.add('on');
    document.getElementById('tf_qr').classList.remove('on');
    document.getElementById('t_full').href = '/today/' + f + '.html';
  }
  let r;
  try {
    r = await api('/api/today/html?f=' + f,
      {method:'POST', body:{html:h}});
  } catch(e){ r = {error: String(e)}; }
  finally { btn.disabled = false; }
  el.textContent = r.ok ? 'enregistré ✓ PNG re-rendu, envoyé'
    : 'enregistrement : '+(r.errors||[r.error||'erreur']).join(' ; ');
  if (r.ok){
    // le fichier disque est la nouvelle référence — l'aperçu se
    // recharge même en mode source (sinon il afficherait la version
    // d'avant enregistrement en revenant à l'aperçu)
    previewDirty = false; srcDirty = false;
    loadTodayPreview();
    refreshQrTab();
    _tgalSig = ''; refreshTodayGallery();   // vignette re-rendue
  }
}
async function delToday(){
  const stem = todayBase();
  if (!await askConfirm('Retirer « ' + stem + ' » ?\nSes fichiers ' +
      'today/ sont supprimés en local puis sur les partages à la ' +
      'synchro.')) return;
  const btn = document.getElementById('t_delbtn');
  btn.disabled = true;
  let r;
  try { r = await api('/api/today/' + stem, {method:'DELETE'}); }
  catch(e){ r = {error: String(e)}; }
  finally { btn.disabled = false; }
  const el = document.getElementById('t_gen');
  el.textContent = r.ok ? 'retirée ✓' : 'retrait : ' + (r.error || '?');
  if (!r.ok) return;
  if (todaySrcMode) await toggleTodaySrc();  // ferme aussi le codebox
  previewDirty = false; srcDirty = false;
  const f = t_frame();
  f.removeAttribute('src'); f.removeAttribute('srcdoc');
  // sinon un futur live-preview au HTML identique serait sauté
  delete f.dataset.lastHtml;
  todayFile = 'index';
  editingFile = null;
  document.getElementById('tf_index').classList.add('on');
  document.getElementById('tf_qr').classList.remove('on');
  showTodayTools(false);
  _tgalSig = ''; refreshTodayGallery();
}
function flashSaved(ok, err){
  const el = document.getElementById('saved');
  el.textContent = ok ? 'enregistré ✓' : 'échec : ' + (err || '?');
  setTimeout(()=>el.textContent='',2500);
}
// champ numérique vide → undefined → la clé n'est pas envoyée et le
// serveur garde l'ancienne valeur (évite d'écraser par 0/NaN)
const num = id => {
  const v = document.getElementById(id).value.trim();
  return v === '' ? undefined : +v;
};
async function save(){
  let r;
  try {
    r = await api('/api/settings',{method:'POST', body:{
      interval_min:num('interval'), sched_times:sched_times.value,
      max_events:num('maxev'),
      data_source:data_source.value, oa_agenda:oa_agenda.value,
      oa_api_key:oa_api_key.value,
      gen_categories:gen_categories.value,
      next_label:next_label.value, series_map:series_map.value,
      specs_show:specs_show.value, spec_drops:spec_drops.value,
      spec_overrides:spec_over.value,
      resolution:res.value,
      gen_landscape:gen_ls.checked?1:0, gen_portrait:gen_pt.checked?1:0,
      ftp_host:ftp_host.value, ftp_port:num('ftp_port'),
      ftp_path:ftp_path.value, ftp_user:ftp_user.value,
      ftp_pass:ftp_pass.value, ftp_tls:ftp_tls.checked?1:0,
      ftp_send_landscape:ftp_ls.checked?1:0,
      ftp_send_portrait:ftp_pt.checked?1:0,
      smb_host:smb_host.value, smb_share:smb_share.value,
      smb_path:smb_path.value, smb_user:smb_user.value,
      smb_pass:smb_pass.value,
      smb_send_landscape:smb_ls.checked?1:0,
      smb_send_portrait:smb_pt.checked?1:0,
      out_dir:out_dir.value,
      local_dir:local_dir.value,
      ss_delay:num('ss_delay'), ss_transition:ss_transition.value,
      ss_tdur:num('ss_tdur'),
      ss_delay_p:num('ss_delay_p'),
      ss_transition_p:ss_transition_p.value,
      ss_tdur_p:num('ss_tdur_p')}});
  } catch(e){ r = {error: String(e)}; }
  const ok = r && r.ok !== false && !r.error;
  if (ok){ dirty.clear(); updSavebar(); }
  flashSaved(ok, r.error);
  return ok;
}
// les 6 réglages du player s'enregistrent seuls au change — SANS
// committer les autres champs dirty (un series_map à moitié saisi ne
// doit pas partir avec l'intervalle du slideshow)
async function saveSlideshow(){
  try {
    await api('/api/settings',{method:'POST', body:{
      ss_delay:num('ss_delay'), ss_transition:ss_transition.value,
      ss_tdur:num('ss_tdur'),
      ss_delay_p:num('ss_delay_p'),
      ss_transition_p:ss_transition_p.value,
      ss_tdur_p:num('ss_tdur_p')}});
    flashSaved(true);
  } catch(e){ flashSaved(false, e); }
}
async function testFtp(){
  if (!await save()) return;   // réglages non enregistrés : pas de test
  const btn = document.getElementById('ftp_testbtn');
  const el = document.getElementById('ftptest');
  btn.disabled = true;
  el.textContent = 'test…';
  let r;
  try { r = await api('/api/ftp/test',{method:'POST'}); }
  catch(e){ r = {error: String(e)}; }
  finally { btn.disabled = false; }
  el.textContent = r.ok ? 'connexion OK ✓' : 'échec : '+r.error;
}
async function testSmb(){
  if (!await save()) return;
  const btn = document.getElementById('smb_testbtn');
  const el = document.getElementById('smbtest');
  btn.disabled = true;
  el.textContent = 'test…';
  let r;
  try { r = await api('/api/smb/test',{method:'POST'}); }
  catch(e){ r = {error: String(e)}; }
  finally { btn.disabled = false; }
  el.textContent = r.ok ? 'connexion OK ✓' : 'échec : '+r.error;
}
refresh(); setInterval(refresh, 3000);
