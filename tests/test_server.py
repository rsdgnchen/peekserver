"""peek 服务测试（自 ds 的 tests/test_preview.py 迁移）。

原文件同时覆盖 ds 侧薄壳（TestPreviewRegistryHooks 测 ds._tool_* 与 lookup）；
那部分留在 ds（现为"外部工具未安装时明确报错"），本文件只测服务自身。
`import peekserver as ds` 是为降低迁移风险——测试体里 100+ 处 `ds.` 原样可用。
"""

import contextlib
import errno
import glob
import hashlib
import http.client
import http.cookiejar
import http.server
import io
import json
import os
import re
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

import peekserver as ds
from tests.helpers import (
    ServiceRunTestCase,
    _chrome_exe,
    _NoRedirect,
    _png_bytes,
    _real_png_bytes,
    _run_probe_js,
    _wav_bytes,
)


class TestPackageModeInstall(unittest.TestCase):
    """：**包模式**（`pip install -e .` / `python -m peekserver`）的回归。

    为什么单列一类：其余 131 例跑的都是仓库根的**单文件产物 `peekserver.py`**（自述见
    `TestMarksCliOutput` 文档串），包模式此前**零覆盖**，于是"cli.py 一个服务符号都没
    导入"与"`_script_path()` 把 server.py 当入口 re-exec"两个断裂一直没被发现（都是
    实测复现，不是推断）。这里用**子进程**（`PYTHONPATH=<repo>/src` + `-S`，cwd=临时
    目录）强制导入 `src/peekserver` 包：cwd 里没有 `peekserver.py`，`-S` 又跳过 site-packages/.pth，
    故即便开发机装了 editable peek 也不会被测到别处。
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self._src = os.path.join(self._root, "src")
        self._cfg = os.path.join(self._tmp.name, "cfg")
        os.makedirs(self._cfg, exist_ok=True)
        self._env = dict(os.environ, PYTHONPATH=self._src,
                         PEEK_CONFIG_DIR=self._cfg,
                         PEEK_HOST="127.0.0.1")

    def _pkg(self, code):
        """在包模式下跑一段代码（cwd=临时目录，`-S` 屏蔽 site-packages）。"""
        return subprocess.run([sys.executable, "-S", "-c", code],
                              capture_output=True, text=True, timeout=30,
                              env=self._env, cwd=self._tmp.name)

    def test_package_imports_resolve_cli_and_server_symbols(self):
        """cli 调用的服务符号与 `_PEEK_VERSION` 在包模式下必须可解析。
        修复前实测：`cli.main(['status'])` → `NameError: _read_state`，
        `server.preview_version_mismatch()` → `NameError: _PEEK_VERSION`。"""
        proc = self._pkg(
            "import peekserver, peekserver.cli\n"
            "from peekserver import server\n"
            "print('FILE', peekserver.__file__)\n"
            "print('VER', server._PEEK_VERSION, peekserver.cli._PEEK_VERSION)\n"
            "print('MISMATCH', server.preview_version_mismatch())\n"
            "raise SystemExit(peekserver.cli.main(['status', '--json']))")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("FILE %s" % os.path.join(self._src, "peekserver", "__init__.py"),
                      proc.stdout)                                   # 确实测到 src/peekserver 包
        self.assertIn('"success": true', proc.stdout)
        self.assertNotIn("NameError", proc.stderr)

    def test_package_script_path_is_none_so_daemon_uses_module(self):
        """`_script_path()` 在包模式必须返回 None —— 否则 daemon 被当脚本 re-exec：
        修复前它返回 `src/peekserver/server.py`，`python server.py daemon …` **静默退出 0、
        服务根本没起**（server.py 无 `__main__` 块）。返回 None 才会走 `-m peek`。"""
        proc = self._pkg("from peekserver import server\nprint(server._script_path())")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "None")

    def test_package_module_mode_serves_end_to_end(self):
        """`python -m peekserver <path> --ttl 0 --json` 端到端：真起 daemon、链接可访问、
        `close` 能收回——正是修复前那条**不可达**的 `[python, -m, peek]` 分支。"""
        png = os.path.join(self._tmp.name, "a.png")
        with open(png, "wb") as f:
            f.write(_png_bytes())
        proc = subprocess.run([sys.executable, "-S", "-m", "peekserver", png,
                               "--ttl", "0", "--json"],
                              capture_output=True, text=True, timeout=60,
                              env=self._env, cwd=self._tmp.name)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        res = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertTrue(res["success"], res)
        with urllib.request.urlopen(res["url"], timeout=5) as r:
            self.assertIn("<title>PeekServer</title>", r.read().decode("utf-8"))
        if os.path.isdir("/proc"):                 # daemon 必须由 `-m peek` 承载
            with open(os.path.join(self._cfg, ".preview.json")) as f:
                pid = json.load(f)["pid"]
            with open("/proc/%d/cmdline" % pid, "rb") as f:
                cmdline = f.read().decode("utf-8", "replace")
            self.assertIn("-m", cmdline)
            self.assertIn("peekserver", cmdline)
        closed = subprocess.run([sys.executable, "-S", "-m", "peekserver", "close", "--json"],
                                capture_output=True, text=True, timeout=30,
                                env=self._env, cwd=self._tmp.name)
        self.assertEqual(closed.returncode, 0, closed.stderr)
        self.assertIn('"closed": true', closed.stdout)

    def test_version_single_source_matches_pyproject_init_and_readme(self):
        """版本号**单一来源**：定义处是 `config.py`，pyproject.toml /
        `__init__.py` / README 必须与之一致（§0 第 7 条"四处同步"的可执行形式）。"""
        ver = ds._PEEK_VERSION

        def read(*parts):
            with open(os.path.join(self._root, *parts), encoding="utf-8") as f:
                return f.read()

        self.assertIn('_PEEK_VERSION = "%s"' % ver, read("src", "peekserver", "config.py"))
        self.assertIn('version = "%s"' % ver, read("pyproject.toml"))
        self.assertIn('__version__ = "%s"' % ver, read("src", "peekserver", "__init__.py"))
        self.assertIn("**%s**" % ver, read("README.md"))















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


_JS_USB_WATCH_PREVIEW = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await p.setViewport({ width: 1280, height: 900 });
  await p.goto(URLV, { waitUntil: 'networkidle0' });
  await p.waitForFunction(() => document.querySelector('#content') &&
    document.querySelector('#content').textContent.includes('a.txt'),
    { timeout: 5000 });
  await p.click('#content a[data-open]');
  await p.waitForFunction(() => !document.getElementById('pvPane').hidden,
    { timeout: 5000 });
  const before = await p.evaluate(() => ({
    pv: !document.getElementById('pvPane').hidden,
    scroll: document.getElementById('pvBody').scrollTop
  }));
  await new Promise(r => setTimeout(r, 10000));
  const after = await p.evaluate(() => ({
    pv: !document.getElementById('pvPane').hidden,
    scroll: document.getElementById('pvBody').scrollTop,
    hasB: document.querySelector('#content').textContent.includes('b.txt'),
    idx: document.getElementById('lbIdx').textContent
  }));
  console.log(JSON.stringify({ before, after, errors: errs }));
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























class TestServiceConfig(unittest.TestCase):
    """config path/init/show/validate 与“仅靠配置文件启动”。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.join(self._tmp.name, "files")
        os.makedirs(self.root)
        self.config_home = os.path.join(self._tmp.name, "config")
        self.data_home = os.path.join(self._tmp.name, "share")
        self._env = mock.patch.dict(os.environ, {
            "XDG_CONFIG_HOME": self.config_home,
            "XDG_DATA_HOME": self.data_home,
            "PEEKSERVER_CONFIG": "",
            "PEEKSERVER_DATA_DIR": "",
            "PEEKSERVER_HOST": "",
            "PEEKSERVER_PORT": "",
        })
        self._env.start()
        self.addCleanup(self._env.stop)

    def _cli(self, *args, env=None):
        return subprocess.run([sys.executable, "peekserver.py"] + list(args),
                              capture_output=True, text=True,
                              env=env, cwd=os.getcwd())

    def _path(self):
        return os.path.join(self.config_home, "peekserver", "config.json")

    def _write(self, data):
        path = self._path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)

    def test_config_path_default_and_override(self):
        r = self._cli("config", "path")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), os.path.realpath(self._path()))
        other = os.path.join(self._tmp.name, "other.json")
        r = self._cli("config", "path", "--config", other)
        self.assertEqual(r.stdout.strip(), os.path.realpath(other))

    @unittest.skipUnless(os.name == "posix", "0600/0700 权限断言需 POSIX")
    def test_config_init_writes_template_and_refuses_overwrite(self):
        r = self._cli("config", "init", "--allow", self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        path = self._path()
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(path)).st_mode), 0o700)
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["server"], {"name": "", "host": "127.0.0.1",
                                          "port": 8080, "trusted_proxies": []})
        self.assertEqual(data["auth"]["lockout_steps"], [900, 3600, 86400])
        self.assertEqual(data["roots"], [{"path": os.path.realpath(self.root),
                                          "name": "files", "read_only": False}])
        self.assertEqual(data["auth"]["cookie_secure"], "auto")
        self.assertEqual(data["upload"]["max_bytes"], 10 * 1024 ** 3)
        self.assertEqual(data["trash"]["retention_days"], 0)
        r = self._cli("config", "init", "--allow", self.root)
        self.assertEqual(r.returncode, 1)
        self.assertIn("已存在", r.stderr)
        r = self._cli("config", "init", "--allow", self.root, "--force")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_config_init_without_roots_prints_hint(self):
        r = self._cli("config", "init")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("roots 为空", r.stdout)
        with open(self._path(), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["roots"], [])

    def test_config_validate_warns_unknown_and_fails_invalid(self):
        self._cli("config", "init", "--allow", self.root)
        r = self._cli("config", "validate")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("[OK]", r.stdout)
        with open(self._path(), encoding="utf-8") as fh:
            data = json.load(fh)
        data["trash"]["retention_day"] = 7
        self._write(data)
        r = self._cli("config", "validate")
        self.assertEqual(r.returncode, 0)
        self.assertIn("未知键", r.stderr)
        self.assertIn("trash.retention_day", r.stderr)
        data["upload"]["max_bytes"] = 0
        self._write(data)
        r = self._cli("config", "validate")
        self.assertEqual(r.returncode, 1)
        self.assertIn("max_bytes", r.stderr)
        missing = os.path.join(self._tmp.name, "missing.json")
        r = self._cli("config", "validate", "--config", missing)
        self.assertEqual(r.returncode, 1)
        self.assertIn("不存在", r.stderr)
        data["upload"]["max_bytes"] = 10 * 1024 ** 3
        data["server"]["name"] = "x" * 41
        self._write(data)
        r = self._cli("config", "validate")
        self.assertEqual(r.returncode, 1)
        self.assertIn("server.name", r.stderr)
        data["server"]["name"] = "ok"
        data["server"]["trusted_proxies"] = ["nope"]
        self._write(data)
        r = self._cli("config", "validate")
        self.assertEqual(r.returncode, 1)
        self.assertIn("trusted_proxies", r.stderr)

    def test_config_show_reports_sources_and_settings_override(self):
        self._write({
            "server": {"name": "home", "host": "127.0.0.1", "port": 9090},
            "roots": [{"path": self.root, "name": "files"}],
            "auth": {"username": "admin", "session_hours": 6},
            "upload": {"max_bytes": 1234},
            "trash": {"retention_days": 7},
        })
        settings_dir = os.path.join(self.data_home, "peekserver")
        os.makedirs(settings_dir)
        with open(os.path.join(settings_dir, "settings.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"trash_retention_days": 30}, fh)
        r = self._cli("config", "show", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        payload = json.loads(r.stdout)
        self.assertEqual(payload["server"], {"name": "home", "host": "127.0.0.1",
                                             "port": 9090, "trusted_proxies": []})
        self.assertEqual(payload["sources"]["server.name"], "config")
        self.assertEqual(payload["sources"]["server.port"], "config")
        self.assertEqual(payload["trash"], {"retention_days": 30})
        self.assertEqual(payload["sources"]["trash"], "ui")   # 原 settings
        self.assertEqual(payload["roots"][0]["path"], os.path.realpath(self.root))
        env = dict(os.environ, PEEKSERVER_PORT="9999")
        r = self._cli("config", "show", "--json", env=env)
        payload = json.loads(r.stdout)
        self.assertEqual(payload["server"]["port"], 9999)
        self.assertEqual(payload["sources"]["server.port"], "env")
        os.unlink(self._path())
        r = self._cli("config", "show", "--json")
        payload = json.loads(r.stdout)
        self.assertEqual(payload["sources"]["server.host"], "default")
        self.assertEqual(payload["sources"]["roots"], "none")
        self.assertTrue(any("不存在" in w for w in payload["warnings"]))


class TestAuthHardening(unittest.TestCase):
    """密码策略、可信代理/真实 IP、锁定与 CLI 解锁。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data = os.path.join(self._tmp.name, "data")

    @staticmethod
    def _handler(peer, headers):
        class _H:
            client_address = (peer, 1234)

            def __init__(self, values):
                self.headers = values
        return _H(headers)

    def test_password_policy(self):
        with self.assertRaises(ValueError):
            ds.auth_set_password(self.data, "admin", "short")
        with self.assertRaises(ValueError):
            ds.auth_set_password(self.data, "admin", "admin1234567")
        with self.assertRaises(ValueError):
            ds.auth_set_password(self.data, "admin", "admin")
        ds.auth_set_password(self.data, "admin", "test-password")

    def test_password_change_revokes_sessions(self):
        info = ds.auth_set_password(self.data, "admin", "test-password")
        self.assertTrue(info["created"])
        conn = ds._auth_connect(self.data)
        try:
            uid = conn.execute("SELECT id FROM users WHERE username=?",
                               ("admin",)).fetchone()["id"]
        finally:
            conn.close()
        token, _csrf, _expires = ds._auth_create_session(self.data, uid, 12)
        self.assertIsNotNone(ds._auth_get_session(self.data, token))
        info = ds.auth_set_password(self.data, "admin", "new-test-password")
        self.assertFalse(info["created"])
        self.assertEqual(info["revoked"], 1)
        self.assertIsNone(ds._auth_get_session(self.data, token))

    def test_trusted_proxy_client_ip_and_cookie(self):
        auth = {"trusted_proxies": ["127.0.0.1/32"], "cookie_secure": "auto"}
        trusted = self._handler("127.0.0.1", {
            "X-Forwarded-For": "203.0.113.9, 127.0.0.1",
            "X-Forwarded-Proto": "https",
        })
        self.assertEqual(ds._client_ip(trusted, auth), "203.0.113.9")
        self.assertTrue(ds._auth_cookie_secure(trusted, auth))
        # 非可信 peer 的转发头无效
        direct = self._handler("198.51.100.7", {
            "X-Forwarded-For": "203.0.113.9",
            "X-Forwarded-Proto": "https",
        })
        ds._UNTRUSTED_FORWARD_WARNED = False
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(ds._client_ip(direct, auth), "198.51.100.7")
        self.assertFalse(ds._auth_cookie_secure(direct, auth))
        ds._UNTRUSTED_FORWARD_WARNED = False
        with self.assertRaises(ValueError):
            ds._config_auth({"server": {"trusted_proxies": ["nope"]}})

    def test_untrusted_forwarded_header_warns_once(self):
        auth = {"trusted_proxies": ["127.0.0.1/32"], "cookie_secure": "auto"}
        trusted = self._handler("127.0.0.1", {"X-Forwarded-Proto": "https"})
        direct = self._handler("198.51.100.7", {
            "X-Forwarded-For": "203.0.113.9",
            "X-Forwarded-Proto": "https",
        })
        ds._UNTRUSTED_FORWARD_WARNED = False
        try:
            with contextlib.redirect_stderr(io.StringIO()) as trusted_err:
                ds._client_ip(trusted, auth)
            self.assertEqual(trusted_err.getvalue(), "")
            with contextlib.redirect_stderr(io.StringIO()) as err:
                ds._client_ip(direct, auth)
                first = err.getvalue()
                ds._client_ip(direct, auth)
                second = err.getvalue()
            self.assertIn("trusted_proxies", first)
            self.assertIn("198.51.100.7", first)
            self.assertEqual(first, second)
        finally:
            ds._UNTRUSTED_FORWARD_WARNED = False

    def test_user_unlock_cli(self):
        config = os.path.join(self._tmp.name, "config.json")
        with open(config, "w", encoding="utf-8") as fh:
            json.dump({"auth": {"username": "ops"}}, fh)
        ds.auth_set_password(self.data, "ops", "test-password")
        for _ in range(5):
            ds._auth_record_failure(self.data, "ops", 5, [900, 3600, 86400])
        self.assertGreater(ds._auth_lock_status(self.data, "ops"), 0)
        r = subprocess.run([sys.executable, "peekserver.py", "user", "unlock",
                            "--config", config, "--data-dir", self.data, "--json"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)["success"])
        self.assertEqual(ds._auth_lock_status(self.data, "ops"), 0)

    def test_auth_ip_key_normalizes_v6_prefix(self):
        # IPv6 同 /64 归并，不同 /64 分开；IPv4-mapped 归一为 IPv4。
        self.assertEqual(ds._auth_ip_key("2001:db8::1"), ds._auth_ip_key("2001:db8::ffff"))
        self.assertNotEqual(ds._auth_ip_key("2001:db8::1"), ds._auth_ip_key("2001:db9::1"))
        self.assertEqual(ds._auth_ip_key("::ffff:127.0.0.1"), ds._auth_ip_key("127.0.0.1"))
        self.assertNotEqual(ds._auth_ip_key("203.0.113.1"), ds._auth_ip_key("203.0.113.2"))

    def test_auth_attempt_lock_reuses_per_source_lock(self):
        """登录尝试锁按来源 ip_key 复用；不同来源互不阻塞。

        缺陷态：没有 per-IP 尝试锁，登录 handler 的“判锁 → 验密 → 记账”不是原子的
        （并发计数放大到并发数，见同 IP 并发用例）。
        """
        key_a = ds._auth_ip_key("203.0.113.5")
        key_b = ds._auth_ip_key("203.0.113.6")
        first = ds._auth_attempt_lock(key_a)
        second = ds._auth_attempt_lock(key_a)
        other = ds._auth_attempt_lock(key_b)
        self.assertIs(first, second, "同 key 必须复用同一把锁")
        self.assertIsNot(first, other, "不同来源不得共用锁")
        self.assertFalse(first.locked())
        # 锁对象真的可用（拿住后同 key 的第二次获取会等待）
        self.assertTrue(first.acquire(timeout=0))
        try:
            self.assertFalse(second.acquire(timeout=0))
        finally:
            first.release()

    def test_user_unlock_clears_ip_lock(self):
        # user unlock 要同时清掉来源 IP 的失败/锁定记录。
        ds.auth_set_password(self.data, "admin", "test-password")
        key = ds._auth_ip_key("203.0.113.7")
        for _ in range(5):
            _left, first = ds._auth_record_ip_failure(self.data, "admin", key, 5, 900)
            if first:
                ds._auth_record_failure(self.data, "admin", 5, [900, 3600, 86400])
        self.assertGreater(ds._auth_ip_lock_left(self.data, "admin", key), 0)
        self.assertEqual(ds._auth_lock_status(self.data, "admin"), 0)
        ds.auth_unlock(self.data, "admin")
        self.assertEqual(ds._auth_ip_lock_left(self.data, "admin", key), 0)

    def test_audit_log_rotates_at_size_cap(self):
        # 超过上限后轮转出 .1，新文件继续写。
        ds._auth_init(self.data)
        path = ds._peekserver_audit_path(self.data)
        old = ds._AUTH_AUDIT_MAX_BYTES
        ds._AUTH_AUDIT_MAX_BYTES = 512
        try:
            for i in range(20):
                ds._auth_audit(self.data, "probe", i=i)
        finally:
            ds._AUTH_AUDIT_MAX_BYTES = old
        self.assertTrue(os.path.isfile(path + ".1"))
        self.assertTrue(os.path.isfile(path))
        self.assertGreater(os.path.getsize(path + ".1"), 0)

    def test_auth_stderr_throttle(self):
        # 同一 key 60 秒内只放行一次，不同 key 互不影响。
        key = ("login_csrf", "203.0.113.77")
        self.assertTrue(ds._auth_stderr_allowed(key))
        self.assertFalse(ds._auth_stderr_allowed(key))
        self.assertTrue(ds._auth_stderr_allowed(("login_origin", "203.0.113.77")))


class TestTrashCli(unittest.TestCase):
    """trash CLI 的 list / restore / empty、--root 与 --yes。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root1 = os.path.join(self._tmp.name, "root1")
        self.root2 = os.path.join(self._tmp.name, "root2")
        os.makedirs(self.root1)
        os.makedirs(self.root2)
        self.data = os.path.join(self._tmp.name, "data")
        os.makedirs(self.data)
        self.config = os.path.join(self._tmp.name, "config.json")
        with open(self.config, "w", encoding="utf-8") as fh:
            json.dump({"roots": [{"path": self.root1, "name": "r1"},
                                 {"path": self.root2, "name": "r2",
                                  "read_only": True}]}, fh)
        self.env = dict(os.environ, PEEKSERVER_CONFIG=self.config,
                        PEEKSERVER_DATA_DIR=self.data)

    def _batch(self, root, name, rel, content="x"):
        batch = os.path.join(root, ".trash", name)
        target = os.path.join(batch, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(content)
        with open(os.path.join(batch, ".manifest.json"), "w", encoding="utf-8") as fh:
            json.dump({"items": [{"rel": rel, "name": os.path.basename(rel),
                                  "dir": False}]}, fh)
        return batch

    def _cli(self, *args, env=None):
        return subprocess.run([sys.executable, "peekserver.py", "trash"] + list(args),
                              capture_output=True, text=True,
                              env=env or self.env, cwd=os.getcwd())

    def _json(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout.strip().splitlines()[-1])

    def test_list_restore_and_empty(self):
        batch = self._batch(self.root1, "20260101-000000-aaa", "a.txt", "hello")
        payload = self._json(self._cli("list", "--json"))
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["items"][0]["root_name"], "r1")
        ident = payload["items"][0]["id"]
        restored = self._json(self._cli("restore", ident, "--json"))
        self.assertEqual(restored["done"], 1)
        self.assertFalse(os.path.exists(batch))
        with open(os.path.join(self.root1, "a.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "hello")
        self._batch(self.root1, "20260102-000000-bbb", "b.txt")
        emptied = self._json(self._cli("empty", "--root", "r1", "--yes", "--json"))
        self.assertEqual(emptied["batches"], 1)
        self.assertFalse(os.path.exists(os.path.join(self.root1, ".trash",
                                                     "20260102-000000-bbb")))

    def test_empty_requires_yes_and_readonly_is_refused(self):
        batch = self._batch(self.root1, "20260103-000000-ccc", "c.txt")
        dry = self._cli("empty", "--root", "r1")
        self.assertEqual(dry.returncode, 1)
        self.assertIn("--yes", dry.stderr)
        self.assertTrue(os.path.exists(os.path.join(batch, "c.txt")))
        ro = self._batch(self.root2, "20260104-000000-ddd", "d.txt")
        refused = self._cli("empty", "--root", "r2", "--yes", "--json")
        self.assertEqual(refused.returncode, 1)
        self.assertTrue(os.path.exists(os.path.join(ro, "d.txt")))
        done = self._cli("empty", "--root", "r1", "--yes", "--json")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(os.path.exists(batch))

    def test_root_filter_and_allow_override(self):
        self._batch(self.root1, "20260105-000000-eee", "e.txt")
        self._batch(self.root2, "20260106-000000-fff", "f.txt")
        only_r2 = self._json(self._cli("list", "--root", "r2", "--json"))
        self.assertEqual([it["root_name"] for it in only_r2["items"]], ["r2"])
        ident = self._json(self._cli("list", "--root", "r1", "--json"))["items"][0]["id"]
        wrong_root = self._cli("restore", ident, "--root", "r2", "--json")
        self.assertEqual(wrong_root.returncode, 1)
        only_r1 = self._json(self._cli("list", "--allow", self.root1, "--json"))
        self.assertEqual([it["root_name"] for it in only_r1["items"]],
                         [os.path.basename(self.root1)])

    def test_orphan_root_path_list_restore_empty(self):
        """--root-path 扫描已移除根的 .trash；list/restore/empty 全通且不混配置根。"""
        orphan = os.path.join(self._tmp.name, "orphan")
        os.makedirs(orphan)
        self._batch(orphan, "20260103-000000-ccc", "nested/c.txt", "orphan")
        payload = self._json(self._cli("list", "--root-path", orphan, "--json"))
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["items"][0]["root_name"], "orphan")
        self.assertEqual(payload["items"][0]["rel"], "nested/c.txt")
        ident = payload["items"][0]["id"]
        restored = self._json(self._cli("restore", ident, "--root-path", orphan, "--json"))
        self.assertEqual(restored["done"], 1)
        with open(os.path.join(orphan, "nested", "c.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "orphan")
        # 只清 --root-path 的目录，配置根（root1）里的批次不受影响
        self._batch(self.root1, "20260104-000000-ddd", "keep.txt")
        self._batch(orphan, "20260105-000000-eee", "gone.txt")
        listed = self._json(self._cli("list", "--root-path", orphan, "--json"))
        self.assertEqual(listed["count"], 1)
        emptied = self._json(self._cli("empty", "--root-path", orphan, "--yes", "--json"))
        self.assertGreaterEqual(emptied["batches"], 1)
        self.assertFalse(os.path.exists(os.path.join(
            orphan, ".trash", "20260105-000000-eee")))
        self.assertTrue(os.path.isdir(os.path.join(
            self.root1, ".trash", "20260104-000000-ddd")))

    def test_orphan_root_path_validation(self):
        """--root-path 拒绝 /、缺 .trash、软链 .trash。"""
        r = self._cli("list", "--root-path", "/", "--json")
        self.assertEqual(r.returncode, 1)
        self.assertIn("不能把 /", r.stderr)
        empty = os.path.join(self._tmp.name, "empty")
        os.makedirs(empty)
        r = self._cli("list", "--root-path", empty, "--json")
        self.assertEqual(r.returncode, 1)
        self.assertIn(".trash", r.stderr)
        os.makedirs(os.path.join(self.root1, ".trash"), exist_ok=True)
        link = os.path.join(self._tmp.name, "linked")
        os.makedirs(link)
        os.symlink(os.path.join(self.root1, ".trash"), os.path.join(link, ".trash"))
        r = self._cli("list", "--root-path", link, "--json")
        self.assertEqual(r.returncode, 1)
        self.assertIn(".trash", r.stderr)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0,
                     "root 无视目录权限，无法构造只读根")
    def test_orphan_root_path_read_only(self):
        """只读孤儿根 list 可用，empty 记 403 且批次保留。"""
        orphan = os.path.join(self._tmp.name, "ro")
        os.makedirs(orphan)
        self._batch(orphan, "20260106-000000-fff", "ro.txt")
        os.chmod(orphan, 0o500)
        self.addCleanup(os.chmod, orphan, 0o700)
        payload = self._json(self._cli("list", "--root-path", orphan, "--json"))
        self.assertEqual(payload["count"], 1)
        r = self._cli("empty", "--root-path", orphan, "--yes", "--json")
        self.assertEqual(r.returncode, 1)
        data = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertTrue(any(err.get("status") == 403 for err in data["errors"]), data)
        self.assertTrue(os.path.isdir(os.path.join(
            orphan, ".trash", "20260106-000000-fff")))


class TestStateConcurrency(unittest.TestCase):
    """并发登记文件时 next_key 不能撞号。"""

    def test_register_files_keys_unique_under_threads(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for i in range(120):
                path = os.path.join(tmp, "f%03d.txt" % i)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write("x")
                paths.append(path)
            st = {
                "files": {}, "names": {}, "raw_map": {}, "next_key": 1,
                "by_abspath": {}, "roots_real": [os.path.realpath(tmp)],
                "force_download_html": False, "single": None,
                "prefix": "/", "token": "",
            }
            barrier = threading.Barrier(8)

            def register(chunk):
                barrier.wait()
                return ds._register_files(st, chunk)[0]

            chunks = [paths[i::8] for i in range(8)]
            with ThreadPoolExecutor(max_workers=8) as pool:
                keys = [item[0] for batch in pool.map(register, chunks) for item in batch]
        self.assertEqual(len(keys), 120)
        self.assertEqual(len(set(keys)), 120, "并发登记出现重复 key")


class TestServiceRun(ServiceRunTestCase):
    """M2a：run 服务骨架（根校验 / healthz / 单实例锁 / SIGTERM）。"""

    def test_plugin_manifest_validation(self):
        """v1 静态清单加载；v0.1 url/service/subdomain 只告警跳过。"""
        self._write_plugin()
        for name, extra in (
                ("old", {"url": "http://127.0.0.1:8081/"}),
                ("svc", {"type": "service", "command": ["true"]}),
                ("sub", {"origin": "subdomain"}),
                ("badport", {"origin": "port", "port": 80}),
                ("exec", {"capabilities": ["exec"]})):
            self._write_plugin(name=name, manifest=extra, entry=False)
        self._write_plugin(name="overlap", manifest={"data": "assets"})
        plugins = ds._load_plugins(os.path.join(self.data, "plugins"))
        self.assertEqual([p["id"] for p in plugins], ["chat-demo"])
        p = plugins[0]
        self.assertEqual((p["type"], p["origin_kind"]), ("static", "path"))
        self.assertEqual(p["group"], "plugins")
        self.assertEqual(p["network"], ["https://api.deepseek.com"])
        self.assertTrue(os.path.isfile(os.path.join(p["assets_path"], "index.html")))
        # 网络白名单只接受 http(s) origin
        self.assertEqual(ds._plugin_origin("http://u:p@127.0.0.1/"), "")
        self.assertEqual(ds._plugin_origin("ftp://127.0.0.1/"), "")
        csp = ds._page_csp("n")
        self.assertIn("frame-src 'self';", csp)
        self.assertNotIn("script-src 'self'", csp)


    def test_plugin_path_token(self):
        """path launch token 绑定 plugin id、可验签、篡改失效。"""
        secret = b"x" * 32
        token = ds._plugin_path_token(secret, "chat-demo")
        self.assertTrue(ds._plugin_path_verify(secret, "chat-demo", token))
        self.assertFalse(ds._plugin_path_verify(secret, "other", token))
        self.assertFalse(ds._plugin_path_verify(secret, "chat-demo", token[:-1] + "x"))
        self.assertFalse(ds._plugin_path_verify(secret, "chat-demo", ""))
        self.assertFalse(ds._plugin_path_verify(b"y" * 32, "chat-demo", token))


    def test_plugins_dir_config(self):
        """plugins.dir env > config > 默认 data_dir/plugins；相对配置目录。"""
        old = os.environ.pop("PEEKSERVER_PLUGINS_DIR", None)
        try:
            path, src = ds._config_plugins_dir({}, self.data, self._tmp.name)
            self.assertEqual(path, os.path.realpath(os.path.join(self.data, "plugins")))
            self.assertEqual(src, "default")
            path, src = ds._config_plugins_dir(
                {"plugins": {"dir": "custom-plugins"}}, self.data, self._tmp.name)
            self.assertEqual(path, os.path.realpath(
                os.path.join(self._tmp.name, "custom-plugins")))
            self.assertEqual(src, "config")
            env_dir = os.path.join(self._tmp.name, "env-plugins")
            with mock.patch.dict(os.environ, {"PEEKSERVER_PLUGINS_DIR": env_dir}):
                path, src = ds._config_plugins_dir(
                    {"plugins": {"dir": "ignored"}}, self.data, self._tmp.name)
            self.assertEqual(path, os.path.realpath(env_dir))
            self.assertEqual(src, "env")
            with self.assertRaises(ValueError):
                ds._config_plugins_dir({"plugins": {"dir": "/"}}, self.data,
                                       self._tmp.name)
            with self.assertRaises(ValueError):
                ds._config_plugins_dir({"plugins": "bad"}, self.data, self._tmp.name)
        finally:
            if old is None:
                os.environ.pop("PEEKSERVER_PLUGINS_DIR", None)
            else:
                os.environ["PEEKSERVER_PLUGINS_DIR"] = old


    def test_plugin_page_and_csp(self):
        """path 插件进入侧栏、launch token URL、frame-src self、直开 token。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        with opener.open(base + "/", timeout=3) as resp:
            page = resp.read().decode("utf-8")
            csp = resp.headers.get("Content-Security-Policy", "")
        self.assertTrue("window.DS_PLUGINS=" in page, "missing DS_PLUGINS")
        self.assertTrue('"id": "chat-demo"' in page, "missing plugin id")
        self.assertTrue('"title": "DeepSeek"' in page, "missing plugin title")
        self.assertTrue('"origin_kind": "path"' in page, "missing path origin kind")
        self.assertTrue("id=\"pluginView\"" in page, "missing pluginView")
        self.assertFalse("assets_path" in page, "leaked assets_path")
        match = re.search(r'"url": "(/apps/chat-demo/[^/"]+/)"', page)
        self.assertIsNotNone(match, "missing tokenized plugin url")
        path = match.group(1)
        self.assertTrue("frame-src 'self';" in csp, "path plugin frame-src")
        self.assertTrue("script-src 'nonce-" in csp, "script-src changed")
        # token 即启动凭据；无 cookie 也可读 index，但裸 path 必须 401。
        with urllib.request.urlopen(base + path, timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            body = resp.read().decode("utf-8")
            self.assertIn("demo", body)
            pcsp = resp.headers.get("Content-Security-Policy", "")
            self.assertIn("sandbox allow-scripts", pcsp)
            self.assertNotIn("allow-same-origin", pcsp)
            self.assertIn("frame-ancestors 'self'", pcsp)
            self.assertIn("img-src 'self' data: blob: https://api.deepseek.com;", pcsp)
            self.assertNotIn("img-src 'self' data: blob: https:;", pcsp)
            self.assertNotIn("X-Frame-Options", resp.headers)
        # 无 network 的插件不能出现裸 https:，也不能拼出非法的 'none' 组合。
        empty = ds._plugin_path_csp({"network": []}, html=True)
        self.assertIn("img-src 'self' data: blob:;", empty)
        self.assertIn("connect-src 'none';", empty)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(base + "/apps/chat-demo/", timeout=3)
        self.assertEqual(ctx.exception.code, 401)
        self.assertIn("请登录后使用", ctx.exception.read().decode("utf-8"))


    def test_trash_purge_accepts_root_dicts(self):
        """保留期 sweeper 传的是根 dict；_trash_purge_expired 不得因此崩溃。"""
        batch = os.path.join(self.root1, ".trash", "20200101-000000-abc123")
        os.makedirs(batch)
        with open(os.path.join(batch, "old.txt"), "w", encoding="utf-8") as fh:
            fh.write("old")
        old = time.time() - 40 * 86400
        os.utime(batch, (old, old))
        removed = ds._trash_purge_expired([{"path": self.root1}], 30, None)
        self.assertEqual(removed, 1)
        self.assertFalse(os.path.exists(batch))


    def test_plugin_svg_asset_is_sandboxed(self):
        """插件文档型资产（SVG）顶层打开也必须 sandbox，不能同源执行脚本。"""
        folder = self._write_plugin()
        with open(os.path.join(folder, "assets", "x.svg"), "w", encoding="utf-8") as fh:
            fh.write('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        with opener.open(base + "/", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        url = re.search(r'"url": "(/apps/chat-demo/[^/"]+/)"', page).group(1)
        with urllib.request.urlopen(base + url + "x.svg", timeout=3) as resp:
            body = resp.read()
            pcsp = resp.headers.get("Content-Security-Policy", "")
        self.assertIn(b"<svg", body)
        self.assertIn("sandbox", pcsp)


    def test_healthz_hides_version_for_forwarded_request(self):
        """走反代（带 X-Forwarded-*）时即使 peer 是回环也不回 version。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        with urllib.request.urlopen(base + "/healthz", timeout=3) as resp:
            direct = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(direct.get("version"), ds._PEEK_VERSION)
        req = urllib.request.Request(
            base + "/healthz", headers={"X-Forwarded-For": "203.0.113.9"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            proxied = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(proxied.get("ok"))
        self.assertNotIn("version", proxied)


    def test_share_history_clear_rejects_invalid_ord(self):
        """ord 非法/负数必须 400，不能退化成“清空整条分享的 revision”。"""
        with open(os.path.join(self.root1, "hist.txt"), "w", encoding="utf-8") as fh:
            fh.write("x")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        page = self._page(opener, base)
        keys = self._file_keys(page)
        share = self._create_share(opener, base, csrf, [keys["hist.txt"]],
                                   allow_edit=True)
        db = os.path.join(self.data, "peekserver.sqlite3")
        conn = sqlite3.connect(db)
        try:
            conn.execute(
                "INSERT INTO share_revisions(share_id,ord,name,share_label,root_alias,"
                "root_hash,rel,editor,size,round,kind,file,created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (share["id"], 0, "hist.txt", "share #%d" % share["id"], "r1", "",
                 "hist.txt", "anonymous", 1, 1, "pre_save", "rev-x", time.time()))
            conn.commit()
        finally:
            conn.close()
        status, payload = self._json_call(
            opener, base, "/share/history/clear",
            {"share_id": share["id"], "ord": -1}, csrf)
        self.assertEqual(status, 400, payload)
        conn = sqlite3.connect(db)
        try:
            left = conn.execute("SELECT COUNT(*) FROM share_revisions").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(left, 1)


    def test_ls_and_file_route_reject_symlink_swap(self):
        """缓存目录/文件被换成根外软链后，/ls 与 /f 都不能越界读取。"""
        sub = os.path.join(self.root1, "sub")
        outside = os.path.join(self._tmp.name, "outside")
        os.makedirs(sub)
        os.makedirs(outside)
        with open(os.path.join(sub, "inside.txt"), "w", encoding="utf-8") as fh:
            fh.write("INSIDE")
        with open(os.path.join(outside, "secret.txt"), "w", encoding="utf-8") as fh:
            fh.write("SECRET")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        did = self._dir_ids(page)[os.path.realpath(sub)]
        with opener.open(base + "/ls/" + did, timeout=3) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        key = next(it["k"] for it in payload["files"] if it["n"] == "inside.txt")

        # 文件被换成根外软链：/f/<缓存 key> 不得跟出去。
        os.unlink(os.path.join(sub, "inside.txt"))
        os.symlink(os.path.join(outside, "secret.txt"),
                   os.path.join(sub, "inside.txt"))
        try:
            with opener.open(base + "/f/" + key, timeout=3) as resp:
                body = resp.read()
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 404)
        else:
            self.assertNotIn(b"SECRET", body, "文件路由跟出了允许根")

        # 目录被换成根外软链：/ls/<已发布 id> 不得列出/登记根外文件。
        shutil.rmtree(sub)
        os.symlink(outside, sub)
        try:
            with opener.open(base + "/ls/" + did, timeout=3) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            self.assertEqual(exc.code, 404)
        else:
            names = [it["n"] for it in payload.get("files", [])]
            self.assertNotIn("secret.txt", names, "目录导航越界登记了根外文件")


    def test_plugin_storage_roundtrip_and_restart(self):
        """put/get/getAll/delete/clear/batch；重启后仍在；插件数据独立。"""
        self._write_plugin()
        self._write_plugin(name="second", manifest={"title": "Second"})
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        val = {"a": 1, "nested": [True, None, "★"]}
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "put", "store": "settings", "key": "k1", "value": val})
        self.assertEqual(status, 200, body)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "get", "store": "settings", "key": "k1"})
        self.assertEqual((status, body.get("found"), body.get("value")),
                         (200, True, val))
        data_dir = os.path.join(self.data, "plugins", "chat-demo", "data")
        db = os.path.join(data_dir, "storage.sqlite3")
        self.assertTrue(os.path.isfile(db), db)
        self.assertEqual(stat.S_IMODE(os.stat(data_dir).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(db).st_mode), 0o600)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "getAll", "store": "settings"})
        self.assertEqual(body.get("values"), [val])
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "batch", "ops": [
                {"op": "put", "store": "chat", "key": "x", "value": "X"},
                {"op": "put", "store": "chat", "key": "y", "value": "Y"}]})
        self.assertEqual(status, 200, body)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "getAll", "store": "chat"})
        self.assertEqual(sorted(body.get("values")), ["X", "Y"])
        status, _body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "delete", "store": "chat", "key": "x"})
        self.assertEqual(status, 200)
        status, _body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "clear", "store": "chat"})
        self.assertEqual(status, 200)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "getAll", "store": "chat"})
        self.assertEqual(body.get("values"), [])
        # 另一个插件看不到同 store/key
        status, body = self._plugin_storage(
            opener, base, csrf, "second",
            {"op": "put", "store": "settings", "key": "k1", "value": "other"})
        self.assertEqual(status, 200, body)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "get", "store": "settings", "key": "k1"})
        self.assertEqual(body.get("value"), val)
        # 重启后 chat-demo 的值仍在
        _proc.terminate()
        _proc.wait(timeout=5)
        _proc2, port2 = self._start()
        base2 = "http://127.0.0.1:%d" % port2
        opener2 = self._login(port2)
        csrf2 = self._csrf(opener2, base2)
        status, body = self._plugin_storage(
            opener2, base2, csrf2, "chat-demo",
            {"op": "get", "store": "settings", "key": "k1"})
        self.assertEqual(body.get("value"), val)


    def test_plugin_storage_requires_login_csrf_origin(self):
        """API 必须 session + CSRF + Origin，不能成为匿名写入口。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        anon = self._opener()
        status, _body = self._plugin_storage(
            anon, base, "nope", "chat-demo",
            {"op": "put", "store": "s", "key": "k", "value": 1})
        self.assertEqual(status, 401)
        opener = self._login(port)
        status, _body = self._plugin_storage(
            opener, base, "", "chat-demo",
            {"op": "put", "store": "s", "key": "k", "value": 1})
        self.assertEqual(status, 403)
        csrf = self._csrf(opener, base)
        status, _body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "put", "store": "s", "key": "k", "value": 1},
            headers={"Origin": "http://evil.example"})
        self.assertEqual(status, 403)


    def test_plugin_storage_quota_and_batch_atomic(self):
        """总配额/单条/批次超限 413，整批回滚。"""
        self._write_plugin()
        cfg = os.path.join(self._tmp.name, "quota.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"plugins": {"quota_bytes": 1024 * 1024}}, fh)
        _proc, port = self._start("--config", cfg)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        big = "x" * (600 * 1024)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "put", "store": "s", "key": "a", "value": big})
        self.assertEqual(status, 200, body)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "put", "store": "s", "key": "b", "value": big})
        self.assertEqual(status, 413, body)
        self.assertEqual(body.get("code"), "quota")
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "batch", "ops": [
                {"op": "put", "store": "s", "key": "c", "value": big},
                {"op": "put", "store": "s", "key": "d", "value": big}]})
        self.assertEqual(status, 413, body)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "get", "store": "s", "key": "a"})
        self.assertEqual(body.get("value"), big)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "get", "store": "s", "key": "c"})
        self.assertFalse(body.get("found"))


    def test_plugin_getall_over_cap_returns_413(self):
        """getAll 无分页，整店数据一次 JSON 化会顶爆内存；先硬顶 32 MiB。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        big = "x" * (15 * 1024 * 1024)
        for key in ("a", "b", "c"):
            status, body = self._plugin_storage(
                opener, base, csrf, "chat-demo",
                {"op": "put", "store": "s", "key": key, "value": big})
            self.assertEqual(status, 200, body)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo", {"op": "getAll", "store": "s"})
        self.assertEqual(status, 413, body)
        self.assertEqual(body.get("code"), "too_large")


    def test_plugin_getall_pagination(self):
        """getAll limit/cursor 分页；bridge 用它避免整店一次序列化。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        for key, value in (("a", 1), ("b", 2), ("c", 3)):
            status, body = self._plugin_storage(
                opener, base, csrf, "chat-demo",
                {"op": "put", "store": "s", "key": key, "value": value})
            self.assertEqual(status, 200, body)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "getAll", "store": "s", "limit": 2})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["values"], [1, 2])
        self.assertTrue(body["next"])
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "getAll", "store": "s", "limit": 2, "cursor": body["next"]})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["values"], [3])
        self.assertEqual(body["next"], "")


    def test_plugin_quota_counts_key_bytes(self):
        """配额按 key+value 计；512B key 不再免费。"""
        with tempfile.TemporaryDirectory() as tmp:
            conn = ds._plugin_storage_open({"data_path": tmp})
            try:
                key = "k" * 512
                ds._plugin_storage_apply(
                    conn, [{"op": "put", "store": "s", "key": key, "value": 0}],
                    1024, 1 << 20)
                with self.assertRaises(ds._PluginStorageError) as ctx:
                    ds._plugin_storage_apply(
                        conn, [{"op": "put", "store": "s", "key": "j" * 512,
                                "value": 0}], 1024, 1 << 20)
                self.assertEqual(ctx.exception.status, 413)
                self.assertEqual(ctx.exception.code, "quota")
            finally:
                conn.close()


    def test_plugin_quota_is_serialized(self):
        """used 在 BEGIN IMMEDIATE 之后读，两个并发 put 不能同时越过配额。"""
        with tempfile.TemporaryDirectory() as tmp:
            barrier = threading.Barrier(2)

            def worker(key):
                conn = ds._plugin_storage_open({"data_path": tmp})
                try:
                    barrier.wait(timeout=5)
                    ds._plugin_storage_apply(
                        conn, [{"op": "put", "store": "s", "key": key,
                                "value": "x" * 10}], 20, 1 << 20)
                    return "ok"
                except ds._PluginStorageError as exc:
                    return exc.status
                finally:
                    conn.close()

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(worker, ("a", "b")))
            self.assertIn("ok", results)
            self.assertIn(413, results)


    def test_plugin_blob_upload_download_and_quota(self):
        """独立 blob 端点支持 >16 MiB；引用值可读回；配额计入 blob。"""
        self._write_plugin()
        cfg = os.path.join(self._tmp.name, "blob-quota.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"plugins": {"quota_bytes": 1024 * 1024}}, fh)
        _proc, port = self._start("--config", cfg)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        body = b"B" * (2 * 1024 * 1024)
        req = urllib.request.Request(
            base + "/api/plugins/chat-demo/blob", data=body, method="POST",
            headers={"Content-Type": "application/octet-stream",
                     "X-CSRF-Token": csrf})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=30)
        self.assertEqual(ctx.exception.code, 413)


    def test_plugin_blob_roundtrip(self):
        """>16 MiB blob 可流式上传/读回，kv 只存引用。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        blob = b"Z" * (17 * 1024 * 1024)
        req = urllib.request.Request(
            base + "/api/plugins/chat-demo/blob", data=blob, method="POST",
            headers={"Content-Type": "application/octet-stream",
                     "X-CSRF-Token": csrf})
        with opener.open(req, timeout=60) as resp:
            uploaded = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(uploaded.get("success"), uploaded)
        self.assertEqual(uploaded["size"], len(blob))
        ref = {"__peek_blob_ref__": {"id": uploaded["id"],
                                     "type": uploaded["type"],
                                     "size": uploaded["size"]}}
        status, payload = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "put", "store": "files", "key": "f1", "value": ref})
        self.assertEqual(status, 200, payload)
        status, payload = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "get", "store": "files", "key": "f1"})
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["value"], ref)
        with opener.open(base + "/api/plugins/chat-demo/blob/" + uploaded["id"],
                         timeout=60) as resp:
            self.assertEqual(resp.read(), blob)
            self.assertEqual(resp.headers.get("Content-Type"),
                             "application/octet-stream")


    def test_plugin_blob_gc_drops_unreferenced(self):
        """kv 删除引用后，超过宽限期的 blob 由 GC 删除并释放配额。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        blob = b"g" * 4096
        req = urllib.request.Request(
            base + "/api/plugins/chat-demo/blob", data=blob, method="POST",
            headers={"Content-Type": "application/octet-stream",
                     "X-CSRF-Token": csrf})
        with opener.open(req, timeout=10) as resp:
            uploaded = json.loads(resp.read().decode("utf-8"))
        ref = {"__peek_blob_ref__": {"id": uploaded["id"],
                                     "type": uploaded["type"],
                                     "size": uploaded["size"]}}
        self._plugin_storage(opener, base, csrf, "chat-demo",
                             {"op": "put", "store": "s", "key": "k", "value": ref})
        # 把 created_at 拨到宽限期之外，再删 kv 触发 GC。
        db = os.path.join(self.data, "plugins", "chat-demo", "data", "storage.sqlite3")
        conn = sqlite3.connect(db)
        try:
            conn.execute("UPDATE blobs SET created_at=0")
            conn.commit()
        finally:
            conn.close()
        self._plugin_storage(opener, base, csrf, "chat-demo",
                             {"op": "delete", "store": "s", "key": "k"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(base + "/api/plugins/chat-demo/blob/" + uploaded["id"],
                        timeout=5)
        self.assertEqual(ctx.exception.code, 404)


    def test_plugin_blob_gc_fast_path_skips_kv_scan(self):
        """0 blob / 全部未过宽限期时不解析 kv（旧行为每次全表读）。

        缺陷态：旧 GC 无条件 `SELECT value FROM kv` + 逐条 `json.loads`，每次 storage
        写都付全表解析成本；这里用“调用 `_plugin_blob_refs` 即 AssertionError”验伪。
        """
        with tempfile.TemporaryDirectory() as tmp:
            plugin = {"id": "t", "data_path": tmp}
            conn = ds._plugin_storage_open(plugin)
            try:
                with mock.patch.object(ds, "_plugin_blob_refs",
                                       side_effect=AssertionError("不应读 kv")):
                    ds._plugin_blob_gc(conn, plugin)          # 0 blob 快路径
                blob_dir = ds._plugin_blob_dir(plugin)
                self._plugin_gc_seed(conn, blob_dir, "A" * 16, time.time())
                conn.commit()
                with mock.patch.object(ds, "_plugin_blob_refs",
                                       side_effect=AssertionError("不应读 kv")):
                    ds._plugin_blob_gc(conn, plugin)          # 有 blob 但未过宽限期
            finally:
                conn.close()


    def test_plugin_blob_gc_reference_snapshot_inside_transaction(self):
        """引用快照在 `BEGIN IMMEDIATE` 内，且只删无引用/过期的 blob。

        缺陷态：旧实现先读 refs 再开事务，快照之后提交的 kv 引用会被当成无引用删掉
        （删活引用竞态）；这里同时断言 `conn.in_transaction` 为 True。
        """
        with tempfile.TemporaryDirectory() as tmp:
            plugin = {"id": "t", "data_path": tmp}
            conn = ds._plugin_storage_open(plugin)
            try:
                blob_dir = ds._plugin_blob_dir(plugin)
                old = time.time() - ds._PLUGIN_BLOB_GC_AGE - 60
                ref_id, stale_id, fresh_id = "A" * 16, "B" * 16, "C" * 16
                for blob_id, created in ((ref_id, old), (stale_id, old),
                                         (fresh_id, time.time())):
                    self._plugin_gc_seed(conn, blob_dir, blob_id, created)
                conn.commit()
                ds._plugin_storage_apply(
                    conn, [{"op": "put", "store": "s", "key": "k",
                            "value": {"__peek_blob_ref__": {"id": ref_id}}}],
                    1 << 20, 1 << 20)
                seen = {}
                real_refs = ds._plugin_blob_refs

                def _spy(inner_conn):
                    seen["in_transaction"] = inner_conn.in_transaction
                    return real_refs(inner_conn)

                with mock.patch.object(ds, "_PLUGIN_BLOB_GC_MIN_INTERVAL", 0.0), \
                        mock.patch.object(ds, "_plugin_blob_refs",
                                          side_effect=_spy):
                    ds._plugin_blob_gc(conn, plugin)
                self.assertIs(seen.get("in_transaction"), True,
                              "引用快照必须在写事务内读取")
                ids = {row["id"] for row in conn.execute("SELECT id FROM blobs")}
                self.assertEqual(ids, {ref_id, fresh_id})
                self.assertEqual(set(os.listdir(blob_dir)), {ref_id, fresh_id})
            finally:
                conn.close()


    def test_plugin_blob_gc_snapshot_read_error_keeps_blobs(self):
        """引用快照读失败必须回滚，不能把“读不到”当空引用集删 blob。

        缺陷态：旧 `_plugin_blob_refs` 捕获 `sqlite3.Error` 后返回空集合，GC 随后把
        过期的 blob 全部删掉（一次读错误 = 清空所有引用）。这里把 kv 表改名模拟损坏。
        """
        with tempfile.TemporaryDirectory() as tmp:
            plugin = {"id": "t", "data_path": tmp}
            conn = ds._plugin_storage_open(plugin)
            try:
                blob_dir = ds._plugin_blob_dir(plugin)
                old = time.time() - ds._PLUGIN_BLOB_GC_AGE - 60
                blob_id = "D" * 16
                self._plugin_gc_seed(conn, blob_dir, blob_id, old)
                conn.commit()
                conn.execute("ALTER TABLE kv RENAME TO kv_broken")
                conn.commit()
                with mock.patch.object(ds, "_PLUGIN_BLOB_GC_MIN_INTERVAL", 0.0):
                    ds._plugin_blob_gc(conn, plugin)
                self.assertEqual(
                    [row["id"] for row in conn.execute("SELECT id FROM blobs")],
                    [blob_id])
                self.assertTrue(os.path.exists(os.path.join(blob_dir, blob_id)))
            finally:
                conn.close()


    def test_plugin_blob_session_resume_and_complete(self):
        """分片会话按 Content-Range 续传；完成后转正式 blob 且可读回。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        chunk = 1024 * 1024
        data = bytes(range(256)) * (3 * 4096)          # 3 MiB
        size = len(data)
        status, body = self._plugin_post(
            opener, base, "/api/plugins/chat-demo/blob/session", csrf,
            {"size": size, "type": "text/plain"})
        self.assertEqual(status, 200, body)
        uid = body["upload_id"]
        self.assertEqual((body["offset"], body["chunk"]), (0, 8 * 1024 * 1024))
        path = "/api/plugins/chat-demo/blob/session/" + uid
        # 跳过第一块直接写第二块 → 409 offset
        status, body = self._plugin_post(
            opener, base, path, csrf, data=data[chunk:2 * chunk],
            headers={"Content-Range": "bytes %d-%d/%d"
                     % (chunk, 2 * chunk - 1, size)})
        self.assertEqual((status, body.get("code")), (409, "offset"))
        for start in (0, chunk, 2 * chunk):
            end = min(size, start + chunk) - 1
            status, body = self._plugin_post(
                opener, base, path, csrf, data=data[start:end + 1],
                headers={"Content-Range": "bytes %d-%d/%d" % (start, end, size)})
            self.assertEqual(status, 200, body)
            self.assertEqual(body["offset"], end + 1)
        with opener.open(base + path, timeout=5) as resp:
            resumed = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(resumed["offset"], size)
        status, body = self._plugin_post(
            opener, base, path + "/complete", csrf, payload={})
        self.assertEqual(status, 200, body)
        self.assertEqual((body["id"], body["size"]), (uid, size))
        with opener.open(base + "/api/plugins/chat-demo/blob/" + uid,
                         timeout=30) as resp:
            self.assertEqual(resp.read(), data)
        db = os.path.join(self.data, "plugins", "chat-demo", "data",
                          "storage.sqlite3")
        conn = sqlite3.connect(db)
        try:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM blob_uploads").fetchone()[0], 0)
            self.assertEqual(conn.execute(
                "SELECT size FROM blobs WHERE id=?", (uid,)).fetchone()[0], size)
        finally:
            conn.close()


    def test_plugin_blob_session_validation_and_auth(self):
        """分片同样要登录 + CSRF；缺/错 Content-Range 显式 400。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        anon = self._opener()
        status, _body = self._plugin_post(
            anon, base, "/api/plugins/chat-demo/blob/session", "",
            {"size": 1024})
        self.assertEqual(status, 401)
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        status, _body = self._plugin_post(
            opener, base, "/api/plugins/chat-demo/blob/session", "",
            {"size": 1024})
        self.assertEqual(status, 403)
        status, body = self._plugin_post(
            opener, base, "/api/plugins/chat-demo/blob/session", csrf,
            {"size": 4096, "type": "application/octet-stream"})
        self.assertEqual(status, 200, body)
        path = "/api/plugins/chat-demo/blob/session/" + body["upload_id"]
        status, body = self._plugin_post(
            opener, base, path, csrf, data=b"x" * 1024)
        self.assertEqual((status, body.get("code")), (400, "range"))
        status, body = self._plugin_post(
            opener, base, path, csrf, data=b"x" * 1024,
            headers={"Content-Range": "bytes 0-1023/9999"})
        self.assertEqual((status, body.get("code")), (400, "range"))
        # 未完成的会话不能 complete
        status, body = self._plugin_post(
            opener, base, path + "/complete", csrf, payload={})
        self.assertEqual((status, body.get("code")), (409, "incomplete"))


    def test_plugin_blob_session_reserves_quota(self):
        """在途会话按 size 预留配额，普通写入不能吃掉预留空间。"""
        self._write_plugin()
        cfg = os.path.join(self._tmp.name, "session-quota.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"plugins": {"quota_bytes": 2 * 1024 * 1024}}, fh)
        _proc, port = self._start("--config", cfg)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        status, body = self._plugin_post(
            opener, base, "/api/plugins/chat-demo/blob/session", csrf,
            {"size": 2 * 1024 * 1024})
        self.assertEqual(status, 200, body)
        path = "/api/plugins/chat-demo/blob/session/" + body["upload_id"]
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "put", "store": "s", "key": "k",
             "value": "x" * (900 * 1024)})
        self.assertEqual((status, body.get("code")), (413, "quota"))
        status, body = self._plugin_post(opener, base, path + "/cancel", csrf,
                                         payload={})
        self.assertEqual(status, 200, body)
        status, body = self._plugin_storage(
            opener, base, csrf, "chat-demo",
            {"op": "put", "store": "s", "key": "k",
             "value": "x" * (900 * 1024)})
        self.assertEqual(status, 200, body)


    def test_plugin_blob_session_cancel_and_sweep(self):
        """取消立即删块；超龄会话由 sweeper 清理并释放预留。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        data_dir = os.path.join(self.data, "plugins", "chat-demo", "data")
        upload_dir = os.path.join(data_dir, "uploads")
        chunk = 1024 * 1024
        status, body = self._plugin_post(
            opener, base, "/api/plugins/chat-demo/blob/session", csrf,
            {"size": 2 * chunk})
        self.assertEqual(status, 200, body)
        uid = body["upload_id"]
        path = "/api/plugins/chat-demo/blob/session/" + uid
        status, body = self._plugin_post(
            opener, base, path, csrf, data=b"a" * chunk,
            headers={"Content-Range": "bytes 0-%d/%d" % (chunk - 1, 2 * chunk)})
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isfile(os.path.join(upload_dir, uid + ".part")))
        status, body = self._plugin_post(opener, base, path + "/cancel", csrf,
                                         payload={})
        self.assertEqual(status, 200, body)
        self.assertFalse(os.path.exists(os.path.join(upload_dir, uid + ".part")))
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(base + path, timeout=5)
        self.assertEqual(ctx.exception.code, 404)
        # 超龄会话：把 created_at/文件时间拨到过去，再跑一次 sweeper。
        status, body = self._plugin_post(
            opener, base, "/api/plugins/chat-demo/blob/session", csrf,
            {"size": chunk})
        self.assertEqual(status, 200, body)
        stale = body["upload_id"]
        stale_path = "/api/plugins/chat-demo/blob/session/" + stale
        status, body = self._plugin_post(
            opener, base, stale_path, csrf, data=b"b" * 1024,
            headers={"Content-Range": "bytes 0-1023/%d" % chunk})
        self.assertEqual(status, 200, body)
        db = os.path.join(data_dir, "storage.sqlite3")
        conn = sqlite3.connect(db)
        try:
            conn.execute("UPDATE blob_uploads SET created_at=0 WHERE id=?",
                         (stale,))
            conn.commit()
        finally:
            conn.close()
        part = os.path.join(upload_dir, stale + ".part")
        old = time.time() - 2 * 86400
        os.utime(part, (old, old))
        ds._plugin_upload_sweep(
            [{"id": "chat-demo", "data_path": data_dir, "available": True}],
            max_age=1)
        self.assertFalse(os.path.exists(part))
        conn = sqlite3.connect(db)
        try:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM blob_uploads").fetchone()[0], 0)
        finally:
            conn.close()
        status, body = self._plugin_post(
            opener, base, "/api/plugins/chat-demo/blob/session", csrf,
            {"size": chunk})
        self.assertEqual(status, 200, body)


    def test_plugin_launch_endpoint_and_nonce(self):
        """launch 刷新 + HTML 注入 nonce 握手脚本 + 去掉 microphone。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        with opener.open(base + "/api/plugins/chat-demo/launch", timeout=5) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(body.get("success"), body)
        self.assertGreater(int(body.get("expires") or 0), time.time())
        self.assertTrue(body["url"].startswith("/apps/chat-demo/"), body)
        with urllib.request.urlopen(base + body["url"], timeout=5) as resp:
            html = resp.read().decode("utf-8")
            csp = resp.headers.get("Content-Security-Policy", "")
        self.assertIn("peek-launch", html)
        self.assertIn("script nonce=", html)
        self.assertIn("script-src 'self' 'nonce-", csp)
        page = self._page(opener, base)
        self.assertNotIn('allow="microphone"', page)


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


    def test_plugin_storage_rejects_bad_input(self):
        """未知 op/store/key/插件 400/404，不落盘。"""
        self._write_plugin()
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        for payload in (
                {"op": "nope", "store": "s", "key": "k"},
                {"op": "put", "store": "bad store", "key": "k", "value": 1},
                {"op": "put", "store": "s", "key": "k\u0000x", "value": 1},
                {"op": "put", "store": "s", "key": "", "value": 1},
                {"op": "batch", "ops": [{"op": "bogus", "store": "s"}]}):
            status, body = self._plugin_storage(
                opener, base, csrf, "chat-demo", payload)
            self.assertEqual(status, 400, (payload, body))
        status, _body = self._plugin_storage(
            opener, base, csrf, "missing-plugin",
            {"op": "get", "store": "s", "key": "k"})
        self.assertEqual(status, 404)


    def test_run_warns_removed_roots(self):
        """根被移除后，下次启动提示其 .trash 不再被扫描。"""
        proc1, _port1 = self._start()
        proc1.terminate()
        proc1.wait(timeout=5)
        _out1, err1 = proc1.communicate()
        self.assertNotIn("已移除的根", err1)
        # 同一个 data dir，只给 root1：root2 应出现在提示里
        proc2, _port2 = self._start("--allow", self.root1, allow=False)
        proc2.terminate()
        proc2.wait(timeout=5)
        _out2, err2 = proc2.communicate()
        self.assertIn("已移除的根", err2)
        self.assertIn(os.path.realpath(self.root2), err2)
        self.assertIn("trash list --root-path", err2)


    def test_health_and_index(self):
        _proc, port = self._start()
        with urllib.request.urlopen("http://127.0.0.1:%d/healthz" % port, timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("Server"), "peekserver")   # 
            payload = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(payload, {"ok": True, "version": ds._PEEK_VERSION})
        opener = self._login(port)
        base = "http://127.0.0.1:%d" % port
        with opener.open(base + "/", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        self.assertIn("window.DS_SERVICE=1", page)
        self.assertIn("window.DS_BASE=''", page)
        self.assertIn("window.DS_ROOT_NAMES=", page)
        self.assertIn("window.DS_ROOT_IDS=", page)
        self.assertNotIn("__ROOT_IDS__", page)
        self.assertIn('id="uploadBtn"', page)          # M4：dock 栏上传入口
        self.assertIn('id="upBox"', page)              # 上传态进度条容器
        self.assertIn('id="upFile"', page)
        self.assertIn('id="acctBtn"', page)
        self.assertIn('id="hiddenToggle"', page)       # filters 眼睛
        self.assertNotIn('id="hidOv"', page)          # 不再有确认层
        self.assertIn("window.DS_SHOW_HIDDEN=0", page)
        # 品牌菜单承接退出登录，确认改为菜单内两步（不再有 logoutOv 弹层）
        self.assertIn('id="logoutForm"', page)
        self.assertIn('id="acctConfirm"', page)
        self.assertIn('id="acctCancel"', page)
        self.assertIn("confirm logout", page)
        self.assertNotIn('id="logoutOv"', page)
        self.assertNotIn('id="logout"', page)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(base + "/nope", timeout=3)
        self.assertEqual(ctx.exception.code, 404)


    def test_authenticated_pages_and_json_disable_caching(self):
        _proc, port = self._start()
        opener = self._login(port)
        base = "http://127.0.0.1:%d" % port
        for path in ("/", "/shares", "/trash", "/hosting"):
            with opener.open(base + path, timeout=3) as resp:
                self.assertEqual(resp.headers.get("Cache-Control"), "no-store", path)


    def test_share_action_rejects_opaque_origin(self):
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]])
        opaque = urllib.request.Request(
            base + share["path"] + "/revoke", data=b"", method="POST",
            headers={"Origin": "null"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._opener().open(opaque, timeout=3)
        self.assertEqual(ctx.exception.code, 403)
        no_origin = urllib.request.Request(
            base + share["path"] + "/revoke", data=b"", method="POST")
        with self._opener().open(no_origin, timeout=3) as resp:
            self.assertEqual(resp.status, 200)


    def test_share_closed_page_static_command_line(self):
        os.makedirs(os.path.join(self.root1, "inbox"))
        for name in ("a.txt", "b.txt"):
            with open(os.path.join(self.root1, name), "w", encoding="utf-8") as fh:
                fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        dir_id = self._dir_ids(self._page(opener, base))[
            os.path.join(self.root1, "inbox")]

        def read_closed(path):
            try:
                with self._opener().open(base + path, timeout=3) as resp:
                    return resp.read().decode("utf-8")
            except urllib.error.HTTPError as exc:
                self.assertEqual(exc.code, 410)
                return exc.read().decode("utf-8")

        send = self._create_share(opener, base, csrf, [keys["a.txt"]])
        status, _body = self._json_call(
            opener, base, "/share/revoke", {"ids": [send["id"]]}, csrf)
        self.assertEqual(status, 200)
        page = read_closed(send["path"])
        self.assertIn("login-form static", page)
        self.assertIn("$ send:", page)
        self.assertIn(">ended<", page)

        send = self._create_share(opener, base, csrf, [keys["b.txt"]])
        os.remove(os.path.join(self.root1, "b.txt"))
        page = read_closed(send["path"])
        self.assertIn("$ send:", page)
        self.assertIn(">unavailable<", page)

        recv = self._create_receive(opener, base, csrf, dir_id)
        status, _body = self._json_call(
            opener, base, "/share/revoke", {"ids": [recv["id"]]}, csrf)
        self.assertEqual(status, 200)
        page = read_closed(recv["path"])
        self.assertIn("$ receive:", page)
        self.assertIn(">ended<", page)


    def test_password_change_invalidates_existing_session(self):
        _proc, port = self._start()
        opener = self._login(port)
        base = "http://127.0.0.1:%d" % port
        info = ds.auth_set_password(self.data, "admin", "new-test-password")
        self.assertGreaterEqual(info["revoked"], 1)
        with opener.open(base + "/", timeout=3) as resp:
            self.assertIn("/login", resp.geturl())


    def test_run_uses_config_file_roots(self):
        """只给 --config、不给 --allow，也能用配置里的 roots 启动。"""
        cfg = os.path.join(self._tmp.name, "config.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"server": {"name": "cfg-home"},
                       "roots": [{"path": self.root1, "name": "r1"},
                                 {"path": self.root2, "name": "r2"}]}, fh)
        with open(os.path.join(self.root1, "from-config.txt"), "w",
                  encoding="utf-8") as fh:
            fh.write("x")
        _proc, port = self._start("--config", cfg, allow=False)
        base = "http://127.0.0.1:%d" % port
        page = self._page(self._login(port), base)
        self.assertIn("from-config.txt", page)
        self.assertIn("window.DS_ROOT_NAMES=", page)
        self.assertIn("<b>cfg-home</b>", page)
        self.assertIn("<title>PeekServer · cfg-home</title>", page)


    def test_service_name_in_header_and_title(self):
        """--name 覆盖顶栏；浏览器标题带实例名；根名仍在 title 悬停里。"""
        _proc, port = self._start("--name", "home")
        base = "http://127.0.0.1:%d" % port
        page = self._page(self._login(port), base)
        self.assertIn("<b>home</b>", page)
        self.assertIn("<title>PeekServer · home</title>", page)
        self.assertRegex(page, r'class="path" title="[^"]+"><b>home</b>')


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


    def test_zip_folder_recurses_and_skips(self):
        """目录递归；跳过隐藏项、软链、.trash；node_modules 正常包含。"""
        folder = os.path.join(self.root1, "folder")
        os.makedirs(os.path.join(folder, "sub"))
        os.makedirs(os.path.join(folder, "node_modules"))
        os.makedirs(os.path.join(folder, ".hidden"))
        os.makedirs(os.path.join(folder, ".trash"))
        for rel, data in (("a.txt", b"A"), ("sub/b.txt", b"B"),
                          ("node_modules/x.js", b"X"), (".secret", b"S"),
                          (".hidden/h.txt", b"H"), (".trash/old.txt", b"T")):
            path = os.path.join(folder, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(data)
        try:
            os.symlink(os.path.join(folder, "a.txt"), os.path.join(folder, "link.txt"))
        except (OSError, NotImplementedError):
            pass
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        did = self._dir_ids(page)[os.path.realpath(folder)]
        with self._zip_form(opener, base, csrf, dirs=[did]) as resp:
            self.assertEqual(resp.headers.get("Content-Type"), "application/zip")
            body = resp.read()
        names = set(zipfile.ZipFile(io.BytesIO(body)).namelist())
        self.assertIn("folder/a.txt", names)
        self.assertIn("folder/sub/b.txt", names)
        self.assertIn("folder/node_modules/x.js", names)
        self.assertFalse(any(".hidden" in n or ".secret" in n or ".trash" in n for n in names))
        self.assertNotIn("folder/link.txt", names)


    def test_zip_empty_folder_and_plan(self):
        """空目录在 plan 里 files=0/dirs=1，实际 zip 写入 `empty/` 条目。"""
        empty = os.path.join(self.root1, "empty")
        os.makedirs(empty)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        did = self._dir_ids(page)[os.path.realpath(empty)]
        plan = self._zip_plan(opener, base, csrf, dirs=[did])
        self.assertTrue(plan["success"], plan)
        self.assertEqual(plan["files"], 0)
        self.assertEqual(plan["dirs"], 1)
        self.assertFalse(plan["warn"])
        self.assertTrue(plan["plan"])
        with self._zip_form(opener, base, csrf, pid=plan["plan"]) as resp:
            body = resp.read()
        z = zipfile.ZipFile(io.BytesIO(body))
        self.assertEqual(z.namelist(), ["empty/"])
        # plan 一次性：同一 pid 第二次必须 410；伪造 pid 也 410。
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._zip_form(opener, base, csrf, pid=plan["plan"])
        self.assertEqual(ctx.exception.code, 410)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._zip_form(opener, base, csrf, pid="nope")
        self.assertEqual(ctx.exception.code, 410)


    def test_zip_plan_requires_csrf(self):
        """plan 也是写门禁后的接口，缺 CSRF 必须 403。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        req = urllib.request.Request(
            base + "/zip?plan=1", data=b'{"files":[],"dirs":[]}', method="POST",
            headers={"Content-Type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=5)
        self.assertEqual(ctx.exception.code, 403)


    def test_folder_zip_ui_contract(self):
        """页面有打包状态条，选中目录也会显示 download。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        page = self._page(self._login(port), base)
        self.assertIn('id="zipBox"', page)
        self.assertIn('id="zipDl"', page)
        self.assertIn("ZIP.busy", page)
        self.assertIn("nf>=2||nd>0", page)
        self.assertIn("/zip?plan=1", page)


    def test_preview_route_html_svg_and_assets(self):
        """/pv 以 inline + sandbox CSP 提供 HTML/SVG，相对资产可解析。"""
        html = ("<!doctype html><html><body><h1>hi</h1>"
                "<img src=\"pic.png\"><script>document.title='x'</script></body></html>")
        with open(os.path.join(self.root1, "page.html"), "w", encoding="utf-8") as fh:
            fh.write(html)
        with open(os.path.join(self.root1, "pic.png"), "wb") as fh:
            fh.write(b"\x89PNG\r\n\x1a\n" + b"x" * 32)
        with open(os.path.join(self.root1, "icon.svg"), "w", encoding="utf-8") as fh:
            fh.write("<svg xmlns=\"http://www.w3.org/2000/svg\"><rect width=\"2\" height=\"2\"/></svg>")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        files = self._files(self._page(opener, base))
        pv_page = files["page.html"]["pv"]
        pv_svg = files["icon.svg"]["pv"]
        pv_dir = pv_page.rsplit("/", 1)[0]
        with opener.open(base + pv_page + "?v=1", timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("text/html", resp.headers.get("Content-Type", ""))
            self.assertEqual(resp.headers.get("Content-Disposition"), "inline")
            csp = resp.headers.get("Content-Security-Policy", "")
            self.assertIn("sandbox allow-scripts", csp)
            self.assertNotIn("allow-same-origin", csp)
            self.assertIn("connect-src 'none'", csp)
            self.assertNotIn("X-Frame-Options", resp.headers)   # /pv 要被 iframe 嵌入
            self.assertIn("<h1>hi</h1>", resp.read().decode("utf-8"))
        with opener.open(base + pv_dir + "/pic.png", timeout=3) as resp:
            self.assertEqual(resp.headers.get("Content-Type"), "image/png")
            self.assertEqual(resp.headers.get("Content-Disposition"), "inline")
        with opener.open(base + pv_svg, timeout=3) as resp:
            self.assertEqual(resp.headers.get("Content-Type"), "image/svg+xml")
            self.assertIn("sandbox allow-scripts",
                          resp.headers.get("Content-Security-Policy", ""))


    def test_preview_online_tokens_and_csp(self):
        """pv/pvn 双签名 token；联网版放开子资源与 connect-src，改 net 位即 404。"""
        with open(os.path.join(self.root1, "tool.html"), "w", encoding="utf-8") as fh:
            fh.write("<html><body>tool</body></html>")
        with open(os.path.join(self.root1, "icon.svg"), "w", encoding="utf-8") as fh:
            fh.write("<svg xmlns=\"http://www.w3.org/2000/svg\"><rect width=\"2\" height=\"2\"/></svg>")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        files = self._files(self._page(opener, base))
        ent = files["tool.html"]
        self.assertIn("pv", ent)
        self.assertIn("pvn", ent)
        self.assertNotIn("pvn", files["icon.svg"])      # SVG 走 img，不签发联网版
        anon = self._opener()
        with anon.open(base + ent["pv"], timeout=3) as resp:
            off = resp.headers.get("Content-Security-Policy", "")
            self.assertEqual(resp.status, 200)
        with anon.open(base + ent["pvn"], timeout=3) as resp:
            on = resp.headers.get("Content-Security-Policy", "")
            self.assertEqual(resp.status, 200)
        self.assertIn("sandbox allow-scripts", off)
        self.assertNotIn("allow-same-origin", off)
        self.assertIn("connect-src 'none'", off)
        self.assertIn("sandbox allow-scripts", on)
        self.assertNotIn("allow-same-origin", on)
        self.assertIn("connect-src 'self' https: http: ws: wss:", on)
        self.assertIn("script-src 'self' 'unsafe-inline' https: http:", on)
        for keep in ("frame-src 'none'", "object-src 'none'", "base-uri 'none'",
                     "form-action 'none'"):
            self.assertIn(keep, on)                     # 表单/嵌套 frame/跳转仍关闭
        # 篡改 net 位 → 签名不匹配，404（0.41.1 起 token 为 exp.flag.rel_b64.sig）
        parts = ent["pvn"].split("/")
        exp, flag, rel_s, sig = parts[2].split(".")
        bad = "/pv/%s.%s.%s.%s/%s" % (exp, "0" if flag == "1" else "1", rel_s, sig,
                                      "/".join(parts[3:]))
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(base + bad, timeout=3)
        self.assertEqual(ctx.exception.code, 404)


    def test_preview_tool_css(self):
        """__peek.css 提供 tokens + 系统深色，且对 opaque-origin iframe 可加载。"""
        with open(os.path.join(self.root1, "tool.html"), "w", encoding="utf-8") as fh:
            fh.write("<html>tool</html>")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        pv = self._files(self._page(opener, base))["tool.html"]["pv"]
        url = base + pv.rsplit("/", 1)[0] + "/__peek.css"
        anon = self._opener()
        with anon.open(url, timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("text/css", resp.headers.get("Content-Type", ""))
            self.assertEqual(resp.headers.get("Cross-Origin-Resource-Policy"),
                             "cross-origin")
            self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
            css = resp.read().decode("utf-8")
        self.assertIn("--color-accent", css)
        self.assertIn("--color-surface-muted", css)
        self.assertIn("prefers-color-scheme: dark", css)
        self.assertIn("--font-mono", css)
        self.assertIn("--font-cjk", css)                       # self.assertIn('"PingFang SC"', css)
        self.assertIn('"Microsoft YaHei UI"', css)
        self.assertNotIn("Fusion Pixel", css)


    def test_preview_route_signed_token_and_whitelist(self):
        """/pv 用短 TTL 签名 token（iframe 无 cookie）；未知/穿越/软链 404。"""
        with open(os.path.join(self.root1, "page.html"), "w", encoding="utf-8") as fh:
            fh.write("<html>hi</html>")
        outside = os.path.join(self._tmp.name, "outside.html")
        with open(outside, "w", encoding="utf-8") as fh:
            fh.write("<html>outside</html>")
        try:
            os.symlink(outside, os.path.join(self.root1, "link.html"))
        except (OSError, NotImplementedError):
            pass
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        pv = self._files(self._page(opener, base))["page.html"]["pv"]
        # token 本身就是只读 capability：不带 session 也能取（沙箱 iframe 没有 cookie）。
        anon = self._opener()
        with anon.open(base + pv, timeout=3) as resp:
            self.assertEqual(resp.status, 200)
        # 没有 token、token 跨根、路径穿越、未登记软链都 404。
        token = pv.split("/")[2]
        for path in ("/pv/r1/page.html", "/pv/%s/r2/page.html" % token,
                     "/pv/%s/r1/%%2e%%2e/outside.html" % token,
                     "/pv/%s/r1/link.html" % token):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                anon.open(base + path, timeout=3)
            self.assertEqual(ctx.exception.code, 404, path)


    def test_multi_root_root_tree_contract(self):
        """多根时根作为 DIR 树节点；/ls/<root_id> 可进入；顶层写操作收口。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        root_ids = self._root_ids(page)
        self.assertEqual(len(root_ids), 2)
        for rid in root_ids.values():
            with opener.open(base + "/ls/" + rid, timeout=3) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(data.get("success"), data)
        self.assertIn("function syncRootRec", page)
        self.assertIn("select a root in DIR", page)
        self.assertIn("syncRootRec(r)", page)


    def test_ls_keys_are_unique_across_roots(self):
        """不同根下的同名文件不得拿到同一个白名单 key。"""
        for root in (self.root1, self.root2):
            os.makedirs(os.path.join(root, "csv"), exist_ok=True)
            with open(os.path.join(root, "csv", "a.csv"), "w", encoding="utf-8") as fh:
                fh.write("x\n")
        with open(os.path.join(self.root2, "csv", "b.csv"), "w", encoding="utf-8") as fh:
            fh.write("y\n")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        keys = []
        for root, rid in self._root_ids(page).items():
            with opener.open(base + "/ls/" + rid, timeout=3) as resp:
                listing = json.loads(resp.read().decode("utf-8"))
            csv_dir = next(d for d in listing["dirs"] if d["name"] == "csv")
            with opener.open(base + "/ls/" + csv_dir["id"], timeout=3) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            for entry in data["files"]:
                keys.append(entry["k"])
                self.assertEqual(entry["dir"], os.path.join(root, "csv"))
        self.assertEqual(len(keys), 3)
        self.assertEqual(len(set(keys)), 3, keys)


    def test_html_preview_ui_contract(self):
        """灯箱默认沙箱渲染；< > 编辑时禁用不隐藏；无新图标。"""
        with open(os.path.join(self.root1, "page.html"), "w", encoding="utf-8") as fh:
            fh.write("<html>hi</html>")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        page = self._page(self._login(port), base)
        files = self._files(page)
        self.assertIn("pv", files["page.html"])
        self.assertIn("/pv/", files["page.html"]["pv"])
        self.assertIn("/r1/page.html", files["page.html"]["pv"])
        self.assertIn('fr.setAttribute("sandbox","allow-scripts")', page)
        self.assertIn("_lbPvUrl", page)
        self.assertIn('_pvFreeze(true)', page)
        self.assertNotIn('$("lbPrev").hidden=true', page)


    def test_marks_routes_are_gone(self):
        """服务模式同样不再提供 marks 三条路由（带 CSRF 走完写入门禁后应 404）。"""
        _proc, port = self._start()
        opener = self._login(port)
        base = "http://127.0.0.1:%d" % port
        with opener.open(base + "/", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(base + "/marks", timeout=3)
        self.assertEqual(ctx.exception.code, 404)
        for path in ("/mark", "/clear"):
            req = urllib.request.Request(base + path, data=b"{}", method="POST",
                                         headers={"Content-Type": "application/json",
                                                  "Origin": base,
                                                  "X-CSRF-Token": csrf})
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                opener.open(req, timeout=3)
            self.assertEqual(ctx.exception.code, 404)


    def test_hidden_files_toggle(self):
        """默认不发布隐藏项；开启后列表/下载/懒展开可用，关闭后 URL 404。"""
        root = self.root1
        with open(os.path.join(root, ".env"), "w", encoding="utf-8") as f:
            f.write("secret")
        os.makedirs(os.path.join(root, ".secret"))
        with open(os.path.join(root, ".secret", "inner.txt"), "w", encoding="utf-8") as f:
            f.write("inner")
        os.makedirs(os.path.join(root, ".trash"), exist_ok=True)
        _proc, port = self._start()
        opener = self._login(port)
        base = "http://127.0.0.1:%d" % port

        def page():
            with opener.open(base + "/", timeout=3) as resp:
                return resp.read().decode("utf-8")

        body = page()

        def files_of(html):
            return json.loads(re.search(r"window\.DS_FILES=(\[[^\n]*\]);", html).group(1))

        def dirs_of(html):
            return json.loads(re.search(r"window\.DS_DIRS=(\[[^\n]*\]);", html).group(1))

        self.assertNotIn(".env", [x["n"] for x in files_of(body)])
        self.assertNotIn(".secret", [d.get("name") for d in dirs_of(body)])
        self.assertNotIn(".trash", [d.get("name") for d in dirs_of(body)])
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", body).group(1)
        headers = {"Content-Type": "application/json", "Origin": base,
                   "X-CSRF-Token": csrf}

        def toggle(show):
            req = urllib.request.Request(base + "/hidden",
                                         data=json.dumps({"show": show}).encode("utf-8"),
                                         method="POST", headers=headers)
            with opener.open(req, timeout=3) as resp:
                return json.loads(resp.read().decode("utf-8"))

        self.assertTrue(toggle(True)["show_hidden"])
        body = page()
        self.assertIn("window.DS_SHOW_HIDDEN=1", body)
        rows = files_of(body)
        self.assertIn(".env", [x["n"] for x in rows])
        dirs = dirs_of(body)
        self.assertIn(".secret", [d.get("name") for d in dirs])
        env = next(x for x in rows if x["n"] == ".env")
        with opener.open(base + env["d"], timeout=3) as resp:
            self.assertEqual(resp.read(), b"secret")
        self.assertNotIn(".trash", [d.get("name") for d in dirs])
        secret = next(d for d in dirs if d.get("name") == ".secret")
        with opener.open(base + "/ls/" + secret["id"], timeout=3) as resp:
            self.assertTrue(json.loads(resp.read().decode("utf-8"))["success"])

        self.assertFalse(toggle(False)["show_hidden"])
        body = page()
        self.assertIn("window.DS_SHOW_HIDDEN=0", body)
        self.assertNotIn(".env", [x["n"] for x in files_of(body)])
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(base + env["d"], timeout=3)
        self.assertEqual(ctx.exception.code, 404)

        # 无 CSRF 的切换请求被拒
        req = urllib.request.Request(base + "/hidden",
                                     data=b'{"show":true}', method="POST",
                                     headers={"Content-Type": "application/json", "Origin": base})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=3)
        self.assertEqual(ctx.exception.code, 403)


    def test_disk_images_are_download_only(self):
        """iso/img 归 disk、走 /dl/ 且带 dl:1；SVG 归 img 但仍强制下载。"""
        with open(os.path.join(self.root1, "光盘.iso"), "wb") as f:
            f.write(b"\x00" + b"CD001")
        with open(os.path.join(self.root1, "软盘.img"), "wb") as f:
            f.write(b"\x00" * 64)
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
        with open(os.path.join(self.root1, "图.svg"), "wb") as f:
            f.write(svg)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        with opener.open(base + "/", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        files = json.loads(re.search(r"window\.DS_FILES=(.*?);\nwindow\.DS_ROOTS=",
                                     page, re.S).group(1))
        by_name = {item["n"]: item for item in files}
        for name, typ in (("光盘.iso", "disk"), ("软盘.img", "disk"), ("图.svg", "img")):
            item = by_name[name]
            self.assertEqual(item["t"], typ)
            self.assertEqual(item.get("dl"), 1)
            self.assertTrue(item["u"].startswith("/dl/"), item["u"])
            with opener.open(base + item["u"], timeout=3) as resp:
                self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))
                self.assertEqual(resp.read(), svg if name.endswith(".svg") else
                                 open(os.path.join(self.root1, name), "rb").read())


    def test_read_only_browse_and_download(self):
        with open(os.path.join(self.root1, "hello.txt"), "w", encoding="utf-8") as f:
            f.write("hello")
        with open(os.path.join(self.root1, "page.html"), "w", encoding="utf-8") as f:
            f.write("<html><body>page</body></html>")
        sub = os.path.join(self.root1, "sub")
        os.makedirs(sub)
        with open(os.path.join(sub, "child.txt"), "w", encoding="utf-8") as f:
            f.write("child")
        with open(os.path.join(self.root2, "media.txt"), "w", encoding="utf-8") as f:
            f.write("media")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        with opener.open(base + "/", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        files = json.loads(re.search(r"window\.DS_FILES=(.*?);\nwindow\.DS_ROOTS=",
                                     page, re.S).group(1))
        by_name = {item["n"]: item for item in files}
        self.assertEqual(set(by_name), {"hello.txt", "page.html", "media.txt"})
        self.assertIn("/f/", by_name["hello.txt"]["u"])
        self.assertIn("/dl/", by_name["page.html"]["u"])
        self.assertEqual(by_name["page.html"]["t"], "html")
        self.assertEqual(by_name["page.html"].get("dl"), 1)
        self.assertEqual(by_name["hello.txt"].get("rn"), 1)   # 可写根
        self.assertEqual(by_name["page.html"].get("rn"), 1)
        with opener.open(base + by_name["hello.txt"]["u"], timeout=3) as resp:
            self.assertEqual(resp.read(), b"hello")
        with opener.open(base + by_name["page.html"]["d"], timeout=3) as resp:
            self.assertEqual(resp.headers.get("Content-Type"), "text/html; charset=utf-8")
            self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))
            self.assertEqual(resp.read(), b"<html><body>page</body></html>")
        dirs = json.loads(re.search(r"window\.DS_DIRS=(.*?);\nwindow\.DS_TOKEN=",
                                     page, re.S).group(1))
        sub_rec = next(item for item in dirs if item["name"] == "sub")
        with opener.open(base + "/ls/" + sub_rec["id"], timeout=3) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        self.assertEqual([item["n"] for item in payload["files"]], ["child.txt"])
        self.assertEqual(payload["files"][0].get("rn"), 1)   # /ls 同口径


    def test_login_page_and_session(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._opener()
        with opener.open(base + "/login", timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            page = resp.read().decode("utf-8")
        self.assertIn("peekserver@local:~/$ <b>login</b>", page)
        self.assertIn('name="password"', page)
        self.assertIn('name="csrf"', page)
        self.assertNotIn('name="username"', page)         # 密码-only，不暴露用户名
        self.assertIn("登录后访问允许根目录", page)
        self.assertIn("login-ovl", page)
        self.assertIn("login-key", page)
        self.assertRegex(page, r"\.login-key\{[^}]*display:inline-flex")
        self.assertIn('data-wait="0"', page)
        self.assertIn("可以重试了", page)                 # 429 倒计时脚本
        self.assertNotIn("shareCodeFrom", page)           # 提取码已删除
        self.assertIn("v%s" % ds._PEEK_VERSION, page)
        self.assertIn('rel="icon"', page)                # 登录页 favicon
        self.assertIn("html, body{", page)               # 登录页自带 reset
        self.assertIn("margin:0;", page)
        # 遮罩提示水平/垂直居中；窗口高度对齐设计稿
        self.assertRegex(page, r"\.login-ovl\{[^}]*align-items:center")
        self.assertIn("min-height:180px", page)
        # 登录顶栏与主壳同 token；三色点改为品牌方块
        self.assertIn("height:var(--topbar-h);", page)
        self.assertIn("padding:0 var(--space-3);", page)
        self.assertIn(".login-logo{", page)
        self.assertIn('class="login-logo"', page)          # 叶片品牌标记
        self.assertIn('data-brand="leaf"', page)
        self.assertIn('viewBox="249 40 500 920"', page)
        self.assertIn("fill:var(--color-accent)", page)
        self.assertNotIn(".login-dot", page)
        # 密码命令行与 `.cmd` 同尺寸（38px / surface / text-md）
        self.assertRegex(page, r"\.login-cmd\{[^}]*height:var\(--cmdbar-h\)")
        self.assertRegex(page, r"\.login-cmd\{[^}]*background:var\(--color-surface\)")
        self.assertRegex(page, r"\.login-p\{[^}]*font-size:var\(--text-md\)")
        self.assertNotIn("返回文件列表", page)            # 登录页不再提供返回链接
        # 主题按钮改为线稿 SVG（不再是字体字形）；红黄绿点距收到 13px
        self.assertNotIn("◐", page)
        self.assertIn("M12 4v16", page)
        self.assertNotIn("__VERSION__", page)
        opener = self._login(port)
        with opener.open(base + "/", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        self.assertIn("window.DS_CSRF='", page)
        self.assertIn("window.DS_USER='admin'", page)


    def test_login_ignores_username_and_locks_after_failures(self):
        """密码-only（忽略表单用户名）；5 次失败锁定，CLI 解锁后可再登录。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._opener()
        with opener.open(base + "/login", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        data = urllib.parse.urlencode({
            "csrf": csrf, "username": "not-admin", "password": "test-password", "next": "/",
        }).encode("utf-8")
        req = urllib.request.Request(base + "/login", data=data, method="POST")
        with opener.open(req, timeout=3) as resp:
            self.assertIn("window.DS_SERVICE=1", resp.read().decode("utf-8"))

        opener = self._opener()
        with opener.open(base + "/login", timeout=3) as resp:
            csrf = re.search(r'name="csrf" value="([^"]+)"',
                             resp.read().decode("utf-8")).group(1)
        codes = []
        last_page = ""
        for _ in range(5):
            data = urllib.parse.urlencode({
                "csrf": csrf, "username": "whatever",
                "password": "wrong-password", "next": "/",
            }).encode("utf-8")
            req = urllib.request.Request(base + "/login", data=data, method="POST")
            with opener.open(req, timeout=3) as resp:
                self.assertEqual(resp.status, 200)      # 303 已跟随到 GET /login
                codes.append(resp.status)
                last_page = resp.read().decode("utf-8")
        self.assertEqual(codes, [200, 200, 200, 200, 200])
        self.assertIn('data-wait="900"', last_page)      # GET 页据此倒计时
        self.assertIn("尝试次数过多", last_page)
        data = urllib.parse.urlencode({
            "csrf": csrf, "username": "admin",
            "password": "test-password", "next": "/",
        }).encode("utf-8")
        req = urllib.request.Request(base + "/login", data=data, method="POST")
        with opener.open(req, timeout=3) as resp:        # 锁定期仍是 303 -> GET
            self.assertIn("尝试次数过多", resp.read().decode("utf-8"))
        ds.auth_unlock(self.data, "admin")
        self._login(port)


    def test_login_concurrent_failures_are_atomic(self):
        """同 IP 并发错误口令只允许 max_failures 次进入验密并锁定。

        缺陷态：判锁/验密/记账不在同一 per-IP 临界区，12 个并发都通过判锁后各自
        scrypt 验密并记账，`auth_ip_state.failures` 被放大到 12，5 次/15 分钟失效。
        这里用 12 个独立连接（显式 Cookie 头，不共享 opener 的 cookie jar——否则
        cookie 竞态会掩盖问题）并读 303 的 flash/Retry-After 分类，再直读 sqlite。
        """
        _proc, port = self._start()
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("GET", "/login")
            resp = conn.getresponse()
            page = resp.read().decode("utf-8")
            csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
            cookie = None
            for name, value in resp.getheaders():
                if (name.lower() == "set-cookie"
                        and value.startswith("peekserver_login_csrf=")):
                    cookie = value.split(";", 1)[0]
        finally:
            conn.close()
        self.assertIsNotNone(cookie, "GET /login 应种下 csrf cookie")
        self.assertIn(csrf, cookie)

        body = urllib.parse.urlencode({
            "csrf": csrf, "password": "wrong-password", "next": "/",
        }).encode("utf-8")

        def _attempt(_index):
            # 每线程独立连接：只带显式 Cookie 头，不共享 opener/cookie jar。
            client = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
            try:
                client.request("POST", "/login", body=body, headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Cookie": cookie,
                })
                response = client.getresponse()
                response.read()
                flash = ""
                for name, value in response.getheaders():
                    if (name.lower() == "set-cookie"
                            and value.startswith("peekserver_login_flash=")):
                        flash = value.split(";", 1)[0].split("=", 1)[1]
                return (response.status, flash,
                        response.getheader("Retry-After"))
            finally:
                client.close()

        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(_attempt, range(12)))

        self.assertEqual([item[0] for item in results], [303] * 12, results)
        bad = [item for item in results if item[1] == "bad"]
        locked = [item for item in results if item[1].startswith("locked.")]
        self.assertEqual(len(bad) + len(locked), 12, results)
        self.assertGreaterEqual(len(locked), 1, results)   # 到达阈值后必须已锁定
        self.assertLessEqual(len(bad), 5, results)
        for _status, _flash, retry_after in locked:
            self.assertGreater(int(retry_after or 0), 0)
        # 缺陷态（旧行为）这里会读到 12：全部并发都进入验密并各自记账。
        db = sqlite3.connect(os.path.join(self.data, "peekserver.sqlite3"))
        db.row_factory = sqlite3.Row
        try:
            ip_row = db.execute(
                "SELECT failures FROM auth_ip_state WHERE username=? AND ip_key=?",
                ("admin", ds._auth_ip_key("127.0.0.1"))).fetchone()
            global_row = db.execute(
                "SELECT failures FROM auth_state WHERE username=?",
                ("admin",)).fetchone()
        finally:
            db.close()
        self.assertEqual(ip_row["failures"], 5, "同 IP 计数必须恰好到阈值")
        self.assertEqual(global_row["failures"], 1,
                         "全局计数只在来源首次失败时推进一次")
        # 锁定期间正确口令仍被拒绝（303 + locked flash / Retry-After）。
        client = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            client.request("POST", "/login", body=urllib.parse.urlencode({
                "csrf": csrf, "password": "test-password", "next": "/",
            }).encode("utf-8"), headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Cookie": cookie,
            })
            response = client.getresponse()
            response.read()
            flash = ""
            for name, value in response.getheaders():
                if (name.lower() == "set-cookie"
                        and value.startswith("peekserver_login_flash=")):
                    flash = value.split(";", 1)[0].split("=", 1)[1]
            self.assertEqual(response.status, 303)
            self.assertTrue(flash.startswith("locked."), flash)
            self.assertGreater(int(response.getheader("Retry-After")), 0)
        finally:
            client.close()
        # user unlock 后同 IP 可用正确口令登录（计数清理未破坏登录链路）。
        ds.auth_unlock(self.data, "admin")
        self._login(port)


    def test_login_single_ip_does_not_advance_global(self):
        """单 IP 连续失败只锁该 IP，不推进全局计数（堵匿名锁管理员）。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._opener_no_redirect()      # 断言 303 + Retry-After
        with opener.open(base + "/login", timeout=3) as resp:
            csrf = re.search(r'name="csrf" value="([^"]+)"',
                             resp.read().decode("utf-8")).group(1)
        codes = []
        last = None
        for _ in range(5):
            data = urllib.parse.urlencode({
                "csrf": csrf, "username": "whatever",
                "password": "wrong-password", "next": "/",
            }).encode("utf-8")
            req = urllib.request.Request(base + "/login", data=data, method="POST")
            try:
                opener.open(req, timeout=3)
            except urllib.error.HTTPError as exc:
                codes.append(exc.code)
                last = exc
        self.assertEqual(codes, [303, 303, 303, 303, 303])
        self.assertEqual(last.headers.get("Retry-After"), "900")
        # 全局计数只被推进 1 次（来源首次失败），没有触发 15m 全局锁。
        self.assertEqual(ds._auth_lock_status(self.data, "admin"), 0)
        ip_key = ds._auth_ip_key("127.0.0.1")
        self.assertGreater(ds._auth_ip_lock_left(self.data, "admin", ip_key), 0)
        # user unlock 同时清掉来源 IP 状态，随后同一 IP 可正常登录。
        ds.auth_unlock(self.data, "admin")
        self.assertEqual(ds._auth_ip_lock_left(self.data, "admin", ip_key), 0)
        self._login(port)


    def test_login_distinct_ips_trigger_global_lock(self):
        """全局计数按来源 IP 首次失败推进；5 个来源各 1 次触发 15m 全局锁。"""
        cfg = os.path.join(self._tmp.name, "trusted.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"server": {"trusted_proxies": ["127.0.0.1/32"]}}, fh)
        _proc, port = self._start("--config", cfg)
        base = "http://127.0.0.1:%d" % port
        opener = self._opener_no_redirect()      # 断言 303
        with opener.open(base + "/login", timeout=3) as resp:
            csrf = re.search(r'name="csrf" value="([^"]+)"',
                             resp.read().decode("utf-8")).group(1)
        codes = []
        for i in range(5):
            data = urllib.parse.urlencode({
                "csrf": csrf, "password": "wrong-password", "next": "/",
            }).encode("utf-8")
            req = urllib.request.Request(
                base + "/login", data=data, method="POST",
                headers={"X-Forwarded-For": "198.51.100.%d" % (i + 1)})
            try:
                opener.open(req, timeout=3)
            except urllib.error.HTTPError as exc:
                codes.append(exc.code)
        self.assertEqual(codes, [303, 303, 303, 303, 303])
        self.assertGreater(ds._auth_lock_status(self.data, "admin"), 0)


    def test_login_lock_audit_is_throttled(self):
        """锁定期连续 POST 只写一条 login_locked 审计，避免被匿名刷日志。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._opener()
        with opener.open(base + "/login", timeout=3) as resp:
            csrf = re.search(r'name="csrf" value="([^"]+)"',
                             resp.read().decode("utf-8")).group(1)
        for _ in range(8):
            data = urllib.parse.urlencode({
                "csrf": csrf, "password": "wrong-password", "next": "/",
            }).encode("utf-8")
            req = urllib.request.Request(base + "/login", data=data, method="POST")
            try:
                with opener.open(req, timeout=3):
                    pass
            except urllib.error.HTTPError:
                pass
        with open(ds._peekserver_audit_path(self.data), encoding="utf-8") as fh:
            events = [json.loads(line)["event"] for line in fh if line.strip()]
        self.assertEqual(events.count("login_locked"), 1)


    def test_page_csp_nonce_and_frame_guard(self):
        """登录页/主壳带 per-response nonce CSP + XFO DENY。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        nonces = []
        for _ in range(2):
            with urllib.request.urlopen(base + "/login", timeout=3) as resp:
                page = resp.read().decode("utf-8")
                csp = resp.headers.get("Content-Security-Policy", "")
                self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
            self.assertIn("script-src 'nonce-", csp)
            self.assertIn("frame-ancestors 'none'", csp)
            self.assertNotIn("script-src 'unsafe-inline'", csp)
            m = re.search(r'<script nonce="([a-f0-9]+)"', page)
            self.assertIsNotNone(m)
            self.assertIn("nonce-%s" % m.group(1), csp)
            self.assertNotIn("__CSP_NONCE__", page)
            nonces.append(m.group(1))
        self.assertNotEqual(nonces[0], nonces[1])       # nonce 必须每响应不同

        opener = self._login(port)
        with opener.open(base + "/", timeout=3) as resp:
            page = resp.read().decode("utf-8")
            csp = resp.headers.get("Content-Security-Policy", "")
            self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertIn("frame-src 'self'", csp)          # /pv 预览 iframe 仍需可用
        self.assertIn("img-src 'self' data:", csp)
        self.assertNotIn("https:", csp)                 # 外链图片被 CSP 挡住
        m = re.search(r'<script nonce="([a-f0-9]+)"', page)
        self.assertIsNotNone(m)
        self.assertIn("nonce-%s" % m.group(1), csp)
        self.assertNotIn("__CSP_NONCE__", page)


    def test_healthz_public_hides_version(self):
        """公网来源只回 ok；回环保留 version；Server 不暴露 Python 版本。"""
        cfg = os.path.join(self._tmp.name, "healthz.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"server": {"trusted_proxies": ["127.0.0.1/32"]}}, fh)
        _proc, port = self._start("--config", cfg)
        base = "http://127.0.0.1:%d" % port
        with urllib.request.urlopen(base + "/healthz", timeout=3) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(payload, {"ok": True, "version": ds._PEEK_VERSION})
            self.assertEqual(resp.headers.get("Server"), "peekserver")
        req = urllib.request.Request(base + "/healthz",
                                     headers={"X-Forwarded-For": "198.51.100.7"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(payload, {"ok": True})
            self.assertEqual(resp.headers.get("Server"), "peekserver")


    def test_unauthenticated_redirects_to_login(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        no_redirect = urllib.request.build_opener(_NoRedirect)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            no_redirect.open(base + "/", timeout=3)
        self.assertEqual(ctx.exception.code, 303)
        self.assertEqual(ctx.exception.headers.get("Location"), "/login?next=/")


    def test_wrong_password_is_rejected(self):
        """失败走 303（PRG）+ 一次性 flash；GET 落实 ?next=。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._opener_no_redirect()
        with opener.open(base + "/login", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        data = urllib.parse.urlencode({
            "csrf": csrf, "username": "admin", "password": "wrong-password",
            "next": "/trash",
        }).encode("utf-8")
        req = urllib.request.Request(base + "/login", data=data, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=3)
        self.assertEqual(ctx.exception.code, 303)
        self.assertEqual(ctx.exception.headers.get("Location"), "/login?next=/trash")
        cookies = ctx.exception.headers.get_all("Set-Cookie") or []
        self.assertTrue(any(c.startswith("peekserver_login_flash=bad") for c in cookies))
        with opener.open(base + "/login?next=/trash", timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            page = resp.read().decode("utf-8")
        self.assertIn('name="next" value="/trash"', page)
        self.assertNotIn("window.DS_SERVICE=1", page)


    def test_login_error_hint_is_one_shot(self):
        """错误提示由一次性 cookie 送到 GET；刷新（再 GET）即恢复默认。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._opener()
        with opener.open(base + "/login", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        data = urllib.parse.urlencode({
            "csrf": csrf, "password": "wrong-password", "next": "/",
        }).encode("utf-8")
        req = urllib.request.Request(base + "/login", data=data, method="POST")
        with opener.open(req, timeout=3) as resp:
            self.assertEqual(resp.status, 200)      # 303 已跟随到 GET
            page = resp.read().decode("utf-8")
        self.assertIn("密码错误", page)
        self.assertIn("login-hint error", page)
        with opener.open(base + "/login", timeout=3) as resp:   # 模拟刷新 / F5
            page = resp.read().decode("utf-8")
        self.assertNotIn("密码错误", page)
        self.assertIn("登录后访问允许根目录", page)


    def test_login_stale_csrf_is_retryable(self):
        """CSRF 过期 → 303 回登录页，重发 token 并把提示带到 GET。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        data = urllib.parse.urlencode({
            "csrf": "stale-token", "username": "admin",
            "password": "test-password", "next": "/",
        }).encode("utf-8")
        opener = self._opener_no_redirect()
        req = urllib.request.Request(base + "/login", data=data, method="POST",
                                     headers={"Origin": base})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=3)
        self.assertEqual(ctx.exception.code, 303)
        self.assertEqual(ctx.exception.headers.get("Location"), "/login")
        cookies = ctx.exception.headers.get_all("Set-Cookie") or []
        self.assertTrue(any(c.startswith("peekserver_login_csrf=") for c in cookies))
        self.assertTrue(any(c.startswith("peekserver_login_flash=csrf") for c in cookies))
        # 正常浏览器（跟随 303）看到的是带提示的登录页
        browser = self._opener()
        with browser.open(urllib.request.Request(
                base + "/login", data=data, method="POST",
                headers={"Origin": base}), timeout=3) as resp:
            page = resp.read().decode("utf-8")
        self.assertIn("登录页已过期或浏览器未保存 Cookie", page)


    def test_login_null_origin_is_accepted(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._opener()
        with opener.open(base + "/login", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        data = urllib.parse.urlencode({
            "csrf": csrf, "username": "admin",
            "password": "test-password", "next": "/",
        }).encode("utf-8")
        req = urllib.request.Request(base + "/login", data=data, method="POST",
                                     headers={"Origin": "null"})
        with opener.open(req, timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("window.DS_SERVICE=1", resp.read().decode("utf-8"))


    def test_service_hides_protected_data_dir(self):
        """服务自身数据目录即使 show_hidden 也不发布/不写。"""
        root = os.path.realpath(self.root1)
        inside = os.path.join(root, "svcdata")
        os.makedirs(inside)
        with open(os.path.join(inside, "peekserver.sqlite3"), "w",
                  encoding="utf-8") as fh:
            fh.write("x")
        st = ds._service_state([{"path": root, "name": "files"}], show_hidden=True,
                               protected_paths=[inside])
        names = [rec["name"] for rec in st["dirs"].get(root, [])]
        self.assertNotIn("svcdata", names)
        self.assertFalse(any(p.startswith(inside + os.sep)
                             for p in st["files"].values()))
        with self.assertRaises(ds._FsError) as ctx:
            ds._fs_write_guard(st, os.path.join(inside, "peekserver.sqlite3"))
        self.assertEqual(ctx.exception.status, 403)
        st["dir_paths"]["dx"] = inside
        with self.assertRaises(ds._UploadError) as ctx2:
            ds._upload_target_dir(st, "dx")
        self.assertEqual(ctx2.exception.status, 403)


    def test_service_page_hides_protected_data_dir_after_show_hidden(self):
        """登录后开 show_hidden 也看不到服务自身目录（页面级）。"""
        inside = os.path.join(self.root1, "svcdata")
        _proc, port = self._start(data=inside)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        self.assertNotIn("svcdata", page)
        csrf = self._csrf(opener, base)
        status, body = self._api(opener, base, "/hidden", {"show": True}, csrf)
        self.assertEqual(status, 200, body)
        page = self._page(opener, base)
        self.assertNotIn("svcdata", page)
        self.assertNotIn("peekserver.sqlite3", page)


    def test_bounded_http_server_rejects_over_limit(self):
        """连接槽满时直接 503，不再无限起线程（匿名慢连接）。"""
        srv = ds._BoundedThreadingHTTPServer(
            ("127.0.0.1", 0), http.server.BaseHTTPRequestHandler, max_connections=2)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05},
                                  daemon=True)
        thread.start()
        port = srv.server_address[1]
        held = [socket.create_connection(("127.0.0.1", port), timeout=3) for _ in range(2)]
        self.addCleanup(lambda: [s.close() for s in held])
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and srv._slots._value != 0:
            time.sleep(0.01)
        self.assertEqual(srv._slots._value, 0, "两个连接未占满槽位")
        extra = socket.create_connection(("127.0.0.1", port), timeout=3)
        try:
            extra.settimeout(3)
            data = extra.recv(1024)
        finally:
            extra.close()
        self.assertIn(b"503 Service Unavailable", data)


    def test_body_reader_rejects_nonpositive_and_oversize(self):
        """读原始 body 的入口拒绝负/零/超限，避免 read(-1) 无上限累积。"""
        for raw, status in (("-1", 400), ("0", 400), ("999999", 413)):
            handler = object.__new__(ds._PreviewHandler)
            handler.headers = {"Content-Length": raw}
            handler.rfile = io.BytesIO(b"x" * 8)
            with self.assertRaises(ds._BodyError) as ctx:
                handler._read_body(1024)
            self.assertEqual(ctx.exception.status, status, raw)
        handler = object.__new__(ds._PreviewHandler)
        handler.headers = {"Content-Length": "3"}
        handler.rfile = io.BytesIO(b"abc")
        self.assertEqual(handler._read_body(1024), b"abc")


    def test_login_negative_content_length_is_rejected(self):
        """缺陷态会读满 64 字节并回 303；修复后必须在读 body 前回 400。"""
        _proc, port = self._start()
        sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        try:
            sock.sendall(
                b"POST /login HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                b"Content-Length: -1\r\nConnection: close\r\n\r\n" + b"x" * 64)
            sock.shutdown(socket.SHUT_WR)
            data = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
        finally:
            sock.close()
        status_line = data.split(b"\r\n", 1)[0]
        self.assertIn(b" 400 ", status_line, data[:120])


    def test_logout_requires_csrf_and_clears_session(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(urllib.request.Request(base + "/logout", data=b"", method="POST"),
                        timeout=3)
        self.assertEqual(ctx.exception.code, 403)
        body = urllib.parse.urlencode({"csrf": csrf}).encode("utf-8")
        req = urllib.request.Request(base + "/logout", data=body, method="POST",
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        with opener.open(req, timeout=3) as resp:
            self.assertIn("peekserver@local:~/$ <b>login</b>", resp.read().decode("utf-8"))
        opener2 = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), _NoRedirect)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener2.open(base + "/", timeout=3)
        self.assertEqual(ctx.exception.code, 303)


    def test_password_hash_and_verify(self):
        ds.auth_set_password(self.data, "admin", "test-password")
        self.assertIsNotNone(ds._auth_verify_user(self.data, "admin", "test-password"))
        self.assertIsNone(ds._auth_verify_user(self.data, "admin", "wrong-password"))
        self.assertIsNone(ds._auth_verify_user(self.data, "nobody", "test-password"))
        conn = sqlite3.connect(ds._peekserver_db_path(self.data))
        try:
            stored = conn.execute("SELECT password_hash FROM users WHERE username='admin'").fetchone()[0]
        finally:
            conn.close()
        self.assertTrue(stored.startswith("scrypt$"))
        self.assertNotIn("test-password", stored)


    def test_config_paths_and_relative_roots(self):
        expected_data = os.path.join(self._tmp.name, "share", "peekserver")
        self.assertEqual(ds._peekserver_data_dir(None), expected_data)
        cfg_file = os.path.join(self._tmp.name, "config.json")
        with open(cfg_file, "w", encoding="utf-8") as f:
            json.dump({"roots": [{"path": "files", "name": "cfg"}],
                       "auth": {"session_hours": 2}}, f)
        cfg, path = ds._load_service_config(cfg_file)
        roots = ds._config_roots(cfg, os.path.dirname(path))
        self.assertEqual(roots[0]["path"], self.root1)
        self.assertEqual(roots[0]["name"], "cfg")


    def test_config_missing_explicit_raises(self):
        with self.assertRaises(ValueError):
            ds._load_service_config(os.path.join(self._tmp.name, "nope.json"))


    def test_run_with_config_roots(self):
        cfg_file = os.path.join(self._tmp.name, "config.json")
        with open(cfg_file, "w", encoding="utf-8") as f:
            json.dump({"server": {"host": "127.0.0.1"},
                       "roots": [{"path": "files", "name": "cfg"}],
                       "auth": {"session_hours": 1}}, f)
        ds.auth_set_password(self.data, "admin", "test-password")
        port = self._free_port()
        proc = subprocess.Popen(
            [sys.executable, "peekserver.py", "run", "--config", cfg_file,
             "--port", str(port), "--data-dir", self.data],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(self._terminate, proc)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                out, err = proc.communicate()
                self.fail("config run 提前退出：stdout=%r stderr=%r" % (out, err))
            try:
                with urllib.request.urlopen(
                        "http://127.0.0.1:%d/healthz" % port, timeout=1) as resp:
                    if resp.status == 200:
                        break
            except (urllib.error.URLError, ConnectionError, OSError):
                time.sleep(0.05)
        else:
            self.fail("config run 未就绪")
        opener = self._login(port)
        with opener.open("http://127.0.0.1:%d/" % port, timeout=3) as resp:
            page = resp.read().decode("utf-8")
        self.assertIn('"cfg"', page)


    def test_session_expiry_and_lockout(self):
        ds.auth_set_password(self.data, "admin", "test-password")
        user = ds._auth_verify_user(self.data, "admin", "test-password")
        token, _csrf, _expires = ds._auth_create_session(self.data, user["id"], 0.000001)
        time.sleep(0.02)
        self.assertIsNone(ds._auth_get_session(self.data, token))
        # last_seen 无读取方，登录态请求不再写 session 行
        token2, _c2, _e2 = ds._auth_create_session(self.data, user["id"], 12)
        token_hash = hashlib.sha256(token2.encode("ascii")).hexdigest()

        def last_seen():
            conn = ds._auth_connect(self.data)
            try:
                row = conn.execute(
                    "SELECT last_seen FROM sessions WHERE token_hash=?",
                    (token_hash,)).fetchone()
                return float(row["last_seen"])
            finally:
                conn.close()

        before = last_seen()
        time.sleep(0.02)
        self.assertIsNotNone(ds._auth_get_session(self.data, token2))
        self.assertEqual(last_seen(), before)
        locks = []
        for _ in range(15):
            lock = ds._auth_record_failure(self.data, "admin", 5, [900, 3600, 86400])
            if lock:
                locks.append(lock)
        self.assertEqual(locks, [900, 3600, 86400])
        self.assertGreater(ds._auth_lock_status(self.data, "admin"), 0)
        ds.auth_unlock(self.data, "admin")
        self.assertEqual(ds._auth_lock_status(self.data, "admin"), 0)


    def test_run_requires_admin(self):
        result = subprocess.run(
            [sys.executable, "peekserver.py", "run", "--allow", self.root1,
             "--data-dir", self.data, "--port", "0"],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn("未初始化管理员", result.stderr + result.stdout)


    def test_sigterm_exits_cleanly(self):
        proc, _port = self._start()
        proc.terminate()
        self.assertEqual(proc.wait(timeout=5), 0)
        self.assertIn("服务已停止", proc.stdout.read())


    def test_single_instance_lock(self):
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("a")
        first, _port = self._start()
        base = "http://127.0.0.1:%d" % _port
        opener = self._login(_port)
        csrf = self._csrf(opener, base)
        share = self._create_share(opener, base, csrf,
                                   [self._share_keys(opener, base)["a.txt"]])
        second_port = self._free_port()
        second = subprocess.run(
            [sys.executable, "peekserver.py", "run",
             "--allow", self.root1, "--allow", self.root2,
             "--host", "127.0.0.1", "--port", str(second_port),
             "--data-dir", self.data],
            capture_output=True, text=True, timeout=10)
        self.assertNotEqual(second.returncode, 0)
        self.assertIn("另一个 PeekServer 实例", second.stderr + second.stdout)
        # 第二个实例在拿锁失败前不得清空运行中实例的分享。
        with self._opener().open(base + share["path"], timeout=5) as resp:
            self.assertEqual(resp.status, 200)
        first.terminate()
        first.wait(timeout=5)


    def test_lock_released_after_stop(self):
        first, _port = self._start()
        first.terminate()
        first.wait(timeout=5)
        second, _port2 = self._start()
        second.terminate()
        second.wait(timeout=5)


    def test_run_without_allow_fails(self):
        result = subprocess.run(
            [sys.executable, "peekserver.py", "run", "--data-dir", self.data],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn("至少需要一个 --allow", result.stderr)


    def test_allow_root_validation(self):
        with self.assertRaises(ValueError):
            ds._validate_allow_roots([])
        with self.assertRaises(ValueError):
            ds._validate_allow_roots(["/"])
        with self.assertRaises(ValueError):
            ds._validate_allow_roots([os.path.join(self._tmp.name, "missing")])
        file_path = os.path.join(self._tmp.name, "a.txt")
        with open(file_path, "w"):
            pass
        with self.assertRaises(ValueError):
            ds._validate_allow_roots([file_path])
        with self.assertRaises(ValueError):
            ds._validate_allow_roots([self.root1, self.root1])
        nested = os.path.join(self.root1, "nested")
        os.makedirs(nested)
        with self.assertRaises(ValueError):
            ds._validate_allow_roots([self.root1, nested])
        roots = ds._validate_allow_roots([self.root1, self.root2])
        self.assertEqual([r["name"] for r in roots], ["files", "media"])
        self.assertTrue(all(os.path.isabs(r["path"]) for r in roots))


    def test_port_validation(self):
        with self.assertRaises(ValueError):
            ds._service_port(70000)
        with self.assertRaises(ValueError):
            ds._service_port("abc")
        self.assertEqual(ds._service_port(0), 0)


    def test_upload_cleans_own_temp_marker(self):
        """成功上传后不留临时文件/旁车标记。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        status, body = self._upload(opener, base, rid, csrf, "marker.txt", b"x")
        self.assertEqual(status, 200, body)
        leftovers = [n for n in os.listdir(self.root1) if n.startswith(".peek-")]
        self.assertEqual(leftovers, [])


    def test_upload_requires_session_and_csrf(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        status, _body = self._upload(self._opener(), base, "d1", "", "a.txt", b"x")
        self.assertEqual(status, 401)
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        status, _body = self._upload(opener, base, rid, "", "a.txt", b"x")
        self.assertEqual(status, 403)
        status, _body = self._upload(opener, base, rid, "wrong", "a.txt", b"x")
        self.assertEqual(status, 403)
        status, body = self._upload(opener, base, "nope", csrf, "a.txt", b"x")
        self.assertEqual(status, 400)
        self.assertFalse(body.get("success"))


    def test_upload_success_registers_and_downloads(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        data = b"hello upload\n"
        status, body = self._upload(opener, base, rid, csrf, "hello.txt", data)
        self.assertEqual(status, 200, body)
        self.assertTrue(body["success"])
        entry = body["entry"]
        self.assertEqual(entry["n"], "hello.txt")
        self.assertEqual(entry["s"], len(data))
        # 上传响应必须立刻带 w，否则要整页刷新才出现编辑按钮
        self.assertEqual(entry.get("w"), 1)
        self.assertTrue(entry.get("rb", "").endswith("/raw/r1/"))
        path = os.path.join(self.root1, "hello.txt")
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), data)
        # 页面索引包含新文件；下载路由返回原字节
        self.assertIn("hello.txt", self._page(opener, base))
        with opener.open(base + entry["d"], timeout=3) as resp:
            self.assertEqual(resp.read(), data)
            self.assertIn("attachment", resp.headers["Content-Disposition"])
        # 审计记录成功事件（不含密码/token）
        with open(os.path.join(self.data, "audit.log"), encoding="utf-8") as fh:
            self.assertIn("upload_ok", fh.read())


    def test_upload_same_name_is_409(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        status, _body = self._upload(opener, base, rid, csrf, "keep.txt", b"first")
        self.assertEqual(status, 200)
        status, body = self._upload(opener, base, rid, csrf, "keep.txt", b"second")
        self.assertEqual(status, 409)
        self.assertIn("同名", body.get("error", ""))
        with open(os.path.join(self.root1, "keep.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"first")
        names = [n for n in os.listdir(self.root1) if not n.startswith(".")]
        self.assertEqual(names, ["keep.txt"])


    def test_upload_into_subdir_and_sanitizes_traversal(self):
        os.makedirs(os.path.join(self.root1, "sub"))
        os.makedirs(os.path.join(self.root1, "mv"))
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        sub = os.path.realpath(os.path.join(self.root1, "sub"))
        sid = self._dir_ids(page)[sub]
        status, body = self._upload(opener, base, sid, csrf, "in-sub.txt", b"sub")
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isfile(os.path.join(sub, "in-sub.txt")))
        self.assertEqual(body["entry"]["dir"], sub)
        # 文件名里的路径段只保留最后一段；不会写到根外
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        status, body = self._upload(opener, base, rid, csrf, "../../evil.txt", b"x")
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "evil.txt")))
        self.assertFalse(os.path.exists(os.path.join(self._tmp.name, "evil.txt")))


    def test_service_folder_upload_plan_dirs_and_files(self):
        """文件夹拖放的 plan/dirs/path 上传：预检、空目录、冲突、软链。"""
        with open(os.path.join(self.root1, "exists.txt"), "w", encoding="utf-8") as fh:
            fh.write("old")
        with open(os.path.join(self.root1, "blocked.txt"), "w", encoding="utf-8") as fh:
            fh.write("x")
        try:
            os.symlink("/tmp", os.path.join(self.root1, "outlink"))
        except OSError:
            pass
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]

        status, j = self._api(opener, base, "/upload/plan", {
            "dir": rid,
            "files": [{"rel": "sub/a.txt", "size": 5},
                      {"rel": "exists.txt", "size": 5}],
            "dirs": ["empty", "empty/nested"],
        }, csrf)
        self.assertEqual(status, 200, j)
        self.assertTrue(j["success"])
        self.assertEqual([c["rel"] for c in j["conflicts"]], ["exists.txt"])
        self.assertEqual(j["blocked"], [])
        for bad in (".secret", "../x", "a/../b", "/abs"):
            status, j = self._api(opener, base, "/upload/plan", {
                "dir": rid, "files": [{"rel": bad, "size": 1}], "dirs": []}, csrf)
            self.assertEqual(status, 400, (bad, j))
        status, j = self._api(opener, base, "/upload/plan", {
            "dir": rid, "files": [{"rel": "outlink/x.txt", "size": 1}],
            "dirs": ["blocked.txt/sub"]}, csrf)
        self.assertEqual(status, 200, j)
        self.assertGreaterEqual(len(j["blocked"]), 2)

        status, j = self._api(opener, base, "/upload/dirs", {
            "dir": rid, "dirs": ["empty", "empty/nested", "sub"]}, csrf)
        self.assertEqual(status, 200, j)
        self.assertEqual(j["created"], 3)
        for rel in ("empty", "empty/nested", "sub"):
            self.assertTrue(os.path.isdir(os.path.join(self.root1, rel)), rel)
        status, j = self._api(opener, base, "/upload/dirs", {
            "dir": rid, "dirs": ["empty", "empty/nested", "sub"]}, csrf)
        self.assertEqual(status, 200, j)
        self.assertEqual(j["created"], 0)

        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"alpha",
                                    path="sub/a.txt")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["rel"], "sub/a.txt")
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "sub", "a.txt")))

        status, j = self._api(opener, base, "/upload/plan", {
            "dir": rid, "files": [{"rel": "sub/a.txt", "size": 5}], "dirs": []}, csrf)
        self.assertEqual(status, 200, j)
        self.assertEqual(len(j["conflicts"]), 1)

        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"skip",
                                    path="sub/a.txt", strategy="skip")
        self.assertEqual(status, 200, body)
        self.assertTrue(body.get("skipped"))
        with open(os.path.join(self.root1, "sub", "a.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"alpha")

        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"rename",
                                    path="sub/a.txt", strategy="rename")
        self.assertEqual(status, 200, body)
        self.assertTrue(body.get("renamed"))
        self.assertNotEqual(body["name"], "a.txt")

        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"overwrite",
                                    path="sub/a.txt", strategy="overwrite")
        self.assertEqual(status, 200, body)
        with open(os.path.join(self.root1, "sub", "a.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"overwrite")

        status, body = self._upload(opener, base, rid, csrf, "b.txt", b"deep",
                                    path="auto/deep/b.txt")
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isdir(os.path.join(self.root1, "auto", "deep")))

        # 5000 上限的预检不能受 64 KiB 普通 JSON 限制
        status, j = self._api(opener, base, "/upload/plan", {
            "dir": rid,
            "files": [{"rel": "bulk/f%04d.txt" % i, "size": 1}
                      for i in range(3000)],
            "dirs": [],
        }, csrf)
        self.assertEqual(status, 200, j)
        self.assertEqual(j["files"], 3000)


    def test_upload_hidden_name_rejected(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        for name in (".secret", "..", "   "):
            status, _body = self._upload(opener, base, rid, csrf, name, b"x")
            self.assertEqual(status, 400, name)
        self.assertEqual([n for n in os.listdir(self.root1) if not n.startswith(".")], [])


    def test_upload_size_limit(self):
        cfg = os.path.join(self._tmp.name, "upload.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"upload": {"max_bytes": 1024}}, fh)
        _proc, port = self._start("--config", cfg)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        status, body = self._upload(opener, base, rid, csrf, "big.bin", b"x" * 4096)
        self.assertEqual(status, 413, body)
        status, _body = self._upload(opener, base, rid, csrf, "huge.bin", b"x" * (20 * 1024))
        self.assertEqual(status, 413)
        status, body = self._upload(opener, base, rid, csrf, "ok.bin", b"y" * 512)
        self.assertEqual(status, 200, body)
        self.assertEqual([n for n in os.listdir(self.root1) if not n.startswith(".")],
                         ["ok.bin"])


    def test_upload_conflict_strategies(self):
        """默认 409；rename 服务端改名；skip 不写；overwrite 旧文件进 trash。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        path = os.path.join(self.root1, "a.txt")
        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"one")
        self.assertEqual(status, 200, body)
        # 默认仍是硬拒，且带 code 供前端识别
        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"two")
        self.assertEqual(status, 409, body)
        self.assertEqual(body.get("code"), "exists")
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"one")
        # rename
        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"two",
                                    strategy="rename")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["entry"]["n"], "a (1).txt")
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "a (1).txt")))
        # skip
        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"three",
                                    strategy="skip")
        self.assertEqual(status, 200, body)
        self.assertTrue(body.get("skipped"))
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"one")
        # overwrite：旧文件进该根 .trash，新文件就位
        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"four",
                                    strategy="overwrite")
        self.assertEqual(status, 200, body)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"four")
        batches = glob.glob(os.path.join(self.root1, ".trash", "*", "a.txt"))
        self.assertTrue(batches, "覆盖前旧文件必须进回收站")
        with open(batches[0], "rb") as fh:
            self.assertEqual(fh.read(), b"one")
        # 非法策略
        status, body = self._upload(opener, base, rid, csrf, "a.txt", b"x",
                                    strategy="bogus")
        self.assertEqual(status, 400, body)


    def test_upload_overwrite_rejects_non_file(self):
        """同名目录/软链不能被覆盖（rename 仍可另起名字）。"""
        os.makedirs(os.path.join(self.root1, "d"))
        target = os.path.join(self.root1, "real.txt")
        with open(target, "wb") as fh:
            fh.write(b"secret")
        link = os.path.join(self.root1, "link.txt")
        os.symlink(target, link)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        status, body = self._upload(opener, base, rid, csrf, "d", b"x",
                                    strategy="overwrite")
        self.assertEqual(status, 409, body)
        self.assertEqual(body.get("code"), "not_file")
        status, body = self._upload(opener, base, rid, csrf, "d", b"x",
                                    strategy="rename")
        self.assertEqual(status, 200, body)
        self.assertEqual(body["entry"]["n"], "d (1)")
        status, body = self._upload(opener, base, rid, csrf, "link.txt", b"x",
                                    strategy="overwrite")
        self.assertEqual(status, 409, body)
        self.assertEqual(body.get("code"), "not_file")
        self.assertTrue(os.path.islink(link))
        with open(target, "rb") as fh:
            self.assertEqual(fh.read(), b"secret")


    def test_upload_read_only_root(self):
        with open(os.path.join(self.root1, "ro.txt"), "w", encoding="utf-8") as fh:
            fh.write("ro")
        cfg = os.path.join(self._tmp.name, "ro.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"roots": [
                {"path": self.root1, "name": "ro", "read_only": True},
                {"path": self.root2, "name": "rw"},
            ]}, fh)
        _proc, port = self._start("--config", cfg, allow=False)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        files = json.loads(re.search(r"window\.DS_FILES=(.*?);\nwindow\.DS_ROOTS=",
                                     page, re.S).group(1))
        ro_item = next(item for item in files if item["n"] == "ro.txt")
        self.assertNotIn("rn", ro_item)                 # 只读根不显示改名入口
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        ids = self._root_ids(page)
        ro_id = ids[os.path.realpath(self.root1)]
        rw_id = ids[os.path.realpath(self.root2)]
        status, body = self._upload(opener, base, ro_id, csrf, "no.txt", b"x")
        self.assertEqual(status, 403, body)
        self.assertFalse(os.path.exists(os.path.join(self.root1, "no.txt")))
        status, body = self._upload(opener, base, rw_id, csrf, "yes.txt", b"x")
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isfile(os.path.join(self.root2, "yes.txt")))
        self.assertEqual(body["entry"].get("rn"), 1)   # 可写根上传响应即带


    def test_upload_html_forced_download(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        payload = b"<script>alert(1)</script>"
        status, body = self._upload(opener, base, rid, csrf, "x.html", payload)
        self.assertEqual(status, 200, body)
        entry = body["entry"]
        self.assertEqual(entry["t"], "html")
        self.assertEqual(entry.get("dl"), 1)
        self.assertTrue(entry["u"].startswith("/dl/"), entry["u"])
        with opener.open(base + entry["u"], timeout=3) as resp:
            self.assertEqual(resp.read(), payload)
            self.assertIn("attachment", resp.headers["Content-Disposition"])


    def test_upload_streams_large_file_and_keeps_unicode_name(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        data = os.urandom(2 * 1024 * 1024)   # 多块 read1，验证流式拼接
        name = "镜像 2026.iso"
        status, body = self._upload(opener, base, rid, csrf, name, data, timeout=30)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["entry"]["n"], name)
        self.assertEqual(body["entry"]["t"], "disk")
        self.assertEqual(body["entry"].get("dl"), 1)
        with open(os.path.join(self.root1, name), "rb") as fh:
            self.assertEqual(fh.read(), data)


    def test_upload_parser_boundaries_and_errors(self):
        tmpdir = os.path.join(self._tmp.name, "parser")
        os.makedirs(tmpdir)
        boundary = b"----ParseBoundary"
        body = self._mp_body("a.bin", b"x\r\n--not-the-end\r\ny", boundary)

        class _OneByteReader:
            def __init__(self, data):
                self.data, self.pos = data, 0

            def read(self, n=-1):
                if self.pos >= len(self.data):
                    return b""
                n = 1 if n is None or n < 0 else min(n, 1)
                out = self.data[self.pos:self.pos + n]
                self.pos += n
                return out

            def readline(self, limit=-1):
                out = b""
                while True:
                    ch = self.read(1)
                    if not ch:
                        return out
                    out += ch
                    if ch == b"\n":
                        return out

        path, name, size = ds._upload_receive(
            _OneByteReader(body), boundary, tmpdir, 1 << 20)
        self.addCleanup(lambda: (os.path.exists(path) and os.unlink(path),
                                 ds._temp_unmark(path)))
        self.assertEqual(name, "a.bin")
        self.assertEqual(size, len(b"x\r\n--not-the-end\r\ny"))
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"x\r\n--not-the-end\r\ny")
        os.unlink(path)   # 成功路径的临时文件由调用方 publish/清理
        ds._temp_unmark(path)
        # 截断（无结束边界）→ 400，且不残留临时文件
        broken = body.rsplit(b"\r\n--" + boundary + b"--", 1)[0]
        with self.assertRaises(ds._UploadError) as ctx:
            ds._upload_receive(io.BytesIO(broken), boundary, tmpdir, 1 << 20)
        self.assertEqual(ctx.exception.status, 400)
        # 超限 → 413
        with self.assertRaises(ds._UploadError) as ctx:
            ds._upload_receive(io.BytesIO(body), boundary, tmpdir, 4)
        self.assertEqual(ctx.exception.status, 413)
        self.assertEqual([n for n in os.listdir(tmpdir) if n.startswith(".peek-upload-")], [])
        # filename*（RFC 5987）解码
        star = (b"--" + boundary + b"\r\n"
                b"Content-Disposition: form-data; name=\"file\"; "
                b"filename*=UTF-8''%E4%B8%AD.txt\r\n\r\n"
                b"z\r\n--" + boundary + b"--\r\n")
        path, name, _size = ds._upload_receive(io.BytesIO(star), boundary, tmpdir, 1 << 20)
        self.addCleanup(lambda: (os.path.exists(path) and os.unlink(path),
                                 ds._temp_unmark(path)))
        self.assertEqual(name, "中.txt")


    def test_upload_interrupted_cleans_temp(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        boundary = b"----PeekTestBoundary"
        body = self._mp_body("big.bin", b"x" * 200000, boundary)
        head = ("POST /upload?dir=%s HTTP/1.0\r\nHost: 127.0.0.1\r\nCookie: %s\r\n"
                "Content-Type: multipart/form-data; boundary=%s\r\n"
                "Content-Length: %d\r\nX-CSRF-Token: %s\r\n\r\n"
                % (urllib.parse.quote(rid), self._cookie_header(opener),
                   boundary.decode("ascii"), len(body), csrf))
        sock = socket.create_connection(("127.0.0.1", port), timeout=3)
        try:
            sock.sendall(head.encode("latin-1") + body[:1000])
        finally:
            sock.close()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if not glob.glob(os.path.join(self.root1, ".peek-upload-*")):
                break
            time.sleep(0.05)
        self.assertEqual(glob.glob(os.path.join(self.root1, ".peek-upload-*")), [])
        self.assertFalse(os.path.exists(os.path.join(self.root1, "big.bin")))


    def test_upload_missing_content_length(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        req = ("POST /upload?dir=%s HTTP/1.0\r\nHost: 127.0.0.1\r\nCookie: %s\r\n"
               "X-CSRF-Token: %s\r\nContent-Type: multipart/form-data; boundary=b\r\n\r\n"
               % (urllib.parse.quote(rid), self._cookie_header(opener), csrf))
        sock = socket.create_connection(("127.0.0.1", port), timeout=3)
        try:
            sock.sendall(req.encode("latin-1"))
            status_line = sock.recv(64)
        finally:
            sock.close()
        self.assertIn(b" 411 ", status_line)


    def test_upload_rejects_body_larger_than_content_length(self):
        """声明 Content-Length 小于实际 body 时，不得把整段 multipart 写盘。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        boundary = b"----PeekShort"
        body = self._mp_body("short.bin", b"x" * 1024, boundary)
        head = ("POST /upload?dir=%s HTTP/1.1\r\nHost: 127.0.0.1\r\nCookie: %s\r\n"
                "X-CSRF-Token: %s\r\nContent-Type: multipart/form-data; boundary=%s\r\n"
                "Content-Length: 1\r\n\r\n"
                % (urllib.parse.quote(rid), self._cookie_header(opener),
                   csrf, boundary.decode("ascii")))
        sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        try:
            sock.sendall(head.encode("latin-1") + body)
            status_line = sock.recv(128)
        finally:
            sock.close()
        self.assertIn(b" 400 ", status_line)
        self.assertFalse(os.path.exists(os.path.join(self.root1, "short.bin")))
        self.assertEqual(glob.glob(os.path.join(self.root1, ".peek-upload-*")), [])


    def test_upload_expect_100_continue(self):
        """curl 等客户端大文件会先发 `Expect: 100-continue`；HTTP/1.0 默认回 417。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        boundary = b"----PeekExpect"
        body = self._mp_body("expect.txt", b"continue", boundary)
        head = ("POST /upload?dir=%s HTTP/1.1\r\nHost: 127.0.0.1\r\nCookie: %s\r\n"
                "X-CSRF-Token: %s\r\nContent-Type: multipart/form-data; boundary=%s\r\n"
                "Content-Length: %d\r\nExpect: 100-continue\r\n\r\n"
                % (urllib.parse.quote(rid), self._cookie_header(opener),
                   csrf, boundary.decode("ascii"), len(body)))
        sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        try:
            sock.sendall(head.encode("latin-1"))
            first = sock.recv(128)
            self.assertIn(b" 100 ", first)
            sock.sendall(body)
            chunks = []
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                chunks.append(data)
        finally:
            sock.close()
        response = b"".join(chunks)
        self.assertIn(b" 200 ", response)
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "expect.txt")))


    def test_service_refresh_picks_up_new_files_and_dirs(self):
        """服务模式 refresh 要重扫已发布目录，并补发新子目录（不必重启）。"""
        sub = os.path.join(self.root1, "sub")
        os.makedirs(sub)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        dirs = {rec["path"]: rec["id"] for rec in
                json.loads(re.search(r"window\.DS_DIRS=(\[.*?\]);", page).group(1))}
        self.assertIn(sub, dirs)
        # 模拟用户打开过 sub（刷新只重扫打开过的目录）
        with opener.open(base + "/ls/" + urllib.parse.quote(dirs[sub]), timeout=5) as resp:
            self.assertEqual(resp.status, 200)
        # 启动后新增：子目录里的文件、根下的新文件、根下的新目录
        with open(os.path.join(sub, "late.txt"), "w", encoding="utf-8") as fh:
            fh.write("late")
        with open(os.path.join(self.root1, "root-late.txt"), "w", encoding="utf-8") as fh:
            fh.write("root late")
        newdir = os.path.join(self.root1, "newdir")
        os.makedirs(newdir)
        with open(os.path.join(newdir, "deep.txt"), "w", encoding="utf-8") as fh:
            fh.write("deep")
        # 无 CSRF → 403（页面漏 header 时正是这条把 r.json() 打崩）
        req = urllib.request.Request(base + "/refresh", data=b"", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=3)
        self.assertEqual(ctx.exception.code, 403)
        # 带 CSRF → 重扫已发布目录 + 补发新目录
        req = urllib.request.Request(base + "/refresh", data=b"", method="POST")
        req.add_header("X-CSRF-Token", csrf)
        with opener.open(req, timeout=5) as resp:
            j = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(j["success"])
        names = {x["n"] for x in j["files"]}
        self.assertIn("late.txt", names)
        # 再次刷新必须收敛为 0（旧版会把仅发布给树的目录逐层扫下去）
        with opener.open(req, timeout=5) as resp:
            again = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(again["added"], 0)
        self.assertIs(again.get("changed"), False, again)
        self.assertIn("root-late.txt", names)
        dir_names = {rec["name"] for rec in j["dirs"]}
        self.assertIn("newdir", dir_names)
        # 新目录进入后能拉到里面的文件
        new_id = next(rec["id"] for rec in j["dirs"] if rec["path"] == newdir)
        with opener.open(base + "/ls/" + urllib.parse.quote(new_id), timeout=5) as resp:
            ls = json.loads(resp.read().decode("utf-8"))
        self.assertIn("deep.txt", {x["n"] for x in ls["files"]})
        self.assertIn("late.txt", self._page(opener, base))


    def test_service_refresh_fast_path_and_full(self):
        """无变化轮询 changed:false；5000 文件首页基准；手动 full 兜内容修改。"""
        for i in range(5000):
            with open(os.path.join(self.root1, "f%05d.txt" % i), "w"):
                pass
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page_started = time.perf_counter()
        page = self._page(opener, base)
        page_ms = (time.perf_counter() - page_started) * 1000
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        self.assertLess(page_ms, 500, "5000 文件首页应在 500ms 内，实际 %.1fms" % page_ms)
        # 无 JS 兜底只列前 500 项 + 提示，避免 5000 条重复链接
        lists = [b for b in re.findall(r"<noscript>(.*?)</noscript>", page, re.S)
                 if "<ul>" in b]
        self.assertEqual(len(lists), 1)
        self.assertEqual(lists[0].count("<li>"), 501)
        self.assertIn("仅显示前 500", lists[0])
        self.assertNotIn("f04999.txt", lists[0])

        def call(force=False):
            url = base + "/refresh" + ("?full=1" if force else "")
            req = urllib.request.Request(url, data=b"{}", method="POST")
            req.add_header("X-CSRF-Token", csrf)
            started = time.perf_counter()
            with opener.open(req, timeout=10) as resp:
                raw = resp.read()
            return (time.perf_counter() - started) * 1000, raw, json.loads(raw)

        dt, raw, j = call()
        self.assertIs(j.get("changed"), False, j)
        self.assertEqual(j.get("added"), 0)
        self.assertNotIn("files", j, "无变化轮询不得回全量 files")
        self.assertLess(dt, 150, "无变化轮询应近似零成本，实际 %.1fms" % dt)
        self.assertLess(len(raw), 8192, "无变化轮询响应应很小，实际 %d bytes" % len(raw))
        # 手动 full 无变化也只回 changed:false，不再传 1.2MB
        _dt, raw, j = call(force=True)
        self.assertIs(j.get("changed"), False, "changed=%r" % (j.get("changed"),))
        self.assertNotIn("files", j)
        self.assertLess(len(raw), 8192, "无变化 full 响应应很小，实际 %d bytes" % len(raw))

        # 新增文件改变目录 mtime → 下一次轮询必须回全量索引
        with open(os.path.join(self.root1, "late.txt"), "w", encoding="utf-8") as fh:
            fh.write("late")
        _dt, _raw, j = call()
        self.assertIs(j.get("changed"), True, "changed=%r" % (j.get("changed"),))
        self.assertIn("late.txt", {x["n"] for x in j.get("files") or []})

        # 只改文件内容（目录 mtime 不变）→ 快路径不重扫；full 必须看到新大小
        target = os.path.join(self.root1, "f00000.txt")
        new_text = "content-only edit with a different size"
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(new_text)
        _dt, _raw, j = call()
        self.assertIs(j.get("changed"), False, "内容-only 修改不改变目录 mtime")
        _dt, _raw, j = call(force=True)
        self.assertIs(j.get("changed"), True, "changed=%r" % (j.get("changed"),))
        item = next(x for x in j["files"] if x["n"] == "f00000.txt")
        self.assertEqual(item["s"], len(new_text))


    def test_service_refresh_since_rev(self):
        """run 面 `/refresh?since=REV` 以修订号判变更，并保持无变化小响应。"""
        with open(os.path.join(self.root1, "seed.txt"), "w", encoding="utf-8") as fh:
            fh.write("seed")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        match = re.search(r"window\.DS_REV=(\d+)", page)
        self.assertIsNotNone(match, "服务索引页必须注入 window.DS_REV")
        rev0 = int(match.group(1))
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)

        def poll(query=""):
            req = urllib.request.Request(base + "/refresh" + query, data=b"{}",
                                         method="POST")
            req.add_header("X-CSRF-Token", csrf)
            with opener.open(req, timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))

        j = poll("?since=%d" % rev0)
        self.assertIs(j.get("changed"), False, j)
        self.assertEqual(j.get("rev"), rev0)
        self.assertNotIn("files", j)

        with open(os.path.join(self.root1, "late.txt"), "w", encoding="utf-8") as fh:
            fh.write("late")
        j = poll("?since=%d" % rev0)
        self.assertIs(j.get("changed"), True, j)
        self.assertGreater(j.get("rev"), rev0)
        self.assertIn("late.txt", {x["n"] for x in j.get("files") or []})

        j = poll("?since=%d" % j["rev"])
        self.assertIs(j.get("changed"), False, j)
        self.assertNotIn("files", j)


    def test_service_refresh_full_reconcile_after_60s(self):
        """60s full reconcile 兜住只改内容、目录 mtime 不变的情况。"""
        root = os.path.join(self._tmp.name, "reconcile")
        os.makedirs(root)
        target = os.path.join(root, "a.txt")
        with open(target, "w", encoding="utf-8") as fh:
            fh.write("x")
        st = ds._service_state([{"path": root, "name": "reconcile",
                                 "read_only": False}])
        st["last_full_refresh"] = time.time() - 61
        with open(target, "w", encoding="utf-8") as fh:
            fh.write("longer")
        added, changed = ds._service_refresh_files(st)
        self.assertIs(changed, True)
        self.assertEqual(added, 0)
        items = ds._client_files(st)
        self.assertEqual(next(x["s"] for x in items if x["n"] == "a.txt"), 6)


    def test_dir_records_flag_subdirs(self):
        """目录记录带 `sub`（有没有子目录），侧栏箭头只看它，不看子项数。"""
        os.makedirs(os.path.join(self.root1, "with", "child"))
        os.makedirs(os.path.join(self.root1, "plain"))
        with open(os.path.join(self.root1, "plain", "only.txt"), "w") as fh:
            fh.write("x")
        recs = {rec["name"]: rec for rec in
                ds._subdirs_of(self.root1, [os.path.realpath(self.root1)])}
        self.assertEqual(recs["with"]["sub"], 1)
        self.assertEqual(recs["plain"]["sub"], 0)     # 只有文件 → 不出箭头
        self.assertEqual(recs["plain"]["n"], 1)       # 子项数仍是 1（计数口径不变）
        self.assertEqual(recs["with"]["n"], 1)


    def test_service_refresh_does_not_crawl_unopened_dirs(self):
        """refresh 只扫根 + 打开过的目录；未打开的子树不登记文件（否则每刷一层）。"""
        sub = os.path.join(self.root1, "sub")
        os.makedirs(sub)
        with open(os.path.join(sub, "hidden-late.txt"), "w", encoding="utf-8") as fh:
            fh.write("x")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        # 造一个根直属新文件，让 full 有变化、能检查回报的 files 范围
        with open(os.path.join(self.root1, "root-late.txt"), "w", encoding="utf-8") as fh:
            fh.write("x")
        req = urllib.request.Request(base + "/refresh?full=1", data=b"", method="POST")
        req.add_header("X-CSRF-Token", csrf)
        with opener.open(req, timeout=5) as resp:
            j = json.loads(resp.read().decode("utf-8"))
        self.assertIs(j.get("changed"), True, j)
        self.assertEqual(j["added"], 1)
        names = {x["n"] for x in j["files"]}
        self.assertIn("root-late.txt", names)
        self.assertNotIn("hidden-late.txt", names)
        # 目录仍发布在树里；真正打开后才登记它的文件
        sid = next(rec["id"] for rec in j["dirs"] if rec["path"] == sub)
        with opener.open(base + "/ls/" + urllib.parse.quote(sid), timeout=5) as resp:
            ls = json.loads(resp.read().decode("utf-8"))
        self.assertIn("hidden-late.txt", {x["n"] for x in ls["files"]})


    def test_edit_saves_text_and_contract_fields(self):
        """文本编辑落盘 + `w`/`rb` 字段 + mtime 冲突 409。"""
        path = os.path.join(self.root1, "note.txt")
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write("old\nline\n")
        os.chmod(path, 0o640)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        entry = self._files(page)["note.txt"]
        self.assertEqual(entry["w"], 1)
        self.assertTrue(entry["rb"].endswith("/raw/r1/"), entry["rb"])
        status, body = self._api(opener, base, "/fs/write",
                                 self._edit_payload(entry, "new\ntext\n"), csrf)
        self.assertEqual(status, 200, body)
        self.assertTrue(body["success"])
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"new\ntext\n")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o640)
        # 用页面里的旧 mtime 再写 → 409（外部修改/多标签保护）
        status, body = self._api(opener, base, "/fs/write",
                                 self._edit_payload(entry, "again\n"), csrf)
        self.assertEqual(status, 409, body)


    def test_edit_html_source_view_keeps_download_only(self):
        """服务模式 html 有 tx/w，但 dl 与 raw 仍强制 attachment（编辑 ≠ 渲染）。"""
        path = os.path.join(self.root1, "page.html")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("<h1>hi</h1>\n")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        entry = self._files(page)["page.html"]
        self.assertEqual(entry.get("tx"), 1)
        self.assertEqual(entry.get("dl"), 1)
        self.assertEqual(entry.get("w"), 1)
        with opener.open(base + entry["u"], timeout=3) as resp:       # dl/
            self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))
            self.assertEqual(resp.read(), b"<h1>hi</h1>\n")
        with opener.open(base + "/raw/r1/page.html", timeout=3) as resp:
            self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))
        status, body = self._api(opener, base, "/fs/write",
                                 self._edit_payload(entry, "<p>x</p>\n"), csrf)
        self.assertEqual(status, 200, body)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"<p>x</p>\n")


    def test_edit_rejects_binary_oversize_and_non_utf8(self):
        """非文本 400、超 2 MiB 413、非 UTF-8 400（不把替换字符写回去）。"""
        with open(os.path.join(self.root1, "a.png"), "wb") as fh:
            fh.write(_png_bytes())
        with open(os.path.join(self.root1, "bad.txt"), "wb") as fh:
            fh.write(b"\xff\xfe\x00")
        with open(os.path.join(self.root1, "ok.txt"), "w", encoding="utf-8") as fh:
            fh.write("ok\n")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        files = self._files(page)
        status, body = self._api(opener, base, "/fs/write",
                                 self._edit_payload(files["a.png"], "x"), csrf)
        self.assertEqual(status, 400, body)
        status, body = self._api(opener, base, "/fs/write",
                                 self._edit_payload(files["bad.txt"], "x"), csrf)
        self.assertEqual(status, 400, body)
        self.assertIn("UTF-8", body.get("error", ""))
        huge = "x" * (ds._EDIT_MAX_BYTES + 1)
        status, body = self._api(opener, base, "/fs/write",
                                 self._edit_payload(files["ok.txt"], huge), csrf)
        self.assertEqual(status, 413, body)
        with open(os.path.join(self.root1, "ok.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"ok\n")


    def test_edit_read_only_root_hidden_and_403(self):
        """只读根不给 `w`，伪造请求也 403。"""
        with open(os.path.join(self.root1, "ro.txt"), "w", encoding="utf-8") as fh:
            fh.write("ro\n")
        with open(os.path.join(self.root2, "rw.txt"), "w", encoding="utf-8") as fh:
            fh.write("rw\n")
        cfg = os.path.join(self._tmp.name, "ro-edit.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"roots": [{"path": self.root1, "name": "ro", "read_only": True},
                                 {"path": self.root2, "name": "rw"}]}, fh)
        _proc, port = self._start("--config", cfg, allow=False)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        files = self._files(page)
        self.assertNotIn("w", files["ro.txt"])
        self.assertEqual(files["rw.txt"].get("w"), 1)
        status, body = self._api(opener, base, "/fs/write",
                                 self._edit_payload(files["ro.txt"], "x"), csrf)
        self.assertEqual(status, 403, body)
        with open(os.path.join(self.root1, "ro.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"ro\n")


    def test_edit_requires_session_and_csrf(self):
        """无 session 401、无 CSRF 403（沿用写接口门禁）。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("a\n")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        entry = self._files(page)["a.txt"]
        status, _body = self._api(self._opener(), base, "/fs/write",
                                  self._edit_payload(entry, "x"), "")
        self.assertEqual(status, 401)
        status, _body = self._api(opener, base, "/fs/write",
                                  self._edit_payload(entry, "x"), "")
        self.assertEqual(status, 403)


    def test_edit_preserves_mode_crlf_and_bom(self):
        """写回保留原 mode / CRLF / BOM（避免一次保存整文件 diff）。"""
        path = os.path.join(self.root1, "crlf.txt")
        with open(path, "wb") as fh:
            fh.write(b"\xef\xbb\xbfa\r\nb\r\n")
        os.chmod(path, 0o640)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        entry = self._files(page)["crlf.txt"]
        status, body = self._api(opener, base, "/fs/write",
                                 self._edit_payload(entry, "x\ny\n"), csrf)
        self.assertEqual(status, 200, body)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"\xef\xbb\xbfx\r\ny\r\n")
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o640)


    def test_edit_rejects_symlink(self):
        """软链不跟随（即使目标在根内）。"""
        target = os.path.join(self.root1, "real.txt")
        with open(target, "w", encoding="utf-8") as fh:
            fh.write("real\n")
        link = os.path.join(self.root1, "link.txt")
        os.symlink(target, link)
        st = {"files": {"k": link},
              "roots_real": [os.path.realpath(self.root1)],
              "root_read_only": {}, "data_dir": self.data}
        with self.assertRaises(ds._FsError) as ctx:
            ds._fs_edit(st, "k", "x", os.path.getmtime(target))
        self.assertEqual(ctx.exception.status, 400)


    def test_edit_rejects_non_finite_mtime_and_unencodable_content(self):
        """`mt` 为 NaN/Infinity 与内容含孤立代理项都必须 400。

        缺陷态：NaN 能通过 `float()`，而 `abs(cur_mt - nan) > 0.001` 恒 False → 绕过
        mtime 冲突检测（静默覆盖并发修改）；孤立代理项让 `str.encode("utf-8")` 抛
        UnicodeEncodeError（500 / 断连）而不是可解释的 400。
        """
        path = os.path.join(self.root1, "guard.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("old\n")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        entry = self._files(page)["guard.txt"]
        for mt in (float("nan"), float("inf"), float("-inf")):
            status, body = self._api(
                opener, base, "/fs/write",
                {"key": entry["k"], "content": "changed\n", "mt": mt}, csrf)
            self.assertEqual(status, 400, (mt, body))
            self.assertIn("mtime", body.get("error", ""))
        status, body = self._api(
            opener, base, "/fs/write",
            {"key": entry["k"], "content": "\ud800", "mt": entry["mt"]}, csrf)
        self.assertEqual(status, 400, body)
        self.assertIn("UTF-8", body.get("error", ""))
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "old\n", "被拒绝的编辑不得落盘")


    def test_transfer_plan_same_root_move_skips_tree_scan(self):
        """同根目录移动在计划阶段直接跳过全树扫描（rename 瞬时）。

        缺陷态：计划阶段仍 `_fs_move_tree_scan` 整棵树——大目录把一次瞬时 rename
        变成 O(n) 扫描，不可读子目录还会把请求变成 500。
        """
        src = os.path.join(self.root1, "plan-src")
        dst = os.path.join(self.root1, "plan-dst")
        os.makedirs(src)
        os.makedirs(dst)
        with open(os.path.join(src, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("a")
        st = {"roots_real": [os.path.realpath(self.root1)],
              "root_read_only": {}, "show_hidden": False,
              "dir_paths": {"src": src, "dst": dst}, "files": {}}
        with mock.patch.object(ds, "_fs_tree_stats",
                               side_effect=AssertionError("不应全树统计")), \
                mock.patch.object(ds, "_fs_move_tree_scan",
                                  side_effect=AssertionError("不应全树扫描")):
            plan = ds._fs_transfer_plan(st, [], ["src"], "dst", copy=False)
        self.assertFalse(plan["slow"])
        self.assertEqual((plan["count"], plan["total"]), (0, 0))


    def test_transfer_plan_tolerates_unreadable_subdir(self):
        """目录 copy/move 计划遇到不可读子目录降级为“不计大小”。

        缺陷态：`_fs_tree_stats`/`_fs_move_tree_scan` 的 OSError 直接冒泡，
        `_fs_transfer_plan` 把普通 copy/move 变成 500。
        """
        root_a = os.path.realpath(self.root1)
        root_b = os.path.realpath(self.root2)
        src = os.path.join(self.root1, "unreadable-src")
        locked = os.path.join(src, "locked")
        os.makedirs(locked)
        with open(os.path.join(src, "visible.txt"), "w", encoding="utf-8") as fh:
            fh.write("v")
        with open(os.path.join(locked, "hidden.txt"), "w", encoding="utf-8") as fh:
            fh.write("h")
        os.chmod(locked, 0o000)
        self.addCleanup(os.chmod, locked, 0o755)
        dst = os.path.join(self.root2, "unreadable-dst")
        os.makedirs(dst)
        st = {"roots_real": [root_a, root_b], "root_read_only": {},
              "show_hidden": False,
              "dir_paths": {"src": src, "dst": dst}, "files": {}}
        for copy in (False, True):
            plan = ds._fs_transfer_plan(st, [], ["src"], "dst", copy=copy)
            self.assertFalse(plan["slow"], (copy, plan))
            self.assertGreaterEqual(plan["count"], 1, (copy, plan))


    def test_exdev_fallbacks_copy_then_remove_source(self):
        """跨设备（EXDEV）回退为复制+删源，不再裸抛成 500。

        覆盖 `_fs_publish_noreplace`（上传/改名落位的文件与目录两条分支）与
        `_trash_move_into`（删除/覆盖上传进回收站）：断言目标内容正确、源已删除。
        """
        src = os.path.join(self._tmp.name, "dev-src.txt")
        final = os.path.join(self._tmp.name, "dev-final.txt")
        with open(src, "wb") as fh:
            fh.write(b"EXDEV-PAYLOAD")
        with mock.patch.object(ds.os, "link",
                               side_effect=OSError(errno.EXDEV, "xdev")):
            ds._fs_publish_noreplace(src, final, False)
        with open(final, "rb") as fh:
            self.assertEqual(fh.read(), b"EXDEV-PAYLOAD")
        self.assertFalse(os.path.exists(src))
        # 目录分支：先 mkdir 占位，rename 抛 EXDEV 后复制整棵树
        src_dir = os.path.join(self._tmp.name, "dev-src-dir")
        os.makedirs(src_dir)
        with open(os.path.join(src_dir, "inner.txt"), "wb") as fh:
            fh.write(b"INNER")
        final_dir = os.path.join(self._tmp.name, "dev-final-dir")
        with mock.patch.object(ds.os, "rename",
                               side_effect=OSError(errno.EXDEV, "xdev")):
            ds._fs_publish_noreplace(src_dir, final_dir, True)
        self.assertFalse(os.path.exists(src_dir))
        with open(os.path.join(final_dir, "inner.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"INNER")
        # 回收站跨设备：rename 抛 EXDEV → 复制进批次后删源
        trash_src = os.path.join(self._tmp.name, "dev-trash-src.txt")
        with open(trash_src, "wb") as fh:
            fh.write(b"TRASH")
        dest = os.path.join(self._tmp.name, "dev-trash-batch", "dev-trash-src.txt")
        with mock.patch.object(ds.os, "rename",
                               side_effect=OSError(errno.EXDEV, "xdev")):
            ds._trash_move_into(trash_src, dest, False)
        with open(dest, "rb") as fh:
            self.assertEqual(fh.read(), b"TRASH")
        self.assertFalse(os.path.exists(trash_src))


    def test_fs_mkdir_newfile_rename_and_conflicts(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid = self._root_ids(page)[os.path.realpath(self.root1)]
        status, body = self._api(opener, base, "/fs/mkdir",
                                 {"dir": rid, "name": "newdir"}, csrf)
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isdir(os.path.join(self.root1, "newdir")))
        status, _body = self._api(opener, base, "/fs/mkdir",
                                  {"dir": rid, "name": "newdir"}, csrf)
        self.assertEqual(status, 409)
        status, _body = self._api(opener, base, "/fs/mkdir",
                                  {"dir": rid, "name": ".hidden"}, csrf)
        self.assertEqual(status, 400)
        status, body = self._api(opener, base, "/fs/newfile",
                                 {"dir": rid, "name": "note.txt"}, csrf)
        self.assertEqual(status, 200, body)
        key = body["entry"]["k"]
        # 新建空文件立刻可编辑
        self.assertEqual(body["entry"].get("w"), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "note.txt")))
        status, body = self._api(opener, base, "/fs/rename",
                                 {"file": key, "name": "renamed.txt"}, csrf)
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "renamed.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.root1, "note.txt")))
        self._refresh(opener, base, csrf)
        key2 = self._file_keys(self._page(opener, base))["renamed.txt"]
        status, _body = self._api(opener, base, "/fs/rename",
                                  {"file": key2, "name": "renamed.txt"}, csrf)
        self.assertEqual(status, 409)


    def test_fs_rename_directory(self):
        """目录 rename 走目录发布分支；成功迁移内容，同名目录仍 409。"""
        old = os.path.join(self.root1, "olddir")
        taken = os.path.join(self.root1, "taken")
        os.makedirs(old)
        os.makedirs(taken)
        with open(os.path.join(old, "inner.txt"), "w", encoding="utf-8") as fh:
            fh.write("inner")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        dirs = self._dir_ids(page)
        old_id = dirs[os.path.realpath(old)]
        status, body = self._api(opener, base, "/fs/rename",
                                 {"dir": old_id, "name": "newdir"}, csrf)
        self.assertEqual(status, 200, body)
        new = os.path.join(self.root1, "newdir")
        self.assertTrue(os.path.isdir(new))
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.isfile(os.path.join(new, "inner.txt")))
        self._refresh(opener, base, csrf)
        dirs = self._dir_ids(self._page(opener, base))
        new_id = dirs[os.path.realpath(new)]
        status, _body = self._api(opener, base, "/fs/rename",
                                  {"dir": new_id, "name": "taken"}, csrf)
        self.assertEqual(status, 409)
        self.assertTrue(os.path.isdir(new))
        self.assertTrue(os.path.isdir(taken))


    def test_fs_copy_move_and_cross_root(self):
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("A")
        with open(os.path.join(self.root1, "b.txt"), "w", encoding="utf-8") as fh:
            fh.write("B")
        os.makedirs(os.path.join(self.root1, "d1"))
        with open(os.path.join(self.root1, "d1", "c.txt"), "w", encoding="utf-8") as fh:
            fh.write("C")
        os.makedirs(os.path.join(self.root1, "sub"))
        os.makedirs(os.path.join(self.root1, "mv"))
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        self._root_ids(page)[os.path.realpath(self.root1)]
        rid2 = self._root_ids(page)[os.path.realpath(self.root2)]
        dirs = {r["path"]: r["id"] for r in
                json.loads(re.search(r"window\.DS_DIRS=(\[.*?\]);", page).group(1))}
        keys = self._file_keys(page)
        key, keyb = keys["a.txt"], keys["b.txt"]
        # 同根复制到 sub；跨根复制到 root2 都允许
        status, body = self._api(opener, base, "/fs/copy",
                                 {"files": [key], "to": dirs[os.path.join(self.root1, "sub")]},
                                 csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        status, body = self._api(opener, base, "/fs/copy",
                                 {"files": [key], "to": rid2}, csrf)
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isfile(os.path.join(self.root2, "a.txt")))
        # 同名再复制 → 409（不覆盖）
        status, body = self._api(opener, base, "/fs/copy",
                                 {"files": [key], "to": rid2}, csrf)
        self.assertEqual(status, 200)
        self.assertEqual(body["done"], 0)
        self.assertEqual(body["errors"][0]["status"], 409)
        # 跨根移动 = 复制 + 源进源根 trash；同根仍 os.rename
        status, body = self._api(opener, base, "/fs/move",
                                 {"files": [keyb], "to": rid2}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        self.assertFalse(os.path.exists(os.path.join(self.root1, "b.txt")))
        with open(os.path.join(self.root2, "b.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "B")
        self.assertEqual(body.get("trash_count"), 1)
        status, body = self._api(opener, base, "/fs/move",
                                 {"files": [key], "to": dirs[os.path.join(self.root1, "mv")]},
                                 csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        self.assertFalse(os.path.exists(os.path.join(self.root1, "a.txt")))
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "mv", "a.txt")))
        # 目录递归复制到另一个根
        d1_id = dirs[os.path.join(self.root1, "d1")]
        status, body = self._api(opener, base, "/fs/copy",
                                 {"dirs": [d1_id], "to": rid2}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        self.assertTrue(os.path.isfile(os.path.join(self.root2, "d1", "c.txt")))
        # 目录复制到自身（复制 d1 到 d1）被拒
        status, body = self._api(opener, base, "/fs/copy",
                                 {"dirs": [d1_id], "to": d1_id}, csrf)
        self.assertEqual(status, 200)
        self.assertEqual(body["done"], 0)
        self.assertEqual(body["errors"][0]["status"], 400)


    def test_fs_cross_root_move_file_trash_and_restore(self):
        """跨根移动文件后源进源根 trash，且 restore 能恢复原位置。"""
        src = os.path.join(self.root1, "moved.txt")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write("M")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid2 = self._root_ids(page)[os.path.realpath(self.root2)]
        key = self._file_keys(page)["moved.txt"]
        status, body = self._api(opener, base, "/fs/move",
                                 {"files": [key], "to": rid2}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        self.assertEqual(body.get("trash_count"), 1)
        self.assertFalse(os.path.exists(src))
        target = os.path.join(self.root2, "moved.txt")
        self.assertTrue(os.path.isfile(target))
        items, _index = ds._trash_scan({
            "roots_real": [os.path.realpath(self.root1)],
            "root_names": {os.path.realpath(self.root1): "files"},
        })
        self.assertEqual([it["rel"] for it in items], ["moved.txt"])
        self.assertFalse(items[0]["dir"])
        # 恢复是独立动作：源回原位，目标副本仍在
        with opener.open(base + "/trash", timeout=3) as resp:
            trash = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(trash["count"], 1)
        status, body = self._api(opener, base, "/trash/restore",
                                 {"ids": [trash["items"][0]["id"]]}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        self.assertTrue(os.path.isfile(src))
        self.assertTrue(os.path.isfile(target))


    def test_fs_move_async_job_progress(self):
        """大目录移动走 job；轮询可拿到进度并最终完成。"""
        d = os.path.join(self.root1, "jobdir")
        os.makedirs(d)
        for i in range(201):
            with open(os.path.join(d, "f%03d.txt" % i), "w", encoding="utf-8") as fh:
                fh.write("x")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        dirs = self._dir_ids(page)
        rid2 = self._root_ids(page)[os.path.realpath(self.root2)]
        status, body = self._api(opener, base, "/fs/move",
                                 {"dirs": [dirs[os.path.realpath(d)]], "to": rid2}, csrf)
        self.assertEqual(status, 200, body)
        self.assertTrue(body.get("async"), body)
        self.assertEqual(body.get("n"), 1)
        job = self._wait_job(opener, base, body["job"])
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(job["pct"], 100)
        self.assertEqual(job["phase"], "done")
        self.assertEqual(job["result"]["done"], 1)
        self.assertEqual(job["result"]["errors"], [])
        self.assertEqual(job["result"]["trash_count"], 1)
        self.assertFalse(os.path.exists(d))
        target = os.path.join(self.root2, "jobdir")
        self.assertEqual(len(os.listdir(target)), 201)
        self.assertTrue(os.path.isfile(os.path.join(target, "f200.txt")))


    def test_fs_job_cancel_sets_event(self):
        """job cancel 置 Event 并暴露 running 状态供 UI 继续轮询。"""
        job = {"id": "j" * 18, "kind": "move", "state": "running",
               "phase": "copying", "n": 1, "total": 10, "done": 5,
               "current": "x.txt", "error": None, "result": None,
               "started": time.time(), "finished": None,
               "_t0": time.monotonic(), "cancel": threading.Event()}
        with ds._FS_JOBS_LOCK:
            ds._FS_JOBS[job["id"]] = job
        try:
            pub = ds._fs_job_cancel(job)
            self.assertTrue(job["cancel"].is_set())
            self.assertEqual(pub["state"], "running")
            self.assertEqual(pub["pct"], 50)
        finally:
            with ds._FS_JOBS_LOCK:
                ds._FS_JOBS.pop(job["id"], None)


    def test_fs_job_route_unknown_and_csrf(self):
        """未知 job 404；cancel 仍需 CSRF。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(base + "/fs/job/" + "a" * 20, timeout=3)
        self.assertEqual(ctx.exception.code, 404)
        status, _body = self._api(opener, base,
                                  "/fs/job/" + "a" * 20 + "/cancel", {}, "")
        self.assertEqual(status, 403)


    def test_fs_cross_root_move_dir_keeps_hidden_and_rejects_symlink(self):
        """目录移动全量随迁（含隐藏项）；含软链的目录整项拒绝。"""
        src = os.path.join(self.root1, "tree")
        os.makedirs(os.path.join(src, "sub"))
        for rel, data in (("visible.txt", "V"), (".hidden.txt", "H"),
                          ("sub/nested.txt", "N")):
            with open(os.path.join(src, rel), "w", encoding="utf-8") as fh:
                fh.write(data)
        linked = os.path.join(self.root1, "linked")
        os.makedirs(linked)
        with open(os.path.join(linked, "x.txt"), "w", encoding="utf-8") as fh:
            fh.write("X")
        os.symlink(os.path.join(linked, "x.txt"), os.path.join(linked, "ln.txt"))
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid2 = self._root_ids(page)[os.path.realpath(self.root2)]
        dirs = self._dir_ids(page)
        status, body = self._api(opener, base, "/fs/move",
                                 {"dirs": [dirs[os.path.realpath(src)]], "to": rid2}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        self.assertFalse(os.path.exists(src))
        for rel, data in (("visible.txt", "V"), (".hidden.txt", "H"),
                          ("sub/nested.txt", "N")):
            with open(os.path.join(self.root2, "tree", rel), encoding="utf-8") as fh:
                self.assertEqual(fh.read(), data)
        # 含软链的目录：整项拒绝，源不动、目标不出现
        status, body = self._api(opener, base, "/fs/move",
                                 {"dirs": [dirs[os.path.realpath(linked)]], "to": rid2}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 0)
        self.assertEqual(body["errors"][0]["status"], 400)
        self.assertIn("软链", body["errors"][0]["error"])
        self.assertTrue(os.path.isdir(linked))
        self.assertFalse(os.path.exists(os.path.join(self.root2, "linked")))


    def test_fs_cross_root_move_read_only_roots(self):
        """源根只读 → 逐项 403；目标根只读 → 整个请求 403，源都不动。"""
        with open(os.path.join(self.root1, "ro-src.txt"), "w", encoding="utf-8") as fh:
            fh.write("R")
        with open(os.path.join(self.root2, "rw-src.txt"), "w", encoding="utf-8") as fh:
            fh.write("W")
        cfg = os.path.join(self._tmp.name, "ro-move.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"roots": [
                {"path": self.root1, "name": "ro", "read_only": True},
                {"path": self.root2, "name": "rw"},
            ]}, fh)
        _proc, port = self._start("--config", cfg, allow=False)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        ids = self._root_ids(page)
        ro_id = ids[os.path.realpath(self.root1)]
        rw_id = ids[os.path.realpath(self.root2)]
        keys = self._file_keys(page)
        status, body = self._api(opener, base, "/fs/move",
                                 {"files": [keys["ro-src.txt"]], "to": rw_id}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 0)
        self.assertEqual(body["errors"][0]["status"], 403)
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "ro-src.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.root2, "ro-src.txt")))
        status, _body = self._api(opener, base, "/fs/move",
                                  {"files": [keys["rw-src.txt"]], "to": ro_id}, csrf)
        self.assertEqual(status, 403)
        self.assertTrue(os.path.isfile(os.path.join(self.root2, "rw-src.txt")))


    def test_fs_cross_root_move_rolls_back_target_when_trash_fails(self):
        """源进 trash 失败时删除目标副本，源保持不动。"""
        src = os.path.join(self.root1, "rollback.txt")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write("R")
        st = {"files": {"k": src},
              "roots_real": [os.path.realpath(self.root1), os.path.realpath(self.root2)],
              "root_read_only": {},
              "dir_paths": {"d": os.path.realpath(self.root2)},
              "data_dir": self.data}
        with mock.patch.object(ds, "_fs_same_device", return_value=False), \
             mock.patch.object(ds, "_trash_move_path", side_effect=OSError("disk")):
            done, errors = ds._fs_move(st, ["k"], [], "d")
        self.assertEqual(done, 0)
        self.assertEqual(errors[0]["status"], 500)
        self.assertTrue(os.path.isfile(src))
        self.assertFalse(os.path.exists(os.path.join(self.root2, "rollback.txt")))


    def test_fs_rename_race_does_not_overwrite(self):
        """lexists 与 rename 之间出现同名目标时，必须 409 而不是静默覆盖。"""
        src = os.path.join(self.root1, "race-src.txt")
        dst = os.path.join(self.root1, "race-dst.txt")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write("SRC")
        with open(dst, "w", encoding="utf-8") as fh:
            fh.write("DST")
        st = {"files": {"k": src}, "roots_real": [os.path.realpath(self.root1)],
              "root_read_only": {}, "dir_paths": {}}
        real_lexists = ds.os.path.lexists

        def fake_lexists(path):
            if os.path.realpath(path) == os.path.realpath(dst):
                return False
            return real_lexists(path)

        with mock.patch.object(ds.os.path, "lexists", side_effect=fake_lexists):
            with self.assertRaises(ds._FsError) as ctx:
                ds._fs_rename(st, "k", None, "race-dst.txt")
        self.assertEqual(ctx.exception.status, 409)
        with open(dst, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "DST")
        self.assertTrue(os.path.isfile(src))


    def test_fs_move_race_does_not_overwrite(self):
        """同根移动同样不得在目标被并发创建时覆盖它。"""
        sub = os.path.join(self.root1, "race-mv-sub")
        os.makedirs(sub)
        src = os.path.join(self.root1, "race-mv-src.txt")
        dst = os.path.join(sub, "race-mv-src.txt")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write("SRC")
        with open(dst, "w", encoding="utf-8") as fh:
            fh.write("DST")
        st = {"files": {"k": src}, "roots_real": [os.path.realpath(self.root1)],
              "root_read_only": {}, "dir_paths": {"d": os.path.realpath(sub)}}
        real_lexists = ds.os.path.lexists

        def fake_lexists(path):
            if os.path.realpath(path) == os.path.realpath(dst):
                return False
            return real_lexists(path)

        with mock.patch.object(ds.os.path, "lexists", side_effect=fake_lexists):
            done, errors = ds._fs_move(st, ["k"], [], "d")
        self.assertEqual(done, 0)
        self.assertEqual(errors[0]["status"], 409)
        with open(dst, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "DST")
        self.assertTrue(os.path.isfile(src))


    def test_fs_cross_root_move_same_device_uses_hardlink(self):
        """同盘跨根文件移动用硬链接进 trash + rename，不复制数据。"""
        src = os.path.join(self.root1, "same-dev.bin")
        with open(src, "wb") as fh:
            fh.write(b"S" * 4096)
        inode = os.stat(src).st_ino
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        rid2 = self._root_ids(page)[os.path.realpath(self.root2)]
        key = self._file_keys(page)["same-dev.bin"]
        status, body = self._api(opener, base, "/fs/move",
                                 {"files": [key], "to": rid2}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        target = os.path.join(self.root2, "same-dev.bin")
        self.assertEqual(os.stat(target).st_ino, inode)   # 没有复制，inode 不变
        items, index = ds._trash_scan({
            "roots_real": [os.path.realpath(self.root1)],
            "root_names": {os.path.realpath(self.root1): "files"},
        })
        self.assertEqual([it["rel"] for it in items], ["same-dev.bin"])
        _root, batch, rel = index[items[0]["id"]]
        self.assertEqual(os.stat(os.path.join(batch, rel)).st_ino, inode)
        self.assertEqual([n for n in os.listdir(self.root1)
                          if n.startswith(".peek-copy-")], [])
        status, body = self._api(opener, base, "/trash/restore",
                                 {"ids": [items[0]["id"]]}, csrf)
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isfile(src))
        self.assertTrue(os.path.isfile(target))
        self.assertEqual(os.stat(src).st_ino, inode)


    def test_fs_cross_root_move_copy_fallback_when_not_same_device(self):
        """硬链接不可用/跨盘时回退复制 + trash，目标 inode 必须不同。"""
        src = os.path.join(self.root1, "fallback.bin")
        with open(src, "wb") as fh:
            fh.write(b"F" * 4096)
        inode = os.stat(src).st_ino
        st = {"files": {"k": src},
              "roots_real": [os.path.realpath(self.root1), os.path.realpath(self.root2)],
              "root_read_only": {},
              "dir_paths": {"d": os.path.realpath(self.root2)},
              "data_dir": self.data}
        with mock.patch.object(ds, "_fs_same_device", return_value=False):
            done, errors = ds._fs_move(st, ["k"], [], "d", self.data)
        self.assertEqual((done, errors), (1, []))
        target = os.path.join(self.root2, "fallback.bin")
        self.assertTrue(os.path.isfile(target))
        self.assertNotEqual(os.stat(target).st_ino, inode)
        self.assertFalse(os.path.exists(src))


    def test_fs_move_big_copy_is_mutually_exclusive(self):
        """大复制已有任务时返回 429，不叠并发复制。"""
        src = os.path.join(self.root1, "big.bin")
        with open(src, "wb") as fh:
            fh.write(b"B")
        st = {"files": {"k": src},
              "roots_real": [os.path.realpath(self.root1), os.path.realpath(self.root2)],
              "root_read_only": {},
              "dir_paths": {"d": os.path.realpath(self.root2)},
              "data_dir": self.data}
        with mock.patch.object(ds, "_fs_same_device", return_value=False), \
             mock.patch.object(ds, "_FS_BIG_COPY_BYTES", 0):
            with ds._FS_BIG_COPY_LOCK:
                done, errors = ds._fs_move(st, ["k"], [], "d", self.data)
        self.assertEqual(done, 0)
        self.assertEqual(errors[0]["status"], 429)
        self.assertTrue(os.path.isfile(src))
        self.assertFalse(os.path.exists(os.path.join(self.root2, "big.bin")))


    def test_fs_copy_file_stops_when_client_gone(self):
        """复制循环发现客户端断开就停，删临时文件、不发布目标。"""
        src = os.path.join(self.root1, "stop.bin")
        with open(src, "wb") as fh:
            fh.write(b"S" * 4096)
        dst = os.path.join(self.root2, "stop.bin")
        with self.assertRaises(ds._FsError) as ctx:
            ds._fs_copy_file(src, dst, should_stop=lambda: True)
        self.assertEqual(ctx.exception.status, 499)
        self.assertTrue(os.path.isfile(src))
        self.assertFalse(os.path.exists(dst))
        self.assertEqual([n for n in os.listdir(self.root2)
                          if n.startswith(".peek-copy-")], [])


    def test_fs_copy_stops_when_client_gone(self):
        """copy 接口也接断连中止（取消对 copy 同样生效）。"""
        src = os.path.join(self.root1, "copy-stop.bin")
        with open(src, "wb") as fh:
            fh.write(b"C" * 4096)
        st = {"files": {"k": src},
              "roots_real": [os.path.realpath(self.root1), os.path.realpath(self.root2)],
              "root_read_only": {},
              "dir_paths": {"d": os.path.realpath(self.root2)},
              "data_dir": self.data}
        with self.assertRaises(ds._FsError) as ctx:
            ds._fs_copy(st, ["k"], [], "d", should_stop=lambda: True)
        self.assertEqual(ctx.exception.status, 499)
        self.assertTrue(os.path.isfile(src))
        self.assertFalse(os.path.exists(os.path.join(self.root2, "copy-stop.bin")))
        self.assertEqual([n for n in os.listdir(self.root2)
                          if n.startswith(".peek-copy-")], [])


    def test_service_cleans_stale_temps_on_start(self):
        """/只清带标记的旧临时文件；用户同名文件/无标记目录保留。"""
        user_file = os.path.join(self.root1, ".peek-upload-notes.txt")
        user_dir = os.path.join(self.root1, ".peek-move-userdir")
        with open(user_file, "w", encoding="utf-8") as fh:
            fh.write("user")
        os.makedirs(user_dir)
        old_run = ds._TEMP_RUN_ID
        try:
            ds._TEMP_RUN_ID = "old-run-for-test"
            fd, stale_file = ds._temp_file(self.root1, "copy")
            os.close(fd)
            stale_dir = ds._temp_dir(self.root1, "move")
        finally:
            ds._TEMP_RUN_ID = old_run
        _proc, port = self._start()
        self.assertTrue(os.path.exists(user_file), "用户同名文件被误删")
        self.assertTrue(os.path.isdir(user_dir), "用户无标记目录被误删")
        self.assertFalse(os.path.exists(stale_file), "带标记的旧临时文件未清理")
        self.assertFalse(os.path.exists(stale_dir), "带标记的旧临时目录未清理")
        self.assertFalse(os.path.exists(stale_file + ".owner"), "标记未清理")


    def test_deep_cleanup_only_removes_marked_old_temps(self):
        """子目录里的带标记旧临时文件也能被有界递归清理。"""
        sub = os.path.join(self.root1, "sub", "deep")
        os.makedirs(sub)
        user = os.path.join(sub, ".peek-upload-notes.txt")
        with open(user, "w", encoding="utf-8") as fh:
            fh.write("user")
        old_run = ds._TEMP_RUN_ID
        try:
            ds._TEMP_RUN_ID = "old-run-for-test"
            fd, stale = ds._temp_file(sub, "upload")
            os.close(fd)
        finally:
            ds._TEMP_RUN_ID = old_run
        removed, _capped = ds._cleanup_stale_temps_deep([self.root1])
        self.assertGreaterEqual(removed, 1)
        self.assertFalse(os.path.exists(stale), "子目录旧临时文件未清理")
        self.assertTrue(os.path.exists(user), "子目录用户同名文件被误删")


    def test_fs_delete_restore_and_empty(self):
        with open(os.path.join(self.root1, "del.txt"), "w", encoding="utf-8") as fh:
            fh.write("D")
        os.makedirs(os.path.join(self.root1, "del-dir"))
        with open(os.path.join(self.root1, "del-dir", "x.txt"), "w", encoding="utf-8") as fh:
            fh.write("X")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        dirs = {r["path"]: r["id"] for r in
                json.loads(re.search(r"window\.DS_DIRS=(\[.*?\]);", page).group(1))}
        key = self._file_keys(page)["del.txt"]
        status, body = self._api(opener, base, "/fs/delete",
                                 {"files": [key], "dirs": [dirs[os.path.join(self.root1, "del-dir")]]},
                                 csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 2)
        self.assertFalse(os.path.exists(os.path.join(self.root1, "del.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.root1, "del-dir")))
        self.assertTrue(os.path.isdir(os.path.join(self.root1, ".trash")))
        with opener.open(base + "/trash", timeout=5) as resp:
            trash = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(trash["count"], 2)
        ids = [item["id"] for item in trash["items"]]
        status, body = self._api(opener, base, "/trash/restore", {"ids": ids}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 2)
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "del.txt")))
        self.assertTrue(os.path.isdir(os.path.join(self.root1, "del-dir")))
        # 再删一次，empty 清空
        status, _body = self._api(opener, base, "/fs/delete",
                                  {"files": [self._file_keys(self._page(opener, base))["del.txt"]]},
                                  csrf)
        self.assertEqual(status, 200)
        status, body = self._api(opener, base, "/trash/empty", {}, csrf)
        self.assertEqual(status, 200, body)
        with opener.open(base + "/trash", timeout=5) as resp:
            self.assertEqual(json.loads(resp.read().decode("utf-8"))["count"], 0)


    def test_trash_write_rejects_symlinked_trash(self):
        """`.trash` 是软链/非目录时写侧 403，绝不给根外 rename 目标。

        缺陷态：`os.makedirs(trash, exist_ok=True)` 跟随软链，删除/覆盖上传的源会被
        rename 到允许根之外（静默数据逃逸）。这里同时验 `_fs_delete` 的逐项错误与
        `_trash_move_path` 的直抛。
        """
        root = os.path.join(self._tmp.name, "guard-root")
        os.makedirs(root)
        outside = os.path.join(self._tmp.name, "guard-outside")
        os.makedirs(outside)
        victim = os.path.join(root, "victim.txt")
        with open(victim, "w", encoding="utf-8") as fh:
            fh.write("V")
        os.symlink(outside, os.path.join(root, ".trash"))
        st = {"roots_real": [os.path.realpath(root)], "root_read_only": {},
              "show_hidden": False, "files": {"victim": victim}, "dir_paths": {}}
        done, errors = ds._fs_delete(st, ["victim"], [], None)
        self.assertEqual(done, 0)
        self.assertEqual([(item["status"], item["name"]) for item in errors],
                         [(403, "victim.txt")])
        self.assertTrue(os.path.isfile(victim), "拒绝写入时源必须原样保留")
        self.assertEqual(os.listdir(outside), [], "软链外不得出现任何文件")
        with self.assertRaises(ds._FsError) as ctx:
            ds._trash_move_path(st, victim, False)
        self.assertEqual(ctx.exception.status, 403)
        self.assertTrue(os.path.isfile(victim))
        # 非目录 `.trash` 同样拒绝（不能靠 makedirs 的异常落成 500 或跟随失败）
        os.unlink(os.path.join(root, ".trash"))
        with open(os.path.join(root, ".trash"), "w", encoding="utf-8") as fh:
            fh.write("not a dir")
        done, errors = ds._fs_delete(st, ["victim"], [], None)
        self.assertEqual(done, 0)
        self.assertEqual(errors[0]["status"], 403)
        self.assertTrue(os.path.isfile(victim))


    def test_trash_manifest_failure_is_reported_and_keeps_batch(self):
        """清单写失败不能静默成功，已进批次的条目保留可手工恢复。

        缺陷态：旧 `_trash_manifest_write` 吞掉 OSError 且无返回值，`_fs_delete` 照常
        报删除成功——回收站列表看不到条目，用户以为文件已可恢复。
        """
        root = os.path.join(self._tmp.name, "manifest-root")
        os.makedirs(root)
        path = os.path.join(root, "f.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("F")
        st = {"roots_real": [os.path.realpath(root)], "root_read_only": {},
              "show_hidden": False, "files": {"f": path}, "dir_paths": {}}
        with mock.patch.object(ds, "_trash_manifest_write", return_value=False):
            done, errors = ds._fs_delete(st, ["f"], [], None)
        self.assertEqual(done, 1)
        self.assertEqual(len(errors), 1, errors)
        self.assertEqual(errors[0]["status"], 500)
        self.assertIn("清单写入失败", errors[0]["error"])
        self.assertFalse(os.path.exists(path))
        self.assertEqual(
            len(glob.glob(os.path.join(root, ".trash", "*", "f.txt"))), 1,
            "文件应保留在回收站批次内（可手工恢复）")
        # `_trash_move_path`（跨根移动的源删除）同样保留批次并报 500。
        path2 = os.path.join(root, "g.txt")
        with open(path2, "w", encoding="utf-8") as fh:
            fh.write("G")
        st2 = {"roots_real": [os.path.realpath(root)], "root_read_only": {},
               "show_hidden": False, "files": {"g": path2}, "dir_paths": {}}
        with mock.patch.object(ds, "_trash_manifest_write", return_value=False):
            with self.assertRaises(ds._FsError) as ctx:
                ds._trash_move_path(st2, path2, False)
        self.assertEqual(ctx.exception.status, 500)
        self.assertFalse(os.path.exists(path2))
        self.assertEqual(
            len(glob.glob(os.path.join(root, ".trash", "*", "g.txt"))), 1)


    def test_fs_empty_dir_delete_restore(self):
        empty = os.path.join(self.root1, "empty-dir")
        os.makedirs(empty)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        dirs = {r["path"]: r["id"] for r in
                json.loads(re.search(r"window\.DS_DIRS=(\[.*?\]);", page).group(1))}
        status, body = self._api(opener, base, "/fs/delete",
                                 {"dirs": [dirs[empty]]}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        self.assertFalse(os.path.exists(empty))
        with opener.open(base + "/trash", timeout=5) as resp:
            trash = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(trash["count"], 1)
        self.assertTrue(trash["items"][0]["dir"])
        status, body = self._api(opener, base, "/trash/restore",
                                 {"ids": [trash["items"][0]["id"]]}, csrf)
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isdir(empty))


    def test_fs_restore_conflict_and_parent_recreate(self):
        sub = os.path.join(self.root1, "sub")
        os.makedirs(sub)
        with open(os.path.join(sub, "r.txt"), "w", encoding="utf-8") as fh:
            fh.write("R")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        dirs = {r["path"]: r["id"] for r in
                json.loads(re.search(r"window\.DS_DIRS=(\[.*?\]);", page).group(1))}
        sub_id = dirs[sub]
        with opener.open(base + "/ls/" + urllib.parse.quote(sub_id), timeout=5) as resp:
            ls = json.loads(resp.read().decode("utf-8"))
        key = next(x["k"] for x in ls["files"] if x["n"] == "r.txt")
        status, _body = self._api(opener, base, "/fs/delete", {"files": [key]}, csrf)
        self.assertEqual(status, 200)
        os.rmdir(sub)   # 原父目录也消失
        with opener.open(base + "/trash", timeout=5) as resp:
            item = json.loads(resp.read().decode("utf-8"))["items"][0]
        status, body = self._api(opener, base, "/trash/restore",
                                 {"ids": [item["id"]]}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["done"], 1)
        self.assertTrue(os.path.isfile(os.path.join(sub, "r.txt")))   # 父目录自动重建
        # 造同名冲突：再删一次并手动放回同名文件
        with opener.open(base + "/ls/" + urllib.parse.quote(sub_id), timeout=5) as resp:
            ls = json.loads(resp.read().decode("utf-8"))
        key = next(x["k"] for x in ls["files"] if x["n"] == "r.txt")
        self._api(opener, base, "/fs/delete", {"files": [key]}, csrf)
        with open(os.path.join(sub, "r.txt"), "w", encoding="utf-8") as fh:
            fh.write("conflict")
        with opener.open(base + "/trash", timeout=5) as resp:
            item = json.loads(resp.read().decode("utf-8"))["items"][0]
        status, body = self._api(opener, base, "/trash/restore",
                                 {"ids": [item["id"]]}, csrf)
        self.assertEqual(status, 200)
        self.assertEqual(body["done"], 0)
        self.assertEqual(body["errors"][0]["status"], 409)


    def test_fs_read_only_root_and_root_protection(self):
        cfg = os.path.join(self._tmp.name, "ro2.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"roots": [
                {"path": self.root1, "name": "ro", "read_only": True},
                {"path": self.root2, "name": "rw"},
            ]}, fh)
        _proc, port = self._start("--config", cfg, allow=False)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        ids = self._root_ids(page)
        ro = ids[os.path.realpath(self.root1)]
        rw = ids[os.path.realpath(self.root2)]
        status, _body = self._api(opener, base, "/fs/mkdir",
                                  {"dir": ro, "name": "nope"}, csrf)
        self.assertEqual(status, 403)
        status, _body = self._api(opener, base, "/fs/newfile",
                                  {"dir": rw, "name": "ok.txt"}, csrf)
        self.assertEqual(status, 200)
        # 根自身不可重命名（用根 id 当目录源）
        status, _body = self._api(opener, base, "/fs/rename",
                                  {"dir": ro, "name": "x"}, csrf)
        self.assertEqual(status, 400)


    def test_fs_requires_auth_and_csrf(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        status, _body = self._api(self._opener(), base, "/fs/mkdir",
                                  {"dir": "d1", "name": "x"}, "")
        self.assertEqual(status, 401)
        opener = self._login(port)
        status, _body = self._api(opener, base, "/fs/mkdir",
                                  {"dir": "d1", "name": "x"}, "")
        self.assertEqual(status, 403)


    def test_trash_retention_purge(self):
        root = os.path.join(self._tmp.name, "retention")
        os.makedirs(root)
        trash = os.path.join(root, ".trash")
        old = os.path.join(trash, "old-batch")
        new = os.path.join(trash, "new-batch")
        os.makedirs(old)
        os.makedirs(new)
        with open(os.path.join(old, "x.txt"), "w", encoding="utf-8") as fh:
            fh.write("x")
        os.utime(old, (time.time() - 40 * 86400,) * 2)
        self.assertEqual(ds._trash_purge_expired([root], 30), 1)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(new))
        self.assertEqual(ds._trash_purge_expired([root], 0), 0)


    def test_trash_retention_skips_read_only_root(self):
        """保留期清理不得删除只读根的 .trash。"""
        root = os.path.join(self._tmp.name, "retention-ro")
        batch = os.path.join(root, ".trash", "old-batch")
        os.makedirs(batch)
        with open(os.path.join(batch, "x.txt"), "w", encoding="utf-8") as fh:
            fh.write("x")
        os.utime(batch, (time.time() - 40 * 86400,) * 2)
        roots = [{"path": root, "read_only": True}]
        self.assertEqual(ds._trash_purge_expired(roots, 30, None), 0)
        self.assertTrue(os.path.isdir(batch))
        self.assertEqual(ds._trash_purge_expired(
            [{"path": root, "read_only": False}], 30, None), 1)
        self.assertFalse(os.path.exists(batch))


    def test_trash_config_default_and_validation(self):
        self.assertEqual(ds._config_trash({})["retention_days"], 0)
        # 服务对象的回退默认必须与配置默认一致。缺陷态是 30——未显式传 config
        # 的构造路径会静默启用 30 天硬删，与 “默认关闭”相反。
        roots = ds._validate_allow_roots([self.root1])
        service = ds._ServiceServer(roots, "127.0.0.1", 0, self.data, {})
        self.assertEqual(service.trash, {"retention_days": 0})
        self.assertEqual(service.trash, ds._config_trash({}))
        self.assertEqual(ds._config_trash({"trash": {"retention_days": 7}}),
                         {"retention_days": 7})
        self.assertEqual(ds._config_trash({"trash": {"retention_days": 365}}),
                         {"retention_days": 365})
        for bad in (-1, "x", 366, 4000):
            with self.assertRaises(ValueError):
                ds._config_trash({"trash": {"retention_days": bad}})


    def test_trash_retention_api(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        status, body = self._api(opener, base, "/trash/retention", {"days": 30}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["days"], 30)
        self.assertEqual(body["src"], "ui")                # UI 写入即 ui 来源
        with open(os.path.join(self.data, "settings.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["trash_retention_days"], 30)
        status, body = self._api(opener, base, "/trash/retention", {"days": 365}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["days"], 365)
        status, _body = self._api(opener, base, "/trash/retention", {"days": 366}, csrf)
        self.assertEqual(status, 400)
        status, body = self._api(opener, base, "/trash/retention", {"days": 0}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["days"], 0)
        # reset 删除 UI 覆盖，回落到默认 0（本实例无 config.trash）
        status, body = self._api(opener, base, "/trash/retention", {"reset": True}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual((body["days"], body["src"]), (0, "default"))
        with open(os.path.join(self.data, "settings.json"), encoding="utf-8") as fh:
            self.assertNotIn("trash_retention_days", json.load(fh))


    def test_trash_retention_source_and_reset_to_config(self):
        """来源 ui/config/default；reset 只删 retention 键、回 config。"""
        cfg = os.path.join(self._tmp.name, "peekserver.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"roots": [{"path": self.root1, "name": "files"}],
                       "trash": {"retention_days": 7}}, fh)
        _proc, port = self._start("--config", cfg)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        self.assertIn("window.DS_TRASH_RETENTION=7", page)
        self.assertIn("window.DS_TRASH_RETENTION_SRC='config'", page)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        # settings.json 里另存 filter_sets 哨兵：写/删 retention 都不得丢其它键
        settings_path = os.path.join(self.data, "settings.json")
        sentinel = [{"id": "s1", "name": "rom", "exts": [".gba"]}]
        with open(settings_path, "w", encoding="utf-8") as fh:
            json.dump({"filter_sets": sentinel, "filter_set_seq": 2}, fh)
        status, body = self._api(opener, base, "/trash/retention", {"days": 30}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual((body["days"], body["src"]), (30, "ui"))
        with open(settings_path, encoding="utf-8") as fh:
            stored = json.load(fh)
        self.assertEqual(stored["trash_retention_days"], 30)
        self.assertEqual(stored["filter_sets"], sentinel)
        page = self._page(opener, base)
        self.assertIn("window.DS_TRASH_RETENTION=30", page)
        self.assertIn("window.DS_TRASH_RETENTION_SRC='ui'", page)
        status, body = self._api(opener, base, "/trash/retention", {"reset": True}, csrf)
        self.assertEqual(status, 200, body)
        self.assertEqual((body["days"], body["src"]), (7, "config"))
        with open(settings_path, encoding="utf-8") as fh:
            stored = json.load(fh)
        self.assertNotIn("trash_retention_days", stored)
        self.assertEqual(stored["filter_sets"], sentinel)
        self.assertEqual(stored["filter_set_seq"], 2)
        page = self._page(opener, base)
        self.assertIn("window.DS_TRASH_RETENTION=7", page)
        self.assertIn("window.DS_TRASH_RETENTION_SRC='config'", page)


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


    def test_trash_retention_save_failure_returns_500(self):
        """settings 落盘失败回 500（目录占位让 os.replace 失败），内存值不变。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        os.makedirs(os.path.join(self.data, "settings.json"))
        status, body = self._api(opener, base, "/trash/retention", {"days": 30}, csrf)
        self.assertEqual(status, 500, body)
        self.assertIn("设置未保存", body.get("error", ""))
        page = self._page(opener, base)
        self.assertIn("window.DS_TRASH_RETENTION=0", page)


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


    def test_service_zip_is_stored_not_compressed(self):
        for name in ("a.txt", "b.txt"):
            with open(os.path.join(self.root1, name), "w", encoding="utf-8") as fh:
                fh.write("text " * 100)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        keys = [self._file_keys(page)["a.txt"], self._file_keys(page)["b.txt"]]
        body = urllib.parse.urlencode([("k", k) for k in keys] + [("csrf", csrf)]).encode()
        req = urllib.request.Request(base + "/zip", data=body, method="POST")
        req.add_header("Content-Type", "application/x-www-form-urlencoded")
        with opener.open(req, timeout=10) as resp:
            payload = resp.read()
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            for info in zf.infolist():
                self.assertEqual(info.compress_type, zipfile.ZIP_STORED)


    def test_upload_config_default_and_validation(self):
        self.assertEqual(ds._config_upload({})["max_bytes"], 10 * 1024 ** 3)
        self.assertEqual(ds._config_upload({"upload": {"max_bytes": 123}}),
                         {"max_bytes": 123})
        for bad in ({"max_bytes": 0}, {"max_bytes": "x"}):
            with self.assertRaises(ValueError):
                ds._config_upload({"upload": bad})
        with self.assertRaises(ValueError):
            ds._config_upload({"upload": []})


    def test_share_edit_round_reopen_and_close(self):
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]], edit_limit=2)
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        item = self._share_files(page)[0]
        self.assertEqual(item["w"], 1)
        status, res = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "hello world", "mt": item["mt"], "editor": "alice"}, action)
        self.assertEqual(status, 200, res)
        self.assertEqual(res["used_round"], 1)
        with anon.open(base + share["path"] + "/f/0", timeout=5) as resp:
            self.assertEqual(resp.read(), b"hello world")
        status, used = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "again", "mt": res["mt"], "editor": "bob"}, action)
        self.assertEqual(status, 403, used)
        status, admin = self._json_call(
            opener, base, "/share/edit", {"id": share["id"], "action": "add"}, csrf)
        self.assertEqual(status, 200, admin)
        self.assertEqual(admin["edit_round"], 2)
        self.assertEqual(admin["remaining"], 1)
        self.assertTrue(admin["can_add"])        # 仍可再加一轮（未到 9）
        status, res2 = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "hello again", "mt": res["mt"], "editor": "bob"}, action)
        self.assertEqual(status, 200, res2)
        self._json_call(opener, base, "/share/edit",
                        {"id": share["id"], "action": "close"}, csrf)
        status, closed = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "nope", "mt": res2["mt"], "editor": "bob"}, action)
        self.assertEqual(status, 403, closed)
        # close 归零；再点 0 加一轮并开放。
        _status, listing = self._json_call(opener, base, "/shares", method="GET")
        item = next(it for it in listing["items"] if it["id"] == share["id"])
        self.assertEqual(item["remaining"], 0)
        self.assertFalse(item["edit_open"])
        self.assertTrue(item["can_add"])
        status, re = self._json_call(
            opener, base, "/share/edit", {"id": share["id"], "action": "add"}, csrf)
        self.assertEqual(status, 200, re)
        self.assertEqual(re["remaining"], 1)
        self.assertTrue(re["edit_open"])


    def test_share_edit_limit_bounds(self):
        """--edit 0-9；9 轮时未用完也不能再 +，列表返回 remaining/can_add。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        status, bad = self._json_call(
            opener, base, "/share",
            {"files": [keys["a.txt"]], "ttl": 3600, "code": "A3F9",
             "edit_limit": 10}, csrf)
        self.assertEqual(status, 400, bad)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]], edit_limit=9)
        status, add = self._json_call(
            opener, base, "/share/edit", {"id": share["id"], "action": "add"}, csrf)
        self.assertEqual(status, 409, add)
        _status, listing = self._json_call(opener, base, "/shares", method="GET")
        item = next(it for it in listing["items"] if it["id"] == share["id"])
        self.assertEqual(item["edit_limit"], 9)
        self.assertEqual(item["remaining"], 9)
        self.assertFalse(item["can_add"])


    def test_share_title_create_and_list(self):
        """分享标题 trim/折叠空白/去控制字符、40 字上限；/shares 返回；接收页顶栏可见。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]],
                                   title="  设计  稿\n")
        self.assertEqual(share.get("title"), "设计 稿")   # trim + 折叠空白 + 去换行
        _status, listing = self._json_call(opener, base, "/shares", method="GET")
        item = next(it for it in listing["items"] if it["id"] == share["id"])
        self.assertEqual(item["title"], "设计 稿")
        status, too_long = self._json_call(
            opener, base, "/share",
            {"files": [keys["a.txt"]], "ttl": 3600, "code": "B3F9",
             "title": "x" * 41}, csrf)
        self.assertEqual(status, 400, too_long)
        status, bad_type = self._json_call(
            opener, base, "/share",
            {"files": [keys["a.txt"]], "ttl": 3600, "code": "C3F9",
             "title": 123}, csrf)
        self.assertEqual(status, 400, bad_type)
        plain = self._create_share(opener, base, csrf, [keys["a.txt"]], code="D3F9")
        self.assertEqual(plain.get("title"), "")
        anon = self._opener()
        page, _action = self._share_unlock_view(anon, base, share)
        self.assertIn("<b>设计 稿</b>", page)
        page2, _a2 = self._share_unlock_view(anon, base, plain, code="D3F9")
        self.assertIn("<b>share</b>", page2)


    def test_share_task_toggle(self):
        """分享页 md 任务框——单标记翻转、不耗轮、无 revision；只读/close 拒绝。"""
        md = os.path.join(self.root1, "list.md")
        old = "- [ ] one\n- [x] two\n"
        new = "- [x] one\n- [x] two\n"
        with open(md, "w", encoding="utf-8") as fh:
            fh.write(old)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["list.md"]], edit_limit=1)
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        item = self._share_files(page)[0]
        self.assertEqual(item.get("tk"), 1)          # 编辑开放即可勾，不看剩余轮数
        status, res = self._json_call(anon, base, share["path"] + "/t/0",
                                      {"content": new, "mt": item["mt"]}, action)
        self.assertEqual(status, 200, res)
        with open(md, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), new)
        _s, listing = self._json_call(opener, base, "/shares", method="GET")
        row = next(it for it in listing["items"] if it["id"] == share["id"])
        self.assertEqual(row["remaining"], 1)        # 不消耗编辑轮
        _s, edited = self._json_call(opener, base, "/share/edited", method="GET")
        self.assertEqual(edited["items"], [])        # 不留 revision
        status, bad = self._json_call(anon, base, share["path"] + "/t/0",
                                      {"content": new + "extra\n",
                                       "mt": res["mt"]}, action)
        self.assertEqual(status, 400, bad)           # 夹带其他改动 = 全量改写，拒绝
        status, back = self._json_call(anon, base, share["path"] + "/t/0",
                                      {"content": old, "mt": res["mt"]}, action)
        self.assertEqual(status, 200, back)          # 不限次数
        self._json_call(opener, base, "/share/edit",
                        {"id": share["id"], "action": "close"}, csrf)
        status, closed = self._json_call(anon, base, share["path"] + "/t/0",
                                         {"content": new, "mt": back["mt"]}, action)
        self.assertEqual(status, 403, closed)        # close 之后不可勾
        plain = self._create_share(opener, base, csrf, [keys["list.md"]], code="B3F8")
        anon2 = self._opener()
        page2, act2 = self._share_unlock_view(anon2, base, plain, code="B3F8")
        item2 = self._share_files(page2)[0]
        self.assertEqual(item2.get("tk"), 0)         # 只读分享不开放
        status, ro = self._json_call(anon2, base, plain["path"] + "/t/0",
                                     {"content": new, "mt": item2["mt"]}, act2)
        self.assertEqual(status, 403, ro)


    def test_share_edit_guards(self):
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        with open(os.path.join(self.root1, "x.html"), "w", encoding="utf-8") as fh:
            fh.write("<b>x</b>")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf,
                                   [keys["a.txt"], keys["x.html"]], allow_edit=True)
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        files = self._share_files(page)
        by_name = {item["n"]: item for item in files.values()}
        self.assertEqual(by_name["a.txt"]["w"], 1)
        self.assertEqual(by_name["x.html"]["w"], 0)
        status, res = self._json_call(
            anon, base, share["path"] + "/w/1",
            {"content": "<b>y</b>", "mt": by_name["x.html"]["mt"], "editor": "x"}, action)
        self.assertEqual(status, 400, res)
        status, conflict = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "conflict", "mt": by_name["a.txt"]["mt"] - 10, "editor": "x"},
            action)
        self.assertEqual(status, 409, conflict)
        status, ok = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "ok", "mt": by_name["a.txt"]["mt"], "editor": "x"}, action)
        self.assertEqual(status, 200, ok)
        # /shares 同时下发 edited_count，供前端免刷新更新子行
        _s, listing = self._json_call(opener, base, "/shares", method="GET")
        self.assertGreaterEqual(int(listing.get("edited_count", 0)), 1)
        plain = self._create_share(opener, base, csrf, [keys["a.txt"]])
        anon2 = self._opener()
        page2, action2 = self._share_unlock_view(anon2, base, plain)
        item2 = self._share_files(page2)[0]
        self.assertEqual(item2["w"], 0)
        status, denied = self._json_call(
            anon2, base, plain["path"] + "/w/0",
            {"content": "no", "mt": item2["mt"], "editor": "x"}, action2)
        self.assertEqual(status, 403, denied)


    def test_share_edit_history_restore_delete(self):
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]], allow_edit=True)
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        item = self._share_files(page)[0]
        self._json_call(anon, base, share["path"] + "/w/0",
                        {"content": "hello world", "mt": item["mt"], "editor": "alice"},
                        action)
        status, history = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(status, 200, history)
        self.assertEqual(len(history["items"]), 1)
        rev = history["items"][0]
        with opener.open(base + "/share/revision/%d" % rev["id"], timeout=5) as resp:
            self.assertEqual(resp.read(), b"hello")
        status, _ = self._json_call(opener, base, "/share/restore",
                                    {"id": rev["id"]}, csrf)
        self.assertEqual(status, 200)
        with anon.open(base + share["path"] + "/f/0", timeout=5) as resp:
            self.assertEqual(resp.read(), b"hello")
        _status, history2 = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(len(history2["items"]), 2)   # pre_save + pre_restore
        self._json_call(opener, base, "/share/revision/delete",
                        {"ids": [rev["id"]]}, csrf)
        _status, history3 = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(len(history3["items"]), 1)
        self._json_call(opener, base, "/share/history/clear",
                        {"share_id": share["id"], "ord": 0}, csrf)
        _status, history4 = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(history4["items"], [])
        _status, edited = self._json_call(opener, base, "/share/edited", method="GET")
        self.assertEqual(edited["items"], [])


    def test_share_edit_failure_keeps_history_clean(self):
        """/mtime 409 / NaN 400 都不新增 revision，文件不变。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        share = self._create_share(opener, base, csrf,
                                   [self._share_keys(opener, base)["a.txt"]],
                                   allow_edit=True)
        anon = self._opener()
        _page, action = self._share_unlock_view(anon, base, share)
        status, res = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "stale", "mt": 0}, action)
        self.assertEqual(status, 409, res)
        _status, history = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(history["items"], [])
        with open(os.path.join(self.root1, "a.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "hello")
        status, res = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "nan", "mt": float("nan")}, action)
        self.assertEqual(status, 400, res)
        _status, history = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(history["items"], [])


    def test_share_restore_decode_failure_keeps_history_clean(self):
        """/restore 非法 UTF-8 不产生 pre_restore。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        share = self._create_share(opener, base, csrf,
                                   [self._share_keys(opener, base)["a.txt"]],
                                   allow_edit=True)
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        item = self._share_files(page)[0]
        status, _res = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "changed", "mt": item["mt"]}, action)
        self.assertEqual(status, 200)
        conn = sqlite3.connect(os.path.join(self.data, "peekserver.sqlite3"))
        try:
            rev_id, file_name = conn.execute(
                "SELECT id,file FROM share_revisions WHERE share_id=?",
                (share["id"],)).fetchone()
        finally:
            conn.close()
        rev_path = ds._share_revision_file(self.data, share["id"], file_name)
        self.assertTrue(rev_path)
        with open(rev_path, "wb") as fh:
            fh.write(b"\xff\xfe")
        status, _res = self._json_call(opener, base, "/share/restore",
                                       {"id": rev_id}, csrf)
        self.assertEqual(status, 400)
        _status, history = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(len(history["items"]), 1)
        with open(os.path.join(self.root1, "a.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "changed")


    def test_share_edit_rechecks_active_after_body(self):
        """/B2：慢 body 期间撤销链接，读完 body 必须 410 且不写盘。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        share = self._create_share(opener, base, csrf,
                                   [self._share_keys(opener, base)["a.txt"]],
                                   allow_edit=True)
        anon = self._opener()
        page, _action = self._share_unlock_view(anon, base, share)
        item = self._share_files(page)[0]
        payload = json.dumps({"content": "revoked", "mt": item["mt"]}).encode("utf-8")
        token = share["path"].rsplit("/", 1)[-1]
        sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        try:
            head = ("POST /s/%s/w/0 HTTP/1.0\r\nHost: 127.0.0.1\r\n"
                    "Content-Type: application/json\r\nContent-Length: %d\r\n\r\n"
                    % (token, len(payload))).encode("latin-1")
            sock.sendall(head + payload[:len(payload) // 2])
            time.sleep(0.3)
            status, _res = self._json_call(opener, base, "/share/revoke",
                                           {"ids": [share["id"]]}, csrf)
            self.assertEqual(status, 200)
            sock.sendall(payload[len(payload) // 2:])
            sock.settimeout(5)
            data = b""
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                data += chunk
        finally:
            sock.close()
        self.assertIn(b" 410 ", data.split(b"\r\n", 1)[0])
        with open(os.path.join(self.root1, "a.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "hello")
        _status, history = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(history["items"], [])


    def test_share_edit_round_is_atomic(self):
        """/B3：并发编辑同一轮只允许一个成功，历史只留一份。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        share = self._create_share(opener, base, csrf,
                                   [self._share_keys(opener, base)["a.txt"]],
                                   edit_limit=1)
        page, _action = self._share_unlock_view(self._opener(), base, share)
        item = self._share_files(page)[0]
        barrier = threading.Barrier(2)

        def do_edit():
            client = self._opener()
            barrier.wait(timeout=5)
            return self._json_call(
                client, base, share["path"] + "/w/0",
                {"content": "racer", "mt": item["mt"]})

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _i: do_edit(), range(2)))
        statuses = sorted(status for status, _body in results)
        self.assertEqual(statuses, [200, 403], results)
        with open(os.path.join(self.root1, "a.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "racer")
        _status, history = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(len(history["items"]), 1)


    def test_share_edited_archive_survives_clean(self):
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]], allow_edit=True)
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        item = self._share_files(page)[0]
        self._json_call(anon, base, share["path"] + "/w/0",
                        {"content": "edited", "mt": item["mt"], "editor": "alice"},
                        action)
        self._json_call(opener, base, "/share/revoke", {"ids": [share["id"]]}, csrf)
        self._json_call(opener, base, "/share/clean", {"ids": [share["id"]]}, csrf)
        _status, edited = self._json_call(opener, base, "/share/edited", method="GET")
        self.assertEqual(len(edited["items"]), 1)
        self.assertEqual(edited["items"][0]["name"], "a.txt")
        _status, history = self._json_call(
            opener, base, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(len(history["items"]), 1)


    def test_share_recipient_can_revoke_by_default(self):
        """接收方结束分享默认可用（链接即凭据，不再问 allow_revoke）。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello share")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]])
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        self.assertNotIn("提取码", page)
        status, payload = self._json_call(
            anon, base, share["path"] + "/revoke", {}, action, method="POST")
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("success"))
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(base + share["path"], timeout=5)
        self.assertEqual(ctx.exception.code, 410)


    def test_share_get_download_and_revoke(self):
        """GET 直达列表（无解锁页/无提取码），下载/zip/撤销不变。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello share")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]])

        status, listing = self._json_call(opener, base, "/shares", method="GET")
        self.assertEqual(status, 200)
        self.assertNotIn("code", listing["items"][0])
        self.assertTrue(listing["items"][0]["active"])

        anon = self._opener()
        with anon.open(base + share["path"], timeout=5) as resp:
            page = resp.read().decode("utf-8")
        self.assertEqual(resp.status, 200)
        self.assertIn("a.txt", page)
        self.assertIn("window.DS_SHARE_VIEW=1", page)
        self.assertIn("window.DS_SHARE_TTL=", page)
        self.assertIn("share-mode", page)
        self.assertIn("shareExp", page)
        self.assertIn("filter shared files", page)
        self.assertIn("download selected files", page)
        self.assertIn("filelist", page)
        self.assertIn("modified", page)
        self.assertNotIn("download all", page)
        self.assertNotIn("提取码", page)
        self.assertNotIn('name="code"', page)
        # 旧解锁路由直接 404，不再有第二因子。
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(urllib.request.Request(base + share["path"] + "/unlock",
                                             data=b"", method="POST"), timeout=5)
        self.assertEqual(ctx.exception.code, 404)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(urllib.request.Request(base + share["path"] + "/exit",
                                             data=b"{}", method="POST"), timeout=5)
        self.assertEqual(ctx.exception.code, 404)

        with anon.open(base + share["path"] + "/f/0", timeout=5) as resp:
            self.assertEqual(resp.read(), b"hello share")
            self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))
        with anon.open(base + share["path"] + "/zip", timeout=8) as resp:
            payload = resp.read()
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            self.assertEqual(zf.namelist(), ["a.txt"])
        with anon.open(base + share["path"] + "/zip?ords=0", timeout=8) as resp:
            payload = resp.read()
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            self.assertEqual(zf.namelist(), ["a.txt"])
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(base + share["path"] + "/zip?ords=999", timeout=8)
        self.assertEqual(ctx.exception.code, 404)

        status, payload = self._json_call(opener, base, "/share/revoke",
                                          {"id": share["id"]}, csrf)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["share_count"], 0)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(base + share["path"], timeout=5)
        self.assertEqual(ctx.exception.code, 410)
        status, listing = self._json_call(opener, base, "/shares", method="GET")
        self.assertTrue(listing["items"][0]["revoked"])


    def test_share_regenerate(self):
        """换 token（同清单/同到期），旧链接失效、新链接可用。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]])
        old = share["path"]
        status, data = self._json_call(opener, base, "/share/regenerate",
                                       {"id": share["id"]}, csrf)
        self.assertEqual(status, 200, data)
        self.assertNotEqual(data["path"], old)
        self.assertEqual(float(data["expires_at"]), float(share["expires_at"]))
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._opener().open(base + old, timeout=5)
        self.assertEqual(ctx.exception.code, 404)
        with self._opener().open(base + data["path"], timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("a.txt", resp.read().decode("utf-8"))
        status, listing = self._json_call(opener, base, "/shares", method="GET")
        item = next(it for it in listing["items"] if it["id"] == share["id"])
        self.assertEqual(item["path"], data["path"])


    def test_share_restart_wipes_links_but_keeps_archive(self):
        """重启释放 shares/share_items；edited 归档仍可列表与恢复。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]],
                                   allow_edit=True)
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        item = self._share_files(page)[0]
        status, res = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "hello edited", "mt": item["mt"]}, action)
        self.assertEqual(status, 200, res)

        proc.terminate()
        proc.wait(timeout=5)

        _proc2, port2 = self._start()
        base2 = "http://127.0.0.1:%d" % port2
        opener2 = self._login(port2)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._opener().open(base2 + share["path"], timeout=5)
        self.assertEqual(ctx.exception.code, 404)
        status, data = self._json_call(opener2, base2, "/shares", method="GET")
        self.assertEqual(status, 200, data)
        self.assertEqual(data["items"], [])
        status, edited = self._json_call(opener2, base2, "/share/edited", method="GET")
        self.assertEqual(status, 200, edited)
        self.assertEqual(len(edited["items"]), 1)
        self.assertEqual(edited["items"][0]["name"], "a.txt")
        status, hist = self._json_call(
            opener2, base2, "/share/history?id=%d" % share["id"], method="GET")
        self.assertEqual(status, 200, hist)
        self.assertEqual(len(hist["items"]), 1)
        revision_id = hist["items"][0]["id"]
        csrf2 = self._csrf(opener2, base2)
        status, restored = self._json_call(
            opener2, base2, "/share/restore", {"id": revision_id}, csrf2)
        self.assertEqual(status, 200, restored)
        _proc2.terminate()
        _proc2.wait(timeout=5)
        err2 = _proc2.stderr.read() or ""
        self.assertIn("已释放 1 条链接", err2)


    def test_link_manifest(self):
        """JSON manifest（Accept 与 ?format=json）、send/receive、404/410。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        inbox = os.path.join(self.root1, "inbox")
        os.makedirs(inbox)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]])
        for url, headers in (
                (base + share["path"] + "?format=json", {}),
                (base + share["path"], {"Accept": "application/json"})):
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.headers.get_content_type(), "application/json")
                self.assertIn("no-store", resp.headers.get("Cache-Control", ""))
                data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(data["api"], 1)
            self.assertEqual(data["mode"], "send")
            self.assertEqual(data["count"], 1)
            self.assertEqual(data["files"][0]["name"], "a.txt")
            self.assertEqual(data["files"][0]["url"], share["path"] + "/f/0")
            self.assertEqual(data["download_all"], share["path"] + "/zip")

        dir_id = self._dir_ids(self._page(opener, base))[inbox]
        recv = self._create_receive(opener, base, csrf, dir_id, size=16)
        with urllib.request.urlopen(base + recv["path"] + "?format=json", timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(data["mode"], "receive")
        self.assertEqual(int(data["cap_bytes"]), 16 * 1024 ** 3)
        self.assertEqual(int(data["used_bytes"]), 0)
        self.assertEqual(int(data["max_files"]), 1000)
        self.assertIn("naming", data)
        self.assertNotIn("target", data)

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(base + "/s/nope?format=json", timeout=5)
        self.assertEqual(ctx.exception.code, 404)
        self.assertEqual(json.loads(ctx.exception.read().decode())["success"], False)

        status, payload = self._json_call(opener, base, "/share/revoke",
                                          {"ids": [share["id"]]}, csrf)
        self.assertEqual(status, 200, payload)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(base + share["path"] + "?format=json", timeout=5)
        self.assertEqual(ctx.exception.code, 410)
        self.assertEqual(json.loads(ctx.exception.read().decode())["success"], False)


    def test_link_cli_info_pull_push(self):
        """link info/pull/push 端到端；方向错配报错。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("alpha")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]])
        out = os.path.join(self._tmp.name, "out")
        cmd = [sys.executable, "peekserver.py", "link"]

        def run(*argv):
            return subprocess.run(cmd + list(argv), capture_output=True, text=True,
                                  timeout=60)

        r = run("info", base + share["path"], "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        info = json.loads(r.stdout)
        self.assertEqual(info["mode"], "send")
        self.assertEqual(info["files"][0]["name"], "a.txt")

        r = run("pull", base + share["path"], "--into", out, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(os.listdir(out)), ["a.txt"])
        with open(os.path.join(out, "a.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "alpha")
        r = run("pull", base + share["path"], "--into", out, "--json")
        self.assertEqual(r.returncode, 1, "默认不覆盖已存在文件")
        r = run("pull", base + share["path"], "--into", out, "--skip-existing", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)

        roots = self._root_ids(self._page(opener, base))
        recv = self._create_receive(opener, base, csrf, list(roots.values())[0])
        local = os.path.join(self._tmp.name, "up.txt")
        with open(local, "w", encoding="utf-8") as fh:
            fh.write("upload")
        r = run("push", base + recv["path"], local, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        pushed = json.loads(r.stdout)["uploaded"][0]
        self.assertTrue(pushed["name"].startswith("up-"))
        self.assertTrue(os.path.isfile(os.path.join(self.root1, pushed["name"])))
        r = run("push", base + share["path"], local)
        self.assertEqual(r.returncode, 1)
        r = run("pull", base + recv["path"], "--into", out)
        self.assertEqual(r.returncode, 1)


    def test_link_zip_extract_guards(self):
        """CLI 解包拒绝 zip-slip 与符号链接。"""
        with tempfile.TemporaryDirectory() as tmp:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("../evil.txt", "x")
            with zipfile.ZipFile(buf) as zf:
                with self.assertRaises(ValueError):
                    ds._link_zip_extract(zf, tmp)
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                info = zipfile.ZipInfo("link")
                info.external_attr = 0o120777 << 16
                zf.writestr(info, "target")
            with zipfile.ZipFile(buf) as zf:
                with self.assertRaises(ValueError):
                    ds._link_zip_extract(zf, tmp)
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("ok.txt", "ok")
            with zipfile.ZipFile(buf) as zf:
                paths = ds._link_zip_extract(zf, tmp)
            self.assertEqual(len(paths), 1)
            self.assertTrue(os.path.isfile(os.path.join(tmp, "ok.txt")))


    def test_link_zip_extract_rejects_symlink_targets(self):
        """/预置目标/父目录软链都不跟随，正常解压不回归。"""
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as out:
            secret = os.path.join(out, "secret.txt")
            with open(secret, "w", encoding="utf-8") as fh:
                fh.write("SAFE")
            os.symlink(secret, os.path.join(tmp, "evil.txt"))
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("evil.txt", "PWN")
            with zipfile.ZipFile(buf) as zf:
                with self.assertRaises(ValueError):
                    ds._link_zip_extract(zf, tmp)
                with self.assertRaises(ValueError):
                    ds._link_zip_extract(zf, tmp, overwrite=True)
            with open(secret, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "SAFE")
            os.symlink(out, os.path.join(tmp, "sub"))
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as zf:
                zf.writestr("sub/x.txt", "PWN")
            with zipfile.ZipFile(buf) as zf:
                with self.assertRaises(ValueError):
                    ds._link_zip_extract(zf, tmp)
            self.assertFalse(os.path.exists(os.path.join(out, "x.txt")))


    def test_link_download_rejects_part_symlink(self):
        """/预置 .part 软链不被跟随；正常下载仍可用。"""
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as out:
            secret = os.path.join(out, "secret.txt")
            with open(secret, "w", encoding="utf-8") as fh:
                fh.write("SAFE")
            dest = os.path.join(tmp, "file.txt")
            os.symlink(secret, dest + ".part")
            with self.assertRaises(ValueError):
                ds._link_download("data:text/plain,hello", dest)
            with open(secret, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "SAFE")
            self.assertFalse(os.path.exists(dest))
            os.unlink(dest + ".part")
            ds._link_download("data:text/plain,hello", dest, expected=5)
            with open(dest, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "hello")


    def test_zip_write_rechecks_planned_paths(self):
        """/plan 后文件被换成软链/FIFO，打包跳过且不读根外内容。"""
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as out:
            ok = os.path.join(root, "ok.txt")
            with open(ok, "w", encoding="utf-8") as fh:
                fh.write("OK")
            secret = os.path.join(out, "secret.txt")
            with open(secret, "w", encoding="utf-8") as fh:
                fh.write("SECRET")
            link = os.path.join(root, "link.txt")
            os.symlink(secret, link)
            fifo = os.path.join(root, "fifo")
            if hasattr(os, "mkfifo"):
                os.mkfifo(fifo)
            st = {"service": True, "roots_real": [os.path.realpath(root)],
                  "files": {}}
            handler = object.__new__(ds._PreviewHandler)
            handler.wfile = io.BytesIO()
            handler.command = "GET"
            picked = [ok, link] + ([fifo] if os.path.exists(fifo) else [])
            ds._PreviewHandler._write_zip(handler, st, picked, ())
            with zipfile.ZipFile(io.BytesIO(handler.wfile.getvalue())) as zf:
                self.assertEqual(zf.namelist(), ["ok.txt"])
                self.assertEqual(zf.read("ok.txt"), b"OK")


    def test_download_unicode_filename_fallback(self):
        """中文名下载的 ASCII 回退是 download.<ext>，filename* 仍带原名。"""
        self.assertEqual(ds._download_ascii_name("a.txt"), "a.txt")
        self.assertEqual(ds._download_ascii_name("我想了下.md"), "download.md")
        self.assertEqual(ds._download_ascii_name("файл.txt"), "download.txt")
        with open(os.path.join(self.root1, "我想了下.md"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["我想了下.md"]])
        with self._opener().open(base + share["path"] + "/f/0", timeout=5) as resp:
            cd = resp.headers.get("Content-Disposition", "")
        self.assertIn('filename="download.md"', cd)
        self.assertIn("filename*=UTF-8''", cd)


    def test_share_preview_safe_types(self):
        """分享页只读预览 txt/img/audio/video；HTML/SVG/PDF 仍下载。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello preview")
        with open(os.path.join(self.root1, "pic.png"), "wb") as fh:
            fh.write(_real_png_bytes())
        with open(os.path.join(self.root1, "tone.wav"), "wb") as fh:
            fh.write(_wav_bytes())
        for name, data in (
                ("x.svg", b"<svg xmlns='http://www.w3.org/2000/svg'/>"),
                ("x.html", b"<html><script>alert(1)</script></html>"),
                ("doc.pdf", b"%PDF-1.4\n")):
            with open(os.path.join(self.root1, name), "wb") as fh:
                fh.write(data)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        names = ["a.txt", "pic.png", "tone.wav", "x.svg", "x.html", "doc.pdf"]
        share = self._create_share(opener, base, csrf, [keys[n] for n in names])
        anon = self._opener()
        with anon.open(base + share["path"], timeout=5) as resp:
            page = resp.read().decode("utf-8")
            csp = resp.headers.get("Content-Security-Policy", "")
        self.assertIn("default-src 'none'", csp)
        self.assertIn("img-src 'self' data:", csp)
        self.assertIn("script-src 'nonce-", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("frame-src 'self'", csp)
        self.assertIn("connect-src 'self'", csp)
        self.assertIn("media-src 'self'", csp)
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        page_nonce = re.search(r'<script nonce="([a-f0-9]+)"', page).group(1)
        self.assertIn("nonce-%s" % page_nonce, csp)
        match = re.search(r"window\.DS_FILES=(\[.*?\]);", page, re.S)
        self.assertIsNotNone(match)
        files = {item["n"]: item for item in json.loads(match.group(1))}
        for name in ("a.txt", "pic.png", "tone.wav"):
            self.assertEqual(files[name]["dl"], 0, files[name])
            self.assertIn("/p/", files[name]["u"])
        for name in ("x.svg", "x.html", "doc.pdf"):
            self.assertEqual(files[name]["dl"], 1, files[name])
            self.assertEqual(files[name]["u"], "#")
        self.assertIn("SHARE_VIEW&&x0&&x0.dl", page)   # 翻页兜底下载
        self.assertIn("lbSet=lbSet.filter", page)     # 只在可预览项里翻页
        self.assertIn("if(SHARE_VIEW)return;", page)  # 反查失败也不塞非预览项
        self.assertIn("location.href=_dlx.d||_dlx.u", page)  # 分享下载走 d

        with anon.open(base + share["path"] + "/p/" + files["a.txt"]["k"],
                       timeout=5) as resp:
            self.assertEqual(resp.read(), b"hello preview")
            self.assertNotIn("attachment", resp.headers.get("Content-Disposition", ""))
            self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
        with anon.open(base + share["path"] + "/p/" + files["pic.png"]["k"],
                       timeout=5) as resp:
            self.assertEqual(resp.headers.get("Content-Type"), "image/png")
            self.assertNotIn("attachment", resp.headers.get("Content-Disposition", ""))
        with anon.open(base + share["path"] + "/p/" + files["tone.wav"]["k"],
                       timeout=5) as resp:
            self.assertTrue(resp.headers.get("Content-Type", "").startswith("audio/"))
        for name in ("x.svg", "x.html", "doc.pdf"):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                anon.open(base + share["path"] + "/p/" + files[name]["k"], timeout=5)
            self.assertEqual(ctx.exception.code, 404)
        with anon.open(base + share["path"] + "/f/" + files["a.txt"]["k"],
                       timeout=5) as resp:
            self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))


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


    def test_share_expiry(self):
        """到期 410；码锁定逻辑已随提取码删除。"""
        with open(os.path.join(self.root1, "b.txt"), "w", encoding="utf-8") as fh:
            fh.write("x")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["b.txt"]])

        anon = self._opener()
        conn = ds._auth_connect(self.data)
        try:
            conn.execute("UPDATE shares SET expires_at=? WHERE id=?",
                         (time.time() - 1, share["id"]))
            conn.commit()
        finally:
            conn.close()
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(base + share["path"], timeout=5)
        self.assertEqual(ctx.exception.code, 410)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(base + share["path"] + "/f/0", timeout=5)
        self.assertEqual(ctx.exception.code, 410)


    def test_share_rejects_bad_input_and_anonymous_create(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        for files, ttl, expected in (
                (["nope"], 3600, 404),
                ([], 3600, 400),
                ([], 0, 400)):
            status, payload = self._json_call(
                opener, base, "/share", {"files": files, "ttl": ttl}, csrf)
            self.assertEqual(status, expected, payload)

        anon = self._opener()
        status, _payload = self._json_call(
            anon, base, "/share", {"files": [], "ttl": 3600})
        self.assertEqual(status, 401)


    def test_link_receive_create_upload_and_capacity(self):
        inbox = os.path.join(self.root1, "inbox")
        os.makedirs(inbox)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        page = self._page(opener, base)
        dir_id = self._dir_ids(page)[inbox]
        share = self._create_receive(opener, base, csrf, dir_id, size=8,
                                     code="A3F9", title="drop")
        self.assertIn("inbox", share.get("target", ""))
        anon = self._opener()
        recv_page, acsrf = self._share_unlock_view(anon, base, share)
        self.assertIn("window.DS_RECV_VIEW=1", recv_page)
        self.assertIn('id="recvCap"', recv_page)
        self.assertIn("available", recv_page)
        self.assertNotIn(self.root1, recv_page)
        self.assertNotIn("inbox", recv_page)
        status, res = self._share_upload(
            anon, base, share, acsrf, "photo.txt", b"hello")
        self.assertEqual(status, 200, res)
        self.assertEqual(int(res.get("recv_files")), 1)
        self.assertEqual(int(res.get("recv_bytes")), 5)
        self.assertEqual(int(res.get("recv_cap")), 8 * 1024 ** 3)
        name = res.get("name", "")
        self.assertRegex(name, r"^photo-\d{8}-\d{6}-[a-z0-9]{4}\.txt$")
        with open(os.path.join(inbox, name), "rb") as fh:
            self.assertEqual(fh.read(), b"hello")
        status, res2 = self._share_upload(
            anon, base, share, acsrf, "photo.txt", b"world")
        self.assertEqual(status, 200, res2)
        name2 = res2["name"]
        self.assertNotEqual(name, name2)
        self.assertTrue(os.path.isfile(os.path.join(inbox, name2)))
        with anon.open(base + share["path"], timeout=5) as resp:
            recv_page2 = resp.read().decode("utf-8")
        self.assertIn("window.DS_RECV_BYTES=10", recv_page2)
        self.assertIn("window.DS_RECV_FILES=2", recv_page2)
        for rest in ("/f/0", "/zip"):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                anon.open(base + share["path"] + rest, timeout=5)
            self.assertEqual(ctx.exception.code, 404)


    def test_link_receive_oversize_closes_connection_and_stays_healthy(self):
        inbox = os.path.join(self.root1, "inbox")
        os.makedirs(inbox)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        dir_id = self._dir_ids(self._page(opener, base))[inbox]
        share = self._create_receive(opener, base, csrf, dir_id)
        anon = self._opener()
        _page, acsrf = self._share_unlock_view(anon, base, share)
        conn = ds._auth_connect(self.data)
        try:
            conn.execute("UPDATE shares SET recv_cap=10 WHERE id=?", (share["id"],))
            conn.commit()
        finally:
            conn.close()
        raw = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            raw.putrequest("POST", share["path"] + "/u")
            raw.putheader("Cookie", self._cookie_header(anon))
            raw.putheader("X-CSRF-Token", acsrf)
            raw.putheader("Content-Type", "multipart/form-data; boundary=----x")
            raw.putheader("Content-Length", str(10 ** 9))
            raw.endheaders()
            resp = raw.getresponse()
            self.assertEqual(resp.status, 413)
            self.assertEqual((resp.getheader("Connection") or "").lower(), "close")
            resp.read()
        finally:
            raw.close()
        with urllib.request.urlopen(base + "/healthz", timeout=3) as resp:
            self.assertEqual(resp.status, 200)


    def test_link_receive_speed_create_and_validation(self):
        inbox = os.path.join(self.root1, "inbox")
        os.makedirs(inbox)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        dir_id = self._dir_ids(self._page(opener, base))[inbox]
        share = self._create_receive(opener, base, csrf, dir_id, speed=50)
        self.assertEqual(int(share.get("recv_speed")), 50)
        lim = ds._share_recv_limiter(share["id"], 50)
        self.assertIs(lim, ds._share_recv_limiter(share["id"], 50))
        self.assertIsNone(ds._share_recv_limiter(share["id"], 0))
        status, payload = self._json_call(
            opener, base, "/share",
            {"mode": "receive", "dir": dir_id, "ttl": 3600, "code": "A3F9",
             "size": 8, "speed": 31}, csrf)
        self.assertEqual(status, 400, payload)
        _page, _acsrf = self._share_unlock_view(self._opener(), base, share)


    def test_recv_upload_budget_capped_by_free_space(self):
        """receive 的实际写入上限 = min(剩余容量, 磁盘余量-留白)。"""
        margin = ds._UPLOAD_FREE_MARGIN
        self.assertEqual(ds._recv_upload_budget(8 * 1024 ** 3, None),
                         (8 * 1024 ** 3, False))
        self.assertEqual(ds._recv_upload_budget(8 * 1024 ** 3, 1024 ** 3),
                         (1024 ** 3 - margin, True))
        self.assertEqual(ds._recv_upload_budget(8 * 1024 ** 3, 1024)[0], 0)


    def test_link_receive_without_csrf(self):
        """receive 上传不再要分享 CSRF；token 即凭据。"""
        inbox = os.path.join(self.root1, "inbox")
        os.makedirs(inbox)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        dir_id = self._dir_ids(self._page(opener, base))[inbox]
        share = self._create_receive(opener, base, csrf, dir_id)
        anon = self._opener()
        status, res = self._share_upload(anon, base, share, "", "a.txt", b"x")
        self.assertEqual(status, 200, res)
        status, res = self._json_call(opener, base, "/share/revoke",
                                      {"ids": [share["id"]]}, csrf)
        self.assertEqual(status, 200, res)
        status, res = self._share_upload(anon, base, share, "", "b.txt", b"y")
        self.assertEqual(status, 410, res)


    def test_link_receive_size_count_and_target_guards(self):
        inbox = os.path.join(self.root1, "inbox")
        os.makedirs(inbox)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        dir_id = self._dir_ids(self._page(opener, base))[inbox]
        share = self._create_receive(opener, base, csrf, dir_id)
        anon = self._opener()
        _page, acsrf = self._share_unlock_view(anon, base, share)
        conn = ds._auth_connect(self.data)
        try:
            conn.execute("UPDATE shares SET recv_cap=10 WHERE id=?", (share["id"],))
            conn.commit()
        finally:
            conn.close()
        status, res = self._share_upload(anon, base, share, acsrf, "big.txt",
                                         b"0123456789ABCDEF")
        self.assertEqual(status, 413, res)
        conn = ds._auth_connect(self.data)
        try:
            conn.execute("UPDATE shares SET recv_cap=?, recv_files=1000 WHERE id=?",
                         (8 * 1024 ** 3, share["id"]))
            conn.commit()
        finally:
            conn.close()
        status, res = self._share_upload(anon, base, share, acsrf, "many.txt", b"x")
        self.assertEqual(status, 413, res)
        conn = ds._auth_connect(self.data)
        try:
            conn.execute("UPDATE shares SET recv_files=0 WHERE id=?", (share["id"],))
            conn.commit()
        finally:
            conn.close()
        os.rmdir(inbox)
        status, res = self._share_upload(anon, base, share, acsrf, "gone.txt", b"x")
        self.assertEqual(status, 410, res)
        for body in ({"mode": "receive", "dir": dir_id, "ttl": 3600,
                      "code": "A3F9", "size": 1},
                     {"mode": "receive", "dir": dir_id, "ttl": 3600,
                      "code": "A3F9", "size": 32},
                     {"mode": "send", "dir": dir_id, "ttl": 3600,
                      "code": "A3F9", "size": 8}):
            status, _res = self._json_call(opener, base, "/share", body, csrf)
            self.assertIn(status, (400, 403), body)


    def test_link_ui_contract(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        self.assertIn('id="shareBtn"', page)
        self.assertIn(">link</button>", page)
        self.assertIn('id="lbShare"', page)
        self.assertIn("send/receive", page)
        self.assertIn("receive into", page)
        self.assertIn("--size", page)
        self.assertIn('id="recvFile"', page)
        self.assertIn("available", page)
        self.assertIn('"links"', page)
        self.assertIn("no links yet", page)
        self.assertIn("window.DS_RECV_VIEW=0", page)
        self.assertIn('id="recvCap"', page)
        self.assertIn('id="shareSpeedTok"', page)
        self.assertIn("MAKE_SPEED_MB", page)
        self.assertIn("payload.speed=MAKE_SPEED_MB", page)
        self.assertIn("upStart(fi.files,{recv:true})", page)
        self.assertIn("html.share-mode.recv-mode #upCancel", page)
        self.assertIn("UP.recv", page)
        self.assertNotIn("recvUploadFiles", page)
        self.assertNotIn("RECV_UP", page)
        self.assertIn('id="shareSelStat"', page)
        self.assertIn("shareSelStat\").hidden=true", page)
        self.assertIn("receive · ", page)
        self.assertIn(".smpath .lmode span:not(.on)", page)
        self.assertIn("min-height:180px", page)
        with open(os.path.join(self.root1, "not-a-receive.txt"), "w",
                  encoding="utf-8") as fh:
            fh.write("x")


    def test_link_receive_management_row(self):
        inbox = os.path.join(self.root1, "inbox")
        os.makedirs(inbox)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        dir_id = self._dir_ids(self._page(opener, base))[inbox]
        share = self._create_receive(opener, base, csrf, dir_id, size=16,
                                     title="drop")
        status, data = self._json_call(opener, base, "/shares", method="GET")
        self.assertEqual(status, 200, data)
        item = next(it for it in data["items"] if it["id"] == share["id"])
        self.assertEqual(item["mode"], "receive")
        self.assertIn("inbox", item["target"])
        self.assertEqual(int(item["recv_cap"]), 16 * 1024 ** 3)
        self.assertEqual(int(item["recv_bytes"]), 0)
        self.assertEqual(int(item["count"]), 0)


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


    def test_share_receive_target_guards_unit(self):
        inbox = os.path.join(self.root1, "inbox")
        os.makedirs(inbox)
        st = {"roots_real": [self.root1], "root_read_only": {}}
        root_hash = hashlib.sha256(self.root1.encode("utf-8")).hexdigest()
        share = {"mode": "receive", "target_alias": "r1", "target_rel": "inbox",
                 "target_root_hash": root_hash}
        self.assertEqual(ds._share_receive_target(st, share),
                         os.path.realpath(inbox))
        for rel in (".trash", ".trash/x", ".peek", ".peek/x", "../x", "/x"):
            bad = dict(share, target_rel=rel)
            self.assertIsNone(ds._share_receive_target(st, bad), rel)
        self.assertIsNone(ds._share_receive_target(
            st, dict(share, target_root_hash="bad")))
        self.assertIsNone(ds._share_receive_target(
            {"roots_real": [self.root1], "root_read_only": {self.root1: True}},
            share))
        self.assertIsNone(ds._share_receive_target(
            st, dict(share, target_rel="missing")))
        self.assertEqual(ds._share_receive_target(st, dict(share, target_rel="")),
                         os.path.realpath(self.root1))


    def test_share_bulk_revoke_and_clean(self):
        with open(os.path.join(self.root1, "keep.txt"), "w", encoding="utf-8") as fh:
            fh.write("keep")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        first = self._create_share(opener, base, csrf, [keys["keep.txt"]])
        second = self._create_share(opener, base, csrf, [keys["keep.txt"]])

        status, payload = self._json_call(
            opener, base, "/share/revoke",
            {"ids": [first["id"], second["id"]]}, csrf)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["done"], 2)
        self.assertEqual(payload["share_count"], 0)
        _status, listing = self._json_call(opener, base, "/shares", method="GET")
        self.assertTrue(all(it["revoked"] for it in listing["items"]))

        status, payload = self._json_call(
            opener, base, "/share/clean",
            {"ids": [first["id"], second["id"]]}, csrf)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["done"], 2)
        _status, listing = self._json_call(opener, base, "/shares", method="GET")
        self.assertEqual(listing["items"], [])

        active = self._create_share(opener, base, csrf, [keys["keep.txt"]])
        status, payload = self._json_call(
            opener, base, "/share/clean", {"ids": [active["id"]]}, csrf)
        self.assertEqual(status, 200, payload)
        self.assertEqual(payload["done"], 0)
        self.assertEqual(len(payload["errors"]), 1)
        _status, listing = self._json_call(opener, base, "/shares", method="GET")
        self.assertEqual(len(listing["items"]), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.root1, "keep.txt")))


    def test_share_ui_contract(self):
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        page = self._page(self._login(port), base)
        self.assertIn("window.DS_SHARE_COUNT=0", page)
        self.assertIn('id="shareBtn"', page)
        self.assertIn('id="shareOv"', page)
        # share 撤销/重生成/清理改命令栏 confirm，旧弹层不再存在
        self.assertNotIn('id="shareDelOv"', page)
        self.assertNotIn('id="shareCleanOv"', page)
        self.assertIn('id="cmdAsk"', page)
        self.assertIn('id="confirmCancel"', page)
        self.assertIn('id="confirmOk"', page)
        self.assertIn('startConfirm({mode:"revoke:"', page)
        self.assertIn('startConfirm({mode:"regenerate:"', page)
        self.assertIn('startConfirm({mode:"clean:"', page)
        self.assertIn('id="shareCopyBtn"', page)
        self.assertIn('id="shareCurlBtn"', page)
        self.assertIn('id="shareCopyCurl"', page)
        self.assertIn("function shareCurlCmd", page)
        self.assertIn("curl -fL", page)
        self.assertIn('id="shareRevokeBtn"', page)
        self.assertIn('id="shareCleanBtn"', page)
        self.assertIn("data-shares", page)
        self.assertIn("system", page)
        self.assertNotIn("data-share-copy", page)
        self.assertIn("shareTtlTok", page)
        self.assertIn("shareRegenBtn", page)
        self.assertNotIn("shareCodeTok", page)
        self.assertNotIn("shareAllowClose", page)
        # 结束分享改 #acctMenu 内两步（acctAsk("share")）
        self.assertNotIn("shareCloseOv", page)
        self.assertNotIn("shareCloseOk", page)
        self.assertIn('id="acctConfirm"', page)
        self.assertIn('id="acctCancel"', page)
        self.assertIn('acctAsk("share",$("acctBtn"))', page)
        # share-mode 不能把红/绿点的 pointer-events 一起关掉（黄点仍装饰）。
        self.assertIn("html.share-mode #acctBtn", page)
        self.assertIn("id=\"shareCreateStatus\"", page)
        self.assertIn("id=\"shareEditGroup\"", page)
        self.assertIn("id=\"shareEditTok\"", page)
        self.assertIn("--edit", page)
        self.assertIn('id="shareTtlText"', page)
        self.assertIn(".smcmd .tok", page)
        self.assertIn("sharemb", page)
        self.assertIn("smcmd", page)
        self.assertIn("smrow", page)
        self.assertIn("shareCmd", page)
        self.assertIn("shareTtlText", page)
        self.assertIn("peekserver link send", page)
        self.assertIn("peekserver link ", page)
        self.assertIn('recv?"receive":"send"', page)
        self.assertIn('id="shareCmdPaths"', page)
        self.assertIn("function shareCmdPathsText", page)
        self.assertIn("--title", page)
        self.assertIn('id="lbShare"', page)
        self.assertIn('class="pvtog" id="lbShare"', page)
        # 预览头 online 开关；pv/pvn 双 token
        self.assertIn('id="lbNet"', page)
        self.assertIn(">online</button>", page)
        self.assertIn("function _syncNetBtn", page)
        self.assertIn("function _lbToggleNet", page)
        self.assertIn("PV_NET&&x.pvn?x.pvn:x.pv", page)
        self.assertIn("function openSharePreview", page)
        self.assertIn("defaultEdit:true", page)
        # 标题空位、Enter 直建、按内容变宽；列宽回 token、两行 1.2 行距、相对时间
        self.assertIn('id="shareTitleIn"', page)
        self.assertIn('placeholder="title"', page)
        self.assertIn('maxlength="40"', page)
        self.assertIn("function shareTitleFit", page)
        self.assertIn('e.target.id==="shareTitleIn"', page)
        self.assertIn("title:title,", page)
        self.assertIn(".smcmd .share-title{", page)
        self.assertIn("#content table.sharelist th:nth-child(2){ width:auto; }", page)
        self.assertIn("#content table.sharelist td.name bdi{ display:block; line-height:1.2; }",
                      page)
        self.assertIn("line-height:1.2; margin-top:1px;", page)
        self.assertIn("fmtRel(it.created_at)", page)
        self.assertIn('var title=(it.title||"").trim();', page)
        # 所有弹窗用红点关闭；分享页任务勾选走受限路由
        # 确认类弹层全部收进命令栏/菜单，只剩 conflictOv + shareHistoryOv 两个
        self.assertEqual(page.count('<div class="mhd"><span class="dots"'), 0)
        self.assertEqual(page.count('<span class="mhd-mark"'), 2)
        self.assertEqual(page.count('class="mx" data-close='), 2)
        self.assertIn('class="mx" data-close="conflictOv"', page)
        self.assertIn('class="mx" data-close="shareHistoryOv"', page)
        self.assertIn('id="utilClose"', page)
        self.assertIn('id="utilPane"', page)
        self.assertNotIn('class="x" data-close="shareOv"', page)
        self.assertIn('SHARE_VIEW?("/t/"+', page)
        self.assertIn("SHARE_VIEW&&x.tk", page)
        # 工具 pane 第二层与列表表头同 26px
        self.assertIn(".smtb{\n  /* ", page)
        self.assertIn("height:26px;", page)
        self.assertIn("min-height:var(--cmdbar-h); padding:0 var(--space-3);", page)
        self.assertIn(".modal .mhd{\n  /* ", page)
        self.assertIn("font-size:var(--text-md); line-height:1.2;", page)


    def test_system_tree_and_edited_table_contract(self):
        """SYSTEM 复用 DIR 树；edited 表接入勾选/列对齐与批量删归档。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        page = self._page(self._login(port), base)
        self.assertIn("function sysRow", page)
        self.assertIn("data-sys-tree", page)
        self.assertIn("SYS_OPEN={shares:1}", page)
        self.assertIn("if(hasEdited&&SYS_OPEN.shares)", page)
        self.assertIn('id="editDeleteBtn"', page)
        # 批量删归档改命令栏 confirm（delete revisions:），旧 editDelOv 弹层删除
        self.assertNotIn('id="editDelOv"', page)
        self.assertIn('startConfirm({mode:"delete revisions:"', page)
        self.assertIn("data-edited-pick", page)
        self.assertIn("c-text c-share", page)
        self.assertIn("c-vers", page)
        self.assertIn("editedKey(it)", page)
        self.assertNotIn('edRow.classList.add("child")', page)
        self.assertIn("--foot-h", page)
        self.assertIn("min-height:var(--foot-h)", page)
        self.assertIn("filelist trashlist", page)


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
        # 命令栏 confirm 态
        self.assertEqual(r["armed"]["mode"], "trash:", r["armed"])
        self.assertFalse(r["armed"]["askHidden"], r["armed"])
        self.assertIn("回收站", r["armed"]["ask"], r["armed"])
        self.assertTrue(r["armed"]["qHidden"], "确认态应隐藏 #q")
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


    def test_share_html_is_attachment_and_log_redacted(self):
        with open(os.path.join(self.root1, "x.html"), "w", encoding="utf-8") as fh:
            fh.write("<script>alert(1)</script>")
        proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["x.html"]])
        token = share["path"].rsplit("/", 1)[-1]

        anon = self._opener()
        with anon.open(base + share["path"], timeout=5) as resp:
            resp.read()
            self.assertIn("noindex", resp.headers.get("X-Robots-Tag", ""))
            self.assertIn("default-src 'none'", resp.headers.get("Content-Security-Policy", ""))
        with anon.open(base + share["path"] + "/f/0", timeout=5) as resp:
            self.assertEqual(resp.read(), b"<script>alert(1)</script>")
            self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))
            self.assertNotIn("inline", resp.headers.get("Content-Disposition", ""))

        proc.terminate()
        proc.wait(timeout=5)
        err = proc.stderr.read() or ""
        self.assertNotIn(token, err)
        self.assertIn("/s/<redacted>", err)


    def test_access_log_redacts_pv_and_apps_tokens(self):
        """/pv 与 /apps 的 bearer token 不得明文进 [http] 日志。"""
        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            ds._ServiceHandler.log_message(
                object(),
                '"GET /pv/1795000000.1.cmVsZQ.c2ln/r1/x.html HTTP/1.1" %s', "200")
            ds._ServiceHandler.log_message(
                object(),
                '"GET /apps/chat-demo/1795000000.abc123/static/x.js HTTP/1.1" %s',
                "200")
        err = buf.getvalue()
        self.assertNotIn("1795000000.1.cmVsZQ.c2ln", err)
        self.assertNotIn("1795000000.abc123", err)
        self.assertIn("/pv/<redacted>", err)
        self.assertIn("/apps/chat-demo/<redacted>", err)


    def test_share_resolve_uses_root_hash_not_alias_order(self):
        """根顺序变化时，send 分享必须按根指纹解析，不能落到另一个根的同名文件。"""
        p1 = os.path.join(self.root1, "same.txt")
        p2 = os.path.join(self.root2, "same.txt")
        for path, body in ((p1, "one"), (p2, "two")):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(body)
        ds._auth_init(self.data)
        st_a = {"data_dir": self.data,
                "roots_real": [self.root1, self.root2],
                "files": {"k": p1}, "names": {}}
        created = ds._share_create(st_a, ["k"], 3600)
        items = ds._share_items(self.data, created["id"])
        self.assertEqual(len(items), 1)
        st_b = {"data_dir": self.data,
                "roots_real": [self.root2, self.root1]}
        resolved = ds._share_resolve(st_b, items[0])
        self.assertEqual(resolved, os.path.realpath(p1))


    def test_share_rejects_symlink_and_trash_paths(self):
        ds._auth_init(self.data)
        target = os.path.join(self.root1, "t.txt")
        with open(target, "w", encoding="utf-8") as fh:
            fh.write("t")
        link = os.path.join(self.root1, "link.txt")
        os.symlink(target, link)
        trash_dir = os.path.join(self.root1, ".trash", "batch")
        os.makedirs(trash_dir)
        trashed = os.path.join(trash_dir, "old.txt")
        with open(trashed, "w", encoding="utf-8") as fh:
            fh.write("old")
        st = {"data_dir": self.data, "roots_real": [self.root1],
              "files": {"a": link, "b": trashed}, "names": {}}
        for key in ("a", "b"):
            with self.assertRaises(ds._ShareError) as ctx:
                ds._share_create(st, [key], 3600, "A3F9")
            self.assertEqual(ctx.exception.status, 404)


    def test_state_epoch_rejects_stale_write(self):
        """0.41.1：索引重建后旧标签页的写请求应 409，而不是落到另一份索引。

        缺陷态（修复前）：服务端不认 epoch，旧页面用旧 `dir_id`/key 写入会成功，
        可能落到重建后**含义已变**的目录——静默改错位置。
        """
        with open(os.path.join(self.root1, "keep.txt"), "w", encoding="utf-8") as fh:
            fh.write("x")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        epoch = re.search(r"window\.DS_EPOCH='([^']*)'", page).group(1)
        self.assertTrue(epoch)
        csrf = re.search(r"window\.DS_CSRF='([^']*)'", page).group(1)
        root_id = self._root_ids(page)[self.root1]

        def post(path, payload, header_epoch):
            req = urllib.request.Request(
                base + path, data=json.dumps(payload).encode("utf-8"), method="POST")
            req.add_header("Content-Type", "application/json")
            req.add_header("X-CSRF-Token", csrf)
            req.add_header("X-State-Epoch", header_epoch)
            try:
                with opener.open(req, timeout=3) as resp:
                    return resp.status
            except urllib.error.HTTPError as exc:
                return exc.code

        # 隐藏开关会重建索引并换 epoch；同标签页 reload 后会拿到新值。
        self.assertEqual(post("/hidden", {"show": True}, epoch), 200)
        stale = os.path.join(self.root1, "stale-dir")
        self.assertEqual(post("/fs/mkdir", {"dir": root_id, "name": "stale-dir"}, epoch), 409)
        self.assertFalse(os.path.isdir(stale))
        # 新 epoch 的写正常；不带 epoch 的脚本调用保持兼容（旧 API 不受影响）。
        new_epoch = re.search(r"window\.DS_EPOCH='([^']*)'",
                              self._page(opener, base)).group(1)
        new_root_id = self._root_ids(self._page(opener, base))[self.root1]
        self.assertEqual(post("/fs/mkdir", {"dir": new_root_id, "name": "stale-dir"},
                              new_epoch), 200)
        self.assertTrue(os.path.isdir(stale))
        self.assertEqual(post("/fs/mkdir", {"dir": new_root_id, "name": "noepoch"},
                              ""), 200)


    def test_pv_token_is_file_scoped(self):
        """0.41.1：/pv token 只读签发时那个文件（+ 同目录静态资源）。

        缺陷态（修复前）：token 只绑定根别名，拿 page.html 的 `/pv` URL 可读同根
        任意已发布文件；跨目录/跨文件都不受限。
        """
        os.makedirs(os.path.join(self.root1, "sub"))
        for name, body in (("page.html", "<html><body>x</body></html>"),
                           ("secret.txt", "top-secret"),
                           ("pic.png", "png")):
            with open(os.path.join(self.root1, name), "w", encoding="utf-8") as fh:
                fh.write(body)
        with open(os.path.join(self.root1, "sub", "pic.png"), "w", encoding="utf-8") as fh:
            fh.write("sub-png")
        with open(os.path.join(self.root1, "sub", "page.html"), "w", encoding="utf-8") as fh:
            fh.write("<html>sub</html>")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        pv = self._files(page)["page.html"]["pv"]
        token = pv.split("/")[2]
        prefix = "/pv/%s/r1/" % token
        anon = self._opener()
        with anon.open(base + pv, timeout=3) as resp:
            self.assertEqual(resp.status, 200)
        # 先展开子目录，确保 sub/ 下的文件已发布（否则 404 不能证明是 token 拦的）。
        sub_id = [rec["id"] for rec in json.loads(
            re.search(r"window\.DS_DIRS=(\[.*?\]);", page).group(1))
            if rec["name"] == "sub"][0]
        with opener.open(base + "/ls/" + sub_id, timeout=3):
            pass
        for bad in ("secret.txt", "sub/pic.png", "sub/page.html"):
            with self.assertRaises(urllib.error.HTTPError, msg=bad) as ctx:
                anon.open(base + prefix + bad, timeout=3)
            self.assertEqual(ctx.exception.code, 404, bad)
        # 同目录静态资源（相对引用 / helper）仍可用。
        for ok in ("pic.png", "__peek.css"):
            with anon.open(base + prefix + ok, timeout=3) as resp:
                self.assertEqual(resp.status, 200, ok)


    def test_pv_token_rejects_basename_fallback_across_dirs(self):
        """根直属页面的 token 不得靠 basename 兜底读子目录里的唯一资产。"""
        with open(os.path.join(self.root1, "page.html"), "w", encoding="utf-8") as fh:
            fh.write("<html><body>x</body></html>")
        os.makedirs(os.path.join(self.root1, "sub"))
        with open(os.path.join(self.root1, "sub", "only.png"), "w", encoding="utf-8") as fh:
            fh.write("sub-only")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        pv = self._files(page)["page.html"]["pv"]
        token = pv.split("/")[2]
        # 先展开子目录，确保 sub/only.png 已发布；否则 404 不能证明是 token 拦的。
        sub_id = [rec["id"] for rec in json.loads(
            re.search(r"window\.DS_DIRS=(\[.*?\]);", page).group(1))
            if rec["name"] == "sub"][0]
        with opener.open(base + "/ls/" + sub_id, timeout=3):
            pass
        anon = self._opener()
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(base + "/pv/%s/r1/only.png" % token, timeout=3)
        self.assertEqual(ctx.exception.code, 404)


    def test_pv_type_allowlist_rejects_pdf(self):
        """0.41.1：/pv 只放行 html/htm/svg 与同目录静态资源，PDF 不再 inline。"""
        with open(os.path.join(self.root1, "page.html"), "w", encoding="utf-8") as fh:
            fh.write("<html>x</html>")
        with open(os.path.join(self.root1, "doc.pdf"), "w", encoding="utf-8") as fh:
            fh.write("%PDF-1.4 test\n")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        pv = self._files(self._page(opener, base))["page.html"]["pv"]
        token = pv.split("/")[2]
        anon = self._opener()
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(base + "/pv/%s/r1/doc.pdf" % token, timeout=3)
        self.assertEqual(ctx.exception.code, 404)
        with anon.open(base + pv, timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("text/html", resp.headers.get("Content-Type", ""))


    def test_share_resolve_rejects_tool_data_dir(self):
        """0.41.1：访问期也拒绝 `.peek`（创建期已拒，补防御纵深）。"""
        root = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        os.makedirs(os.path.join(root, ".peek", "tool.html"))
        with open(os.path.join(root, ".peek", "tool.html", "kv.txt"), "w") as fh:
            fh.write("k")
        with open(os.path.join(root, "ok.txt"), "w") as fh:
            fh.write("ok")
        real = os.path.realpath(root)
        st = {"roots_real": [real]}
        self.assertIsNone(ds._share_resolve(
            st, {"root_alias": "r1", "rel": ".peek/tool.html/kv.txt"}))
        self.assertIsNotNone(ds._share_resolve(st, {"root_alias": "r1", "rel": "ok.txt"}))


    def test_filter_ext_normalize(self):
        """后缀规范化——补点、小写、多段后缀；拒绝穿越/空白/首尾点。"""
        cases = {
            ".gba": ".gba", "gbc": ".gbc", ".GBC": ".gbc", ".tar.gz": ".tar.gz",
            ".7z": ".7z", "": "", "a/b": "", "a b": "", "..x": "", ".x.": "",
            ".": "", "x" * 20: "",
        }
        for raw, want in cases.items():
            self.assertEqual(ds._filter_ext_normalize(raw), want, raw)


    def test_filter_sets_api_and_persistence(self):
        """GET/POST /settings/filter-sets——校验、id 保留、0600、重启后仍在。"""
        proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)

        status, res = self._json_call(opener, base, "/settings/filter-sets",
                                      None, method="GET")
        self.assertEqual(status, 200, res)
        self.assertEqual(res["sets"], [])
        self.assertEqual(res["max"], ds._FILTER_SETS_MAX)
        self.assertEqual(res["max"], 8)

        status, res = self._json_call(
            opener, base, "/settings/filter-sets",
            {"sets": [{"name": "roms", "exts": ["gba", "GBC", ".tar.gz"]}]}, csrf)
        self.assertEqual(status, 200, res)
        self.assertEqual([s["id"] for s in res["sets"]], ["s1"])
        self.assertEqual(res["sets"][0]["name"], "roms")
        self.assertEqual(res["sets"][0]["exts"], [".gba", ".gbc", ".tar.gz"])

        # 重命名保留 id；新增组顺延 s2。
        status, res = self._json_call(
            opener, base, "/settings/filter-sets",
            {"sets": [{"id": "s1", "name": "roms2", "exts": [".gba", ".gbc"]},
                      {"name": "books", "exts": ["epub"]}]}, csrf)
        self.assertEqual(status, 200, res)
        self.assertEqual([s["id"] for s in res["sets"]], ["s1", "s2"])
        self.assertEqual([s["name"] for s in res["sets"]], ["roms2", "books"])

        # 校验：重复名 / 坏后缀 / 空后缀 / 超组数 / 非数组。
        for bad in (
            {"sets": [{"name": "a", "exts": [".gba"]}, {"name": "A", "exts": [".gbc"]}]},
            {"sets": [{"name": "a", "exts": ["a/b"]}]},
            {"sets": [{"name": "a", "exts": []}]},
            {"sets": [{"name": "s%d" % i, "exts": [".g%d" % i]} for i in range(9)]},
            {"sets": "nope"},
        ):
            status, res = self._json_call(opener, base, "/settings/filter-sets",
                                          bad, csrf)
            self.assertEqual(status, 400, (bad, res))
            self.assertFalse(res["success"])

        # 未登录 GET → 303 到登录页；POST 无 CSRF / 错 Origin → 403。
        anon = self._opener()
        with anon.open(base + "/settings/filter-sets", timeout=3) as resp:
            self.assertIn("/login", resp.geturl())
        req = urllib.request.Request(
            base + "/settings/filter-sets", data=b'{"sets":[]}', method="POST",
            headers={"Content-Type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=3)
        self.assertEqual(ctx.exception.code, 403)
        req = urllib.request.Request(
            base + "/settings/filter-sets", data=b'{"sets":[]}', method="POST",
            headers={"Content-Type": "application/json", "X-CSRF-Token": csrf,
                     "Origin": "https://evil.example"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=3)
        self.assertEqual(ctx.exception.code, 403)

        # 落盘：0600 + JSON 结构。
        path = os.path.join(self.data, "settings.json")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(path, encoding="utf-8") as fh:
            stored = json.load(fh)
        self.assertEqual([s["name"] for s in stored["filter_sets"]], ["roms2", "books"])
        self.assertGreaterEqual(stored["filter_set_seq"], 2)

        # 重启后仍在（服务端持久化，不是 localStorage）。
        self._terminate(proc)
        _proc2, port2 = self._start(data=self.data)
        base2 = "http://127.0.0.1:%d" % port2
        opener2 = self._login(port2)
        status, res = self._json_call(opener2, base2, "/settings/filter-sets",
                                      None, method="GET")
        self.assertEqual(status, 200, res)
        self.assertEqual([s["name"] for s in res["sets"]], ["roms2", "books"])


    def test_filter_sets_command_api(self):
        """/api/command 只接受 peekserver set/unset，复用同一套校验/持久化。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)

        status, res = self._json_call(
            opener, base, "/api/command",
            {"cmd": "peekserver set gameboy = .gba .gbc .nes"}, csrf)
        self.assertEqual(status, 200, res)
        self.assertTrue(res["success"])
        self.assertEqual(res["message"], "filter set saved")
        self.assertEqual([s["name"] for s in res["sets"]], ["gameboy"])
        self.assertEqual(res["sets"][0]["exts"], [".gba", ".gbc", ".nes"])
        self.assertEqual(res["max"], 8)

        status, res = self._json_call(opener, base, "/settings/filter-sets",
                                      None, method="GET")
        self.assertEqual([s["name"] for s in res["sets"]], ["gameboy"])

        status, res = self._json_call(
            opener, base, "/api/command",
            {"cmd": "peekserver unset gameboy"}, csrf)
        self.assertEqual(status, 200, res)
        self.assertEqual(res["message"], "filter set removed")
        self.assertEqual(res["sets"], [])

        for bad in ("peekserver", "peekserver nope x", "peekserver set x",
                    "peekserver sets", "nope"):
            status, res = self._json_call(opener, base, "/api/command",
                                          {"cmd": bad}, csrf)
            self.assertEqual(status, 400, (bad, res))
            self.assertFalse(res["success"])

        # 无 CSRF / 错 Origin：与其它写路由同口径 403。
        req = urllib.request.Request(
            base + "/api/command",
            data=b'{"cmd":"peekserver unset x"}', method="POST",
            headers={"Content-Type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=3)
        self.assertEqual(ctx.exception.code, 403)
        req = urllib.request.Request(
            base + "/api/command",
            data=b'{"cmd":"peekserver unset x"}', method="POST",
            headers={"Content-Type": "application/json", "X-CSRF-Token": csrf,
                     "Origin": "https://evil.example"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=3)
        self.assertEqual(ctx.exception.code, 403)


    def test_filter_sets_cli(self):
        """CLI set/unset/sets 与 Web 共用校验；同名覆盖保留 id，全部可删。"""
        data = tempfile.mkdtemp(prefix="peeksets-cli-")
        self.addCleanup(shutil.rmtree, data, True)

        def run(*args):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = ds.main(list(args))
            return code, out.getvalue(), err.getvalue()

        code, out, err = run("set", "gameboy", "=", ".gba", ".gbc", ".nes",
                             "--data-dir", data, "--json")
        self.assertEqual(code, 0, err)
        payload = json.loads(out.strip().splitlines()[-1])
        self.assertTrue(payload["success"])
        self.assertEqual(payload["sets"], [{"id": "s1", "name": "gameboy",
                                            "exts": [".gba", ".gbc", ".nes"]}])
        self.assertEqual(payload["max"], 8)

        # 同名（不区分大小写）覆盖，id 保留。
        code, out, err = run("set", "GAMEBOY", ".gbc",
                             "--data-dir", data, "--json")
        self.assertEqual(code, 0, err)
        payload = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(payload["sets"], [{"id": "s1", "name": "GAMEBOY",
                                            "exts": [".gbc"]}])

        code, out, err = run("set", "Sega Genesis", "=", ".md", ".gen",
                             "--data-dir", data, "--json")
        self.assertEqual(code, 0, err)
        payload = json.loads(out.strip().splitlines()[-1])
        self.assertEqual([s["name"] for s in payload["sets"]], ["GAMEBOY", "Sega Genesis"])

        code, out, err = run("sets", "--data-dir", data)
        self.assertEqual(code, 0, err)
        self.assertIn("NAME", out)
        self.assertIn("GAMEBOY", out)
        self.assertIn("Sega Genesis", out)
        self.assertIn(".md .gen", out)

        path = os.path.join(data, "settings.json")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        lock = os.path.join(data, "settings.lock")
        self.assertEqual(stat.S_IMODE(os.stat(lock).st_mode), 0o600)

        code, out, err = run("unset", "gameboy", "--data-dir", data, "--json")
        self.assertEqual(code, 0, err)
        payload = json.loads(out.strip().splitlines()[-1])
        self.assertEqual([s["name"] for s in payload["sets"]], ["Sega Genesis"])

        code, out, err = run("unset", "nope", "--data-dir", data)
        self.assertEqual(code, 1)
        self.assertIn("未找到筛选集", err)


    def test_filter_sets_page_contract(self):
        """页面契约——命令行入口、无 +/弹层、互斥/可见性/范围。"""
        tpl = ds._INDEX_TEMPLATE
        for needle in ('id="fSets"', "function loadFilterSets", "function matchesSet",
                       "state.filters.set", 'f:"set"', "setVisible", "setsAllowed",
                       "FILTER_SETS_MAX", "function webCmdEligible", "function webCmdAllowed",
                       "function submitWebCmd", 'post("/api/command"', "WCMD",
                       "peekserver set", "unset <name>", "accent <name>"):
            self.assertIn(needle, tpl)
        for gone in ('id="setsEdit"', 'id="setsOv"', 'id="setsList"', 'id="setsAdd"',
                     'id="setsSave"', "SETS_DRAFT", "openSetsEditor",
                     "renderSetsEditor", "saveFilterSets", "setsRemoveRow", "setsAddRow"):
            self.assertNotIn(gone, tpl)
        self.assertIn('state.filters.set=(f==="set"?v:"")', tpl)   # 互斥单选
        # （supersedes 的隐藏口径）：目录不再因 q/type/set 清空；
        # 搜索词复用 matchName 匹配目录名，type/set 保留目录供导航。
        self.assertIn("function matchName", tpl)
        self.assertIn("if(f.q&&!matchName(d.name,f.q))return false;", tpl)
        self.assertNotIn("if(f.q||f.type||f.set)return [];", tpl)
        self.assertIn("SERVICE&&!SHARE_VIEW", tpl)                 # serve/分享不显示
        self.assertIn('"set: "', tpl)                              # chips
        # 当前目录没有匹配时行隐藏，当前 set 即使 0 也保留。
        self.assertIn("if(!setVisible[s.id]&&f.set!==s.id)return;", tpl)
        # 搜索/类型不参与行可见性，只改数字。
        self.assertIn("sc[SETS[si].id]=(sc[SETS[si].id]||0)+1", tpl)


    def test_accent_command_api(self):
        """命令框切换 accent；服务端持久化、页面注入、登录页同源。"""
        proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)

        status, res = self._json_call(opener, base, "/api/command",
                                      {"cmd": "peekserver accent"}, csrf)
        self.assertEqual(status, 200, res)
        self.assertEqual(res["accent"], "green")
        self.assertEqual(res["choices"], list(ds._ACCENT_NAMES))

        # 先放一个筛选集，确认 accent 写盘不覆盖其它键。
        status, res = self._json_call(opener, base, "/api/command",
                                      {"cmd": "peekserver set keep .abc"}, csrf)
        self.assertEqual(status, 200, res)

        status, res = self._json_call(opener, base, "/api/command",
                                      {"cmd": "peekserver accent blue"}, csrf)
        self.assertEqual(status, 200, res)
        self.assertEqual(res["accent"], "blue")
        self.assertEqual(res["message"], "accent: blue")

        with opener.open(base + "/", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        self.assertIn('data-accent="blue"', page)
        self.assertNotIn("__ACCENT__", page)

        path = os.path.join(self.data, "settings.json")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(path, encoding="utf-8") as fh:
            stored = json.load(fh)
        self.assertEqual(stored["accent"], "blue")
        self.assertEqual([s["name"] for s in stored["filter_sets"]], ["keep"])

        # 未登录也能拿到同一个 accent（登录页与主壳同源）。
        anon = self._opener()
        with anon.open(base + "/login", timeout=3) as resp:
            login_page = resp.read().decode("utf-8")
        self.assertIn('data-accent="blue"', login_page)
        self.assertNotIn("__ACCENT__", login_page)

        # 旧品牌名只作迁移别名：garuda→violet、deepseek→blue。
        status, res = self._json_call(opener, base, "/api/command",
                                      {"cmd": "peekserver accent garuda"}, csrf)
        self.assertEqual(status, 200, res)
        self.assertEqual(res["accent"], "violet")
        status, res = self._json_call(opener, base, "/api/command",
                                      {"cmd": "peekserver accent deepseek"}, csrf)
        self.assertEqual(status, 200, res)
        self.assertEqual(res["accent"], "blue")
        status, res = self._json_call(opener, base, "/api/command",
                                      {"cmd": "peekserver accent nope"}, csrf)
        self.assertEqual(status, 400, res)
        self.assertFalse(res["success"])

        # 重启后仍在（settings.json，不是 localStorage）。
        self._terminate(proc)
        _proc2, port2 = self._start(data=self.data)
        base2 = "http://127.0.0.1:%d" % port2
        opener2 = self._login(port2)
        with opener2.open(base2 + "/", timeout=3) as resp:
            page2 = resp.read().decode("utf-8")
        self.assertIn('data-accent="blue"', page2)
        self.assertNotIn("__ACCENT__", page2)


    def test_accent_cli(self):
        """CLI accent 与 Web 共用 handler；别名、非法值、保留 filter_sets。"""
        data = tempfile.mkdtemp(prefix="peekaccent-cli-")
        self.addCleanup(shutil.rmtree, data, True)

        def run(*args):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = ds.main(list(args))
            return code, out.getvalue(), err.getvalue()

        code, out, err = run("accent", "--data-dir", data, "--json")
        self.assertEqual(code, 0, err)
        payload = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(payload["accent"], "green")
        self.assertEqual(payload["choices"], list(ds._ACCENT_NAMES))

        code, out, err = run("accent", "deepseek", "--data-dir", data, "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out.strip().splitlines()[-1])["accent"], "blue")

        code, out, err = run("accent", "blue", "--data-dir", data, "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out.strip().splitlines()[-1])["accent"], "blue")

        code, out, err = run("accent", "nope", "--data-dir", data)
        self.assertEqual(code, 1)
        self.assertIn("用法", err)

        code, out, err = run("set", "keep", "=", ".abc", "--data-dir", data, "--json")
        self.assertEqual(code, 0, err)
        code, out, err = run("accent", "garuda", "--data-dir", data, "--json")
        self.assertEqual(code, 0, err)
        path = os.path.join(data, "settings.json")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(data, "settings.lock")).st_mode),
                         0o600)
        with open(path, encoding="utf-8") as fh:
            stored = json.load(fh)
        self.assertEqual(stored["accent"], "violet")
        self.assertEqual([s["name"] for s in stored["filter_sets"]], ["keep"])


    def test_accent_tokens_contrast_and_contract(self):
        """5 套 accent 都有浅/深覆盖且过 4.5；模板占位与命令框契约。"""
        tpl = ds._INDEX_TEMPLATE
        self.assertIn('data-accent="__ACCENT__"', tpl)
        self.assertIn('data-accent="__ACCENT__"', ds._LOGIN_TEMPLATE)
        self.assertIn("j.accent", tpl)
        self.assertIn("accent <name>", tpl)

        def block(theme, name):
            m = re.search(r'\[data-theme="%s"\]\[data-accent="%s"\]\{(.*?)\}'
                          % (theme, name), tpl, re.S)
            self.assertIsNotNone(m, (theme, name))
            return m.group(1)

        def value(css, token):
            m = re.search(r"--color-%s:\s*(#[0-9a-fA-F]{6})" % token, css)
            self.assertIsNotNone(m, token)
            return m.group(1)

        def luminance(hex_color):
            rgb = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            rgb = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
                   for c in rgb]
            return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]

        def contrast(a, b):
            hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
            return (hi + 0.05) / (lo + 0.05)

        for name in ("blue", "violet", "teal", "rose"):
            light, dark = block("light", name), block("dark", name)
            for css, accent, on_accent, bg in (
                    (light, value(light, "accent"), value(light, "on-accent"),
                     "#f6f6f4"),
                    (dark, value(dark, "accent"), value(dark, "on-accent"),
                     "#0b0c0b")):
                self.assertGreaterEqual(contrast(accent, on_accent), 4.5, name)
                self.assertGreaterEqual(contrast(accent, bg), 4.5, name)
            self.assertIn("--color-selection-bg", light)
            self.assertIn("--color-selection-fg", dark)
        # 用户截图确认暖色大面积来自 surface；canvas/surface 一并提白，
        # muted/border 中性化；5 套 accent（含 green 默认）对白底仍须 ≥4.5。
        paper = re.search(r'html\[data-theme="light"\]\{(.*?)\}', tpl, re.S)
        self.assertIsNotNone(paper)
        paper = paper.group(1)
        self.assertEqual(value(paper, "canvas"), "#ffffff")
        for token, expected in (("surface", "#ffffff"),
                                ("surface-muted", "#f4f4f1"),
                                ("border", "#d0d0cb"),
                                ("text", "#" + "242422")):
            self.assertEqual(value(paper, token), expected, token)
        root = re.search(r":root\s*\{(.*?)\}", tpl, re.S)
        self.assertIsNotNone(root)
        green = value(root.group(1), "accent")
        self.assertEqual(green, "#2d7d4f")
        for accent in [green] + [value(block("light", n), "accent")
                                 for n in ("blue", "violet", "teal", "rose")]:
            self.assertGreaterEqual(contrast(accent, "#ffffff"), 4.5, accent)
        self.assertIn("color-mix(in srgb, var(--color-accent)", tpl)


    def test_accent_migration_and_bridge_contract(self):
        """旧品牌名只作迁移别名；bridge 推 accent；模板不再出现旧 data-accent。"""
        self.assertEqual(ds._accent_canonical("deepseek"), "blue")
        self.assertEqual(ds._accent_canonical("garuda"), "violet")
        self.assertEqual(ds._accent_canonical("cyan"), "teal")
        self.assertEqual(ds._accent_canonical("pink"), "rose")
        self.assertEqual(ds._ACCENT_NAMES, ("green", "blue", "violet", "teal", "rose"))
        tpl = ds._INDEX_TEMPLATE
        for needle in ('t:"accent"', "setAccent", "accentPayload",
                       "color-mix(in srgb, var(--color-accent)"):
            self.assertIn(needle, tpl)
        for gone in ('data-accent="deepseek"', 'data-accent="garuda"',
                     'data-accent="cyan"'):
            self.assertNotIn(gone, tpl)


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


    def test_tool_data_write_guard_unit(self):
        """`.peek` 子树在文件管理器里只读（写 guard 直接 403）。"""
        root = os.path.realpath(tempfile.mkdtemp(prefix="peekro-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        os.makedirs(os.path.join(root, ".peek", "tool"))
        st = {"roots_real": [root]}
        with self.assertRaises(ds._FsError) as ctx:
            ds._fs_write_guard(st, os.path.join(root, ".peek", "tool", "kv.txt"))
        self.assertEqual(ctx.exception.status, 403)
        ds._fs_write_guard(st, os.path.join(root, "ok.txt"))     # 普通路径不受影响


    def test_tool_data_readonly_in_file_manager(self):
        """`.peek` 是保留命名空间，即使 show_hidden 也不在文件管理器出现；写守卫仍 403。"""
        with open(os.path.join(self.root1, "tool.html"), "w", encoding="utf-8") as fh:
            fh.write("<html>tool</html>")
        data_dir = os.path.join(self.root1, ".peek", "tool.html")
        os.makedirs(data_dir)
        kv_path = os.path.join(data_dir, "kv.txt")
        with open(kv_path, "w", encoding="utf-8") as fh:
            fh.write("secret")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        status, res = self._json_call(opener, base, "/hidden", {"show": True}, csrf)
        self.assertEqual(status, 200, res)
        page = self._page(opener, base)
        root_id = self._root_ids(page)[self.root1]
        status, ls = self._json_call(opener, base, "/ls/" + root_id, None, method="GET")
        self.assertEqual(status, 200, ls)
        self.assertFalse([d for d in ls["dirs"] if d["name"] == ".peek"])
        self.assertNotIn('".peek"', json.dumps(ls))
        # 即使知道路径，服务端写守卫仍拒绝；文件保持原样。
        st = {"roots_real": [os.path.realpath(self.root1)],
              "root_names": {os.path.realpath(self.root1): "r1"}}
        with self.assertRaises(ds._FsError):
            ds._fs_write_guard(st, kv_path)
        with open(kv_path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "secret")


    def test_trash_count_cache(self):
        """计数缓存命中/增量/失效/TTL；计数与完整扫描一致。"""
        root = os.path.realpath(tempfile.mkdtemp(prefix="bl7cnt-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        for b in range(2):
            batch = os.path.join(root, ".trash", "20260101-00000%d-abc" % b)
            os.makedirs(batch)
            items = []
            for j in range(2):
                rel = "d%d/f%d.txt" % (b, j)
                os.makedirs(os.path.dirname(os.path.join(batch, rel)), exist_ok=True)
                open(os.path.join(batch, rel), "w").close()
                items.append({"rel": rel, "name": os.path.basename(rel)})
            ds._trash_manifest_write(batch, items)
        st = {"roots_real": [root], "root_names": {root: "r"}}
        self.assertEqual(ds._trash_count_uncached(st), 4)
        self.assertEqual(len(ds._trash_scan(st)[0]), 4)
        with mock.patch.object(ds, "_trash_count_uncached",
                               wraps=ds._trash_count_uncached) as count_fn:
            self.assertEqual(ds._trash_count(st), 4)
            self.assertEqual(ds._trash_count(st), 4)
            self.assertEqual(count_fn.call_count, 1)          # 缓存命中
            ds._trash_count_adjust(st, -1)
            self.assertEqual(ds._trash_count(st), 3)          # 增量
            self.assertEqual(count_fn.call_count, 1)
            ds._trash_count_invalidate(st)
            self.assertEqual(ds._trash_count(st), 4)          # 失效后重算
            self.assertEqual(count_fn.call_count, 2)
            st["trash_count_cache"]["at"] -= ds._TRASH_COUNT_TTL + 1
            self.assertEqual(ds._trash_count(st), 4)          # TTL 过期
            self.assertEqual(count_fn.call_count, 3)


    def test_trash_list_limit_and_loaded_total(self):
        """>500 条时只扫/回 500 条，count/total 仍准确；删除/恢复/清空增量正确。"""
        for b in range(2):
            batch = os.path.join(self.root1, ".trash", "20260101-00000%d-abc" % b)
            os.makedirs(batch)
            items = []
            for j in range(300):
                rel = "d%02d/f%03d.txt" % (j % 10, j)
                path = os.path.join(batch, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                open(path, "w").close()
                items.append({"rel": rel, "name": os.path.basename(rel)})
            ds._trash_manifest_write(batch, items)
        with open(os.path.join(self.root1, "note.txt"), "w", encoding="utf-8") as fh:
            fh.write("note")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        page = self._page(opener, base)
        self.assertIn("window.DS_TRASH_COUNT=600", page)
        status, trash = self._json_call(opener, base, "/trash", None, method="GET")
        self.assertEqual(status, 200, trash)
        self.assertEqual(len(trash["items"]), 500)
        self.assertEqual(trash["loaded"], 500)
        self.assertEqual(trash["count"], 600)
        self.assertEqual(trash["total"], 600)

        key = self._files(page)["note.txt"]["k"]
        status, res = self._json_call(opener, base, "/fs/delete",
                                      {"files": [key]}, csrf)
        self.assertEqual(status, 200, res)
        self.assertEqual(res["trash_count"], 601)
        status, trash = self._json_call(opener, base, "/trash", None, method="GET")
        self.assertEqual(trash["count"], 601)

        status, res = self._json_call(opener, base, "/trash/restore",
                                      {"ids": [trash["items"][0]["id"]]}, csrf)
        self.assertEqual(status, 200, res)
        self.assertEqual(res["done"], 1)
        status, trash = self._json_call(opener, base, "/trash", None, method="GET")
        self.assertEqual(trash["count"], 600)

        status, res = self._json_call(opener, base, "/trash/empty", {}, csrf)
        self.assertEqual(status, 200, res)
        self.assertEqual(res["trash_count"], 0)
        status, trash = self._json_call(opener, base, "/trash", None, method="GET")
        self.assertEqual(trash["count"], 0)
        self.assertEqual(trash["items"], [])


    def test_trash_pagination_and_search(self):
        """offset/limit/q 服务端分页与搜索；count=匹配数、total=全量。"""
        for b in range(2):
            batch = os.path.join(self.root1, ".trash", "20260101-00000%d-abc" % b)
            os.makedirs(batch)
            items = []
            for j in range(300):
                rel = "d%02d/f%03d.txt" % (j % 10, j)
                path = os.path.join(batch, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                open(path, "w").close()
                items.append({"rel": rel, "name": os.path.basename(rel)})
            ds._trash_manifest_write(batch, items)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)

        status, p1 = self._json_call(
            opener, base, "/trash?offset=0&limit=100", None, method="GET")
        self.assertEqual(status, 200, p1)
        self.assertEqual(len(p1["items"]), 100)
        self.assertEqual(p1["count"], 600)
        self.assertEqual(p1["total"], 600)
        self.assertEqual(p1["loaded"], 100)
        self.assertEqual(p1["offset"], 0)
        self.assertEqual(p1["limit"], 100)

        status, p2 = self._json_call(
            opener, base, "/trash?offset=100&limit=100", None, method="GET")
        self.assertEqual(status, 200, p2)
        self.assertEqual(len(p2["items"]), 100)
        self.assertNotEqual(p1["items"][0]["id"], p2["items"][0]["id"])

        status, found = self._json_call(
            opener, base, "/trash?offset=0&limit=100&q=f000", None, method="GET")
        self.assertEqual(status, 200, found)
        self.assertEqual(found["count"], 2)          # 两个批次各一个 f000
        self.assertEqual(found["total"], 600)
        self.assertTrue(all(it["name"] == "f000.txt" for it in found["items"]))

        status, upper = self._json_call(
            opener, base, "/trash?q=F000&limit=10", None, method="GET")
        self.assertEqual(upper["count"], 2)          # 大小写不敏感
        status, none = self._json_call(
            opener, base, "/trash?q=zzz-nope", None, method="GET")
        self.assertEqual(none["count"], 0)
        self.assertEqual(none["items"], [])

        status, capped = self._json_call(
            opener, base, "/trash?offset=0&limit=999", None, method="GET")
        self.assertEqual(status, 200, capped)
        self.assertEqual(capped["limit"], 500)       # 上限 500
        self.assertEqual(len(capped["items"]), 500)
        status, beyond = self._json_call(
            opener, base, "/trash?offset=9999&limit=100", None, method="GET")
        self.assertEqual(beyond["items"], [])


    def test_trash_page_contract(self):
        """页面包含搜索/分页/每页选择与空搜索结果文案。"""
        tpl = ds._INDEX_TEMPLATE
        for needle in ("/trash?offset=", "TRASH_MATCHED", "search trash…",
                       "function loadTrash", 'el("button","sz",state.pageSize+"/page")',
                       "startPageCmd(", "data-go",
                       "matches /", "no matching items in trash"):
            self.assertTrue(needle in tpl, needle)
        self.assertIn('state.filters.q=""', tpl)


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


    def test_share_qr_route_and_payload(self):
        """二维码按 share id 出 SVG；未登录 303、未知 404、撤销 410、URL 不带 token。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        keys = self._share_keys(opener, base)
        share = self._create_share(opener, base, csrf, [keys["a.txt"]])
        with opener.open(base + "/share/qr/%d" % share["id"], timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get_content_type(), "image/svg+xml")
            self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
            body = resp.read().decode("utf-8")
        self.assertTrue(body.startswith("<svg"))
        self.assertIn('shape-rendering="crispEdges"', body)
        # 服务在子进程里，无法 mock；用同参数本地编码作确定性期望值。
        expected = ds._qr_svg(base + share["path"], box=0)
        self.assertEqual(body, expected, "载荷应为 origin+path（无 #c=）")
        self.assertNotIn(share["path"], "/share/qr/%d" % share["id"])
        anon = urllib.request.build_opener(_NoRedirect)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            anon.open(base + "/share/qr/%d" % share["id"], timeout=5)
        self.assertEqual(ctx.exception.code, 303, "未登录应回登录页")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(base + "/share/qr/999999", timeout=5)
        self.assertEqual(ctx.exception.code, 404)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(base + "/share/qr/abc", timeout=5)
        self.assertEqual(ctx.exception.code, 404)
        status, payload = self._json_call(opener, base, "/share/revoke",
                                          {"ids": [share["id"]]}, csrf)
        self.assertEqual(status, 200, payload)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(base + "/share/qr/%d" % share["id"], timeout=5)
        self.assertEqual(ctx.exception.code, 410, "撤销后不再出码")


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


    def test_hosting_publish_files_and_folder(self):
        """发布文件/文件夹；公开读取；active attachment；列表/下载/隐藏跳过。"""
        txt = os.path.join(self.root1, "host.txt")
        png = os.path.join(self.root1, "host.png")
        with open(txt, "w", encoding="utf-8") as fh:
            fh.write("hello hosting")
        with open(png, "wb") as fh:
            fh.write(_real_png_bytes())
        bundle = os.path.join(self.root1, "bundle")
        os.makedirs(os.path.join(bundle, "sub"))
        with open(os.path.join(bundle, "a.iso"), "wb") as fh:
            fh.write(b"ISO" * 100)
        with open(os.path.join(bundle, "sub", "b.bin"), "wb") as fh:
            fh.write(b"B" * 1000)
        with open(os.path.join(bundle, ".hidden"), "w", encoding="utf-8") as fh:
            fh.write("secret")
        os.makedirs(os.path.join(bundle, ".trash"))
        with open(os.path.join(bundle, ".trash", "old"), "w", encoding="utf-8") as fh:
            fh.write("old")
        symlink_ok = True
        try:
            os.symlink(txt, os.path.join(bundle, "link.txt"))
        except OSError:
            symlink_ok = False
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = opener.open(base + "/", timeout=10).read().decode("utf-8")
        files = {item["n"]: item["k"] for item in self._js_array(page, "DS_FILES")}
        dirs = self._js_array(page, "DS_DIRS")
        csrf = self._csrf(opener, base)
        self.assertLess(page.index('id="zipDl"'), page.index('id="hostingBtn"'))
        self.assertLess(page.index('id="hostingBtn"'), page.index('id="shareBtn"'))
        self.assertLess(page.index('id="lbHosting"'), page.index('id="lbShare"'))
        self.assertIn("window.DS_HOST_VIEW=0", page)
        self.assertIn("peekserver link hosting", page)
        self.assertIn('id="hostingCmdPaths"', page)
        self.assertIn("function hostingTrafficArg", page)
        res = self._hosting_publish(opener, base, csrf,
                                    files=[files["host.txt"], files["host.png"]])
        self.assertTrue(res["success"], res)
        urls = {item["name"]: item["url"] for item in res["items"]}
        self.assertEqual(len(urls), 2)
        res2 = self._hosting_publish(opener, base, csrf, files=[files["host.txt"]])
        self.assertTrue(res2["items"][0]["reused"])
        self.assertEqual(res2["items"][0]["url"], urls["host.txt"])
        path = urllib.parse.urlsplit(urls["host.txt"]).path
        status, headers, body = self._anon_get(base + path)
        self.assertEqual(status, 200)
        self.assertEqual(body, b"hello hosting")
        self.assertIn("attachment", headers.get("Content-Disposition", ""))
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        self.assertEqual(headers.get("X-Robots-Tag"), "noindex, nofollow")
        self.assertEqual(headers.get("Content-Security-Policy"),
                         "default-src 'none'; sandbox")
        path = urllib.parse.urlsplit(urls["host.png"]).path
        status, headers, body = self._anon_get(base + path)
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Disposition"), "inline")
        self.assertEqual(headers.get("Cache-Control"), "public, max-age=3600")
        self.assertTrue(body.startswith(b"\x89PNG"))
        status, headers, body = self._anon_get(base + path,
                                               {"Range": "bytes=0-7"})
        self.assertEqual(status, 206)
        self.assertEqual(len(body), 8)
        self.assertTrue(headers.get("Content-Range", "").startswith("bytes 0-7/"))
        req = urllib.request.Request(base + path, method="HEAD")
        with urllib.request.urlopen(req, timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.read(), b"")
        folder = next(d for d in dirs if d["path"].endswith("/bundle"))
        res3 = self._hosting_publish(opener, base, csrf, dirs=[folder["id"]])
        self.assertTrue(res3["success"], res3)
        folder_url = res3["items"][0]["url"]
        folder_path = urllib.parse.urlsplit(folder_url).path
        status, headers, body = self._anon_get(base + folder_path)
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertIn("a.iso", html)
        self.assertIn("sub/b.bin", html)
        self.assertNotIn("/f/.hidden", html)
        self.assertNotIn("/f/.trash", html)
        if symlink_ok:
            self.assertNotIn("link.txt", html)
        self.assertIn("window.DS_HOST_VIEW=1", html)
        status, headers, body = self._anon_get(
            base + folder_path + "/f/a.iso")
        self.assertEqual(status, 200)
        self.assertEqual(len(body), 300)
        self.assertIn("attachment", headers.get("Content-Disposition", ""))
        status, _headers, _body = self._anon_get(
            base + folder_path + "/f/%2e%2e/host.txt")
        self.assertEqual(status, 404)
        status, _headers, _body = self._anon_get(
            base + folder_path + "/f/.hidden")
        self.assertEqual(status, 404)
        conn = sqlite3.connect(os.path.join(self.data, "peekserver.sqlite3"))
        try:
            traffic = {row[0]: row[1] for row in
                       conn.execute("SELECT name,traffic FROM hosting")}
            folder_traffic = conn.execute(
                "SELECT traffic FROM hosting WHERE kind='dir'").fetchone()[0]
        finally:
            conn.close()
        self.assertGreater(traffic.get("host.txt", 0), 0)
        self.assertGreater(folder_traffic, 0)


    def test_hosting_management_cap_rotate(self):
        """管理列表/cap 挡位/超限 403/rotate/reset/unpublish。"""
        txt = os.path.join(self.root1, "mgmt.txt")
        with open(txt, "w", encoding="utf-8") as fh:
            fh.write("hello management")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = opener.open(base + "/", timeout=10).read().decode("utf-8")
        files = {item["n"]: item["k"] for item in self._js_array(page, "DS_FILES")}
        csrf = self._csrf(opener, base)
        res = self._hosting_publish(opener, base, csrf, files=[files["mgmt.txt"]], traffic=16)
        self.assertTrue(res["success"], res)
        self.assertEqual(res.get("traffic"), 16)
        self.assertEqual(res.get("count"), 1)
        url = res["items"][0]["url"]
        path = urllib.parse.urlsplit(url).path

        def host_post(name, payload):
            req = urllib.request.Request(
                base + name, data=json.dumps(payload).encode("utf-8"),
                method="POST", headers={"Content-Type": "application/json",
                                        "X-CSRF-Token": csrf, "Origin": base})
            with opener.open(req, timeout=10) as resp:
                return json.loads(resp.read().decode("utf-8"))

        with opener.open(base + "/hosting", timeout=10) as resp:
            listing = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(listing["count"], 1)
        self.assertEqual(listing["items"][0]["status"], "active")
        self.assertEqual(listing["cap"], 16)
        self.assertEqual(listing["items"][0]["cap"], 16 * 1024 ** 3)
        cap = host_post("/hosting/cap", {"cap": 8})
        self.assertEqual(cap["cap"], 8)
        with opener.open(base + "/hosting", timeout=10) as resp:
            listing = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(listing["items"][0]["cap"], 8 * 1024 ** 3)
        # 强制 cap 命中，公开请求 403 + no-store
        conn = sqlite3.connect(os.path.join(self.data, "peekserver.sqlite3"))
        try:
            conn.execute("UPDATE hosting SET cap=1,traffic=1")
            conn.commit()
        finally:
            conn.close()
        status, headers, _body = self._anon_get(base + path)
        self.assertEqual(status, 403)
        self.assertEqual(headers.get("Cache-Control"), "no-store")
        reset = host_post("/hosting/reset", {"ids": [listing["items"][0]["id"]]})
        self.assertEqual(reset["done"], 1)
        conn = sqlite3.connect(os.path.join(self.data, "peekserver.sqlite3"))
        try:
            traffic = conn.execute("SELECT traffic FROM hosting").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(traffic, 0)
        # 重新按 8G 挡位刷新 cap，rotate 后旧 404 / 新 200
        host_post("/hosting/cap", {"cap": 8})
        rot = host_post("/hosting/rotate", {"id": listing["items"][0]["id"]})
        self.assertTrue(rot["success"])
        self.assertEqual(self._anon_get(base + path)[0], 404)
        self.assertEqual(self._anon_get(rot["url"])[0], 200)
        # unpublish 后新 URL 404，源文件仍在
        unpub = host_post("/hosting/unpublish", {"ids": [listing["items"][0]["id"]]})
        self.assertEqual(unpub["done"], 1)
        self.assertEqual(self._anon_get(rot["url"])[0], 404)
        self.assertTrue(os.path.isfile(txt))


    def test_hosting_cap_reserves_and_counts_partial(self):
        """cap 必须原子预留；客户端半读断开也要按实发字节计费。"""
        big = os.path.join(self.root1, "big.bin")
        size = 2 * 1024 * 1024
        with open(big, "wb") as fh:
            fh.write(b"x" * size)
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = opener.open(base + "/", timeout=10).read().decode("utf-8")
        files = {item["n"]: item["k"] for item in self._js_array(page, "DS_FILES")}
        csrf = self._csrf(opener, base)
        res = self._hosting_publish(opener, base, csrf,
                                    files=[files["big.bin"]], traffic=16)
        path = urllib.parse.urlsplit(res["items"][0]["url"]).path
        db = os.path.join(self.data, "peekserver.sqlite3")
        conn = sqlite3.connect(db)
        try:
            conn.execute("UPDATE hosting SET cap=?, traffic=0", (3 * 1024 * 1024,))
            conn.commit()
        finally:
            conn.close()

        def slow_get():
            sock = socket.create_connection(("127.0.0.1", port), timeout=10)
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            except OSError:
                pass
            sock.sendall(("GET %s HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n"
                          % (path, port)).encode("ascii"))
            stream = sock.makefile("rb")
            line = stream.readline().decode("latin-1")
            stream.read(2048)
            time.sleep(0.6)
            sock.close()
            return line

        with ThreadPoolExecutor(max_workers=2) as pool:
            lines = list(pool.map(lambda _i: slow_get(), range(2)))
        codes = sorted(int(line.split()[1]) for line in lines)
        self.assertEqual(codes, [200, 403], lines)
        time.sleep(0.4)
        conn = sqlite3.connect(db)
        try:
            traffic = conn.execute("SELECT traffic FROM hosting").fetchone()[0]
        finally:
            conn.close()
        self.assertGreater(traffic, 0)
        self.assertLessEqual(traffic, 3 * 1024 * 1024)


    def test_link_hosting_cli_publishes_and_serves(self):
        """CLI 直接读 data dir 发布；根名路径；/h/<token> 可匿名取。"""
        with open(os.path.join(self.root1, "cli-host.txt"), "w",
                  encoding="utf-8") as fh:
            fh.write("hello cli")
        os.makedirs(self.data, exist_ok=True)
        with open(os.path.join(self.data, "roots.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"roots": [{"path": self.root1, "name": "files"}]}, fh)
        argv = [sys.executable, "peekserver.py", "link", "hosting",
                "--data-dir", self.data, "--json",
                "--traffic", "off", "files/cli-host.txt"]
        r = subprocess.run(argv, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        payload = json.loads(r.stdout)
        self.assertTrue(payload["success"])
        self.assertEqual(payload["count"], 1)
        token = payload["items"][0]["token"]
        self.assertTrue(payload["items"][0]["url"].endswith("/h/" + token))
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        with urllib.request.urlopen(base + "/h/" + token, timeout=5) as resp:
            self.assertEqual(resp.read(), b"hello cli")
            self.assertIn("attachment", resp.headers.get("Content-Disposition", ""))
            self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
        bad = subprocess.run(
            [sys.executable, "peekserver.py", "link", "hosting",
             "--data-dir", self.data, "/etc/hostname"],
            capture_output=True, text=True)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("允许根", bad.stderr)


    def test_link_send_receive_cli_creates_manifests(self):
        """CLI 创建 send/receive；本机 run 的 JSON manifest 可读。"""
        with open(os.path.join(self.root1, "cli-send.txt"), "w",
                  encoding="utf-8") as fh:
            fh.write("hello send")
        os.makedirs(os.path.join(self.root1, "cli-inbox"))
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port

        def run(*extra):
            return subprocess.run(
                [sys.executable, "peekserver.py", "link"] + list(extra) +
                ["--data-dir", self.data, "--json"],
                capture_output=True, text=True)

        r = run("send", "--ttl", "24h", "--edit", "0", "--title", "cli title",
                "files/cli-send.txt")
        self.assertEqual(r.returncode, 0, r.stderr)
        sent = json.loads(r.stdout)
        self.assertEqual(sent["mode"], "send")
        self.assertEqual(sent["status"], "read-only")
        with urllib.request.urlopen(
                base + sent["path"] + "?format=json", timeout=5) as resp:
            manifest = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(manifest["mode"], "send")
        self.assertEqual(manifest["count"], 1)
        self.assertEqual(manifest["title"], "cli title")

        r = run("receive", "--ttl", "24h", "--size", "8", "--speed", "off",
                "files/cli-inbox")
        self.assertEqual(r.returncode, 0, r.stderr)
        recv = json.loads(r.stdout)
        self.assertEqual(recv["mode"], "receive")
        self.assertEqual(recv["status"], "upload only")
        with urllib.request.urlopen(
                base + recv["path"] + "?format=json", timeout=5) as resp:
            manifest = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(manifest["mode"], "receive")
        self.assertEqual(int(manifest["cap_bytes"]), 8 * 1024 ** 3)


    def test_hosting_cap_for_unit(self):
        """挡位 8 时 >8G 条目自动 16G；off 为 0；16 全 16G。"""
        g = 1024 ** 3
        self.assertEqual(ds._hosting_cap_for(1 * g, 0), 0)
        self.assertEqual(ds._hosting_cap_for(1 * g, 8), 8 * g)
        self.assertEqual(ds._hosting_cap_for(9 * g, 8), 16 * g)
        self.assertEqual(ds._hosting_cap_for(9 * g, 16), 16 * g)


    def test_hosting_public_base_config(self):
        """hosting.public_base 生成绝对 URL；子路径被拒绝。"""
        txt = os.path.join(self.root1, "host.txt")
        with open(txt, "w", encoding="utf-8") as fh:
            fh.write("hello")
        cfg = os.path.join(self._tmp.name, "hosting.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"roots": [{"path": self.root1, "name": "files"}],
                       "hosting": {"public_base": "https://peek.example.com/"}}, fh)
        _proc, port = self._start("--config", cfg, allow=False)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = opener.open(base + "/", timeout=10).read().decode("utf-8")
        files = {item["n"]: item["k"] for item in self._js_array(page, "DS_FILES")}
        csrf = self._csrf(opener, base)
        res = self._hosting_publish(opener, base, csrf, files=[files["host.txt"]])
        self.assertTrue(res["success"], res)
        self.assertTrue(res["items"][0]["url"].startswith(
            "https://peek.example.com/h/"))
        self.assertFalse(res["local"])
        bad = os.path.join(self._tmp.name, "bad-hosting.json")
        with open(bad, "w", encoding="utf-8") as fh:
            json.dump({"roots": [{"path": self.root1, "name": "files"}],
                       "hosting": {"public_base": "https://peek.example.com/peek"}}, fh)
        proc = subprocess.run(
            [sys.executable, "peekserver.py", "run", "--config", bad,
             "--port", "0", "--data-dir", self.data],
            cwd=os.getcwd(), capture_output=True, text=True, timeout=10)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("只支持 origin", proc.stderr)


    def test_auth_safe_next_rejects_control_chars(self):
        """登录 `next` 只允许站内单斜杠路径，控制符/反斜杠/协议一律回 "/"。

        缺陷态（旧代码）：只挡 `\\n`；`/\\t/evil.example`、`/\\r/evil.example` 在浏览器/
        代理剥离控制符后会变成 `//evil.example`，形成跨站开放重定向，旧实现原样返回。
        """
        self.assertEqual(ds._auth_safe_next("/\t/evil.example"), "/")
        self.assertEqual(ds._auth_safe_next("/\r/evil.example"), "/")
        self.assertEqual(ds._auth_safe_next("//evil.example"), "/")
        self.assertEqual(ds._auth_safe_next("/\\evil.example"), "/")
        self.assertEqual(ds._auth_safe_next("/\x7fevil"), "/")
        self.assertEqual(ds._auth_safe_next("http://evil.example/"), "/")
        self.assertEqual(ds._auth_safe_next(None), "/")
        # 合法站内路径原样保留（含 query）
        self.assertEqual(ds._auth_safe_next("/ok"), "/ok")
        self.assertEqual(ds._auth_safe_next("/a/b?x=1"), "/a/b?x=1")


    def test_non_ascii_credentials_do_not_reset_connection(self):
        """非 ASCII 的 CSRF/token 比较不得抛 TypeError（断连/500）。

        缺陷态（旧代码）：`hmac.compare_digest(str, str)` 只接受 ASCII；客户端发
        `csrf=%C3%A9`、`X-CSRF-Token: é`、`X-State-Epoch: é` 或非 ASCII 的 app launch
        token 签名时会抛 TypeError，异常冒泡后连接被重置（客户端看到断连）。
        """
        self._write_plugin(name="demo")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port

        # 1) 登录 POST 的 csrf 是非 ASCII：应 303 回 /login（flash=csrf），不能断连。
        opener = self._opener_no_redirect()
        with opener.open(base + "/login", timeout=3) as resp:
            resp.read()
        body = urllib.parse.urlencode({"csrf": "é", "password": "x",
                                       "next": "/"}).encode("utf-8")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(urllib.request.Request(base + "/login", data=body,
                                               method="POST"), timeout=5)
        self.assertEqual(ctx.exception.code, 303)
        self.assertEqual(ctx.exception.headers.get("Location"), "/login")
        cookies = ctx.exception.headers.get_all("Set-Cookie") or []
        self.assertTrue(any(c.startswith("peekserver_login_flash=csrf") for c in cookies),
                        cookies)

        authed = self._login(port)
        # 2) 已登录会话带非 ASCII CSRF 打 /zip → 403（旧代码 TypeError 断连）。
        req = urllib.request.Request(
            base + "/zip", data=self._zip_form_body("é"), method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded",
                     "X-CSRF-Token": "é"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            authed.open(req, timeout=5)
        self.assertEqual(ctx.exception.code, 403)

        # 3) 非 ASCII X-State-Epoch → 409 JSON（旧代码 TypeError 断连）。
        req = urllib.request.Request(
            base + "/hidden", data=json.dumps({"show": False}).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "X-State-Epoch": "é"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            authed.open(req, timeout=5)
        self.assertEqual(ctx.exception.code, 409)
        payload = json.loads(ctx.exception.read().decode("utf-8"))
        self.assertIn("索引已过期", payload.get("error", ""))

        # 4) /apps launch token 的签名段非 ASCII → 401 页面，不得断连。
        #    （demo 是 setup 里写入的真插件；exp 远未来，只有 sig 非法。）
        req = urllib.request.Request(base + "/apps/demo/9999999999.%C3%A9/x")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 401)


    def test_access_log_redacts_percent_encoded_tokens(self):
        """token 段 percent-encode 一次不得绕过访问日志脱敏。

        缺陷态（旧代码）：脱敏正则只匹配 `[A-Za-z0-9_-]`；`/s/%41%42…`、
        `/pv/%31.%31…`、`/apps/demo/%31%32.%33%34/` 会把编码串原样落进 `[http]` 日志。
        """
        share_q = "%41" * 16
        pv_q = ".".join(["%31"] * 4)
        apps_q = "%31%32.%33%34"
        pv_sep_q = "1700000000%2E1%2EcmVs%2Esig"
        blob_q = "%41%42%43%44"
        session_q = "%41%42%43"

        def log(request_line):
            ds._ServiceHandler.log_message(object(), '"%s" %s', request_line, "200")

        buf = io.StringIO()
        with contextlib.redirect_stderr(buf):
            log("GET /s/" + share_q + " HTTP/1.1")
            log("GET /pv/" + pv_q + "/r1/x.html HTTP/1.1")
            log("GET /apps/demo/" + apps_q + "/static/x.js HTTP/1.1")
            log("GET /pv/" + pv_sep_q + "/r1/x.html HTTP/1.1")
            log("GET /api/plugins/demo/blob/" + blob_q + " HTTP/1.1")
            log("GET /api/plugins/demo/blob/session/" + session_q +
                "/complete HTTP/1.1")
            ds._UsbHandler.log_message(object(), '"%s" %s',
                                       "GET /pv/" + pv_sep_q + "/r1/x.html HTTP/1.1",
                                       "200")
        err = buf.getvalue()
        self.assertNotIn(share_q, err)
        self.assertNotIn(pv_q, err)
        self.assertNotIn(apps_q, err)
        self.assertNotIn(pv_sep_q, err)
        self.assertNotIn(blob_q, err)
        self.assertNotIn(session_q, err)
        self.assertIn("/s/<redacted>", err)
        self.assertIn("/pv/<redacted>", err)
        self.assertIn("/apps/demo/<redacted>", err)
        self.assertIn("/api/plugins/demo/blob/<redacted>", err)
        self.assertIn("/api/plugins/demo/blob/session/<redacted>/complete", err)


    def test_service_scan_dir_failure_returns_tuple(self):
        """目录扫描失败分支必须返回 `([], 0)`，不能回 int。

        缺陷态（旧代码）：目录消失/被换成软链时 `return 0`，`_handle_ls` 里
        `entries, count = ...` 抛 `TypeError: cannot unpack non-iterable int object`，
        请求断连而不是 404。
        """
        inner = os.path.join(self.root1, "sub")
        os.makedirs(inner)
        with open(os.path.join(inner, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("a")
        link = os.path.join(self.root1, "link")
        os.symlink(inner, link)
        root = os.path.realpath(self.root1)
        st = ds._service_state([{"path": root, "name": "files"}])
        entries, count = ds._service_scan_dir(st, inner)
        self.assertIsInstance(entries, list)
        self.assertIsInstance(count, int)
        self.assertEqual(count, 1, entries)
        for bad in (link, os.path.realpath(self._tmp.name),
                    os.path.join(inner, "a.txt")):
            got = ds._service_scan_dir(st, bad)
            self.assertIsInstance(got, tuple, bad)
            self.assertEqual(len(got), 2, bad)
            self.assertEqual(got, ([], 0), bad)


    def test_oversized_range_number_returns_416(self):
        """超长数字的 Range 解析失败必须回 416，不能 ValueError 断连。

        缺陷态（旧代码）：`int(start_s)` 对 5000 位数字在 Python 3.11+ 抛
        `ValueError`（4300 位上限），异常冒泡后连接被重置（RemoteDisconnected）。
        """
        with open(os.path.join(self.root1, "range.txt"), "w", encoding="utf-8") as fh:
            fh.write("0123456789")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        key = self._file_keys(self._page(opener, base))["range.txt"]
        req = urllib.request.Request(
            base + "/f/" + urllib.parse.quote(key, safe="-._~"),
            headers={"Range": "bytes=" + "9" * 5000 + "-"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=5)
        self.assertEqual(ctx.exception.code, 416)
        self.assertEqual(ctx.exception.headers.get("Content-Range"), "bytes */10")


    def test_drain_body_reads_declared_length(self):
        """`_drain_body` 按 Content-Length 有界读掉 body，非法/超限静默。"""
        class Stub:
            pass

        def drain(headers, payload, limit=1024 * 1024):
            stub = Stub()
            stub.headers = headers
            stub.rfile = io.BytesIO(payload)
            ds._PreviewHandler._drain_body(stub, limit=limit)
            return stub.rfile.tell()

        self.assertEqual(drain({"Content-Length": "5"}, b"hello"), 5)
        self.assertEqual(drain({"Content-Length": "10"}, b"0123456789"), 10)
        self.assertEqual(drain({"Content-Length": "10"}, b"0123456789", limit=4), 4)
        for raw in ("", "abc", "-1", "0"):
            self.assertEqual(drain({"Content-Length": raw}, b"xyz"), 0, raw)
        self.assertEqual(drain({}, b"xyz"), 0)


    def test_refresh_post_with_body_keeps_response_whole(self):
        """POST /refresh 带 body 时先 drain，HTTP/1.0 关闭不再 RST 丢大响应。

        缺陷态（旧代码）：handler 不消费请求体，连接关闭时内核发 RST，已写好的大响应
        可能被客户端读成 `ConnectionResetError`（全量测试 flaky 根因）。这里连续 6 轮
        追加文件使响应变大，并逐字节读满 Content-Length 后解析 JSON。
        """
        _proc, port = self._start()
        opener = self._login(port)
        base = "http://127.0.0.1:%d" % port
        csrf = self._csrf(opener, base)
        cookie = self._cookie_header(opener)
        for i in range(6):
            for j in range(100):
                with open(os.path.join(
                        self.root1, "drain-%d-%d.txt" % (i, j)), "w",
                        encoding="utf-8") as fh:
                    fh.write("x")
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.request("POST", "/refresh?full=1", body=b"{}",
                             headers={"Cookie": cookie, "X-CSRF-Token": csrf,
                                      "Content-Type": "application/json"})
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                raw = resp.read()
            except (ConnectionResetError, http.client.RemoteDisconnected) as exc:
                self.fail("POST /refresh 带 body 时连接被 RST：%r" % (exc,))
            finally:
                conn.close()
            payload = json.loads(raw.decode("utf-8"))
            self.assertTrue(payload.get("success"), payload)
            self.assertTrue(payload.get("changed"), payload)
            self.assertGreaterEqual(len(payload.get("files") or []), 100 * (i + 1))


    def test_non_string_ids_return_400_json(self):
        """客户端传非字符串 key/dir_id 时回 400 JSON，不能 unhashable 500/断连。

        缺陷态（旧代码）：`st["files"].get(key)` / `st["dir_paths"].get(dir_id)` 对
        list/dict 抛 `TypeError: unhashable type`，异常冒泡后连接被重置。
        """
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        for path, payload in (
                ("/fs/rename", {"file": [], "name": "x"}),
                ("/fs/rename", {"file": {"a": 1}, "name": "x"}),
                ("/upload/plan", {"dir": []}),
                ("/upload/plan", {"dir": {"a": 1}})):
            status, body = self._api(opener, base, path, payload, csrf)
            self.assertEqual(status, 400, (path, payload, body))
            self.assertFalse(body.get("success", False), (path, payload, body))
            self.assertTrue(body.get("error"), (path, payload, body))


    def test_hosting_folder_file_rejects_middle_symlink(self):
        """发布文件夹内 `alias -> .git` 时不得穿透读取隐藏目录。

        缺陷态（旧代码）：只校验 realpath 仍在该发布文件夹内；`.git` 恰在文件夹内，
        软链会穿透成功。判据应是拼接路径本身已是规范形式（`real == path`）。
        """
        bundle = os.path.join(self.root1, "bundle")
        os.makedirs(os.path.join(bundle, ".git"))
        with open(os.path.join(bundle, ".git", "config"), "w",
                  encoding="utf-8") as fh:
            fh.write("[remote]\nurl = https://secret.example\n")
        with open(os.path.join(bundle, "ok.txt"), "w", encoding="utf-8") as fh:
            fh.write("ok")
        os.symlink(".git", os.path.join(bundle, "alias"))
        root = os.path.realpath(self.root1)
        ds._auth_init(self.data)
        st = ds._service_state([{"path": root, "name": "files"}])
        st["data_dir"] = self.data
        token = ds._hosting_publish_paths(st, [("dir", bundle)])[0]["token"]
        entry = ds._hosting_lookup(self.data, token)
        self.assertIsNotNone(entry)
        self.assertIsNone(ds._hosting_folder_file(st, entry, "alias/config"))
        self.assertIsNone(ds._hosting_folder_file(st, entry, "alias"))
        self.assertEqual(ds._hosting_folder_file(st, entry, "ok.txt"),
                         os.path.join(bundle, "ok.txt"))


    def test_hosting_and_zip_skip_protected_data_dir(self):
        """数据目录位于允许根内时，hosting / /zip 读取面不得泄露保留命名空间。

        缺陷态（旧代码）：`_hosting_scan` 不接收 protected_paths、`_zip_collect` 不判断
        `_is_protected`；发布祖先根或整根打 zip 会列出并下载 `svcdata/peekserver.sqlite3`、
        `svcdata/audit.log`，`/h/<t>/f/svcdata/...` 也可直接取到。
        """
        inside = os.path.join(self.root1, "svcdata")
        os.makedirs(inside)
        with open(os.path.join(self.root1, "ok.txt"), "w", encoding="utf-8") as fh:
            fh.write("ok")
        bundle = os.path.join(self.root1, "bundle")
        os.makedirs(os.path.join(bundle, ".git"))
        with open(os.path.join(bundle, ".git", "config"), "w",
                  encoding="utf-8") as fh:
            fh.write("[remote]\nurl = https://secret.example\n")
        os.symlink(".git", os.path.join(bundle, "alias"))
        _proc, port = self._start(data=inside)
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        page = self._page(opener, base)
        csrf = self._csrf(opener, base)
        root_id = self._root_ids(page)[os.path.realpath(self.root1)]
        # 先确认真实数据文件已落在受保护目录里：旧代码会把它们列进公开页/zip，
        # 否则下面的 assertNotIn 可能是空断言。
        self.assertTrue(os.path.isfile(os.path.join(inside, "peekserver.sqlite3")))
        self.assertTrue(os.path.isfile(os.path.join(inside, "audit.log")))

        # A1) 发布祖先根：匿名列表过滤数据目录，受保护文件直取 404。
        res = self._hosting_publish(opener, base, csrf, dirs=[root_id])
        self.assertTrue(res["success"], res)
        token = res["items"][0]["token"]
        status, _headers, body = self._anon_get(base + "/h/" + token)
        self.assertEqual(status, 200)
        html = body.decode("utf-8")
        self.assertIn("ok.txt", html)
        self.assertNotIn("svcdata", html)
        self.assertNotIn("peekserver.sqlite3", html)
        self.assertNotIn("audit.log", html)
        for rel in ("svcdata/peekserver.sqlite3", "svcdata/audit.log"):
            status, _headers, _body = self._anon_get(
                base + "/h/%s/f/%s" % (token, rel))
            self.assertEqual(status, 404, rel)

        # G) 发布含 `alias -> .git` 中间软链的文件夹：不得穿透。
        bundle_id = next(record["id"] for record in self._js_array(page, "DS_DIRS")
                         if record["path"].endswith("/bundle"))
        res = self._hosting_publish(opener, base, csrf, dirs=[bundle_id])
        self.assertTrue(res["success"], res)
        btoken = res["items"][0]["token"]
        status, _headers, _body = self._anon_get(
            base + "/h/%s/f/alias/config" % btoken)
        self.assertEqual(status, 404)

        # A2) 整根 /zip：归档不得包含受保护命名空间。
        resp = self._zip_form(opener, base, csrf, dirs=[root_id])
        self.assertEqual(resp.status, 200)
        with zipfile.ZipFile(io.BytesIO(resp.read())) as zf:
            names = zf.namelist()
        self.assertTrue(any(name.endswith("ok.txt") for name in names), names)
        self.assertFalse([name for name in names if "svcdata" in name], names)


    def test_fs_rejects_ancestor_of_service_protected_dir(self):
        """受保护的服务数据目录不可被祖先目录的复制/改名/删除带走。

        缺陷态（旧代码）：`_fs_write_guard` 只查被选中的路径本身；选中 `apps`
        （其下含 `apps/svcdata` 这个 protected 目录）复制/改名/删除会成功，
        复制品里的服务数据随后在文件管理器可见。
        """
        root = os.path.realpath(self.root1)
        apps = os.path.join(root, "apps")
        inside = os.path.join(apps, "svcdata")
        os.makedirs(inside)
        with open(os.path.join(inside, "peekserver.sqlite3"), "w",
                  encoding="utf-8") as fh:
            fh.write("secret")
        with open(os.path.join(apps, "ok.txt"), "w", encoding="utf-8") as fh:
            fh.write("ok")
        st = {"roots_real": [root], "protected_paths": [inside], "files": {},
              "dir_paths": {"d0": root, "d1": apps},
              "dir_ids": {root: "d0", apps: "d1"},
              "root_read_only": {}, "show_hidden": False}
        for label, call in (
                ("copy", lambda: ds._fs_copy(st, [], ["d1"], "d0")),
                ("rename", lambda: ds._fs_rename(st, None, "d1", "apps2")),
                ("delete", lambda: ds._fs_delete(st, [], ["d1"]))):
            with self.assertRaises(ds._FsError, msg=label) as ctx:
                call()
            self.assertEqual(ctx.exception.status, 403, label)
        self.assertTrue(os.path.isfile(
            os.path.join(inside, "peekserver.sqlite3")))
        self.assertTrue(os.path.isdir(apps))


    def test_fs_copy_parent_of_peek_still_allowed(self):
        """保持 ——`.peek` 可读可复制，父目录复制不被新检查误伤。"""
        root = os.path.realpath(self.root1)
        src = os.path.join(root, "tools")
        os.makedirs(os.path.join(src, ".peek"))
        with open(os.path.join(src, ".peek", "data.json"), "w",
                  encoding="utf-8") as fh:
            fh.write("{}")
        dst = os.path.join(root, "out")
        os.makedirs(dst)
        st = {"roots_real": [root], "protected_paths": [], "files": {},
              "dir_paths": {"d0": root, "d1": src, "d2": dst},
              "dir_ids": {root: "d0", src: "d1", dst: "d2"},
              "root_read_only": {}, "show_hidden": True}
        done, errors = ds._fs_copy(st, [], ["d1"], "d2")
        self.assertEqual((done, errors), (1, []))
        self.assertTrue(os.path.isfile(
            os.path.join(dst, "tools", ".peek", "data.json")))


    def test_ancestor_symlink_rejected_on_read_paths(self):
        """根内祖先软链不得把文件管理器/分享/托管读路径指进 .trash。"""
        root = os.path.realpath(self.root1)
        os.makedirs(os.path.join(root, ".trash", "batch"))
        with open(os.path.join(root, ".trash", "batch", "old.txt"), "w",
                  encoding="utf-8") as fh:
            fh.write("hidden")
        os.symlink(os.path.join(".trash", "batch"), os.path.join(root, "linkdir"))
        st = {"roots_real": [root], "protected_paths": []}
        via_link = os.path.join(root, "linkdir", "old.txt")
        self.assertTrue(os.path.isfile(via_link))
        self.assertFalse(ds._cached_target_ok(st, via_link))
        self.assertIsNone(ds._share_resolve(
            st, {"root_alias": "r1", "root_hash": ds._share_root_hash(root),
                 "rel": "linkdir/old.txt"}))
        self.assertIsNone(ds._hosting_resolve(
            st, {"kind": "file", "root_hash": ds._share_root_hash(root),
                 "rel": "linkdir/old.txt"}))


    def test_hosting_resolve_rechecks_protected_path(self):
        """已有 file token 在配置变更后也不能读取后来受保护的文件。"""
        root = os.path.realpath(self.root1)
        inside = os.path.join(root, "svcdata")
        os.makedirs(inside)
        with open(os.path.join(inside, "secret.txt"), "w", encoding="utf-8") as fh:
            fh.write("secret")
        st = {"roots_real": [root], "protected_paths": [inside]}
        self.assertIsNone(ds._hosting_resolve(
            st, {"kind": "file", "root_hash": ds._share_root_hash(root),
                 "rel": "svcdata/secret.txt"}))


    def test_usb_edit_respects_capacity_quota(self):
        """USB 匿名面 /fs/write 增长也必须预留容量，不能绕过 --size。"""
        root = os.path.realpath(self.root1)
        path = os.path.join(root, "a.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("x")
        st = {"usb": True, "usb_capacity": 10, "usb_used": 10,
              "usb_reserved": 0, "usb_quota_lock": threading.Lock(),
              "usb_usage": lambda: 10, "upload": {"max_bytes": 0},
              "files": {"k": path}, "roots_real": [root],
              "root_read_only": {}, "protected_paths": [], "show_hidden": False,
              "data_dir": self.data}
        with self.assertRaises(ds._FsError) as ctx:
            ds._fs_edit(st, "k", "12345", os.path.getmtime(path))
        self.assertEqual(ctx.exception.status, 413)
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "x")
        self.assertEqual(st.get("usb_reserved"), 0)
        st["usb_capacity"] = 100
        res = ds._fs_edit(st, "k", "12345", os.path.getmtime(path))
        self.assertTrue(res["success"])
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "12345")
        self.assertEqual(st.get("usb_reserved"), 0)


    def test_request_state_session_fields_are_isolated(self):
        """session 字段不得写进共享 state；索引写仍委托共享 state。"""
        base = {"next_key": 1, "files": {}}
        first = ds._RequestState(base)
        second = ds._RequestState(base)
        self.assertTrue(bool(first))
        first.update({"csrf": "A", "username": "a", "user_id": 1,
                      "expires_at": 10})
        second.update({"csrf": "B", "username": "b", "user_id": 2,
                       "expires_at": 20})
        self.assertEqual(first["csrf"], "A")
        self.assertEqual(second["csrf"], "B")
        self.assertNotIn("csrf", base)
        first["next_key"] += 1
        self.assertEqual(base["next_key"], 2)
        ds._bump_index_rev(first)
        self.assertEqual(base.get("index_rev"), 1)


    def test_share_edit_ledger_failure_is_not_silent(self):
        """分享编辑轮次账本更新失败必须返回失败，不能假报成功。"""
        with open(os.path.join(self.root1, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello")
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        share = self._create_share(
            opener, base, csrf,
            [self._share_keys(opener, base)["a.txt"]], allow_edit=True)
        anon = self._opener()
        page, action = self._share_unlock_view(anon, base, share)
        item = self._share_files(page)[0]
        conn = sqlite3.connect(os.path.join(self.data, "peekserver.sqlite3"))
        try:
            conn.execute(
                "CREATE TRIGGER fail_share_items_update BEFORE UPDATE ON share_items "
                "BEGIN SELECT RAISE(ABORT, 'ledger down'); END")
            conn.commit()
        finally:
            conn.close()
        status, body = self._json_call(
            anon, base, share["path"] + "/w/0",
            {"content": "changed", "mt": item["mt"]}, action)
        self.assertEqual(status, 500, body)
        self.assertFalse(body.get("success", False), body)


    def test_deep_json_returns_400(self):
        """深嵌套 JSON 的 RecursionError 不得变成连接异常。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        raw = ('{"show":' + '[' * 10000 + ']' * 10000 + '}').encode("utf-8")
        req = urllib.request.Request(
            base + "/hidden", data=raw, method="POST",
            headers={"Content-Type": "application/json", "X-CSRF-Token": csrf})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=5)
        self.assertEqual(ctx.exception.code, 400)


    def test_plugins_dir_rejects_symlink(self):
        """plugins.dir 的软链检查不能因为先 realpath 而恒为 False。"""
        target = os.path.join(self._tmp.name, "real-plugins")
        os.makedirs(target)
        link = os.path.join(self._tmp.name, "link-plugins")
        os.symlink(target, link)
        with self.assertRaises(ValueError):
            ds._config_plugins_dir({"plugins": {"dir": link}},
                                   self.data, self._tmp.name)


    def test_session_cookie_attributes(self):
        """/真实登录响应的 session cookie 与安全属性。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._opener_no_redirect()
        with opener.open(base + "/login", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        data = urllib.parse.urlencode({
            "csrf": csrf, "username": "admin", "password": "test-password",
            "next": "/",
        }).encode("utf-8")
        req = urllib.request.Request(base + "/login", data=data, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(req, timeout=3)
        self.assertEqual(ctx.exception.code, 303)
        cookies = ctx.exception.headers.get_all("Set-Cookie") or []
        session = next((c for c in cookies
                        if c.startswith(ds._SERVICE_SESSION_COOKIE + "=")), "")
        self.assertTrue(session, cookies)
        self.assertIn("HttpOnly", session)
        self.assertIn("SameSite=Strict", session)
        # HTTP 本机登录不带 Secure；HTTPS 判定走 cookie header helper。
        secure = ds._auth_cookie_header(
            ds._SERVICE_SESSION_COOKIE, "tok", 3600, True)
        insecure = ds._auth_cookie_header(
            ds._SERVICE_SESSION_COOKIE, "tok", 3600, False)
        self.assertIn("Secure", secure)
        self.assertNotIn("Secure", insecure)
        self.assertIn("HttpOnly", secure)
        self.assertIn("SameSite=Strict", secure)


    def test_write_routes_reject_foreign_origin(self):
        """/主服务写面统一拒绝跨源 Origin，而非只覆盖两条路由。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        opener = self._login(port)
        csrf = self._csrf(opener, base)
        for path in ("/hidden", "/refresh", "/fs/mkdir", "/upload", "/share",
                     "/hosting/publish", "/trash/retention",
                     "/api/plugins/demo/storage", "/logout"):
            status, body = self._api(
                opener, base, path, {}, csrf,
                headers={"Origin": "https://evil.example"})
            self.assertEqual(status, 403, (path, body))


    def test_render_placeholders_single_pass(self):
        """/插入值里的占位符不得被后续替换再次展开。"""
        rendered = ds._render_placeholders(
            "a=__A__ b=__B__ c=__MISSING__",
            {"__A__": "__B__", "__B__": "X"})
        self.assertEqual(rendered, "a=__B__ b=X c=__MISSING__")
        self.assertEqual(ds._render_placeholders("__A__", {"__A__": 5}), "5")


    def test_service_page_does_not_expand_placeholder_names(self):
        """/目录名含 __FILES__/__CSP_NONCE__ 时页面数据不得被二次替换。"""
        os.makedirs(os.path.join(self.root1, "__FILES__"))
        os.makedirs(os.path.join(self.root1, "__CSP_NONCE__"))
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        page = self._page(self._login(port), base)
        names = {rec.get("name") for rec in self._js_array(page, "DS_DIRS")}
        self.assertIn("__FILES__", names)
        self.assertIn("__CSP_NONCE__", names)


    def test_modal_dialog_semantics_and_paste_gate_contract(self):
        """/四个弹层有对话框语义，网格/弹层上下文纳入粘贴门控。"""
        _proc, port = self._start()
        base = "http://127.0.0.1:%d" % port
        page = self._page(self._login(port), base)
        for mid in ("shareOv", "hostingOv", "shareHistoryOv", "conflictOv"):
            match = re.search(r'<[^>]*\bid="%s"[^>]*>' % mid, page)
            self.assertIsNotNone(match, mid)
            tag = match.group(0)
            self.assertIn('role="dialog"', tag, mid)
            self.assertIn('aria-modal="true"', tag, mid)
            self.assertIn("aria-label=", tag, mid)
        self.assertIn("function _topOpenModal()", page)
        self.assertIn('document.querySelector(".modal.open")', page)
        self.assertIn('document.querySelector(".xsheet.open")', page)
        self.assertIn(
            "CONFIRM||ACCT_CONFIRM||ACCT_OPEN||WCMD||CMD||PV_VIEW||LBED.on",
            page)



if __name__ == "__main__":
    unittest.main()

# 真机布局探针：在真实 chrome 里量条件按钮显隐前后的头部几何。
# `realOverlap` 用**二维矩形相交**判定（首版只比水平投影，把 760px 下"已分行"
# 误报成遮挡——分行后水平投影必然重叠，但竖直方向不相交）。
_LAYOUT_PROBE_JS = """
const puppeteer = require(%(core)r);
(async () => {
  const browser = await puppeteer.launch({ executablePath: %(exe)r, args: ['--no-sandbox'] });
  const out = {};
  for (const w of [2000, 1560, 1280, 1000, 800, 760, 600]) {
    const page = await browser.newPage();
    await page.setViewport({ width: w, height: 900 });
    await page.goto(process.argv[2], { waitUntil: 'load' });
    const m = () => page.evaluate(() => {
      const tb = document.querySelector('.tb'), t = document.querySelector('header.top .t');
      const tr = t.getBoundingClientRect(), br = tb.getBoundingClientRect();
      const vis = [...tb.children].filter(c => getComputedStyle(c).display !== 'none');
      const tops = new Set(vis.map(c => { const r = c.getBoundingClientRect();
        return Math.round(r.top + r.height / 2); }));
      const realOverlap = br.left < tr.right - 1 && br.top < tr.bottom - 1 && br.bottom > tr.top + 1;
      return { rows: tops.size, titleX: Math.round(tr.left), realOverlap: realOverlap,
               docOverflow: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1 };
    });
    const before = await m();
    await page.click('table.list tbody tr:first-child a.star');
    await new Promise(r => setTimeout(r, 200));
    const after = await m();
    out[String(w)] = { before: before, after: after };
    await page.close();
  }
  await browser.close();
  console.log(JSON.stringify(out));
})();
"""


class TestUsbMode(unittest.TestCase):
    """网络 U 盘（挂载点门控/匿名文件管理/503）。真起子进程 + 真 HTTP。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.join(self._tmp.name, "usb")
        os.makedirs(self.root)
        with open(os.path.join(self.root, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("hello usb\n")
        self.data = os.path.join(self._tmp.name, "data")
        self.script = os.path.abspath(os.path.join(os.path.dirname(__file__), "..",
                                                   "peekserver.py"))
        self.procs = []

    @staticmethod
    def _free_port():
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]
        finally:
            sock.close()

    def _cleanup_proc(self, proc):
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        if proc.stderr is not None:
            proc.stderr.close()

    def _start(self, extra=(), plain=True, wait=200):
        port = self._free_port()
        cmd = [sys.executable, self.script, "usb", self.root,
               "--port", str(port), "--host", "127.0.0.1",
               "--data-dir", self.data, "--poll", "0.2"]
        if plain:
            cmd.append("--allow-plain-dir")
        cmd.extend(extra)
        proc = subprocess.Popen(cmd, cwd=os.path.dirname(self.script),
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                text=True)
        self.procs.append(proc)
        self.addCleanup(self._cleanup_proc, proc)
        status, _body, _headers = self._wait(port, wait)
        self.assertEqual(status, wait, "USB 启动未达到预期状态")
        return port, proc

    def _request(self, port, path, method="GET", data=None, headers=None):
        req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path),
                                     data=data, headers=headers or {}, method=method)
        try:
            with urllib.request.urlopen(req, timeout=4) as resp:
                return resp.status, resp.read().decode("utf-8", "replace"), dict(resp.headers)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace"), dict(exc.headers)

    def _wait(self, port, want, timeout=8.0):
        deadline = time.time() + timeout
        last = (None, "", {})
        while time.time() < deadline:
            try:
                last = self._request(port, "/healthz")
                if last[0] == want:
                    return last
            except (urllib.error.URLError, OSError):
                pass
            time.sleep(0.1)
        return last

    def _json_post(self, port, path, payload, origin=None):
        headers = {"Content-Type": "application/json"}
        if origin is not None:
            headers["Origin"] = origin
        return self._request(port, path, "POST", json.dumps(payload).encode("utf-8"),
                             headers)

    def _multipart(self, port, path, content):
        boundary = "----peekusb"
        body = (("--%s\r\nContent-Disposition: form-data; name=\"file\"; "
                 "filename=\"up.bin\"\r\nContent-Type: application/octet-stream\r\n\r\n"
                 % boundary).encode("utf-8") + content +
                ("\r\n--%s--\r\n" % boundary).encode("utf-8"))
        return self._request(port, path, "POST", body,
                             {"Content-Type": "multipart/form-data; boundary=%s" % boundary})

    @staticmethod
    def _root_id(page):
        match = re.search(r'DS_ROOT_IDS=\{".*?":\s*"([^"]+)"\}', page)
        return match.group(1) if match else ""

    def test_help_lists_usb(self):
        proc = subprocess.run([sys.executable, self.script, "usb", "--help"],
                              cwd=os.path.dirname(self.script), capture_output=True,
                              text=True, timeout=15)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("--allow-plain-dir", proc.stdout)
        self.assertIn("U 盘挂载点", proc.stdout)

    def test_page_and_health(self):
        port, _proc = self._start(["--name", "测试U盘", "--admin-url", "https://admin.example/"])
        status, body, _headers = self._request(port, "/")
        self.assertEqual(status, 200)
        self.assertIn("DS_USB_VIEW=1", body)
        self.assertIn("DS_SERVICE=1", body)
        self.assertIn('DS_ADMIN_URL="https://admin.example/"', body)
        self.assertIn("a.txt", body)
        status, body, _headers = self._request(port, "/healthz")
        self.assertEqual(status, 200)
        self.assertIn('"usb": "present"', body)

    def test_no_auth_mkdir_and_hard_delete(self):
        port, _proc = self._start()
        _status, page, _headers = self._request(port, "/")
        rid = self._root_id(page)
        self.assertTrue(rid)
        status, body, _headers = self._json_post(port, "/fs/mkdir",
                                                 {"dir": rid, "name": "sub"})
        self.assertEqual(status, 200, body)
        self.assertTrue(os.path.isdir(os.path.join(self.root, "sub")))
        key = re.search(r'"k":\s*"([^"]+)"', page).group(1)
        status, body, _headers = self._json_post(port, "/fs/delete",
                                                 {"files": [key], "dirs": []})
        self.assertEqual(status, 200, body)
        self.assertFalse(os.path.exists(os.path.join(self.root, "a.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".trash")))

    def test_origin_guard(self):
        port, _proc = self._start()
        _status, page, _headers = self._request(port, "/")
        rid = self._root_id(page)
        payload = {"dir": rid, "name": "x"}
        self.assertEqual(self._json_post(port, "/fs/mkdir", payload, origin="null")[0], 403)
        self.assertEqual(self._json_post(port, "/fs/mkdir", payload,
                                         origin="http://evil.example")[0], 403)
        self.assertEqual(self._json_post(port, "/fs/mkdir", payload,
                                         origin="http://127.0.0.1:%d" % port)[0], 200)
        self.assertEqual(self._request(port, "/", headers={"Host": "evil.example"})[0], 403)

    def test_absent_503_and_reinsert(self):
        port, _proc = self._start()
        shutil.rmtree(self.root)
        status, _body, _headers = self._wait(port, 503)
        self.assertEqual(status, 503)
        status, body, headers = self._request(port, "/")
        self.assertEqual(status, 503)
        self.assertIn("USB 未插入", body)
        self.assertEqual(headers.get("Refresh"), "5")
        os.makedirs(self.root)
        status, _body, _headers = self._wait(port, 200)
        self.assertEqual(status, 200)
        _proc.terminate()
        _out, err = _proc.communicate(timeout=5)
        self.assertNotIn("Traceback", err)

    def test_capacity_and_read_only(self):
        port, _proc = self._start(["--size", "1K"])
        status, _body, _headers = self._multipart(port, "/upload?dir=d1", b"x" * 2048)
        self.assertEqual(status, 413)
        port2, _proc2 = self._start(["--read-only"])
        status, _body, _headers = self._multipart(port2, "/upload?dir=d1", b"x")
        self.assertEqual(status, 403)

    def test_requires_mountpoint_by_default(self):
        port, _proc = self._start(plain=False, wait=503)
        self.assertEqual(port, port)
        status, body, _headers = self._request(port, "/healthz")
        self.assertEqual(status, 503)
        self.assertIn('"usb": "absent"', body)

    @staticmethod
    def _mount_entry(path, fstype, source="/dev/sdb1", opts="rw,relatime"):
        return {"path": path, "fstype": fstype, "source": source, "opts": opts}

    def test_mount_point_prefers_real_fs_over_autofs_placeholder(self):
        """automount 把 autofs 占位叠在真 FS 下时，门控必须认真 FS。

        缺陷态（旧代码）：`_usb_mount_point` 返回 mountinfo 第一条匹配（autofs）→
        `_usb_present` 判缺席 → 自动寻盘/`--label`/显式路径全部 waiting / 503。
        真机 Ventoy 证据：id=208 `autofs systemd-1` 在前、id=360 `exfat /dev/sdb1`
        在后（208 是 360 的父挂载）。
        """
        root = os.path.realpath(self.root)
        entries = [self._mount_entry(root, "autofs", source="systemd-1"),
                   self._mount_entry(root, "exfat")]
        with mock.patch.object(ds, "_usb_mounts", return_value=entries):
            self.assertEqual(ds._usb_mount_point(root).get("fstype"), "exfat")
            self.assertIs(ds._usb_present(root, True), True)
            self.assertEqual(ds._usb_resolve(root, None, False), (root, ""))

    def test_mount_placeholder_autofs_alone_stays_absent(self):
        """ 停止条件：只有 automount 占位（真 FS 未挂载）时仍须判缺席。

        防止修复把「缺盘 503」改成「autofs 占位也当可服务」。
        """
        root = os.path.realpath(self.root)
        entries = [self._mount_entry(root, "autofs", source="systemd-1")]
        with mock.patch.object(ds, "_usb_mounts", return_value=entries):
            self.assertIs(ds._usb_present(root, True), False)
            self.assertEqual(ds._usb_resolve(root, None, False),
                             (None, "waiting for %s" % root))

    def test_mount_point_topmost_overmount_wins(self):
        """同一路径双真 FS 叠挂时取最上层（mountinfo 后出现者）。"""
        root = os.path.realpath(self.root)
        entries = [self._mount_entry(root, "exfat"),
                   self._mount_entry(root, "vfat", source="/dev/sdb2")]
        with mock.patch.object(ds, "_usb_mounts", return_value=entries):
            self.assertEqual(ds._usb_mount_point(root).get("fstype"), "vfat")

    def test_read_only_uses_real_fs_opts(self):
        """只读判定必须取真 FS 的 opts，不能被 autofs 占位的 `rw` 掩盖。"""
        root = os.path.realpath(self.root)
        entries = [self._mount_entry(root, "autofs", source="systemd-1", opts="rw,relatime"),
                   self._mount_entry(root, "exfat", opts="ro,relatime")]
        with mock.patch.object(ds, "_usb_mounts", return_value=entries):
            self.assertIs(ds._usb_read_only(root, False), True)

    def test_refresh_after_delete_returns_current_index(self):
        """USB 删除后的手动刷新必须回新索引，否则列表不自动更新。

        缺陷态（旧代码）：写处理器在回响应前 eager 刷新了索引，客户端随后的
        `/refresh?full=1` 因前后签名恒等回 `changed:false`；前端按  快路径忽略，
        已删项留在列表里（真机反馈「删除不会自动更新」）。
        """
        port, _proc = self._start()
        _status, page, _headers = self._request(port, "/")
        key = re.search(r'"k":\s*"([^"]+)"', page).group(1)
        status, body, _headers = self._json_post(
            port, "/fs/delete", {"files": [key], "dirs": []},
            origin="http://127.0.0.1:%d" % port)
        self.assertEqual(status, 200, body)
        status, body, _headers = self._request(port, "/refresh?full=1", "POST")
        self.assertEqual(status, 200, body)
        payload = json.loads(body)
        self.assertIs(payload.get("changed"), True)
        self.assertNotIn("a.txt", [f.get("n") for f in payload.get("files") or []])

    def test_refresh_after_mkdir_returns_current_index(self):
        """新建目录后的手动刷新必须回新目录（同一条 eager refresh 路径）。"""
        port, _proc = self._start()
        _status, page, _headers = self._request(port, "/")
        rid = self._root_id(page)
        self._json_post(port, "/fs/mkdir", {"dir": rid, "name": "sub2"})
        status, body, _headers = self._request(port, "/refresh?full=1", "POST")
        self.assertEqual(status, 200, body)
        payload = json.loads(body)
        self.assertIs(payload.get("changed"), True)
        self.assertIn("sub2", [d.get("name") for d in payload.get("dirs") or []])

    def test_watch_refresh_without_full_stays_small(self):
        """ 停止条件：5s 轮询（无 full）在无变化时仍回 `changed:false`，不传全量。"""
        port, _proc = self._start()
        status, body, _headers = self._request(port, "/refresh", "POST")
        self.assertEqual(status, 200, body)
        payload = json.loads(body)
        self.assertIs(payload.get("changed"), False)
        self.assertNotIn("files", payload)

    def test_poll_since_rev_sees_other_client_write(self):
        """USB 写后另一个客户端带 since 的 5s 轮询必须拿到新索引。

        缺陷态（0.76.1）：`_usb_after_write()` 已 eager 刷新 `dir_sig`，另一个客户端的
        `/refresh`（无 full）恒 `changed:false`，只有手动 full 或整页刷新才看得到。
        """
        port, _proc = self._start()
        status, body, _headers = self._request(port, "/refresh", "POST")
        self.assertEqual(status, 200, body)
        baseline = json.loads(body)
        self.assertIs(baseline.get("changed"), False)
        self.assertIsInstance(baseline.get("rev"), int, baseline)
        rev0 = baseline["rev"]
        status, body, _headers = self._multipart(port, "/upload?dir=d1", b"new")
        self.assertEqual(status, 200, body)
        status, body, _headers = self._request(port, "/refresh?since=%d" % rev0, "POST")
        self.assertEqual(status, 200, body)
        payload = json.loads(body)
        self.assertIs(payload.get("changed"), True, payload)
        self.assertGreater(payload.get("rev", 0), rev0, payload)
        self.assertIn("up.bin", [f.get("n") for f in payload.get("files") or []])
        rev1 = payload["rev"]
        status, body, _headers = self._request(port, "/refresh?since=%d" % rev1, "POST")
        self.assertEqual(status, 200, body)
        payload = json.loads(body)
        self.assertIs(payload.get("changed"), False, payload)
        self.assertNotIn("files", payload)
        # USB 重启后 rev 归零；客户端拿更大的旧 rev 也必须拿到全量（不能卡死）
        status, body, _headers = self._request(port, "/refresh?since=%d" % (rev1 + 1000),
                                               "POST")
        self.assertEqual(status, 200, body)
        payload = json.loads(body)
        self.assertIs(payload.get("changed"), True, payload)
        self.assertIn("up.bin", [f.get("n") for f in payload.get("files") or []])

    def test_browser_auto_refresh_with_preview_open(self):
        """预览打开时 5s 轮询仍更新列表，但不关闭/重置预览。"""
        port, _proc = self._start()
        base = "http://127.0.0.1:%d/" % port

        def _add_b():
            with open(os.path.join(self.root, "b.txt"), "w", encoding="utf-8") as fh:
                fh.write("b")

        threading.Timer(3.0, _add_b).start()
        js = _JS_USB_WATCH_PREVIEW.replace("URLV", json.dumps(base))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertTrue(r["before"]["pv"], "前置：预览应已打开")
        self.assertTrue(r["after"]["pv"], "轮询不应关闭预览")
        self.assertTrue(r["after"]["hasB"], "预览打开时列表也应自动刷新")
        self.assertEqual(r["before"]["scroll"], r["after"]["scroll"],
                         "轮询不应重置预览滚动位置")

    def test_volume_name_defaults_to_label_or_basename(self):
        cfg = {"data_dir": self.data, "require_mount": False, "size": None,
               "read_only": False, "name": "", "host": "127.0.0.1",
               "admin_url": ""}
        with mock.patch.object(ds, "_usb_volume_label", return_value="Ventoy"):
            st = ds._usb_build_state(self.root, cfg)
        self.assertEqual(st["name"], "Ventoy")
        self.assertEqual(st["root_names"][st["usb_root"]], "Ventoy")
        with mock.patch.object(ds, "_usb_volume_label", return_value=""):
            st = ds._usb_build_state(self.root, cfg)
        self.assertEqual(st["name"], os.path.basename(self.root))

    def test_size_parser(self):
        self.assertEqual(ds._usb_parse_size("32G"), 32 * 1024 ** 3)
        self.assertEqual(ds._usb_parse_size("512M"), 512 * 1024 ** 2)
        self.assertIsNone(ds._usb_parse_size(None))
        with self.assertRaises(ValueError):
            ds._usb_parse_size("banana")

    def test_public_bind_classification_and_guard(self):
        """通配地址也按潜在公网暴露处理；未给 --allow-public 必须拒绝。

        缺陷态（旧代码）：`_usb_is_public_bind` 只看 `is_global`，`0.0.0.0`/`::` 被判成
        安全绑定，无鉴权的网络 USB 可直接监听所有接口（含公网）。
        """
        for host in ("0.0.0.0", "::", "[::]", "8.8.8.8"):
            self.assertIs(ds._usb_is_public_bind(host), True, host)
        for host in ("10.0.1.5", "127.0.0.1", "10.0.0.7", "fe80::1",
                     "localhost", ""):
            self.assertIs(ds._usb_is_public_bind(host), False, host)
        self.assertTrue(ds._usb_is_wildcard_bind("0.0.0.0"))
        self.assertTrue(ds._usb_is_wildcard_bind("::"))
        self.assertTrue(ds._usb_is_wildcard_bind("[::]"))
        self.assertFalse(ds._usb_is_wildcard_bind("10.0.1.5"))
        # 主机名按解析结果分类，避免 --host 解析到公网时绕过守卫。
        with mock.patch.object(
                ds.socket, "getaddrinfo",
                return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "",
                               ("8.8.8.8", 0))]):
            self.assertIs(ds._usb_is_public_bind("public.example"), True)
        with mock.patch.object(
                ds.socket, "getaddrinfo",
                return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "",
                               ("10.0.1.20", 0))]):
            self.assertIs(ds._usb_is_public_bind("lan.example"), False)
        # 拒绝发生在建 listener 之前：monkeypatch server 证明没有真绑定。
        for host in ("0.0.0.0", "::", "8.8.8.8"):
            with mock.patch.object(ds, "_BoundedThreadingHTTPServer") as factory:
                with self.assertRaises(ValueError):
                    ds.run_usb(path=self.root, host=host, port=0,
                               allow_plain_dir=True, data_dir=self.data)
                factory.assert_not_called()

    def test_overwrite_is_hard_delete_without_trash(self):
        """USB 面是硬删语义，覆盖同名文件不得创建 `.trash`。

        缺陷态（旧代码）：overwrite 走 `_trash_existing_for_upload`，会在 U 盘根下
        建 `.trash/` 并保留旧内容，与"硬删/无回收站"的 USB 语义冲突。
        """
        port, _proc = self._start()
        _status, page, _headers = self._request(port, "/")
        rid = self._root_id(page)
        boundary = "----peekusb-overwrite"
        body = (("--%s\r\nContent-Disposition: form-data; name=\"file\"; "
                 "filename=\"a.txt\"\r\nContent-Type: text/plain\r\n\r\n"
                 % boundary).encode("utf-8") + b"overwritten" +
                ("\r\n--%s--\r\n" % boundary).encode("utf-8"))
        status, payload, _headers = self._request(
            port, "/upload?dir=%s&on_conflict=overwrite" % rid, "POST", body,
            {"Content-Type": "multipart/form-data; boundary=%s" % boundary})
        self.assertEqual(status, 200, payload)
        with open(os.path.join(self.root, "a.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"overwritten")
        self.assertFalse(os.path.exists(os.path.join(self.root, ".trash")),
                         "USB overwrite 不应创建 .trash")
