"""测试公共底座（原 tests/test_server.py 按域拆分后的共享部分）。

本模块不是 test_*.py，`unittest discover tests/` 不会收集它：这里只放共享 fixture、
两个 TestCase 基类（不含 test 方法）和浏览器/节点探针执行器。测试文件用
`from tests.helpers import ...` 复用。
"""
import base64
import contextlib
import glob
import http.client
import http.cookiejar
import http.server
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

import peekserver as ds


def _wav_bytes(seconds=0.3, rate=8000):
    """最小合法 PCM WAV（8kHz 单声道 8bit）——用于**真解码**验证，不依赖任何外部素材。"""
    import struct
    n = int(rate * seconds)
    data = bytes(128 + int(60 * ((i // 40) % 2)) for i in range(n))
    return (b"RIFF" + struct.pack("<I", 36 + n) + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate, 1, 8)
            + b"data" + struct.pack("<I", n) + data)


def _png_bytes():
    """最小 PNG 头（magic + 填充，仅用于内容类型/路由断言，非真实图片）。"""
    return b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _real_png_bytes():
    """真实可解码的 1×1 PNG（真机判 `naturalWidth` 用）。

    `_png_bytes()` 只有 magic 头 + 填充，浏览器解不出来、`naturalWidth` 恒为 0——
    契约用例拿它比对字节没问题，但"图有没有真的渲染出来"必须用真图。
    """
    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


class PreviewServerTestCase(unittest.TestCase):
    """隔离状态文件到临时目录；每个测试结束关闭 daemon（不残留进程）。

    addCleanup 是 LIFO（实机修复：全量测试积压 875 个 preview-daemon 吃满内存）——正确顺序见下：**shutdown_preview 最先执行**（此时 _state_path
    patch 仍生效，能读到 tmp state 杀 daemon；若先停 patch，shutdown 读生产
    state=None 不杀 → daemon 残留）；然后停 patch；最后删 tmp 目录。
    """

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._state = os.path.join(self._tmp.name, "preview.json")
        self._state_patcher = mock.patch.object(ds, "_state_path",
                                                return_value=self._state)
        self._state_patcher.start()
        # 状态文件隔离：mock 供进程内直调用，环境变量供**子进程**（daemon 继承本进程
        # 环境——若开发机 shell 导出过 PEEK_CONFIG_DIR，子进程会读真实状态文件；实测踩过）。
        # PEEK_HOST 同理（本机会话/SSH 会让 host 解析成全 0.0.0.0，测试固定回环）。
        self._env = mock.patch.dict(os.environ, {
            "PEEK_CONFIG_DIR": self._tmp.name,
            "PEEK_HOST": "127.0.0.1",
        })
        self._env.start()
        self.addCleanup(self._env.stop)
        self.addCleanup(self._tmp.cleanup)           # 最后执行
        self.addCleanup(self._state_patcher.stop)    # 第二执行：停 patch
        self.addCleanup(ds.shutdown_preview)         # 最先执行：patch 仍生效时杀 daemon

    def _write(self, name, data=b"content"):
        p = os.path.join(self._tmp.name, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def _assert_reaped(self, pid, timeout=5.0):
        """：断言 pid 已被**完全回收**（非僵尸）——`os.kill(pid, 0)` 抛
        ProcessLookupError(ESRCH)。僵尸进程 kill(0) 会成功返回： 修复前 TTL
        后 daemon 变僵尸、父进程存活期间一直挂在进程表（用户可见"进程不退出"）。"""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.05)
        self.fail("daemon 进程未被回收（%ss 后仍存活/僵尸）" % timeout)

    def _urlopen(self, url):
        return urllib.request.urlopen(url, timeout=5)

    def _port(self, url):
        return url.split("/")[2].split(":")[1]

    def _url(self, res, path=""):
        """真实 daemon 的服务 URL（含 token 前缀）；`path` 为 token 之后的相对路径。"""
        base = "http://127.0.0.1:%s/%s/" % (self._port(res["url"]), res["token"])
        return base + path

    def _wait_state(self, path, stage, timeout=20.0):
        """等某个状态文件到达 `stage`。

        `stage=="error"` 立即返回并带出原因——否则真要等满 20s 超时，诊断信息也丢了。
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            st = ds._read_state_at(path)
            if st and st.get("stage") == stage:
                return True
            if st and st.get("stage") == "error":
                return False
            time.sleep(0.05)
        return False

    def _run_cli_json(self, *argv):
        """进程内跑 CLI（`ds.main`），返回 (退出码, stdout, stderr)。

        覆盖"CLI 层契约"：`_emit` 缺省把**没有 `success` 字段**的返回当失败——
        真机踩过 `peek close --all` 收干净了却打印 `[ERROR] 关闭失败`，
        而只测 `shutdown_preview()` 的用例看不见这个。
        """
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ds.main(list(argv))
        return code, out.getvalue(), err.getvalue()


@unittest.skipUnless(os.name == "posix", "服务模式依赖 POSIX 文件锁/权限")
class ServiceRunTestCase(unittest.TestCase):
    """M2a：run 服务骨架（根校验 / healthz / 单实例锁 / SIGTERM）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root1 = os.path.join(self._tmp.name, "files")
        self.root2 = os.path.join(self._tmp.name, "media")
        os.makedirs(self.root1)
        os.makedirs(self.root2)
        self.data = os.path.join(self._tmp.name, "data")
        self._env = mock.patch.dict(os.environ, {
            "PEEKSERVER_CONFIG": "",
            "XDG_CONFIG_HOME": os.path.join(self._tmp.name, "config"),
            "XDG_DATA_HOME": os.path.join(self._tmp.name, "share"),
        })
        self._env.start()
        self.addCleanup(self._env.stop)


    @staticmethod
    def _free_port():
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]
        finally:
            sock.close()


    def _terminate(self, proc):
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                stream.close()


    def _start(self, *extra, data=None, allow=True):
        port = self._free_port()
        data_dir = data or self.data
        ds.auth_set_password(data_dir, "admin", "test-password")
        argv = [sys.executable, "peekserver.py", "run"]
        if allow:
            argv += ["--allow", self.root1, "--allow", self.root2]
        argv += ["--host", "127.0.0.1", "--port", str(port),
                 "--data-dir", data_dir]
        argv.extend(extra)
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True)
        self.addCleanup(self._terminate, proc)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                out, err = proc.communicate()
                self.fail("run 提前退出：stdout=%r stderr=%r" % (out, err))
            try:
                with urllib.request.urlopen(
                        "http://127.0.0.1:%d/healthz" % port, timeout=1) as resp:
                    if resp.status == 200:
                        return proc, port
            except (urllib.error.URLError, ConnectionError, OSError):
                time.sleep(0.05)
        self.fail("run 未在 10s 内就绪")


    @staticmethod
    def _opener():
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        opener.jar = jar
        return opener


    @staticmethod
    def _opener_no_redirect():
        """带 cookie 但不跟随 303 的 opener（断言 PRG 的状态码 / Location / 头）。"""
        jar = http.cookiejar.CookieJar()
        return urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(jar), _NoRedirect)


    def _login(self, port, password="test-password", username="admin"):
        base = "http://127.0.0.1:%d" % port
        opener = self._opener()
        with opener.open(base + "/login", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        data = urllib.parse.urlencode({
            "csrf": csrf, "username": username, "password": password, "next": "/",
        }).encode("utf-8")
        req = urllib.request.Request(base + "/login", data=data, method="POST")
        with opener.open(req, timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("window.DS_SERVICE=1", resp.read().decode("utf-8"))
        return opener


    def _csrf(self, opener, base):
        with opener.open(base + "/", timeout=3) as resp:
            page = resp.read().decode("utf-8")
        match = re.search(r"window\.DS_CSRF='([^']*)'", page)
        self.assertIsNotNone(match)
        return match.group(1)


    def _write_plugin(self, name="chat-demo", manifest=None, entry=True, root=None):
        folder = os.path.join(root or os.path.join(self.data, "plugins"), name)
        assets = os.path.join(folder, "assets")
        os.makedirs(assets)
        if entry:
            with open(os.path.join(assets, "index.html"), "w", encoding="utf-8") as fh:
                fh.write("<html><body>demo</body></html>")
        base = {"api": 1, "id": name, "title": "DeepSeek", "version": "0.1.2",
                "type": "static", "group": "plugins", "order": 10, "origin": "path",
                "entry": "index.html", "assets": "assets", "data": "data",
                "capabilities": ["net"], "network": ["https://api.deepseek.com"],
                "license": "MIT"}
        if manifest:
            base.update(manifest)
        with open(os.path.join(folder, "plugin.json"), "w", encoding="utf-8") as fh:
            json.dump(base, fh)
        return folder


    def _plugin_storage(self, opener, base, csrf, pid, payload, headers=None):
        hdrs = {"Content-Type": "application/json", "X-CSRF-Token": csrf}
        hdrs.update(headers or {})
        req = urllib.request.Request(
            base + "/api/plugins/" + pid + "/storage",
            data=json.dumps(payload).encode("utf-8"), method="POST", headers=hdrs)
        try:
            with opener.open(req, timeout=8) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            try:
                return exc.code, json.loads(body)
            except ValueError:
                return exc.code, {"raw": body}


    def _plugin_post(self, opener, base, path, csrf, payload=None, data=None,
                     headers=None):
        """插件 API 的通用 POST（JSON 或原始块），返回 (status, json)。"""
        hdrs = {"X-CSRF-Token": csrf}
        body = b""
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        elif data is not None:
            body = data
            hdrs["Content-Type"] = "application/octet-stream"
        hdrs.update(headers or {})
        req = urllib.request.Request(base + path, data=body, method="POST",
                                     headers=hdrs)
        try:
            with opener.open(req, timeout=20) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, (json.loads(raw) if raw else {})
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            try:
                return exc.code, json.loads(raw)
            except ValueError:
                return exc.code, {"raw": raw}


    @staticmethod
    def _plugin_gc_seed(conn, blob_dir, blob_id, created_at):
        """GC 用例的 blob 行 + 文件（不提交事务，由调用方 commit）。"""
        conn.execute(
            "INSERT INTO blobs(id,size,type,created_at) VALUES(?,?,?,?)",
            (blob_id, 4, "application/octet-stream", created_at))
        with open(os.path.join(blob_dir, blob_id), "wb") as fh:
            fh.write(b"data")


    @staticmethod
    def _zip_form_body(csrf, keys=(), dirs=(), pid=""):
        fields = [("csrf", csrf)]
        fields += [("k", key) for key in keys]
        fields += [("d", did) for did in dirs]
        if pid:
            fields.append(("pid", pid))
        return urllib.parse.urlencode(fields).encode("utf-8")


    def _zip_form(self, opener, base, csrf, keys=(), dirs=(), pid=""):
        req = urllib.request.Request(
            base + "/zip", data=self._zip_form_body(csrf, keys, dirs, pid), method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"})
        return opener.open(req, timeout=15)


    def _zip_plan(self, opener, base, csrf, keys=(), dirs=()):
        req = urllib.request.Request(
            base + "/zip?plan=1",
            data=json.dumps({"files": list(keys), "dirs": list(dirs)}).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json", "X-CSRF-Token": csrf})
        with opener.open(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))


    @staticmethod
    def _mp_body(name, data, boundary=b"----PeekTestBoundary"):
        return (b"--" + boundary + b"\r\n"
                b'Content-Disposition: form-data; name="file"; filename="'
                + name.encode("utf-8") + b'"\r\n'
                b"Content-Type: application/octet-stream\r\n\r\n"
                + data + b"\r\n--" + boundary + b"--\r\n")


    def _page(self, opener, base):
        with opener.open(base + "/", timeout=3) as resp:
            return resp.read().decode("utf-8")


    @staticmethod
    def _root_ids(page):
        m = re.search(r"window\.DS_ROOT_IDS=(\{.*?\});", page)
        return json.loads(m.group(1))


    @staticmethod
    def _dir_ids(page):
        m = re.search(r"window\.DS_DIRS=(\[.*?\]);", page)
        return {rec["path"]: rec["id"] for rec in json.loads(m.group(1))}


    @staticmethod
    def _cookie_header(opener):
        return "; ".join("%s=%s" % (c.name, c.value) for c in opener.jar)


    def _upload(self, opener, base, dir_id, csrf, name, data,
                boundary=b"----PeekTestBoundary", timeout=15, strategy=None,
                path=None):
        body = self._mp_body(name, data, boundary)
        url = base + "/upload?dir=" + urllib.parse.quote(dir_id or "")
        if path:
            url += "&path=" + urllib.parse.quote(path, safe="/")
        if strategy:
            url += "&on_conflict=" + urllib.parse.quote(strategy)
        req = urllib.request.Request(url, data=body, method="POST")
        req.add_header("Content-Type",
                       "multipart/form-data; boundary=" + boundary.decode("ascii"))
        if csrf:
            req.add_header("X-CSRF-Token", csrf)
        try:
            with opener.open(req, timeout=timeout) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8") or "{}"
            try:
                return exc.code, json.loads(raw)
            except ValueError:
                return exc.code, {}


    def _api(self, opener, base, path, payload, csrf, headers=None):
        req = urllib.request.Request(base + path,
                                     data=json.dumps(payload).encode("utf-8"),
                                     method="POST")
        req.add_header("Content-Type", "application/json")
        if csrf:
            req.add_header("X-CSRF-Token", csrf)
        for key, value in (headers or {}).items():
            req.add_header(key, value)
        try:
            with opener.open(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8") or "{}"
            try:
                return exc.code, json.loads(raw)
            except ValueError:
                return exc.code, {}


    def _refresh(self, opener, base, csrf):
        return self._api(opener, base, "/refresh", {}, csrf)


    def _job(self, opener, base, job_id):
        with opener.open(base + "/fs/job/" + job_id, timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8"))


    def _wait_job(self, opener, base, job_id, timeout=20):
        end = time.monotonic() + timeout
        last = None
        while time.monotonic() < end:
            body = self._job(opener, base, job_id)
            last = body.get("job") or {}
            if last.get("state") in ("done", "error", "canceled"):
                return last
            time.sleep(0.05)
        self.fail("job 未在 %ss 内结束：%r" % (timeout, last))


    def _file_keys(self, page):
        raw = re.search(r"window\.DS_FILES=(.*?);\nwindow\.DS_ROOTS=", page, re.S).group(1)
        return {item["n"]: item["k"] for item in json.loads(raw)}


    def _files(self, page):
        raw = re.search(r"window\.DS_FILES=(.*?);\nwindow\.DS_ROOTS=", page, re.S).group(1)
        return {item["n"]: item for item in json.loads(raw)}


    def _edit_payload(self, entry, content, mt=None):
        return {"key": entry["k"], "content": content,
                "mt": entry["mt"] if mt is None else mt}


    @staticmethod
    def _json_call(opener, base, path, payload=None, csrf=None, method="POST"):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if csrf:
            headers["X-CSRF-Token"] = csrf
        req = urllib.request.Request(base + path, data=data, method=method,
                                     headers=headers)
        try:
            with opener.open(req, timeout=8) as resp:
                body = resp.read().decode("utf-8")
                return resp.status, (json.loads(body) if body else {})
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8")
            try:
                parsed = json.loads(body)
            except ValueError:
                parsed = {}
            return exc.code, parsed


    def _share_keys(self, opener, base):
        page = self._page(opener, base)
        match = re.search(r"window\.DS_FILES=(\[.*?\]);", page, re.S)
        self.assertIsNotNone(match)
        return {item["n"]: item["k"] for item in json.loads(match.group(1))}


    def _create_share(self, opener, base, csrf, keys, ttl=3600, code=None,
                      allow_revoke=None, allow_edit=False, edit_limit=None,
                      title=None):
        # 链接即凭据；创建请求不再有 code/allow_revoke。
        payload_body = {"files": keys, "ttl": ttl}
        if title is not None:
            payload_body["title"] = title
        if edit_limit is None:
            payload_body["allow_edit"] = 1 if allow_edit else 0
        else:
            payload_body["edit_limit"] = edit_limit
        status, payload = self._json_call(opener, base, "/share", payload_body, csrf)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("success"))
        self.assertTrue(payload.get("path", "").startswith("/s/"))
        self.assertEqual(len(payload["path"].rsplit("/", 1)[-1]), 43)
        self.assertNotIn("code", payload)
        self.assertNotIn("allow_revoke", payload)
        expected_limit = (1 if allow_edit else 0) if edit_limit is None else edit_limit
        self.assertEqual(bool(payload.get("allow_edit")), expected_limit > 0)
        self.assertEqual(int(payload.get("edit_limit", expected_limit)), expected_limit)
        return payload


    def _create_receive(self, opener, base, csrf, dir_id, size=8, ttl=3600,
                        code=None, title=None, allow_revoke=None, speed=0):
        body = {"mode": "receive", "dir": dir_id, "ttl": ttl,
                "size": size, "speed": speed}
        if title is not None:
            body["title"] = title
        status, payload = self._json_call(opener, base, "/share", body, csrf)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload.get("success"))
        self.assertEqual(payload.get("mode"), "receive")
        self.assertEqual(int(payload.get("recv_cap")), int(size) * 1024 ** 3)
        self.assertEqual(int(payload.get("recv_speed") or 0), int(speed))
        self.assertTrue(payload.get("path", "").startswith("/s/"))
        self.assertTrue(payload.get("target"))
        return payload


    def _share_upload(self, opener, base, share, csrf, name, data,
                      boundary=b"----PeekRecvBoundary", timeout=15):
        body = self._mp_body(name, data, boundary)
        req = urllib.request.Request(base + share["path"] + "/u",
                                     data=body, method="POST")
        req.add_header("Content-Type",
                       "multipart/form-data; boundary=" + boundary.decode("ascii"))
        if csrf:
            req.add_header("X-CSRF-Token", csrf)
        try:
            with opener.open(req, timeout=timeout) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8")
            try:
                return exc.code, json.loads(body)
            except ValueError:
                return exc.code, {}


    def _share_unlock_view(self, opener, base, share, code=None):
        """链接即凭据，直接打开分享页并取页面动作 CSRF。"""
        with opener.open(base + share["path"], timeout=5) as resp:
            page = resp.read().decode("utf-8")
        action = re.search(r"window\.DS_CSRF='([^']*)'", page)
        self.assertIsNotNone(action)
        return page, action.group(1)


    def _share_files(self, page):
        match = re.search(r"window\.DS_FILES=(\[.*?\]);", page, re.S)
        self.assertIsNotNone(match)
        return {int(item["k"]): item for item in json.loads(match.group(1))}


    @staticmethod
    def _js_array(page, name):
        match = re.search(r"window\.%s=(\[.*?\]);" % name, page, re.S)
        return json.loads(match.group(1)) if match else []


    def _hosting_publish(self, opener, base, csrf, files=(), dirs=(), traffic=None):
        payload = {"files": list(files), "dirs": list(dirs)}
        if traffic is not None:
            payload["traffic"] = int(traffic)
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            base + "/hosting/publish", data=body, method="POST",
            headers={"Content-Type": "application/json", "X-CSRF-Token": csrf,
                     "Origin": base})
        with opener.open(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))


    @staticmethod
    def _anon_get(url, headers=None):
        req = urllib.request.Request(url, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers, exc.read()


def _chrome_exe():
    """headless chrome 可执行文件；缺依赖时相关用例 skip 而非 fail。"""
    hits = sorted(glob.glob(
        "/tmp/browsers/chrome-headless-shell/*/chrome-headless-shell-linux-*/chrome-headless-shell"))
    return hits[-1] if hits else None


def _run_probe_js(case, js, timeout=150):
    """跑一段 puppeteer 探针；缺依赖时 skip 而非 fail。"""
    node, exe = shutil.which("node"), _chrome_exe()
    core = "/tmp/node_modules/puppeteer-core"
    if not (node and exe and os.path.isdir(core)):
        case.skipTest("缺 node / puppeteer-core / chrome-headless-shell（装在 /tmp）")
    js = js.replace("CORE", json.dumps(core)).replace("EXE", json.dumps(exe))
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
        path = f.name
    env = dict(os.environ)
    if os.path.exists("/tmp/peek-fonts/fonts.conf"):
        env["FONTCONFIG_FILE"] = "/tmp/peek-fonts/fonts.conf"
    try:
        proc = subprocess.run([node, path], capture_output=True, text=True,
                              timeout=timeout, env=env)
    finally:
        os.unlink(path)
    case.assertEqual(proc.returncode, 0, "浏览器探针失败: %s" % (proc.stderr or "")[-400:])
    return json.loads(proc.stdout.strip().splitlines()[-1])


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None
