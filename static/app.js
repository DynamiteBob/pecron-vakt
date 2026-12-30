'use strict';
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const el = (tagg, egenskaper = {}, ...barn) => { const e = Object.assign(document.createElement(tagg), egenskaper); e.append(...barn); return e; };
const tal = (v, d = 0) => v == null ? '–' : v.toLocaleString('sv-SE', { minimumFractionDigits: d, maximumFractionDigits: d });
const tid = (ts) => new Date(ts * 1000).toLocaleString('sv-SE', { dateStyle: 'short', timeStyle: 'short' });
const tidsek = (ts) => new Date(ts * 1000).toLocaleString('sv-SE', { dateStyle: 'short', timeStyle: 'medium' });
const varaktighet = (s) => { const m = Math.round(s / 60); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`; };

async function api(vag, metod = 'GET', data) {
  const o = { method: metod, headers: {} };
  if (metod === 'GET') o.signal = AbortSignal.timeout(20000);      // en hämtning som hänger sig, till exempel efter viloläge, får inte bli kvar
  if (metod !== 'GET') { o.headers = { 'Content-Type': 'application/json', 'X-Pecron-Vakt': '1' }; o.body = JSON.stringify(data || {}); }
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
  $('#version').textContent = 'Version ' + lage.version;
  const inne = lage.lage === 'inne', skapa = lage.lage === 'skapa';
  $('#inne').hidden = !inne; $('#dorr').hidden = inne;
  if (inne) { rutt(); return; }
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
const sidor = ['oversikt', 'handelser', 'installningar'];
function rutt() {
  if ($('#inne').hidden) return;
  const s = sidor.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'oversikt';
  sidor.forEach((x) => { $('#' + x).hidden = x !== s; });
  $$('nav a').forEach((a) => a.hash.slice(1) === s ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
  ({ oversikt: () => { uppdatera(true); }, handelser: visaHandelser, installningar: visaInstallningar })[s]();
}
addEventListener('hashchange', () => { rutt(); scrollTo(0, 0); });

/* ---------- översikt ---------- */
const STATUS = { normal: ['✓', 'Allt normalt', 'god'], laddar: ['⚡', 'Laddar', 'god'], avbrott: ['!', 'Går på batteri', 'kritisk'],
  'ingen-kontakt': ['?', 'Ingen kontakt med Pecron', 'varning'], vantar: ['…', 'Väntar på första avläsningen', 'varning'], 'ej-kopplad': ['…', 'Pecron är inte kopplad än', 'varning'] };
let nuTs = null;                                 // tiden för den senaste avläsningen
async function visaNu() {
  let n; try { n = await api('nu'); } catch (e) { $('#status').textContent = e.message; return; }
  nuTs = n.ts;
  const [ikon, text, s] = STATUS[n.status], m = n.matning || {};
  $('#statusikon').textContent = ikon; $('#statusikon').dataset.s = s; $('#status').textContent = text;
  document.title = (m.pct != null ? `${m.pct} % · ` : '') + 'Pecron-vakt';
  $('#pct').textContent = tal(m.pct);
  $('#fyllning').style.width = (m.pct || 0) + '%';
  $('#gransstang').style.left = n.nivaer.stang + '%'; $('#granslag').style.left = n.nivaer.lag + '%'; $('#gransdator').style.left = n.nivaer.dator + '%';
  $('#under').textContent = (n.ts ? `Avläst ${tidsek(n.ts)}. ` : '') + `Strecken visar lågt batteri (${n.nivaer.lag} %) och avstängning av dator (${n.nivaer.dator} %) och NAS (${n.nivaer.stang} %).`;
  $('#volt').textContent = m.volt == null ? '–' : tal(m.volt, 1) + ' V';
  $('#nat').textContent = n.batteridrift == null ? 'Okänt' : n.batteridrift ? 'Nej' : 'Ja';
  $('#temp').textContent = m.temp == null ? '–' : tal(m.temp) + ' °C';
  $('#inn').textContent = m.inn == null ? '–' : tal(m.inn) + ' W';
  $('#ut').textContent = m.ut == null ? '–' : tal(m.ut) + ' W';
  for (const [id, h] of Object.entries(n.timmar_kvar)) $('#kvar' + id).textContent = h == null ? '–' : h === 0 ? 'Nivån är nådd' : varaktighet(h * 3600);
  $('#kvardatorniva').textContent = `Tid till datorns nivå, ${n.nivaer.dator} %`; $('#kvarstangniva').textContent = `Tid till NAS:ens nivå, ${n.nivaer.stang} %`;
  $('#avst').textContent = n.avstangning ? 'På' : 'Av'; $('#avstdator').textContent = n.datoravstangning ? 'På' : 'Av';
  const saknas = [];
  if (n.status === 'ej-kopplad') saknas.push('Koppla Pecron.');
  if (!n.larmvagar.telegram && !n.larmvagar.sms) saknas.push('Lägg in Telegram eller 46elks. Annars kan inga larm skickas.');
  if (n.avstangning && !(n.skript && Date.now() / 1000 - n.skript < 900)) saknas.push('Avstängningen är på, men skriptet i DSM har inte körts den senaste kvarten.');
  const u = $('#uppstart'); u.hidden = !saknas.length;
  u.replaceChildren(el('strong', { textContent: 'Kvar att göra' }), el('ul', {}, ...saknas.map((t) => el('li', { textContent: t }))),
    el('p', {}, el('a', { href: '#installningar', textContent: 'Öppna inställningarna' })));
}

const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const GRAFER = [
  { rubrik: 'Batterinivå', enhet: '%', d: 0, serier: [['pct', 'Nivå', '--bla']], skala: () => [0, 100] },
  { rubrik: 'Batterispänning', enhet: 'V', d: 1, serier: [['volt', 'Spänning', '--bla']], minst: 2 },
  { rubrik: 'Effekt', enhet: 'W', d: 0, serier: [['ut', 'Ut', '--bla'], ['inn', 'In', '--orange']], noll: true, minst: 50 },
  { rubrik: 'Temperatur', enhet: '°C', d: 0, serier: [['temp', 'Batteriet', '--bla']], minst: 10 },
];
let dagar = 0.125, ritade = [], hist = null, hamtning = 0, ritad = {};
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
function graf(def, g) {
  let data = punkter(def);
  const avlas = el('p'), plats = el('div'), ruta = el('div', { className: 'graf' }, el('h3', { textContent: `${def.rubrik}, ${def.enhet}` }), avlas, plats);
  g.append(ruta);
  const visa = (i) => {
    avlas.replaceChildren(...def.serier.flatMap(([, namn, f], n) => { const m = el('i'); m.style.background = css(f);
      return [m, `${namn} ${tal(data[n + 1][i], def.d)} ${def.enhet}   `]; }), i === data[0].length - 1 ? '' : (dagar <= 0.25 ? tidsek : tid)(data[0][i]));
  };
  const axel = { stroke: css('--dampad'), grid: { stroke: css('--linje'), width: 1 }, ticks: { show: false }, font: '12px system-ui' };
  const u = new uPlot({
    width: plats.clientWidth, height: 210, legend: { show: false },
    cursor: { sync: { key: 'pecron' }, drag: { x: false, y: false }, points: { size: 9 } },
    scales: { x: { range: () => [hist.fran, hist.till] }, y: { range: (_, lo, hi) => {
      if (def.skala) return def.skala(); if (lo == null) return [0, 1];
      const mitt = (lo + hi) / 2, halv = Math.max((hi - lo) * 0.6, def.minst / 2);
      return def.noll ? [0, Math.max(hi * 1.1, def.minst)] : [mitt - halv, mitt + halv]; } } },
    axes: [{ ...axel, grid: { show: false }, space: 60, values: (_, v) => v.map((t) => { const d = new Date(t * 1000);
      return dagar <= 1 ? d.toLocaleTimeString('sv-SE', { timeStyle: 'short' }) : dagar <= 30 ? d.toLocaleDateString('sv-SE', { day: 'numeric', month: 'short' }) : d.toLocaleDateString('sv-SE', { month: 'short', year: '2-digit' }); }),
      ...(dagar > 1 ? { incrs: (dagar <= 30 ? [1, 2, 3, 7] : [30.44, 61, 91]).map((d) => d * 86400) } : {}) },
    { ...axel, size: 48, values: (_, v) => v.map((x) => tal(x, def.d && v.length > 1 && v[1] - v[0] < 1 ? 1 : 0)) }],
    series: [{}, ...def.serier.map(([, , f]) => ({ stroke: css(f), width: 2, points: { show: data[0].length < 3 } }))],
    hooks: { setCursor: [(p) => visa(p.cursor.idx ?? data[0].length - 1)] },
  }, data, plats);
  u.nyaVarden = () => { data = punkter(def); u.setData(data); visa(u.cursor.idx ?? data[0].length - 1); };
  ritade.push(u); visa(data[0].length - 1);
}
let bredd = innerWidth, omrita;
addEventListener('resize', () => { if (innerWidth === bredd) return; bredd = innerWidth; clearTimeout(omrita); omrita = setTimeout(() => hist && !$('#oversikt').hidden && rita(), 150); });
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => hist && rita());
function rader(tabell, huvud, data) {
  tabell.replaceChildren(el('thead', {}, el('tr', {}, ...huvud.map((t) => el('th', { textContent: t })))),
    el('tbody', {}, ...(data.length ? data.map((r) => el('tr', {}, ...r.map((v) => el('td', { textContent: v })))) : [el('tr', {}, el('td', { colSpan: huvud.length, textContent: 'Inget att visa än.' }))])));
}
function tabell() {
  if (!$('#tabell').open || !hist) return;
  const n = Math.ceil(hist.ts.length / 200) || 1, val = hist.ts.map((_, i) => i).filter((i) => i % n === 0).reverse();
  rader($('#tabell table'), ['Tid', 'Nivå %', 'Spänning V', 'Temp °C', 'In W', 'Ut W'],
    val.map((i) => [tid(hist.ts[i]), tal(hist.pct[i]), tal(hist.volt[i], 1), tal(hist.temp[i]), tal(hist.inn[i]), tal(hist.ut[i])]));
}
$('#tabell').addEventListener('toggle', tabell);
$('#alla').addEventListener('toggle', async () => { if ($('#alla').open) $('#alla pre').textContent = JSON.stringify(await api('alla-varden'), null, 2); });
$('#period').addEventListener('click', (h) => { const b = h.target.closest('button'); if (!b) return; dagar = +b.dataset.d;
  $$('#period button').forEach((x) => x.setAttribute('aria-pressed', x === b)); visaGrafer(); });
// 1 h, 3 h och 6 h ritas om vid varje ny avläsning, längre perioder en gång i minuten. I bakgrunden vilar sidan och hämtar allt när den visas igen.
async function uppdatera(allt) {
  if ($('#inne').hidden || $('#oversikt').hidden || document.hidden) return;
  await visaNu();
  if (allt || (dagar <= 0.25 ? nuTs !== ritad.ts : Date.now() - ritad.nar >= 60000)) await visaGrafer();
}
setInterval(() => uppdatera(false), 5000);
document.addEventListener('visibilitychange', () => uppdatera(true));

/* ---------- händelser ---------- */
const TYP = { avbrott: 'Strömavbrott', lag: 'Lågt batteri', steg: 'Batterinivå', dator: 'Avstängning av dator', stang: 'Avstängning av NAS', tillbaka: 'Strömmen är tillbaka', kontakt: 'Ingen kontakt med Pecron', kontakt_ater: 'Kontakten med Pecron är tillbaka', prov: 'Prov' };
const KANAL = { telegram: 'Telegram', sms: 'SMS', samtal: 'Samtal' };
async function visaHandelser() {
  let h; try { h = await api('handelser'); } catch { return; }
  rader($('#tavbrott'), ['Började', 'Längd', 'Batteri', 'Förbrukat', 'Beräknad kapacitet'], h.avbrott.map((a) => {
    const fall = a.pct_start - a.pct_min;
    return [tid(a.start), a.slut ? varaktighet(a.slut - a.start) : 'Pågår', `${tal(a.pct_start)} → ${tal(a.pct_min)} %`, `${tal(a.wh)} Wh`,
      fall >= 15 && a.wh > 0 ? `${tal(a.wh / (fall / 100))} Wh` : '–'];
  }));
  rader($('#thandelser'), ['Tid', 'Händelse', 'Beskrivning'], h.handelser.map((x) => [tid(x.ts), TYP[x.typ] || x.typ, x.text]));
  rader($('#tutskick'), ['Tid', 'Larm', 'Väg', 'Till', 'Resultat'], h.utskick.map((x) => [tid(x.ts), TYP[x.typ] || x.typ, KANAL[x.kanal] + (x.kanal === 'samtal' ? `, försök ${x.forsok}` : ''),
    x.kanal === 'telegram' ? 'Chatten' : x.mottagare, (x.status === 'kö' ? 'väntar' : x.status) + (x.detalj ? `: ${x.detalj}` : '')]));
}

/* ---------- inställningar ---------- */
let inst = null;
const form = (d) => $(`form[data-del=${d}]`);
const falt = (d, n) => form(d).elements[n];
async function visaInstallningar() {
  try { inst = await api('installningar'); } catch { return; }
  falt('pecron', 'ip').value = inst.pecron.ip;
  $('#pstatus').textContent = inst.pecron.kopplad ? `Kopplad: ${inst.pecron.namn} (${inst.pecron.device_key})` : 'Inte kopplad än.';
  $('#pkoppla').open = !inst.pecron.kopplad;
  const hemlig = (f, finns, tom) => { f.value = ''; f.placeholder = finns ? 'Sparat. Fyll bara i för att byta.' : tom; };
  hemlig(falt('telegram', 'token'), inst.telegram.token_finns, 'från @BotFather'); falt('telegram', 'chatt').value = inst.telegram.chatt; $('#chattar').replaceChildren();
  hemlig(falt('elks', 'losenord'), inst.elks.losenord_finns, '');
  for (const n of ['anvandare', 'avsandare', 'nummer', 'ljudbas']) falt('elks', n).value = inst.elks[n];
  $('#mottagare').replaceChildren(...inst.mottagare.map(person));
  for (const n of ['forsok', 'vantan']) falt('mottagare', n).value = inst.samtal[n];
  for (const n in inst.nivaer) falt('nivaer', n).value = inst.nivaer[n];
  nivaobs();
  for (const n in inst.sparas) falt('sparas', n).value = inst.sparas[n];
  falt('avstangning', 'avstangning').checked = inst.avstangning;
  falt('datoravstangning', 'datoravstangning').checked = inst.datoravstangning;
  $('#datorkommando').textContent = `$f = "$env:TEMP\\pecron-dator.ps1"; Invoke-WebRequest -UseBasicParsing https://raw.githubusercontent.com/DynamiteBob/pecron-vakt/main/pecron-dator.ps1 -OutFile $f; powershell -ExecutionPolicy Bypass -File $f -Adress ${location.origin}`;
  $('#stegtabell tbody').replaceChildren(...Object.keys(inst.steg).sort((a, b) => b - a).map((n) => el('tr', {}, el('td', { textContent: n + ' %' }),
    ...['telegram', 'sms'].map((k) => { const i = el('input', { type: 'checkbox', checked: inst.steg[n][k], name: `${n}.${k}` }); i.setAttribute('aria-label', `${n} %: ${KANAL[k]}`); return el('td', {}, i); }))));
  $('#larmtabell tbody').replaceChildren(...Object.entries(inst.larm).map(([t, v]) => el('tr', {}, el('td', { textContent: TYP[t] }),
    ...Object.keys(KANAL).map((k) => { if (t === 'dator' && k === 'samtal') return el('td', { textContent: '–' }); const i = el('input', { type: 'checkbox', checked: v[k], name: `${t}.${k}` }); i.setAttribute('aria-label', `${TYP[t]}: ${KANAL[k]}`); return el('td', {}, i); }))));
  skriptstatus();
}
function nivaobs() {                          // nivåerna väljs fritt, men följderna ska synas
  const n = num('nivaer', 'avbrott', 'dator', 'stang'), t = [];
  if (n.dator <= n.stang) t.push('NAS:en stängs av före eller samtidigt som datorn. Vakten körs på NAS:en, så datorn får troligen ingen signal då.');
  if (Math.max(n.dator, n.stang) >= n.avbrott) t.push('En avstängning ligger på eller över nivån för strömavbrott. Den kan då ske även utan strömavbrott, om batteriet sjunker så långt till vardags.');
  $('#nivaobs').textContent = t.length ? 'Obs! ' + t.join(' ') : 'Nivåerna kan ligga i vilken ordning som helst.';
}
form('nivaer').addEventListener('input', nivaobs);
async function skriptstatus() {
  const n = await api('nu'), ok = n.skript && Date.now() / 1000 - n.skript < 900;
  $('#skript').textContent = ok ? `Skriptet i DSM kördes senast ${tid(n.skript)}.` : 'Skriptet i DSM är inte igång. Lägg in det i Schemaläggaren enligt README.';
  datorstatus(n); return n;
}
function datorstatus(n) {
  $('#datorer').textContent = n.datorer.length ? n.datorer.map((d) => `${d.namn} frågade senast ${tid(d.sag)}.`).join(' ') : 'Ingen dator har frågat sedan vakten startade.';
  $('#datorinstall').open ||= !n.datorer.length;
}
function person(m = { namn: '', nummer: '', sms: true, samtal: true }) {
  const kryss = (k, t) => el('label', { className: 'kryss' }, Object.assign(el('input', { type: 'checkbox', checked: m[k] }), { name: k }), t);
  const p = el('div', { className: 'person' }, el('div', { className: 'rad' },
    el('label', {}, 'Namn', el('input', { value: m.namn, name: 'namn', maxLength: 60 })), el('label', {}, 'Telefon', el('input', { value: m.nummer, name: 'nummer', type: 'tel', required: true }))));
  const bort = el('button', { type: 'button', textContent: 'Ta bort' }); bort.onclick = () => p.remove();
  p.append(el('div', { className: 'knappar' }, kryss('sms', 'SMS'), kryss('samtal', 'Samtal'), bort)); return p;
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
    await api('installningar', 'PUT', DELAR[d]()); await visaInstallningarTyst(d); return 'Sparat.';
  });
}));
async function visaInstallningarTyst(d) {     // läs in det sparade utan att tömma andra påbörjade formulär
  inst = await api('installningar');
  if (d === 'telegram') { const t = falt(d, 'token'); t.value = ''; t.placeholder = inst.telegram.token_finns ? 'Sparat. Fyll bara i för att byta.' : 'från @BotFather'; }
  if (d === 'elks') { const l = falt(d, 'losenord'); l.value = ''; l.placeholder = inst.elks.losenord_finns ? 'Sparat. Fyll bara i för att byta.' : ''; falt(d, 'nummer').value = inst.elks.nummer; }
  if (d === 'mottagare') $('#mottagare').replaceChildren(...inst.mottagare.map(person));
}
async function prova(kanal) {                  // väntar på det riktiga resultatet i stället för att bara säga att provet är på väg
  const prov = async () => (await api('handelser')).utskick.filter((x) => x.typ === 'prov' && x.kanal === kanal);
  const nyckel = (x) => `${x.ts} ${x.mottagare} ${x.forsok}`, gamla = new Set((await prov()).map(nyckel));
  const antal = kanal === 'telegram' ? 1 : kanal === 'sms' ? inst.mottagare.filter((m) => m.sms).length : 1;
  await api('testa/' + kanal, 'POST');
  for (let i = 0; i < (kanal === 'samtal' ? 60 : 10); i++) {
    await new Promise((r) => setTimeout(r, 3000));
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
        $('#pstatus').textContent = `Kopplad: ${e.namn} (${e.nyckel})`; return 'Nyckeln är hämtad. Spara adressen om det inte är gjort, och testa sedan kontakten.'; });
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
    for (let i = 0; i < 26; i++) { await new Promise((r) => setTimeout(r, 5000)); const n = await skriptstatus(); if (n.provsvar > fore) return 'Skriptet tog emot signalen. Avstängningen fungerar så långt det går att prova.'; }
    throw new Error('Skriptet svarade inte inom två minuter. Kontrollera uppgiften i DSM:s Schemaläggare.');
  },
  'testa-dator': async () => {
    await api('testa-dator', 'POST');
    for (let i = 0; i < 18; i++) { await new Promise((r) => setTimeout(r, 5000)); const n = await api('nu'); datorstatus(n);
      const svar = n.datorer.filter((d) => n.datorprov && d.prov === n.datorprov); if (svar.length) return `${svar.map((d) => d.namn).join(' och ')} tog emot signalen.`; }
    throw new Error('Datorn svarade inte inom en och en halv minut. Kontrollera att den är på och att du är inloggad.');
  },
  'ny-mottagare': async () => { $('#mottagare').append(person()); $$('.person [name=namn]').at(-1).focus(); return ' '; },
  'logga-ut': async () => { await api('logga-ut', 'POST'); await visaDorr(); return ' '; },
};
$('#installningar').addEventListener('click', (h) => { const b = h.target.closest('[data-gor]'); if (b) under(b.closest('form'), b, GOR[b.dataset.gor]); });
visaDorr();
