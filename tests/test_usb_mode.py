"""网络 USB 模式的匿名 LAN 面测试。"""

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

import peekserver as ds
from tests.helpers import (
    _run_probe_js,
)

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

_JS_USB_REFRESH_RACE = r"""
const puppeteer = require(CORE);
const fs = require('fs');
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  try {
    const p = await b.newPage();
    const errors = [];
    p.on('pageerror', e => errors.push(String(e)));
    await p.setViewport({ width: 1440, height: 900 });
    await p.evaluateOnNewDocument(() => {
      // 只用 pageshow 触发同一轮询，避免定时器与测试争抢请求。
      const interval = window.setInterval;
      window.setInterval = (fn, ms, ...args) =>
        ms === 5000 ? 0 : interval(fn, ms, ...args);
    });
    await p.goto(URLV, { waitUntil: 'networkidle0' });
    const idle = () => p.waitForFunction(() => !document.getElementById('refresh').disabled);
    await idle();
    async function hold(name, manual = false) {
      fs.writeFileSync(ROOTV + '/' + name, name);
      await p.evaluate(manual => {
        const fetch = window.fetch;
        window.fetch = async (...args) => {
          if (!String(args[0]).includes('/refresh')) return fetch(...args);
          window.fetch = fetch;
          const response = await fetch(...args);
          await new Promise(resolve => { window.releaseRefresh = resolve; });
          return response;
        };
        if (manual) document.getElementById('refresh').click();
        else window.dispatchEvent(new Event('pageshow'));
      }, manual);
      await p.waitForFunction(() => !!window.releaseRefresh, { timeout: 5000 });
    }
    async function release() {
      await p.evaluate(() => { window.releaseRefresh(); delete window.releaseRefresh; });
      await idle();
    }
    async function open(name) {
      await p.evaluate(name => [...document.querySelectorAll('#content a[data-open]')]
        .find(a => a.textContent === name).click(), name);
      await p.waitForSelector('#pvBody pre.txt', { timeout: 5000 });
      await p.evaluate(() => { window.previewNode = document.querySelector('#pvBody pre.txt'); });
    }
    const snapshot = () => p.evaluate(() => ({
      open: !document.getElementById('pvPane').hidden,
      name: document.getElementById('lbCap').textContent,
      same: window.previewNode.isConnected,
      list: document.getElementById('content').textContent,
      draft: document.querySelector('#pvBody .lb-ta')?.value
    }));
    await hold('first.txt');
    await open('a.txt');
    await release();
    const opened = await snapshot();
    if (!opened.open) await open('a.txt');
    await hold('second.txt', true);
    await open('b.txt');
    await release();
    const switched = await snapshot();
    await p.evaluate(() => document.getElementById('lbClose').click());
    await hold('third.txt');
    await open('a.txt');
    await p.click('#lbEdit');
    await p.waitForSelector('#pvBody .lb-ta');
    await p.evaluate(() => {
      const ta = document.querySelector('#pvBody .lb-ta');
      ta.value = 'unsaved';
      ta.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await release();
    const edited = await snapshot();
    if (edited.draft) await p.evaluate(() => document.getElementById('pvDiscard').click());
    await p.evaluate(() => window.dispatchEvent(new Event('pageshow')));
    await idle();
    const resumed = await snapshot();
    await open('b.txt');
    fs.unlinkSync(ROOTV + '/b.txt');
    await p.evaluate(() => window.dispatchEvent(new Event('pageshow')));
    await idle();
    const deleted = await snapshot();
    console.log(JSON.stringify({ errors, opened, switched, edited, resumed, deleted }));
  } finally { await b.close(); }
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

    def test_browser_refresh_during_preview_and_edit(self):
        """延迟真实刷新响应，覆盖请求期间打开、切换和编辑预览。"""
        with open(os.path.join(self.root, "b.txt"), "w", encoding="utf-8") as fh:
            fh.write("second file")
        port, _proc = self._start()
        js = (_JS_USB_REFRESH_RACE.replace("URLV", json.dumps("http://127.0.0.1:%d/" % port))
              .replace("ROOTV", json.dumps(self.root)))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        for step, name, added in (("opened", "a.txt", "first.txt"),
                                  ("switched", "b.txt", "second.txt")):
            with self.subTest(step=step):
                self.assertTrue(r[step]["open"], r[step])
                self.assertEqual(r[step]["name"], name)
                self.assertTrue(r[step]["same"], "晚到的响应不应重建新预览")
                self.assertIn(added, r[step]["list"])
        self.assertEqual(r["edited"].get("draft"), "unsaved", r["edited"])
        self.assertNotIn("third.txt", r["edited"]["list"])
        self.assertIn("third.txt", r["resumed"]["list"])
        self.assertFalse(r["deleted"]["open"], "当前文件确实删除时仍应关闭预览")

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

    def test_eject_plain_dir_denied(self):
        port, _ = self._start(["--allow-eject"])
        self.assertIn('DS_EJECT=""', self._request(port, "/")[1])
        self.assertEqual(self._request(port, "/usb/eject", "POST", b"")[0], 403)

    def test_eject_device_checks(self):
        with mock.patch.object(ds.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 1, stderr=b"UDisks2.Error.NotAuthorized")
            self.assertIsNone(ds._usb_udisks("unmount", "/dev/sdz1"))
            self.assertEqual(run.call_args[0][0], [
                "udisksctl", "unmount", "--no-user-interaction", "-b", "/dev/sdz1"])
        target = ("/dev/sdz1", "/dev/sdz", "/sys/fake", "15")
        st = {"usb_root": self.root, "usb_target": target, "present": True}
        with mock.patch.object(ds, "_usb_target", return_value=None) as detect, \
                mock.patch.object(ds, "_usb_disk_idle", return_value=False) as idle, \
                mock.patch.object(ds, "_usb_udisks") as call:
            self.assertEqual(ds._usb_eject(st)[0], 409)
            detect.return_value = target
            self.assertEqual(ds._usb_eject(st)[0], 409)
            call.assert_not_called()
            idle.return_value = True
            call.return_value = None
            self.assertEqual(ds._usb_eject(st)[0], 403)
            self.assertEqual(st["usb_eject_token"], "denied")
            call.return_value = False
            self.assertNotEqual(ds._usb_eject(st)[0], 200)
            self.assertTrue(st["present"])
            call.side_effect = [True, False]
            self.assertNotEqual(ds._usb_eject(st)[0], 200)
            self.assertFalse(st["present"])
            self.assertNotIn("usb_safe", st)
            self.assertEqual(call.call_args_list[-2:], [
                mock.call("unmount", "/dev/sdz1"), mock.call("power-off", "/dev/sdz")])

    def _eject_server(self):
        st = ds._usb_build_state(self.root, {"data_dir": self.data, "host": "127.0.0.1"})
        st.update(usb_eject_token="this-insertion", usb_target=("part", "disk", "sys", "1"))

        class Handler(ds._UsbHandler):
            state = st

        server = ds._BoundedThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return server.server_port, Handler

    def test_eject_guard(self):
        port, handler = self._eject_server()
        headers = {"Origin": "http://127.0.0.1:%d" % port, "X-USB-Eject": "this-insertion"}

        def post(h):
            return self._request(port, "/usb/eject", "POST", b"", h)[0]

        with mock.patch.object(ds, "_usb_eject") as eject:
            self.assertEqual(post(dict(headers, Origin="null")), 403)
            self.assertEqual(post({"X-USB-Eject": "this-insertion"}), 403)
            self.assertEqual(post(dict(headers, **{"X-USB-Eject": "previous"})), 403)
            with mock.patch.object(handler, "_active", 1):
                self.assertEqual(post(headers), 409)
            with mock.patch.dict(ds._FS_JOBS, {"copy": {"finished": None}}):
                self.assertEqual(post(headers), 409)
            eject.assert_not_called()

    def test_eject_browser(self):
        port, handler = self._eject_server()
        js = r"""
const puppeteer=require(CORE);
(async()=>{
  const b=await puppeteer.launch({executablePath:EXE,args:['--no-sandbox','--disable-dev-shm-usage']});
  try {
    const p=await b.newPage();
    p.setDefaultTimeout(6000);
    const result=[];
    for(const width of [1440,390]){
      await p.setViewport({width,height:850});
      await p.goto(URLV);
      await p.click('#acctBtn');
      result.push(await p.$eval('#acctEject',e=>e.innerText));
      await p.click('#acctEject');
      result.push(await p.evaluate(()=>document.activeElement.id));
      await p.click('#acctCancel');
      result.push(await p.$eval('#acctEject',e=>!e.hidden));
    }
    await p.click('#acctEject');
    await Promise.all([p.waitForNavigation(),p.click('#acctConfirm')]);
    result.push(await p.evaluate(()=>document.body.innerText.includes('safe to remove')));
    console.log(JSON.stringify(result));
  } finally {await b.close();}
})().catch(e=>{console.error(e);process.exit(1);});
""".replace("URLV", json.dumps("http://127.0.0.1:%d/" % port))
        with mock.patch.object(ds, "_usb_target", return_value=handler.state["usb_target"]), \
                mock.patch.object(ds, "_usb_disk_idle", return_value=True), \
                mock.patch.object(ds, "_usb_udisks", return_value=True) as call:
            self.assertEqual(_run_probe_js(self, js), ["eject", "acctCancel", True] * 2 + [True])
            self.assertEqual(call.call_count, 2)
            self.assertEqual(self._request(port, "/healthz")[0], 503)

    def test_eject_partition_and_diskseq(self):
        # 构造 USB sysfs 拓扑，不触碰主机设备。
        node = "/sys/devices/usb2/2-1/block/sdz/sdz1"
        rdev = os.makedev(8, 17)
        info = mock.Mock(st_mode=0o060000, st_rdev=rdev, st_dev=rdev)
        entry = {"source": "/dev/sdz1", "subroot": "/"}
        with mock.patch.object(ds, "_usb_mount_point", return_value=entry), \
                mock.patch.object(ds.os, "stat", return_value=info), \
                mock.patch.object(ds.os.path, "realpath",
                                  side_effect=lambda p: node if p.startswith("/sys/") else p), \
                mock.patch.object(ds, "_usb_sys_value", side_effect=["1", "21", "0"]):
            self.assertEqual(ds._usb_target(self.root),
                             ("/dev/sdz1", "/dev/sdz", os.path.dirname(node), "21"))
            self.assertIsNone(ds._usb_target(self.root))
            self.assertIsNone(ds._usb_target("/boot"))
        disk = os.path.join(self._tmp.name, "disk")
        for suffix, dev in [("", "8:16"), ("/p1", "8:17"), ("/p2", "8:18")]:
            os.makedirs(disk + suffix + "/holders")
            with open(disk + suffix + "/dev", "w") as f:
                f.write(dev)
            if suffix:
                open(disk + suffix + "/partition", "w").close()
        with open(disk + "/diskseq", "w") as f:
            f.write("21")
        target = ("part", "disk", disk, "21")
        mounts = [{"dev": "0:5", "path": "/"}, {"dev": "8:17", "path": self.root}]
        with mock.patch.object(ds, "_usb_mounts", return_value=mounts):
            self.assertTrue(ds._usb_disk_idle(target, self.root))
            mounts.append({"dev": "8:18", "path": "/other"})
            self.assertFalse(ds._usb_disk_idle(target, self.root))
            del mounts[1:]
            self.assertTrue(ds._usb_disk_idle(target, None))
            self.assertFalse(ds._usb_disk_idle(("part", "disk", disk, "22"), None))
