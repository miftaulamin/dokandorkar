// Opens the dashboard in headless Chrome with a fake API: login, sign-up, shops,
// shop header, unsaved forms, 401/403, set-password link and log out.
// Run: node tests/login.test.mjs   (exit 0 ok, 1 failed, 77 Chrome not found)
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
  const KEY = '__fake_state', RKEY = '__fake_reqs';
  function defaultState() {
    return {
      loggedIn: false,
      user: { id: 1, name: 'Rahim <b>&"', login: '01712345678' },
      password: 'secret123',
      shops: [
        { id: 1, name: 'Shop One <b>&"', slug: 'shop-one', logo: '' },
        { id: 2, name: 'Second Shop', slug: 'second-shop', logo: '' }
      ],
      nextId: 10,
      product: {
        id: 7, merchant_id: 1, name: 'Old Product', bn: '', brand: '', category: '', description: '',
        price: 500, compare_price: 0, stock: 12, status: 'published', emoji: '🛍️', bg: '#f0edff',
        img: '', photos: [], variants: [], slug: 'old-product', seo_title: '', seo_desc: '', featured: false
      },
      savedProducts: [],
      failNextPut401: false,
      forbidShop: null,
      tokens: {
        goodtoken: { name: 'Link Person <b>', login: 'link@example.com', userId: 50, shopId: 50, shopName: 'Link Shop <i>', shopSlug: 'link-shop' }
      }
    };
  }
  function load() {
    try { const raw = sessionStorage.getItem(KEY); if (raw) return JSON.parse(raw); } catch (e) {}
    const d = defaultState();
    try { sessionStorage.setItem(KEY, JSON.stringify(d)); } catch (e) {}
    return d;
  }
  function save(s) { try { sessionStorage.setItem(KEY, JSON.stringify(s)); } catch (e) {} }
  function reqs() { try { return JSON.parse(sessionStorage.getItem(RKEY) || '[]'); } catch (e) { return []; } }
  function shopHeader(conf) {
    const h = conf.headers || {};
    if (h['X-Shop-Id'] !== undefined) return String(h['X-Shop-Id']);
    if (h['x-shop-id'] !== undefined) return String(h['x-shop-id']);
    return null;
  }
  function record(path, method, conf) {
    const list = reqs();
    list.push({ path: path, method: method, shop: shopHeader(conf) });
    try { sessionStorage.setItem(RKEY, JSON.stringify(list.slice(-400))); } catch (e) {}
  }
  function me(s) {
    return { user: { id: s.user.id, name: s.user.name, login: s.user.login },
      shops: s.shops.map(sh => ({ id: sh.id, name: sh.name, slug: sh.slug, logo: sh.logo || '' })) };
  }
  function json(b, status = 200, ms = 30) {
    return new Promise(r => setTimeout(() => r(new Response(JSON.stringify(b), { status: status, headers: { 'Content-Type': 'application/json' } })), ms));
  }
  function empty() {
    return { items: [], total: 0, pages: 1, counts: {}, summary: {}, categories: [], brands: [] };
  }
  window.confirm = (m) => {
    let log = [];
    try { log = JSON.parse(sessionStorage.getItem('__confirmLog') || '[]'); } catch (e) {}
    log.push(String(m));
    try { sessionStorage.setItem('__confirmLog', JSON.stringify(log)); } catch (e) {}
    return sessionStorage.getItem('__confirmAnswer') === '1';
  };
  window.fetch = (url, conf = {}) => {
    const u = new URL(String(url), 'http://x'), p = u.pathname;
    const method = String(conf.method || 'GET').toUpperCase();
    record(p, method, conf);
    let state = load();
    let body = {};
    if (conf.body && typeof conf.body === 'string') { try { body = JSON.parse(conf.body); } catch (e) { body = {}; } }
    if (p === '/api/auth/me') {
      if (!state.loggedIn) return json({ detail: 'Please log in' }, 401, 20);
      return json(me(state), 200, 20);
    }
    if (p === '/api/auth/login' && method === 'POST') {
      if (body.login === state.user.login && body.password === state.password) {
        state.loggedIn = true; save(state);
        return json(me(state), 200, 80);
      }
      return json({ detail: 'The mobile number, email or password is wrong' }, 401, 80);
    }
    if (p === '/api/auth/signup' && method === 'POST') {
      if (body.login === 'taken@example.com') return json({ detail: 'This mobile number or email already has an account. Log in instead.' }, 409);
      const id = ++state.nextId;
      const slug = String(body.shop_name || 'shop').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'shop';
      const shop = { id: id, name: String(body.shop_name || ''), slug: slug, logo: '' };
      state.user = { id: ++state.nextId, name: String(body.name || ''), login: String(body.login || '') };
      state.password = String(body.password || '');
      state.shops = [shop];
      state.lastSignup = body;
      state.loggedIn = true; save(state);
      return json(me(state), 201, 50);
    }
    if (p === '/api/auth/logout' && method === 'POST') {
      state.loggedIn = false; save(state);
      return new Promise(r => setTimeout(() => r(new Response(null, { status: 204 })), 30));
    }
    if (p === '/api/auth/shops' && method === 'POST') {
      if (!state.loggedIn) return json({ detail: 'Please log in' }, 401);
      const id = ++state.nextId;
      const slug = String(body.name || 'shop').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'shop';
      const shop = { id: id, name: String(body.name || ''), slug: slug, logo: '' };
      state.shops.push(shop);
      state.lastNewShop = body;
      save(state);
      return json(shop, 201, 50);
    }
    if (p === '/api/auth/password' && method === 'POST') {
      if (!state.loggedIn) return json({ detail: 'Please log in' }, 401);
      if (body.current !== state.password) return json({ detail: 'Your current password is wrong' }, 400);
      state.password = String(body.password || ''); save(state);
      return new Promise(r => setTimeout(() => r(new Response(null, { status: 204 })), 30));
    }
    if (p.indexOf('/api/auth/password-link/') === 0) {
      const token = decodeURIComponent(p.slice('/api/auth/password-link/'.length));
      const good = state.tokens && state.tokens[token];
      if (!good) return json({ detail: 'This link has expired. Ask for a new one.' }, 404, 40);
      if (method === 'GET') return json({ name: good.name, login: good.login }, 200, 40);
      state.user = { id: good.userId, name: good.name, login: good.login };
      state.password = String(body.password || '');
      state.shops = [{ id: good.shopId, name: good.shopName, slug: good.shopSlug, logo: '' }];
      state.loggedIn = true;
      state.lastSetPassword = { token: token, password: body.password };
      save(state);
      return json(me(state), 200, 50);
    }
    if (!state.loggedIn) return json({ detail: 'Please log in' }, 401, 20);
    const sh = shopHeader(conf);
    if (state.forbidShop && sh != null && String(state.forbidShop) === sh) {
      return json({ detail: "You can't open this shop" }, 403, 30);
    }
    if (p === '/api/shop') {
      const found = state.shops.filter(x => String(x.id) === sh)[0] || state.shops[0] || {};
      return json({
        name: found.name || '', tagline: '', logo: found.logo || '', phone: '', whatsapp: '', email: '',
        address: '', hours: '', icon: '', business_type: '', language: 'bn', show_sold: false,
        ask_email: false, promo_box: true, policy_tick: false, slug: found.slug || ''
      }, 200, 30);
    }
    if (p === '/api/products') return json(empty(), 200, 25);
    if (p === '/api/products/7') {
      if (method === 'GET') return json(state.product, 200, 25);
      if (method === 'PUT') {
        if (state.failNextPut401) {
          state.failNextPut401 = false; save(state);
          return json({ detail: 'Please log in' }, 401, 40);
        }
        state.savedProducts.push(body);
        state.product = Object.assign({}, state.product, body);
        save(state);
        return json(state.product, 200, 40);
      }
    }
    if (p === '/api/orders' || p === '/api/stock') return json(empty(), 200, 25);
    return json(empty(), 200, 25);
  };
})()`;

const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'login-'));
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
    for (let i = 0; i < 30; i++) {
      const d = await cmd('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
      if (d.error) {
        if (/context|navigated|destroyed/i.test(d.error.message || '')) { await sleep(100); continue; }
        throw new Error(d.error.message || expression);
      }
      const result = d.result;
      if (result.exceptionDetails) {
        const msg = result.exceptionDetails.exception?.description || result.exceptionDetails.text || expression;
        if (/context|navigated|destroyed/i.test(msg)) { await sleep(100); continue; }
        throw new Error(msg);
      }
      return result.result.value;
    }
    throw new Error('page kept navigating: ' + expression);
  };
  const runSafe = async expression => { try { return await run(expression); } catch (e) { return undefined; } };
  const until = async (what, expression) => {
    for (let i = 0; i < 100; i++) {
      try { if (await run(expression)) return; } catch { /* page reloading */ }
      await sleep(100);
    }
    throw new Error('Timed out: ' + what);
  };

  await cmd('Page.enable');
  await cmd('Runtime.enable');
  await cmd('Page.addScriptToEvaluateOnNewDocument', { source: stub });
  const file = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'index.html');
  const url = pathToFileURL(file).href;
  const check = (what, ok) => { if (!ok) problems.push(what); };
  const val = i => run(`document.getElementById('${i}').value`);
  const text = i => run(`(document.getElementById('${i}') || {}).textContent || ''`);
  const type = (i, v) => run(`(() => { const e = document.getElementById('${i}'); if (!e) return; e.value = ${JSON.stringify(v)}; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); })()`);
  const click = sel => run(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (e) e.click(); return !!e; })()`);
  const clickText = (sel, words) => run(`(() => { const e = [...document.querySelectorAll(${JSON.stringify(sel)})].find(x => x.textContent.includes(${JSON.stringify(words)})); if (e) e.click(); return !!e; })()`);
  const getReqs = () => run("JSON.parse(sessionStorage.getItem('__fake_reqs') || '[]')");
  const clearReqs = () => run("sessionStorage.removeItem('__fake_reqs')");
  const getState = () => run("JSON.parse(sessionStorage.getItem('__fake_state') || '{}')");
  const setState = s => run(`sessionStorage.setItem('__fake_state', ${JSON.stringify(JSON.stringify(s))})`);
  const confirmLog = () => run("JSON.parse(sessionStorage.getItem('__confirmLog') || '[]')");
  const confirmAnswer = v => run(`sessionStorage.setItem('__confirmAnswer', ${JSON.stringify(v ? '1' : '0')})`);
  const clearConfirmLog = () => run("sessionStorage.removeItem('__confirmLog')");
  const openShopMenu = async () => { await run("document.getElementById('shopmenu').hidden && document.getElementById('shopbtn').click()"); await until('shop menu open', "!document.getElementById('shopmenu').hidden"); };
  const openAvatarMenu = async () => { await run("document.getElementById('avatarmenu').hidden && document.getElementById('avatarbtn').click()"); await until('avatar menu open', "!document.getElementById('avatarmenu').hidden"); };

  // ---------- 1. Login screen and login ----------
  await cmd('Page.navigate', { url: url });
  await until('login screen', "!document.getElementById('auth').hidden && !!document.getElementById('au-login')");
  check('login screen is not a modal dialog', await run("document.getElementById('auth').getAttribute('role') === 'dialog' && document.getElementById('auth').getAttribute('aria-modal') === 'true'"));
  check('page is not inert behind login', await run("document.querySelector('.sidebar').inert === true"));
  check('first field not focused', await run("document.activeElement && document.activeElement.id") === 'au-login');
  check('hard-coded shop name still visible', await run("!document.querySelector('.shopname').textContent"));
  check('forgot line visible before asking', await run("document.getElementById('au-forgot-note').hidden"));
  await click('#au-forgot');
  check('forgot text wrong', await text('au-forgot-note') === 'Contact Dokandorkar support to get a new password link.');
  check('forgot line hidden after asking', !(await run("document.getElementById('au-forgot-note').hidden")));
  await cmd('Emulation.setDeviceMetricsOverride', { width: 360, height: 740, deviceScaleFactor: 1, mobile: true });
  check('login screen scrolls sideways at 360px', await run('document.documentElement.scrollWidth <= 360'));
  await cmd('Emulation.clearDeviceMetricsOverride');

  await type('au-login', '01712345678'); await type('au-password', 'wrongpass');
  await run("document.getElementById('au-submit').click()");
  check('button not disabled while sending', await run("document.getElementById('au-submit').disabled"));
  await until('wrong login error', "document.getElementById('au-err').textContent.includes('wrong')");
  check('wrong login text', await text('au-err') === 'The mobile number, email or password is wrong');
  check('button still disabled after error', !(await run("document.getElementById('au-submit').disabled")));

  await type('au-password', 'secret123');
  check('password starts hidden', await run("document.getElementById('au-password').type") === 'password');
  await click('#au-password ~ .auth-eye');
  check('show password failed', await run("document.getElementById('au-password').type") === 'text');
  await click('#au-password ~ .auth-eye');
  check('hide password failed', await run("document.getElementById('au-password').type") === 'password');
  await clearReqs();
  await run("document.getElementById('au-submit').click()");
  await until('panel after login', "document.body.classList.contains('booting') === false && document.getElementById('auth').hidden && !!document.getElementById('avatarbtn')");
  check('first shop name wrong or unescaped', await run("document.querySelector('.sidebar .shopname').textContent") === 'Shop One <b>&"');
  check('avatar letter wrong', await run("document.getElementById('avatarbtn').textContent") === 'R');
  await openAvatarMenu();
  check('full name not shown as text', await text('avatar-name') === 'Rahim <b>&"');
  check('name rendered as HTML', await run("document.getElementById('avatar-name').innerHTML.includes('&lt;b&gt;') && document.querySelectorAll('#avatar-name b').length === 0"));
  check('login shown in avatar menu', await text('avatar-login') === '01712345678');
  await run("document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))");
  check('escape did not close avatar menu', await run("document.getElementById('avatarmenu').hidden"));
  let reqs = await getReqs();
  check('auth calls sent a shop header', !reqs.filter(r => r.path.startsWith('/api/auth/')).some(r => r.shop !== null));
  check('panel calls had no X-Shop-Id', reqs.filter(r => !r.path.startsWith('/api/auth/')).length > 0 && reqs.filter(r => !r.path.startsWith('/api/auth/')).every(r => r.shop === '1'));
  check('shop id not saved to both storages', await run("sessionStorage.getItem('dk-shop') === '1' && localStorage.getItem('dk-shop') === '1'"));
  await openShopMenu();
  check('shop menu names unescaped', await run("document.getElementById('shopmenu').textContent.includes('Shop One <b>&\"') && document.querySelectorAll('#shopmenu b').length === 0"));
  const menuText = await text('shopmenu');
  check('shop menu actions missing: ' + menuText, menuText.includes('Add another shop') && menuText.includes('Change password') && menuText.includes('Log out'));
  check('current shop has no tick', await run("document.querySelectorAll('#shopmenu .shoptick').length === 1"));
  check('brand button aria-expanded wrong', await run("document.getElementById('shopbtn').getAttribute('aria-expanded')") === 'true');
  await run("document.body.click()");
  check('outside click did not close shop menu', await run("document.getElementById('shopmenu').hidden"));

  // ---------- 2. Switch shops without unsaved changes ----------
  await clearConfirmLog();
  await openShopMenu();
  await run("document.querySelector('#shopmenu [data-shop=\"2\"]').click()");
  await until('second shop after switch', "document.body && !document.body.classList.contains('booting') && document.querySelector('.sidebar .shopname').textContent === 'Second Shop'");
  check('asked about unsaved changes when there were none', (await confirmLog()).length === 0);
  check('shop 2 not saved to both storages', await run("sessionStorage.getItem('dk-shop') === '2' && localStorage.getItem('dk-shop') === '2'"));
  check('switch did not go to overview', await run('location.hash') === '#/overview');
  await clearReqs();
  await run("api('/api/shop').then(function(){ return true; })");
  reqs = await getReqs();
  check('shop 2 header not sent on panel calls', reqs.length > 0 && reqs.filter(r => !r.path.startsWith('/api/auth/')).every(r => r.shop === '2'));

  // ---------- 3. Unsaved product form: switch guard and 401 re-login ----------
  await run("location.hash = '#/products/edit/7'");
  await until('product form opens', "!!document.getElementById('f-name') && document.getElementById('f-name').value === 'Old Product'");
  await type('f-name', 'Changed name & <b>');
  await confirmAnswer(false);
  await clearConfirmLog();
  await openShopMenu();
  await run("document.querySelector('#shopmenu [data-shop=\"1\"]').click()");
  await sleep(250);
  check('asked before leaving unsaved form', (await confirmLog()).includes('Leave without saving? Your changes will be lost.'));
  check('left after saying no', await run('location.hash') === '#/products/edit/7' && await val('f-name') === 'Changed name & <b>');
  check('shop changed after saying no', await run("document.querySelector('.sidebar .shopname').textContent") === 'Second Shop');

  await run("(() => { const s = JSON.parse(sessionStorage.getItem('__fake_state')); s.failNextPut401 = true; sessionStorage.setItem('__fake_state', JSON.stringify(s)); })()");
  await run("document.getElementById('pf-save').click()");
  await until('login screen over unsaved form', "!document.getElementById('auth').hidden && !!document.getElementById('au-login')");
  check('typed product name lost under login screen', await val('f-name') === 'Changed name & <b>');
  check('product form was destroyed', await run("!!document.getElementById('f-name')"));
  await type('au-login', '01712345678'); await type('au-password', 'secret123');
  await run("document.getElementById('au-submit').click()");
  await until('login screen removed', "document.getElementById('auth').hidden");
  check('wrong message after logging in again', await text('toast') === "You're logged in again. Try once more.");
  check('typed product name lost after re-login', await val('f-name') === 'Changed name & <b>');
  check('save button not usable again', !(await run("document.getElementById('pf-save').disabled")));
  await run("document.getElementById('pf-save').click()");
  await until('product saved after re-login', "JSON.parse(sessionStorage.getItem('__fake_state')).savedProducts.length >= 1");
  check('saved the wrong product name', (await getState()).savedProducts[0].name === 'Changed name & <b>');

  await type('f-name', 'Dirty again');
  await confirmAnswer(true);
  await clearConfirmLog();
  await openShopMenu();
  await run("document.querySelector('#shopmenu [data-shop=\"1\"]').click()");
  await until('back to shop 1', "document.body && !document.body.classList.contains('booting') && document.querySelector('.sidebar .shopname').textContent === 'Shop One <b>&\"'");
  check('asked again before leaving', (await confirmLog()).length === 1 && (await confirmLog())[0] === 'Leave without saving? Your changes will be lost.');
  check('unsaved switch did not go to overview', await run('location.hash') === '#/overview');
  check('shop 1 not saved after switch', await run("sessionStorage.getItem('dk-shop') === '1' && localStorage.getItem('dk-shop') === '1'"));

  // ---------- 4. Change password, then log out ----------
  await openAvatarMenu();
  await clickText('#avatarmenu button', 'Change password');
  await until('change password dialog', "!!document.getElementById('cp-current')");
  await type('cp-current', 'badpass'); await type('cp-new', 'newsecret9');
  await run("document.getElementById('cp-submit').click()");
  await until('wrong current password error', "document.getElementById('cp-err').textContent === 'Your current password is wrong'");
  await type('cp-current', 'secret123');
  await run("document.getElementById('cp-submit').click()");
  await until('password changed', "!document.getElementById('cp-dlg').open");
  check('password was not changed', (await getState()).password === 'newsecret9');

  await clearConfirmLog();
  await clearReqs();
  await openShopMenu();
  await run("document.querySelector('#shopmenu .shopitem.danger').click()");
  await until('login screen after logout', "document.body && !document.getElementById('auth').hidden && !!document.getElementById('au-login')");
  check('dk-shop not cleared on log out', await run("sessionStorage.getItem('dk-shop') === null && localStorage.getItem('dk-shop') === null"));
  reqs = await getReqs();
  check('log out did not call POST /api/auth/logout', reqs.some(r => r.method === 'POST' && r.path === '/api/auth/logout' && r.shop === null));
  check('log out asked when nothing was unsaved', (await confirmLog()).length === 0);

  // ---------- 5. Expired set-password link, then sign up ----------
  await run("location.hash = '#/set-password/expired'");
  await until('expired link screen', "!document.getElementById('auth').hidden && document.getElementById('au-err').textContent.includes('expired')");
  check('expired link text', await text('au-err') === 'This link has expired. Ask for a new one.');
  check('expired link button missing', await run("[...document.querySelectorAll('#auth button')].some(b => b.textContent.trim() === 'Go to log in')"));
  await clickText('#auth button', 'Go to log in');
  await until('login after expired link', "!!document.getElementById('au-login')");
  check('token stayed in address', !(await run('location.hash')).includes('set-password'));

  await clickText('#auth button', 'New here? Open a shop');
  await until('sign up screen', "!!document.getElementById('au-shop') && !!document.getElementById('au-name')");
  check('sign up missing password hint', await run("document.body.textContent.includes('At least 8 characters')"));
  check('sign up business list missing', (await run("[...document.querySelectorAll('#au-kind option')].map(o => o.value)")).includes('Clothing and fashion'));
  check('sign up does not work as a real form', await run("document.getElementById('au-form').tagName === 'FORM'"));
  check('sign up autocomplete wrong', await run("document.getElementById('au-login').getAttribute('autocomplete')") === 'username' && await run("document.getElementById('au-password').getAttribute('autocomplete')") === 'new-password');
  await type('au-name', 'Nabin <i>&"'); await type('au-login', 'new@example.com'); await type('au-password', 'password1');
  await type('au-shop', 'Nabin <b> Shop'); await run("(() => { const e = document.getElementById('au-kind'); e.value = 'Clothing and fashion'; })()");
  await clearReqs();
  await run("document.getElementById('au-submit').click()");
  await until('new shop panel after sign up', "document.body && !document.body.classList.contains('booting') && document.querySelector('.sidebar .shopname').textContent === 'Nabin <b> Shop'");
  let st = await getState();
  const newShopId = String(st.shops[0].id);
  check('sign up went to wrong page', await run('location.hash') === '#/overview');
  check('sign up sent wrong body ' + JSON.stringify(st.lastSignup), st.lastSignup && st.lastSignup.name === 'Nabin <i>&"' && st.lastSignup.login === 'new@example.com' && st.lastSignup.password === 'password1' && st.lastSignup.shop_name === 'Nabin <b> Shop' && st.lastSignup.business_type === 'Clothing and fashion');
  reqs = await getReqs();
  check('sign up sent X-Shop-Id', reqs.filter(r => r.path.startsWith('/api/auth/signup')).every(r => r.shop === null));
  const panelAfterSignup = reqs.filter(r => !r.path.startsWith('/api/auth/'));
  check('new shop header not sent', panelAfterSignup.length > 0 && panelAfterSignup.every(r => r.shop === newShopId));
  await openAvatarMenu();
  check('sign up name not escaped', await text('avatar-name') === 'Nabin <i>&"' && await run("document.getElementById('avatar-name').innerHTML.includes('&lt;i&gt;')"));
  await run("document.body.click()");

  // Add another shop, Cancel then Make shop.
  await openShopMenu();
  await clickText('#shopmenu button', 'Add another shop');
  await until('add shop screen', "!document.getElementById('auth').hidden && document.getElementById('auth-title').textContent === 'Add another shop'");
  check('add shop missing Cancel', await run("[...document.querySelectorAll('#auth button')].some(b => b.textContent.trim() === 'Cancel')"));
  await clickText('#auth button', 'Cancel');
  await until('add shop cancelled', "document.getElementById('auth').hidden");
  check('cancel destroyed the panel', await run("document.querySelector('.sidebar .shopname').textContent === 'Nabin <b> Shop'"));
  await openShopMenu();
  await clickText('#shopmenu button', 'Add another shop');
  await until('add shop screen again', "!document.getElementById('auth').hidden && !!document.getElementById('au-shop')");
  await type('au-shop', 'Third Shop');
  await run("document.getElementById('au-submit').click()");
  await until('third shop opens', "document.body && !document.body.classList.contains('booting') && document.querySelector('.sidebar .shopname').textContent === 'Third Shop'");
  st = await getState();
  const thirdId = String(st.shops[1].id);
  check('two shops missing after add', st.shops.length === 2 && st.shops[1].name === 'Third Shop');
  check('third shop not saved to both storages', await run(`sessionStorage.getItem('dk-shop') === '${thirdId}' && localStorage.getItem('dk-shop') === '${thirdId}'`));
  check('add shop did not go to overview', await run('location.hash') === '#/overview');
  await openShopMenu();
  check('shop menu does not show both shops', await run("[...document.querySelectorAll('#shopmenu [data-shop]')].length === 2"));
  await run("document.body.click()");
  await clearReqs();
  await run("api('/api/shop').then(function(){ return true; })");
  reqs = await getReqs();
  check('second account panel calls lack its shop id', reqs.filter(r => !r.path.startsWith('/api/auth/')).length > 0 && reqs.filter(r => !r.path.startsWith('/api/auth/')).every(r => r.shop === thirdId));

  // ---------- 6. Set a password while logged in ----------
  await clearReqs();
  await run("location.hash = '#/set-password/goodtoken'");
  await until('set password screen', "!document.getElementById('auth').hidden && !!document.getElementById('au-password') && document.getElementById('auth').textContent.includes('Link Person')");
  check('set password does not show the account', (await text('auth')).includes('Link Person <b>') && (await text('auth')).includes('link@example.com'));
  check('set password name unescaped', await run("!document.querySelector('#auth b b') && document.getElementById('auth').querySelector('b').textContent === 'Link Person <b>'"));
  check('set password has more than one password field', await run("document.querySelectorAll('#auth input[type=password]').length === 1"));
  await type('au-password', 'linkpass1');
  await run("document.getElementById('au-submit').click()");
  await until('panel after set password', "document.getElementById('auth').hidden && document.body && !document.body.classList.contains('booting') && document.querySelector('.sidebar .shopname').textContent === 'Link Shop <i>'");
  check('token not removed from address', !(await run('location.hash')).includes('set-password') && await run('location.hash') === '#/overview');
  reqs = await getReqs();
  check('set-password calls sent X-Shop-Id', reqs.filter(r => r.path.startsWith('/api/auth/password-link/')).every(r => r.shop === null));
  check('set-password POST wrong', (await getState()).lastSetPassword && (await getState()).lastSetPassword.password === 'linkpass1');

  // ---------- 7. No shops -> make first shop ----------
  st = await getState();
  st.loggedIn = true; st.user = { id: 70, name: 'Solo Owner', login: 'solo@example.com' }; st.shops = [];
  await setState(st);
  await runSafe("location.hash = '#/overview'; location.reload()");
  await until('first shop screen', "!document.getElementById('auth').hidden && document.getElementById('auth-title').textContent === 'Make your first shop'");
  await type('au-shop', 'First Shop');
  await run("document.getElementById('au-submit').click()");
  await until('first shop opens', "document.body && !document.body.classList.contains('booting') && document.getElementById('auth').hidden && document.querySelector('.sidebar .shopname').textContent === 'First Shop'");
  check('first shop not created', (await getState()).shops.length === 1 && (await getState()).shops[0].name === 'First Shop');
  check('first shop not overview', await run('location.hash') === '#/overview');

  // ---------- 8. 403 drops the saved shop and reloads ----------
  st = await getState();
  st.loggedIn = true;
  st.user = { id: 1, name: 'Rahim <b>&"', login: '01712345678' };
  st.shops = [{ id: 1, name: 'Shop One <b>&"', slug: 'shop-one', logo: '' }, { id: 2, name: 'Second Shop', slug: 'second-shop', logo: '' }];
  st.forbidShop = null;
  await setState(st);
  await runSafe("sessionStorage.setItem('dk-shop', '1'); localStorage.setItem('dk-shop', '1'); location.hash = '#/overview'; location.reload()");
  await until('panel on shop 1 before 403', "document.body && !document.body.classList.contains('booting') && document.querySelector('.sidebar .shopname').textContent === 'Shop One <b>&\"'");
  await clearReqs();
  await run("window.__stillHere = 1; (() => { const s = JSON.parse(sessionStorage.getItem('__fake_state')); s.shops = [s.shops[1]]; s.forbidShop = '1'; sessionStorage.setItem('__fake_state', JSON.stringify(s)); })()");
  await run("api('/api/orders?per=1').catch(function(){})");
  await until('reloaded after 403 with another shop', "document.body && !document.body.classList.contains('booting') && document.querySelector('.sidebar .shopname').textContent === 'Second Shop'");
  check('403 did not drop saved shop', await run("sessionStorage.getItem('dk-shop') === '2' && localStorage.getItem('dk-shop') === '2'"));
  check('403 did not reload', await run("typeof window.__stillHere === 'undefined'"));

  // 360px panel has no sideways scroll
  await cmd('Emulation.setDeviceMetricsOverride', { width: 360, height: 740, deviceScaleFactor: 1, mobile: true });
  check('panel scrolls sideways at 360px', await run('document.documentElement.scrollWidth <= 360'));
  await cmd('Emulation.clearDeviceMetricsOverride');
} catch (e) {
  problems.push(e.message);
} finally {
  chrome.kill();
  await Promise.race([closed, sleep(3000)]);
  try { fs.rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch { /* temp folder */ }
}
console.log(problems.length ? 'FAILED\n' + problems.join('\n') : 'ok');
process.exit(problems.length ? 1 : 0);
