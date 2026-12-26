// Opens the real product form in headless Chrome with a fake API, saves without
// changing anything, and checks that the saved product is identical.
// Run: node tests/product-form.test.mjs   (exit 0 ok, 1 failed, 77 Chrome not found)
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

const product = {
  id: 7, merchant_id: 1, name: 'Brush &amp; "Comb" <set>', bn: 'চিরুনি', brand: 'A&B "Co"', category: 'Hair & "Care"',
  description: 'Line 1 &lt;b&gt; & <i>\nLine 2', price: 500, compare_price: 650, stock: 12, status: 'published',
  emoji: '🛍️', bg: '#f0edff', img: '/uploads/cover.jpg', photos: ['/uploads/cover.jpg', '/uploads/two.jpg'],
  variants: [
    { name: '6" brush & <case>', price: 350, stock: 6, img: '/uploads/v1.jpg' },
    { name: 'M', price: 400, stock: 0, img: '' },
  ],
  slug: 'my-old-link', seo_title: 'Best "brush" & comb', seo_desc: 'Buy &amp; save <today>', featured: true,
};
const stub = `(() => {
  const product = ${JSON.stringify(product)};
  window.saved = [];
  window.fetch = (url, conf = {}) => {
    const method = conf.method || 'GET', path = String(url);
    if (/\\/api\\/auth\\/me$/.test(path)) return Promise.resolve(new Response(JSON.stringify({ user: { id: 1, name: 'Shop Owner', login: '01712345678' }, shops: [{ id: 1, name: 'Shop', slug: 'shop', logo: '' }] }), { status: 200 }));
    let body = { items: [], total: 0, pages: 1, counts: {}, summary: {}, categories: [product.category], brands: [product.brand] };
    if (/\\/api\\/products\\/7$/.test(path)) {
      if (method === 'PUT') window.saved.push(JSON.parse(conf.body));
      body = product;
    }
    return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
  };
})()`;

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'product-form-'));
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
  await cmd('Page.navigate', { url: pathToFileURL(file).href + '#/products/edit/7' });
  await until('form opens', "!!document.getElementById('f-name') && !!document.querySelector('[data-vname]')");
  if (await run("document.querySelector('[data-vname]').value") !== product.variants[0].name) problems.push('variant name is not shown in full');
  if (!(await run("!!document.querySelector('.vphoto.has-img img')"))) problems.push('variant photo is not shown');
  await run("document.getElementById('pf-save').click()");
  await until('product saved', 'window.saved.length === 1');
  const saved = await run('window.saved[0]');
  for (const key of ['name', 'bn', 'brand', 'category', 'description', 'price', 'compare_price', 'status', 'emoji', 'bg', 'img', 'photos', 'variants', 'slug', 'seo_title', 'seo_desc', 'featured']) {
    if (JSON.stringify(saved[key]) !== JSON.stringify(product[key])) problems.push(`${key}: had ${JSON.stringify(product[key])}, saved ${JSON.stringify(saved[key])}`);
  }
  if ('stock' in saved) problems.push('stock must not be sent when it was not changed');
} catch (e) {
  problems.push(e.message);
} finally {
  chrome.kill();
  await Promise.race([closed, sleep(3000)]);
  try { fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch { /* temp folder */ }
}
console.log(problems.length ? 'FAILED\n' + problems.join('\n') : 'ok');
process.exit(problems.length ? 1 : 0);
