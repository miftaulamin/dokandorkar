// Opens Shop settings in headless Chrome with a fake API: checks, saving, errors, logo, leaving.
// Run: node tests/shop-settings.test.mjs   (exit 0 ok, 1 failed, 77 Chrome not found)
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

const shop = { name: 'Rahim & "Sons" <shop>', slug: 'rahim', tagline: '', logo: '', phone: '01712345678', whatsapp: '', email: '', address: 'House 1\nDhaka', hours: '', icon: '', business_type: 'Old kind', language: 'bn', show_sold: false, ask_email: false, promo_box: true, policy_tick: false };
const stub = `(() => {
  let shop = ${JSON.stringify(shop)};
  window.saved = []; window.failNext = false; window.confirms = 0; window.confirmAnswer = false;
  window.confirm = () => { window.confirms++; return window.confirmAnswer; };
  window.fetch = (url, conf = {}) => {
    const p = String(url), reply = (b, status = 200) => new Promise(r => setTimeout(() => r(new Response(JSON.stringify(b), { status })), 60));
    if (p.endsWith('/api/auth/me')) return reply({ user: { id: 1, name: 'Shop Owner', login: '01712345678' }, shops: [{ id: 1, name: shop.name, slug: shop.slug, logo: shop.logo }] });
    if (p.endsWith('/api/uploads')) return reply({ url: '/uploads/new.png', bytes: 3 }, 201);
    if (p.endsWith('/api/shop')) {
      if (conf.method === 'PUT') {
        if (window.failNext) { window.failNext = false; return reply({ detail: 'Server is busy' }, 500); }
        window.saved.push(JSON.parse(conf.body)); shop = Object.assign({}, shop, JSON.parse(conf.body));
      }
      return reply(shop);
    }
    return reply({ items: [], total: 0, pages: 1, counts: {}, summary: {}, categories: [], brands: [] });
  };
})()`;

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'shop-settings-'));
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
  const save = () => run("document.getElementById('ss-save').click()");
  await cmd('Page.navigate', { url: pathToFileURL(file).href + '#/manage-shop/shop-settings' });
  await until('page opens', "!!document.getElementById('s-name')");
  check('name is not shown exactly', await val('s-name') === shop.name);
  check('address line breaks lost', await val('s-address') === shop.address);
  check('menu does not show the shop name', await run("document.querySelector('.sidebar .shopname').textContent") === shop.name);
  check('WhatsApp tick should be on', await run("document.getElementById('s-same').checked && document.getElementById('ss-wa').offsetHeight === 0"));
  check('says unsaved at the start', await text('ss-state') === '');

  await type('s-name', 'New'); check('no unsaved note', await text('ss-state') === 'Not saved yet');
  await type('s-name', shop.name); check('unsaved note stays after undoing', await text('ss-state') === '');

  await type('s-name', '  '); await type('s-phone', '12345'); await type('s-email', 'abc'); await save(); await sleep(150);
  check('wrong values were sent', await run('window.saved.length') === 0);
  for (const f of ['s-name', 's-phone', 's-email']) check('no error under ' + f, await text('e-' + f) !== '');
  check('first wrong field not focused', await run('document.activeElement.id') === 's-name');
  await type('s-name', 'Rahim Store'); check('error stays while typing', await text('e-s-name') === '');
  await type('s-email', 'me@shop.com'); await type('s-phone', '+880 1812-345678');

  await run("document.getElementById('s-same').click()");
  check('WhatsApp box not shown', await run("document.getElementById('ss-wa').offsetHeight > 0"));
  await type('s-whatsapp', ''); await save(); await sleep(150);
  check('empty WhatsApp accepted', await run('window.saved.length') === 0 && await text('e-s-whatsapp') !== '');
  await type('s-whatsapp', '০১৯১২৩৪৫৬৭৮');

  await run("(() => { const d = new DataTransfer(); d.items.add(new File(['x'], 'a.png', { type: 'image/png' })); const f = document.getElementById('s-logo'); f.files = d.files; f.dispatchEvent(new Event('change', { bubbles: true })); })()");
  await until('logo shown', "!!document.querySelector('#ss-pic img[src*=\"new.png\"]')");

  check('old kind of business lost', await val('s-business_type') === 'Old kind');
  await type('s-language', 'en');
  await run("document.getElementById('s-show_sold').click(); document.getElementById('s-promo_box').click()");
  await run('window.failNext = true'); await save();
  await until('failure told', "document.getElementById('toast').textContent.includes('Server is busy')");
  check('typing lost after a failed save', await val('s-name') === 'Rahim Store');
  await until('button back', "!document.getElementById('ss-save').disabled");
  await run("document.getElementById('ss-save').click(); document.getElementById('ss-save').click()");
  await until('saved', "document.getElementById('ss-state').textContent === 'Saved'");
  check('saved more than once', await run('window.saved.length') === 1);
  const s = await run('window.saved[0]');
  check('wrong body ' + JSON.stringify(s), s.name === 'Rahim Store' && s.logo === '/uploads/new.png' && s.email === 'me@shop.com' && s.address === shop.address && s.phone === '01812345678' && s.whatsapp === '01912345678');
  check('website choices wrong', s.language === 'en' && s.show_sold === true && s.promo_box === false && s.ask_email === false && s.policy_tick === false && s.business_type === 'Old kind' && s.icon === '');
  check('menu name not updated', await run("document.querySelector('.sidebar .shopname').textContent") === 'Rahim Store');

  await type('s-hours', '10 to 10'); await run("location.hash = '#/manage-shop'"); await sleep(200);
  check('left without asking', await run('window.confirms') === 1 && await run('location.hash') === '#/manage-shop/shop-settings');
  check('typing lost after staying', await val('s-hours') === '10 to 10');
  await run("window.confirmAnswer = true; location.hash = '#/manage-shop'"); await sleep(200);
  check('could not leave', await run("!document.getElementById('ss')") && await run('window.confirms') === 2);
  await run("location.hash = '#/manage-shop/shop-settings'"); await until('page opens again', "!!document.getElementById('s-name')");
  check('unsaved text kept', await val('s-hours') === '');
  await cmd('Emulation.setDeviceMetricsOverride', { width: 375, height: 740, deviceScaleFactor: 1, mobile: true });
  check('page scrolls sideways on a phone', await run('document.documentElement.scrollWidth <= 375'));
} catch (e) {
  problems.push(e.message);
} finally {
  chrome.kill();
  await Promise.race([closed, sleep(3000)]);
  try { fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch { /* temp folder */ }
}
console.log(problems.length ? 'FAILED\n' + problems.join('\n') : 'ok');
process.exit(problems.length ? 1 : 0);
