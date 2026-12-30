'use strict';
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const el = (tagg, egenskaper = {}, ...barn) => { const e = Object.assign(document.createElement(tagg), egenskaper); e.append(...barn); return e; };
const text = (id, t) => { $('#' + id).textContent = t; };
const vanta = (sekunder) => new Promise((klar) => setTimeout(klar, sekunder * 1000));

const tal = (v, d = 0) => v == null ? '–' : v.toLocaleString('sv-SE', { minimumFractionDigits: d, maximumFractionDigits: d });
const matt = (v, enhet, d = 0) => v == null ? '–' : `${tal(v, d)} ${enhet}`;
const tid = (ts, timeStyle = 'short') => new Date(ts * 1000).toLocaleString('sv-SE', { dateStyle: 'short', timeStyle });
const tidsek = (ts) => tid(ts, 'medium');
const varaktighet = (s) => { const m = Math.round(s / 60); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`; };
const farsk = (ts) => ts && Date.now() / 1000 - ts < 900;      // den senaste kvarten

async function api(vag, metod = 'GET', data) {
  const o = metod === 'GET'
    ? { signal: AbortSignal.timeout(20000) }      // en hämtning som hänger sig, till exempel efter viloläge, får inte bli kvar
    : { method: metod, headers: { 'Content-Type': 'application/json', 'X-Pecron-Vakt': '1' }, body: JSON.stringify(data || {}) };
  let r;
  try { r = await fetch('/api/' + vag, o); } catch { throw new Error('Ingen kontakt med Pecron-vakten.'); }
  const j = await r.json().catch(() => ({}));
  if (r.status === 401) { visaDorr(); throw new Error('Logga in igen.'); }
  if (!r.ok) throw new Error(j.fel || 'Något gick fel.');
  return j;
}

/* ---------- inloggning ---------- */
let lage = {};
async function visaDorr() {
  lage = await (await fetch('/api/lage')).json();
  text('version', 'Version ' + lage.version);
  const inne = lage.lage === 'inne', skapa = lage.lage === 'skapa';
  $('#inne').hidden = !inne; $('#dorr').hidden = inne;
  if (inne) { rutt(); return; }
  sida = null;                                   // allt läses in på nytt efter nästa inloggning
  $('#dorrtext').textContent = skapa ? 'Välj ett lösenord för gränssnittet. Det ska ha minst 10 tecken.' : 'Logga in för att fortsätta.';
  $('#dorrigen').hidden = !skapa; $('#dorrlosen2').required = skapa;
  $('#dorrlosen').autocomplete = skapa ? 'new-password' : 'current-password';
  $('#dorrknapp').textContent = skapa ? 'Spara och fortsätt' : 'Logga in';
  $('#dorrlosen').focus();
}
$('#dorrform').addEventListener('submit', async (h) => {
  h.preventDefault();
  const l = $('#dorrlosen').value, skapa = lage.lage === 'skapa'; $('#dorrfel').textContent = '';
  if (skapa && l !== $('#dorrlosen2').value) { $('#dorrfel').textContent = 'Lösenorden är olika.'; return; }
  try { await api(skapa ? 'skapa' : 'login', 'POST', { losenord: l }); h.target.reset(); await visaDorr(); }
  catch (e) { $('#dorrfel').textContent = e.message; }
});

/* ---------- sidor ---------- */
const SIDOR = { oversikt: () => uppdatera(true), handelser: visaHandelser, installningar: visaInstallningar };
let sida = null;
function markera(lankar, hash) {
  $$(lankar).forEach((a) => a.hash === hash ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
}
function rutt() {
  if ($('#inne').hidden) return;
  let [ny, grupp] = location.hash.slice(1).split('/');
  if (!(ny in SIDOR)) ny = 'oversikt';
  if (!$(`[data-grupp="${CSS.escape(grupp || '')}"]`)) grupp = 'larm';
  for (const s in SIDOR) $('#' + s).hidden = s !== ny;
  $$('[data-grupp]').forEach((g) => { g.hidden = g.dataset.grupp !== grupp; });
  markera('#sidor a', '#' + ny); markera('#grupper a', '#installningar/' + grupp);
  // Byte av grupp läser inte in inställningarna på nytt. Då skulle det som är ifyllt men inte sparat försvinna.
  if (ny !== sida || ny !== 'installningar') SIDOR[ny]();
  sida = ny;
}
addEventListener('hashchange', () => { rutt(); scrollTo(0, 0); });

/* ---------- översikt ---------- */
const IKON = {
  ok: 'M5 12.5l4.5 4.5L19 7.5',
  laddar: 'M13 3L5 14h6l-1 7 8-11h-6z',
  varning: 'M12 4L2.5 20h19zM12 10v4.5M12 17.2v.1',
  vantar: 'M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M12 7.5V12l3 2',
};
const STATUS = {
  normal: ['ok', 'Allt normalt', 'god'],
  laddar: ['laddar', 'Laddar', 'god'],
  avbrott: ['varning', 'Går på batteri', 'kritisk'],
  'ingen-kontakt': ['varning', 'Ingen kontakt med Pecron', 'varning'],
  vantar: ['vantar', 'Väntar på första avläsningen', 'varning'],
  'ej-kopplad': ['vantar', 'Pecron är inte kopplad än', 'varning'],
};
let nuTs = null;                                 // tiden för den senaste avläsningen
async function visaNu() {
  let n; try { n = await api('nu'); } catch (e) { text('status', e.message); return; }
  nuTs = n.ts;
  const [ikon, status, s] = STATUS[n.status], m = n.matning || {};
  $('#statusikon path').setAttribute('d', IKON[ikon]); $('.status').dataset.s = s;
  text('status', status);
  text('avlast', n.ts ? `Avläst ${tidsek(n.ts)}` : '');
  document.title = (m.pct != null ? `${m.pct} % · ` : '') + 'Pecron-vakt';
  text('pct', tal(m.pct));
  $('#fyllning').style.transform = `translateX(${(m.pct || 0) - 100}%)`;
  visaMarken(n.nivaer);

  text('tidrubrik', (n.batteridrift ? 'Tid kvar' : 'Tid kvar vid strömavbrott') + ', med samma förbrukning som nu');
  for (const [id, h] of Object.entries(n.timmar_kvar)) text('kvar' + id, h == null ? '–' : h === 0 ? 'Nivån är nådd' : varaktighet(h * 3600));
  for (const [id, pa] of [['dator', n.datoravstangning], ['stang', n.avstangning]]) {
    text('niva' + id, ` vid ${n.nivaer[id]} %`);
    text('avst' + id, `Avstängningen är ${pa ? 'på' : 'av'}`);
  }
  text('nat', n.batteridrift == null ? 'Okänt' : n.batteridrift ? 'Nej' : 'Ja');
  text('ut', matt(m.ut, 'W')); text('inn', matt(m.inn, 'W'));
  text('volt', matt(m.volt, 'V', 1)); text('temp', matt(m.temp, '°C'));

  const saknas = [];
  if (n.status === 'ej-kopplad') saknas.push(['anslutningar', 'Koppla Pecron']);
  if (!n.larmvagar.telegram && !n.larmvagar.sms) saknas.push(['anslutningar', 'Lägg in Telegram eller 46elks. Annars kan inga larm skickas.']);
  if (n.avstangning && !farsk(n.skript)) saknas.push(['avstangning', 'Avstängningen är på, men skriptet i DSM har inte körts den senaste kvarten.']);
  $('#uppstart').hidden = !saknas.length;
  $('#uppstart').replaceChildren(el('h2', { textContent: 'Kvar att göra' }),
    el('ul', {}, ...saknas.map(([grupp, t]) => el('li', {}, el('a', { href: '#installningar/' + grupp, textContent: t })))));
}

let marken = '';                                 // det som är ritat, så att strecken bara läggs ut på nytt när något har ändrats
function visaMarken({ lag, dator, stang }) {
  const plats = $('#marken'), bredd = plats.clientWidth, nyckel = [lag, dator, stang, bredd].join();
  if (nyckel === marken || !bredd) return;
  marken = nyckel; plats.replaceChildren();
  const rader = [];                              // var den sista texten på varje rad slutar
  for (const [namn, niva] of [['Lågt', lag], ['Dator', dator], ['NAS', stang]].sort((a, b) => a[1] - b[1])) {
    const streck = el('i'), etikett = el('span', { textContent: `${namn} ${niva} %` });
    plats.append(streck, etikett);
    const x = bredd * niva / 100, b = etikett.offsetWidth, vanster = Math.min(Math.max(0, x - b / 2), bredd - b);
    let rad = rader.findIndex((slut) => vanster > slut + 12);
    if (rad < 0) rad = rader.length;             // nivåer som ligger tätt får texten under varandra
    rader[rad] = vanster + b;
    streck.style.left = x + 'px'; streck.style.height = `${rad * 20 + 20}px`;
    etikett.style.left = vanster + 'px'; etikett.style.top = `${rad * 20 + 8}px`;
  }
  plats.style.height = `${rader.length * 20 + 8}px`;
}

const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const GRAFER = [
  { rubrik: 'Batterinivå', enhet: '%', d: 0, serier: [['pct', 'Nivå', '--bla']], skala: () => [0, 100], stor: true },
  { rubrik: 'Effekt', enhet: 'W', d: 0, serier: [['ut', 'Ut', '--bla'], ['inn', 'In', '--orange']], noll: true, minst: 50 },
  { rubrik: 'Batterispänning', enhet: 'V', d: 1, serier: [['volt', 'Spänning', '--bla']], minst: 2 },
  { rubrik: 'Temperatur', enhet: '°C', d: 0, serier: [['temp', 'Batteriet', '--bla']], minst: 10 },
];
let dagar, ritade = [], hist = null, hamtning = 0, ritad = {};
async function visaGrafer() {
  const nr = ++hamtning, d = dagar, ts = nuTs; let h;
  try { h = await api('historik?dagar=' + d); } catch { return; }
  if (nr !== hamtning) return;
  hist = h;
  // Samma period: byt bara värdena, så att sidan inte hoppar och markören i grafen står kvar.
  if (ritad.dagar === d && ritad.antal > 2 && hist.ts.length > 2) ritade.forEach((u) => u.nyaVarden()); else rita();
  ritad = { dagar: d, ts, antal: hist.ts.length, nar: Date.now() }; tabell();
}
function rita() {
  ritade.forEach((u) => u.destroy()); ritade = [];
  const g = $('#grafer'); g.replaceChildren();
  $('#tomt').hidden = hist.ts.length > 0; if (!hist.ts.length) return;
  for (const def of GRAFER) graf(def, g);
}
function punkter(def) {
  const steg = hist.ts.length > 1 ? Math.min(...hist.ts.slice(1).map((t, i) => t - hist.ts[i])) : 60;
  const ts = [], index = [];                       // luckor i mätningen ska synas som luckor
  hist.ts.forEach((t, i) => { if (i && t - hist.ts[i - 1] > steg * 5) { ts.push(hist.ts[i - 1] + steg); index.push(-1); } ts.push(t); index.push(i); });
  return [ts, ...def.serier.map(([k]) => index.map((i) => i < 0 ? null : hist[k][i]))];
}
function tidsaxel(ts) {
  const t = new Date(ts * 1000);
  if (dagar <= 1) return t.toLocaleTimeString('sv-SE', { timeStyle: 'short' });
  return t.toLocaleDateString('sv-SE', dagar <= 30 ? { day: 'numeric', month: 'short' } : { month: 'short', year: '2-digit' });
}
function graf(def, g) {
  let data = punkter(def);
  const avlas = el('p'), plats = el('div');
  g.append(el('div', { className: 'kort graf' + (def.stor ? ' stor' : '') }, el('h3', { textContent: def.rubrik }), avlas, plats));
  const visa = (i) => avlas.replaceChildren(
    ...def.serier.map(([, namn, farg], n) => {
      const prick = el('i'); prick.style.background = css(farg);
      return el('span', {}, ...(def.serier.length > 1 ? [prick, namn + ' '] : []), el('b', { textContent: matt(data[n + 1][i], def.enhet, def.d) }));
    }),
    el('span', { textContent: i === data[0].length - 1 ? '' : (dagar <= 0.25 ? tidsek : tid)(data[0][i]) }));
  const y = (_, lo, hi) => {
    if (def.skala) return def.skala();
    if (lo == null) return [0, 1];
    if (def.noll) return [0, Math.max(hi * 1.1, def.minst)];
    const mitt = (lo + hi) / 2, halv = Math.max((hi - lo) * 0.6, def.minst / 2);
    return [mitt - halv, mitt + halv];
  };
  const axel = { stroke: css('--dampad'), grid: { stroke: css('--linje'), width: 1 }, ticks: { show: false }, font: '12px system-ui' };
  const u = new uPlot({
    width: plats.clientWidth, height: def.stor ? 300 : 180, legend: { show: false },
    cursor: { sync: { key: 'pecron' }, drag: { x: false, y: false }, points: { size: 9 } },
    scales: { x: { range: () => [hist.fran, hist.till] }, y: { range: y } },
    axes: [
      { ...axel, grid: { show: false }, space: 60, size: 28, values: (_, v) => v.map(tidsaxel),
        ...(dagar > 1 ? { incrs: (dagar <= 30 ? [1, 2, 3, 7] : [30.44, 61, 91]).map((d) => d * 86400) } : {}) },
      { ...axel, size: 48, values: (_, v) => v.map((x) => tal(x, v.length > 1 && (v[1] - v[0]) % 1 ? 1 : 0)) },
    ],
    series: [{}, ...def.serier.map(([, , f]) => ({ stroke: css(f), width: 2, points: { show: data[0].length < 3 } }))],
    hooks: { setCursor: [(p) => visa(p.cursor.idx ?? data[0].length - 1)] },
  }, data, plats);
  u.nyaVarden = () => { data = punkter(def); u.setData(data); visa(u.cursor.idx ?? data[0].length - 1); };
  ritade.push(u); visa(data[0].length - 1);
}
let bredd = innerWidth, omrita;
addEventListener('resize', () => {
  if (innerWidth === bredd) return;
  bredd = innerWidth; clearTimeout(omrita);
  omrita = setTimeout(() => { if ($('#oversikt').hidden) return; visaNu(); if (hist) rita(); }, 150);
});
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => hist && rita());
function rader(tabell, huvud, data) {
  const rad = (r) => el('tr', {}, ...r.map((v, i) => { const c = el('td', {}, v); c.dataset.h = huvud[i]; return c; }));
  tabell.replaceChildren(
    el('thead', {}, el('tr', {}, ...huvud.map((t) => el('th', { textContent: t })))),
    el('tbody', {}, ...(data.length ? data.map(rad) : [el('tr', {}, el('td', { colSpan: huvud.length, textContent: 'Inget att visa än' }))])));
}
function tabell() {
  if (!$('#tabell').open || !hist) return;
  const n = Math.ceil(hist.ts.length / 200) || 1, val = hist.ts.map((_, i) => i).filter((i) => i % n === 0).reverse();
  rader($('#tabell table'), ['Tid', 'Nivå %', 'Spänning V', 'Temp °C', 'In W', 'Ut W'],
    val.map((i) => [tid(hist.ts[i]), tal(hist.pct[i]), tal(hist.volt[i], 1), tal(hist.temp[i]), tal(hist.inn[i]), tal(hist.ut[i])]));
}
$('#tabell').addEventListener('toggle', tabell);
$('#alla').addEventListener('toggle', async () => { if ($('#alla').open) $('#alla pre').textContent = JSON.stringify(await api('alla-varden'), null, 2); });
function valjPeriod(knapp) {
  dagar = +knapp.dataset.d;
  $$('#period button').forEach((b) => b.setAttribute('aria-pressed', b === knapp));
  $('#csv').href = '/api/historik.csv?dagar=' + knapp.dataset.d;
  text('csv', `Hämta ${knapp.dataset.text} som CSV`);
}
$('#period').addEventListener('click', (h) => { const b = h.target.closest('button'); if (b) { valjPeriod(b); visaGrafer(); } });
valjPeriod($('#period [data-d="0.125"]'));
// 1 h, 3 h och 6 h ritas om vid varje ny avläsning, längre perioder en gång i minuten. I bakgrunden vilar sidan och hämtar allt när den visas igen.
async function uppdatera(allt) {
  if ($('#inne').hidden || $('#oversikt').hidden || document.hidden) return;
  await visaNu();
  if (allt || (dagar <= 0.25 ? nuTs !== ritad.ts : Date.now() - ritad.nar >= 60000)) await visaGrafer();
}
setInterval(() => uppdatera(false), 5000);
document.addEventListener('visibilitychange', () => uppdatera(true));

/* ---------- händelser ---------- */
const TYP = {
  avbrott: 'Strömavbrott', lag: 'Lågt batteri', steg: 'Batterinivå', dator: 'Avstängning av dator', stang: 'Avstängning av NAS',
  tillbaka: 'Strömmen är tillbaka', kontakt: 'Ingen kontakt med Pecron', kontakt_ater: 'Kontakten med Pecron är tillbaka', prov: 'Prov',
};
const KANAL = { telegram: 'Telegram', sms: 'SMS', samtal: 'Samtal' };
async function visaHandelser() {
  let h; try { h = await api('handelser'); } catch { return; }
  rader($('#tavbrott'), ['Började', 'Längd', 'Batteri', 'Förbrukat', 'Beräknad kapacitet'], h.avbrott.map((a) => {
    const fall = a.pct_start - a.pct_min;
    return [tid(a.start), a.slut ? varaktighet(a.slut - a.start) : 'Pågår', `${tal(a.pct_start)} → ${tal(a.pct_min)} %`, `${tal(a.wh)} Wh`,
      fall >= 15 && a.wh > 0 ? `${tal(a.wh / (fall / 100))} Wh` : '–'];
  }));
  rader($('#thandelser'), ['Tid', 'Händelse', 'Beskrivning'], h.handelser.map((x) => [tid(x.ts), TYP[x.typ] || x.typ, x.text]));
  rader($('#tutskick'), ['Tid', 'Larm', 'Väg', 'Till', 'Resultat'], h.utskick.map((x) => {
    const status = x.status === 'kö' ? 'väntar' : x.status;
    const resultat = el('span', { textContent: status[0].toUpperCase() + status.slice(1) + (x.detalj ? `: ${x.detalj}` : '') });
    if (x.status === 'misslyckades') resultat.dataset.s = 'kritisk';
    return [tid(x.ts), TYP[x.typ] || x.typ, KANAL[x.kanal] + (x.kanal === 'samtal' ? `, försök ${x.forsok}` : ''),
      x.kanal === 'telegram' ? 'Chatten' : x.mottagare, resultat];
  }));
}

/* ---------- inställningar ---------- */
let inst = null;
const form = (d) => $(`form[data-del=${d}]`);
const falt = (d, n) => form(d).elements[n];
const hemlig = (f, finns, tom = '') => { f.value = ''; f.placeholder = finns ? 'Sparat. Fyll bara i för att byta.' : tom; };
const fyll = (d, varden) => { for (const n in varden) falt(d, n).value = varden[n]; };
function kryssruta(rad, kanal, pa, namn) {
  const i = el('input', { type: 'checkbox', checked: pa, name: `${rad}.${kanal}` });
  i.setAttribute('aria-label', `${namn}: ${KANAL[kanal]}`);
  return el('td', {}, i);
}
// Visar det sparade, en funktion för varje ruta. Rutor som inte finns här har inget att visa.
const VISA = {
  pecron() {
    falt('pecron', 'ip').value = inst.pecron.ip;
    text('pstatus', inst.pecron.kopplad ? `Kopplad: ${inst.pecron.namn} (${inst.pecron.device_key})` : 'Inte kopplad än');
  },
  telegram() {
    hemlig(falt('telegram', 'token'), inst.telegram.token_finns, 'från @BotFather');
    falt('telegram', 'chatt').value = inst.telegram.chatt;
    $('#chattar').replaceChildren();
  },
  elks() {
    const { losenord_finns, ...ovrigt } = inst.elks;
    hemlig(falt('elks', 'losenord'), losenord_finns); fyll('elks', ovrigt);
  },
  mottagare() { $('#mottagare').replaceChildren(...inst.mottagare.map(person)); fyll('mottagare', inst.samtal); },
  nivaer() {
    fyll('nivaer', inst.nivaer); nivaobs();
    for (const n of ['dator', 'stang']) $('#installningar .niva' + n).textContent = `${inst.nivaer[n]} %`;
  },
  larm() {
    $('#larmtabell tbody').replaceChildren(...Object.entries(inst.larm).map(([t, v]) => el('tr', {}, el('td', { textContent: TYP[t] }),
      ...Object.keys(KANAL).map((k) => t === 'dator' && k === 'samtal' ? el('td', { textContent: '–' }) : kryssruta(t, k, v[k], TYP[t])))));
  },
  steg() {
    $('#stegtabell tbody').replaceChildren(...Object.keys(inst.steg).sort((a, b) => b - a).map((n) => el('tr', {}, el('td', { textContent: n + ' %' }),
      ...['telegram', 'sms'].map((k) => kryssruta(n, k, inst.steg[n][k], n + ' %')))));
  },
  sparas() { fyll('sparas', inst.sparas); },
  avstangning() { falt('avstangning', 'avstangning').checked = inst.avstangning; },
  datoravstangning() { falt('datoravstangning', 'datoravstangning').checked = inst.datoravstangning; },
};
async function visaInstallningar() {
  try { inst = await api('installningar'); } catch { return; }
  for (const d in VISA) VISA[d]();
  $('#pkoppla').open = !inst.pecron.kopplad;
  text('datorkommando', `$f = "$env:TEMP\\pecron-dator.ps1"; Invoke-WebRequest -UseBasicParsing https://raw.githubusercontent.com/DynamiteBob/pecron-vakt/main/pecron-dator.ps1 -OutFile $f; powershell -ExecutionPolicy Bypass -File $f -Adress ${location.origin}`);
  skriptstatus();
}
function nivaobs() {                          // nivåerna väljs fritt, men följderna ska synas
  const n = num('nivaer', 'avbrott', 'dator', 'stang'), t = [];
  if (n.dator <= n.stang) t.push('NAS:en stängs av före eller samtidigt som datorn. Vakten körs på NAS:en, så datorn får troligen ingen signal då.');
  if (Math.max(n.dator, n.stang) >= n.avbrott) t.push('En avstängning ligger på eller över nivån för strömavbrott. Den kan då ske även utan strömavbrott, om batteriet sjunker så långt till vardags.');
  text('nivaobs', t.length ? 'Obs: ' + t.join(' ') : 'Nivåerna kan ligga i vilken ordning som helst.');
}
form('nivaer').addEventListener('input', nivaobs);
async function skriptstatus() {
  const n = await api('nu');
  text('skript', farsk(n.skript) ? `Skriptet i DSM kördes senast ${tid(n.skript)}.` : 'Skriptet i DSM är inte igång. Lägg in det i Schemaläggaren enligt README.');
  datorstatus(n); return n;
}
function datorstatus(n) {
  text('datorer', n.datorer.length ? n.datorer.map((d) => `${d.namn} frågade senast ${tid(d.sag)}.`).join(' ') : 'Ingen dator har frågat sedan vakten startade.');
  $('#datorinstall').open ||= !n.datorer.length;
}
function person(m = { namn: '', nummer: '', sms: true, samtal: true }) {
  const kryss = (k) => el('label', { className: 'kryss' }, el('input', { type: 'checkbox', checked: m[k], name: k }), KANAL[k]);
  const p = el('div', { className: 'person' },
    el('div', { className: 'rad' },
      el('label', {}, 'Namn', el('input', { value: m.namn, name: 'namn', maxLength: 60 })),
      el('label', {}, 'Telefon', el('input', { value: m.nummer, name: 'nummer', type: 'tel', required: true }))),
    el('div', { className: 'knappar' }, kryss('sms'), kryss('samtal'), el('button', { type: 'button', textContent: 'Ta bort', onclick: () => p.remove() })));
  return p;
}
const num = (d, ...n) => Object.fromEntries(n.map((x) => [x, Number(falt(d, x).value)]));
const str = (d, ...n) => Object.fromEntries(n.map((x) => [x, falt(d, x).value]));
const kryssen = (tabell) => { const l = {}; $$(tabell + ' input').forEach((i) => { const [t, k] = i.name.split('.'); (l[t] ||= {})[k] = i.checked; }); return l; };
const DELAR = {
  pecron: () => ({ ip: falt('pecron', 'ip').value }),
  telegram: () => ({ telegram: str('telegram', 'token', 'chatt') }),
  elks: () => ({ elks: str('elks', 'anvandare', 'losenord', 'avsandare', 'nummer', 'ljudbas') }),
  mottagare: () => ({ samtal: num('mottagare', 'forsok', 'vantan'), mottagare: $$('.person').map((p) => ({ namn: $('[name=namn]', p).value, nummer: $('[name=nummer]', p).value, sms: $('[name=sms]', p).checked, samtal: $('[name=samtal]', p).checked })) }),
  larm: () => ({ larm: kryssen('#larmtabell') }),
  steg: () => ({ steg: kryssen('#stegtabell') }),
  nivaer: () => ({ nivaer: num('nivaer', 'avbrott', 'lag', 'dator', 'stang', 'kapacitet', 'avbrottstid') }),
  sparas: () => ({ sparas: num('sparas', 'minuter_dagar', 'timmar_ar') }),
  datoravstangning: () => ({ datoravstangning: falt('datoravstangning', 'datoravstangning').checked }),
  avstangning: () => ({ avstangning: falt('avstangning', 'avstangning').checked }),
};
const svara = (f, t, fel) => { const s = $('.svar', f); s.textContent = t; s.className = 'svar ' + (fel ? 'fel' : 'ok'); };
async function under(f, knapp, gor) {
  if (knapp) knapp.disabled = true; svara(f, 'Vänta …');
  try { svara(f, (await gor()) || 'Klart.'); } catch (e) { svara(f, e.message, true); } finally { if (knapp) knapp.disabled = false; }
}
$$('#installningar form').forEach((f) => f.addEventListener('submit', (h) => {
  h.preventDefault(); const d = f.dataset.del;
  under(f, h.submitter, async () => {
    if (d === 'losenord') { await api('byt-losenord', 'POST', str('losenord', 'nuvarande', 'nytt')); f.reset(); return 'Lösenordet är bytt. Andra enheter har loggats ut.'; }
    if (d === 'avstangning' && falt(d, 'avstangning').checked && !inst.avstangning && !confirm('NAS:en kommer att stängas av när batteriet når avstängningsnivån. Slå på?')) return 'Inget ändrades.';
    await api('installningar', 'PUT', DELAR[d]());
    inst = await api('installningar'); VISA[d]();      // bara den sparade rutan, så att andra påbörjade ändringar är kvar
    return 'Sparat.';
  });
}));
async function prova(kanal) {                  // väntar på det riktiga resultatet i stället för att bara säga att provet är på väg
  const prov = async () => (await api('handelser')).utskick.filter((x) => x.typ === 'prov' && x.kanal === kanal);
  const nyckel = (x) => `${x.ts} ${x.mottagare} ${x.forsok}`, gamla = new Set((await prov()).map(nyckel));
  const antal = kanal === 'telegram' ? 1 : kanal === 'sms' ? inst.mottagare.filter((m) => m.sms).length : 1;
  await api('testa/' + kanal, 'POST');
  for (let i = 0; i < (kanal === 'samtal' ? 60 : 10); i++) {
    await vanta(3);
    const klara = (await prov()).filter((x) => x.status !== 'kö' && !gamla.has(nyckel(x)));
    if (klara.length < antal) continue;
    const text = klara.map((x) => (kanal === 'telegram' ? '' : x.mottagare + ': ') + x.status + (x.detalj ? `, ${x.detalj}` : '')).join('. ');
    if (klara.some((x) => !['skickat', 'svarade'].includes(x.status))) throw new Error(text);
    return text;
  }
  return 'Inget resultat än. Titta under Händelser om en stund.';
}
let konto = null;
const GOR = {
  'pecron-testa': async () => (await api('pecron/testa', 'POST')).ok,
  'pecron-login': async () => {
    const r = await api('pecron/login', 'POST', { epost: $('#pepost').value, losenord: $('#plosen').value, region: $('#pregion').value });
    $('#plosen').value = ''; konto = r.id;
    $('#penheter').replaceChildren(el('p', { textContent: 'Välj din Pecron:' }), el('div', { className: 'knappar' }, ...r.enheter.map((e) => {
      const b = el('button', { type: 'button', textContent: `${e.namn} (${e.nyckel})` });
      b.onclick = () => under(form('pecron'), b, async () => { await api('pecron/valj', 'POST', { id: konto, nyckel: e.nyckel }); $('#penheter').replaceChildren(); $('#pkoppla').open = false;
        text('pstatus', `Kopplad: ${e.namn} (${e.nyckel})`); return 'Nyckeln är hämtad. Spara adressen om det inte är gjort, och testa sedan kontakten.'; });
      return b; })));
    return 'Inloggad hos Pecron.';
  },
  'telegram-hitta': async () => {
    const r = await api('telegram/hitta', 'POST');
    $('#chattar').replaceChildren(el('div', { className: 'knappar' }, ...r.chattar.map((c) => { const b = el('button', { type: 'button', textContent: `Använd ${c.namn}` });
      b.onclick = () => { falt('telegram', 'chatt').value = c.id; $('#chattar').replaceChildren(); svara(form('telegram'), 'Tryck på Spara.'); }; return b; })));
    return 'Välj chatt.';
  },
  'testa-telegram': () => prova('telegram'),
  'testa-sms': () => prova('sms'),
  'testa-samtal': () => prova('samtal'),
  'testa-avstangning': async () => {
    const fore = (await api('nu')).provsvar || 0; await api('testa-avstangning', 'POST');
    for (let i = 0; i < 26; i++) { await vanta(5); const n = await skriptstatus(); if (n.provsvar > fore) return 'Skriptet tog emot signalen. Avstängningen fungerar så långt det går att prova.'; }
    throw new Error('Skriptet svarade inte inom två minuter. Kontrollera uppgiften i DSM:s Schemaläggare.');
  },
  'testa-dator': async () => {
    await api('testa-dator', 'POST');
    for (let i = 0; i < 18; i++) { await vanta(5); const n = await api('nu'); datorstatus(n);
      const svar = n.datorer.filter((d) => n.datorprov && d.prov === n.datorprov); if (svar.length) return `${svar.map((d) => d.namn).join(' och ')} tog emot signalen.`; }
    throw new Error('Datorn svarade inte inom en och en halv minut. Kontrollera att den är på och att du är inloggad.');
  },
  'ny-mottagare': async () => { $('#mottagare').append(person()); $$('.person [name=namn]').at(-1).focus(); return ' '; },
  'logga-ut': async () => { await api('logga-ut', 'POST'); await visaDorr(); return ' '; },
};
$('#installningar').addEventListener('click', (h) => { const b = h.target.closest('[data-gor]'); if (b) under(b.closest('form'), b, GOR[b.dataset.gor]); });
visaDorr();
