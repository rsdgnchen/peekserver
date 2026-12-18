"""服务模式真浏览器测试与探针。"""

import glob
import json
import os
import shutil
import subprocess
import tempfile

import peekserver as ds
from tests.helpers import (
    ServiceRunTestCase,
    _chrome_exe,
    _real_png_bytes,
    _run_probe_js,
)


def _run_plugin_bridge_probe(case, base, cookie):
    """跑 chat-demo 风格的 iframe bridge 探针（缺 node/puppeteer 时 skip）。"""
    node, exe = shutil.which("node"), _chrome_exe()
    core = "/tmp/node_modules/puppeteer-core"
    if not (node and exe and os.path.isdir(core)):
        case.skipTest("缺 node / puppeteer-core / chrome-headless-shell（装在 /tmp）")
    js = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await p.setCookie({ name: 'peekserver_session', value: COOKIE, url: BASE });
  await p.goto(BASE, { waitUntil: 'networkidle0' });
  await p.waitForSelector('[data-plugin="bridge-probe"]', { timeout: 5000 });
  await p.evaluate(() => document.querySelector('[data-plugin="bridge-probe"]').click());
  let frame = null;
  for (let i = 0; i < 80 && !frame; i++) {
    frame = p.frames().find(f => f.url().includes('/apps/bridge-probe/'));
    if (!frame) await new Promise(r => setTimeout(r, 100));
  }
  if (!frame) throw new Error('plugin frame not found');
  let text = '';
  for (let i = 0; i < 100; i++) {
    text = await frame.evaluate(() => {
      const n = document.getElementById('out');
      return n ? n.textContent : '';
    });
    if (text === 'hello-blob') break;
    await new Promise(r => setTimeout(r, 100));
  }
  const themeBefore = await frame.evaluate(() => document.getElementById('theme').textContent);
  await p.evaluate(() => document.getElementById('theme').click());
  await new Promise(r => setTimeout(r, 400));
  const themeAfter = await frame.evaluate(() => document.getElementById('theme').textContent);
  const stored = await p.evaluate(async () => {
    const r = await fetch('/api/plugins/bridge-probe/storage', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json',
                 'X-CSRF-Token': window.DS_CSRF },
      body: JSON.stringify({ op: 'get', store: 's', key: 'k' })
    });
    return await r.json();
  });
  await p.reload({ waitUntil: 'domcontentloaded' });
  await new Promise(r => setTimeout(r, 1200));
  const pluginAfterReload = await p.evaluate(() => {
    const host = document.getElementById('pluginView');
    const fr = document.getElementById('pluginFrame');
    return !!host && !host.hidden && !!fr && (fr.getAttribute('src') || '').includes('/apps/');
  });
  console.log(JSON.stringify({ text, stored, errs, themeBefore, themeAfter, pluginAfterReload }));
  await b.close();
})().catch(e => { console.error(String(e)); process.exit(1); });
"""
    js = (js.replace("CORE", json.dumps(core)).replace("EXE", json.dumps(exe))
          .replace("BASE", json.dumps(base)).replace("COOKIE", json.dumps(cookie)))
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
        path = f.name
    try:
        proc = subprocess.run([node, path], capture_output=True, text=True, timeout=120)
    finally:
        os.unlink(path)
    case.assertEqual(proc.returncode, 0, "bridge 探针失败: %s" % (proc.stderr or "")[-500:])
    return json.loads(proc.stdout.strip().splitlines()[-1])

def _run_plugin_blob_chunk_probe(case, base, cookie, size=3 * 1024 * 1024,
                                 chunk=1024 * 1024):
    """bridge 对大于块大小的 Blob 走分片会话（缺 node/puppeteer 时 skip）。"""
    node, exe = shutil.which("node"), _chrome_exe()
    core = "/tmp/node_modules/puppeteer-core"
    if not (node and exe and os.path.isdir(core)):
        case.skipTest("缺 node / puppeteer-core / chrome-headless-shell（装在 /tmp）")
    js = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await p.setCookie({ name: 'peekserver_session', value: COOKIE, url: BASE });
  await p.goto(BASE, { waitUntil: 'networkidle0' });
  await p.evaluate(function (chunk) {
    window.PEEK_BLOB_CHUNK = chunk;
    window.__chunkCalls = 0;
    const f = window.fetch;
    window.fetch = function (u, o) {
      if (String(u).indexOf('/blob/session/') >= 0) window.__chunkCalls++;
      return f(u, o);
    };
  }, CHUNKVALUE);
  await p.waitForSelector('[data-plugin="chunk-probe"]', { timeout: 5000 });
  await p.evaluate(() => document.querySelector('[data-plugin="chunk-probe"]').click());
  let frame = null;
  for (let i = 0; i < 80 && !frame; i++) {
    frame = p.frames().find(f => f.url().includes('/apps/chunk-probe/'));
    if (!frame) await new Promise(r => setTimeout(r, 100));
  }
  if (!frame) throw new Error('plugin frame not found');
  let text = '';
  for (let i = 0; i < 300; i++) {
    text = await frame.evaluate(() => {
      const n = document.getElementById('out');
      return n ? n.textContent : '';
    });
    if (text === SIZETEXT) break;
    await new Promise(r => setTimeout(r, 100));
  }
  const chunkCalls = await p.evaluate(() => window.__chunkCalls);
  const stored = await p.evaluate(async () => {
    const r = await fetch('/api/plugins/chunk-probe/storage', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json',
                 'X-CSRF-Token': window.DS_CSRF },
      body: JSON.stringify({ op: 'get', store: 's', key: 'big' })
    });
    return await r.json();
  });
  console.log(JSON.stringify({ text, chunkCalls, stored, errs }));
  await b.close();
})().catch(e => { console.error(String(e)); process.exit(1); });
"""
    js = (js.replace("CORE", json.dumps(core)).replace("EXE", json.dumps(exe))
          .replace("BASE", json.dumps(base)).replace("COOKIE", json.dumps(cookie))
          .replace("CHUNKVALUE", str(int(chunk)))
          .replace("SIZETEXT", json.dumps(str(int(size)))))
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
        path = f.name
    try:
        proc = subprocess.run([node, path], capture_output=True, text=True,
                              timeout=180)
    finally:
        os.unlink(path)
    case.assertEqual(proc.returncode, 0,
                     "分片探针失败: %s" % (proc.stderr or "")[-500:])
    return json.loads(proc.stdout.strip().splitlines()[-1])

def _run_legacy_import_probe(case, base, cookie):
    """A1 IndexedDB 旧数据在打开插件时提示并导入 A2（缺依赖时 skip）。"""
    node, exe = shutil.which("node"), _chrome_exe()
    core = "/tmp/node_modules/puppeteer-core"
    if not (node and exe and os.path.isdir(core)):
        case.skipTest("缺 node / puppeteer-core / chrome-headless-shell（装在 /tmp）")
    js = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await p.setCookie({ name: 'peekserver_session', value: COOKIE, url: BASE });
  await p.goto(BASE, { waitUntil: 'networkidle0' });
  await p.evaluate(() => new Promise((resolve, reject) => {
    const req = indexedDB.open('peek-plugin-storage', 1);
    req.onupgradeneeded = () => {
      req.result.createObjectStore('kv', { keyPath: 'k' });
    };
    req.onsuccess = () => {
      const db = req.result;
      const tx = db.transaction('kv', 'readwrite');
      const os = tx.objectStore('kv');
      os.put({ k: 'chat-demo\u0000sessions\u0000s1', v: { id: 's1', title: 'old' } });
      os.put({ k: 'chat-demo\u0000files\u0000f1',
               v: { id: 'f1', blob: new Blob(['legacy-blob'], { type: 'text/plain' }) } });
      os.put({ k: 'other\u0000sessions\u0000s9', v: { id: 's9' } });
      tx.oncomplete = () => { db.close(); resolve(true); };
      tx.onerror = () => reject(tx.error);
    };
    req.onerror = () => reject(req.error);
  }));
  await p.waitForSelector('[data-plugin="chat-demo"]', { timeout: 5000 });
  await p.evaluate(() => document.querySelector('[data-plugin="chat-demo"]').click());
  /* 旧数据导入提示在插件 pane 内横幅，不再开 pluginImportOv 弹层。*/
  await p.waitForFunction(() => {
    const b = document.getElementById('pluginBanner');
    return !!b && !b.hidden;
  }, { timeout: 8000 });
  const bannerText = await p.evaluate(
    () => document.getElementById('pluginBannerText').textContent);
  await p.evaluate(() => document.getElementById('pluginImportOk').click());
  let afterImportText = '';
  for (let i = 0; i < 300; i++) {
    afterImportText = await p.evaluate(
      () => document.getElementById('pluginBannerText').textContent);
    if (afterImportText.indexOf('已导入') === 0) break;
    await new Promise(r => setTimeout(r, 100));
  }
  const stored = await p.evaluate(async () => {
    async function get(store, key) {
      const r = await fetch('/api/plugins/chat-demo/storage', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json',
                   'X-CSRF-Token': window.DS_CSRF },
        body: JSON.stringify({ op: 'get', store: store, key: key })
      });
      return await r.json();
    }
    return { s: await get('sessions', 's1'), f: await get('files', 'f1') };
  });
  const legacyCount = await p.evaluate(() => new Promise((resolve) => {
    const req = indexedDB.open('peek-plugin-storage');
    req.onsuccess = () => {
      const db = req.result;
      const tx = db.transaction('kv', 'readonly');
      const rq = tx.objectStore('kv').count();
      rq.onsuccess = () => { const n = rq.result; db.close(); resolve(n); };
    };
  }));
  /* 导入完成后按钮变 close，点击收起横幅*/
  await p.evaluate(() => document.getElementById('pluginImportOk').click());
  const bannerClosed = await p.evaluate(
    () => document.getElementById('pluginBanner').hidden);
  await p.reload({ waitUntil: 'domcontentloaded' });
  await new Promise(r => setTimeout(r, 1500));
  const promptAgain = await p.evaluate(() => {
    const b = document.getElementById('pluginBanner');
    return !!(b && !b.hidden);
  });
  console.log(JSON.stringify({ bannerText, afterImportText, bannerClosed,
                               stored, legacyCount, promptAgain, errs }));
  await b.close();
})().catch(e => { console.error(String(e)); process.exit(1); });
"""
    js = (js.replace("CORE", json.dumps(core)).replace("EXE", json.dumps(exe))
          .replace("BASE", json.dumps(base)).replace("COOKIE", json.dumps(cookie)))
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
        path = f.name
    try:
        proc = subprocess.run([node, path], capture_output=True, text=True,
                              timeout=180)
    finally:
        os.unlink(path)
    case.assertEqual(proc.returncode, 0,
                     "导入探针失败: %s" % (proc.stderr or "")[-500:])
    return json.loads(proc.stdout.strip().splitlines()[-1])

_JS_MD_SVG_SERVICE_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  const svgResp = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  p.on('response', r => {
    if (r.url().indexOf('pic.svg') >= 0) {
      svgResp.push({ status: r.status(), url: r.url(),
        ctype: r.headers()['content-type'] || '',
        cd: r.headers()['content-disposition'] || '' });
    }
  });
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([
    p.waitForNavigation({ waitUntil: 'networkidle0' }),
    p.keyboard.press('Enter')
  ]);
  await p.waitForSelector('#content td.name a');
  await p.evaluate(() => {
    const a = [...document.querySelectorAll('#content td.name a')]
      .find(x => x.textContent === 'doc.md');
    if (!a) throw new Error('doc.md row missing');
    a.click();
  });
  await p.waitForSelector('#pvBody .md', { timeout: 5000 });
  await p.waitForFunction(() => {
    const im = document.querySelector('#pvBody .md img');
    return im && im.complete;
  }, { timeout: 5000 });
  await new Promise(r => setTimeout(r, 200));
  const out = await p.evaluate(() => {
    const md = document.querySelector('#pvBody .md');
    const im = md ? md.querySelector('img') : null;
    return {
      imgCount: md ? md.querySelectorAll('img').length : 0,
      src: im ? im.getAttribute('src') : null,
      naturalWidth: im ? im.naturalWidth : null,
      naturalHeight: im ? im.naturalHeight : null,
      xss: document.documentElement.dataset.xss || null
    };
  });
  out.responses = svgResp;
  out.errors = errs;
  console.log(JSON.stringify(out));
  await b.close();
})();
"""

_JS_NAV_SELECTION_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([p.waitForNavigation({ waitUntil: 'networkidle0' }),
                     p.keyboard.press('Enter')]);
  await p.waitForSelector('#content td.name a');
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const sel = () => p.$eval('#selN', e => e.textContent);
  const action = () => p.evaluate(() => ({
    trashHidden: document.getElementById('trashBtn').hidden,
    cutHidden: document.getElementById('cutBtn').hidden,
    pasteHidden: document.getElementById('pasteBtn').hidden
  }));
  const enterSub = async () => {
    await p.evaluate(() => {
      const a = [...document.querySelectorAll('#content a[data-enter]')]
        .find(x => x.textContent.trim() === 'sub');
      if (!a) throw new Error('sub missing');
      a.click();
    });
    await wait(450);
  };
  await p.click('#pickAll');
  await wait(150);
  const root = { sel: await sel(), ...(await action()) };
  await enterSub();
  const sub = { sel: await sel(), ...(await action()) };
  await p.click('#crumbUp');
  await wait(350);
  const back = { sel: await sel() };
  if (await p.$eval('#clearSel', e => !e.hidden)) {
    await p.click('#clearSel');
    await wait(100);
  }
  await p.evaluate(() => {
    const tr = [...document.querySelectorAll('#content tr')].find(r => {
      const a = r.querySelector('td.name a');
      return a && a.textContent.trim() === 'a.txt';
    });
    if (!tr) throw new Error('a.txt missing');
    tr.querySelector('input.cbx').click();
  });
  await wait(120);
  const cutSel = await sel();
  await p.click('#cutBtn');
  await wait(100);
  await enterSub();
  const afterCutNav = { sel: await sel(), ...(await action()) };
  await p.click('#pasteBtn');
  await p.waitForFunction(() => document.querySelector('#content') &&
    document.querySelector('#content').textContent.indexOf('a.txt') >= 0,
    { timeout: 10000 });
  const pasted = await p.evaluate(() =>
    document.querySelector('#content').textContent.indexOf('a.txt') >= 0);
  console.log(JSON.stringify({ root, sub, back, cutSel, afterCutNav, pasted,
                               errors: errs }));
  await b.close();
})();
"""

_JS_PASTE_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([p.waitForNavigation({ waitUntil: 'networkidle0' }),
                     p.keyboard.press('Enter')]);
  await p.waitForSelector('#content');
  const key = (shift) => p.evaluate((sh) => {
    const e = new KeyboardEvent('keydown', { key: 'v', ctrlKey: true,
      shiftKey: sh, bubbles: true, cancelable: true });
    document.body.dispatchEvent(e);
    return e.defaultPrevented;
  }, shift);
  const keydownPrevented = await key(false);
  const shiftPrevented = await key(true);
  await p.evaluate(() => {
    const dt = new DataTransfer();
    dt.items.add(new File(['pasted-content'], 'clip.txt', { type: 'text/plain' }));
    const e = new ClipboardEvent('paste', { bubbles: true, cancelable: true });
    Object.defineProperty(e, 'clipboardData', { value: dt });
    document.body.dispatchEvent(e);
  });
  await p.waitForFunction(() => document.querySelector('#content') &&
    document.querySelector('#content').textContent.indexOf('clip.txt') >= 0,
    { timeout: 10000 });
  await new Promise(r => setTimeout(r, 200));
  const sys = await p.evaluate(() => {
    const fake = {
      read: () => Promise.resolve([{
        types: ['image/png'],
        getType: () => Promise.resolve(new Blob(['pngbytes'], { type: 'image/png' }))
      }])
    };
    try {
      Object.defineProperty(navigator, 'clipboard', { value: fake, configurable: true });
    } catch (e) {
      try { navigator.clipboard.read = fake.read; } catch (e2) { return { err: String(e) }; }
    }
    const pb = document.getElementById('pasteBtn');
    const out = { ok: true, hidden: pb.hidden, disabled: pb.disabled, title: pb.title };
    pb.click();
    return out;
  });
  await new Promise(r => setTimeout(r, 500));
  let pngRows = false;
  try {
    await p.waitForFunction(() => /pasted-.*\.png/.test(
      document.querySelector('#content').textContent), { timeout: 8000 });
    pngRows = true;
  } catch (e) { pngRows = false; }
  await new Promise(r => setTimeout(r, 200));
  await p.evaluate(() => {
    const dt = new DataTransfer();
    dt.setData('text/plain', '# pasted md\n\nhello');
    const e = new ClipboardEvent('paste', { bubbles: true, cancelable: true });
    Object.defineProperty(e, 'clipboardData', { value: dt });
    document.body.dispatchEvent(e);
  });
  await p.waitForFunction(() => /pasted-.*\.md/.test(
    document.querySelector('#content').textContent), { timeout: 10000 });
  await new Promise(r => setTimeout(r, 1200));
  await p.evaluate(() => {
    const fake = {
      read: () => Promise.resolve([{
        types: ['text/plain'],
        getType: () => Promise.resolve(new Blob(['# mobile md'], { type: 'text/plain' }))
      }])
    };
    Object.defineProperty(navigator, 'clipboard', { value: fake, configurable: true });
    document.getElementById('pasteBtn').click();
  });
  await new Promise(r => setTimeout(r, 300));
  let mdRows = false;
  try {
    await p.waitForFunction(() => {
      const t = document.querySelector('#content').textContent;
      return (t.match(/pasted-\d{8}-\d{6}\.md/g) || []).length >= 2;
    }, { timeout: 10000 });
    mdRows = true;
  } catch (e) { mdRows = false; }
  const toastText = await p.evaluate(() => {
    const t = document.getElementById('toast');
    return t ? t.textContent : '';
  });
  const ui = await p.evaluate(() => {
    const pb = document.getElementById('pasteBtn');
    const nf = document.getElementById('newFolderBtn');
    return {
      before: !!(pb.compareDocumentPosition(nf) & Node.DOCUMENT_POSITION_FOLLOWING),
      title: pb.title
    };
  });
  const rows = await p.evaluate(() =>
    document.querySelector('#content').textContent.indexOf('clip.txt') >= 0);
  console.log(JSON.stringify({ keydownPrevented, shiftPrevented, sys, ui, rows,
                               pngRows, mdRows, toastText, errors: errs }));
  await b.close();
})();
"""

_JS_CLIPBOARD_ERROR_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([p.waitForNavigation({ waitUntil: 'networkidle0' }),
                     p.keyboard.press('Enter')]);
  await p.waitForSelector('#content');
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const install = (readTextBody) => p.evaluate((body) => {
    const denied = () => Promise.reject(Object.assign(new Error('denied'),
                                                     { name: 'NotAllowedError' }));
    const fake = {
      read: denied,
      readText: body === 'text' ? () => Promise.resolve('fallback text')
        : (body === 'empty' ? () => Promise.resolve('') : denied)
    };
    Object.defineProperty(navigator, 'clipboard', { value: fake, configurable: true });
    const t = document.getElementById('toast');
    if (t) t.textContent = '';
    document.getElementById('pasteBtn').click();
  }, readTextBody);
  await install('text');
  let fallback = false;
  try {
    await p.waitForFunction(() => /pasted-\d{8}-\d{6}\.md/.test(
      document.querySelector('#content').textContent), { timeout: 10000 });
    fallback = true;
  } catch (e) { fallback = false; }
  await wait(800);
  await install('denied');
  await wait(800);
  const permToast = await p.evaluate(() => document.getElementById('toast').textContent);
  await install('empty');
  await wait(800);
  const emptyToast = await p.evaluate(() => document.getElementById('toast').textContent);
  console.log(JSON.stringify({ fallback, permToast, emptyToast, errors: errs }));
  await b.close();
})();
"""

_JS_COPY_TEXT_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([p.waitForNavigation({ waitUntil: 'networkidle0' }),
                     p.keyboard.press('Enter')]);
  await p.waitForSelector('#content a[data-open]');
  const fake = await p.evaluate(() => {
    window.__copied = null;
    const writeText = (t) => { window.__copied = t; return Promise.resolve(); };
    try {
      Object.defineProperty(navigator, 'clipboard',
        { configurable: true, value: { writeText: writeText } });
      return { ok: true };
    } catch (e) {
      try { navigator.clipboard.writeText = writeText; return { ok: true }; }
      catch (e2) { return { ok: false, err: String(e2) }; }
    }
  });
  const open = async (name) => {
    await p.evaluate((n) => {
      const a = [...document.querySelectorAll('#content a[data-open]')]
        .find(x => x.textContent.trim() === n);
      if (!a) throw new Error('missing ' + n);
      a.click();
    }, name);
    await p.waitForFunction(() => {
      const b = document.getElementById('lbCopy');
      return b && !b.hidden && !b.disabled;
    }, { timeout: 8000 });
    await new Promise(r => setTimeout(r, 100));
  };
  await open('note.txt');
  await p.click('#lbCopy');
  await p.waitForFunction(() => window.__copied !== null, { timeout: 3000 });
  const txtCopy = await p.evaluate(() => window.__copied);
  await p.evaluate(() => { window.__copied = null; });
  await open('doc.md');
  await p.click('#lbCopy');
  await p.waitForFunction(() => window.__copied !== null, { timeout: 3000 });
  const mdCopy = await p.evaluate(() => window.__copied);
  await p.click('#lbEdit');
  await new Promise(r => setTimeout(r, 200));
  const editHidden = await p.evaluate(() => document.getElementById('lbCopy').hidden);
  await p.click('#lbEdit');
  await new Promise(r => setTimeout(r, 300));
  const afterEditHidden = await p.evaluate(() => document.getElementById('lbCopy').hidden);
  await p.setViewport({ width: 390, height: 844 });
  await open('note.txt');
  const mob = await p.evaluate(() => {
    const acts = document.getElementById('pvActs');
    const pane = document.getElementById('pvPane');
    const ar = acts.getBoundingClientRect(), pr = pane.getBoundingClientRect();
    return { actsRight: Math.round(ar.right), paneRight: Math.round(pr.right),
             docOverflow: document.documentElement.scrollWidth >
               document.documentElement.clientWidth + 1 };
  });
  console.log(JSON.stringify({ fake, txtCopy, mdCopy, editHidden,
                               afterEditHidden, mob, errors: errs }));
  await b.close();
})();
"""

_JS_FOLDER_DROP_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([p.waitForNavigation({ waitUntil: 'networkidle0' }),
                     p.keyboard.press('Enter')]);
  await p.waitForSelector('#content');
  await p.evaluate(() => {
    const fe = (name, text) => {
      const f = new File([text], name, { type: 'text/plain' });
      return {
        isFile: true, isDirectory: false, name,
        file: (ok, err) => setTimeout(() => ok(f), 0)
      };
    };
    const de = (name, children) => ({
      isFile: false, isDirectory: true, name,
      createReader: () => {
        let done = false;
        return {
          readEntries: (ok, err) => {
            if (done) { setTimeout(() => ok([]), 0); return; }
            done = true;
            setTimeout(() => ok(children), 0);
          }
        };
      }
    });
    const tree = [de('sub', [fe('a.txt', 'A'), de('empty', [])]),
                  fe('root.txt', 'R')];
    const dt = { types: ['Files'],
      items: tree.map(e => ({ kind: 'file', webkitGetAsEntry: () => e })),
      files: [] };
    const ev = new Event('drop', { bubbles: true, cancelable: true });
    Object.defineProperty(ev, 'dataTransfer', { value: dt });
    document.dispatchEvent(ev);
  });
  if (CONFLICTV) {
    await p.waitForSelector('#conflictOv.open', { timeout: 10000 });
  }
  const conflictName = await p.$eval('#conflictName', e => e.textContent.trim());
  if (CONFLICTV) {
    await p.click('#conflictOv [data-conflict="rename"]');
  }
  await p.waitForFunction((want) => document.getElementById('upBox').hidden &&
    document.querySelector('#content').textContent.indexOf(want) >= 0,
    { timeout: 20000 }, WAITV);
  const out = await p.evaluate(() => ({
    rows: [...document.querySelectorAll('#content td.name a')]
      .map(x => x.textContent.trim()),
    toast: document.getElementById('toast').textContent || ''
  }));
  out.conflictName = conflictName;
  out.errors = errs;
  console.log(JSON.stringify(out));
  await b.close();
})();
"""

_JS_SHARE_PREVIEW_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV, { waitUntil: 'networkidle0' });
  await p.waitForSelector('#content tbody tr', { timeout: 5000 });
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const clickRow = name => p.evaluate(n => {
    const a = [...document.querySelectorAll('#content tbody tr td.name a')]
      .find(x => x.textContent === n);
    if (!a) throw new Error(n + ' row missing');
    a.click();
  }, name);
  const out = {};
  await clickRow('a.txt');
  await p.waitForSelector('#pvBody pre.txt', { timeout: 5000 });
  out.text = await p.$eval('#pvBody pre.txt', e => e.textContent);
  out.iframe1 = await p.$$eval('#pvBody iframe', a => a.length);
  out.cap1 = await p.$eval('#lbCap', e => e.textContent);
  await p.click('#lbNext');
  await wait(400);
  out.next = await p.evaluate(() => ({
    img: !!document.querySelector('#pvBody img'),
    iframe: document.querySelectorAll('#pvBody iframe').length,
    cap: document.getElementById('lbCap').textContent
  }));
  await p.click('#lbNext');
  await wait(400);
  out.second = await p.evaluate(() => ({
    text: (document.querySelector('#pvBody pre.txt') || {}).textContent || '',
    iframe: document.querySelectorAll('#pvBody iframe').length,
    cap: document.getElementById('lbCap').textContent
  }));
  out.errors = errs;
  console.log(JSON.stringify(out));
  await b.close();
})();
"""

_JS_SHARE_SEARCH_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e)));
  p.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV, { waitUntil: 'networkidle0' });
  await p.waitForSelector('#content tbody tr', { timeout: 5000 });
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const S = () => p.evaluate(() => {
    const el = document.getElementById('sdrop'), q = document.getElementById('q');
    const cmd = document.querySelector('.cmd').getBoundingClientRect();
    const r = el.getBoundingClientRect();
    return {
      hidden: el.hidden, expanded: q.getAttribute('aria-expanded'),
      active: q.getAttribute('aria-activedescendant'),
      rows: [...el.querySelectorAll('.srow')].map(x => ({
        text: x.querySelector('.sname').textContent,
        kind: x.getAttribute('data-sdrop-kind'),
        on: x.classList.contains('on')
      })),
      secs: [...el.querySelectorAll('.ssec')].map(x => x.textContent),
      drop: { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width) },
      cmd: { x: Math.round(cmd.x), y: Math.round(cmd.y),
             w: Math.round(cmd.width), h: Math.round(cmd.height) }
    };
  });
  const out = { initial: await S() };
  await p.type('#q', '.'); await wait(300);
  out.typed = await S();
  await p.keyboard.press('ArrowDown'); await wait(80);
  out.down = await S();
  await p.keyboard.press('Enter'); await wait(450);
  out.afterOpen = await S();
  out.preview = await p.evaluate(() => ({
    pvMode: !!document.querySelector('.mn.pv-mode'),
    cap: (document.getElementById('lbCap') || {}).textContent || '',
    img: !!document.querySelector('#pvBody img')
  }));
  out.errors = errs;
  console.log(JSON.stringify(out));
  await b.close();
})();
"""

_JS_CMD_DROPDOWN_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([p.waitForNavigation({ waitUntil: 'networkidle0' }),
                     p.keyboard.press('Enter')]);
  await p.waitForSelector('#content tbody tr');
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const S = () => p.evaluate(() => {
    const el = document.getElementById('sdrop'), q = document.getElementById('q');
    const cmd = document.querySelector('.cmd').getBoundingClientRect();
    const r = el.getBoundingClientRect();
    return {
      hidden: el.hidden, expanded: q.getAttribute('aria-expanded'),
      active: q.getAttribute('aria-activedescendant'),
      q: q.value,
      hint: (document.getElementById('cmdHint') || {}).textContent.trim(),
      clearHidden: document.getElementById('qClear')
        ? document.getElementById('qClear').hidden : null,
      hintHidden: (document.getElementById('cmdHint') || {}).hidden,
      rows: [...el.querySelectorAll('.srow')].map(x => ({
        kind: x.getAttribute('data-sdrop-kind'),
        value: x.getAttribute('data-sdrop-value'),
        act: x.getAttribute('data-sdrop-act'),
        name: (x.querySelector('.sname') || {}).textContent || '',
        on: x.classList.contains('on'),
        aria: x.getAttribute('aria-selected')
      })),
      secs: [...el.querySelectorAll('.ssec')].map(x => x.textContent),
      foot: (el.querySelector('.sfoot') || {}).textContent || '',
      drop: { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width) },
      cmd: { x: Math.round(cmd.x), y: Math.round(cmd.y),
             w: Math.round(cmd.width), h: Math.round(cmd.height) }
    };
  });
  const toast = () => p.evaluate(
    () => (document.getElementById('toast') || {}).textContent || '');
  const setQ = (v) => p.evaluate((v) => {
    const q = document.getElementById('q');
    q.focus(); q.value = v;
    q.dispatchEvent(new Event('input', { bubbles: true }));
  }, v);
  const out = {};
  // 1) peekserver ac：命令区在前、文件在后、命令默认选中
  await setQ('peekserver ac'); await wait(250);
  out.ac = await S();
  // 2) 前缀 s → set 模板；Tab 补全 → peekserver set；补参数后 Enter 提交
  await setQ('peekserver s'); await wait(200);
  out.s = await S();
  await p.keyboard.press('Tab'); await wait(200);
  out.tabSet = await p.evaluate(() => ({
    q: document.getElementById('q').value,
    hidden: document.getElementById('sdrop').hidden,
    focus: document.activeElement && document.activeElement.id
  }));
  await p.type('#q', 'gba2 = .gba'); await wait(150);
  await p.keyboard.press('Enter'); await wait(450);
  out.afterSet = await S(); out.afterSet.toast = await toast();
  // 3) 前缀 u → unset 模板；Tab 补全、补参数、Enter 删除
  await setQ('peekserver u'); await wait(200);
  out.u = await S();
  await p.keyboard.press('Tab'); await wait(200);
  out.tabUnset = await p.evaluate(() => ({
    q: document.getElementById('q').value,
    hidden: document.getElementById('sdrop').hidden
  }));
  await p.type('#q', 'gba2'); await wait(150);
  await p.keyboard.press('Enter'); await wait(450);
  out.afterUnset = await S(); out.afterUnset.toast = await toast();
  // 4) Enter 激活默认 accent 行（显示当前强调色）
  await setQ('peekserver ac'); await wait(250);
  await p.keyboard.press('Enter'); await wait(450);
  out.afterShow = await S(); out.afterShow.toast = await toast();
  // 5) 真实鼠标点击 accent blue 行（验证 WCMD blur 延后与 click 激活）
  await setQ('peekserver ac'); await wait(250);
  await p.click('#sdrop .scmdrow[data-sdrop-value="peekserver accent blue"]');
  await wait(500);
  out.afterClickBlue = await S();
  out.afterClickBlue.toast = await toast();
  out.afterClickBlue.accent = await p.evaluate(
    () => document.documentElement.dataset.accent);
  // 6) peekserver axx：前缀不匹配 → 关闭下拉；Enter 仍走原提交/报错；Esc 恢复
  await setQ('peekserver axx'); await wait(200);
  out.axx = await S();
  await p.keyboard.press('Enter'); await wait(350);
  out.axxSubmit = await S(); out.axxSubmit.toast = await toast();
  await p.keyboard.press('Escape'); await wait(250);
  out.afterEsc = await S();
  // 7) Esc 先关下拉、再按一次退出 WCMD
  await setQ('peekserver ac'); await wait(250);
  await p.keyboard.press('Escape'); await wait(150);
  out.esc1 = await S();
  await p.keyboard.press('Escape'); await wait(200);
  out.esc2 = await S();
  // 8) 普通 ac 查询：不出命令，只有文件下拉
  await setQ('ac'); await wait(300);
  out.plain = await S();
  out.errors = errs;
  console.log(JSON.stringify(out));
  await b.close();
})();
"""

_JS_CMD_SLASH_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([p.waitForNavigation({ waitUntil: 'networkidle0' }),
                     p.keyboard.press('Enter')]);
  await p.waitForSelector('#content tbody tr');
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const S = () => p.evaluate(() => {
    const el = document.getElementById('sdrop'), q = document.getElementById('q');
    return {
      hidden: el.hidden, expanded: q.getAttribute('aria-expanded'),
      active: q.getAttribute('aria-activedescendant'), q: q.value,
      hint: (document.getElementById('cmdHint') || {}).textContent.trim(),
      rows: [...el.querySelectorAll('.srow')].map(x => ({
        kind: x.getAttribute('data-sdrop-kind'),
        value: x.getAttribute('data-sdrop-value'),
        act: x.getAttribute('data-sdrop-act'),
        name: (x.querySelector('.sname') || {}).textContent || '',
        on: x.classList.contains('on')
      })),
      secs: [...el.querySelectorAll('.ssec')].map(x => x.textContent),
      foot: (el.querySelector('.sfoot') || {}).textContent || ''
    };
  });
  const toast = () => p.evaluate(
    () => (document.getElementById('toast') || {}).textContent || '');
  const setQ = (v) => p.evaluate((v) => {
    const q = document.getElementById('q');
    q.focus(); q.value = v;
    q.dispatchEvent(new Event('input', { bubbles: true }));
  }, v);
  const out = {};
  // 1) /ac：斜杠命令短形式在前、匹配文件在后
  await setQ('/ac'); await wait(250);
  out.ac = await S();
  // 2) /s → set 模板；Tab 补全 /set；补参数 Enter 提交
  await setQ('/s'); await wait(200);
  out.s = await S();
  await p.keyboard.press('Tab'); await wait(200);
  out.tabSet = await p.evaluate(() => ({
    q: document.getElementById('q').value,
    hidden: document.getElementById('sdrop').hidden,
    focus: document.activeElement && document.activeElement.id
  }));
  await p.type('#q', 'gba2 = .gba'); await wait(150);
  await p.keyboard.press('Enter'); await wait(450);
  out.afterSet = await S(); out.afterSet.toast = await toast();
  // 3) /u → unset 模板；Tab 补全、补参数、Enter 删除
  await setQ('/u'); await wait(200);
  out.u = await S();
  await p.keyboard.press('Tab'); await wait(200);
  out.tabUnset = await p.evaluate(() => ({
    q: document.getElementById('q').value,
    hidden: document.getElementById('sdrop').hidden
  }));
  await p.type('#q', 'gba2'); await wait(150);
  await p.keyboard.press('Enter'); await wait(450);
  out.afterUnset = await S(); out.afterUnset.toast = await toast();
  // 4) /accent Enter 执行默认 run 行（显示当前强调色）
  await setQ('/accent'); await wait(250);
  await p.keyboard.press('Enter'); await wait(450);
  out.afterShow = await S(); out.afterShow.toast = await toast();
  // 5) 真实鼠标点击 /accent blue 行
  await setQ('/ac'); await wait(250);
  await p.click('#sdrop .scmdrow[data-sdrop-value="/accent blue"]');
  await wait(500);
  out.afterClickBlue = await S();
  out.afterClickBlue.toast = await toast();
  out.afterClickBlue.accent = await p.evaluate(
    () => document.documentElement.dataset.accent);
  // 6) /th 无命令：关闭下拉；Enter 仍走原提交/报错；Esc 恢复
  await setQ('/th'); await wait(200);
  out.th = await S();
  await p.keyboard.press('Enter'); await wait(350);
  out.thSubmit = await S(); out.thSubmit.toast = await toast();
  await p.keyboard.press('Escape'); await wait(250);
  out.afterEsc = await S();
  // 7) /ac：Esc 先关下拉、再按一次退出 WCMD
  await setQ('/ac'); await wait(250);
  await p.keyboard.press('Escape'); await wait(150);
  out.esc1 = await S();
  await p.keyboard.press('Escape'); await wait(200);
  out.esc2 = await S();
  // 8) 普通 ac 查询：不出命令，只出文件下拉
  await setQ('ac'); await wait(300);
  out.plain = await S();
  // 9) peekserver 兼容：仍展开规范形式命令
  await setQ('peekserver ac'); await wait(250);
  out.compat = await S();
  // 10) 单独 /：展开全部 8 条命令
  await setQ('/'); await wait(200);
  out.slashOnly = await S();
  out.errors = errs;
  console.log(JSON.stringify(out));
  await b.close();
})();
"""

_JS_TASK_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([
    p.waitForNavigation({ waitUntil: 'networkidle0' }),
    p.keyboard.press('Enter')
  ]);
  await p.evaluate(() => {
    const a = [...document.querySelectorAll('a[data-open]')].find(x => x.textContent === 'doc.md');
    if (!a) throw new Error('doc.md row missing');
    a.click();
  });
  await p.waitForSelector('#pvBody .md input.md-task', { timeout: 5000 });
  const state = () => p.evaluate(() => [...document.querySelectorAll('#pvBody input.md-task')]
    .map(x => ({ disabled: x.disabled, checked: x.checked })));
  const scroll = () => p.evaluate(() => {
    const m = document.querySelector('#pvBody .md');
    return m ? Math.round(m.scrollTop) : -1;
  });
  await p.evaluate(() => {
    const m = document.querySelector('#pvBody .md');
    m.scrollTop = m.scrollHeight;
  });
  await new Promise(r => setTimeout(r, 150));
  const before = await state();
  const readFile = () => p.evaluate(async () => {
    const f = (window.DS_FILES || []).find(x => x.n === 'doc.md');
    if (!f) return null;
    const r = await fetch(f.u, { cache: 'no-store' });
    return r.text();
  });
  await p.click('#pvBody input.md-task');
  const scroll1 = await scroll();
  await new Promise(r => setTimeout(r, 1000));
  const after = await state();
  const scrollAfter = await scroll();
  const file1 = await readFile();
  await p.click('#pvBody input.md-task');
  await new Promise(r => setTimeout(r, 1000));
  const after2 = await state();
  const scrollAfter2 = await scroll();
  const file2 = await readFile();
  console.log(JSON.stringify({ before, after, after2, scroll1, scrollAfter, scrollAfter2,
    file1, file2, errors: errs }));
  await b.close();
})();
"""

_JS_RENAME_BLUR_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([
    p.waitForNavigation({ waitUntil: 'networkidle0' }),
    p.keyboard.press('Enter')
  ]);
  await p.waitForSelector('#content td.name a[data-open]', { timeout: 5000 });
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const state = () => p.evaluate(() => ({
    mode: document.getElementById('cmdMode').textContent,
    modeHidden: document.getElementById('cmdMode').hidden,
    value: document.getElementById('q').value,
    placeholder: document.getElementById('q').placeholder,
    focus: document.activeElement
      ? (document.activeElement.id || document.activeElement.tagName) : ''
  }));
  const openByName = async name => {
    const links = await p.$$('#content td.name a[data-open]');
    for (const link of links) {
      if ((await link.evaluate(e => e.textContent)) === name) {
        await link.click();
        return true;
      }
    }
    return false;
  };
  /* 选中一个文件 → 预览里按 F2 开始 rename → 点另一个文件，应取消*/
  await p.click('#content [data-pick]');
  await openByName('one.txt');
  await p.waitForFunction(() => !document.getElementById('pv').hidden, { timeout: 5000 });
  await p.keyboard.press('F2');
  await p.waitForFunction(() => !document.getElementById('cmdMode').hidden, { timeout: 3000 });
  const before = await state();
  await openByName('two.txt');
  await wait(200);
  const afterPreview = await state();
  /* 关闭预览，再开 rename，然后点 DIR 行——应同样取消*/
  await p.keyboard.press('Escape');
  await wait(100);
  await openByName('one.txt');
  await p.waitForFunction(() => !document.getElementById('pv').hidden, { timeout: 5000 });
  await p.keyboard.press('F2');
  await p.waitForFunction(() => !document.getElementById('cmdMode').hidden, { timeout: 3000 });
  const beforeDir = await state();
  /* 单根默认折叠；先展开根节点，才能点到子目录行。*/
  await p.evaluate(() => {
    const car = document.querySelector('#fDir .car[data-root-tree]');
    if (car) car.click();
  });
  await wait(200);
  await p.click('#fDir [data-nav]');
  await wait(200);
  const afterDir = await state();
  console.log(JSON.stringify({ before, afterPreview, beforeDir, afterDir,
    errors: errs }));
  await b.close();
})();
"""

_JS_TRASH_RETENTION_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([
    p.waitForNavigation({ waitUntil: 'networkidle0' }),
    p.keyboard.press('Enter')
  ]);
  await p.waitForSelector('#fSys [data-trash]', { timeout: 5000 });
  await p.click('#fSys [data-trash]');
  await p.waitForSelector('#retTok', { timeout: 5000 });
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const state = () => p.evaluate(() => {
    const src = document.querySelector('#pager .ret-src');
    return {
      token: document.getElementById('retTok').textContent,
      src: src ? src.textContent : '',
      reset: !!document.getElementById('retReset'),
      hasOv: !!document.getElementById('retOv')    /* 弹层应不存在*/
    };
  });
  const waitTok = async label => {
    await p.waitForFunction(
      l => document.getElementById('retTok').textContent === l, { timeout: 5000 }, label);
  };
  const out = { initial: await state() };
  /* 四挡点击即生效，任何切换都不再弹确认*/
  await p.click('#retTok'); await waitTok('30 days');  out.set30 = await state();
  await p.click('#retTok'); await waitTok('180 days'); out.set180 = await state();
  await p.click('#retTok'); await waitTok('365 days'); out.set365 = await state();
  await p.click('#retTok'); await waitTok('off');      out.setOff = await state();
  await p.click('#retTok'); await waitTok('30 days');  out.backOn = await state();
  /* 390 宽：ui + reset 同时出现时底栏不得横向溢出*/
  await p.setViewport({ width: 390, height: 844 });
  await wait(200);
  out.mobile = await p.evaluate(() => {
    const pg = document.getElementById('pager');
    const box = document.querySelector('#pager .retbox');
    return {
      overflow: pg.scrollWidth - pg.clientWidth,
      src: document.querySelector('#pager .ret-src').textContent,
      reset: !!document.getElementById('retReset'),
      retVisible: box ? box.getBoundingClientRect().height > 1 : false
    };
  });
  await p.setViewport({ width: 1280, height: 900 });
  await wait(150);
  /* reset 回 config 7 也直接生效*/
  await p.click('#retReset');
  await waitTok('7 days');
  out.afterReset = await state();
  console.log(JSON.stringify(Object.assign({ errors: errs }, out)));
  await b.close();
})();
"""

_JS_LINES_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([
    p.waitForNavigation({ waitUntil: 'networkidle0' }),
    p.keyboard.press('Enter')
  ]);
  await p.waitForSelector('#content td.name a[data-open]', { timeout: 5000 });
  await p.evaluate(() => {
    const a = [...document.querySelectorAll('#content td.name a[data-open]')]
      .find(x => x.textContent === 'a.txt');
    if (!a) throw new Error('a.txt row missing');
    a.click();
  });
  await p.waitForSelector('#pvBody pre.txt', { timeout: 5000 });
  const out = {};
  out.lnBefore = await p.evaluate(() => !!document.querySelector('#pvBody pre.txt.ln'));
  await p.evaluate(() => document.getElementById('lbLines').click());
  await p.waitForFunction(() => document.querySelector('#pvBody pre.txt.ln'), { timeout: 5000 });
  out.lines = await p.evaluate(() => {
    const rows = [...document.querySelectorAll('#pvBody pre.txt.ln .lnr')];
    const pre = document.querySelector('#pvBody pre.txt.ln');
    const cs = getComputedStyle(rows[0], '::before');
    const pr = pre.getBoundingClientRect(), rr = rows[0].getBoundingClientRect();
    return {
      n: rows.length,
      first: rows[0].getAttribute('data-n'), second: rows[1].getAttribute('data-n'),
      pressed: document.getElementById('lbLines').getAttribute('aria-pressed'),
      reflowText: document.getElementById('lbReflow').textContent,
      padLeft: parseFloat(getComputedStyle(pre).paddingLeft),
      numLeft: rr.left + parseFloat(cs.left) - pr.left,
      numWidth: parseFloat(cs.width)
    };
  });
  await p.evaluate(() => document.getElementById('lbReflow').click());
  await p.waitForFunction(() => !document.querySelector('#pvBody pre.txt.ln'), { timeout: 5000 });
  out.afterReflow = await p.evaluate(() => ({
    ln: !!document.querySelector('#pvBody pre.txt.ln'),
    linesPressed: document.getElementById('lbLines').getAttribute('aria-pressed'),
    reflowPressed: document.getElementById('lbReflow').getAttribute('aria-pressed')
  }));
  await p.evaluate(() => document.getElementById('lbLines').click());
  await p.waitForFunction(() => document.querySelector('#pvBody pre.txt.ln'), { timeout: 5000 });
  out.afterLines = await p.evaluate(() => ({
    reflowText: document.getElementById('lbReflow').textContent,
    reflowPressed: document.getElementById('lbReflow').getAttribute('aria-pressed')
  }));
  console.log(JSON.stringify(Object.assign({ errors: errs }, out)));
  await b.close();
})();
"""

_JS_EDIT_LINES_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const out = {};
  const errs = [];

  async function login(p) {
    await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
    await p.type('input[name=password]', PASSV);
    await Promise.all([
      p.waitForNavigation({ waitUntil: 'networkidle0' }),
      p.keyboard.press('Enter')
    ]);
    await p.waitForSelector('#content td.name a[data-open]', { timeout: 5000 });
  }
  async function openCode(p) {
    await p.evaluate(() => {
      const a = [...document.querySelectorAll('#content td.name a[data-open]')]
        .find(x => x.textContent === 'code.py');
      if (!a) throw new Error('code.py row missing');
      a.click();
    });
    await p.waitForSelector('#pvBody pre.txt', { timeout: 5000 });
    await p.waitForFunction(() => {
      const b = document.getElementById('lbLines');
      return b && !b.hidden;
    }, { timeout: 5000 });
    await p.evaluate(() => {
      const b = document.getElementById('lbLines');
      if (b.getAttribute('aria-pressed') !== 'true') b.click();
    });
    await p.waitForSelector('#pvBody pre.txt.ln', { timeout: 5000 });
    await p.waitForFunction(() => {
      const b = document.getElementById('lbEdit');
      return b && !b.hidden && !b.disabled;
    }, { timeout: 5000 });
    await p.evaluate(() => document.getElementById('lbEdit').click());
    await p.waitForSelector('#pvBody .lb-ta', { timeout: 5000 });
  }

  const p = await b.newPage();
  const perr = [];
  p.on('pageerror', e => perr.push(String(e)));
  await p.setViewport({ width: 1280, height: 900 });
  await login(p);
  await openCode(p);
  await p.waitForSelector('#pvBody .lb-ln', { timeout: 5000 });
  await p.evaluate(() => {
    const ta = document.querySelector('#pvBody .lb-ta');
    ta.scrollTop = 0; ta.scrollLeft = 0;
  });
  out.desktop = await p.evaluate(() => {
    const ta = document.querySelector('#pvBody .lb-ta');
    const ln = document.querySelector('#pvBody .lb-ln');
    const cs = getComputedStyle(ln), ts = getComputedStyle(ta);
    const nums = ln.textContent.split('\n');
    return {
      gutter: !!ln, wrap: ta.getAttribute('wrap'),
      count: nums.length, first: nums[0], last: nums[nums.length - 1],
      lineHeight: cs.lineHeight, taLineHeight: ts.lineHeight,
      font: cs.fontFamily, taFont: ts.fontFamily,
      size: cs.fontSize, taSize: ts.fontSize,
      modeHidden: document.getElementById('pvhMode').hidden,
      modeText: document.getElementById('pvhMode').textContent,
      dirtyHidden: document.getElementById('pvhDirty').hidden,
      info: document.getElementById('pvInfo').textContent,
      infoDirty: document.getElementById('pvInfo').classList.contains('dirty'),
      outline: getComputedStyle(document.getElementById('pv')).outlineStyle,
      pressed: document.getElementById('lbLines').getAttribute('aria-pressed'),
      linesHidden: document.getElementById('lbLines').hidden
    };
  });
  out.scroll = await p.evaluate(() => {
    const ta = document.querySelector('#pvBody .lb-ta');
    ta.scrollTop = 120;
    ta.dispatchEvent(new Event('scroll'));
    const ln = document.querySelector('#pvBody .lb-ln');
    const lr = ln.getBoundingClientRect(), tr = ta.getBoundingClientRect();
    return { top: ta.scrollTop, lnTop: ln.scrollTop,
             delta: lr.top - tr.top, count: ln.textContent.split('\n').length };
  });
  out.bottom = await p.evaluate(() => {
    const ta = document.querySelector('#pvBody .lb-ta');
    ta.scrollTop = ta.scrollHeight;
    ta.dispatchEvent(new Event('scroll'));
    const ln = document.querySelector('#pvBody .lb-ln');
    const lr = ln.getBoundingClientRect(), tr = ta.getBoundingClientRect();
    return { top: ta.scrollTop, lnTop: ln.scrollTop, delta: lr.top - tr.top };
  });
  await p.click('#lbLines');
  out.off = await p.evaluate(() => ({
    gutter: !!document.querySelector('#pvBody .lb-ln'),
    wrap: document.querySelector('#pvBody .lb-ta').getAttribute('wrap'),
    pressed: document.getElementById('lbLines').getAttribute('aria-pressed'),
    hasClass: document.querySelector('#pvBody .lb-ed').classList.contains('has-ln')
  }));
  await p.click('#lbLines');
  await p.waitForSelector('#pvBody .lb-ln', { timeout: 5000 });
  await p.type('#pvBody .lb-ta', ' ');
  out.dirty = await p.evaluate(() => ({
    dirtyHidden: document.getElementById('pvhDirty').hidden,
    info: document.getElementById('pvInfo').textContent,
    infoDirty: document.getElementById('pvInfo').classList.contains('dirty')
  }));

  const m = await b.newPage();
  const merr = [];
  m.on('pageerror', e => merr.push(String(e)));
  await m.setViewport({ width: 390, height: 844 });
  await m.goto(URLV + '/', { waitUntil: 'networkidle0' });
  await m.waitForSelector('#content td.name a[data-open]', { timeout: 5000 });
  await openCode(m);
  out.mobile = await m.evaluate(() => ({
    gutter: !!document.querySelector('#pvBody .lb-ln'),
    wrap: document.querySelector('#pvBody .lb-ta').getAttribute('wrap'),
    linesHidden: document.getElementById('lbLines').hidden,
    modeHidden: document.getElementById('pvhMode').hidden,
    modeText: document.getElementById('pvhMode').textContent,
    dirtyHidden: document.getElementById('pvhDirty').hidden,
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth
  }));
  out.errors = errs.concat(perr, merr);
  console.log(JSON.stringify(out));
  await b.close();
})();
"""

_JS_CONFIRM_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  p.on('console', m => { if (m.type() === 'error') errs.push('console: ' + m.text()); });
  await p.setViewport({ width: 1440, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([
    p.waitForNavigation({ waitUntil: 'networkidle0' }),
    p.keyboard.press('Enter')
  ]);
  const wait = ms => new Promise(r => setTimeout(r, ms));
  await p.waitForSelector('#content tbody tr', { timeout: 5000 });
  const names = () => p.$$eval('#content tbody tr td.name a', a => a.map(x => x.textContent));
  const state = () => p.evaluate(() => ({
    rows: [...document.querySelectorAll('#content tbody tr td.name a')].map(x => x.textContent),
    askHidden: document.getElementById('cmdAsk').hidden,
    ask: document.getElementById('cmdAsk').textContent,
    modeHidden: document.getElementById('cmdMode').hidden,
    mode: document.getElementById('cmdMode').textContent,
    qHidden: document.getElementById('q').hidden,
    q: document.getElementById('q').value,
    clearHidden: document.getElementById('qClear')
      ? document.getElementById('qClear').hidden : null,
    hintHidden: (document.getElementById('cmdHint') || {}).hidden,
    actsHidden: document.getElementById('cmdActs').hidden,
    okText: document.getElementById('confirmOk').textContent,
    focus: document.activeElement && document.activeElement.id,
    toast: document.getElementById('toast').textContent,
  }));
  const pickName = n => p.evaluate(n => {
    const rows = [...document.querySelectorAll('#content tbody tr')];
    const row = rows.find(r => {
      const a = r.querySelector('td.name a');
      return a && a.textContent === n;
    });
    if (!row) return false;
    const cb = row.querySelector('[data-pick]');
    if (cb && !cb.checked) cb.click();
    return !!cb;
  }, n);
  const waitGone = async n => {
    for (let i = 0; i < 100; i++) {
      if (!(await names()).includes(n)) return true;
      await wait(100);
    }
    return false;
  };
  const out = {};
  out.initial = await names();
  /* 搜索词存在时显示清除 ×；进入 rename CMD / confirm 隐藏，Esc 恢复。*/
  await p.type('#q', '.txt'); await wait(300);
  out.searchClear = await state();
  await pickName('alpha.txt');
  await wait(150);
  await p.click('#renameBtn');
  await wait(150);
  out.cmdClear = await state();
  await p.keyboard.press('Escape');
  await wait(150);
  out.afterCmdEsc = await state();
  await pickName('alpha.txt');
  await wait(150);
  await p.click('#trashBtn');
  await wait(150);
  out.armed = await state();
  /* ←/→ 在 confirm 条内移焦；默认焦点 cancel*/
  await p.keyboard.press('ArrowRight');
  await wait(80);
  out.arrowRight = await p.evaluate(
    () => document.activeElement && document.activeElement.id);
  await p.keyboard.press('ArrowLeft');
  await wait(80);
  out.arrowLeft = await p.evaluate(
    () => document.activeElement && document.activeElement.id);
  /* Esc 取消：恢复搜索输入，文件不动*/
  await p.keyboard.press('Escape');
  await wait(150);
  out.afterEsc = await state();
  /* 选择变化取消：确认态下点全选，renderActionBar 检测签名变化即收确认*/
  await p.click('#trashBtn');
  await wait(150);
  await p.click('#pickAll');
  await wait(200);
  out.afterSelChange = await state();
  await p.click('#pickAll');                 /* 取消全选*/
  await wait(150);
  /* 指针确认：等过 220ms 臂延迟后点 #confirmOk*/
  await pickName('alpha.txt');
  await wait(100);
  await p.click('#trashBtn');
  await wait(320);
  out.beforePointer = await state();
  await p.click('#confirmOk');
  out.alphaGone = await waitGone('alpha.txt');
  await wait(200);
  out.afterPointer = await state();
  /* 键盘 y 确认*/
  await pickName('beta.txt');
  await wait(100);
  await p.click('#trashBtn');
  await wait(320);
  await p.keyboard.press('y');
  out.betaGone = await waitGone('beta.txt');
  await wait(200);
  out.afterY = await state();
  out.trash = await p.evaluate(async () => {
    const r = await fetch('/trash', { cache: 'no-store' });
    return await r.json();
  });
  /* 服务模式账户菜单两步——acctAction → acctConfirm/acctCancel，cancel 复位*/
  await p.click('#acctBtn');
  await wait(150);
  await p.click('#acctAction');
  await wait(150);
  out.acctArm = await p.evaluate(() => ({
    confirmHidden: document.getElementById('acctConfirm').hidden,
    cancelHidden: document.getElementById('acctCancel').hidden,
    actionHidden: document.getElementById('acctAction').hidden,
    confirmText: document.getElementById('acctConfirm').textContent,
    menuOpen: !document.getElementById('acctMenu').hidden,
    focus: document.activeElement && document.activeElement.id }));
  await p.click('#acctCancel');
  await wait(150);
  out.acctReset = await p.evaluate(() => ({
    confirmHidden: document.getElementById('acctConfirm').hidden,
    cancelHidden: document.getElementById('acctCancel').hidden,
    actionHidden: document.getElementById('acctAction').hidden,
    actionText: document.getElementById('acctAction').textContent,
    focus: document.activeElement && document.activeElement.id }));
  out.errors = errs;
  console.log(JSON.stringify(out));
  await b.close();
})().catch(e => { console.error(String(e)); process.exit(1); });
"""

_JS_PREVIEW_NAME_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([
    p.waitForNavigation({ waitUntil: 'networkidle0' }),
    p.keyboard.press('Enter')
  ]);
  await p.waitForSelector('#content td.name a[data-open]', { timeout: 5000 });
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const openByName = async name => {
    const links = await p.$$('#content td.name a[data-open]');
    for (const link of links) {
      if ((await link.evaluate(e => e.textContent)) === name) {
        await link.click();
        return true;
      }
    }
    return false;
  };
  const state = () => p.evaluate(() => {
    const cap = document.getElementById('lbCap');
    const s = getComputedStyle(cap);
    return {
      cmdMode: document.getElementById('cmdMode').textContent,
      cmdHidden: document.getElementById('cmdMode').hidden,
      q: document.getElementById('q').value,
      pvHidden: document.getElementById('pv').hidden,
      lbText: cap.textContent,
      lbRnr: cap.classList.contains('rn'),
      deco: s.textDecorationLine,
      decoColor: s.textDecorationColor,
      full: document.documentElement.classList.contains('pv-full')
    };
  });
  /* 不勾选任何文件，直接打开 one.txt 预览——目标应是预览文件而非选中项*/
  await openByName('one.txt');
  await p.waitForFunction(() => !document.getElementById('pv').hidden, { timeout: 5000 });
  const preview = await state();
  await p.click('#lbCap');
  await p.waitForFunction(() => !document.getElementById('cmdMode').hidden, { timeout: 3000 });
  const afterClick = await state();
  await p.keyboard.type('renamed.txt');
  await p.keyboard.press('Enter');
  /* B2：预览保持，列表 DOM 仍在后台（关闭预览才 render）；等预览头换成新名*/
  await p.waitForFunction(() => {
    const cap = document.getElementById('lbCap');
    return !document.getElementById('pv').hidden && cap &&
           cap.textContent === 'renamed.txt';
  }, { timeout: 5000 });
  const afterRename = await state();
  /* B2：预览应保持；若当前实现仍是 B1（已关闭），仅为后续步骤重新打开*/
  const ensurePreview = async name => {
    const hidden = await p.evaluate(() => document.getElementById('pv').hidden);
    if (hidden) await openByName(name);
    await p.waitForFunction(() => !document.getElementById('pv').hidden, { timeout: 5000 });
  };
  await ensurePreview('renamed.txt');
  /* Esc 只取消命令，预览保持*/
  await p.click('#lbCap');
  await p.waitForFunction(() => !document.getElementById('cmdMode').hidden, { timeout: 3000 });
  const beforeEsc = await state();
  await p.keyboard.press('Escape');
  await wait(150);
  const afterEsc = await state();
  await ensurePreview('renamed.txt');
  /* 全屏：入口隐藏且点击不响应*/
  await p.click('#lbFull');
  await wait(200);
  const beforeFullClick = await state();
  await p.click('#lbCap');
  await wait(200);
  const afterFullClick = await state();
  await p.click('#lbFull');
  await p.keyboard.press('Escape');
  console.log(JSON.stringify({ preview, afterClick, afterRename, beforeEsc, afterEsc,
    beforeFullClick, afterFullClick, errors: errs }));
  await b.close();
})();
"""

_JS_SYSTEM_EDITED_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  const out = {};
  p.on('pageerror', e => errs.push(String(e)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([
    p.waitForNavigation({ waitUntil: 'networkidle0' }),
    p.keyboard.press('Enter')
  ]);
  await p.waitForSelector('#fSys .frow', { timeout: 5000 });
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const pagerH = () => p.$eval('#pager', e => Math.round(e.getBoundingClientRect().height));
  const sepState = root => p.evaluate(r => {
    const el = document.querySelector(r);
    const btns = [...el.children].filter(
      x => (x.tagName === 'BUTTON' || x.tagName === 'A') && !x.hidden &&
           x.style.display !== 'none');
    const seps = [...el.children].filter(x => x.classList.contains('sep'));
    return { labels: btns.map(x => x.textContent), seps: seps.length,
             sepText: seps.length ? seps[0].textContent : '' };
  }, root);
  const state = () => p.evaluate(() => ({
    labels: [...document.querySelectorAll('#fSys .frow .lb2 bdi')].map(x => x.textContent),
    caret: !!document.querySelector('#fSys [data-shares] .car[data-sys-tree]'),
    leaf: !!document.querySelector('#fSys [data-trash] .car.leaf'),
    edited: !!document.querySelector('#fSys [data-edited]')
  }));
  out.initial = await state();
  out.dock = await p.evaluate(() => {
    const b = document.querySelector('#actionbar .b:not([hidden])');
    const s = getComputedStyle(b);
    return { borderTop: s.borderTopWidth, borderBottom: s.borderBottomStyle,
             background: s.backgroundColor, padding: s.padding, fontSize: s.fontSize };
  });
  out.pagerFiles = await pagerH();
  out.sepsInitial = await sepState('#actionbar > .sp:not(.pvacts)');
  await p.click('#content [data-pick]');
  await wait(150);
  out.sepsSelected = await sepState('#actionbar > .sp:not(.pvacts)');
  await p.click('#shareBtn');
  await p.waitForSelector('#shareOv.open', { timeout: 5000 });
  out.shareFooter = await sepState('#shareOv .smft .sp');
  out.titleInput = await p.evaluate(() => {
    const el = document.querySelector('#shareTitleIn');
    return { exists: !!el, placeholder: el && el.placeholder,
             maxlength: el && el.getAttribute('maxlength'),
             focused: document.activeElement === el,
             width: el ? Math.round(el.getBoundingClientRect().width) : 0 };
  });
  await p.type('#shareTitleIn', '设计稿交付');
  await wait(120);
  out.titleTyped = await p.evaluate(() => {
    const el = document.querySelector('#shareTitleIn');
    return { value: el.value, width: Math.round(el.getBoundingClientRect().width) };
  });
  out.bars = await p.evaluate(() => {
    const h = s => Math.round(document.querySelector(s).getBoundingClientRect().height);
    const bg = s => getComputedStyle(document.querySelector(s)).backgroundColor;
    return { tb: h('.tb'), cmd: h('.cmd'), smtb: h('#shareOv .smtb'),
             smcmd: h('#shareOv .smcmd'),
             tbBg: bg('.tb'), smtbBg: bg('#shareOv .smtb'),
             cmdBg: bg('.cmd'), smcmdBg: bg('#shareOv .smcmd'),
             smcmdFont: getComputedStyle(document.querySelector('#shareOv .smcmd')).fontSize };
  });
  out.normalShareEdit = await p.$eval('#shareEditText', b => b.textContent);
  out.shareClose = await p.evaluate(() => {
    const b = document.querySelector('#shareOv .smft [data-close]');
    const s = getComputedStyle(b);
    return { borderTop: s.borderTopWidth, borderBottom: s.borderBottomStyle,
             fontSize: s.fontSize };
  });
  await p.evaluate(() => document.querySelector('#utilClose').click());
  await wait(120);
  out.shareClosedByDot = await p.evaluate(
    () => !document.querySelector('#shareOv').classList.contains('open'));
  /* hosting 发布 footer 的 cancel · publish*/
  await p.click('#hostingBtn');
  await p.waitForSelector('#hostingOv.open', { timeout: 5000 });
  out.hostFooter = await sepState('#hostingOv .smft .sp');
  await p.evaluate(() => document.querySelector('#utilClose').click());
  await wait(120);
  /* 弹层 / 历史 footer / 历史行 / 手机详情抽屉的中点。
     确认类弹层只剩 conflictOv；同时验命令栏 #cmdActs 的 cancel · confirm 中点。*/
  out.modalSep = await sepState('#conflictOv .mft');
  out.cmdActsSep = await sepState('#cmdActs');
  out.histFoot = await sepState('#shareHistoryOv .smft .sp');
  out.xactsAll = await sepState('#xacts');
  out.xactsFolder = await p.evaluate(async () => {
    const op = document.querySelector('#xopen'), dl = document.querySelector('#xdl'),
          en = document.querySelector('#xenter');
    op.style.display = 'none'; dl.style.display = 'none'; en.style.display = '';
    await new Promise(r => setTimeout(r, 60));
    const acts = en.parentNode;
    const btns = [...acts.children].filter(
      x => (x.tagName === 'BUTTON' || x.tagName === 'A') && x.style.display !== 'none');
    const seps = [...acts.children].filter(x => x.classList.contains('sep'));
    const res = { labels: btns.map(x => x.textContent), seps: seps.length };
    op.style.display = ''; dl.style.display = ''; en.style.display = 'none';
    return res;
  });
  await wait(100);
  await p.evaluate(() => document.querySelector('#fSys [data-shares] .car[data-sys-tree]').click());
  await wait(150);
  out.collapsed = await state();
  await p.evaluate(() => document.querySelector('#fSys [data-shares] .car[data-sys-tree]').click());
  await wait(150);
  out.expanded = await state();
  await p.evaluate(() => document.querySelector('#fSys [data-trash]').click());
  await p.waitForSelector('#content table.trashlist tbody tr', { timeout: 5000 });
  out.pagerTrash = await pagerH();
  out.trash = await p.evaluate(() => {
    const t = document.querySelector('#content table.trashlist');
    const ths = [...t.querySelectorAll('thead th')];
    const tds = [...t.querySelectorAll('tbody tr:first-child td')];
    const norm = v => v === 'start' ? 'left' : (v === 'end' ? 'right' : v);
    return {
      headers: ths.map(x => x.textContent.trim()),
      aligns: ths.map((th, i) => [
        norm(getComputedStyle(th).textAlign), norm(getComputedStyle(tds[i]).textAlign)])
    };
  });
  await p.evaluate(() => document.querySelector('#fSys [data-shares]').click());
  await p.waitForSelector('#content table.sharelist tbody tr', { timeout: 5000 });
  out.pagerShares = await pagerH();
  out.sharesHeaders = await p.$$eval('#content table.sharelist thead th',
                                     a => a.map(x => x.textContent.trim()));
  /* 标题主行、两行行距、相对时间、列宽回到 token*/
  out.sharesRow = await p.evaluate(() => {
    const tr = document.querySelector('#content table.sharelist tbody tr');
    const td = tr.querySelector('td.name');
    const bdi = td.querySelector('bdi'), sub = td.querySelector('.sub');
    const ct = tr.querySelector('td.c-time');
    const table = document.querySelector('#content table.sharelist');
    return { label: bdi.textContent, sub: sub ? sub.textContent : '',
             bdiLine: parseFloat(getComputedStyle(bdi).lineHeight),
             subLine: sub ? parseFloat(getComputedStyle(sub).lineHeight) : 0,
             gap: sub ? Math.round(sub.getBoundingClientRect().top -
                                   bdi.getBoundingClientRect().bottom) : 0,
             created: ct.textContent, createdTitle: ct.getAttribute('title'),
             pickW: Math.round(document.querySelector(
               '#content table.sharelist thead th').getBoundingClientRect().width),
             tableX: Math.round(table.getBoundingClientRect().x),
             textX: Math.round(bdi.getBoundingClientRect().x),
             rowH: Math.round(tr.getBoundingClientRect().height) };
  });
  out.shareEdit = await p.$eval('#content table.sharelist tbody tr:first-child td.c-edit',
                                e => e.textContent.trim());
  await p.click('#content table.sharelist tbody tr:first-child [data-share-add]');
  await new Promise(r => setTimeout(r, 500));
  out.shareEditAfterAdd = await p.$eval(
    '#content table.sharelist tbody tr:first-child td.c-edit', e => e.textContent.trim());
  out.editAlign = await p.evaluate(() => {
    const th = document.querySelector('#content table.sharelist thead th.c-edit');
    const sep = document.querySelector('#content table.sharelist tbody tr:first-child .edit-sep');
    const a = th.getBoundingClientRect(), b = sep.getBoundingClientRect();
    return { th: a.left + a.width / 2, sep: b.left + b.width / 2 };
  });
  await p.click('#content table.sharelist tbody tr:first-child [data-share-act="close"]');
  await new Promise(r => setTimeout(r, 500));
  out.shareEditClosed = await p.$eval(
    '#content table.sharelist tbody tr:first-child td.c-edit', e => e.textContent.trim());
  await p.click('#content table.sharelist tbody tr:first-child [data-share-add]');
  await new Promise(r => setTimeout(r, 500));
  out.shareEditReopened = await p.$eval(
    '#content table.sharelist tbody tr:first-child td.c-edit', e => e.textContent.trim());
  await p.evaluate(() => document.querySelector('#fSys [data-edited]').click());
  await p.waitForSelector('#content table.editlist tbody tr', { timeout: 5000 });
  out.pagerEdited = await pagerH();
  out.table = await p.evaluate(() => {
    const t = document.querySelector('#content table.editlist');
    const ths = [...t.querySelectorAll('thead th')];
    const tds = [...t.querySelectorAll('tbody tr:first-child td')];
    const norm = v => v === 'start' ? 'left' : (v === 'end' ? 'right' : v);
    return {
      headers: ths.map(x => x.textContent.trim()),
      cells: tds.map(x => x.textContent.trim()),
      aligns: ths.map((th, i) => [
        norm(getComputedStyle(th).textAlign), norm(getComputedStyle(tds[i]).textAlign)]),
      clipped: tds[tds.length-1].scrollWidth > tds[tds.length-1].clientWidth + 1,
      checks: t.querySelectorAll('tbody [data-edited-pick]').length,
      pickAllDisabled: document.getElementById('pickAll').disabled
    };
  });
  /* 历史行 download/restore/delete 之间的中点（点开归档行触发真实 history）*/
  await p.evaluate(() => document.querySelector('#content table.editlist tbody tr:first-child').click());
  await p.waitForSelector('#shareHistoryOv.open .histrow', { timeout: 5000 });
  out.histRow = await p.evaluate(() => {
    const acts = document.querySelector('#shareHistoryList .histrow .acts');
    const btns = [...acts.children].filter(x => x.tagName === 'BUTTON' && !x.hidden);
    const seps = [...acts.children].filter(x => x.classList.contains('sep'));
    return { labels: btns.map(x => x.textContent), seps: seps.length };
  });
  await p.evaluate(
    () => document.querySelector('#shareHistoryOv [data-close="shareHistoryOv"]').click());
  await wait(150);
  await p.setViewport({ width: 390, height: 844 });
  await wait(300);
  out.mobile = await p.evaluate(() => {
    const t = document.querySelector('#content table.editlist');
    const vis = [...t.querySelectorAll('thead th')]
      .filter(x => getComputedStyle(x).display !== 'none')
      .map(x => x.textContent.trim());
    return { headers: vis,
      overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth };
  });
  await p.setViewport({ width: 1280, height: 900 });
  await wait(200);
  await p.click('#pickAll');
  await wait(100);
  out.picked = await p.evaluate(() => ({
    checked: document.querySelector('[data-edited-pick]').checked,
    deleteVisible: !document.getElementById('editDeleteBtn').hidden
  }));
  await p.click('#editDeleteBtn');
  await p.waitForFunction(() => !document.getElementById('cmdMode').hidden,
                          { timeout: 3000 });
  out.delConfirm = await p.evaluate(() => ({
    mode: document.getElementById('cmdMode').textContent,
    ask: document.getElementById('cmdAsk').textContent,
    qHidden: document.getElementById('q').hidden,
    actsHidden: document.getElementById('cmdActs').hidden,
    okText: document.getElementById('confirmOk').textContent,
    focus: document.activeElement && document.activeElement.id }));
  await wait(300);                       /* 指针确认有 ~220ms 臂延迟*/
  await p.click('#confirmOk');
  await p.waitForFunction(() => !document.querySelector('#content table.editlist'),
                          { timeout: 5000 });
  await wait(200);
  out.after = await p.evaluate(() => ({
    emptyText: (document.querySelector('#content .empty') || {}).textContent || '',
    edited: !!document.querySelector('#fSys [data-edited]'),
    caret: !!document.querySelector('#fSys [data-shares] .car[data-sys-tree]')
  }));
  out.errors = errs;
  console.log(JSON.stringify(out));
  await b.close();
})();
"""

_JS_EDITED_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([
    p.waitForNavigation({ waitUntil: 'networkidle0' }),
    p.keyboard.press('Enter')
  ]);
  await p.waitForSelector('#fSys [data-shares]');
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const state = () => p.evaluate(() => {
    const row = document.querySelector('#fSys [data-edited]');
    return { edited: !!row, text: row ? row.textContent.trim() : '' };
  });
  const before = await state();
  const p2 = await b.newPage();
  await p2.goto(URLV + SHAREV, { waitUntil: 'networkidle0' });
  await p2.waitForSelector('#content table.filelist tbody tr');
  const info = await p2.evaluate(() => ({
    csrf: window.DS_CSRF, base: window.DS_BASE,
    mt: window.DS_FILES[0].mt, k: window.DS_FILES[0].k }));
  const edit = await p2.evaluate(async (info, content) => {
    const r = await fetch(info.base + '/w/' + info.k, { method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': info.csrf },
      body: JSON.stringify({ content: content, mt: info.mt, editor: 'qa' }) });
    return await r.json();
  }, info, NEWC);
  await p.evaluate(() => document.querySelector('#fSys [data-shares]').click());
  await wait(400);
  const after = await state();
  console.log(JSON.stringify({ before, edit, after, errors: errs }));
  await b.close();
})();
"""

_JS_SERVICE_WATCH_FOCUS = r"""
const puppeteer = require(CORE);
const fs = require('fs');
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([
    p.waitForNavigation({ waitUntil: 'networkidle0' }),
    p.keyboard.press('Enter')
  ]);
  await p.waitForSelector('#content td.name a');
  await p.focus('#q');
  const focused = await p.evaluate(() => document.activeElement &&
                                        document.activeElement.id);
  const names = () => p.evaluate(() =>
    [...document.querySelectorAll('#content td.name a')].map(a => a.textContent));
  const before = await names();
  fs.writeFileSync(DIRV + '/focus-late.txt', 'focus');
  let after = before;
  for (let i = 0; i < 24; i++) {
    await new Promise(r => setTimeout(r, 500));
    after = await names();
    if (after.indexOf('focus-late.txt') >= 0) break;
  }
  const focusedAfter = await p.evaluate(() => document.activeElement &&
                                             document.activeElement.id);
  console.log(JSON.stringify({ before, after, focused, focusedAfter,
                               errors: errs }));
  await b.close();
})();
"""

_JS_ONLINE_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  const pv = [];
  p.on('response', r => {
    if (r.url().indexOf('/pv/') >= 0) {
      pv.push({ csp: r.headers()['content-security-policy'] || '' });
    }
  });
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([
    p.waitForNavigation({ waitUntil: 'networkidle0' }),
    p.keyboard.press('Enter')
  ]);
  await p.waitForSelector('#content td.name a');
  await p.evaluate(() => {
    const a = [...document.querySelectorAll('#content td.name a')]
      .find(x => /\.html$/.test(x.textContent));
    a.click();
  });
  await p.waitForSelector('#pvBody iframe');
  await new Promise(r => setTimeout(r, 300));
  const src = () => p.$eval('#pvBody iframe', e => e.src);
  const btn = () => p.$eval('#lbNet', e => ({
    hidden: e.hidden, pressed: e.getAttribute('aria-pressed'),
    text: e.textContent }));
  const before = { src: await src(), btn: await btn() };
  const offCsp = pv.length ? pv[pv.length - 1].csp : '';
  await p.click('#lbNet');
  await new Promise(r => setTimeout(r, 500));
  const afterOn = { src: await src(), btn: await btn() };
  const onCsp = pv.length ? pv[pv.length - 1].csp : '';
  await p.click('#lbNet');
  await new Promise(r => setTimeout(r, 500));
  const afterOff = { src: await src(), btn: await btn() };
  const facts = await p.evaluate(() => {
    const root = document.querySelector('.pvh-facts');
    const btns = [...root.children].filter(n =>
      (n.tagName === 'BUTTON' || n.tagName === 'A') && !n.hidden &&
      n.style.display !== 'none' && (n.textContent || '').trim() !== '');
    const seps = [...root.children].filter(n => n.classList.contains('sep'));
    return {
      labels: btns.map(b => b.textContent.trim()),
      seps: seps.length,
      sepText: seps.length ? seps[0].textContent : ''
    };
  });
  console.log(JSON.stringify({ before, afterOn, afterOff, facts, offCsp, onCsp,
                               errors: errs }));
  await b.close();
})();
"""

_JS_PREVIEW_SHARE_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([
    p.waitForNavigation({ waitUntil: 'networkidle0' }),
    p.keyboard.press('Enter')
  ]);
  const openFile = name => p.evaluate(n => {
    const a = [...document.querySelectorAll('a[data-open]')].find(x => x.textContent === n);
    if (!a) throw new Error(n + ' row missing');
    a.click();
  }, name);
  const out = {};
  await openFile('note.txt');
  await p.waitForSelector('#pvBody pre.txt', { timeout: 5000 });
  await p.waitForSelector('#lbShare:not([hidden])', { timeout: 3000 });
  out.btn = await p.evaluate(() => {
    const b = document.getElementById('lbShare'), s = getComputedStyle(b);
    return { borderTop: s.borderTopWidth, borderBottom: s.borderBottomStyle,
             fontSize: s.fontSize };
  });
  await p.click('#lbShare');
  await p.waitForSelector('#shareOv.open', { timeout: 3000 });
  out.txtModal = await p.evaluate(() => ({
    count: document.getElementById('shareSelN').textContent,
    edit: document.getElementById('shareEditText').textContent,
    groupHidden: document.getElementById('shareEditGroup').hidden
  }));
  await p.click('#shareOv .smft [data-close]');
  await new Promise(r => setTimeout(r, 150));
  await p.click('#lbEdit');
  await p.waitForSelector('#pvBody .lb-ta', { timeout: 5000 });
  out.editHidden = await p.evaluate(() => document.getElementById('lbShare').hidden);
  await p.click('#lbEdit');
  await new Promise(r => setTimeout(r, 250));
  await p.click('#lbClose');
  await new Promise(r => setTimeout(r, 250));
  await openFile('page.html');
  await p.waitForSelector('#pvBody iframe', { timeout: 5000 });
  await p.waitForSelector('#lbShare:not([hidden])', { timeout: 3000 });
  await p.click('#lbShare');
  await p.waitForSelector('#shareOv.open', { timeout: 3000 });
  out.htmlModal = await p.evaluate(() => ({
    edit: document.getElementById('shareEditText').textContent,
    groupHidden: document.getElementById('shareEditGroup').hidden
  }));
  out.errors = errs;
  console.log(JSON.stringify(out));
  await b.close();
})();
"""

class TestServiceBrowser(ServiceRunTestCase):
    """服务模式真浏览器用例。"""

    def test_plugin_storage_bridge_roundtrip(self):
        """iframe 通过父页 bridge 写 Blob/对象，再从服务端读回 Blob。"""
        folder = self._write_plugin(name="bridge-probe",
                                    manifest={"title": "Bridge probe"})
        with open(os.path.join(folder, "assets", "index.html"), "w",
                  encoding="utf-8") as fh:
            fh.write("""<!doctype html><body><div id="out">wait</div><div id="theme">?</div>
<script src="probe.js"></script></body>""")
        with open(os.path.join(folder, "assets", "probe.js"), "w",
                  encoding="utf-8") as fh:
            fh.write("""var port=null;
function say(t){document.getElementById('out').textContent=t;}
window.addEventListener('message',function(e){
  if(!e.data||e.data.peek!==1||e.data.kind!=='ready'||!e.ports[0])return;
  port=e.ports[0];port.start();port.onmessage=function(ev){
    var m=ev.data||{};
    if(m.t==="theme"){document.getElementById('theme').textContent=m.theme;return;}
    if(m.id===1){
      if(!m.ok){say('put-fail:'+m.error);return;}
      port.postMessage({t:'req',id:2,op:'get',args:{store:'s',key:'k'}});
    } else if(m.id===2){
      if(!m.ok){say('get-fail:'+m.error);return;}
      var v=m.value||{};
      if(v.blob instanceof Blob){v.blob.text().then(function(t){say(t);},function(){say('blob-error');});}
      else say('not-blob');
    }
  };
  var blob=new Blob(['hello-blob'],{type:'text/plain'});
  port.postMessage({t:'req',id:1,op:'put',args:{store:'s',key:'k',
    value:{s:'x',blob:blob}}});
});
window.parent.postMessage({peek:1,kind:'hello'},'*');""")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        cookie = next(c.value for c in opener.jar
                      if c.name == "peekserver_session")
        report = _run_plugin_bridge_probe(self, base, cookie)
        self.assertEqual(report["errs"], [], report)
        self.assertEqual(report["text"], "hello-blob", report)
        self.assertEqual(report["themeBefore"], "light", report)
        self.assertEqual(report["themeAfter"], "dark", report)
        self.assertTrue(report["pluginAfterReload"], report)
        stored = report["stored"]
        self.assertTrue(stored.get("found"), stored)
        blob = stored.get("value", {}).get("blob", {})
        # 新写入走独立 blob，值里只留引用；读取还原 Blob 已由 probe 的
        # text === "hello-blob" 覆盖。
        self.assertIn("__peek_blob_ref__", blob, stored)
        self.assertEqual(blob["__peek_blob_ref__"].get("size"), 10, stored)
        self.assertTrue(blob["__peek_blob_ref__"].get("id"), stored)


    def test_plugin_blob_chunked_bridge_roundtrip(self):
        """>块大小的 Blob 经 bridge 分片上传，读回字节数一致。"""
        size = 3 * 1024 * 1024
        folder = self._write_plugin(name="chunk-probe",
                                    manifest={"title": "Chunk probe"})
        with open(os.path.join(folder, "assets", "index.html"), "w",
                  encoding="utf-8") as fh:
            fh.write("<!doctype html><body><div id=\"out\">wait</div>"
                     "<script src=\"probe.js\"></script></body>")
        probe = """var port=null;
function say(t){var n=document.getElementById('out');if(n)n.textContent=t;}
window.addEventListener('message',function(e){
  if(!e.data||e.data.peek!==1||e.data.kind!=='ready'||!e.ports[0])return;
  port=e.ports[0];port.start();
  port.onmessage=function(ev){
    var m=ev.data||{};
    if(m.id===1){
      if(!m.ok){say('put-fail:'+(m.error||''));return;}
      port.postMessage({t:'req',id:2,op:'get',args:{store:'s',key:'big'}});
    }else if(m.id===2){
      if(!m.ok){say('get-fail:'+(m.error||''));return;}
      var b=(m.value||{}).blob;
      if(b instanceof Blob){
        b.arrayBuffer().then(function(buf){say(String(buf.byteLength));},
                             function(){say('blob-error');});
      }else say('not-blob');
    }
  };
  var blob=new Blob([new Uint8Array(%d)],{type:'application/octet-stream'});
  port.postMessage({t:'req',id:1,op:'put',args:{store:'s',key:'big',value:{blob:blob}}});
});
window.parent.postMessage({peek:1,kind:'hello'},'*');
""" % size
        with open(os.path.join(folder, "assets", "probe.js"), "w",
                  encoding="utf-8") as fh:
            fh.write(probe)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        cookie = next(c.value for c in opener.jar
                      if c.name == "peekserver_session")
        report = _run_plugin_blob_chunk_probe(
            self, base, cookie, size=size, chunk=1024 * 1024)
        self.assertEqual(report["errs"], [], report)
        self.assertEqual(report["text"], str(size), report)
        self.assertGreaterEqual(report["chunkCalls"], 3, report)
        ref = report["stored"]["value"]["blob"]
        self.assertEqual(ref["__peek_blob_ref__"]["size"], size, report)


    def test_plugin_legacy_import_from_a1_indexeddb(self):
        """打开插件时发现 A1 旧数据，pane 内横幅提示并导入 A2，旧库保留。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        cookie = next(c.value for c in opener.jar
                      if c.name == "peekserver_session")
        report = _run_legacy_import_probe(self, base, cookie)
        self.assertEqual(report["errs"], [], report)
        self.assertIn("发现 2 条", report["bannerText"], report)
        self.assertTrue(report["afterImportText"].startswith("已导入 2 条"), report)
        self.assertEqual(report["stored"]["s"]["value"],
                         {"id": "s1", "title": "old"})
        ref = report["stored"]["f"]["value"]["blob"]
        self.assertIn("__peek_blob_ref__", ref, report)
        self.assertEqual(ref["__peek_blob_ref__"]["size"], len(b"legacy-blob"))
        self.assertEqual(report["legacyCount"], 3, report)
        self.assertTrue(report["bannerClosed"], report)
        self.assertFalse(report["promptAgain"], report)
        with opener.open(base + "/api/plugins/chat-demo/blob/"
                         + ref["__peek_blob_ref__"]["id"], timeout=10) as resp:
            self.assertEqual(resp.read(), b"legacy-blob")


    def test_browser_markdown_task_toggle_writes_file(self):
        """预览里点任务框立即写盘、再点取消；长文保存后不跳回顶部。"""
        path = os.path.join(self.root1, "doc.md")
        filler = "".join("filler paragraph %d\n\n" % i for i in range(80))
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("## tasks\n\n" + filler + "- [ ] first\n- [x] done\n")
        _proc, port = self._start()
        url = "http://127.0.0.1:%d" % port
        js = (_JS_TASK_PROBE.replace("URLV", json.dumps(url))
              .replace("PASSV", json.dumps("test-password")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertFalse(r["before"][0]["disabled"], "可写根的任务框应可点击")
        self.assertFalse(r["before"][0]["checked"])
        self.assertTrue(r["after"][0]["checked"])
        self.assertIn("- [x] first", r["file1"], r["file1"])
        self.assertGreater(r["scroll1"], 100, "前置：长文应已滚到底部")
        self.assertGreater(r["scrollAfter"], 100, "保存后不得跳回顶部")
        self.assertLessEqual(abs(r["scrollAfter"] - r["scroll1"]), 5,
                             "保存后滚动位置应保持: %s -> %s" % (r["scroll1"], r["scrollAfter"]))
        self.assertFalse(r["after2"][0]["checked"])
        self.assertIn("- [ ] first", r["file2"], r["file2"])
        self.assertLessEqual(abs(r["scrollAfter2"] - r["scrollAfter"]), 5,
                             "取消勾选后滚动位置应保持")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("- [ ] first", text)
        self.assertIn("- [x] done", text)


    def test_browser_rename_blur_cancels_command(self):
        """rename 命令在预览/进目录时失焦取消，不留下旧目标。"""
        with open(os.path.join(self.root1, "one.txt"), "w", encoding="utf-8") as fh:
            fh.write("one")
        with open(os.path.join(self.root1, "two.txt"), "w", encoding="utf-8") as fh:
            fh.write("two")
        os.makedirs(os.path.join(self.root1, "sub"))
        with open(os.path.join(self.root1, "sub", "three.txt"), "w",
                  encoding="utf-8") as fh:
            fh.write("three")
        _proc, port = self._start()
        url = "http://127.0.0.1:%d" % port
        js = (_JS_RENAME_BLUR_PROBE.replace("URLV", json.dumps(url))
              .replace("PASSV", json.dumps("test-password")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["before"]["mode"], "rename:")
        self.assertEqual(r["before"]["value"], "one.txt")
        self.assertEqual(r["before"]["focus"], "q")
        self.assertTrue(r["afterPreview"]["modeHidden"],
                        "预览其他文件后 rename 命令应取消")
        self.assertEqual(r["afterPreview"]["value"], "")
        self.assertEqual(r["afterPreview"]["placeholder"], "filter files…")
        self.assertFalse(r["beforeDir"]["modeHidden"])
        self.assertEqual(r["beforeDir"]["mode"], "rename:")
        self.assertTrue(r["afterDir"]["modeHidden"],
                        "进入目录后 rename 命令应取消")
        self.assertEqual(r["afterDir"]["value"], "")
        self.assertEqual(r["afterDir"]["placeholder"], "filter files…")
        self.assertTrue(os.path.exists(os.path.join(self.root1, "one.txt")))
        self.assertTrue(os.path.exists(os.path.join(self.root1, "two.txt")))


    def test_browser_preview_resizer(self):
        """预览 pane 默认 38vw、可拖 360–760、记忆、双击复位、手机隐藏。"""
        with open(os.path.join(self.root1, "doc.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello\n" * 40)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        js = """const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e)));
  await p.setViewport({ width: 1440, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([p.waitForNavigation({ waitUntil: 'networkidle0' }),
                     p.keyboard.press('Enter')]);
  await p.waitForSelector('#content a[data-open]', { timeout: 5000 });
  await p.evaluate(() => {
    const a = [...document.querySelectorAll('#content a[data-open]')]
      .find(x => x.textContent === 'doc.txt');
    if (!a) throw new Error('doc.txt row missing');
    a.click();
  });
  await p.waitForSelector('#pvPane:not([hidden])', { timeout: 5000 });
  const wait = ms => new Promise(r => setTimeout(r, ms));
  await wait(300);
  const box = await p.$eval('#pvResizer', el => {
    const r = el.getBoundingClientRect();
    return { x: r.x + r.width / 2, y: r.y + 120 };
  });
  const pvW = () => p.$eval('#pvPane', el => Math.round(el.getBoundingClientRect().width));
  const heads = await p.evaluate(() => {
    const h = s => Math.round(document.querySelector(s).getBoundingClientRect().height);
    return { stat: h('.stat'), pvhead: h('.pvhead'), thead: h('#content table.filelist thead th'),
             pvsub: h('.pv-sub') };
  });
  const before = await pvW();
  await p.mouse.move(box.x, box.y);
  await p.mouse.down();
  await p.mouse.move(box.x - 120, box.y, { steps: 6 });
  await p.mouse.up();
  await wait(250);
  const after = await pvW();
  const stored = await p.evaluate(() => localStorage.getItem('peek-pv-w2'));
  await p.evaluate(() => document.getElementById('pvResizer')
    .dispatchEvent(new MouseEvent('dblclick', { bubbles: true })));
  await wait(250);
  const reset = await pvW();
  const storedReset = await p.evaluate(() => localStorage.getItem('peek-pv-w2'));
  const disp = await p.$eval('#pvResizer', el => getComputedStyle(el).display);
  await p.setViewport({ width: 1000, height: 844 });
  await wait(250);
  const narrow = await p.evaluate(() => ({
    resizer: getComputedStyle(document.getElementById('pvResizer')).display,
    pv: Math.round(document.getElementById('pvPane').getBoundingClientRect().width),
    list: getComputedStyle(document.getElementById('content')).display,
  }));
  await p.setViewport({ width: 390, height: 844 });
  await wait(250);
  const mob = await p.evaluate(() => ({
    resizer: getComputedStyle(document.getElementById('pvResizer')).display,
    pv: Math.round(document.getElementById('pvPane').getBoundingClientRect().width),
    list: getComputedStyle(document.getElementById('content')).display,
  }));
  console.log(JSON.stringify({ errors: errs, before, after, stored,
    reset, storedReset, disp, heads, narrow, mob }));
  await b.close();
})();
"""
        js = js.replace("URLV", json.dumps(base)).replace("PASSV", json.dumps("test-password"))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["heads"]["stat"], r["heads"]["pvhead"], r["heads"])   # 36/36
        self.assertEqual(r["heads"]["thead"], r["heads"]["pvsub"], r["heads"])   # 26/26
        self.assertNotEqual(r["disp"], "none")
        self.assertGreater(r["after"], r["before"] + 60)
        self.assertTrue(r["stored"] and int(r["stored"]) > r["before"])
        self.assertLess(r["reset"], r["after"] - 40)
        self.assertIsNone(r["storedReset"])
        self.assertEqual(r["narrow"]["resizer"], "none")
        self.assertEqual(r["narrow"]["list"], "none")
        self.assertEqual(r["mob"]["resizer"], "none")
        self.assertEqual(r["mob"]["list"], "none")


    def test_browser_refresh_tracks_complete_snapshot(self):
        """A 先扫到变化时，B 的手动刷新及单文件上传都不能跳过未同步的文件。"""
        _proc, port = self._start("--allow", self.root1, allow=False)
        cookie = next(c.value for c in self._login(port).jar if c.name == "peekserver_session")
        js = r"""
const puppeteer = require(CORE);
const fs = require('fs');
(async () => {
  const browser = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  try {
    const errors = [];
    const a = await browser.newPage(), b = await browser.newPage();
    await b.setCookie({name: 'peekserver_session', value: COOKIE, url: BASE});
    for (const p of [a, b]) {
      p.on('pageerror', e => errors.push(String(e)));
      await p.evaluateOnNewDocument(() => {
        // 由 pageshow 精确触发轮询，避免 5s 定时器提前消费变更。
        const interval = window.setInterval;
        window.setInterval = (fn, ms, ...args) => ms === 5000 ? 0 : interval(fn, ms, ...args);
      });
      await p.goto(BASE, {waitUntil: 'networkidle0'});
    }
    async function refresh(p, poll = false) {
      const pending = p.waitForResponse(r => new URL(r.url()).pathname === '/refresh',
                                        {timeout: 5000});
      await p.evaluate(poll => {
        if (poll) window.dispatchEvent(new Event('pageshow'));
        else document.getElementById('refresh').click();
      }, poll);
      const res = await pending, j = await res.json();
      await p.waitForFunction(() => !document.getElementById('refresh').disabled);
      const list = await p.evaluate(() => [...document.querySelectorAll('#content a[data-open]')]
        .map(a => a.textContent));
      return {query: Object.fromEntries(new URL(res.url()).searchParams),
              changed: j.changed, rev: j.rev, files: !!j.files, list: list.filter(Boolean)};
    }
    const start = await b.evaluate(() => window.DS_REV);
    fs.writeFileSync(ROOTV + '/first.txt', 'first');
    const first = await refresh(a);
    const manual = await refresh(b);
    const idle = await refresh(b, true);
    await b.reload({waitUntil: 'networkidle0'});
    fs.writeFileSync(ROOTV + '/second.txt', 'second');
    // 模拟目录时间戳粒度较粗，上传前后落在同一 tick。
    const tick = Math.floor(Date.now() / 1000);
    fs.utimesSync(ROOTV, tick, tick);
    await refresh(a);
    await (await b.$('#upFile')).uploadFile(LOCAL);
    await b.waitForFunction(() => document.getElementById('content').textContent.includes('local.txt'),
                            {timeout: 5000});
    fs.utimesSync(ROOTV, tick, tick);
    const afterUpload = await refresh(a);
    const poll = await refresh(b, true);
    const settled = await refresh(b, true);
    console.log(JSON.stringify({errors, start, first, manual, idle, afterUpload, poll, settled}));
  } finally { await browser.close(); }
})();
"""
        local = os.path.join(self._tmp.name, "local.txt")
        with open(local, "w", encoding="utf-8") as fh:
            fh.write("local")
        r = _run_probe_js(self, js.replace("COOKIE", json.dumps(cookie))
                          .replace("BASE", json.dumps("http://127.0.0.1:%d/" % port))
                          .replace("ROOTV", json.dumps(self.root1)).replace("LOCAL", json.dumps(local)))
        self.assertEqual(r["errors"], [])
        self.assertIn("first.txt", r["first"]["list"])
        with self.subTest(step="manual"):
            self.assertIn("first.txt", r["manual"]["list"], r["manual"])
            self.assertEqual(r["manual"]["query"], {"full": "1", "since": str(r["start"])})
            self.assertEqual(r["idle"]["query"], {"since": str(r["first"]["rev"])})
        with self.subTest(step="upload"):
            self.assertCountEqual(r["poll"]["list"], ["first.txt", "second.txt", "local.txt"], r["poll"])
            self.assertEqual(r["poll"]["query"], {"since": str(r["first"]["rev"])})
            self.assertEqual(r["settled"]["query"], {"since": str(r["afterUpload"]["rev"])})
        for k in ("idle", "settled"):
            self.assertFalse(r[k]["changed"], r[k])
            self.assertFalse(r[k]["files"], r[k])


    def test_browser_preview_rename_outside_filter(self):
        """改名后新名不匹配搜索，列表保留筛选，预览单独跟随新文件。"""
        for width in (1440, 390):
            for suffix in ("a", "b"):
                name = "old%d-%s.txt" % (width, suffix)
                with open(os.path.join(self.root1, name), "w", encoding="utf-8") as fh:
                    fh.write("body-" + suffix)
        _proc, port = self._start()
        cookie = next(c.value for c in self._login(port).jar if c.name == "peekserver_session")
        js = r"""
const puppeteer = require(CORE);
(async () => {
  const browser = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  try {
    const p = await browser.newPage(), errors = [], results = [];
    p.on('pageerror', e => errors.push(String(e)));
    await p.setCookie({name: 'peekserver_session', value: COOKIE, url: BASE});
    for (const width of [1440, 390]) {
      const query = 'old' + width, newName = 'new' + width + '.txt';
      await p.setViewport({width, height: 900});
      await p.goto(BASE, {waitUntil: 'networkidle0'});
      await p.type('#q', query);
      await p.waitForFunction(name => [...document.querySelectorAll('#sdrop .sname')]
        .some(el => el.textContent === name), {timeout: 5000}, query + '-a.txt');
      await p.evaluate(name => [...document.querySelectorAll('#sdrop .sname')]
        .find(el => el.textContent === name).click(), query + '-a.txt');
      await p.waitForSelector('#pvBody pre.txt', {timeout: 5000});
      await p.click('#lbCap');
      await p.keyboard.type(newName);
      const refresh = p.waitForResponse(r => r.url().includes('/refresh?full=1'), {timeout: 5000});
      await p.keyboard.press('Enter');
      await refresh;
      await p.waitForFunction(() => !document.getElementById('refresh').disabled &&
        document.querySelector('#pvBody pre.txt'), {timeout: 5000});
      const result = await p.evaluate(() => ({
        query: document.getElementById('q').value,
        list: [...document.querySelectorAll('#content td.name a[data-open]')].map(a => a.textContent),
        title: document.getElementById('lbCap').textContent,
        download: document.getElementById('lbDl').download,
        idx: document.getElementById('lbIdx').textContent,
        body: document.querySelector('#pvBody pre.txt').textContent
      }));
      await p.click('#lbCap');
      result.again = await p.$eval('#q', q => q.value);
      results.push(result);
    }
    console.log(JSON.stringify({errors, results}));
  } finally { await browser.close(); }
})();
"""
        r = _run_probe_js(self, js.replace("COOKIE", json.dumps(cookie))
                          .replace("BASE", json.dumps("http://127.0.0.1:%d/" % port)))
        self.assertEqual(r["errors"], [])
        for width, result in zip((1440, 390), r["results"]):
            with self.subTest(width=width):
                new_name = "new%d.txt" % width
                self.assertTrue(os.path.isfile(os.path.join(self.root1, new_name)))
                self.assertEqual(result["query"], "old%d" % width)
                self.assertEqual(result["list"], ["old%d-b.txt" % width])
                self.assertEqual(result["title"], new_name, result)
                self.assertEqual(result["download"], new_name)
                self.assertEqual(result["idx"], "1 / 1")
                self.assertIn("body-a", result["body"])
                self.assertEqual(result["again"], new_name)


    def test_browser_preview_name_click_rename(self):
        """预览头文件名虚线 + 单击走顶部命令行；全屏不响应。"""
        with open(os.path.join(self.root1, "one.txt"), "w", encoding="utf-8") as fh:
            fh.write("one")
        with open(os.path.join(self.root1, "two.txt"), "w", encoding="utf-8") as fh:
            fh.write("two")
        _proc, port = self._start()
        url = "http://127.0.0.1:%d" % port
        js = (_JS_PREVIEW_NAME_PROBE.replace("URLV", json.dumps(url))
              .replace("PASSV", json.dumps("test-password")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["preview"]["lbRnr"], "可写根预览头应显示改名入口")
        self.assertEqual(r["preview"]["deco"], "underline")
        self.assertFalse(r["preview"]["pvHidden"])
        self.assertFalse(r["afterClick"]["cmdHidden"])
        self.assertEqual(r["afterClick"]["cmdMode"], "rename:")
        self.assertEqual(r["afterClick"]["q"], "one.txt")
        self.assertFalse(r["afterClick"]["pvHidden"], "点击后预览应保持")
        self.assertTrue(r["afterRename"]["cmdHidden"])
        self.assertEqual(r["afterRename"]["q"], "")
        self.assertFalse(r["afterRename"]["pvHidden"], "改名后预览应保持")
        self.assertEqual(r["afterRename"]["lbText"], "renamed.txt")
        self.assertFalse(r["beforeEsc"]["cmdHidden"])
        self.assertEqual(r["beforeEsc"]["lbText"], "renamed.txt")
        self.assertTrue(r["afterEsc"]["cmdHidden"])
        self.assertFalse(r["afterEsc"]["pvHidden"], "Esc 只取消命令，预览应保持")
        self.assertEqual(r["afterEsc"]["lbText"], "renamed.txt")
        self.assertFalse(r["beforeFullClick"]["lbRnr"], "全屏不应显示改名入口")
        self.assertEqual(r["beforeFullClick"]["deco"], "none")
        self.assertTrue(r["beforeFullClick"]["full"])
        self.assertTrue(r["afterFullClick"]["cmdHidden"])
        self.assertFalse(r["afterFullClick"]["pvHidden"], "全屏点击不应关闭预览")
        self.assertTrue(r["afterFullClick"]["full"])
        self.assertFalse(os.path.exists(os.path.join(self.root1, "one.txt")))
        self.assertTrue(os.path.exists(os.path.join(self.root1, "renamed.txt")))
        self.assertTrue(os.path.exists(os.path.join(self.root1, "two.txt")))


    def test_browser_trash_retention_source_and_reset(self):
        """trash 页脚四挡循环、来源标签与 reset（真浏览器）。"""
        cfg = os.path.join(self._tmp.name, "peekserver.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"trash": {"retention_days": 7}}, fh)
        _proc, port = self._start("--config", cfg)
        url = "http://127.0.0.1:%d" % port
        js = (_JS_TRASH_RETENTION_PROBE.replace("URLV", json.dumps(url))
              .replace("PASSV", json.dumps("test-password")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["initial"], {"token": "7 days", "src": "config",
                                        "reset": False, "hasOv": False})
        for key, token in (("set30", "30 days"), ("set180", "180 days"),
                           ("set365", "365 days"), ("setOff", "off")):
            self.assertEqual(r[key]["token"], token)
            self.assertFalse(r[key]["hasOv"], "保留期不应再有确认弹层: %s" % r[key])
        self.assertEqual(r["set30"]["src"], "ui")
        self.assertTrue(r["set30"]["reset"])
        self.assertEqual(r["setOff"]["src"], "ui")
        self.assertEqual((r["backOn"]["token"], r["backOn"]["src"],
                          r["backOn"]["reset"]), ("30 days", "ui", True))
        self.assertEqual(r["mobile"]["src"], "ui")
        self.assertTrue(r["mobile"]["reset"])
        self.assertTrue(r["mobile"]["retVisible"])
        self.assertLessEqual(r["mobile"]["overflow"], 1,
                             "390 宽底栏不应横向溢出: %s" % r["mobile"])
        self.assertEqual((r["afterReset"]["token"], r["afterReset"]["src"],
                          r["afterReset"]["reset"]), ("7 days", "config", False))
        self.assertFalse(r["afterReset"]["hasOv"])


    def test_browser_text_line_numbers(self):
        """txt 行号开关；与 reflow 互斥。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("one\ntwo\nthree")
        _proc, port = self._start()
        url = "http://127.0.0.1:%d" % port
        js = (_JS_LINES_PROBE.replace("URLV", json.dumps(url))
              .replace("PASSV", json.dumps("test-password")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertFalse(r["lnBefore"])
        self.assertEqual(r["lines"]["n"], 3)
        self.assertEqual(r["lines"]["first"].strip('"'), "1")
        self.assertEqual(r["lines"]["second"].strip('"'), "2")
        self.assertEqual(r["lines"]["pressed"], "true")
        self.assertEqual(r["lines"]["reflowText"], "original")
        self.assertAlmostEqual(r["lines"]["numLeft"], 4, delta=0.6,
                               msg="行号应贴左缘 4px: %s" % r["lines"])
        self.assertLess(r["lines"]["padLeft"], 40,
                        "3 行文件的行号 gutter 应收窄: %s" % r["lines"])
        self.assertLess(r["lines"]["numWidth"], 20,
                        "2 位行号宽度应为 2ch: %s" % r["lines"])
        self.assertFalse(r["afterReflow"]["ln"])
        self.assertEqual(r["afterReflow"]["linesPressed"], "false")
        self.assertEqual(r["afterReflow"]["reflowPressed"], "true")
        self.assertEqual(r["afterLines"]["reflowText"], "original")
        self.assertEqual(r["afterLines"]["reflowPressed"], "false")


    def test_browser_edit_line_numbers_and_mode(self):
        """编辑态源码行号（PC）与去整框编辑样式；移动端不显示 gutter。"""
        with open(os.path.join(self.root1, "code.py"), "w", encoding="utf-8") as fh:
            fh.write("\n".join("value_%02d = %d" % (i, i) for i in range(1, 61)))
        _proc, port = self._start()
        url = "http://127.0.0.1:%d" % port
        js = (_JS_EDIT_LINES_PROBE.replace("URLV", json.dumps(url))
              .replace("PASSV", json.dumps("test-password")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        d = r["desktop"]
        self.assertTrue(d["gutter"])
        self.assertEqual(d["wrap"], "off")
        self.assertEqual(d["count"], 60)
        self.assertEqual((d["first"], d["last"]), ("1", "60"))
        self.assertEqual(d["lineHeight"], d["taLineHeight"])
        self.assertEqual((d["font"], d["size"]), (d["taFont"], d["taSize"]))
        self.assertEqual(d["outline"], "none")
        self.assertFalse(d["modeHidden"])
        self.assertEqual(d["modeText"], "editing")
        self.assertTrue(d["dirtyHidden"])
        self.assertEqual(d["info"], "editing")
        self.assertFalse(d["infoDirty"])
        self.assertFalse(d["linesHidden"])
        self.assertEqual(d["pressed"], "true")
        # 滚动后 gutter 盒子仍在视口内并与 textarea 对齐（旧实现整块 translateY，
        # 滚动后 lnRect.top 变成 taRect.top - scrollTop，数字随之滚出视口）。
        self.assertEqual(r["scroll"]["lnTop"], r["scroll"]["top"])
        self.assertLess(abs(r["scroll"]["delta"]), 1, r["scroll"])
        self.assertEqual(r["scroll"]["count"], 60)
        self.assertEqual(r["bottom"]["lnTop"], r["bottom"]["top"])
        self.assertLess(abs(r["bottom"]["delta"]), 1, r["bottom"])
        self.assertFalse(r["off"]["gutter"])
        self.assertIsNone(r["off"]["wrap"])
        self.assertFalse(r["off"]["hasClass"])
        self.assertEqual(r["off"]["pressed"], "false")
        self.assertFalse(r["dirty"]["dirtyHidden"])
        self.assertEqual(r["dirty"]["info"], "modified")
        self.assertTrue(r["dirty"]["infoDirty"])
        m = r["mobile"]
        self.assertFalse(m["gutter"], "移动端编辑态不应出现行号 gutter")
        self.assertIsNone(m["wrap"], "移动端编辑态应保持软换行")
        self.assertTrue(m["linesHidden"], "移动端编辑态应隐藏 lines 开关")
        self.assertFalse(m["modeHidden"])
        self.assertEqual(m["modeText"], "editing")
        self.assertTrue(m["dirtyHidden"])
        self.assertLessEqual(m["overflow"], 1)


    def test_browser_share_preview_and_paging(self):
        """分享页点文件名预览；翻页只在安全类型里循环，不会渲染 HTML。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello preview")
        with open(os.path.join(self.root1, "pic.png"), "wb") as fh:
            fh.write(_real_png_bytes())
        with open(os.path.join(self.root1, "x.html"), "w", encoding="utf-8") as fh:
            fh.write("<html><script>alert(1)</script></html>")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf,
                                   [keys["a.txt"], keys["pic.png"], keys["x.html"]])
        js = (_JS_SHARE_PREVIEW_PROBE.replace("URLV", json.dumps(base + share["path"]))
              .replace("PASSV", json.dumps("A3F9")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["text"], "hello preview")
        self.assertEqual(r["cap1"], "a.txt")
        self.assertEqual(r["iframe1"], 0)
        self.assertTrue(r["next"]["img"])
        self.assertEqual(r["next"]["cap"], "pic.png")
        self.assertEqual(r["next"]["iframe"], 0)
        self.assertEqual(r["second"]["cap"], "a.txt")
        self.assertEqual(r["second"]["iframe"], 0)
        self.assertIn("hello preview", r["second"]["text"])

    def test_browser_share_search_dropdown(self):
        """分享页搜索下拉同样显示匹配文件；↑↓ + Enter 打开预览。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello preview")
        with open(os.path.join(self.root1, "pic.png"), "wb") as fh:
            fh.write(_real_png_bytes())
        with open(os.path.join(self.root1, "x.html"), "w", encoding="utf-8") as fh:
            fh.write("<html><body>x</body></html>")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf,
                                   [keys["a.txt"], keys["pic.png"], keys["x.html"]])
        js = _JS_SHARE_SEARCH_PROBE.replace("URLV", json.dumps(base + share["path"]))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["initial"]["hidden"])
        self.assertEqual(r["initial"]["expanded"], "false")
        t = r["typed"]
        self.assertFalse(t["hidden"])
        self.assertEqual(t["expanded"], "true")
        self.assertEqual(t["secs"], ["files"])
        self.assertEqual([x["text"] for x in t["rows"]], ["a.txt", "pic.png", "x.html"])
        self.assertEqual([x["kind"] for x in t["rows"]], ["file", "file", "file"])
        self.assertTrue(t["rows"][0]["on"])
        self.assertEqual(t["active"], "sdrop-r0")
        # 下拉锚定命令条正下方、同宽
        self.assertEqual(t["drop"]["x"], t["cmd"]["x"])
        self.assertEqual(t["drop"]["w"], t["cmd"]["w"])
        self.assertLessEqual(abs(t["drop"]["y"] - (t["cmd"]["y"] + t["cmd"]["h"])), 2)
        # ↓ 选中第二项 → Enter 打开 pic.png 预览
        self.assertEqual([x["on"] for x in r["down"]["rows"]], [False, True, False])
        self.assertEqual(r["down"]["active"], "sdrop-r1")
        self.assertTrue(r["afterOpen"]["hidden"])
        self.assertEqual(r["afterOpen"]["expanded"], "false")
        self.assertTrue(r["preview"]["pvMode"])
        self.assertEqual(r["preview"]["cap"], "pic.png")
        self.assertTrue(r["preview"]["img"])


    def test_browser_link_receive_upload(self):
        inbox = os.path.join(self.root1, "inbox")
        os.makedirs(inbox)
        local = os.path.join(self._tmp.name, "upload.txt")
        with open(local, "w", encoding="utf-8") as fh:
            fh.write("hello receive")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        dir_id = self._dir_ids(self._page(opener, base))[inbox]
        share = self._create_receive(opener, base, csrf, dir_id, size=8,
                                     title="drop")
        js = """
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({executablePath: EXE, headless: "new",
    args: ["--no-sandbox", "--disable-dev-shm-usage"]});
  const p = await b.newPage();
  const errors = [];
  p.on("pageerror", e => errors.push(String(e)));
  p.on("console", m => { if (m.type() === "error") errors.push(m.text()); });
  await p.setViewport({width: 1440, height: 900});
  await p.goto(URL_VAL, {waitUntil: "networkidle0"});
  const before = await p.evaluate(() => ({
    visible: getComputedStyle(document.getElementById("recvCap")).display !== "none",
    capHidden: document.getElementById("recvCap").hidden,
    capDisp: getComputedStyle(document.getElementById("recvCap")).display,
    recvView: window.DS_RECV_VIEW,
    list: getComputedStyle(document.getElementById("content")).display !== "none",
    sidebar: getComputedStyle(document.getElementById("sidebar")).display !== "none",
    sidebarWidth: Math.round(document.getElementById("sidebar").getBoundingClientRect().width),
    cap: document.getElementById("recvCap").textContent,
    rows: document.querySelectorAll("#content tbody tr").length,
  }));
  const input = await p.$("#recvFile");
  await input.uploadFile(FILE_VAL);
  await p.waitForFunction(() => document.querySelectorAll("#content tbody tr").length > 0,
    {timeout: 20000});
  const after = await p.evaluate(() => {
    const tr = document.querySelector("#content tbody tr");
    return {
      rows: document.querySelectorAll("#content tbody tr").length,
      name: tr.querySelector("td.name").textContent.trim(),
      cap: document.getElementById("recvCap").textContent,
      headers: Array.prototype.map.call(
        document.querySelectorAll("#content table.filelist thead th"),
        th => th.textContent),
      cells: tr ? tr.children.length : 0,
      checkboxDisabled: !!(tr && tr.querySelector("td input.cbx").disabled),
      actionsEmpty: !!(tr && tr.querySelector("td.acts") && !tr.querySelector("td.acts a")),
    };
  });
  console.log(JSON.stringify({errors, before, after}));
  await b.close();
})();
"""
        js = (js.replace("CORE", json.dumps("/tmp/node_modules/puppeteer-core"))
              .replace("EXE", json.dumps(_chrome_exe()))
              .replace("URL_VAL", json.dumps(base + share["path"]))
              .replace("FILE_VAL", json.dumps(local)))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["before"]["visible"], r["before"])
        self.assertTrue(r["before"]["list"])
        self.assertTrue(r["before"]["sidebar"], r["before"])
        self.assertGreaterEqual(r["before"]["sidebarWidth"], 200, r["before"])
        self.assertIn("available", r["before"]["cap"])
        self.assertEqual(r["before"]["rows"], 0)
        self.assertEqual(r["after"]["rows"], 1)
        self.assertEqual(r["after"]["headers"], ["", "", "name", "type", "size", "modified", ""])
        self.assertEqual(r["after"]["cells"], 7)
        self.assertTrue(r["after"]["checkboxDisabled"])
        self.assertTrue(r["after"]["actionsEmpty"])
        self.assertRegex(r["after"]["name"],
                         r"^upload-\d{8}-\d{6}-[a-z0-9]{4}\.txt$")
        self.assertIn("available", r["after"]["cap"])
        self.assertTrue(os.path.isfile(os.path.join(inbox, r["after"]["name"])))


    def test_browser_command_bar_confirm(self):
        """命令栏 confirm 模式真浏览器验收（登录 + 真删文件）。

        - 选中文件点 trash：命令栏出问句，隐藏 #q/#cmdHint，动作名 `trash:`，
          默认焦点 #confirmCancel；
        - Esc 取消 → 恢复搜索输入、文件仍在；
        - 选择变化（全选）→ 确认自动取消；
        - 等过 220ms 臂延迟后点 #confirmOk → 文件进回收站、列表刷新；
        - 再选另一个文件按 `y` → 同样删除；
        - 账户菜单两步 #acctConfirm/#acctCancel，cancel 复位。
        """
        for name in ("alpha.txt", "beta.txt"):
            with open(os.path.join(self.root1, name), "w", encoding="utf-8") as fh:
                fh.write("x")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        js = (_JS_CONFIRM_PROBE.replace("URLV", json.dumps(base))
              .replace("PASSV", json.dumps("test-password")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        self.assertEqual(r["initial"], ["alpha.txt", "beta.txt"], r["initial"])
        # 搜索有内容时显示清除 ×；CMD / confirm 隐藏，Esc 后恢复
        sc = r["searchClear"]
        self.assertFalse(sc["clearHidden"], sc)
        self.assertTrue(sc["hintHidden"], sc)
        self.assertEqual(sc["q"], ".txt")
        self.assertTrue(r["cmdClear"]["clearHidden"], r["cmdClear"])
        self.assertFalse(r["cmdClear"]["hintHidden"], r["cmdClear"])
        self.assertEqual(r["cmdClear"]["q"], "alpha.txt")
        self.assertFalse(r["afterCmdEsc"]["clearHidden"], r["afterCmdEsc"])
        self.assertTrue(r["afterCmdEsc"]["hintHidden"], r["afterCmdEsc"])
        self.assertEqual(r["afterCmdEsc"]["q"], ".txt")
        # 命令栏 confirm 态
        self.assertEqual(r["armed"]["mode"], "trash:", r["armed"])
        self.assertFalse(r["armed"]["askHidden"], r["armed"])
        self.assertIn("回收站", r["armed"]["ask"], r["armed"])
        self.assertTrue(r["armed"]["qHidden"], "确认态应隐藏 #q")
        self.assertTrue(r["armed"]["clearHidden"], r["armed"])
        self.assertTrue(r["armed"]["hintHidden"], r["armed"])
        self.assertFalse(r["armed"]["actsHidden"], r["armed"])
        self.assertEqual(r["armed"]["okText"], "trash", r["armed"])
        self.assertEqual(r["armed"]["focus"], "confirmCancel", "默认焦点应在 cancel")
        # ←/→ 在 cancel/confirm 间移焦
        self.assertEqual(r["arrowRight"], "confirmOk", r["armed"])
        self.assertEqual(r["arrowLeft"], "confirmCancel", r["armed"])
        # Esc 取消：恢复输入、文件仍在
        self.assertTrue(r["afterEsc"]["askHidden"], r["afterEsc"])
        self.assertTrue(r["afterEsc"]["modeHidden"], r["afterEsc"])
        self.assertFalse(r["afterEsc"]["qHidden"], r["afterEsc"])
        self.assertFalse(r["afterEsc"]["clearHidden"], r["afterEsc"])
        self.assertTrue(r["afterEsc"]["hintHidden"], r["afterEsc"])
        self.assertEqual(r["afterEsc"]["q"], ".txt")
        self.assertIn("alpha.txt", r["afterEsc"]["rows"], r["afterEsc"])
        # 选择变化取消确认
        self.assertTrue(r["afterSelChange"]["askHidden"], r["afterSelChange"])
        self.assertTrue(r["afterSelChange"]["modeHidden"], r["afterSelChange"])
        self.assertFalse(r["afterSelChange"]["qHidden"], r["afterSelChange"])
        self.assertIn("alpha.txt", r["afterSelChange"]["rows"], r["afterSelChange"])
        # 指针确认（臂延迟后点 confirmOk）
        self.assertEqual(r["beforePointer"]["mode"], "trash:", r["beforePointer"])
        self.assertTrue(r["alphaGone"], r["afterPointer"])
        self.assertNotIn("alpha.txt", r["afterPointer"]["rows"], r["afterPointer"])
        self.assertIn("moved 1 to trash", r["afterPointer"]["toast"], r["afterPointer"])
        # 键盘 y 确认
        self.assertTrue(r["betaGone"], r["afterY"])
        self.assertEqual(r["afterY"]["rows"], [], r["afterY"])
        self.assertIn("moved 1 to trash", r["afterY"]["toast"], r["afterY"])
        self.assertTrue(r["afterY"]["askHidden"], r["afterY"])
        self.assertGreaterEqual(r["trash"]["total"], 2, r["trash"])
        # 服务模式账户菜单两步（logout）
        self.assertTrue(r["acctArm"]["menuOpen"], r["acctArm"])
        self.assertFalse(r["acctArm"]["confirmHidden"], r["acctArm"])
        self.assertFalse(r["acctArm"]["cancelHidden"], r["acctArm"])
        self.assertTrue(r["acctArm"]["actionHidden"], r["acctArm"])
        self.assertEqual(r["acctArm"]["confirmText"], "confirm logout", r["acctArm"])
        self.assertEqual(r["acctArm"]["focus"], "acctCancel", r["acctArm"])
        self.assertTrue(r["acctReset"]["confirmHidden"], r["acctReset"])
        self.assertTrue(r["acctReset"]["cancelHidden"], r["acctReset"])
        self.assertFalse(r["acctReset"]["actionHidden"], r["acctReset"])
        self.assertEqual(r["acctReset"]["actionText"], "logout", r["acctReset"])
        self.assertEqual(r["acctReset"]["focus"], "acctAction", r["acctReset"])


    def test_browser_system_tree_and_edited_table(self):
        """真机验 SYSTEM 树展开/收起、edited 表对齐/勾选/批量删归档。"""
        path = os.path.join(self.root1, "note.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("hello")
        trash_path = os.path.join(self.root1, "trash.txt")
        with open(trash_path, "w", encoding="utf-8") as fh:
            fh.write("trash")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["note.txt"]],
                                   allow_edit=True, title="设计稿交付")
        trash_status, trash_res = self._json_call(
            opener, base, "/fs/delete", {"files": [keys["trash.txt"]]}, csrf)
        self.assertEqual(trash_status, 200, trash_res)
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        item = self._share_files(page)[0]
        status, res = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "hello edited", "mt": item["mt"], "editor": "alice"}, action)
        self.assertEqual(status, 200, res)
        js = (_JS_SYSTEM_EDITED_PROBE.replace("URLV", json.dumps(base))
              .replace("PASSV", json.dumps("test-password")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["initial"]["labels"], ["trash", "links", "edited", "hosting"])  # self.assertTrue(r["initial"]["caret"])
        self.assertTrue(r["initial"]["leaf"])
        self.assertTrue(r["initial"]["edited"])
        self.assertEqual(r["dock"]["borderTop"], "0px")
        self.assertEqual(r["dock"]["borderBottom"], "dotted")
        self.assertEqual(r["dock"]["background"], "rgba(0, 0, 0, 0)")
        self.assertEqual(r["dock"]["padding"], "0px")
        self.assertEqual(r["dock"]["fontSize"], "12px")
        self.assertEqual(r["sepsInitial"]["labels"],
                         ["new folder", "new file", "upload", "clear"])
        self.assertEqual(r["sepsInitial"]["seps"], 3)
        self.assertEqual(r["sepsInitial"]["sepText"], "·")
        self.assertEqual(r["sepsSelected"]["labels"],
                         ["paths", "copy", "cut", "rename", "hosting", "link", "trash", "clear"])
        self.assertEqual(r["sepsSelected"]["seps"], 7)
        self.assertEqual(r["shareFooter"]["labels"], ["close", "create"])
        self.assertEqual(r["shareFooter"]["seps"], 1)
        self.assertEqual(r["hostFooter"]["labels"], ["cancel", "publish"])
        self.assertEqual(r["hostFooter"]["seps"], 1)
        self.assertEqual(r["normalShareEdit"], "0")
        self.assertEqual(r["shareClose"]["borderTop"], "0px")
        self.assertEqual(r["shareClose"]["borderBottom"], "dotted")
        self.assertEqual(r["shareClose"]["fontSize"], "12px")
        # 弹层 / 历史 footer / 历史行 / 手机详情抽屉（含 <a> 与 display 显隐）
        # 唯一保留的确认类弹层是 conflictOv（四选一）；命令栏提供 cancel · confirm
        self.assertEqual(r["modalSep"]["labels"],
                         ["cancel", "skip", "rename", "overwrite"])
        self.assertEqual(r["modalSep"]["seps"], 3)
        self.assertEqual(r["cmdActsSep"]["labels"], ["cancel", "confirm"])
        self.assertEqual(r["cmdActsSep"]["seps"], 1)
        self.assertEqual(r["histFoot"]["labels"], ["clear all", "close"])
        self.assertEqual(r["histFoot"]["seps"], 1)
        self.assertEqual(r["histRow"]["labels"], ["download", "restore", "delete"])
        self.assertEqual(r["histRow"]["seps"], 2)
        self.assertEqual(r["xactsAll"]["labels"], ["preview", "download", "enter"])
        self.assertEqual(r["xactsAll"]["seps"], 2)
        self.assertEqual(r["xactsFolder"]["labels"], ["enter"])
        self.assertEqual(r["xactsFolder"]["seps"], 0)
        self.assertEqual(r["collapsed"]["labels"], ["trash", "links", "hosting"])
        self.assertFalse(r["collapsed"]["edited"])
        self.assertEqual(r["expanded"]["edited"], True)
        self.assertEqual(r["trash"]["headers"],
                         ["", "name", "original path", "deleted", "size"])
        for i in range(1, 5):
            self.assertEqual(r["trash"]["aligns"][i][0], r["trash"]["aligns"][i][1],
                             "trash 第 %d 列表头与内容对齐方式应一致" % i)
        pagers = [r["pagerFiles"], r["pagerTrash"], r["pagerShares"], r["pagerEdited"]]
        self.assertLessEqual(max(pagers) - min(pagers), 1,
                             "文件/trash/shares/edited 的底栏二层高度应一致: %s" % pagers)
        self.assertEqual(r["sharesHeaders"],
                         ["", "content", "edit", "size", "created", "expires"])
        # 标题主行 + 文件名次行；两行 1.2 行高；相对时间 + 完整 title；token 列宽
        self.assertEqual(r["sharesRow"]["label"], "设计稿交付")
        self.assertEqual(r["sharesRow"]["sub"], "note.txt")
        self.assertAlmostEqual(r["sharesRow"]["bdiLine"], 14.4, delta=0.2)
        self.assertAlmostEqual(r["sharesRow"]["subLine"], 12.6, delta=0.2)
        self.assertLessEqual(r["sharesRow"]["gap"], 2)
        self.assertRegex(r["sharesRow"]["created"], r"^(now|\d+(m|h|d|mo))$")
        self.assertRegex(r["sharesRow"]["createdTitle"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
        self.assertEqual(r["sharesRow"]["pickW"], 38)      # --col-pick 不再被放大
        self.assertEqual(r["sharesRow"]["textX"] - r["sharesRow"]["tableX"], 46)
        self.assertEqual(r["sharesRow"]["rowH"], 30)
        # 创建弹层：标题空位存在、placeholder/maxlength、自动聚焦、按内容变宽
        self.assertTrue(r["titleInput"]["exists"])
        self.assertEqual(r["titleInput"]["placeholder"], "title")
        self.assertEqual(r["titleInput"]["maxlength"], "40")
        self.assertTrue(r["titleInput"]["focused"])
        self.assertTrue(r["shareClosedByDot"], "分享弹层的红点应能关闭弹层")
        # 弹层黄/绿点淡色且无动画；红点可用；主顶栏黄点淡、绿点可用；登录三色淡
        # 列表/预览/工具头部统一 34+26；smtb 与列表表头同层
        self.assertEqual([r["bars"][k] for k in ("tb", "cmd", "smtb", "smcmd")],
                         [38, 38, 26, 38], r["bars"])
        self.assertEqual(r["bars"]["smtbBg"], r["bars"]["tbBg"])
        self.assertEqual(r["bars"]["smcmdBg"], r["bars"]["cmdBg"])
        self.assertEqual(r["bars"]["smcmdFont"], "13px")
        self.assertEqual(r["titleTyped"]["value"], "设计稿交付")
        self.assertGreater(r["titleTyped"]["width"], r["titleInput"]["width"])
        self.assertEqual(r["shareEdit"], "0")       # 剩余 0：只有可点数字，无 close/reopen
        self.assertNotIn("+", r["shareEdit"])       # 不再显示 +
        self.assertLessEqual(abs(r["editAlign"]["th"] - r["editAlign"]["sep"]), 2,
                             "EDIT 表头应压在 · 上: %s" % r["editAlign"])
        self.assertIn("1", r["shareEditAfterAdd"])  # 点击 0 后剩余数变 1
        self.assertIn("close", r["shareEditAfterAdd"])
        self.assertEqual(r["shareEditClosed"], "0")  # close 归零，无 reopen
        self.assertNotIn("reopen", r["shareEditClosed"])
        self.assertIn("1", r["shareEditReopened"])   # 再点 0 加一轮
        self.assertEqual(r["table"]["headers"],
                         ["", "file", "share", "versions", "size", "last edit"])
        self.assertEqual(r["table"]["checks"], 1)
        self.assertFalse(r["table"]["clipped"], "last edit 列不应被裁切")
        self.assertFalse(r["table"]["pickAllDisabled"])
        for i in (1, 2, 3):
            self.assertEqual(r["table"]["aligns"][i][0], r["table"]["aligns"][i][1],
                             "第 %d 列表头与内容对齐方式应一致" % i)
        for i in (4, 5):
            self.assertEqual(r["table"]["aligns"][i][0], r["table"]["aligns"][i][1],
                             "第 %d 列表头与内容对齐方式应一致" % i)
        self.assertTrue(r["picked"]["checked"])
        self.assertTrue(r["picked"]["deleteVisible"])
        # 批量删归档走命令栏 confirm（delete revisions:），不再开 editDelOv 弹层
        self.assertEqual(r["delConfirm"]["mode"], "delete revisions:")
        self.assertIn("编辑归档", r["delConfirm"]["ask"])
        self.assertTrue(r["delConfirm"]["qHidden"])
        self.assertFalse(r["delConfirm"]["actsHidden"])
        self.assertEqual(r["delConfirm"]["okText"], "delete")
        self.assertEqual(r["delConfirm"]["focus"], "confirmCancel")
        self.assertEqual(r["mobile"]["headers"], ["", "file", "versions", "last edit"])
        self.assertLessEqual(r["mobile"]["overflow"], 1)
        self.assertIn("no edited files yet", r["after"]["emptyText"])
        self.assertFalse(r["after"]["edited"])
        self.assertFalse(r["after"]["caret"])
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "hello edited")


    def test_browser_edited_appears_without_reload(self):
        """接收方编辑后，主人页进入 shares 即可看到 edited 子行，无需 F5。"""
        md = os.path.join(self.root1, "doc.md")
        old = "- [ ] one\n- [x] two\n"
        new = "- [x] one\n- [x] two\n"
        with open(md, "w", encoding="utf-8") as fh:
            fh.write(old)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["doc.md"]], edit_limit=1)
        js = (_JS_EDITED_PROBE.replace("URLV", json.dumps(base))
              .replace("PASSV", json.dumps("test-password"))
              .replace("SHAREV", json.dumps(share["path"]))
              .replace("NEWC", json.dumps(new)))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertFalse(r["before"]["edited"], "前置：页面加载时还没有 edited 行")
        self.assertTrue(r["edit"].get("success"), r["edit"])
        self.assertTrue(r["after"]["edited"],
                        "进入 shares 后应直接看到 edited 子行，实际: %s" % r["after"])
        self.assertIn("1", r["after"]["text"])


    def test_browser_poll_updates_with_search_focus(self):
        """搜索框有焦点时 5s 轮询不得停摆（旧版 activeElement 直接 return）。"""
        with open(os.path.join(self.root1, "seed.txt"), "w", encoding="utf-8") as fh:
            fh.write("seed")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        js = (_JS_SERVICE_WATCH_FOCUS.replace("URLV", json.dumps(base))
              .replace("PASSV", json.dumps("test-password"))
              .replace("DIRV", json.dumps(self.root1)))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["focused"], "q")
        self.assertNotIn("focus-late.txt", r["before"])
        self.assertIn("focus-late.txt", r["after"],
                      "搜索框有焦点时轮询也必须刷新列表")
        self.assertEqual(r["focusedAfter"], "q", "刷新不得夺走输入焦点")


    def test_browser_directory_nav_clears_selection(self):
        """目录导航清空隐藏选择；cut→导航→paste 仍可用。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("a")
        with open(os.path.join(self.root1, "b.txt"), "w", encoding="utf-8") as fh:
            fh.write("b")
        sub = os.path.join(self.root1, "sub")
        os.makedirs(sub)
        with open(os.path.join(sub, "d.txt"), "w", encoding="utf-8") as fh:
            fh.write("d")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        js = (_JS_NAV_SELECTION_PROBE.replace("URLV", json.dumps(base))
              .replace("PASSV", json.dumps("test-password")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["root"]["sel"], "[3]")
        self.assertFalse(r["root"]["trashHidden"])
        self.assertEqual(r["sub"]["sel"], "[0]", "进入子目录后旧选择必须清空")
        self.assertTrue(r["sub"]["trashHidden"], "无可见选择时批量删除不得可用")
        self.assertEqual(r["back"]["sel"], "[0]")
        self.assertEqual(r["cutSel"], "[1]")
        self.assertEqual(r["afterCutNav"]["sel"], "[0]")
        self.assertFalse(r["afterCutNav"]["pasteHidden"], "CLIP 不应随导航清空")
        self.assertTrue(r["pasted"], "cut→导航→paste 必须仍能落到目标目录")


    def test_browser_system_paste_uploads_and_keydown(self):
        """CLIP 为空时 Ctrl+V 不吞原生 paste；系统剪贴板文件落到当前目录。"""
        with open(os.path.join(self.root1, "seed.txt"), "w", encoding="utf-8") as fh:
            fh.write("seed")
        _proc, port = self._start("--allow", self.root1, allow=False)
        base = "http://127.0.0.1:%d" % port
        js = (_JS_PASTE_PROBE.replace("URLV", json.dumps(base))
              .replace("PASSV", json.dumps("test-password")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertFalse(r["keydownPrevented"],
                         "CLIP 为空时 Ctrl+V 必须放行原生 paste")
        self.assertFalse(r["shiftPrevented"],
                         "Ctrl+Shift+V 必须放行系统 paste")
        self.assertTrue(r["ui"]["before"], "paste 按钮必须在 new folder 前")
        self.assertTrue(r["rows"])
        path = os.path.join(self.root1, "clip.txt")
        self.assertTrue(os.path.isfile(path), "系统剪贴板文件应落到当前目录")
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "pasted-content")
        self.assertFalse(r["sys"].get("err"), "无法替换 navigator.clipboard: %s" % r["sys"])
        self.assertFalse(r["sys"].get("hidden"), "可写目录应显示 paste 按钮")
        self.assertTrue(r["pngRows"], "手机 paste 按钮未生成 pasted-*.png：toast=%r sys=%r"
                        % (r.get("toastText"), r.get("sys")))
        pngs = glob.glob(os.path.join(self.root1, "pasted-*.png"))
        self.assertEqual(len(pngs), 1, "手机 paste 按钮路径应生成 pasted-*.png")
        with open(pngs[0], "rb") as fh:
            self.assertEqual(fh.read(), b"pngbytes")
        self.assertTrue(r["mdRows"], "文本粘贴应生成 2 个 pasted-*.md：toast=%r"
                        % r.get("toastText"))
        mds = sorted(glob.glob(os.path.join(self.root1, "pasted-*.md")))
        self.assertEqual(len(mds), 2, "PC Ctrl+V 与手机按钮各保存一个 md")
        contents = set()
        for md in mds:
            with open(md, encoding="utf-8") as fh:
                contents.add(fh.read())
        self.assertEqual(contents, {"# pasted md\n\nhello", "# mobile md"})


    def test_browser_clipboard_error_fallbacks(self):
        """read() 被拒时回退 readText；权限/空剪贴板不再误报 HTTPS。"""
        with open(os.path.join(self.root1, "seed.txt"), "w", encoding="utf-8") as fh:
            fh.write("seed")
        _proc, port = self._start("--allow", self.root1, allow=False)
        base = "http://127.0.0.1:%d" % port
        js = (_JS_CLIPBOARD_ERROR_PROBE.replace("URLV", json.dumps(base))
              .replace("PASSV", json.dumps("test-password")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["fallback"], "read() 被拒时应回退 readText() 并保存文本")
        mds = glob.glob(os.path.join(self.root1, "pasted-*.md"))
        self.assertEqual(len(mds), 1, mds)
        with open(mds[0], encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "fallback text")
        self.assertNotIn("HTTPS", r["permToast"], r["permToast"])
        self.assertTrue("允许" in r["permToast"] or "权限" in r["permToast"],
                        r["permToast"])
        self.assertIn("空", r["emptyToast"], r["emptyToast"])


    def test_browser_preview_copy_text(self):
        """文本预览 copy 复制源文本；md 不复制渲染结果；编辑态隐藏。"""
        note = "hello\nworld\n"
        doc = "# Title\n\n**bold**\n"
        with open(os.path.join(self.root1, "note.txt"), "w", encoding="utf-8") as fh:
            fh.write(note)
        with open(os.path.join(self.root1, "doc.md"), "w", encoding="utf-8") as fh:
            fh.write(doc)
        _proc, port = self._start("--allow", self.root1, allow=False)
        base = "http://127.0.0.1:%d" % port
        js = (_JS_COPY_TEXT_PROBE.replace("URLV", json.dumps(base))
              .replace("PASSV", json.dumps("test-password")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["fake"].get("ok"), "无法替换 navigator.clipboard: %s" % r["fake"])
        self.assertEqual(r["txtCopy"], note, "txt 应复制原文")
        self.assertEqual(r["mdCopy"], doc, "md 应复制 Markdown 源码而不是渲染结果")
        self.assertTrue(r["editHidden"], "编辑态必须隐藏 copy")
        self.assertFalse(r["afterEditHidden"], "退出编辑后 copy 应恢复")
        self.assertLessEqual(r["mob"]["actsRight"], r["mob"]["paneRight"] + 1,
                             "390 下预览操作条不得溢出 pane：%r" % r["mob"])
        self.assertFalse(r["mob"]["docOverflow"], "390 下不得横向溢出：%r" % r["mob"])


    def test_browser_folder_drop_upload(self):
        """模拟文件夹拖入，保留 sub/ 与空目录，文件落到正确层级。"""
        _proc, port = self._start("--allow", self.root1, allow=False)
        base = "http://127.0.0.1:%d" % port
        js = (_JS_FOLDER_DROP_PROBE.replace("URLV", json.dumps(base))
              .replace("PASSV", json.dumps("test-password"))
              .replace("CONFLICTV", "false")
              .replace("WAITV", json.dumps("root.txt")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertIn("root.txt", r["rows"])
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "root.txt")))
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "sub", "a.txt")))
        self.assertTrue(os.path.isdir(os.path.join(self.root1, "sub", "empty")))


    def test_browser_folder_drop_conflict_batch(self):
        """整批预检后只弹一次冲突层，rename 应用到冲突文件。"""
        with open(os.path.join(self.root1, "root.txt"), "w", encoding="utf-8") as fh:
            fh.write("old")
        _proc, port = self._start("--allow", self.root1, allow=False)
        base = "http://127.0.0.1:%d" % port
        js = (_JS_FOLDER_DROP_PROBE.replace("URLV", json.dumps(base))
              .replace("PASSV", json.dumps("test-password"))
              .replace("CONFLICTV", "true")
              .replace("WAITV", json.dumps("root (1).txt")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertIn("1 项", r["conflictName"])
        self.assertIn("root (1).txt", r["rows"])
        with open(os.path.join(self.root1, "root.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "old")
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "sub", "a.txt")))


    def test_browser_preview_online_toggle(self):
        """HTML 预览头 online 开关——默认关、切到联网 token、再点回离线。"""
        with open(os.path.join(self.root1, "tool.html"), "w", encoding="utf-8") as fh:
            fh.write("<html><body><h1>tool</h1></body></html>")
        with open(os.path.join(self.root1, "note.txt"), "w", encoding="utf-8") as fh:
            fh.write("hi")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        js = (_JS_ONLINE_PROBE.replace("URLV", json.dumps(base))
              .replace("PASSV", json.dumps("test-password")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertFalse(r["before"]["btn"]["hidden"], "HTML 预览应显示 online 开关")
        self.assertEqual(r["before"]["btn"]["pressed"], "false")
        self.assertEqual(r["before"]["btn"]["text"], "online")
        self.assertIn("connect-src 'none'", r["offCsp"])
        self.assertNotEqual(r["afterOn"]["src"], r["before"]["src"])
        self.assertEqual(r["afterOn"]["btn"]["pressed"], "true")
        self.assertIn("connect-src 'self' https: http: ws: wss:", r["onCsp"])
        self.assertIn("frame-src 'none'", r["onCsp"])
        self.assertEqual(r["afterOff"]["src"], r["before"]["src"])
        self.assertEqual(r["afterOff"]["btn"]["pressed"], "false")
        self.assertIn("connect-src 'none'", r["offCsp"])
        # 预览头文本开关之间补中点；纯图标 #lbRaw 不参与
        self.assertEqual(r["facts"]["labels"], ["online", "hosting", "link"])
        self.assertEqual(r["facts"]["seps"], 2)
        self.assertEqual(r["facts"]["sepText"], "·")


    def test_browser_markdown_same_dir_svg_renders(self):
        """（原）：服务模式同目录 SVG 在 md 里真渲染，脚本不执行。

         复核的是临时服务；这里钉 **run** 模式：`raw` 仍回 attachment，但 `<img>`
        子资源必须真解码；同时守住「不重开同源脚本执行面」的边界。
        """
        with open(os.path.join(self.root1, "pic.svg"), "w", encoding="utf-8") as fh:
            fh.write(
                "<svg xmlns='http://www.w3.org/2000/svg' width='40' height='20'>"
                "<script>document.documentElement.dataset.xss='svg'</script>"
                "<rect width='40' height='20' fill='red'/></svg>")
        with open(os.path.join(self.root1, "doc.md"), "w", encoding="utf-8") as fh:
            fh.write("![svg](pic.svg)\n")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        js = (_JS_MD_SVG_SERVICE_PROBE.replace("URLV", json.dumps(base))
              .replace("PASSV", json.dumps("test-password")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["imgCount"], 1, r)
        self.assertIn("/raw/", r["src"] or "")
        self.assertIn("pic.svg", r["src"] or "")
        self.assertEqual(r["naturalWidth"], 40, r)
        self.assertEqual(r["naturalHeight"], 20, r)
        self.assertIsNone(r["xss"], "SVG 内脚本不得执行")
        svg = [x for x in r["responses"] if "pic.svg" in x["url"]]
        self.assertTrue(svg, r["responses"])
        served = [x for x in svg if x["status"] == 200]
        self.assertTrue(served, svg)
        self.assertTrue(all("attachment" in (x["cd"] or "") for x in served),
                        "raw 对 SVG 仍须 attachment: %s" % svg)
        self.assertTrue(any((x["ctype"] or "").startswith("image/svg+xml") for x in served),
                        svg)


    def test_browser_preview_share_default_edit(self):
        """预览头 share 用当前文件开分享；txt/md 默认开 edit，HTML 不显示编辑组。"""
        with open(os.path.join(self.root1, "note.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello preview share")
        with open(os.path.join(self.root1, "page.html"), "w", encoding="utf-8") as fh:
            fh.write("<html><body>hi</body></html>")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        js = (_JS_PREVIEW_SHARE_PROBE.replace("URLV", json.dumps(base))
              .replace("PASSV", json.dumps("test-password")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["btn"]["borderTop"], "0px")
        self.assertEqual(r["btn"]["borderBottom"], "dotted")
        self.assertEqual(r["txtModal"]["count"], "1")
        self.assertEqual(r["txtModal"]["edit"], "1")
        self.assertFalse(r["txtModal"]["groupHidden"])
        self.assertTrue(r["editHidden"])
        self.assertEqual(r["htmlModal"]["edit"], "0")
        self.assertTrue(r["htmlModal"]["groupHidden"])


    def test_browser_filter_sets(self):
        """ 真浏览器：命令行 set/unset、过滤/互斥/chips、无 +/弹层、持久化、特殊视图。"""
        for name in ("a.gba", "b.gbc", "c.txt"):
            with open(os.path.join(self.root1, name), "w", encoding="utf-8") as fh:
                fh.write(name)
        os.makedirs(os.path.join(self.root1, "sub"))
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        status, res = self._json_call(
            opener, base, "/settings/filter-sets",
            {"sets": [{"name": "roms", "exts": ["gba", "gbc"]}]}, csrf)
        self.assertEqual(status, 200, res)
        js = """const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([p.waitForNavigation({ waitUntil: 'networkidle0' }),
                     p.keyboard.press('Enter')]);
  await p.waitForSelector('#fSets .frow');
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const rows = () => p.evaluate(() => [...document.querySelectorAll(
    '#content tbody .name a')].map(x => x.textContent));
  const dirs = () => p.$$eval('#content tbody tr.drow', a => a.length);
  const chips = () => p.evaluate(() => [...document.querySelectorAll(
    '#chips .chip')].map(x => x.textContent.trim()));
  const labels = () => p.evaluate(() => [...document.querySelectorAll(
    '#fSets .frow .lb2 bdi')].map(x => x.textContent));
  const setQ = v => p.evaluate((v) => {
    const q = document.getElementById('q');
    q.value = v; q.dispatchEvent(new Event('input', {bubbles: true}));
  }, v);
  const out = {};
  out.labels = await labels();
  out.counts = await p.evaluate(() => [...document.querySelectorAll(
    '#fSets .frow .n')].map(x => x.textContent));
  out.hasEdit = await p.evaluate(() => !!document.getElementById('setsEdit'));
  out.hasModal = await p.evaluate(() => !!document.getElementById('setsOv'));
  out.dirsAll = await dirs();
  // 搜索词按目录名匹配（大小写不敏感），目录不再随搜索消失。
  await setQ('SUB'); await wait(250);
  out.dirsBySearch = await dirs();
  out.rowsBySearch = await rows();
  out.chipsBySearch = await chips();
  await setQ(''); await wait(250);
  await p.click('#fSets [data-f="set"]'); await wait(200);
  out.rowsBySet = await rows();
  out.dirsBySet = await dirs();
  out.countBySet = await p.$eval('#count', e => e.textContent);
  out.chipsBySet = await chips();
  out.setActive = await p.$eval('#fSets .frow', e => e.classList.contains('on'));
  await p.click('#fType [data-v="txt"]'); await wait(200);
  out.rowsByType = await rows();
  out.dirsByType = await dirs();
  out.countByType = await p.$eval('#count', e => e.textContent);
  out.chipsByType = await chips();
  out.typeActive = await p.$eval('#fType [data-v="txt"]', e => e.classList.contains('on'));
  out.setActiveAfterType = await p.$eval('#fSets .frow', e => e.classList.contains('on'));
  await p.click('#fType [data-v=""]'); await wait(150);
  await setQ('peekserver set gba2 = .gba');
  out.cmdHint = await p.$eval('#cmdHint', e => e.textContent);
  out.rowsBeforeEnter = await rows();
  await p.focus('#q');
  await p.keyboard.press('Enter');
  await p.waitForFunction(() => [...document.querySelectorAll(
    '#fSets .frow .lb2 bdi')].some(x => x.textContent === 'gba2'), { timeout: 5000 });
  out.afterSetLabels = await labels();
  out.toastAfterSet = await p.$eval('#toast', e => e.textContent);
  await setQ('peekserver unset gba2');
  await p.focus('#q');
  await p.keyboard.press('Enter');
  await p.waitForFunction(() => ![...document.querySelectorAll(
    '#fSets .frow .lb2 bdi')].some(x => x.textContent === 'gba2'), { timeout: 5000 });
  out.afterUnsetLabels = await labels();
  await setQ('peekserver nope');
  await p.focus('#q');
  await p.keyboard.press('Enter');
  await wait(300);
  out.errorToast = await p.$eval('#toast', e => e.textContent);
  out.errorHint = await p.$eval('#cmdHint', e => e.textContent);
  await p.keyboard.press('Escape'); await wait(120);
  out.escQ = await p.$eval('#q', e => e.value);
  out.escHint = await p.$eval('#cmdHint', e => e.textContent);
  await p.reload({ waitUntil: 'networkidle0' });
  await p.waitForSelector('#fSets .frow');
  out.afterReload = await labels();
  await p.setViewport({ width: 390, height: 844 });
  await p.reload({ waitUntil: 'networkidle0' });
  await p.waitForSelector('#fSets .frow');
  out.mobile = await p.evaluate(() => ({
    hasEdit: !!document.getElementById('setsEdit'),
    hasModal: !!document.getElementById('setsOv'),
    hasCmd: !!document.getElementById('q'),
    overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth
  }));
  await p.evaluate(() => document.querySelector('[data-trash]').click());
  await wait(300);
  out.setsInTrash = await p.$$eval('#fSets .frow', a => a.length);
  out.editInTrash = await p.evaluate(() => !!document.getElementById('setsEdit'));
  out.modalInTrash = await p.evaluate(() => !!document.getElementById('setsOv'));
  await b.close();
  console.log(JSON.stringify(Object.assign({ errors: errs }, out)));
})();
"""
        js = js.replace("URLV", json.dumps(base)).replace("PASSV", json.dumps("test-password"))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["labels"], ["roms"])
        self.assertEqual(r["counts"], ["2"])
        self.assertFalse(r["hasEdit"], "不再有 TYPE + 入口")
        self.assertFalse(r["hasModal"], "不再有 filter sets 弹层")
        self.assertEqual(r["dirsAll"], 1, "默认视图应显示目录")
        # 搜索词匹配目录名（大小写不敏感；输入已 lowercase，仍显式用大写验）。
        self.assertEqual(r["dirsBySearch"], 1, "搜索应保留命中的目录")
        self.assertEqual(r["rowsBySearch"], ["sub"])
        self.assertEqual(r["chipsBySearch"], ['search: "sub"'])
        #  supersedes type/筛选集激活时目录保留供导航，但不参与文件过滤。
        self.assertEqual(r["dirsBySet"], 1, "筛选集激活时目录保留")
        self.assertEqual(r["countBySet"], "total 4 · dirs 1 · shown 3")
        self.assertEqual(r["rowsBySet"], ["sub", "a.gba", "b.gbc"])
        self.assertEqual(r["chipsBySet"], ["set: roms"])
        self.assertTrue(r["setActive"])
        self.assertEqual(r["dirsByType"], 1, "TYPE 激活时目录保留")
        self.assertEqual(r["countByType"], "total 4 · dirs 1 · shown 2")
        self.assertEqual(r["rowsByType"], ["sub", "c.txt"])
        self.assertEqual(r["chipsByType"], ["type: text"])
        self.assertTrue(r["typeActive"])
        self.assertFalse(r["setActiveAfterType"])
        self.assertIn("run", r["cmdHint"])
        self.assertEqual(r["rowsBeforeEnter"], ["sub", "a.gba", "b.gbc", "c.txt"],
                         "命令输入不应作为搜索词过滤")
        self.assertEqual(r["afterSetLabels"], ["roms", "gba2"])
        self.assertIn("saved", r["toastAfterSet"])
        self.assertEqual(r["afterUnsetLabels"], ["roms"])
        self.assertIn("usage", r["errorToast"])
        self.assertIn("run", r["errorHint"])
        self.assertEqual(r["escQ"], "")
        self.assertIn("filter", r["escHint"])
        self.assertEqual(r["afterReload"], ["roms"], "命令写入服务端，刷新后仍在")
        self.assertFalse(r["mobile"]["hasEdit"])
        self.assertFalse(r["mobile"]["hasModal"])
        self.assertTrue(r["mobile"]["hasCmd"])
        self.assertLessEqual(r["mobile"]["overflow"], 1)
        self.assertEqual(r["setsInTrash"], 0)
        self.assertFalse(r["editInTrash"])
        self.assertFalse(r["modalInTrash"])

    def test_browser_command_dropdown(self):
        """peekserver 前缀命令下拉——前缀匹配、命令优先/默认选中、文件后置、
        Tab 补全、set/unset 模板提交、accent 执行、点击行、axx 无匹配、Esc 两层。"""
        for name in ("accent-notes.txt", "alpha.txt"):
            with open(os.path.join(self.root1, name), "w", encoding="utf-8") as fh:
                fh.write(name)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        js = (_JS_CMD_DROPDOWN_PROBE.replace("URLV", json.dumps(base))
              .replace("PASSV", json.dumps("test-password")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        # 1) peekserver ac：命令区在前（accent 系列），文件 accent-notes.txt 在后
        ac = r["ac"]
        self.assertFalse(ac["hidden"])
        self.assertEqual(ac["expanded"], "true")
        self.assertEqual(ac["q"], "peekserver ac")
        self.assertIn("run", ac["hint"])
        # WCMD 复用 #q，不显示清除按钮，保留 run 提示
        self.assertTrue(ac["clearHidden"], ac)
        self.assertFalse(ac["hintHidden"], ac)
        self.assertEqual(ac["secs"], ["commands", "files"])
        self.assertEqual([x["kind"] for x in ac["rows"]],
                         ["cmd"] * 6 + ["file"])
        self.assertEqual([x["name"] for x in ac["rows"][:6]], [
            "peekserver accent", "peekserver accent green",
            "peekserver accent blue", "peekserver accent violet",
            "peekserver accent teal", "peekserver accent rose"])
        self.assertEqual([x["act"] for x in ac["rows"][:6]], ["run"] * 6)
        self.assertEqual(ac["rows"][-1]["name"], "accent-notes.txt")
        self.assertTrue(ac["rows"][0]["on"])
        self.assertEqual(ac["rows"][0]["aria"], "true")
        self.assertEqual(ac["active"], "sdrop-r0")
        self.assertIn("7 results", ac["foot"])
        self.assertIn("tab complete", ac["foot"])
        self.assertEqual(ac["drop"]["x"], ac["cmd"]["x"])
        self.assertEqual(ac["drop"]["w"], ac["cmd"]["w"])
        self.assertLessEqual(abs(ac["drop"]["y"] - (ac["cmd"]["y"] + ac["cmd"]["h"])), 2)
        # 2) 前缀 s → set 模板；Tab 补全到 "peekserver set "；补参数后 Enter 提交
        s = r["s"]
        self.assertEqual(s["rows"][0]["name"], "peekserver set")
        self.assertEqual(s["rows"][0]["kind"], "cmd")
        self.assertEqual(s["rows"][0]["act"], "fill")
        self.assertTrue(s["rows"][0]["on"])
        self.assertEqual([x["name"] for x in s["rows"] if x["kind"] == "cmd"],
                         ["peekserver set"])
        self.assertEqual(r["tabSet"]["q"], "peekserver set ")
        self.assertTrue(r["tabSet"]["hidden"])
        self.assertEqual(r["tabSet"]["focus"], "q")
        self.assertIn("saved", r["afterSet"]["toast"])
        self.assertEqual(r["afterSet"]["q"], "")
        self.assertIn("filter", r["afterSet"]["hint"])
        self.assertTrue(r["afterSet"]["hidden"])
        # 3) 前缀 u → unset 模板；Tab 补全、参数、Enter 删除
        u = r["u"]
        self.assertEqual([x["name"] for x in u["rows"]], ["peekserver unset"])
        self.assertEqual(u["rows"][0]["act"], "fill")
        self.assertTrue(u["rows"][0]["on"])
        self.assertEqual(r["tabUnset"]["q"], "peekserver unset ")
        self.assertTrue(r["tabUnset"]["hidden"])
        self.assertIn("removed", r["afterUnset"]["toast"])
        self.assertEqual(r["afterUnset"]["q"], "")
        self.assertIn("filter", r["afterUnset"]["hint"])
        # 4) Enter 激活默认 accent 行（显示当前强调色，不打开/不改设置）
        self.assertIn("accent:", r["afterShow"]["toast"])
        self.assertEqual(r["afterShow"]["q"], "")
        self.assertIn("filter", r["afterShow"]["hint"])
        self.assertTrue(r["afterShow"]["hidden"])
        # 5) 真实鼠标点击 accent blue 行：WCMD blur 不提前结束，命令执行成功
        self.assertEqual(r["afterClickBlue"]["accent"], "blue")
        self.assertIn("accent: blue", r["afterClickBlue"]["toast"])
        self.assertEqual(r["afterClickBlue"]["q"], "")
        self.assertIn("filter", r["afterClickBlue"]["hint"])
        self.assertTrue(r["afterClickBlue"]["hidden"])
        # 6) peekserver axx：前缀不匹配任何命令 → 下拉关闭；Enter 仍走原提交/报错
        axx = r["axx"]
        self.assertTrue(axx["hidden"])
        self.assertEqual(axx["expanded"], "false")
        self.assertEqual(axx["rows"], [])
        self.assertEqual(axx["q"], "peekserver axx")
        self.assertIn("run", axx["hint"])
        self.assertIn("usage", r["axxSubmit"]["toast"])
        self.assertEqual(r["axxSubmit"]["q"], "peekserver axx")
        self.assertIn("run", r["axxSubmit"]["hint"])
        self.assertEqual(r["afterEsc"]["q"], "")
        self.assertIn("filter", r["afterEsc"]["hint"])
        # 7) Esc 先关下拉、再退出 WCMD
        self.assertTrue(r["esc1"]["hidden"])
        self.assertEqual(r["esc1"]["q"], "peekserver ac")
        self.assertIn("run", r["esc1"]["hint"])
        self.assertEqual(r["esc1"]["expanded"], "false")
        self.assertEqual(r["esc2"]["q"], "")
        self.assertIn("filter", r["esc2"]["hint"])
        self.assertTrue(r["esc2"]["hidden"])
        # 8) 普通 ac 查询不出命令，只出文件下拉
        plain = r["plain"]
        self.assertFalse(plain["hidden"])
        self.assertEqual(plain["secs"], ["files"])
        self.assertEqual([x["kind"] for x in plain["rows"]], ["file"])
        self.assertEqual(plain["rows"][0]["name"], "accent-notes.txt")
        self.assertTrue(plain["rows"][0]["on"])
        # 普通搜索有内容时显示清除 × 并替换提示
        self.assertFalse(plain["clearHidden"], plain)
        self.assertTrue(plain["hintHidden"], plain)

    def test_browser_command_dropdown_slash(self):
        """`/` 主触发命令下拉——/ac 短形式/文件后置、/s `/u` 模板补全提交、
        /accent Enter/点击、/th 无匹配报错、Esc 两层、普通 ac 与 peekserver 兼容。"""
        for name in ("accent-notes.txt", "alpha.txt"):
            with open(os.path.join(self.root1, name), "w", encoding="utf-8") as fh:
                fh.write(name)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        js = (_JS_CMD_SLASH_PROBE.replace("URLV", json.dumps(base))
              .replace("PASSV", json.dumps("test-password")))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        # 1) /ac：6 条 accent 命令短形式在前，accent-notes.txt 在后、命令默认选中
        ac = r["ac"]
        self.assertFalse(ac["hidden"])
        self.assertEqual(ac["expanded"], "true")
        self.assertEqual(ac["q"], "/ac")
        self.assertIn("run", ac["hint"])
        self.assertEqual(ac["secs"], ["commands", "files"])
        self.assertEqual([x["kind"] for x in ac["rows"]],
                         ["cmd"] * 6 + ["file"])
        self.assertEqual([x["name"] for x in ac["rows"][:6]], [
            "/accent", "/accent green", "/accent blue", "/accent violet",
            "/accent teal", "/accent rose"])
        self.assertEqual([x["value"] for x in ac["rows"][:6]], [
            "/accent", "/accent green", "/accent blue", "/accent violet",
            "/accent teal", "/accent rose"])
        self.assertEqual([x["act"] for x in ac["rows"][:6]], ["run"] * 6)
        self.assertEqual(ac["rows"][-1]["name"], "accent-notes.txt")
        self.assertTrue(ac["rows"][0]["on"])
        self.assertEqual(ac["active"], "sdrop-r0")
        self.assertIn("7 results", ac["foot"])
        # 2) /s → /set 模板；Tab 补全到 "/set "；补参数 Enter 提交
        s = r["s"]
        self.assertEqual([x["name"] for x in s["rows"] if x["kind"] == "cmd"],
                         ["/set"])
        self.assertEqual(s["rows"][0]["act"], "fill")
        self.assertTrue(s["rows"][0]["on"])
        self.assertEqual(r["tabSet"]["q"], "/set ")
        self.assertTrue(r["tabSet"]["hidden"])
        self.assertEqual(r["tabSet"]["focus"], "q")
        self.assertIn("saved", r["afterSet"]["toast"])
        self.assertEqual(r["afterSet"]["q"], "")
        self.assertIn("filter", r["afterSet"]["hint"])
        self.assertTrue(r["afterSet"]["hidden"])
        # 3) /u → /unset 模板；Tab 补全、参数、Enter 删除
        u = r["u"]
        self.assertEqual([x["name"] for x in u["rows"]], ["/unset"])
        self.assertEqual(u["rows"][0]["act"], "fill")
        self.assertTrue(u["rows"][0]["on"])
        self.assertEqual(r["tabUnset"]["q"], "/unset ")
        self.assertTrue(r["tabUnset"]["hidden"])
        self.assertIn("removed", r["afterUnset"]["toast"])
        self.assertEqual(r["afterUnset"]["q"], "")
        self.assertIn("filter", r["afterUnset"]["hint"])
        # 4) Enter 激活 /accent 默认行
        self.assertIn("accent:", r["afterShow"]["toast"])
        self.assertEqual(r["afterShow"]["q"], "")
        self.assertIn("filter", r["afterShow"]["hint"])
        self.assertTrue(r["afterShow"]["hidden"])
        # 5) 真实鼠标点击 /accent blue：blur 不提前结束，命令执行成功
        self.assertEqual(r["afterClickBlue"]["accent"], "blue")
        self.assertIn("accent: blue", r["afterClickBlue"]["toast"])
        self.assertEqual(r["afterClickBlue"]["q"], "")
        self.assertIn("filter", r["afterClickBlue"]["hint"])
        self.assertTrue(r["afterClickBlue"]["hidden"])
        # 6) /th：无匹配关闭下拉；Enter 仍走原提交并报 usage；Esc 恢复
        th = r["th"]
        self.assertTrue(th["hidden"])
        self.assertEqual(th["expanded"], "false")
        self.assertEqual(th["rows"], [])
        self.assertEqual(th["q"], "/th")
        self.assertIn("run", th["hint"])
        self.assertIn("usage", r["thSubmit"]["toast"])
        self.assertEqual(r["thSubmit"]["q"], "/th")
        self.assertIn("run", r["thSubmit"]["hint"])
        self.assertEqual(r["afterEsc"]["q"], "")
        self.assertIn("filter", r["afterEsc"]["hint"])
        # 7) Esc 先关下拉、再退出 WCMD
        self.assertTrue(r["esc1"]["hidden"])
        self.assertEqual(r["esc1"]["q"], "/ac")
        self.assertIn("run", r["esc1"]["hint"])
        self.assertEqual(r["esc1"]["expanded"], "false")
        self.assertEqual(r["esc2"]["q"], "")
        self.assertIn("filter", r["esc2"]["hint"])
        self.assertTrue(r["esc2"]["hidden"])
        # 8) 普通 ac 不出命令，只出文件
        plain = r["plain"]
        self.assertFalse(plain["hidden"])
        self.assertEqual(plain["secs"], ["files"])
        self.assertEqual([x["kind"] for x in plain["rows"]], ["file"])
        self.assertEqual(plain["rows"][0]["name"], "accent-notes.txt")
        self.assertTrue(plain["rows"][0]["on"])
        # 9) peekserver ac 兼容：仍展开规范形式
        compat = r["compat"]
        self.assertFalse(compat["hidden"])
        self.assertEqual([x["name"] for x in compat["rows"][:6]], [
            "peekserver accent", "peekserver accent green",
            "peekserver accent blue", "peekserver accent violet",
            "peekserver accent teal", "peekserver accent rose"])
        self.assertEqual(compat["rows"][-1]["name"], "accent-notes.txt")
        # 10) 单独 / 展开全部 8 条斜杠命令
        so = r["slashOnly"]
        self.assertFalse(so["hidden"])
        self.assertEqual(so["secs"], ["commands"])
        self.assertEqual([x["name"] for x in so["rows"]], [
            "/accent", "/accent green", "/accent blue", "/accent violet",
            "/accent teal", "/accent rose", "/set", "/unset"])
        self.assertTrue(so["rows"][0]["on"])
        self.assertIn("8 results", so["foot"])


    def test_browser_trash_pagination_search(self):
        """ 真浏览器：250 条翻页、搜索/清空、每页 50。"""
        for b in range(2):
            batch = os.path.join(self.root1, ".trash", "20260101-00000%d-abc" % b)
            os.makedirs(batch)
            items = []
            for j in range(125):
                rel = "d%02d/f%03d.txt" % (j % 10, j)
                path = os.path.join(batch, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                open(path, "w").close()
                items.append({"rel": rel, "name": os.path.basename(rel)})
            ds._trash_manifest_write(batch, items)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        js = """const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([p.waitForNavigation({ waitUntil: 'networkidle0' }),
                     p.keyboard.press('Enter')]);
  await p.evaluate(() => document.querySelector('[data-trash]').click());
  await p.waitForSelector('#content table.trashlist tbody tr');
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const rows = () => p.$$eval('#content table.trashlist tbody tr', a => a.length);
  const first = () => p.$eval('#content table.trashlist tbody tr .name', e => e.textContent);
  const count = () => p.$eval('#count', e => e.textContent);
  const out = {};
  out.rows1 = await rows();
  out.first1 = await first();
  out.count1 = await count();
  out.per = await p.$eval('#pager .sz', e => e.textContent);
  await p.click('#pager [data-go="2"]');
  await wait(350);
  out.rows2 = await rows();
  out.pageInfo = await p.$eval('#pager .pages', e => e.textContent);
  await p.type('#q', 'f00');
  await wait(500);
  out.searchRows = await rows();
  out.searchCount = await count();
  out.chip = await p.$eval('#chips .chip', e => e.textContent.trim());
  out.nextDisabled = await p.evaluate(() => {
    const b = document.querySelector('#pager [data-go="2"]');
    return b ? b.disabled : true; });
  await p.evaluate(() => document.getElementById('clearFilters').click());
  await wait(400);
  out.afterClear = await count();
  /* 每页循环 100 → 300 → …；300/page 下 250 条一页全出*/
  await p.click('#pager .sz'); await wait(400);
  out.rows300 = await rows();
  out.per300 = await p.$eval('#pager .sz', e => e.textContent);
  await p.click('#pager .sz'); await wait(250);
  await p.click('#pager .sz'); await wait(250);
  await p.click('#pager .sz'); await wait(250);   /* 回到 100*/
  await p.setViewport({ width: 390, height: 844 });
  await p.reload({ waitUntil: 'networkidle0' });
  await p.evaluate(() => document.querySelector('[data-trash]').click());
  await p.waitForSelector('#content table.trashlist tbody tr');
  out.mobile = await p.evaluate(() => {
    const pager = document.getElementById('pager');
    const box = document.querySelector('#pager .pgsize');
    return { overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
             pagerOverflow: pager.scrollWidth > pager.clientWidth + 1,
             pagerBtns: pager.querySelectorAll('button[data-go]').length,
             pszVisible: box ? getComputedStyle(box).display !== 'none' : false,
             per: document.querySelector('#pager .sz').textContent };
  });
  await b.close();
  console.log(JSON.stringify(Object.assign({ errors: errs }, out)));
})();
"""
        js = js.replace("URLV", json.dumps(base)).replace("PASSV", json.dumps("test-password"))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["rows1"], 100)
        self.assertIn("250 items", r["count1"])
        self.assertEqual(r["per"], "100/page")
        self.assertEqual(r["rows2"], 100)
        self.assertEqual(r["pageInfo"], "2/3")
        self.assertEqual(r["searchRows"], 20)        # f000-f009 × 2 批次
        self.assertIn("20 matches / 250 items", r["searchCount"])
        self.assertEqual(r["chip"], 'search: "f00"')
        self.assertTrue(r["nextDisabled"])           # 搜索结果不足一页
        self.assertIn("250 items", r["afterClear"], json.dumps(r))
        self.assertEqual(r["rows300"], 250)
        self.assertEqual(r["per300"], "300/page")
        self.assertFalse(r["mobile"]["overflow"])
        self.assertFalse(r["mobile"]["pagerOverflow"])
        self.assertEqual(r["mobile"]["pagerBtns"], 2)
        self.assertTrue(r["mobile"]["pszVisible"], "手机也显示 100/page")
        self.assertEqual(r["mobile"]["per"], "100/page")


    def test_browser_mobile_dock_preview_breadcrumb(self):
        """390px 深路径不顶出视图、长行 txt 不撑宽预览、八按钮 dock 不出屏。"""
        deep = os.path.join(self.root1, "DCIM", "Camera",
                            "2024-11-16-anime-wallpapers", "夜拍长文件夹名称测试")
        os.makedirs(deep, exist_ok=True)
        with open(os.path.join(deep, "x.txt"), "w", encoding="utf-8") as fh:
            fh.write("x\n")
        with open(os.path.join(self.root1, "long.txt"), "w", encoding="utf-8") as fh:
            fh.write("获取:1 http://deb.debian.org/debian trixie/main arm64 "
                     + "a" * 260 + "\n")
        for name in ("f1.txt", "f2.txt"):
            with open(os.path.join(self.root1, name), "w", encoding="utf-8") as fh:
                fh.write("x\n")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        js = """const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const box = sel => p.$eval(sel, e => { const r = e.getBoundingClientRect();
    return { x: Math.round(r.x), w: Math.round(r.width), right: Math.round(r.right),
             h: Math.round(r.height) };
  }).catch(() => null);
  const doc = () => p.evaluate(() => ({
    inner: window.innerWidth,
    overflow: document.documentElement.scrollWidth > window.innerWidth + 1 }));
  const scroll = sel => p.$eval(sel, e => ({
    sw: e.scrollWidth, cw: e.clientWidth, left: Math.round(e.scrollLeft),
    right: Math.round(e.getBoundingClientRect().right) })).catch(() => null);
  await p.setViewport({ width: 390, height: 844, isMobile: true, hasTouch: true,
                        deviceScaleFactor: 1 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([p.waitForNavigation({ waitUntil: 'networkidle0' }),
                     p.keyboard.press('Enter')]);
  const enter = async name => {
    await p.evaluate(n => {
      const a = [...document.querySelectorAll('[data-enter]')]
        .find(e => e.textContent.trim() === n);
      if (a) a.click();
    }, name);
    await wait(600);
  };
  const out = {};
  await enter('DCIM'); await enter('Camera');
  await enter('2024-11-16-anime-wallpapers'); await enter('夜拍长文件夹名称测试');
  out.deep = Object.assign(await doc(), { crumb: await box('#crumb'),
    up: await box('#crumbUp'),
    crumbScroll: await scroll('#crumb'),
    lastSegRight: await p.$$eval('#crumb .cseg', els => els.length
      ? Math.round(els[els.length - 1].getBoundingClientRect().right) : null),
    tableRight: await p.$eval('#content table.filelist',
      e => Math.round(e.getBoundingClientRect().right)).catch(() => null),
    sort: await box('#sort'), view: await box('#viewToggle') });
  await p.evaluate(() => { const c = document.querySelector('#crumb [data-crumb]');
    if (c) c.click(); });
  await wait(600);
  await p.evaluate(() => {
    const a = [...document.querySelectorAll('[data-open]')]
      .find(e => e.textContent.trim() === 'long.txt');
    if (a) a.click();
  });
  await wait(800);
  out.preview = Object.assign(await doc(), { pvActs: await box('#pvActs'),
    actionbar: await box('#actionbar'), pre: await box('#pvBody pre.txt') });
  await p.evaluate(() => document.getElementById('lbClose').click());
  await wait(400);
  await p.evaluate(() => {
    [...document.querySelectorAll('[data-pick]')].slice(0, 2).forEach(cb => cb.click());
  });
  await wait(300);
  out.dock = Object.assign(await doc(), { actionbar: await box('#actionbar'),
    sp: await box('#actionbar .sp:not(.pvacts)'),
    spScroll: await scroll('#actionbar .sp:not(.pvacts)'),
    btns: await p.$$eval('#actionbar .sp:not([hidden]) .b', els => els
      .filter(e => !e.hidden && getComputedStyle(e).display !== 'none')
      .map(e => ({ id: e.id, right: Math.round(e.getBoundingClientRect().right),
                   y: Math.round(e.getBoundingClientRect().top) }))) });
  await p.evaluate(() => { const sp = document.querySelector('#actionbar .sp:not(.pvacts)');
    sp.scrollLeft = sp.scrollWidth; });
  await wait(250);
  out.dockEnd = { lastRight: await p.$$eval('#actionbar .sp:not(.pvacts) .b', els => {
    const vis = els.filter(e => !e.hidden && getComputedStyle(e).display !== 'none');
    return vis.length ? Math.round(vis[vis.length - 1].getBoundingClientRect().right) : null;
  }) };
  /* 压力状态：全部按钮都显示（paste/download/share/rename 等并存）时横向滑动、不出屏*/
  await p.evaluate(() => {
    document.querySelectorAll('#actionbar .sp:not(.pvacts) .b')
      .forEach(b => { b.hidden = false; });
  });
  await wait(250);
  out.stress = Object.assign(await doc(), {
    sp: await box('#actionbar .sp:not(.pvacts)'),
    spScroll: await scroll('#actionbar .sp:not(.pvacts)'),
    wrap: await p.$eval('#actionbar .sp:not(.pvacts)', e => getComputedStyle(e).flexWrap),
    btns: await p.$$eval('#actionbar .sp:not(.pvacts) .b', els => els
      .filter(e => getComputedStyle(e).display !== 'none')
      .map(e => ({ right: Math.round(e.getBoundingClientRect().right),
                   y: Math.round(e.getBoundingClientRect().top) }))) });
  await p.evaluate(() => { const sp = document.querySelector('#actionbar .sp:not(.pvacts)');
    sp.scrollLeft = sp.scrollWidth; });
  await wait(250);
  out.stressEnd = {
    spScroll: await scroll('#actionbar .sp:not(.pvacts)'),
    lastRight: await p.$$eval('#actionbar .sp:not(.pvacts) .b', els => {
      const vis = els.filter(e => getComputedStyle(e).display !== 'none');
      return vis.length ? Math.round(vis[vis.length - 1].getBoundingClientRect().right) : null;
    }) };
  /* 文本按钮命中区 ≥32px —— ::before 上下各扩 9px，±8px 处仍命中按钮*/
  const hitOf = () => p.evaluate(() => {
    const btn = [...document.querySelectorAll('#actionbar .sp:not(.pvacts) .b')]
      .find(e => !e.hidden && getComputedStyle(e).display !== 'none');
    const r = btn.getBoundingClientRect();
    const bf = getComputedStyle(btn, '::before');
    const at = dy => { const el = document.elementFromPoint(r.left + r.width / 2,
      r.top + r.height / 2 + dy);
      return el && el.closest('.b') ? (el.closest('.b').id || 'b') : null; };
    return { content: bf.content, h: Math.round(r.height), id: btn.id, above: at(-8), below: at(8) };
  });
  await p.evaluate(() => { const sp = document.querySelector('#actionbar .sp:not(.pvacts)');
    sp.scrollLeft = 0; });
  await wait(150);
  out.hit390 = await hitOf();
  /* 375：七按钮允许横滑，但不得撑宽页面；滑到最右后 clear 必须可见*/
  await p.setViewport({ width: 375, height: 667, isMobile: true, hasTouch: true });
  await p.goto(URLV + '/', { waitUntil: 'networkidle0' });
  await wait(500);
  await p.evaluate(() => {
    [...document.querySelectorAll('[data-pick]')].slice(0, 2).forEach(cb => cb.click());
  });
  await wait(300);
  out.narrow = Object.assign(await doc(), {
    bar: await box('#actionbar'),
    sp: await box('#actionbar .sp:not(.pvacts)'),
    spScroll: await scroll('#actionbar .sp:not(.pvacts)'),
    n: await p.$$eval('#actionbar .sp:not(.pvacts) .b', els => els
      .filter(e => !e.hidden && getComputedStyle(e).display !== 'none').length),
    hit: await hitOf() });
  await p.evaluate(() => { const sp = document.querySelector('#actionbar .sp:not(.pvacts)');
    sp.scrollLeft = sp.scrollWidth; });
  await wait(250);
  out.narrowEnd = { spScroll: await scroll('#actionbar .sp:not(.pvacts)'),
    lastRight: await p.$$eval('#actionbar .sp:not(.pvacts) .b', els => {
      const vis = els.filter(e => getComputedStyle(e).display !== 'none');
      return vis.length ? Math.round(vis[vis.length - 1].getBoundingClientRect().right) : null;
    }) };
  const b2 = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage',
           '--blink-settings=primaryHoverType=2,availableHoverTypes=2'] });
  const p2 = await b2.newPage();
  await p2.setViewport({ width: 800, height: 900 });
  await p2.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p2.type('input[name=password]', PASSV);
  await Promise.all([p2.waitForNavigation({ waitUntil: 'networkidle0' }),
                     p2.keyboard.press('Enter')]);
  await p2.goto(URLV + '/', { waitUntil: 'networkidle0' });
  out.hoverCheck = await p2.evaluate(() => {
    const t = document.querySelector('#content table.filelist').getBoundingClientRect();
    const c = document.getElementById('content').getBoundingClientRect();
    return { hover: matchMedia('(hover:hover)').matches, gap: c.right - t.right };
  });
  await b2.close();
  await b.close();
  console.log(JSON.stringify(Object.assign({ errors: errs }, out)));
})();
"""
        js = js.replace("URLV", json.dumps(base)).replace("PASSV", json.dumps("test-password"))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        d = r["deep"]
        self.assertFalse(d["overflow"], "390px 深路径不得让页面横向溢出")
        self.assertLessEqual(d["crumb"]["right"], 390, "面包屑不得越过视口")
        self.assertLessEqual(d["sort"]["right"], 390, "sort 必须留在视口内")
        self.assertLessEqual(d["view"]["right"], 390, "视图切换必须留在视口内")
        pv = r["preview"]
        self.assertFalse(pv["overflow"], "长行 txt 不得撑宽页面")
        self.assertLessEqual(pv["pre"]["w"], 390, "预览文本宽度不得超出视口")
        self.assertLessEqual(pv["pvActs"]["right"], 390, "预览 dock 控件必须可见")
        self.assertLessEqual(pv["actionbar"]["right"], 390)
        dock = r["dock"]
        self.assertFalse(dock["overflow"], "八按钮 dock 不得撑宽页面")
        self.assertLessEqual(dock["actionbar"]["right"], 390)
        self.assertEqual(len({b["y"] for b in dock["btns"]}), 1,
                         "八按钮状态保持一行（不新增按钮就不换行）")
        # 恢复中点分隔后允许 dock 横滑，但滑到最右最后一个按钮必须可达
        self.assertGreaterEqual(dock["spScroll"]["sw"], dock["spScroll"]["cw"])
        self.assertLessEqual(r["dockEnd"]["lastRight"], 390)
        cs = d["crumbScroll"]
        self.assertGreater(cs["sw"], cs["cw"], "手机面包屑应可横滑")
        self.assertGreaterEqual(cs["left"], cs["sw"] - cs["cw"] - 2,
                                "面包屑渲染后应停在最右（当前目录可见）")
        self.assertLessEqual(d["lastSegRight"], cs["right"] + 1, "当前目录段必须可见")
        # 面包屑滚到最右时，返回 ↰ 固定在左缘（不被一起推出去）
        up = d["up"]
        self.assertIsNotNone(up)
        self.assertLessEqual(abs(up["x"] - d["crumb"]["x"]), 1,
                             "面包屑横滑时返回 ↰ 应固定在左缘")
        self.assertLessEqual(up["right"], d["crumb"]["right"] + 1, "返回 ↰ 不得越出面包屑")
        self.assertLessEqual(up["right"], 390, "返回 ↰ 必须可见")
        self.assertIsNotNone(d["tableRight"])
        # 触屏无常驻 overlay 滚动条，表格满宽让行高亮铺满；hover 设备仍留  gutter
        self.assertGreaterEqual(d["tableRight"], 389, "触屏列表应满宽")
        hc = r["hoverCheck"]
        self.assertTrue(hc["hover"], "hover 探针应报告 hover:hover")
        self.assertGreaterEqual(hc["gap"], 11, "hover 设备保留 12px gutter")
        stress = r["stress"]
        self.assertFalse(stress["overflow"], "按钮全开时也不得撑宽页面")
        self.assertEqual(stress["wrap"], "nowrap", "dock 横滑而不是换行")
        self.assertGreater(stress["spScroll"]["sw"], stress["spScroll"]["cw"],
                           "按钮全开时 dock 应可横滑")
        self.assertEqual(len({b["y"] for b in stress["btns"]}), 1, "横滑时按钮仍在一行")
        # 文本按钮命中区 ≥32px（::before 上下各 9px），375 不得撑宽、clear 可达
        h390 = r["hit390"]
        self.assertNotEqual(h390["content"], "none", "文本按钮应有 ::before 命中区")
        self.assertEqual(h390["above"], h390["id"], "命中区应向上扩到 ≥32px")
        self.assertEqual(h390["below"], h390["id"], "命中区应向下扩到 ≥32px")
        n = r["narrow"]
        self.assertFalse(n["overflow"], "375px 不得横向溢出")
        self.assertLessEqual(n["bar"]["right"], 375)
        self.assertEqual(n["n"], 8, "375 下仍应有八个选中操作")
        self.assertNotEqual(n["hit"]["content"], "none")
        self.assertEqual(n["hit"]["above"], n["hit"]["id"])
        self.assertEqual(n["hit"]["below"], n["hit"]["id"])
        ne = r["narrowEnd"]
        self.assertGreaterEqual(ne["spScroll"]["sw"], ne["spScroll"]["cw"],
                                "375 下八按钮应能放下（分隔符在手机隐藏）")
        self.assertLessEqual(ne["lastRight"], 375, "滑到最右后 clear 必须进视口")
        self.assertLessEqual(stress["sp"]["h"], 32, "横滑不增高 dock")
        end = r["stressEnd"]
        self.assertIsNotNone(end["lastRight"])
        self.assertLessEqual(end["lastRight"], 390, "滑到最右后最后一个按钮也不出屏")
        self.assertGreaterEqual(end["lastRight"], 360, "滑到最右应能看到最后一个按钮")
        self.assertIn("height:100dvh", ds._INDEX_TEMPLATE)   # Safari 动态视口
        self.assertIn("scrollbar-width:none", ds._INDEX_TEMPLATE)   # 隐藏横滑条


    def test_browser_filter_button_and_sidebar_toggle(self):
        """筛选按钮在 stat 右侧组；手机开 sheet，PC 收纳侧栏并持久化。"""
        os.makedirs(os.path.join(self.root1, "sub"), exist_ok=True)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        js = """const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const state = () => p.evaluate(() => {
    const btn = document.getElementById('filterBtn');
    const sb = document.getElementById('sidebar');
    const mn = document.querySelector('.mn').getBoundingClientRect();
    const rc = e => { const r = e.getBoundingClientRect();
      return { c: r.left + r.width / 2, l: r.left }; };
    const back = document.querySelector('#crumbUp svg');
    const folder = document.querySelector('#content tbody tr td.c-icon svg');
    const seg = document.querySelector('#crumb .cseg');
    const name = document.querySelector('#content tbody tr td.name a');
    return { inAppbar: !!document.querySelector('#appbar #filterBtn'),
             icon: btn.getAttribute('data-icon'),
             align: (back && folder) ? Math.abs(rc(back).c - rc(folder).c) : null,
             segText: seg ? rc(seg).l + 4 : null,
             nameL: name ? rc(name).l : null,
             visible: getComputedStyle(btn).display !== 'none',
             title: btn.title, pressed: btn.getAttribute('aria-pressed'),
             sdOff: document.documentElement.classList.contains('sd-off'),
             sdVisible: getComputedStyle(sb).display !== 'none',
             sheet: sb.classList.contains('sheet') && sb.classList.contains('open'),
             scrim: document.getElementById('scrim').classList.contains('show'),
             mnW: Math.round(mn.width) };
  });
  await p.setViewport({ width: 390, height: 844, isMobile: true, hasTouch: true });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([p.waitForNavigation({ waitUntil: 'networkidle0' }),
                     p.keyboard.press('Enter')]);
  const out = {};
  out.mobile0 = await state();
  await p.evaluate(() => document.getElementById('filterBtn').click());
  await wait(300);
  out.mobileOpen = await state();
  await p.evaluate(() => document.getElementById('filterClose').click());
  await wait(300);
  out.mobileClosed = await state();
  await p.setViewport({ width: 1440, height: 900 });
  await wait(450);
  out.pc0 = await state();
  await p.evaluate(() => document.getElementById('filterBtn').click());
  await wait(300);
  out.pcOff = await state();
  await p.reload({ waitUntil: 'networkidle0' });
  await wait(450);
  out.pcReload = await state();
  await p.evaluate(() => document.getElementById('filterBtn').click());
  await wait(300);
  out.pcOn = await state();
  await b.close();
  console.log(JSON.stringify(Object.assign({ errors: errs }, out)));
})();
"""
        js = js.replace("URLV", json.dumps(base)).replace("PASSV", json.dumps("test-password"))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        m0 = r["mobile0"]
        self.assertTrue(m0["inAppbar"], "侧栏按钮应在顶栏")
        self.assertTrue(m0["visible"])
        self.assertEqual(m0["icon"], "panel-bottom", "手机端应为底部分隔")
        self.assertFalse(m0["sdVisible"], "手机侧栏默认隐藏，靠 sheet")
        self.assertFalse(m0["sheet"])
        mo = r["mobileOpen"]
        self.assertTrue(mo["sheet"], "手机点击应打开筛选 sheet")
        self.assertTrue(mo["scrim"])
        self.assertEqual(mo["pressed"], "true")
        mc = r["mobileClosed"]
        self.assertFalse(mc["sheet"])
        self.assertFalse(mc["scrim"])
        self.assertEqual(mc["pressed"], "false")
        pc0 = r["pc0"]
        self.assertTrue(pc0["inAppbar"], "PC 侧栏按钮也在顶栏")
        self.assertTrue(pc0["visible"], "PC 也显示筛选/侧栏按钮")
        self.assertEqual(pc0["icon"], "panel", "PC 端应保持左分隔")
        self.assertLessEqual(pc0["align"], 1, "返回 ↰ 应与列表文件夹图标同列心")
        self.assertLessEqual(abs(pc0["segText"] - pc0["nameL"]), 4,
                             "面包屑文字应与文件名左对齐（±4px）")
        self.assertFalse(pc0["sdOff"])
        self.assertTrue(pc0["sdVisible"])
        self.assertEqual(pc0["pressed"], "true")
        self.assertEqual(pc0["title"], "隐藏侧栏")
        off = r["pcOff"]
        self.assertTrue(off["sdOff"], "PC 点击应收纳侧栏")
        self.assertFalse(off["sdVisible"])
        self.assertEqual(off["icon"], "panel", "收/展状态不再翻转图标")
        self.assertEqual(off["pressed"], "false")
        self.assertEqual(off["title"], "显示侧栏")
        self.assertGreater(off["mnW"], pc0["mnW"] + 150, "收纳后内容区应加宽")
        rl = r["pcReload"]
        self.assertTrue(rl["sdOff"], "收纳状态应跨刷新保留")
        self.assertFalse(rl["sdVisible"])
        on = r["pcOn"]
        self.assertFalse(on["sdOff"])
        self.assertTrue(on["sdVisible"])
        self.assertEqual(on["icon"], "panel", "展开态仍为左分隔")
        self.assertEqual(on["mnW"], pc0["mnW"])


    def test_browser_view_toggle(self):
        """视图切换是单按钮——图标=当前视图、点击翻转、无边框/底色、刷新记忆。"""
        open(os.path.join(self.root1, "a.txt"), "w").close()
        open(os.path.join(self.root1, "b.md"), "w").close()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        js = """const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const probe = () => p.evaluate(() => {
    const g = document.getElementById('viewToggle');
    const cs = getComputedStyle(g);
    return { exists: !!g,
      legacy: !!(document.getElementById('vList') || document.getElementById('vGrid')),
      count: document.querySelectorAll('.stat .r .vbtn').length,
      view: g.getAttribute('data-view'), icon: g.getAttribute('data-icon'),
      title: g.title, aria: g.getAttribute('aria-label'),
      border: cs.borderTopWidth + ' ' + cs.borderLeftWidth,
      bg: cs.backgroundColor, display: cs.display,
      cards: document.querySelectorAll('#content .card').length,
      rows: document.querySelectorAll('#content tbody tr').length,
      overflow: document.documentElement.scrollWidth > window.innerWidth + 1 };
  });
  await p.setViewport({ width: 1440, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([p.waitForNavigation({ waitUntil: 'networkidle0' }),
                     p.keyboard.press('Enter')]);
  const out = {};
  out.list = await probe();
  await p.click('#viewToggle');
  await wait(250);
  out.grid = await probe();
  await p.click('#viewToggle');
  await wait(250);
  out.backToList = await probe();
  await p.click('#viewToggle');            // 网格态 + 刷新记忆
  await wait(250);
  await p.reload({ waitUntil: 'networkidle0' });
  await wait(200);
  out.reloaded = await probe();
  await p.setViewport({ width: 390, height: 844 });
  await wait(300);
  out.mobile = await probe();
  await p.evaluate(() => document.getElementById('viewToggle').click());
  await wait(250);
  out.mobileToggled = await probe();
  await b.close();
  console.log(JSON.stringify(Object.assign({ errors: errs }, out)));
})();
"""
        js = js.replace("URLV", json.dumps(base)).replace("PASSV", json.dumps("test-password"))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        lst = r["list"]
        self.assertTrue(lst["exists"])
        self.assertFalse(lst["legacy"], "旧的两个视图按钮应已移除")
        self.assertEqual(lst["count"], 1, "视图切换只保留一个按钮")
        self.assertEqual((lst["view"], lst["icon"]), ("list", "list"))
        self.assertIn("切换为网格", lst["title"])
        self.assertIn("当前列表", lst["aria"])
        self.assertEqual(lst["border"], "0px 0px", "视图按钮不应有边框")
        self.assertEqual(lst["bg"], "rgba(0, 0, 0, 0)", "视图按钮不应有底色")
        self.assertGreater(lst["rows"], 0)
        g = r["grid"]
        self.assertEqual((g["view"], g["icon"]), ("grid", "grid"), "点一下变网格并换图标")
        self.assertIn("切换为列表", g["title"])
        self.assertIn("当前网格", g["aria"])
        self.assertGreater(g["cards"], 0)
        back = r["backToList"]
        self.assertEqual((back["view"], back["icon"]), ("list", "list"), "再点一下回到列表")
        rel = r["reloaded"]
        self.assertEqual(rel["view"], "grid", "刷新后保持上次视图")
        self.assertEqual(rel["icon"], "grid")
        m = r["mobile"]
        self.assertTrue(m["display"] != "none")
        self.assertFalse(m["overflow"], "390px 顶栏不得横向溢出")
        mt = r["mobileToggled"]
        self.assertEqual((mt["view"], mt["icon"]), ("list", "list"), "手机端同样可切换")


    def test_browser_sort_arrow_aligned_with_row_action(self):
        """排序方向箭头与每行最右端 → 的中心/命中盒对齐（桌面）；手机不位移。"""
        os.makedirs(os.path.join(self.root1, "sub"))
        open(os.path.join(self.root1, "a.txt"), "w").close()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        js = """const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const probe = () => p.evaluate(() => {
    const box = s => { const e = document.querySelector(s); if (!e) return null;
      const r = e.getBoundingClientRect();
      return { l: Math.round(r.left), r: Math.round(r.right),
               c: Math.round(r.left + r.width / 2),
               display: getComputedStyle(e).display }; };
    return { sd: box('#sortDir'), view: box('#viewToggle'),
             act: box('#content tbody tr.drow td.acts a'),
             overflow: document.documentElement.scrollWidth > window.innerWidth + 1 };
  });
  await p.setViewport({ width: 1440, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([p.waitForNavigation({ waitUntil: 'networkidle0' }),
                     p.keyboard.press('Enter')]);
  const out = {};
  out.wide = await probe();
  await p.setViewport({ width: 1081, height: 900 });
  await wait(300);
  out.mid = await probe();
  await p.setViewport({ width: 390, height: 844 });
  await wait(300);
  out.mobile = await probe();
  await b.close();
  console.log(JSON.stringify(Object.assign({ errors: errs }, out)));
})();
"""
        js = js.replace("URLV", json.dumps(base)).replace("PASSV", json.dumps("test-password"))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        for key in ("wide", "mid"):
            g = r[key]
            self.assertTrue(g["sd"] and g["act"], key)
            self.assertLessEqual(abs(g["sd"]["c"] - g["act"]["c"]), 1,
                                 "%s：排序箭头应与行尾 → 同列心（%s vs %s）"
                                 % (key, g["sd"], g["act"]))
            self.assertEqual((g["sd"]["l"], g["sd"]["r"]), (g["act"]["l"], g["act"]["r"]),
                             "%s：命中盒应重合" % key)
        m = r["mobile"]
        self.assertFalse(m["overflow"], "390px 不得横向溢出")
        self.assertNotEqual(m["sd"]["display"], "none")


    def test_browser_pager_text_footer(self):
        """分页条 `N items · < 1/2 >` + `100/page` 循环按钮；点 1/2 命令栏输入页码。"""
        for i in range(250):
            open(os.path.join(self.root1, "f%03d.txt" % i), "w").close()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        js = """const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const probe = () => p.evaluate(() => {
    const q = s => document.querySelector(s);
    const cs = s => getComputedStyle(q(s));
    const nav = [...document.querySelectorAll('#pager .nav button')].map(x => x.textContent);
    return { footBorder: cs('#pager').borderTopWidth,
      info: q('#pager .info') ? q('#pager .info').textContent : null,
      pages: q('#pager .pages') ? q('#pager .pages').textContent : null,
      nav: nav,
      size: q('#pager .sz') ? q('#pager .sz').textContent : null,
      pagesBorder: q('#pager .pages') ? cs('#pager .pages').borderBottomStyle : null,
      sizeBorder: q('#pager .sz') ? cs('#pager .sz').borderBottomStyle : null,
      pgsizeDisplay: q('#pager .pgsize') ? cs('#pager .pgsize').display : null,
      cmdHidden: document.getElementById('cmdMode').hidden,
      cmdMode: document.getElementById('cmdMode').textContent,
      qVal: document.getElementById('q').value,
      qPh: document.getElementById('q').placeholder,
      qMode: document.getElementById('q').inputMode,
      hint: document.getElementById('cmdHint').textContent.trim(),
      overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
      footH: Math.round(q('#pager').getBoundingClientRect().height),
      dockH: Math.round(q('#actionbar').getBoundingClientRect().height),
      pagerBelow: +(q('#pager').getBoundingClientRect().bottom -
        (function(){const n=q('#pager .info'), r=n.getBoundingClientRect();
          return r.top + r.height / 2;})()).toFixed(1),
      dockAbove: +(((function(){const n=q('#newFolderBtn'), r=n.getBoundingClientRect();
          return r.top + r.height / 2;})()) - q('#actionbar').getBoundingClientRect().top).toFixed(1) };
  });
  await p.setViewport({ width: 1440, height: 900 });
  await p.goto(URLV + '/login', { waitUntil: 'networkidle0' });
  await p.type('input[name=password]', PASSV);
  await Promise.all([p.waitForNavigation({ waitUntil: 'networkidle0' }),
                     p.keyboard.press('Enter')]);
  await wait(300);
  const out = {};
  out.wide = await probe();
  await p.click('#pager .sz'); await wait(300);
  out.size300 = await probe();
  await p.click('#pager .sz'); await wait(300);
  out.size500 = await probe();
  await p.click('#pager .sz'); await wait(300);
  out.size1000 = await probe();
  await p.evaluate(() => { localStorage.setItem('ds-preview-size', '100'); });
  await p.reload({ waitUntil: 'networkidle0' }); await wait(400);
  out.reset = await probe();
  await p.click('#pager .pages'); await wait(250);
  out.cmd = await probe();
  await p.type('#q', 'a2'); await wait(150);
  out.typed = await p.evaluate(() => document.getElementById('q').value);
  await p.keyboard.press('Enter'); await wait(400);
  out.jumped = await probe();
  await p.click('#pager .pages'); await wait(200);
  await p.type('#q', '99'); await p.keyboard.press('Enter'); await wait(400);
  out.clamped = await probe();
  await p.setViewport({ width: 390, height: 844 });
  await wait(300);
  out.mobile = await probe();
  await b.close();
  console.log(JSON.stringify(Object.assign({ errors: errs }, out)));
})();
"""
        js = js.replace("URLV", json.dumps(base)).replace("PASSV", json.dumps("test-password"))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        w = r["wide"]
        self.assertEqual(w["footBorder"], "0px", "分页条不再有上边框")
        self.assertEqual(w["info"], "250 items")
        self.assertEqual(w["pages"], "1/3")
        self.assertEqual(w["nav"], ["<", "1/3", ">"])
        self.assertEqual(w["size"], "100/page")
        self.assertEqual(w["pagesBorder"], "dotted", "1/2 是可点按钮（虚线底）")
        self.assertEqual(w["sizeBorder"], "dotted", "100/page 是文本按钮（虚线底）")
        # 分页条与操作条同高、文字中心相对分界线对齐
        self.assertLessEqual(abs(w["footH"] - w["dockH"]), 1,
                             "两层底栏高度不一致: %s vs %s" % (w["footH"], w["dockH"]))
        self.assertLessEqual(abs(w["pagerBelow"] - w["dockAbove"]), 1,
                             "分页文字与操作条未对齐: %s vs %s" % (w["pagerBelow"], w["dockAbove"]))
        # 每页条数循环 100 → 300 → 500 → 1000
        self.assertEqual(r["size300"]["size"], "300/page")
        self.assertEqual(r["size300"]["nav"], [])
        self.assertEqual(r["size500"]["size"], "500/page")
        self.assertEqual(r["size1000"]["size"], "1000/page")
        self.assertEqual(r["reset"]["size"], "100/page")
        self.assertEqual(r["reset"]["pages"], "1/3")
        # 点 1/2 → 命令栏 page 模式（预填当前页、只收数字、Enter 跳页）
        c = r["cmd"]
        self.assertEqual(c["cmdMode"], "page:")
        self.assertFalse(c["cmdHidden"])
        self.assertEqual(c["qVal"], "1")
        self.assertEqual(c["qPh"], "1–3")
        self.assertEqual(c["qMode"], "numeric")
        self.assertEqual(c["hint"], "↵ go")
        self.assertEqual(r["typed"], "2", "page 模式只允许 0-9")
        j = r["jumped"]
        self.assertEqual(j["pages"], "2/3")
        self.assertTrue(j["cmdHidden"], "跳页后命令栏应恢复")
        self.assertEqual(j["qVal"], "")
        self.assertEqual(j["hint"], "↵ filter")
        # 越界钳制：输入 99 → 最后一页
        self.assertEqual(r["clamped"]["pages"], "3/3")
        # 手机：pgsize 不再隐藏，分页行不溢出
        m = r["mobile"]
        self.assertNotEqual(m["pgsizeDisplay"], "none", "手机也显示 100/page")
        self.assertEqual(m["nav"], ["<", "3/3", ">"])
        self.assertFalse(m["overflow"], "390px 不得横向溢出")
