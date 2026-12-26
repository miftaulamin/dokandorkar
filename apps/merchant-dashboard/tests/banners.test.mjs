// Opens Homepage Hero in headless Chrome with a fake API: adding pictures, links, preview, saving, leaving.
// Run: node tests/banners.test.mjs   (exit 0 ok, 1 failed, 77 Chrome not found)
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

const cats = [{ id: 1, name: 'Face', slug: 'face', visible: true }, { id: 2, name: 'Hair', slug: 'hair', visible: true }];
const stub = `(() => {
  let banners = { main: [], side: null };
  const cats = ${JSON.stringify(cats)};
  window.saved = []; window.failNext = false; window.confirms = 0; window.confirmAnswer = false;
  window.uploads = 0; window.uploadFail = false;
  window.confirm = () => { window.confirms++; return window.confirmAnswer; };
  window.fetch = (url, conf = {}) => {
    const p = String(url), reply = (b, status = 200) => new Promise(r => setTimeout(() => r(new Response(JSON.stringify(b), { status })), 40));
    if (p.endsWith('/api/auth/me')) return reply({ user: { id: 1, name: 'Shop Owner', login: '01712345678' }, shops: [{ id: 1, name: 'Rahim', slug: 'rahim', logo: '' }, { id: 2, name: 'Second', slug: 'second', logo: '' }] });
    if (p.endsWith('/api/categories')) return reply({ items: cats, total: cats.length, uncategorized: 0 });
    if (p.endsWith('/api/uploads')) {
      if (window.uploadFail) { window.uploadFail = false; return reply({ detail: 'Upload broke' }, 500); }
      window.uploads++;
      return reply({ url: '/uploads/pic' + window.uploads + '.png', bytes: 3 }, 201);
    }
    if (p.endsWith('/api/banners')) {
      if (conf.method === 'PUT') {
        if (window.failNext) { window.failNext = false; return reply({ detail: 'Server is busy' }, 500); }
        const body = JSON.parse(conf.body);
        window.saved.push(body); banners = body;
      }
      return reply(banners);
    }
    return reply({ items: [], total: 0, pages: 1, counts: {}, summary: {}, categories: [], brands: [] });
  };
})()`;

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'banners-'));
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
    for (let i = 0; i < 80; i++) { if (await run(expression)) return; await sleep(100); }
    throw new Error('Timed out: ' + what);
  };

  await cmd('Page.enable');
  await cmd('Runtime.enable');
  await cmd('Page.addScriptToEvaluateOnNewDocument', { source: stub });
  const file = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'index.html');
  const check = (what, ok) => { if (!ok) problems.push(what); };
  const text = i => run(`document.getElementById('${i}').textContent`);
  const type = (i, v) => run(`(() => { const e = document.getElementById('${i}'); e.value = ${JSON.stringify(v)}; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); })()`);
  const typeSel = (sel, v) => run(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); e.value = ${JSON.stringify(v)}; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); })()`);
  const choose = (sel, v) => run(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); e.value = ${JSON.stringify(v)}; e.dispatchEvent(new Event('change', { bubbles: true })); })()`);
  const save = () => run("document.getElementById('hb-save').click()");
  const last = () => run('window.saved[window.saved.length - 1]');
  const saveOk = async what => {
    const n = await run('window.saved.length');
    await save();
    await until(what, `window.saved.length === ${n + 1} && !document.getElementById('hb-save').disabled`);
  };
  const saveNo = async what => {
    const n = await run('window.saved.length');
    await save(); await sleep(200);
    check(what, await run('window.saved.length') === n);
  };
  const pickFile = async (selector, w, h, kind = 'image/png', name = 'pic.png') => {
    await run(`(async () => {
      let file;
      if (${JSON.stringify(kind)} === 'image/png') {
        const c = document.createElement('canvas'); c.width = ${w}; c.height = ${h};
        c.getContext('2d').fillRect(0, 0, ${w}, ${h});
        const blob = await new Promise(r => c.toBlob(r, 'image/png'));
        file = new File([blob], ${JSON.stringify(name)}, { type: 'image/png' });
      } else {
        file = new File(['x'], ${JSON.stringify(name)}, { type: ${JSON.stringify(kind)} });
      }
      window.pfPickOneImage = cb => cb(file);
    })()`);
    await run(`document.querySelector(${JSON.stringify(selector)}).click()`);
  };

  await cmd('Page.navigate', { url: pathToFileURL(file).href + '#/manage-shop/hero' });
  await until('page opens', "!!document.getElementById('hb-add')");
  check('empty page text missing', (await run("document.querySelector('#hb-main-card').textContent")).includes('No banners yet. Your shop shows simple slides until you add one.'));
  check('starts as unsaved', await run(`document.getElementById('hb-state').textContent`) === '');
  check('empty preview does not mention simple slides', (await run("document.querySelector('#hb-preview').textContent")).includes('simple slides'));
  check('side banner should not show warning when empty', await run("document.getElementById('hb-side-warn').offsetHeight === 0"));

  // Wrong file type is refused before uploading.
  await pickFile('#hb-add', 0, 0, 'image/gif', 'a.gif');
  await sleep(120);
  check('wrong picture type not told', (await run("document.getElementById('toast').textContent")).includes('JPG, PNG or WebP'));
  check('wrong picture type still added a banner', await run("document.querySelectorAll('#hb-list .hb-ban').length") === 0);

  // Add the first main banner: 1600 x 900, 16:9.
  await pickFile('#hb-add', 1600, 900, 'image/png', 'hero.png');
  await until('first main banner added', "document.querySelectorAll('#hb-list .hb-ban').length === 1 && !document.getElementById('hb-add').disabled");
  check('add banner still says uploading', await run("document.getElementById('hb-add').textContent") === 'Add banner');
  check('first picture not shown', await run("document.querySelector('#hb-list .hb-pic img').getAttribute('src')") === '/uploads/pic1.png');
  check('unsaved note missing', await run(`document.getElementById('hb-state').textContent`) === 'Not saved yet');
  const opts = await run("[...document.querySelector('#hb-list select').options].map(o => o.textContent)");
  check('link choices missing: ' + JSON.stringify(opts), JSON.stringify(opts) === JSON.stringify(['Nowhere', 'All products', 'New products', 'Offers', 'Face', 'Hair', 'Another address']));
  const optVals = await run("[...document.querySelector('#hb-list select').options].map(o => o.value)");
  check('link values wrong: ' + JSON.stringify(optVals), optVals.includes('/shop') && optVals.includes('/shop?category=new-in') && optVals.includes('/shop?sale=true') && optVals.includes('/shop?category=face'));
  check('title fields missing', (await run("document.querySelector('#hb-list').textContent")).includes('Where does it go when tapped?') && (await run("document.querySelector('#hb-list').textContent")).includes('What does the picture say?'));
  check('sizes hint missing', (await run("document.querySelector('#hb-main-card').textContent")).includes('1600 × 900') && (await run("document.querySelector('#hb-main-card').textContent")).includes('1920 × 800'));
  check('side hint missing', (await run("document.querySelector('#hb-side-card').textContent")).includes('Optional. With it, your main banner takes two thirds of the row. Without it, the main banner takes the full width.'));

  // Main banner fields and preview without a side banner.
  await typeSel('#hb-list .hb-ban select', '/shop?category=face');
  await typeSel('#hb-list .hb-ban input[id^="hb-alt-"]', 'Face care sale');
  const pv1 = await run(`(() => {
    const hero = document.querySelector('.hb-pv-pc .hb-hero');
    const main = hero.querySelector('.hb-main'), mr = main.getBoundingClientRect(), hr = hero.getBoundingClientRect();
    return { withSide: hero.classList.contains('with-side'), ratio: mr.width / mr.height, width: mr.width / hr.width };
  })()`);
  check('preview should be full width without side: ' + JSON.stringify(pv1), !pv1.withSide && pv1.width > 0.98 && Math.abs(pv1.ratio - 16 / 9) < 0.03);
  check('phone preview missing', await run("!!document.querySelector('.hb-pv-phone .hb-hero')"));

  // A small main picture warns but is still allowed.
  await pickFile('#hb-add', 800, 450, 'image/png', 'small.png');
  await until('second main banner added', "document.querySelectorAll('#hb-list .hb-ban').length === 2 && !document.getElementById('hb-add').disabled");
  const warn = await run("document.querySelector('#hb-list .hb-ban:nth-child(2)').textContent");
  check('small picture warning missing: ' + warn, warn.includes('800 px wide') && warn.includes('1000 px'));
  check('big picture wrongly warned', !(await run("document.querySelector('#hb-list .hb-ban:nth-child(1)').textContent")).includes('px wide'));
  check('first Move up should be disabled', await run("document.querySelectorAll('#hb-list .hb-ban')[0].querySelector('.hb-acts button').disabled"));
  check('last Move down should be disabled', await run("[...document.querySelectorAll('#hb-list .hb-ban')[1].querySelectorAll('.hb-acts button')][1].disabled"));
  await typeSel('#hb-list .hb-ban:nth-child(2) input[id^="hb-alt-"]', 'Second banner');
  await run("[...document.querySelectorAll('#hb-list .hb-ban')[1].querySelectorAll('.hb-acts button')][0].click()");
  const altsAfterMove = await run(`[...document.querySelectorAll("#hb-list .hb-ban input[id^='hb-alt-']")].map(e => e.value)`);
  check('Move up did not change order: ' + JSON.stringify(altsAfterMove), altsAfterMove[0] === 'Second banner' && altsAfterMove[1] === 'Face care sale');
  check('more than one banner hint missing', (await run("document.querySelector('#hb-main-card').textContent")).includes('5 seconds'));

  // Add a side banner: 900 x 1010, 8:9.
  await pickFile('#hb-add-side', 900, 1010, 'image/png', 'side.png');
  await until('side banner added', "!!document.querySelector('#hb-side-card .hb-ban') && !document.getElementById('hb-add-side')");
  check('side warning should be hidden when main exists', await run("document.getElementById('hb-side-warn').offsetHeight === 0"));
  await choose('#hb-side-card select', '/shop?sale=true');
  await typeSel('#hb-side-card input[id^="hb-alt-"]', 'Offer side');
  const pv2 = await run(`(() => {
    const hero = document.querySelector('.hb-pv-pc .hb-hero');
    const main = hero.querySelector('.hb-main'), side = hero.querySelector('.hb-side');
    const mr = main.getBoundingClientRect(), sr = side.getBoundingClientRect(), hr = hero.getBoundingClientRect();
    return { withSide: hero.classList.contains('with-side'), mainShare: mr.width / hr.width, sideShare: sr.width / hr.width, sideRatio: sr.width / sr.height, sameTop: Math.abs(mr.top - sr.top) < 2, sameHeight: Math.abs(mr.height - sr.height) < 2 };
  })()`);
  check('desktop preview with side wrong: ' + JSON.stringify(pv2), pv2.withSide && Math.abs(pv2.mainShare - 2 / 3) < 0.03 && Math.abs(pv2.sideShare - 1 / 3) < 0.03 && Math.abs(pv2.sideRatio - 8 / 9) < 0.04 && pv2.sameTop && pv2.sameHeight);
  const pvPhone = await run(`(() => {
    const hero = document.querySelector('.hb-pv-phone .hb-hero');
    const mr = hero.querySelector('.hb-main').getBoundingClientRect(), sr = hero.querySelector('.hb-side').getBoundingClientRect();
    return { stacked: sr.top > mr.bottom - 2, sideRatio: sr.width / sr.height };
  })()`);
  check('phone preview with side wrong: ' + JSON.stringify(pvPhone), pvPhone.stacked && Math.abs(pvPhone.sideRatio - 8 / 9) < 0.04);

  // Limit of 6 main banners.
  for (let i = 0; i < 4; i++) {
    await pickFile('#hb-add', 1200, 800, 'image/png', 'more' + i + '.png');
    await until('main banner ' + (i + 3) + ' added', `document.querySelectorAll('#hb-list .hb-ban').length === ${i + 3} && (${i === 3 ? 'true' : "!document.getElementById('hb-add').disabled"})`);
  }
  check('Add banner should stop at 6', await run("document.getElementById('hb-add').disabled"));
  check('more than 6 main banners', await run("document.querySelectorAll('#hb-list .hb-ban').length") === 6);
  while (await run("document.querySelectorAll('#hb-list .hb-ban').length") > 2) {
    await run("[...document.querySelectorAll('#hb-list .hb-ban')].pop().querySelector('.ss-rm').click()");
  }
  check('could not remove down to two', await run("document.querySelectorAll('#hb-list .hb-ban').length") === 2);

  // Another address: bad links are stopped in the page (first banner is the moved one, key b2).
  await choose('#hb-list .hb-ban select', '__other');
  check('Another address box not shown', await run("!document.getElementById('hb-other-box-b2').hidden"));
  for (const bad of ['//evil.com', '/shop\\evil', 'javascript:alert(1)', 'http://example.com']) {
    await type('hb-other-b2', bad);
    await saveNo('bad link was sent: ' + bad);
    check('no error for bad link ' + bad, (await text('e-hb-other-b2')) !== '');
  }
  await type('hb-other-b2', '/shop?category=old');
  check('error stays after fixing link', await text('e-hb-other-b2') === '');

  // Failed save keeps everything typed.
  await run('window.failNext = true');
  await save();
  await until('failure told', "document.getElementById('toast').textContent.includes('Server is busy')");
  await until('button back', "!document.getElementById('hb-save').disabled");
  check('typed values lost after failed save', await run("document.getElementById('hb-other-b2').value") === '/shop?category=old');
  check('not still unsaved after failed save', await run(`document.getElementById('hb-state').textContent`) === 'Not saved yet');
  await saveOk('banners saved');
  let s = await last();
  check('save body shape wrong: ' + JSON.stringify(s), Array.isArray(s.main) && s.main.length === 2 && s.side && s.side.img === '/uploads/pic3.png');
  check('main fields wrong: ' + JSON.stringify(s && s.main), s.main[0].img === '/uploads/pic2.png' && s.main[0].link === '/shop?category=old' && s.main[0].alt === 'Second banner' && s.main[0].w === 800 && s.main[0].h === 450 &&
    s.main[1].img === '/uploads/pic1.png' && s.main[1].link === '/shop?category=face' && s.main[1].alt === 'Face care sale' && s.main[1].w === 1600 && s.main[1].h === 900);
  check('side fields wrong: ' + JSON.stringify(s && s.side), s.side.link === '/shop?sale=true' && s.side.alt === 'Offer side' && s.side.w === 900 && s.side.h === 1010);
  check('not told it is saved', await run(`document.getElementById('hb-state').textContent`) === 'Saved');

  // Saved unknown link comes back as Another address (e.g. category deleted later).
  await run("location.hash = '#/manage-shop'"); await sleep(150);
  await run("location.hash = '#/manage-shop/hero'");
  await until('page opens again', "!!document.getElementById('hb') && document.querySelectorAll('#hb-list .hb-ban').length === 2");
  check('unknown saved link not shown as Another address', await run("document.querySelector('#hb-list .hb-ban select').value") === '__other' && await run("document.getElementById('hb-other-box-b1').hidden") === false && await run("document.getElementById('hb-other-b1').value") === '/shop?category=old');
  check('saved link values lost on reload', await run("document.getElementById('hb-other-b1').value") === '/shop?category=old' && await run("[...document.querySelectorAll('#hb-list .hb-ban select')].map(s => s.value).includes('/shop?category=old')") === false);

  // Remove every main banner: side warning appears, preview falls back to slides, save is still allowed.
  await run("[...document.querySelectorAll('#hb-list .hb-ban')].forEach(b => b.querySelector('.ss-rm').click())");
  check('side warning missing when side has no main', await run("document.getElementById('hb-side-warn').offsetHeight > 0") && (await text('hb-side-warn')).includes("Add a main banner first. A side banner doesn't show alone."));
  check('empty main text missing after removal', (await run("document.querySelector('#hb-main-card').textContent")).includes('No banners yet. Your shop shows simple slides until you add one.'));
  const pvNoMain = await run(`(() => {
    const hero = document.querySelector('.hb-pv-pc .hb-hero');
    return { withSide: hero.classList.contains('with-side'), side: !!hero.querySelector('.hb-side'), note: hero.textContent };
  })()`);
  check('side banner should be ignored without main: ' + JSON.stringify(pvNoMain), !pvNoMain.withSide && !pvNoMain.side && pvNoMain.note.includes('simple slides'));
  await saveOk('side banner alone saved');
  s = await last();
  check('side alone body wrong: ' + JSON.stringify(s), s.main.length === 0 && s.side.img === '/uploads/pic3.png' && s.side.link === '/shop?sale=true');

  // Unsaved changes block leaving and switching shops; __dkLeaving lets beforeunload pass.
  await typeSel('#hb-side-card input[id^="hb-alt-"]', 'Changed side');
  check('panelHasUnsaved should be true', await run('panelHasUnsaved()') === true);
  const prevented = await run("(() => { const e = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(e); return e.defaultPrevented; })()");
  check('beforeunload not blocked when dirty', prevented === true);
  await run("location.hash = '#/manage-shop'"); await sleep(150);
  check('left without asking', await run('window.confirms') === 1 && await run('location.hash') === '#/manage-shop/hero');
  check('typing lost after staying', await run("document.getElementById('hb-side-card').querySelector('input[id^=\"hb-alt-\"]').value") === 'Changed side');
  await run("window.confirmAnswer = true; location.hash = '#/manage-shop'"); await sleep(150);
  check('could not leave', await run("!document.getElementById('hb')") && await run('window.confirms') === 2);
  await run("location.hash = '#/manage-shop/hero'");
  await until('opens after leaving', "!!document.getElementById('hb') && !!document.querySelector('#hb-side-card .hb-ban')");
  check('unsaved text kept after leaving', await run("document.querySelector('#hb-side-card input[id^=\"hb-alt-\"]').value") === 'Offer side');
  check('panelHasUnsaved should be false after reload', await run('panelHasUnsaved()') === false);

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
