// Opens Delivery charges in headless Chrome with a fake API and fake Steadfast prices.
// Run: node tests/delivery.test.mjs   (exit 0 ok, 1 failed, 77 Chrome not found)
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const chromePath = [
  process.env.CHROME_PATH,
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser',
].find(p => p && fs.existsSync(p));
if (!chromePath || typeof WebSocket === 'undefined') { console.log('SKIP: needs Chrome and Node 22+'); process.exit(77); }

const stub = `(() => {
  const names = ['Bagerhat', 'Chittagong', "Cox's Bazar", 'Dhaka City', 'Dhaka Sub-Urban', 'Gazipur', 'Khulna', 'Narayanganj', 'Sylhet'];
  let cfg = { mode: 'custom', from_district: '', weight_g: 500, same_fee: 60, other_fee: 120, special: [], fixes: {}, free_over: 0, same_days: '', other_days: '' };
  window.saved = []; window.asked = []; window.failNext = false; window.sfDown = false; window.confirms = 0; window.confirmAnswer = false;
  window.confirm = () => { window.confirms++; return window.confirmAnswer; };
  window.fetch = (url, conf = {}) => {
    const u = new URL(String(url), 'http://x'), p = u.pathname.replace(/^.*\\/api\\//, '/api/');
    const reply = (b, status = 200, ms = 60) => new Promise(r => setTimeout(() => r(new Response(JSON.stringify(b), { status })), ms));
    if (p === '/api/auth/me') return reply({ user: { id: 1, name: 'Shop Owner', login: '01712345678' }, shops: [{ id: 1, name: 'Shop', slug: 'shop', logo: '' }] });
    if (p === '/api/delivery/steadfast') {
      const from = u.searchParams.get('from_district'), w = +u.searchParams.get('weight_g');
      window.asked.push(from + '|' + w + '|' + (u.searchParams.get('refresh') || ''));
      if (window.sfDown) return reply({ detail: 'Steadfast did not answer. Try again in a minute, or use your own prices.' }, 503);
      const add = w > 500 ? 20 : 0, dhaka = from === 'Dhaka City', sub = ['Dhaka Sub-Urban', 'Gazipur', 'Narayanganj'];
      const rates = dhaka
        ? [['inside_dhaka', 65 + add, [from]], ['dhaka_to_sub', 105, sub], ['dhaka_to_outside', 115 + add, names.filter(n => n !== from && !sub.includes(n))]]
        : [['same_district', 60, [from]], ['to_dhaka', 115, ['Dhaka City']], ['between_districts', 115 + add, names.filter(n => n !== from && n !== 'Dhaka City')]];
      return reply({ from_district: from, weight_g: w, fetched_at: '2026-12-25T18:00:00Z', stale: false, rates: rates.map(r => ({ lane: r[0], charge: r[1], districts: r[2] })) }, 200, w === 1000 ? 250 : 60);
    }
    if (p === '/api/delivery') {
      if (conf.method === 'PUT') {
        if (window.failNext) { window.failNext = false; return reply({ detail: 'Server is busy' }, 500); }
        window.saved.push(JSON.parse(conf.body)); cfg = JSON.parse(conf.body);
      }
      return reply(Object.assign({ districts: names }, cfg));
    }
    return reply({ name: 'Shop', items: [], total: 0, pages: 1, counts: {}, summary: {}, categories: [], brands: [] });
  };
})()`;

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'delivery-'));
const chrome = spawn(chromePath, ['--headless=new', '--disable-gpu', '--no-first-run', '--remote-debugging-port=0', '--user-data-dir=' + profile, 'about:blank'], { stdio: 'ignore' });
const closed = new Promise(r => chrome.once('exit', r));
const sleep = ms => new Promise(r => setTimeout(r, ms));
const problems = [];
try {
  const portFile = path.join(profile, 'DevToolsActivePort');
  let page;
  for (let i = 0; i < 100 && !page; i++) {
    await sleep(100);
    try {
      const port = fs.readFileSync(portFile, 'utf8').split('\n')[0];
      page = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === 'page');
    } catch { /* still starting */ }
  }
  if (!page) throw new Error('Chrome did not start');
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((ok, no) => { ws.onopen = ok; ws.onerror = no; });
  let id = 0;
  const waiting = {};
  ws.onmessage = m => {
    const d = JSON.parse(m.data);
    if (d.id) waiting[d.id](d);
    else if (d.method === 'Runtime.exceptionThrown') problems.push('page error: ' + (d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text));
  };
  const cmd = (method, params = {}) => new Promise(r => { waiting[++id] = r; ws.send(JSON.stringify({ id, method, params })); });
  const run = async expression => {
    const { result } = await cmd('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || expression);
    return result.result.value;
  };
  const until = async (what, expression) => {
    for (let i = 0; i < 50; i++) { if (await run(expression)) return; await sleep(100); }
    throw new Error('Timed out: ' + what);
  };

  await cmd('Page.enable');
  await cmd('Runtime.enable');
  await cmd('Page.addScriptToEvaluateOnNewDocument', { source: stub });
  const file = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'index.html');
  const check = (what, ok) => { if (!ok) problems.push(what); };
  const val = i => run(`document.getElementById('${i}').value`);
  const text = i => run(`document.getElementById('${i}').textContent`);
  const type = (i, v) => run(`(() => { const e = document.getElementById('${i}'); e.value = ${JSON.stringify(v)}; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); })()`);
  const save = () => run("document.getElementById('dc-save').click()");
  const T = i => `(document.getElementById('${i}') || {}).textContent || ''`;
  const last = () => run('window.saved[window.saved.length - 1]');
  const pick = v => run(`document.querySelector('input[name="d-mode"][value="${v}"]').click()`);
  const shut = i => run(`document.getElementById('${i}').offsetHeight === 0`);
  const row = (n, what, v) => run(`(() => { const e = document.querySelectorAll('.dc-row[data-row]')[${n}].querySelector('${what}'); e.value = ${JSON.stringify(v)}; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); })()`);
  const press = (box, words) => run(`[...document.querySelectorAll('${box} button')].find(b => b.textContent.includes('${words}')).click()`);
  const saveOk = async what => { const n = await run('window.saved.length'); await save(); await until(what, `window.saved.length === ${n + 1} && !document.getElementById('dc-save').disabled`); };
  const saveNo = async what => { const n = await run('window.saved.length'); await save(); await sleep(200); check(what, await run('window.saved.length') === n); };
  const settled = async () => { await sleep(450); };

  await cmd('Page.navigate', { url: pathToFileURL(file).href + '#/manage-shop/delivery' });
  await until('page opens', "!!document.getElementById('d-from')");
  check('should start on own prices', !(await shut('dc-custom')) && await shut('dc-steadfast'));
  check('starts as unsaved', await run(T('dc-state')) === '');
  check('asked Steadfast without a district', await run('window.asked.length') === 0);

  await type('d-from', 'Chittagong'); await settled();
  check('no cost beside own price: ' + await run(T('dc-cost-same')), (await run(T('dc-cost-same'))).includes('Tk 60'));
  await type('d-weight', '1000'); await type('d-weight', '500'); await settled();
  await type('d-other', '100'); await settled();
  const lossText = await run("[...document.querySelectorAll('.dc-loss')].map(e => e.textContent).join(' ')");
  check('loss not shown, or shown for the wrong weight: ' + lossText, lossText.includes('Tk 115') && lossText.includes('Tk 15'));
  await run("document.getElementById('d-other').focus()"); await type('d-other', '12x'); check('focus lost while typing', await run('document.activeElement.id') === 'd-other');
  await saveNo('a wrong price was sent'); check('no error under the price', await run(T('e-d-other')) !== '');
  await type('d-other', '১২০'); check('error stays', await run(T('e-d-other')) === '');

  await press('#dc-custom', 'Add a special area'); await press('#dc-custom', 'Add a special area');
  await row(0, 'select', "Cox's Bazar"); await saveNo('special area without a price was sent');
  await row(0, 'input', '90');
  await saveOk('own prices saved');
  let s = await last();
  check('wrong own prices ' + JSON.stringify(s), s.mode === 'custom' && s.from_district === 'Chittagong' && s.weight_g === 500 && s.same_fee === 60 && s.other_fee === 120 && s.free_over === 0 && JSON.stringify(s.special) === JSON.stringify([{ district: "Cox's Bazar", fee: 90 }]));
  check('not told it is saved', await run(T('dc-state')) === 'Saved');

  await type('t-total', '500');
  for (const [where, price] of [['Chittagong', 'Tk 60'], ['Sylhet', 'Tk 120'], ["Cox's Bazar", 'Tk 90']]) {
    await type('t-district', where); check('Try it wrong for ' + where + ': ' + await run(T('dc-result')), (await run("document.querySelector('#dc-result strong').textContent")) === price);
  }
  check('Try it made the page unsaved', await run(T('dc-state')) === 'Saved');

  await run("document.getElementById('d-free').click()"); await saveNo('free delivery without an amount was sent');
  await type('d-free-over', '1,000'); await type('t-total', '999');
  check('free too early', await run("document.querySelector('#dc-result strong').textContent") === 'Tk 90');
  await type('t-total', '1000'); check('not free at the limit', await run("document.querySelector('#dc-result strong').textContent") === 'Free');

  await pick('steadfast'); await settled();
  check('parts not switched', await shut('dc-custom') && !(await shut('dc-steadfast')));
  const sf = await run(T('dc-steadfast')); check('Steadfast prices missing: ' + sf, sf.includes('Tk 60') && sf.includes('Tk 115') && sf.includes('Dhaka City') && sf.includes('All other districts'));
  await type('t-total', '500'); await type('t-district', 'Sylhet');
  check('1% was added to the customer price', await run("document.querySelector('#dc-result strong').textContent") === 'Tk 115');
  await run("(() => { const i = document.querySelectorAll('#dc-steadfast input')[1]; i.value = '100'; i.dispatchEvent(new Event('input', { bubbles: true })); })()");
  await type('t-district', 'Dhaka City'); check('own Steadfast price ignored', await run("document.querySelector('#dc-result strong').textContent") === 'Tk 100');
  await run('window.failNext = true'); await save(); await until('failure told', "document.getElementById('toast').textContent.includes('Server is busy')");
  await until('button back', "!document.getElementById('dc-save').disabled");
  await saveOk('Steadfast prices saved'); s = await last();
  check('wrong Steadfast settings ' + JSON.stringify(s), s.mode === 'steadfast' && JSON.stringify(s.fixes) === '{"to_dhaka":100}' && s.free_over === 1000 && s.same_fee === 60 && s.special.length === 1);

  await type('d-from', 'Dhaka City'); await settled();
  check('Dhaka groups missing', (await run(T('dc-steadfast'))).includes('Gazipur'));
  await run('window.sfDown = true'); await type('d-from', 'Sylhet'); await settled();
  check('failure not explained', (await run(T('dc-steadfast'))).includes('did not answer'));
  await saveNo('saved Steadfast without prices');
  await run('window.sfDown = false'); await press('#dc-steadfast', 'Try again'); await settled();
  check('prices did not come back', (await run(T('dc-steadfast'))).includes('Inside Sylhet'));

  await run("location.hash = '#/manage-shop'"); await sleep(200);
  check('left without asking', await run('window.confirms') === 1 && await run('location.hash') === '#/manage-shop/delivery');
  await run("window.confirmAnswer = true; location.hash = '#/manage-shop'"); await sleep(200);
  check('could not leave', await run("!document.getElementById('dc')"));
  await run("location.hash = '#/manage-shop/delivery'"); await until('opens again', "!!document.getElementById('d-from')"); await settled();
  check('saved values not shown again', await val('d-from') === 'Chittagong' && await run(`document.querySelector('input[value="steadfast"]').checked`) && await run(T('dc-state')) === '');
  await cmd('Emulation.setDeviceMetricsOverride', { width: 375, height: 740, deviceScaleFactor: 1, mobile: true });
  check('page scrolls sideways on a phone', await run('document.documentElement.scrollWidth <= 375'));
  check('Try it is missing on a phone', !(await shut('dc-result')));
} catch (e) {
  problems.push(e.message);
} finally {
  chrome.kill();
  await Promise.race([closed, sleep(3000)]);
  try { fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch { /* temp folder */ }
}
console.log(problems.length ? 'FAILED\n' + problems.join('\n') : 'ok');
process.exit(problems.length ? 1 : 0);
