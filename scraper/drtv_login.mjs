#!/usr/bin/env node
/*
 * Åbner DR TV i Chrome på HTPC's skærm og venter, til der er logget ind på DR (over RustDesk).
 *
 * DR's nye platform (fra ca. 2026-12-05) giver kun video til en logget ind bruger, så
 * drtv_hent.py skal bruge et DR-login. Chrome kører med sin egen profil (~/.config/drtv-chrome)
 * og et DevTools-endpoint på 127.0.0.1, som kun bruges til at læse DR-appens login fra sidens
 * lager (localStorage 'oidc.tokens'). Når der er et refresh-token, fjernes det fra profilen,
 * vinduet lukkes, og tokenet gemmes i drtv_login.json (600). Derefter er det drtv_hent.py
 * alene, der fornyer det: DR udsteder et nyt refresh-token ved hver fornyelse, og to, der
 * fornyede det samme, ville kunne logge hinanden ud.
 *
 * Startes af drtv_login.sh. Exit 0: logget ind. 1: vinduet blev lukket, eller fristen udløb.
 */
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HER    = path.dirname(fileURLToPath(import.meta.url));
const LOGIN  = path.join(HER, 'drtv_login.json');
const PROFIL = path.join(os.homedir(), '.config', 'drtv-chrome');
const PORT   = 9341;                      // superbits' login bruger 9339
const START  = 'https://www.dr.dk/drtv/';
const FRIST  = 7 * 24 * 3600e3;           // vinduet må stå og vente i en uge

const log = (...a) => console.log(new Date().toLocaleString('da-DK'), ...a);
const sov = ms => new Promise(r => setTimeout(r, ms));

async function devtools(sti = '/json/version') {
  try {
    const r = await fetch(`http://127.0.0.1:${PORT}${sti}`);
    return r.ok ? await r.json() : null;
  } catch { return null; }
}

// Start Chrome, medmindre profilen allerede kører (fx hvis drtv_login.sh blev startet to gange).
let info = await devtools();
if (!info) {
  spawn('google-chrome', [
    `--user-data-dir=${PROFIL}`, `--remote-debugging-port=${PORT}`,
    '--no-first-run', '--no-default-browser-check', '--new-window', START,
  ], { stdio: 'ignore' });
  for (let i = 0; i < 60 && !info; i++) { await sov(500); info = await devtools(); }
  if (!info) { log('Chrome startede ikke (intet DevTools-endpoint)'); process.exit(1); }
}

// Minimal CDP over Node 22's indbyggede WebSocket.
function forbind(url) {
  return new Promise((ok, fejl) => {
    const ws = new WebSocket(url);
    let nr = 0;
    const svar = new Map();
    const f = {
      lukket: false,
      cdp: (method, params = {}) => new Promise((ok2, fejl2) => {
        const id = ++nr;
        svar.set(id, m => (m.error ? fejl2(new Error(m.error.message)) : ok2(m.result)));
        ws.send(JSON.stringify({ id, method, params }));
      }),
      luk: () => { try { ws.close(); } catch { /* ligegyldigt */ } },
    };
    ws.onopen = () => ok(f);
    ws.onerror = () => fejl(new Error('DevTools svarer ikke'));
    ws.onclose = () => { f.lukket = true; };
    ws.onmessage = e => {
      const m = JSON.parse(e.data);
      if (m.id && svar.has(m.id)) { svar.get(m.id)(m); svar.delete(m.id); }
    };
  });
}

const browser = await forbind(info.webSocketDebuggerUrl);

// Find et felt, der hedder refreshToken/refresh_token, hvor dybt det end ligger.
function find(v, navn) {
  if (typeof v === 'string') {
    try { return find(JSON.parse(v), navn); } catch { return null; }
  }
  if (!v || typeof v !== 'object') return null;
  for (const [k, x] of Object.entries(v)) {
    if (navn.test(k) && typeof x === 'string' && x) return x;
    const d = find(x, navn);
    if (d) return d;
  }
  return null;
}

// DR-appens login ligger i sidens lager under 'oidc.tokens' (DR's app.js).
async function laesLogin() {
  const sider = (await devtools('/json/list')) || [];
  for (const s of sider.filter(s => s.type === 'page' && s.url.startsWith('https://www.dr.dk/'))) {
    const side = await forbind(s.webSocketDebuggerUrl);
    try {
      const r = await side.cdp('Runtime.evaluate', {
        expression: `JSON.stringify({l: localStorage.getItem('oidc.tokens'), s: sessionStorage.getItem('oidc.tokens')})`,
        returnByValue: true,
      });
      const v = JSON.parse(r.result.value || '{}');
      for (const raa of [v.l, v.s]) {
        const refresh = find(raa, /^refresh_?token$/i);
        if (refresh) return { side, refresh };
      }
    } catch { /* siden er ved at skifte; prøv igen */ }
    side.luk();
  }
  return null;
}

log("venter på DR-login i Chrome på HTPC's skærm …");
const start = Date.now();
let ok = false;
while (!browser.lukket && Date.now() - start < FRIST) {
  try {
    const fund = await laesLogin();
    if (fund) {
      // Fjern loginet fra profilen, før vinduet lukkes: ellers fornyer DR-appen det samme token,
      // næste gang profilen åbnes, og drtv_hent.py's kæde kan blive ugyldig.
      try {
        await fund.side.cdp('Runtime.evaluate', {
          expression: `localStorage.removeItem('oidc.tokens'); localStorage.removeItem('session.tokens'); sessionStorage.removeItem('oidc.tokens')`,
        });
      } catch { /* lukker alligevel */ }
      try { await browser.cdp('Browser.close'); } catch { /* lukker alligevel */ }
      const ud = { refresh_token: fund.refresh, gemt: Math.floor(Date.now() / 1000) };
      fs.writeFileSync(LOGIN + '.tmp', JSON.stringify(ud, null, 1), { mode: 0o600 });
      fs.renameSync(LOGIN + '.tmp', LOGIN);
      ok = true;
      break;
    }
  } catch (e) {
    if (browser.lukket) break;
    log('fejl:', e.message);
  }
  await sov(3000);
}

if (ok) {
  log('logget ind; refresh-tokenet er gemt i drtv_login.json');
  process.exit(0);
}
log(browser.lukket ? 'Chrome blev lukket uden login' : 'fristen udløb uden login');
process.exit(1);
