"""peek 服务测试（自 ds 的 tests/test_preview.py 迁移）。

原文件同时覆盖 ds 侧薄壳（TestPreviewRegistryHooks 测 ds._tool_* 与 lookup）；
那部分留在 ds（现为"外部工具未安装时明确报错"），本文件只测服务自身。
`import peekserver as ds` 是为降低迁移风险——测试体里 100+ 处 `ds.` 原样可用。
"""

import base64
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


class PreviewTestBase(unittest.TestCase):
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


class TestPreviewServer(PreviewTestBase):
    """真实 daemon 子进程：serve → 链接可访问 → 分页/目录/契约 → 关闭回收。"""

    def test_serve_gallery_and_close(self):
        p1 = self._write("a.png", _png_bytes())
        p2 = self._write("b.png", _png_bytes())
        res = ds.serve_preview_files([p1, p2], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        self.assertEqual(res["served"], 2)
        self.assertEqual(res["pages"], 1)
        self.assertTrue(ds.preview_active())
        index = self._urlopen(res["url"]).read().decode("utf-8")
        self.assertIn("a.png", index)
        self.assertIn("b.png", index)
        # 文件可访问（token 路径下）
        port = self._port(res["url"])
        file_url = "http://127.0.0.1:%s/%s/f/1-a.png" % (port, res["token"])
        self.assertEqual(self._urlopen(file_url).read(), _png_bytes())
        # 错误 token → 404（不泄露存在性）
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self._urlopen("http://127.0.0.1:%s/badtoken/" % port)
        self.assertEqual(cm.exception.code, 404)
        # 关闭
        closed = ds.close_preview_tool()
        self.assertTrue(closed["closed"])
        self.assertFalse(ds.preview_active())



    def _serve_upload(self, res, filename, data, rel=None):
        boundary = "----peek-test-boundary"
        body = (("--%s\r\nContent-Disposition: form-data; name=\"file\"; "
                 "filename=\"%s\"\r\nContent-Type: application/octet-stream\r\n\r\n"
                 % (boundary, filename)).encode("utf-8") + data +
                ("\r\n--%s--\r\n" % boundary).encode("ascii"))
        url = self._url(res, "upload")
        if rel is not None:
            url += "?path=" + urllib.parse.quote(rel)
        req = urllib.request.Request(
            url, data=body, method="POST",
            headers={"Content-Type": "multipart/form-data; boundary=" + boundary})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_serve_upload_flat_and_directory(self):
        """serve --upload 平铺唯一命名 + ?path= 目录上传；页面上传入口。"""
        box = os.path.join(self._tmp.name, "box")
        os.makedirs(os.path.join(box, "sub"))
        res = ds.serve_preview_files([box], ttl_minutes=0, upload=True)
        self.assertTrue(res["success"], res)
        self.assertTrue(res["upload"])
        try:
            page = self._urlopen(self._url(res)).read().decode("utf-8")
            self.assertIn("DS_UPLOAD=1", page)
            self.assertIn('id="serveUpBtn"', page)
            self.assertIn('id="serveUpFiles"', page)
            self.assertNotIn('id="serveUpDirBtn"', page)
            status, payload = self._serve_upload(res, "a.txt", b"alpha")
            self.assertEqual(status, 200, payload)
            self.assertTrue(payload["name"].startswith("a-"))
            self.assertTrue(os.path.isfile(os.path.join(box, payload["name"])))
            status, payload = self._serve_upload(res, "b.txt", b"beta", "sub/b.txt")
            self.assertEqual(status, 200, payload)
            self.assertEqual(payload["path"], "sub/b.txt")
            with open(os.path.join(box, "sub", "b.txt"), "rb") as fh:
                self.assertEqual(fh.read(), b"beta")
            status, payload = self._serve_upload(res, "b.txt", b"beta2", "sub/b.txt")
            self.assertEqual(status, 409, payload)
            status, payload = self._serve_upload(res, ".env", b"x", ".env")
            self.assertEqual(status, 400, payload)
            page = self._urlopen(self._url(res)).read().decode("utf-8")
            self.assertIn("sub/b.txt", page)
            m = re.search(r"window\.DS_DIRS=(\[.*?\]);", page, re.S)
            self.assertIsNotNone(m)
            dirs = json.loads(m.group(1))
            self.assertTrue(any(str(d.get("path", "")).endswith("/sub") for d in dirs),
                            dirs)
        finally:
            ds.close_preview_tool()

    def test_serve_upload_flat_leaves_no_owner_marker(self):
        """serve 平铺上传成功后不得残留 `.peek-upload-*.owner` 旁车标记。

        缺陷态（旧代码）：`_upload_receive` 先写 `.owner` 标记，平铺改名后只把临时
        体 link 成最终名，标记没摘；serve 模式没有启动清理，标记会永远留在收发箱目录。
        """
        box = os.path.join(self._tmp.name, "box-owner")
        os.makedirs(box)
        res = ds.serve_preview_files([box], ttl_minutes=0, upload=True)
        self.assertTrue(res["success"], res)
        try:
            status, payload = self._serve_upload(res, "a.txt", b"alpha")
            self.assertEqual(status, 200, payload)
            self.assertTrue(os.path.isfile(os.path.join(box, payload["name"])))
            leftovers = [name for name in os.listdir(box)
                         if name.endswith(".owner") or name.startswith(".peek-")]
            self.assertEqual(leftovers, [], "残留内部临时文件/标记：%r" % leftovers)
        finally:
            ds.close_preview_tool()

    def test_serve_upload_query_is_decoded_once(self):
        """?path= 只解码一次；`+`/`&`/字面 %XX 不改写落点。"""
        box = os.path.join(self._tmp.name, "box-query")
        os.makedirs(box)
        res = ds.serve_preview_files([box], ttl_minutes=0, upload=True)
        self.assertTrue(res["success"], res)
        try:
            for rel in ("a+b.txt", "R&D/x.txt", "x%2Fy.txt"):
                status, payload = self._serve_upload(res, "f.txt", b"v", rel)
                self.assertEqual(status, 200, (rel, payload))
                self.assertEqual(payload.get("path"), rel, (rel, payload))
                self.assertTrue(os.path.isfile(os.path.join(box, *rel.split("/"))), rel)
        finally:
            ds.close_preview_tool()

    def test_serve_watch_sig_changes(self):
        """serve 箱 /watch 签名随增删目录变化。"""
        box = os.path.join(self._tmp.name, "box4")
        gone = os.path.join(box, "gone")
        os.makedirs(gone)
        res = ds.serve_preview_files([box], ttl_minutes=0, upload=True)
        self.assertTrue(res["success"], res)
        try:
            def sig():
                with self._urlopen(self._url(res, "watch")) as resp:
                    return json.loads(resp.read().decode("utf-8"))["sig"]
            s1 = sig()
            os.rmdir(gone)
            s2 = sig()
            self.assertNotEqual(s1, s2)
            os.makedirs(os.path.join(box, "fresh"))
            s3 = sig()
            self.assertNotEqual(s2, s3)
        finally:
            ds.close_preview_tool()

    def test_serve_refresh_removes_deleted_dirs(self):
        """终端删目录后 F5 与 /refresh 都不再显示幽灵目录。"""
        box = os.path.join(self._tmp.name, "box3")
        gone = os.path.join(box, "gone")
        os.makedirs(gone)
        res = ds.serve_preview_files([box], ttl_minutes=0, upload=True)
        self.assertTrue(res["success"], res)
        try:
            page = self._urlopen(self._url(res)).read().decode("utf-8")
            self.assertIn("gone", page)
            os.rmdir(gone)
            page = self._urlopen(self._url(res)).read().decode("utf-8")
            m = re.search(r"window\.DS_DIRS=(\[.*?\]);", page, re.S)
            self.assertIsNotNone(m)
            names = [d.get("name") for d in json.loads(m.group(1))]
            self.assertNotIn("gone", names)
            req = urllib.request.Request(self._url(res, "refresh"), data=b"{}",
                                         method="POST")
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(data["success"], data)
            self.assertNotIn("gone", [d.get("name") for d in data.get("dirs", [])])
        finally:
            ds.close_preview_tool()

    def test_serve_upload_overwrite_and_validation(self):
        """--overwrite 覆盖；--upload 仅单目录；file/多路径拒绝。"""
        box = os.path.join(self._tmp.name, "box2")
        os.makedirs(box)
        one = os.path.join(box, "a.txt")
        with open(one, "wb") as fh:
            fh.write(b"v1")
        for args, kw in (([one], {"upload": True}),
                         ([box, self._tmp.name], {"upload": True}),
                         ([box], {"upload": False, "overwrite": True})):
            bad = ds.serve_preview_files(args, **kw)
            self.assertFalse(bad["success"], bad)
            self.assertIn("upload", bad.get("error", "").lower())
        res = ds.serve_preview_files([box], ttl_minutes=0, upload=True,
                                     overwrite=True)
        self.assertTrue(res["success"], res)
        try:
            status, payload = self._serve_upload(res, "a.txt", b"v2", "a.txt")
            self.assertEqual(status, 200, payload)
            with open(one, "rb") as fh:
                self.assertEqual(fh.read(), b"v2")
            status, payload = self._serve_upload(res, "a.txt", b"v3", "a.txt")
            self.assertEqual(status, 200, payload)
            with open(one, "rb") as fh:
                self.assertEqual(fh.read(), b"v3")
        finally:
            ds.close_preview_tool()

    def test_directory_input(self):
        d = os.path.join(self._tmp.name, "album")
        os.makedirs(d)
        self._write(os.path.join("album", "one.png"), _png_bytes())
        self._write(os.path.join("album", "two.png"), _png_bytes())
        self._write(os.path.join("album", "page.html"), b"<html></html>")
        self._write(os.path.join("album", "script.py"), b"print(1)")
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        #：served = 展开全部（不再按类型过滤）；.py 在列表/__FILES__ 可见但网格不渲染
        self.assertEqual(res["served"], 4)
        self.assertEqual(res["requested"], 4)
        index = self._urlopen(res["url"]).read().decode("utf-8")
        self.assertIn("one.png", index)
        self.assertIn('"script.py"', index)              # 列表/__FILES__ 全量（可下载/标记）
        self.assertNotIn('data-key="4-script.py"', index)  # 网格画廊不渲染不可预览类型

    def test_directory_recursive(self):
        d = os.path.join(self._tmp.name, "album")
        os.makedirs(os.path.join(d, "sub"))
        self._write(os.path.join("album", "a.png"), _png_bytes())
        self._write(os.path.join("album", "sub", "b.png"), _png_bytes())
        r1 = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertEqual(r1["served"], 1)       # 默认非递归
        r2 = ds.serve_preview_files([d], ttl_minutes=0, recursive=True)
        self.assertTrue(r2["success"], r2)
        self.assertEqual(r2["served"], 2)

    def test_recursive_skips_broken_symlink_and_special(self):
        """#preview：递归展开只收真实常规文件——os.walk 把损坏软链/FIFO 等
        非常规项也算进 files，daemon 端逐个 isfile 校验会抛「文件不存在」并
        取消整棵树预览；rootfs 内链接常指向 rootfs 绝对路径，宿主视角即 broken。"""
        d = os.path.join(self._tmp.name, "tree")
        os.makedirs(os.path.join(d, "bin"))
        self._write(os.path.join("tree", "readme.md"), b"hi")
        self._write(os.path.join("tree", "bin", "tool"), b"hello")
        os.symlink("/nonexistent-xyz/target", os.path.join(d, "bin", "arch"))
        os.mkfifo(os.path.join(d, "bin", "pipe"))
        res = ds.serve_preview_files([d], ttl_minutes=0, recursive=True)
        self.assertTrue(res["success"], res)      # 不再被坏链/FIFO 整体取消
        self.assertEqual(res["served"], 2)        # 只收 readme.md + bin/tool
        expanded = ds._expand_paths([d], True)
        self.assertNotIn(os.path.join(d, "bin", "arch"), expanded)
        self.assertNotIn(os.path.join(d, "bin", "pipe"), expanded)

    def test_dedup_paths(self):
        p = self._write("a.png", _png_bytes())
        res = ds.serve_preview_files([p, p], ttl_minutes=0)
        self.assertEqual(res["served"], 1)

    def test_symlink_alias_dedup_keeps_first_name(self):
        """：软链别名（软链目录 / 软链文件）不再产生重复条目。

        实测过的有害场景：`serve real/ linkdir/ alink.txt`（三种入口指向同一文件）
        旧实现按 abspath 存 → `served: 5`，页面上同一文件出现三条；现在按 realpath
        去重，且**展示名保留首个出现的 basename**（页面看起来仍是用户给的名字）。
        """
        d = os.path.join(self._tmp.name, "real")
        os.makedirs(d)
        a = self._write(os.path.join("real", "a.txt"), b"a")
        b = self._write(os.path.join("real", "b.txt"), b"b")
        linkdir = os.path.join(self._tmp.name, "linkdir")
        alink = os.path.join(self._tmp.name, "alink.txt")
        os.symlink(d, linkdir)
        os.symlink(a, alink)
        res = ds.serve_preview_files([d, linkdir, alink], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        # 展开面 5 条（real 2 + linkdir 2 + alink 1），去重后只 2 个**真实文件**
        self.assertEqual(res["requested"], 5)
        self.assertEqual(res["served"], 2)
        listed = ds._read_state()["files"]
        self.assertEqual(sorted(listed), sorted([a, b]))     # 存 realpath，无别名重复
        # 展示名取"首见"那个：real 目录先传，故 a.txt 就显示 a.txt（不是 alink.txt）
        page = self._urlopen(self._url(res)).read().decode("utf-8")
        self.assertIn('"n": "a.txt"', page)
        self.assertNotIn('"n": "alink.txt"', page)

    def test_dedup_lazy_expansion_drops_symlink_alias(self):
        """：懒展开（`/ls/`）同样按 realpath 去重——顶层已含软链目标的文件，
        子目录里的软链不该再出一条重复卡片。"""
        d = os.path.join(self._tmp.name, "out")
        sub = os.path.join(d, "sub")
        os.makedirs(sub)
        a = self._write(os.path.join("out", "a.txt"), b"a")
        os.symlink(a, os.path.join(sub, "a-link.txt"))
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        page = self._urlopen(self._url(res)).read().decode("utf-8")
        m = re.search(r'"id": "(d\d+)"', page)
        self.assertIsNotNone(m, "注入的目录条目里应含已发布的 sub")
        ls = json.loads(self._urlopen(self._url(res, "ls/" + m.group(1))).read().decode())
        # 顶层已经登记了 a.txt；sub 里的软链解析到同一 realpath → 不新增（added=0），
        # 返回的是**同一个键**的那一条（而不是第二条重复卡片）
        self.assertEqual(ls["added"], 0)
        self.assertEqual([f["k"] for f in ls["files"]], ["1-a.txt"])
        self.assertEqual(ls["files"][0]["p"], a)
        self.assertEqual(ds._read_state()["files"], [a])

    def test_raw_namespace_keeps_same_basename_distinct(self):
        """（回归）：不同目录的同名 HTML **不得**互相遮蔽。

        扁平 basename 命名空间下，`a/index.html` 与 `b/index.html` 的 `u`
        **完全相同**——点 B 的预览显示的是 **A 的内容**（静默错文件，不是 404）。
        层级化后二者 URL 不同、内容各自正确；相对引用按各自目录解析（不再取根目录同名）。
        """
        d = os.path.join(self._tmp.name, "site")
        for sub, tag in (("a", "PAGE-A"), ("b", "PAGE-B")):
            os.makedirs(os.path.join(d, sub))
            self._write(os.path.join("site", sub, "pic.png"), (b"PIC-" + sub.encode()))
            self._write(os.path.join("site", sub, "index.html"),
                        b'<html><body><h1>' + tag.encode() + b'</h1><img src="pic.png"></body></html>')
        res = ds.serve_preview_files([d], ttl_minutes=0, recursive=True)
        self.assertTrue(res["success"], res)
        page = self._urlopen(self._url(res)).read().decode("utf-8")
        rows = json.loads(re.search(r"window\.DS_FILES=(\[[^\n]*\]);", page).group(1))
        htmls = [x for x in rows if x["t"] == "html"]
        self.assertEqual(len(htmls), 2)
        self.assertEqual(len({x["u"] for x in htmls}), 2, "同名 HTML 的 u 必须互不相同")
        for x in htmls:
            self.assertIn("/raw/r1/%s/index.html" % x["p"].split(os.sep)[-2], x["u"])
            body = self._urlopen(self._url(res, x["u"].split("/", 2)[-1])).read()
            want = b"PAGE-" + x["p"].split(os.sep)[-2].upper().encode()
            self.assertIn(want, body, "该条目的 URL 必须给出**它自己**的内容")
        # 相对引用：页面各自的 pic.png 按各自目录解析
        self.assertEqual(self._urlopen(self._url(res, "raw/r1/a/pic.png")).read(), b"PIC-a")
        self.assertEqual(self._urlopen(self._url(res, "raw/r1/b/pic.png")).read(), b"PIC-b")
        # 二义性收口：裸 basename 多命中 → 404（宁可 404，也不给错文件）
        for amb in ("raw/pic.png", "raw/index.html"):
            with self.assertRaises(urllib.error.HTTPError) as cm:
                self._urlopen(self._url(res, amb))
            self.assertEqual(cm.exception.code, 404, amb)
        # 无遍历面
        with self.assertRaises(urllib.error.HTTPError) as cmt:
            self._urlopen(self._url(res, "raw/../outside.txt"))
        self.assertEqual(cmt.exception.code, 404)

    def test_raw_namespace_multiple_roots_do_not_shadow(self):
        """：**多个服务根**下同名文件各有一条键（根别名 r1/r2），互不遮蔽。"""
        for root, tag in (("r1", "ROOT-1"), ("r2", "ROOT-2")):
            os.makedirs(os.path.join(self._tmp.name, root))
            self._write(os.path.join(root, "pic.png"), tag.encode())
            self._write(os.path.join(root, "index.html"),
                        b'<html><body><h1>' + tag.encode() + b'</h1></body></html>')
        res = ds.serve_preview_files([os.path.join(self._tmp.name, "r1"),
                                      os.path.join(self._tmp.name, "r2")], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        self.assertIn(b"ROOT-1", self._urlopen(self._url(res, "raw/r1/index.html")).read())
        self.assertIn(b"ROOT-2", self._urlopen(self._url(res, "raw/r2/index.html")).read())
        self.assertEqual(self._urlopen(self._url(res, "raw/r1/pic.png")).read(), b"ROOT-1")
        self.assertEqual(self._urlopen(self._url(res, "raw/r2/pic.png")).read(), b"ROOT-2")
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self._urlopen(self._url(res, "raw/pic.png"))
        self.assertEqual(cm.exception.code, 404)

    def test_single_html_registers_sibling_assets(self):
        """：单文件 HTML 的**相对引用闭环**——`/` 仍服务该文档本身（不是画廊），
        其兄弟资产按 `raw/<根别名>/<名字>` 可访问（旧行为：一律 404）。"""
        d = os.path.join(self._tmp.name, "solo")
        os.makedirs(d)
        png = _png_bytes()
        self._write(os.path.join("solo", "sib.png"), png)
        page = b"<html><body><img src='sib.png'></body></html>"
        f = self._write(os.path.join("solo", "page.html"), page)
        res = ds.serve_preview_files([f], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        served = self._urlopen(self._url(res)).read()
        # 主 URL 就是那个文档
        self.assertTrue(served.startswith(page[:page.index(b"</body>") + 7]), served[:120])
        self.assertEqual(self._urlopen(self._url(res, "raw/r1/sib.png")).read(), png)
        # 单文件模式的 basename 兜底仍可用（只有一条同名）
        self.assertEqual(self._urlopen(self._url(res, "raw/sib.png")).read(), png)

    def test_raw_map_build_unique_keys_for_rootless_names(self):
        """无根归属的同名文件在 raw_map 里按顺序唯一化（旧行为覆盖）。

        缺陷态：`_raw_map_build` 的前身直接 `{_raw_key_of(...): key}`，两个显式文件
        参数的裸 basename 相同 → 后建项覆盖前项，两条 entry 的 raw URL 相同。
        """
        files = ["/a/x.html", "/b/x.html", "/c/y.html"]
        names = {path: os.path.basename(path) for path in files}
        raw_map, file_keys = ds._raw_map_build([], files, names)
        self.assertEqual(raw_map["x.html"], "1-x.html")
        self.assertEqual(raw_map["x.html~2"], "2-x.html")
        self.assertEqual(raw_map["y.html"], "3-y.html")
        self.assertEqual(len(set(raw_map.values())), 3)
        self.assertEqual(file_keys["2-x.html"], "x.html~2")
        self.assertEqual(ds._raw_lookup(raw_map, "x.html"), "1-x.html")
        self.assertEqual(ds._raw_lookup(raw_map, "x.html~2"), "2-x.html")
        # 真实文件名本身就叫 `x.html~2` 时也要循环让位，不覆盖已有键
        files2 = ["/a/x.html", "/b/x.html", "/c/x.html~2"]
        names2 = {path: os.path.basename(path) for path in files2}
        raw2, keys2 = ds._raw_map_build([], files2, names2)
        self.assertEqual(sorted(raw2), ["x.html", "x.html~2", "x.html~2~2"])
        self.assertEqual(keys2["3-x.html~2"], "x.html~2~2")
        # 有归属根时仍是层级键
        layered, _keys = ds._raw_map_build(
            ["/r1"], ["/r1/a/x.html", "/r1/b/x.html"],
            {"/r1/a/x.html": "x.html", "/r1/b/x.html": "x.html"})
        self.assertEqual(sorted(layered), ["r1/a/x.html", "r1/b/x.html"])

    def test_serve_rootless_same_basename_urls_distinct(self):
        """`serve a/page.html b/page.html` 两条 entry 的 URL/内容互不遮蔽。

        缺陷态：两个显式文件都没有归属根 → raw 键都是裸 `page.html`，后建覆盖前者，
        两条 entry 的 `u` 完全相同，点第一条预览打开的是**第二个文件**。
        """
        pages = []
        for name, tag in (("a", "PAGE-A"), ("b", "PAGE-B")):
            directory = os.path.join(self._tmp.name, name)
            os.makedirs(directory)
            path = os.path.join(directory, "page.html")
            with open(path, "wb") as fh:
                fh.write(b"<html><body>" + tag.encode() + b"</body></html>")
            pages.append(path)
        res = ds.serve_preview_files(pages, ttl_minutes=0)
        self.assertTrue(res["success"], res)
        page = self._urlopen(self._url(res)).read().decode("utf-8")
        rows = json.loads(
            re.search(r"window\.DS_FILES=(\[[^\n]*\]);", page).group(1))
        self.assertEqual(len(rows), 2)
        self.assertEqual(len({row["u"] for row in rows}), 2,
                         "同名文件的 u 必须互不相同")
        self.assertTrue(any("~2" in row["u"] for row in rows), rows)
        bodies = {}
        for row in rows:
            body = self._urlopen(self._url(res, row["u"].split("/", 2)[-1])).read()
            bodies[row["u"]] = body
        self.assertEqual(
            sorted("A" if b"PAGE-A" in body else "B"
                   for body in bodies.values()), ["A", "B"],
            "每个 URL 必须给出它自己文件的内容")

    def test_single_media_gets_bare_player_page(self):
        """：单文件视频/音频走**裸播放页**——URL 本身就是播放器。

        - 原生控件 + `preload="metadata"` + **无 autoplay**（继承 取舍）；
        - `/f/<键>` 仍走文件路由（Range 206）——旧实现被单文件分支吞掉，拿到 200 全文；
        - `/dl/<键>` 带 Content-Disposition；未登记的资产 404（不回落成播放页）。
        """
        p = self._write("clip.wav", _wav_bytes(0.3))
        res = ds.serve_preview_files([p], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        body = self._urlopen(self._url(res)).read()
        self.assertIn(b"<audio", body)
        self.assertIn(b"controls", body)
        self.assertIn(b'preload="metadata"', body)
        self.assertNotIn(b"autoplay", body)
        self.assertIn(b'id="peekTtl"', body)          # 复用单文件胶囊
        self.assertIn(b'id="peekDl"', body)
        # 文件路由仍可用：Range → 206 + 正确的 Content-Range
        req = urllib.request.Request(self._url(res, "f/1-clip.wav"),
                                     headers={"Range": "bytes=0-99"})
        with urllib.request.urlopen(req, timeout=5) as r:
            self.assertEqual(r.status, 206)
            self.assertTrue((r.headers.get("Content-Range") or "").startswith("bytes 0-99/"))
            self.assertEqual(len(r.read()), 100)
        # 下载路由带 Content-Disposition
        with urllib.request.urlopen(self._url(res, "dl/1-clip.wav"), timeout=5) as r:
            self.assertIn("attachment", r.headers.get("Content-Disposition") or "")
        # 未登记的资产请求：如实 404，不回落成播放页
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self._urlopen(self._url(res, "f/9-nope.wav"))
        self.assertEqual(cm.exception.code, 404)

    def test_refresh_registers_new_files_and_drops_deleted(self):
        """：页面「刷新」必须能**重新扫描磁盘**（用户实机缺陷）。

        旧实现只 `location.reload()`，而索引来自启动快照——`_serve_index` 只能对快照
        做减法（滤掉已删），**新增文件永远看不见**，`f/<新键>` 也 404。
        现在 `POST /<token>/refresh` 按启动时的范围重扫、登记新文件并回报完整索引。
        """
        d = os.path.join(self._tmp.name, "dir")
        os.makedirs(os.path.join(d, "sub"))
        self._write(os.path.join("dir", "one.txt"), b"1")
        self._write(os.path.join("dir", "sub", "deep.txt"), b"d")
        res = ds.serve_preview_files([d], ttl_minutes=0, recursive=True)
        self.assertTrue(res["success"], res)

        def index():
            page = self._urlopen(self._url(res)).read().decode("utf-8")
            return json.loads(re.search(r"window\.DS_FILES=(\[[^\n]*\]);", page).group(1))

        def refresh():
            req = urllib.request.Request(self._url(res, "refresh"), data=b"{}", method="POST")
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.loads(r.read().decode("utf-8"))

        self.assertEqual(sorted(x["n"] for x in index()), ["deep.txt", "one.txt"])
        # 新增（根层 + 子目录）→ 刷新后必须出现，且索引给出的 URL 直接可取
        self._write(os.path.join("dir", "two-new.txt"), b"2")
        self._write(os.path.join("dir", "sub", "deep-new.txt"), b"dd")
        j = refresh()
        self.assertTrue(j["success"], j)
        self.assertEqual(j["added"], 2)
        after = {x["n"]: x for x in index()}
        self.assertEqual(sorted(after), ["deep-new.txt", "deep.txt", "one.txt", "two-new.txt"])
        self.assertEqual(self._urlopen(self._url(res, after["two-new.txt"]["u"].split("/", 2)[-1])).read(), b"2")
        self.assertEqual(self._urlopen(self._url(res, after["deep-new.txt"]["u"].split("/", 2)[-1])).read(), b"dd")
        # 再次刷新没有新东西 → added=0（幂等）
        self.assertEqual(refresh()["added"], 0)
        # 刷新不改变扫描范围：启动时（recursive）展开出来的子目录文件不被挤掉
        self.assertIn("deep.txt", [x["n"] for x in index()])
        # 删除 → 刷新后从索引消失（旧实现已支持，一并钉住不回归）
        os.remove(os.path.join(d, "one.txt"))
        refresh()
        self.assertEqual(sorted(x["n"] for x in index()),
                         ["deep-new.txt", "deep.txt", "two-new.txt"])

    def test_invalid_path_returns_error(self):
        res = ds.serve_preview_files(["/nonexistent/x.png"])
        self.assertFalse(res["success"])
        self.assertIn("路径不存在", res["error"])
        self.assertFalse(ds.preview_active())

    def test_empty_list_returns_error(self):
        res = ds.serve_preview_files([])
        self.assertFalse(res["success"])
        # 输入类错误：点明病因（无常规文件），而非服务故障；不框为「预览启动失败」
        self.assertEqual(res.get("error_kind"), "input")
        self.assertIn("没有可服务的文件", res["error"])
        self.assertNotIn("预览启动失败", res["error"])

    def test_empty_dir_returns_precise_error(self):
        # 目录存在但无常规文件（空目录）→ 精确点明病因，且判定为输入类错误
        d = os.path.join(self._tmp.name, "emptydir")
        os.makedirs(d)
        res = ds.serve_preview_files([d], ttl_minutes=0, recursive=True)
        self.assertFalse(res["success"])
        self.assertEqual(res.get("error_kind"), "input")
        self.assertIn("没有可服务的文件", res["error"])

    def test_dir_with_only_subdirs_starts_and_navigates(self):
        """服务根下只有子目录、没有直属文件时也必须能起服务——目录是一等条目
，页面据此列出文件夹并按需展开。旧实现被"无文件即报错"的过时守卫拒在
        启动前（`路径中没有可服务的文件`），而那句话是错的：目录里**有**文件，只是都在子目录里。"""
        root = os.path.join(self._tmp.name, "gba")
        os.makedirs(os.path.join(root, "roms"))
        self._write(os.path.join("gba", "roms", "g.txt"), b"x")
        res = ds.serve_preview_files([root], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        self.assertEqual(res["served"], 0)          # 无直属文件
        self.assertEqual(res["dirs"], 1)            # 可进入目录数如实披露
        page = self._urlopen(self._url(res)).read().decode()
        self.assertIn("window.DS_FILES=[]", page)
        dirs = json.loads(re.search(r"window\.DS_DIRS=(\[[^\n]*\]);", page).group(1))
        self.assertEqual([x["name"] for x in dirs], ["roms"])
        payload = json.loads(self._urlopen(self._url(res, "ls/" + dirs[0]["id"])).read().decode())
        self.assertEqual([f["n"] for f in payload["files"]], ["g.txt"])   # 点进去拿得到

    def test_empty_dir_with_only_hidden_items_still_errors(self):
        """反向守卫： 已确认"只有隐藏项"保持现状——既无可见文件、又无可发布子目录时
        仍按输入错误报同一句文案（本条只放开**可见子目录**的场景，隐藏项策略一字未动）。"""
        root = os.path.join(self._tmp.name, "hiddendir")
        os.makedirs(os.path.join(root, ".hidden"))
        self._write(os.path.join("hiddendir", ".hidden", "h.txt"), b"x")
        res = ds.serve_preview_files([root], ttl_minutes=0)
        self.assertFalse(res["success"])
        self.assertEqual(res.get("error_kind"), "input")
        self.assertIn("没有可服务的文件", res["error"])

    def test_serve_cli_discloses_navigable_dirs(self):
        """CLI human 模式不只说"可服务 0 个文件"——有可进入的目录就如实说一句，
        否则用户会把一个有内容的预览当成空的（`--json` 的 `dirs` 字段同源）。"""
        root = os.path.join(self._tmp.name, "cli_only_dirs")
        os.makedirs(os.path.join(root, "roms"))
        code, out, err = self._run_cli_json("serve", root, "--ttl", "0")
        self.assertEqual(code, 0, out + err)
        self.assertIn("可服务 0 个文件", out)
        self.assertIn("目录可进入", out)

    def test_daemon_crash_surfaces_stderr(self):
        """daemon 崩溃且未写 stage=error 时，真实异常从捕获的 stderr 带回而非「未知错误」。"""
        p = self._write("x.png", _png_bytes())
        fake_procs = []

        class _FakeProc:
            returncode = 1

            def poll(self):
                return 1  # 立即表现已退出

            def kill(self):
                pass

            def wait(self, timeout=None):
                return 1

        def fake_popen(cmd, stderr=None, **kw):
            # 模拟 daemon 启动即崩：把真实异常写到父进程传入的 stderr 匿名临时文件
            if stderr is not None:
                stderr.write(b"Traceback: Permission denied serving wallpaper\n")
                stderr.flush()
            fake_procs.append((cmd, stderr))
            return _FakeProc()

        with mock.patch.object(ds.subprocess, "Popen", side_effect=fake_popen):
            res = ds.serve_preview_files([p], ttl_minutes=0)
        self.assertFalse(res["success"])
        self.assertIn("预览服务启动失败", res["error"])
        self.assertIn("Permission denied serving wallpaper", res["error"])  # 真实病因
        self.assertNotIn("未知错误", res["error"])
        # 失败路径后匿名临时文件已关闭（delete-on-close），无残留
        self.assertTrue(all(f.closed for _, f in fake_procs))

    def test_script_path_ignores_foreign_argv0(self):
        """B67：`_script_path()` **不得**把 `sys.argv[0]` 当自家入口——
        peek 被别的程序 import 后调 `serve_preview_files` 时 argv[0] 是宿主程序，
        照抄会让 daemon 把宿主再执行一遍（实测自我递归出几十个进程）。"""
        foreign = os.path.join(self._tmp.name, "hostprogram.py")
        with open(foreign, "w") as f:
            f.write("raise SystemExit('should never be re-executed')\n")
        with mock.patch.object(ds.sys, "argv", [foreign]):
            self.assertNotEqual(ds._script_path(), os.path.abspath(foreign))
            # 仍必须定位到 peek 自身（单文件产物 = 测试所 import 的 peekserver.py）
            self.assertEqual(ds._script_path(), os.path.abspath(ds.__file__))

    def test_package_mode_spawns_module_not_argv0(self):
        """包模式（定位不到单文件入口）：daemon 用 `-m peek` 起，而不是拿 argv[0] 顶替。"""
        p = self._write("x.png", _png_bytes())
        cmds = []

        class _FakeProc:
            returncode = 1

            def poll(self):
                return 1

            def kill(self):
                pass

            def wait(self, timeout=None):
                return 1

        def fake_popen(cmd, stderr=None, **kw):
            cmds.append(cmd)
            return _FakeProc()

        with mock.patch.object(ds, "_script_path", return_value=None), \
             mock.patch.object(ds, "_read_state_at",
                               return_value={"stage": "ready", "pid": 1, "port": 1234,
                                             "token": "t", "served": 1, "pages": 1,
                                             "ttl_note": "x"}), \
             mock.patch.object(ds.subprocess, "Popen", side_effect=fake_popen):
            res = ds.serve_preview_files([p], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        self.assertTrue(cmds, "daemon 未启动")
        self.assertEqual(cmds[0][:3], [sys.executable, "-m", "peekserver"])
        self.assertEqual(cmds[0][3], "daemon")

    def test_hung_daemon_waits_handshake_timeout(self):
        """daemon 存活但迟迟不就绪时，握手等到可配置超时（PEEK_HANDSHAKE）而非固定 5s，
        且报错给出真实超时秒数（受限设备双 Python 驻留 + swap 拖慢就绪的时序竞态）。"""
        p = self._write("x.png", _png_bytes())

        class _AliveProc:
            returncode = None

            def poll(self):
                return None  # 进程存活但 never ready

            def kill(self):
                pass

            def wait(self, timeout=None):
                return None

        fake_popen_count = []

        def fake_popen(cmd, stderr=None, **kw):
            fake_popen_count.append(1)
            return _AliveProc()

        with mock.patch.object(ds.subprocess, "Popen", side_effect=fake_popen), \
             mock.patch.object(ds, "PEEK_HANDSHAKE", 1):  # 缩短测试超时
            t0 = time.monotonic()
            res = ds.serve_preview_files([p], ttl_minutes=0)
            elapsed = time.monotonic() - t0
        self.assertFalse(res["success"])
        # 等到约 1s（不提前在 0.0x 秒放弃），且无「未知错误」
        self.assertGreaterEqual(elapsed, 0.9)
        self.assertIn("预览服务启动失败", res["error"])
        self.assertIn("未在 1 秒内就绪", res["error"])
        self.assertNotIn("未知错误", res["error"])

    def test_ttl_auto_close(self):
        p = self._write("x.png", _png_bytes())
        res = ds.serve_preview_files([p], ttl_minutes=0.01)  # 0.6 秒后自动关
        self.assertTrue(res["success"], res)
        self.assertTrue(ds.preview_active())
        deadline = time.monotonic() + 8
        while ds.preview_active() and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertFalse(ds.preview_active())

    def test_ttl_reaps_daemon_process(self):
        """：TTL 自动关闭后 daemon 进程必须被**完全回收**——此前服务虽在
        TTL 到点关闭（端口关、状态清），但进程变僵尸挂在父进程存活期间（新
        reaper 线程独占 waitpid 回收，见 _start_daemon_reaper）。"""
        p = self._write("x.png", _png_bytes())
        res = ds.serve_preview_files([p], ttl_minutes=0.05)  # 3 秒后自动关
        self.assertTrue(res["success"], res)
        pid = ds._read_state()["pid"]
        deadline = time.monotonic() + 8
        while ds._read_state() and time.monotonic() < deadline:
            time.sleep(0.1)  # 等 TTL 触发：服务自关 + 状态文件清空
        self.assertIsNone(ds._read_state())
        self._assert_reaped(pid)

    def test_close_reaps_daemon_process(self):
        """：close_preview_tool（SIGTERM 路径）后 daemon 进程同样立即回收
        （拆除前的清理点都对 zombie 无感——kill(0) 恒成功掩盖了泄漏）。"""
        p = self._write("y.png", _png_bytes())
        res = ds.serve_preview_files([p], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        pid = ds._read_state()["pid"]
        #  补：身份判据必须认得**自己刚起的 daemon**（初版按 `.preview.json`
        # 结尾判，测试隔离出的 preview.json 就被判为"外来进程"而跳过 kill）
        self.assertTrue(ds._pid_is_preview_daemon(pid),
                        "身份判据不认得自己的 daemon：%s" % (ds._read_cmdline(pid),))
        closed = ds.close_preview_tool()
        self.assertTrue(closed["closed"])
        self.assertFalse(ds.preview_active())
        self._assert_reaped(pid)

    def test_index_drops_deleted_files(self):
        """（A）：标记处理后 AI 删除的文件从页面渲染/索引剔除——刷新即见
        真实状态（不再残留已删卡片/灯箱跨页引用）。"""
        p1 = self._write("a.png", _png_bytes())
        p2 = self._write("b.png", _png_bytes())
        res = ds.serve_preview_files([p1, p2], ttl_minutes=0)
        os.unlink(p1)  # AI 已删除（标记处理）
        page = self._urlopen(res["url"]).read().decode("utf-8")
        self.assertNotIn("a.png", page)
        self.assertIn("b.png", page)




    def test_path_cannot_break_out_of_inline_script(self):
        """B46（评审）：文件**路径**里的 `</script>` 不得原样进内联脚本。

        单文件名的 `/` 非法，但目录名合法——`x<` 与 `script><script>alert(1)`
        两级目录名拼出的完整路径（`…/x</script><script>alert(1)/a.txt`）含
        闭合标签，同样能注入 JS、读取 URL 中的 token 并外发预览文件。
        """
        d = os.path.join(self._tmp.name, "x<", "script><script>alert(1)")
        os.makedirs(d)
        with open(os.path.join(d, "a.txt"), "wb") as f:
            f.write(b"x")
        res = ds.serve_preview_files([self._tmp.name], ttl_minutes=0, recursive=True)
        self.assertTrue(res["success"], res)
        page = self._urlopen(res["url"]).read().decode("utf-8")
        self.assertNotIn("</script><script>alert(1)", page)
        self.assertIn("\\u003c/script\\u003e", page)



    def test_close_button_route(self):
        """：页面「关闭服务」→ POST /<token>/close → daemon 关闭
        （状态清空、进程被回收、preview_active False；文件不受影响）。"""
        p = self._write("a.png", _png_bytes())
        res = ds.serve_preview_files([p], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        self.assertTrue(ds.preview_active())
        pid = ds._read_state()["pid"]
        base = "http://127.0.0.1:%s/%s" % (self._port(res["url"]), res["token"])
        req = urllib.request.Request(base + "/close", data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=5) as r:
            body = json.loads(r.read().decode("utf-8"))
        self.assertEqual(body["success"], True)
        # daemon 退净需主循环一个 sleep(0.5) 周期——轮询等到状态清空
        deadline = time.monotonic() + 5
        while ds._read_state() and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertFalse(ds.preview_active())
        self.assertIsNone(ds._read_state())
        self._assert_reaped(pid)
        # 文件不受影响（磁盘仍在）
        self.assertTrue(os.path.isfile(p))



    def test_served_page_js_valid(self):
        """ 真实回归：渲染页面 <script> 必须可解析——真机病根是 Python 三引号
        模板里 `join('\\n')` 漏写一层转义 → Python 解释成**真实换行符** → 浏览器
        收到换行断句、整段 script 语法错误 → 标记/灯箱/视图切换全灭（下载因纯
        链接导航仍可用—— 同族：模板 JS 写坏交互失效）。有 node 时用真实
        `node --check` 校验（CI ubuntu runner 自带 node），无 node 环境自动跳过
        （转义形式钉住已覆盖本回归）。"""
        d = os.path.join(self._tmp.name, "mix")
        os.makedirs(d)
        self._write(os.path.join("mix", "a.png"), _png_bytes())
        self._write(os.path.join("mix", "b.png"), _png_bytes())
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        page = self._urlopen(res["url"]).read().decode("utf-8")
        m = re.search(r"<script[^>]*>(.*?)</script>", page, re.S)
        self.assertIsNotNone(m)
        node = shutil.which("node")
        if not node:
            self.skipTest("需要 node 解析页面脚本；转义断言仍覆盖 JSON 注入")
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write(m.group(1))
            js_path = f.name
        try:
            proc = subprocess.run([node, "--check", js_path],
                                  capture_output=True, text=True, timeout=15)
        finally:
            os.unlink(js_path)
        self.assertEqual(proc.returncode, 0,
                         "渲染页面 JS 语法错误（模板 Python 转义泄漏）: "
                         + (proc.stderr or "").strip())

    def test_serve_replaces_previous(self):
        p1 = self._write("one.png", _png_bytes())
        p2 = self._write("two.png", _png_bytes())
        r1 = ds.serve_preview_files([p1], ttl_minutes=0)
        url1 = r1["url"]
        old_pid = ds._read_state()["pid"]
        r2 = ds.serve_preview_files([p2], ttl_minutes=0)
        self.assertNotEqual(r1["token"], r2["token"])
        try:
            self._urlopen(url1)
            self.fail("旧预览应已关闭")
        except (urllib.error.HTTPError, OSError):
            pass  # 404 / 连接被拒均可（服务已替换关闭）
        #  补：替换不仅要"链接失效"，旧 daemon 进程也必须真的退净
        # （收窄判据曾让 close 跳过自己的 daemon——链接照样 404，进程却留着）
        self._assert_reaped(old_pid)
        self.assertTrue(ds.preview_active())
        index = self._urlopen(r2["url"]).read().decode("utf-8")
        self.assertIn("two.png", index)

    def test_close_all_reaps_orphan_daemons(self):
        """：`close --all` 落实"全部"——状态文件里只记得当前会话那一个，
        孤儿 daemon（状态文件丢失/被覆盖后谁都收不到、只能等 TTL）由进程扫描收掉。

        真机路径：`peekserver.py daemon <隔离状态文件>`（script 形态）。
        """
        script = ds._script_path()
        if not script or not os.path.isdir("/proc"):
            self.skipTest("需要 /proc 与 peek 单文件入口")
        # `close --all`/`sweep` 会收掉**本机所有** peek daemon（这正是被测语义），
        # 所以本机已有别的预览在跑时**拒绝执行**——否则跑一次测试就顺手杀了用户的会话。
        foreign = ds._find_preview_daemons()
        if foreign:
            self.skipTest("本机已有 %d 个 peek daemon 在跑，跳过以免误杀" % len(foreign))

        def _spawn_orphan(tag):
            cfg = os.path.join(self._tmp.name, tag + ".json")
            ds._write_state_at(cfg, {"stage": "starting", "token": tag,
                                     "files": [self._write(tag + ".png", _png_bytes())]})
            proc = subprocess.Popen([sys.executable, script, "daemon", cfg],
                                    start_new_session=True, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                self.assertTrue(self._wait_state(cfg, "ready", 20),
                                "孤儿 daemon 未就绪（%s）：%s" % (tag, ds._read_state_at(cfg)))
            except Exception:
                proc.kill()
                proc.wait(timeout=3)
                raise
            return proc

        self.assertIsNone(ds._read_state(), "前置：当前无会话")
        orphans = [_spawn_orphan("o1"), _spawn_orphan("o2")]
        try:
            for proc in orphans:                      # 前置：扫描确实看得见它们
                self.assertIn(proc.pid, ds._find_preview_daemons())
            res = ds.shutdown_preview(all_sessions=True)
            # success 是调用方契约字段：缺了它 `peek close --all` 会打印「关闭失败」
            # （真机踩过——收干净了却报错）
            self.assertTrue(res["success"], res)
            for proc in orphans:
                self.assertIn(proc.pid, res["killed"])
            self.assertEqual(res["remaining"], [])
            for proc in orphans:                      # 收尸：本进程是它们的父进程
                proc.wait(timeout=5)
                self._assert_reaped(proc.pid)
            self.assertEqual(ds._find_preview_daemons(), [])
        finally:
            for proc in orphans:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=3)

    def test_close_all_cli_contract_reports_success(self):
        """`peek close --all` 的 **CLI 契约**：退出码 0 且 JSON 里 `success: true`。

        真机踩过：`shutdown_preview()` 改成返回 `killed`/`remaining` 后漏了 `success`，
        收干净了却打印 `[ERROR] 关闭失败`（`_emit` 缺省把无 `success` 的返回当失败）。
        """
        script = ds._script_path()
        if not script or not os.path.isdir("/proc"):
            self.skipTest("需要 /proc 与 peek 单文件入口")
        # 会收掉**本机所有** peek daemon（被测语义如此），已有别人的预览在跑就不冒险
        foreign = ds._find_preview_daemons()
        if foreign:
            self.skipTest("本机已有 %d 个 peek daemon 在跑，跳过以免误杀" % len(foreign))
        cfg = os.path.join(self._tmp.name, "orphan.json")
        ds._write_state_at(cfg, {"stage": "starting", "token": "orphan",
                                 "files": [self._write("orphan.png", _png_bytes())]})
        proc = subprocess.Popen([sys.executable, script, "daemon", cfg],
                                start_new_session=True, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            self.assertTrue(self._wait_state(cfg, "ready", 20), "孤儿 daemon 未就绪")
            code, out, err = self._run_cli_json("close", "--all", "--json")
            self.assertEqual(code, 0, (out, err))
            payload = json.loads(out.strip())
            self.assertTrue(payload["success"], payload)
            self.assertIn(proc.pid, payload["killed"])
            self.assertEqual(payload["remaining"], [])
            self.assertNotIn("[ERROR]", err)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=3)

    def test_single_html_served_raw(self):
        """单 HTML 模式：文件内容**原样**进页面。 起会在 `</body>` **之后**
        追加一条悬浮胶囊，故原文档到 `</body>` 为止**逐字未改**（`</html>` 顺延到
        胶囊之后），这里据此断言——不是字节全等，但也不是"随便拼进页面"。"""
        html = "<!doctype html><html><body><h1>预览</h1></body></html>"
        p = self._write("page.html", html.encode("utf-8"))
        res = ds.serve_preview_files([p], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        data = self._urlopen(res["url"]).read().decode("utf-8")
        head = html[:html.index("</body>") + len("</body>")]
        self.assertTrue(data.startswith(head), data[:120])   # 原内容逐字保留
        self.assertIn("</html>", data)                       # 原收尾标签也还在
        self.assertIn('id="peekTtl"', data)                  # 仅**追加**了悬浮胶囊

    def test_serve_host_zero(self):
        """：host=0.0.0.0 起服——结果带 host 字段、URL 显示局域网 IP（mock）、
        0.0.0.0 暴露面提示、服务可访问。"""
        p = self._write("a.png", _png_bytes())
        with mock.patch.object(ds, "_detect_lan_ip", return_value="127.0.0.1"):
            res = ds.serve_preview_files([p], ttl_minutes=0, host="0.0.0.0")
        self.assertTrue(res["success"], res)
        self.assertEqual(res["host"], "0.0.0.0")
        self.assertIn("127.0.0.1", res["url"])
        self.assertIn("暴露面", res.get("hint", ""))
        self.assertEqual(self._urlopen(res["url"]).status, 200)

    def test_chinese_path_and_filename(self):
        """：中文目录+文件名 end-to-end（此前点击 404：未解码百分比编码）。"""
        d = os.path.join(self._tmp.name, "示例图库")
        os.makedirs(d)
        with open(os.path.join(d, "示例图片.png"), "wb") as f:
            f.write(_png_bytes())
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        base = "http://127.0.0.1:%s/%s" % (self._port(res["url"]), res["token"])
        page = self._urlopen(res["url"]).read().decode("utf-8")
        #  后页面不再服务端渲染卡片：断言**注入索引**里的链接是 percent 编码的
        # 绝对前缀（示例图片 = %E7%A4%BA%E4%BE%8B%E5%9B%BE%E7%89%87），不是裸中文。
        self.assertIn("%E7%A4%BA%E4%BE%8B%E5%9B%BE%E7%89%87", page)
        self.assertNotIn("/%s/f/示" % res["token"], page)
        m = re.search(r'"(?:u|d)": "([^"]*%E7%A4%BA[^"]*\.png)"', page)
        self.assertIsNotNone(m, "索引里的链接应含编码后的中文名")
        self.assertEqual(
            self._urlopen("http://127.0.0.1:%s%s" % (self._port(res["url"]), m.group(1))).status, 200)
        # 模拟浏览器行为：中文名 percent 编码后请求（服务端 unquote 还原）
        from urllib.parse import quote
        enc = quote("1-示例图片.png", safe="-._~")
        self.assertEqual(self._urlopen(base + "/f/" + enc).read(), _png_bytes())
        self.assertEqual(self._urlopen(base + "/raw/" + quote("示例图片.png", safe="-._~")).read(), _png_bytes())

    def test_single_chinese_html(self):
        """：单中文文件名的单 HTML 模式正常。"""
        p = os.path.join(self._tmp.name, "首页.html")
        with open(p, "w") as f:
            f.write("<html><body>中文</body></html>")
        res = ds.serve_preview_files([p], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        data = self._urlopen(res["url"]).read().decode("utf-8")
        # 注入在 </body> 之后，故原文档到 </body> 为止逐字未改
        self.assertTrue(data.startswith("<html><body>中文</body>"), data[:80])
        self.assertIn('id="peekTtl"', data)

    def test_head_and_download(self):
        """：HEAD 200 无 body；dl 附件下载（Content-Disposition + 内容）。"""
        p = self._write("a.png", _png_bytes())
        res = ds.serve_preview_files([p], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        base = "http://127.0.0.1:%s/%s" % (self._port(res["url"]), res["token"])
        req = urllib.request.Request(base + "/f/1-a.png", method="HEAD")
        with urllib.request.urlopen(req, timeout=5) as r:
            self.assertEqual(r.status, 200)
            self.assertGreater(int(r.headers.get("Content-Length", 0)), 0)
            self.assertEqual(r.read(), b"")  # HEAD 无 body
        with urllib.request.urlopen(base + "/dl/1-a.png", timeout=5) as r:
            self.assertEqual(r.status, 200)
            cd = r.headers.get("Content-Disposition", "")
            self.assertIn("attachment", cd)
            self.assertIn("filename", cd)
            # RFC5987 必须保留 UTF-8'' 分隔符，否则浏览器把 UTF-8 当文件名前缀
            self.assertIn("UTF-8''", cd)
            self.assertEqual(r.read(), _png_bytes())
        # 安全响应头：referrer/corp 降低 token 泄漏与跨源读取面
        with self._urlopen(base + "/") as r:
            self.assertEqual(r.headers.get("Referrer-Policy"), "no-referrer")
            self.assertEqual(r.headers.get("Cross-Origin-Resource-Policy"), "same-origin")

    def test_file_range_support(self):
        """：文件本体支持单段 Range（206/Content-Range/open-ended/后缀）。"""
        data = b"0123456789abcdef"
        p = self._write("range.bin", data)
        res = ds.serve_preview_files([p], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        base = "http://127.0.0.1:%s/%s" % (self._port(res["url"]), res["token"])
        url = base + "/f/1-range.bin"
        # 无 Range 时仍 200 全文，且带 Accept-Ranges
        with self._urlopen(url) as r:
            self.assertEqual(r.status, 200)
            self.assertEqual(r.headers.get("Accept-Ranges"), "bytes")
            self.assertEqual(r.read(), data)
        # 闭区间
        req = urllib.request.Request(url, headers={"Range": "bytes=2-5"})
        with urllib.request.urlopen(req, timeout=5) as r:
            self.assertEqual(r.status, 206)
            self.assertEqual(r.headers.get("Content-Range"),
                             "bytes 2-5/%d" % len(data))
            self.assertEqual(r.read(), data[2:6])
        # 开区间
        req = urllib.request.Request(url, headers={"Range": "bytes=10-"})
        with urllib.request.urlopen(req, timeout=5) as r:
            self.assertEqual(r.status, 206)
            self.assertEqual(r.headers.get("Content-Range"),
                             "bytes 10-%d/%d" % (len(data) - 1, len(data)))
            self.assertEqual(r.read(), data[10:])
        # 后缀区间
        req = urllib.request.Request(url, headers={"Range": "bytes=-4"})
        with urllib.request.urlopen(req, timeout=5) as r:
            self.assertEqual(r.status, 206)
            self.assertEqual(r.read(), data[-4:])

    def test_file_range_unsatisfiable_or_multipart(self):
        """：越界 Range 返回 416；多段 Range 忽略并按 200 全文返回。"""
        p = self._write("a.png", b"abcd")
        res = ds.serve_preview_files([p], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        base = "http://127.0.0.1:%s/%s" % (self._port(res["url"]), res["token"])
        url = base + "/f/1-a.png"
        with self.assertRaises(urllib.error.HTTPError) as cm:
            req = urllib.request.Request(url, headers={"Range": "bytes=99-"})
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(cm.exception.code, 416)
        req = urllib.request.Request(url, headers={"Range": "bytes=0-0,2-2"})
        with urllib.request.urlopen(req, timeout=5) as r:
            self.assertEqual(r.status, 200)
            self.assertEqual(r.read(), b"abcd")

    def test_archive_in_list_not_grid(self):
        """：归档（tar.gz/zip）在列表/__FILES__ 可见（可下载/标记）、网格画廊不渲染、
        dl/ 下载可用且带附件头（此前类型过滤直接剔除——真机"压缩包看不到"病根）。"""
        d = os.path.join(self._tmp.name, "mix")
        os.makedirs(d)
        self._write(os.path.join("mix", "a.png"), _png_bytes())
        self._write(os.path.join("mix", "pack.tar.gz"), b"\x1f\x8b" + b"\x00" * 16)
        self._write(os.path.join("mix", "backup.zip"), b"PK" + b"\x00" * 16)
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        self.assertEqual(res["served"], 3)  # 全部展开文件（含归档）
        page = self._urlopen(res["url"]).read().decode("utf-8")
        # 列表/__FILES__ 全量：归档名出现在索引 JSON；网格无对应卡片
        # （os.listdir 排序：1-a.png / 2-backup.zip / 3-pack.tar.gz）
        self.assertIn('"pack.tar.gz"', page)
        self.assertIn('"backup.zip"', page)
        self.assertNotIn('data-key="3-pack.tar.gz"', page)
        self.assertNotIn('data-key="2-backup.zip"', page)
        # 下载可用（dl/ 路由附件头）；f/ 也可取文件本体（octet 语义）
        base = "http://127.0.0.1:%s/%s" % (self._port(res["url"]), res["token"])
        with urllib.request.urlopen(base + "/dl/3-pack.tar.gz", timeout=5) as r:
            self.assertEqual(r.status, 200)
            self.assertIn("attachment", r.headers.get("Content-Disposition", ""))
            self.assertEqual(r.read(), b"\x1f\x8b" + b"\x00" * 16)
        self.assertEqual(self._urlopen(base + "/f/2-backup.zip").read(), b"PK" + b"\x00" * 16)





    def test_page_path_in_files_index(self):
        """列表行可显示完整路径：FILES 索引应带 p 字段并注入页面。"""
        p = self._write("photo.png", _png_bytes())
        res = ds.serve_preview_files([p], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        page = self._urlopen(res["url"]).read().decode("utf-8")
        self.assertIn('"p":', page)
        self.assertIn('"p": "%s"' % p.replace("\\", "\\\\"), page)

    def test_page_mtime_in_files_index(self):
        """ + 索引带 mt（epoch 秒，与磁盘一致）；「修改时间」列/排序/格式化/
        灯箱元信息由**客户端渲染**，故断言注入索引 + 模板 JS，而非服务端 HTML 片段。"""
        p = self._write("stamp.png", _png_bytes())
        os.utime(p, (1700000000, 1700000000))
        res = ds.serve_preview_files([p], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        page = self._urlopen(res["url"]).read().decode("utf-8")
        # 索引 mt 值与磁盘 mtime 一致（daemon 与测试同机同时区）
        m = re.search(r"window\.DS_FILES=(\[[^\n]*\]);", page)
        self.assertIsNotNone(m, "FILES 索引应注入页面")
        entry = next(e for e in json.loads(m.group(1)) if e["n"] == "stamp.png")
        self.assertAlmostEqual(entry["mt"], 1700000000, delta=2)
        tpl = ds._INDEX_TEMPLATE
        self.assertIn('<option value="mtime">time</option>', tpl)      # 排序项
        self.assertIn("function fmtTime(mt)", tpl)                       # 格式化
        self.assertIn("fmtTime(x.mt)", tpl)
        self.assertIn("((x.mt||0)-(y.mt||0))*d", tpl)                    # 带方向的比较器
        self.assertIn('["mtime","modified","c-time","var(--col-time)"]', tpl)      # 列表时间列
        self.assertIn("typeName(x.t)+\" · \"+fmt(x.s)+\" · \"+fmtTime(x.mt)", tpl)  # 灯箱元信息行


    def test_text_types_inline_preview(self):
        """：文本桶扩容——代码/配置扩展名归 txt（网格出卡片、灯箱行内预览）；
        无扩展名文件按内容嗅探（Makefile 类文本 → txt、NUL 二进制 → other）。"""
        d = os.path.join(self._tmp.name, "code")
        os.makedirs(d)
        self._write(os.path.join("code", "Makefile"), b"all:\n\techo hi\n")
        self._write(os.path.join("code", "app.py"), b"print('hi')\n")
        self._write(os.path.join("code", "run.sh"), b"#!/bin/sh\n")
        self._write(os.path.join("code", "blob"), b"\x00\x01\x02binary")
        self._write(os.path.join("code", "pack.zip"), b"PK" + b"\x00" * 8)
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        page = self._urlopen(res["url"]).read().decode("utf-8")
        # 分桶函数直判（含嗅探：文本归 txt、NUL 二进制归 other、读不了归 other）
        self.assertEqual(ds._index_type(".py"), "txt")
        self.assertEqual(ds._index_type(".iso"), "disk")
        self.assertEqual(ds._index_type(".img"), "disk")
        self.assertEqual(ds._index_type(".toml"), "txt")
        self.assertEqual(ds._index_type("", os.path.join(d, "Makefile")), "txt")
        self.assertEqual(ds._index_type("", os.path.join(d, "blob")), "other")
        self.assertEqual(ds._index_type("", "/nonexistent-xx"), "other")
        # 注入索引里的分桶结果（客户端按 t 渲染）：文本归 txt，二进制/zip 归 other
        mm = re.search(r"window\.DS_FILES=(\[[^\n]*\]);", page)
        self.assertIsNotNone(mm, "FILES 索引应注入页面")
        bucket = {e["n"]: e["t"] for e in json.loads(mm.group(1))}
        self.assertEqual(bucket["Makefile"], "txt")
        self.assertEqual(bucket["app.py"], "txt")
        self.assertEqual(bucket["run.sh"], "txt")
        self.assertEqual(bucket["blob"], "other")
        self.assertEqual(bucket["pack.zip"], "other")




    def test_single_html_gets_floating_ttl_capsule(self):
        """（用户复阅  时指出）：**单文件 HTML/SVG 走"裸 serve"分支，没有模板壳**，
        原先因此没有 TTL 胶囊、页面上也没有关闭入口（`/close` 路由其实是通的，
        只是点不到）。现改为原样注入一条悬浮胶囊：倒计时 + 点击关闭。
        钉住三件事：① 胶囊与关闭弹层就位；② 倒计时初值由服务端 expires 注入；
        ③ **原文件内容照旧渲染**（不包壳、不改原 DOM）。"""
        f = self._write("p.html", b"<html><body><h1>hello</h1></body></html>")
        res = ds.serve_preview_files([f], ttl_minutes=5)
        self.assertTrue(res["success"], res)
        self.assertTrue((ds._read_state() or {}).get("single"), "应为单文件模式")
        page = self._urlopen(res["url"]).read().decode("utf-8")
        self.assertIn('id="peekTtl"', page)                 # 悬浮胶囊
        self.assertIn('id="peekOv"', page)                  # 关闭确认弹层
        self.assertIn('id="peekOvYes"', page)
        self.assertIn("'/'+TOKEN+'/close'", page)           # 复用同一条 close 路由
        m = re.search(r'data-ttl-left="(\d+)"', page)
        self.assertIsNotNone(m, "悬浮胶囊应注入剩余秒数")
        self.assertTrue(0 < int(m.group(1)) <= 5 * 60)
        # ③ 原内容与结构照旧（注入只**追加**节点）
        self.assertIn("<h1>hello</h1>", page)
        # `__PEEK_SINGLE_BODY__` 是媒体页的注入口，单页必须替换成空串——
        # 旧版漏替换，真机正文里能直接看到这行裸占位符。
        self.assertNotIn("__PEEK_SINGLE_BODY__", page)
        # 单文件模式不出现模板工具条的 TTL 胶囊（两者 id 不同，防止将来混用）
        self.assertNotIn('id="mClose"', page)

    def test_single_svg_gets_capsule_and_keeps_content(self):
        """ → 单个 SVG 补同一条悬浮胶囊且原图不被破坏。

        ** 改口径**：覆盖层不能再追加到 `</svg>` 之后——SVG 以 `image/svg+xml`
        提供，XML 解析器会把根元素之后的内容判为 `junk after document element`，真机
        整张图变成错误页。现改为 HTML 壳内联原标记，故断言三件事：① 内容类型是
        `text/html`（不再是 `image/svg+xml`）；② 原 SVG 标记**逐字保留**且排在覆盖层
        之前；③ 前导 XML 声明被剥掉、`__PEEK_SINGLE_BODY__` 不漏出。
        """
        f = self._write("s.svg", b"<?xml version='1.0' encoding='UTF-8'?>\n"
                                 b"<svg xmlns='http://www.w3.org/2000/svg'>"
                                 b"<rect width='10' height='10'/></svg>")
        res = ds.serve_preview_files([f], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        with self._urlopen(res["url"]) as r:
            ctype = r.headers.get("Content-Type")
            page = r.read().decode("utf-8")
        self.assertEqual(ctype, "text/html; charset=utf-8")
        self.assertIn("<rect width='10' height='10'/>", page)   # 原 SVG 内容逐字保留
        self.assertLess(page.index("<rect width='10' height='10'/>"),
                        page.index('id="peekTtl"'), "覆盖层必须排在内联 SVG 之后")
        self.assertIn('data-ttl-left="-1"', page)               # ttl=0 → 静态文案
        self.assertIn("不自动关闭", page)
        self.assertNotIn("__PEEK_SINGLE_BODY__", page)          # 占位符不得漏出
        self.assertNotIn("<?xml", page)                         # 前导声明已剥掉

    def test_single_file_relative_reference_resolves(self):
        """单文件模式下**页内相对引用**不再 404。

        文档在 `/<token>/` 提供，浏览器把 `src="a.png"` 解析成 `/<token>/a.png`；旧版该
        路径只认 `f/`/`dl/`/`raw/` 前缀，故恒 404（真机 `naturalWidth=0`）。旧用例只
        直接请求 `raw/r1/a.png`，**绕开了浏览器真正会请求的 URL**，所以一直没暴露。
        仍钉住白名单语义：未登记文件、`f/<不存在>` 一律 404；子目录单文件按自己的根解析。
        """
        png = _png_bytes()
        self._write("a.png", png)
        page = self._write("p.html", b"<html><body><img src='a.png'></body></html>")
        res = ds.serve_preview_files([page], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        base = "http://127.0.0.1:%s/%s" % (self._port(res["url"]), res["token"])
        with self._urlopen(base + "/a.png") as r:
            self.assertEqual(r.read(), png)
        for bad in ("/nope.png", "/f/9-nope.png", "/raw/r1/nope.png"):
            with self.assertRaises(urllib.error.HTTPError) as cm:
                self._urlopen(base + bad)
            self.assertEqual(cm.exception.code, 404, bad)
        # 子目录里的单文件：锚点根是子目录，相对引用按该根解析（而不是 tmp 根）
        png2 = b"\x89PNG\r\n\x1a\n" + b"\x01" * 32
        os.makedirs(os.path.join(self._tmp.name, "sub"), exist_ok=True)
        self._write(os.path.join("sub", "b.png"), png2)
        child = self._write(os.path.join("sub", "child.html"),
                            b"<html><body><img src='b.png'></body></html>")
        res2 = ds.serve_preview_files([child], ttl_minutes=0)
        self.assertTrue(res2["success"], res2)
        base2 = "http://127.0.0.1:%s/%s" % (self._port(res2["url"]), res2["token"])
        with self._urlopen(base2 + "/b.png") as r2:
            self.assertEqual(r2.read(), png2)

    def test_single_page_falls_back_to_raw_for_non_utf8(self):
        """ 安全阀：非 UTF-8 内容**退回原样裸 serve**——宁可没有胶囊，也不能把
        用户的字节改坏（解码失败即无法安全做字符串插入）。"""
        raw = b"<html><body>" + b"\xff\xfe\x00\x01" + b"</body></html>"
        f = self._write("bad.html", raw)
        res = ds.serve_preview_files([f], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        body = self._urlopen(res["url"]).read()
        self.assertEqual(body, raw)              # 字节级原样返回
        self.assertNotIn(b"peekTtl", body)       # 未注入

    def test_single_mode_route_semantics_unchanged(self):
        """单文件模式语义。

        **有意放宽**：单文件 HTML 的**所在目录**被补作服务根，其直属兄弟文件
        也登记进白名单——否则页内 `src='a.png'` 这类相对引用无处可查（旧行为恒 404）。
        仍钉住两条不放宽的部分：
        1. URL 本身（`/`）返回**原文档**（到 `</body>` 为止逐字保留，注入只在其后追加）；
        2. 白名单之外的路径仍 404，不会变成"任意文件可取"。
        """
        png = _png_bytes()
        self._write("a.png", png)
        html = b"<html><body><img src='a.png'></body></html>"
        f = self._write("p.html", html)
        res = ds.serve_preview_files([f], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        port, token = self._port(res["url"]), res["token"]
        base = "http://127.0.0.1:%s/%s" % (port, token)
        served = self._urlopen(res["url"]).read().decode("utf-8")
        # 原文档到 </body> 为止逐字保留（注入在其后追加）
        self.assertTrue(served.startswith(html.decode("utf-8")[:html.index(b"</body>") + 7]),
                        served[:120])
        self.assertIn('id="peekTtl"', served)
        # 兄弟资源**可**按 raw/ 层级路径取到（相对引用闭环的前提）
        self.assertEqual(self._urlopen(base + "/raw/r1/a.png").read(), png)
        # 未登记文件仍 404（白名单语义不变）：目录外的文件不可取，也不存在"任意路径回 HTML"
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self._urlopen(base + "/raw/r1/no_such.png")
        self.assertEqual(cm.exception.code, 404)
        with self.assertRaises(urllib.error.HTTPError) as cm2:
            self._urlopen(base + "/f/9-nope.png")
        self.assertEqual(cm2.exception.code, 404)
        # 子路径仍是同一个（注入后的）HTML，而不是兄弟文件的字节
        got = self._urlopen(base + "/anything").read().decode("utf-8")
        self.assertIn("<img src='a.png'>", got)
        self.assertNotIn(png[:8].decode("latin-1"), got)





    def test_fmt_ttl_left(self):
        """：剩余秒数格式化——mm:ss / h:mm:ss / 负数与 0 钳到 0:00。"""
        self.assertEqual(ds._fmt_ttl_left(900), "15:00")
        self.assertEqual(ds._fmt_ttl_left(45), "0:45")
        self.assertEqual(ds._fmt_ttl_left(3661), "1:01:01")
        self.assertEqual(ds._fmt_ttl_left(0), "0:00")
        self.assertEqual(ds._fmt_ttl_left(-5), "0:00")


    def test_folder_self_referencing_html(self):
        """：文件夹内自引用 HTML（相对引用兄弟文件）经 raw/ 命名空间闭环。"""
        d = os.path.join(self._tmp.name, "album")
        os.makedirs(d)
        self._write(os.path.join("album", "a.png"), _png_bytes())
        self._write(os.path.join("album", "page.html"),
                    b'<html><body><img src="a.png"></body></html>')
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        port, token = self._port(res["url"]), res["token"]
        base = "http://127.0.0.1:%s/%s" % (port, token)
        # 页面 card href 走 raw/（html 自引用语义，而非 f/N- 键）
        page = self._urlopen(res["url"]).read().decode("utf-8")
        self.assertIn('href="/%s/raw/r1/page.html"' % token, page)
        self.assertNotIn('href="/%s/f/1-page.html"' % token, page)
        # 注入索引里的 u 必须也走 raw/——旧用例只看 href=（那是 noscript 兜底），
        # 于是  html 的 u 退化成 f/<键> 也没人发现（页内相对引用 404）。
        rows = json.loads(re.search(r"window\.DS_FILES=(\[[^\n]*\]);", page).group(1))
        html = next(x for x in rows if x["t"] == "html")
        self.assertTrue(html["u"].startswith("/%s/raw/" % token), html["u"])
        # f/ 命名空间下兄弟文件取不到（正是"相对引用会 404"的原因），raw/ 下可以
        with self.assertRaises(urllib.error.HTTPError) as cmf:
            self._urlopen(base + "/f/a.png")
        self.assertEqual(cmf.exception.code, 404)
        # raw/ 命名空间：html 与其相对引用兄弟文件均可访问
        self.assertEqual(self._urlopen(base + "/raw/r1/page.html").status, 200)
        self.assertEqual(self._urlopen(base + "/raw/r1/a.png").read(), _png_bytes())
        # 未收录文件仍 404（白名单语义不变）
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self._urlopen(base + "/raw/r1/no_such.png")
        self.assertEqual(cm.exception.code, 404)

    def test_shutdown_preview_idempotent(self):
        ds.shutdown_preview()  # 无服务时 no-op 不抛异常
        p = self._write("ok.png", _png_bytes())
        ds.serve_preview_files([p], ttl_minutes=0)
        ds.shutdown_preview()
        ds.shutdown_preview()  # 二次调用幂等
        self.assertFalse(ds.preview_active())

    def test_marks_routes_are_gone(self):
        """marks 退役——预览模式三条路由一律 404。"""
        p = self._write("a.png", _png_bytes())
        res = ds.serve_preview_files([p], ttl_minutes=0)
        port = self._port(res["url"])
        base = "http://127.0.0.1:%s/%s" % (port, res["token"])
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._urlopen(base + "/marks")
        self.assertEqual(ctx.exception.code, 404)
        for path in ("/mark", "/clear"):
            req = urllib.request.Request(base + path, data=b"{}", method="POST",
                                         headers={"Content-Type": "application/json"})
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req, timeout=5)
            self.assertEqual(ctx.exception.code, 404)

    def test_marks_cli_subcommand_removed(self):
        """`peekserver marks` 不再是子命令（--help 不再列出）。"""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        proc = subprocess.run([sys.executable, "peekserver.py", "--help"],
                              cwd=root, capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0)
        self.assertNotIn("marks", proc.stdout)


class TestHttpReadTimeout(PreviewTestBase):
    """连接级读超时——只连不发的客户端不能长期占线程。"""

    def test_half_open_connection_is_closed(self):
        self.assertEqual(ds._PreviewHandler.timeout, 60)
        self.assertEqual(ds._ServiceHandler.timeout, 60)
        path = self._write("a.txt")
        with mock.patch.object(ds._PreviewHandler, "timeout", 0.5):
            srv = ds._PreviewServer()
            info = srv.start([path], ttl_minutes=0)
            self.addCleanup(srv.close)
            sock = socket.create_connection(("127.0.0.1", info["port"]), timeout=3)
            self.addCleanup(sock.close)
            sock.settimeout(3)
            started = time.monotonic()
            try:
                data = sock.recv(1)
            except ConnectionResetError:
                data = b""
            elapsed = time.monotonic() - started
        self.assertEqual(data, b"")
        self.assertLess(elapsed, 2.0)


class TestBatchZipDownload(PreviewTestBase):
    """ 批量下载：只读 `/zip` 路由的契约（流式 zip、白名单、按类型压缩、条目名去重）。"""

    def _serve_mix(self):
        """起一个含「可压缩文本 + 二进制」的预览，返回 `(res, 全部 key)`。"""
        d = os.path.join(self._tmp.name, "ziproot")
        os.makedirs(d, exist_ok=True)
        self._write(os.path.join("ziproot", "note.md"), "hello peek ".encode() * 2000)
        self._write(os.path.join("ziproot", "blob.bin"), bytes(range(256)) * 200)
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        st = ds._read_state() or {}
        keys = ["%d-%s" % (i, st["names"][p]) for i, p in enumerate(st["files"], 1)]
        return res, keys

    @staticmethod
    def _post_form(url, keys):
        """页面隐藏表单的真实形态：`application/x-www-form-urlencoded` + 重复 `k` 字段。"""
        body = urllib.parse.urlencode([("k", k) for k in keys]).encode("utf-8")
        req = urllib.request.Request(
            url, data=body, method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"})
        return urllib.request.urlopen(req, timeout=10)

    def test_zip_packs_selection_with_per_type_compression(self):
        """勾选的文件打成一个 zip 流式发回；文本 deflate、二进制 store（口径 C）。"""
        res, keys = self._serve_mix()
        with self._post_form(self._url(res, "zip"), keys) as r:
            self.assertEqual(r.headers.get("Content-Type"), "application/zip")
            self.assertIn("attachment", r.headers.get("Content-Disposition", ""))
            body = r.read()
        z = zipfile.ZipFile(io.BytesIO(body))
        self.assertIsNone(z.testzip())
        self.assertEqual(sorted(z.namelist()), ["blob.bin", "note.md"])   # 单根 → 根内相对路径
        info = {i.filename: i for i in z.infolist()}
        self.assertEqual(info["note.md"].compress_type, zipfile.ZIP_DEFLATED)
        self.assertLess(info["note.md"].compress_size, info["note.md"].file_size)
        self.assertEqual(info["blob.bin"].compress_type, zipfile.ZIP_STORED)
        self.assertEqual(info["blob.bin"].compress_size, info["blob.bin"].file_size)
        self.assertEqual(z.read("note.md"), "hello peek ".encode() * 2000)
        self.assertEqual(z.read("blob.bin"), bytes(range(256)) * 200)

    def test_zip_route_is_token_gated_and_whitelist_only(self):
        """token 错 → 404；未知 key / 穿越串被忽略；全部无效 → success:false（不发空 zip）。"""
        res, keys = self._serve_mix()
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self._post_form("http://127.0.0.1:%s/deadbeef/zip" % self._port(res["url"]), keys)
        self.assertEqual(cm.exception.code, 404)
        with self._post_form(self._url(res, "zip"), ["999-nope.txt"]) as r:
            self.assertFalse(json.loads(r.read().decode("utf-8"))["success"])
        with self._post_form(self._url(res, "zip"),
                             keys + ["999-nope.txt", "../etc/passwd"]) as r:
            z = zipfile.ZipFile(io.BytesIO(r.read()))
        self.assertEqual(sorted(z.namelist()), ["blob.bin", "note.md"])

    def test_zip_arcnames_dedupe_same_relpath_across_roots(self):
        """多根同名相对路径用根别名区分；无归属根撞名时追加序号，绝不静默覆盖。"""
        r1 = os.path.join(self._tmp.name, "r1")
        r2 = os.path.join(self._tmp.name, "r2")
        os.makedirs(r1)
        os.makedirs(r2)
        p1, p2 = os.path.join(r1, "same.md"), os.path.join(r2, "same.md")
        for p in (p1, p2):
            with open(p, "w") as f:
                f.write("x")
        self.assertEqual(ds._zip_arcnames({"roots_real": [r1, r2]}, [p1, p2]),
                         ["r1/same.md", "r2/same.md"])
        self.assertEqual(ds._zip_arcnames({"roots_real": []}, [p1, p2]),
                         ["same.md", "same.md (2)"])

    def test_zip_filename_strips_control_chars(self):
        """归档名里的控制字符必须清掉（防 Content-Disposition 头注入）。"""
        name = ds._zip_filename({"roots": ["/tmp/a\r\nX-Injected: 1"]})
        self.assertTrue(name.endswith(".zip"))
        self.assertNotIn("\r", name)
        self.assertNotIn("\n", name)



def _qr_ref_func_map(ver, size):
    """测试用：按标准重建功能图形掩码（与编码器独立书写，便于回归）。"""
    f = [[False] * size for _ in range(size)]

    def mark(r, c):
        if 0 <= r < size and 0 <= c < size:
            f[r][c] = True
    for r0, c0 in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                mark(r0 + dr, c0 + dc)
    for i in range(8, size - 8):
        mark(6, i)
        mark(i, 6)
    if ver >= 2:
        for r in ds._QR_ALIGN[ver]:
            for c in ds._QR_ALIGN[ver]:
                if (r <= 7 and c <= 7) or (r <= 7 and c >= size - 8) or \
                        (r >= size - 8 and c <= 7):
                    continue
                for dr in range(-2, 3):
                    for dc in range(-2, 3):
                        mark(r + dr, c + dc)
    mark(size - 8, 8)
    for i in range(6):
        mark(i, 8)
    mark(7, 8)
    mark(8, 8)
    mark(8, 7)
    for i in range(9, 15):
        mark(8, 14 - i)
    for i in range(8):
        mark(8, size - 1 - i)
    for i in range(8, 15):
        mark(size - 15 + i, 8)
    if ver >= 7:
        for i in range(18):
            a = size - 11 + i % 3
            b = i // 3
            mark(b, a)
            mark(a, b)
    return f


def _qr_decode_matrix(mod):
    """测试用解码器：反掩码 → 之字形读码 → 解交织 → RS 校验 → 段解析。"""
    size = len(mod)
    ver = (size - 17) // 4
    bits = 0
    for i in range(6):
        bits |= (1 if mod[i][8] else 0) << i
    bits |= (1 if mod[7][8] else 0) << 6
    bits |= (1 if mod[8][8] else 0) << 7
    bits |= (1 if mod[8][7] else 0) << 8
    for i in range(9, 15):
        bits |= (1 if mod[8][14 - i] else 0) << i
    data5 = (bits ^ 0x5412) >> 10
    if (data5 >> 3) != 0:
        raise AssertionError("ECC level is not M")
    mask = data5 & 7
    func = _qr_ref_func_map(ver, size)
    raw = []
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        for vert in range(size):
            for j in range(2):
                x = right - j
                upward = ((right + 1) & 2) == 0
                y = size - 1 - vert if upward else vert
                if not func[y][x]:
                    raw.append(1 if (mod[y][x] ^ ds._qr_mask(mask, y, x)) else 0)
        right -= 2
    ecc_len, groups = ds._QR_BLOCKS[ver]
    lens = []
    for n, d in groups:
        lens.extend([d] * n)
    total = sum(lens) + ecc_len * len(lens)
    cw = []
    for i in range(total):
        v = 0
        for b in raw[i * 8:(i + 1) * 8]:
            v = (v << 1) | b
        cw.append(v)
    nb = len(lens)
    blocks = [[] for _ in range(nb)]
    idx = 0
    for i in range(max(lens)):
        for b in range(nb):
            if i < lens[b]:
                blocks[b].append(cw[idx])
                idx += 1
    eccs = [[] for _ in range(nb)]
    for _i in range(ecc_len):
        for b in range(nb):
            eccs[b].append(cw[idx])
            idx += 1
    div = ds._qr_rs_divisor(ecc_len)
    stream = []
    for b in range(nb):
        if any(ds._qr_rs_remainder(blocks[b] + eccs[b], div)):
            raise AssertionError("bad ecc block")
        stream.extend(blocks[b])
    bits = []
    for byte in stream:
        for k in range(7, -1, -1):
            bits.append((byte >> k) & 1)
    pos = 0

    def take(n):
        nonlocal pos
        v = 0
        for _ in range(n):
            v = (v << 1) | bits[pos]
            pos += 1
        return v

    alnum = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"
    out = []
    while pos + 4 <= len(bits):
        mode = take(4)
        if mode == 0:
            break
        if mode == 1:
            cnt = take(10 if ver <= 9 else 12 if ver <= 26 else 14)
            while cnt >= 3:
                out.append("%03d" % take(10))
                cnt -= 3
            if cnt == 2:
                out.append("%02d" % take(7))
            elif cnt == 1:
                out.append("%d" % take(4))
        elif mode == 2:
            cnt = take(9 if ver <= 9 else 11 if ver <= 26 else 13)
            while cnt >= 2:
                v = take(11)
                out.append(alnum[v // 45] + alnum[v % 45])
                cnt -= 2
            if cnt:
                out.append(alnum[take(6)])
        elif mode == 4:
            cnt = take(8 if ver <= 9 else 16)
            out.append(bytes(take(8) for _ in range(cnt)).decode("utf-8"))
        elif mode == 7:
            take(8)
        else:
            raise AssertionError("unsupported mode %d" % mode)
    return "".join(out)


# 外部参考实现（quickchart，ECC M、margin 0）生成的矩阵；它会把大写/数字段
# 切成 alphanumeric 多段，因此与我们的单段 byte 编码矩阵不同，但内容必须一致。
_QR_REF_P2 = (
    "1111111010111101001101000110101111111",
    "1000001001000011101101100110101000001",
    "1011101001011100011101010001101011101",
    "1011101011000001011000010101001011101",
    "1011101011100101001100111101001011101",
    "1000001011010001000100001110101000001",
    "1111111010101010101010101010101111111",
    "0000000010011110010001010011100000000",
    "1000101110001011001110101100011111001",
    "0101110110001010101100000110101010010",
    "0110011011110000110000111001011100100",
    "0000110111001100011101010001100000110",
    "1000001100001101000111000010101000011",
    "0100100101111000111100011111010111001",
    "0101101100010101001011110001110101100",
    "1100100100111011100001010010000000100",
    "1010111010011100100110111101011111101",
    "0111100000000100001101000010101010010",
    "0001101100101111010010011111011100100",
    "1100000111010101111001010001110000110",
    "1001111000100110000110100010001000000",
    "0001010111101010101100011101000110001",
    "1100101110001001010011110001010111100",
    "0101000011110101111001010011100111100",
    "1000101010000000001111001100011111101",
    "1100100100001110100100000010101010000",
    "0010111001010010110011111001001100100",
    "0010110100101010011011010011111000100",
    "1110101011110111000010100010111110010",
    "0000000010011000111100011101100010101",
    "1111111011100011001010110000101011000",
    "1000001001011101100001010011100011100",
    "1011101011101100100101111100111110101",
    "1011101000110010001010000011001100001",
    "1011101000111011010011111100101000100",
    "1000001000101101111101010001110110110",
    "1111111011100110000110100011011000011",
)


class TestQrCode(unittest.TestCase):
    """自写 QR 编码器。"""

    def test_reference_matrix_decodes(self):
        mod = [[c == "1" for c in row] for row in _QR_REF_P2]
        payload = "http://198.51.100.9:8080/s/" + "A" * 43 + "#c=ABCD"
        self.assertEqual(_qr_decode_matrix(mod), payload)

    def test_roundtrip_across_versions(self):
        seen = set()
        for size in (10, 20, 30, 50, 80, 110, 150, 200):
            payload = ("abcdefghij" * 40)[:size] + "#c=ABCD"
            ver, _mask, mod = ds._qr_matrix(payload)
            seen.add(ver)
            self.assertEqual(_qr_decode_matrix(mod), payload, payload[:20])
        self.assertGreaterEqual(len(seen), 5, "payload 长度应覆盖多个版本")

    def test_version_info_bits(self):
        payload = "https://example.com/" + "x" * 130 + "#c=ABCD"
        ver, _mask, mod = ds._qr_matrix(payload)
        self.assertGreaterEqual(ver, 7)
        expected = ds._qr_version_bits(ver)
        size = len(mod)
        for i in range(18):
            a = size - 11 + i % 3
            b = i // 3
            self.assertEqual(bool(mod[b][a]), bool((expected >> i) & 1))
            self.assertEqual(bool(mod[a][b]), bool((expected >> i) & 1))

    def test_svg_shape(self):
        payload = "https://example.com/s/AAAA#c=ABCD"
        ver, _mask, mod = ds._qr_matrix(payload)
        dim = len(mod) + 8
        svg = ds._qr_svg(payload)
        self.assertIn('xmlns="http://www.w3.org/2000/svg"', svg)
        self.assertIn('viewBox="0 0 %d %d"' % (dim, dim), svg)
        self.assertIn('shape-rendering="crispEdges"', svg)
        self.assertIn('<rect width="100%', svg)
        self.assertTrue(svg.split("<path")[1].startswith(' d="M'))

    def test_payload_too_long_raises(self):
        with self.assertRaises(ValueError):
            ds._qr_matrix("x" * 300)


class TestZipCollect(unittest.TestCase):
    """文件夹收集的边界、去重与空目录条目（不起服务）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.join(self._tmp.name, "root")
        os.makedirs(self.root)

    def _state(self, dirs=None, files=None):
        return {"roots_real": [os.path.realpath(self.root)],
                "files": files or {},
                "dir_paths": dirs or {}}

    def test_collect_dedupes_file_and_folder(self):
        folder = os.path.join(self.root, "folder")
        os.makedirs(folder)
        path = os.path.join(folder, "a.txt")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("a")
        got = ds._zip_collect(self._state({"d1": folder}, {"k1": path}), ["k1"], ["d1"])
        self.assertEqual(got["count"], 1)
        self.assertEqual(got["files"], [os.path.realpath(path)])

    def test_collect_limits(self):
        folder = os.path.join(self.root, "folder")
        os.makedirs(folder)
        for i in range(3):
            with open(os.path.join(folder, "f%d.txt" % i), "w", encoding="utf-8") as fh:
                fh.write("x")
        st = self._state({"d1": folder})
        with mock.patch.object(ds, "_ZIP_MAX_FILES", 2):
            self.assertTrue(ds._zip_collect(st, [], ["d1"])["too_many"])
        with mock.patch.object(ds, "_ZIP_MAX_BYTES", 1):
            self.assertTrue(ds._zip_collect(st, [], ["d1"])["too_big"])
        with mock.patch.object(ds, "_ZIP_MAX_DIRS", 0):
            self.assertTrue(ds._zip_collect(st, [], ["d1"])["too_many"])

    def test_dir_arcnames_dedupe(self):
        r1 = os.path.join(self.root, "r1")
        r2 = os.path.join(self.root, "r2")
        p1 = os.path.join(r1, "empty")
        p2 = os.path.join(r2, "empty")
        for path in (p1, p2):
            os.makedirs(path)
        names = ds._zip_dir_arcnames({"roots_real": [r1, r2]}, [p1, p2], [])
        self.assertEqual(names, ["empty/", "r2/empty/"])


class TestBatch5PreviewHardening(unittest.TestCase):
    """评审  Batch 5：B64 下载头控制字符、B65 启动清扫口径。"""

    def test_download_header_has_no_control_chars(self):
        """B64：文件名含 CR/LF 时下载头不得被注入（ASCII 回退名去控制字符）。"""
        with tempfile.TemporaryDirectory() as d:
            name = "a\r\nX-Injected: 1.txt"
            with open(os.path.join(d, name), "w") as f:
                f.write("x")
            with mock.patch.object(ds, "_state_path",
                                   return_value=os.path.join(d, "st.json")):
                res = ds.serve_preview_files([d], ttl_minutes=0)
                self.assertTrue(res["success"], res)
                try:
                    key = "1-" + name
                    url = res["url"] + "dl/" + urllib.parse.quote(key, safe="")
                    resp = urllib.request.urlopen(url, timeout=5)
                    cd = resp.headers.get("Content-Disposition", "")
                finally:
                    ds.shutdown_preview()
            self.assertNotIn("\r", cd)
            self.assertNotIn("\n", cd)
            # 真正的判据：CRLF 被去掉后不会多出一个注入头
            self.assertIsNone(resp.headers.get("X-Injected"))


class TestInlineJsonScriptEscaping(unittest.TestCase):
    """B46（评审）：内联 <script> 的 JSON 必须转义 < > &。"""

    def test_escapes_html_metacharacters(self):
        out = ds._json_for_script({"n": "a</script><script>x</script>&"})
        self.assertNotIn("<", out)
        self.assertNotIn(">", out)
        self.assertNotIn("&", out)
        self.assertIn("\\u003c/script\\u003e", out)
        self.assertIn("\\u0026", out)

    def test_result_is_valid_json_after_escape(self):
        payload = {"n": "中文</script>", "k": "1-a.txt"}
        self.assertEqual(json.loads(ds._json_for_script(payload)), payload)


class TestPreviewPidIdentity(unittest.TestCase):
    """B58（评审）：杀预览 daemon 前核对身份，防 pid 复用误杀无关进程。"""

    def test_current_pid_is_not_preview_daemon(self):
        self.assertFalse(ds._pid_is_preview_daemon(os.getpid()))

    def test_unreadable_proc_falls_back_to_true(self):
        """非 Linux（无 /proc）或读取失败 → 保持原回收行为（返回 True）。"""
        with mock.patch("builtins.open", side_effect=OSError):
            self.assertTrue(ds._pid_is_preview_daemon(1234))

    def test_daemon_argv_predicate_matches_only_real_daemon(self):
        """ 收窄判据：只认「py + 入口 + daemon + 配置文件」的位置形态。

        初版按"末参数 basename 是 `.preview.json`"判，结果测试隔离出的状态文件叫
        `preview.json` 时**连自己的 daemon 都不杀**（真机教训）——故改用**位置**判据，
        并刻意不看配置文件名。
        """
        self.assertTrue(ds._is_preview_daemon_argv(
            ["/usr/bin/python3", "/home/x/peekserver.py", "daemon", "/tmp/iso/preview.json"]))
        self.assertTrue(ds._is_preview_daemon_argv(
            ["/usr/bin/python3", "-m", "peekserver", "daemon", "/tmp/x/.preview.json"]))
        # 否定集：无关程序、构建脚本里作为路径段出现的 daemon、缺参/多参、裸 daemon
        for argv in (
            ["/usr/bin/python3", "-m", "dsh", "web"],              # 无关
            ["/bin/bash", "./build.sh", "src/peekserver/daemon", "x"],   # 路径段，不在子命令位
            ["daemon"],                                            # 裸 daemon
            ["/usr/bin/python3", "peekserver.py", "daemon", "a.json", "extra"],   # 多参
            ["/usr/bin/python3", "peekserver.py", "daemon"],             # 缺配置
            ["/usr/bin/python3", "/opt/ds/ds.py", "--preview-daemon", "/tmp/c.json"],  # ds 旧形态
        ):
            self.assertFalse(ds._is_preview_daemon_argv(argv), argv)

    def test_shutdown_skips_kill_for_foreign_pid(self):
        with mock.patch.object(ds, "_read_state", return_value={"pid": 999999}), \
             mock.patch.object(ds, "_pid_is_preview_daemon", return_value=False), \
             mock.patch.object(ds.os, "kill") as kill, \
             mock.patch.object(ds, "_clear_state"):
            ds.shutdown_preview()
        kill.assert_not_called()


class TestPreviewSweep(PreviewTestBase):
    """启动清扫： 追记——清死进程/过期/未完成 spawn 残留；活跃预览不动。"""

    def test_sweep_clears_dead_pid(self):
        ds._write_state({"stage": "ready", "token": "x", "pid": 999999999,
                         "port": 1, "files": [], "expires": None})
        ds.preview_sweep()
        self.assertFalse(ds.preview_active())

    def test_sweep_kills_expired_alive(self):
        # 真实 daemon + 把过期时间改到过去 → sweep 击杀 + 清状态
        p = self._write("a.png", _png_bytes())
        ds.serve_preview_files([p], ttl_minutes=0)
        st = ds._read_state()
        st["expires"] = time.time() - 10
        ds._write_state(st)
        ds.preview_sweep()
        self.assertFalse(ds.preview_active())

    def test_sweep_keeps_active(self):
        p = self._write("a.png", _png_bytes())
        ds.serve_preview_files([p], ttl_minutes=0)
        ds.preview_sweep()
        self.assertTrue(ds.preview_active())

    def test_sweep_reaps_orphan_without_state_file(self):
        """：状态文件丢失后，孤儿 daemon 由 `sweep` 的进程扫描收掉
        （旧实现只看状态文件那一个 pid，这类进程只能等 TTL）。"""
        script = ds._script_path()
        if not script or not os.path.isdir("/proc"):
            self.skipTest("需要 /proc 与 peek 单文件入口")
        # 会收掉**本机所有** peek daemon（被测语义如此），已有别人的预览在跑就不冒险
        foreign = ds._find_preview_daemons()
        if foreign:
            self.skipTest("本机已有 %d 个 peek daemon 在跑，跳过以免误杀" % len(foreign))
        cfg = os.path.join(self._tmp.name, "orphan.json")
        ds._write_state_at(cfg, {"stage": "starting", "token": "orphan",
                                 "files": [self._write("orphan-src.png", _png_bytes())]})
        proc = subprocess.Popen([sys.executable, script, "daemon", cfg],
                                start_new_session=True, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            self.assertTrue(self._wait_state(cfg, "ready", 20),
                            "孤儿 daemon 未就绪：%s" % (ds._read_state_at(cfg),))
            self.assertIsNone(ds._read_state(), "前置：本测试的会话状态文件不存在")
            res = ds.preview_sweep()
            self.assertIn(proc.pid, res["killed"])
            self.assertEqual(res["remaining"], [])
            self.assertEqual(ds._find_preview_daemons(), [])
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=3)

    def test_sweep_clears_starting_stale(self):
        """陈旧（mtime 超出握手窗口）的 starting 残留才清扫（B65 收窄口径）。"""
        ds._write_state({"stage": "starting", "token": "x"})
        old_ts = time.time() - 3600
        os.utime(ds._state_path(), (old_ts, old_ts))
        ds.preview_sweep()
        self.assertFalse(ds.preview_active())

    def test_sweep_keeps_fresh_starting(self):
        """B65（评审）：刚写入的 starting（并发 serve 正在启动）不得被清掉，
        否则启动方轮询不到 ready、握手超时后杀掉自己刚起的 daemon。"""
        ds._write_state({"stage": "starting", "token": "x"})
        ds.preview_sweep()
        # 未被清扫（preview_active 只认 ready，故直接看状态文件是否还在）
        st = ds._read_state()
        self.assertIsNotNone(st)
        self.assertEqual(st.get("stage"), "starting")

    def test_sweep_fresh_starting_skips_orphan_kill(self):
        """新鲜 starting 期间 sweep 不得把刚 spawn 的 daemon 当孤儿杀掉。

        缺陷态（旧代码）：orphans 在判断状态的 mtime 之前就按“进程表减去 state.pid”
        算出；starting 状态还没有 pid，刚起的 daemon 会被误杀。
        """
        ds._write_state({"stage": "starting", "token": "x"})
        with mock.patch.object(ds, "_find_preview_daemons",
                               return_value=[424242]) as find:
            with mock.patch.object(ds, "_kill_daemons") as kill:
                res = ds.preview_sweep()
        self.assertEqual(res.get("orphans"), 0)
        self.assertEqual(res.get("killed"), [])
        kill.assert_not_called()
        self.assertFalse(find.called, "新鲜 starting 不应扫描孤儿 daemon")

    def test_preview_server_uses_bounded_http_server(self):
        """serve 预览也必须使用有界连接槽 server。"""
        p = self._write("a.png", _png_bytes())
        srv = ds._PreviewServer()
        try:
            srv.start([p], ttl_minutes=0)
            self.assertIsInstance(srv._httpd, ds._BoundedThreadingHTTPServer)
        finally:
            srv.close()


class TestPreviewStateUnit(PreviewTestBase):
    """状态文件读写/pid 存活等纯逻辑。"""

    def test_state_roundtrip(self):
        ds._write_state({"stage": "ready", "pid": 1, "token": "t"})
        self.assertEqual(ds._read_state()["token"], "t")
        ds._clear_state()
        self.assertIsNone(ds._read_state())

    def test_pid_alive_false(self):
        self.assertFalse(ds._pid_alive(None))
        self.assertFalse(ds._pid_alive(999999999))


class TestDisplayHostAndHostParam(unittest.TestCase):
    """：URL 显示映射（0.0.0.0 → 局域网 IP / 回退 127.0.0.1）+ host 参数。"""

    def test_specific_host_unchanged(self):
        self.assertEqual(ds._display_host("127.0.0.1"), "127.0.0.1")
        self.assertEqual(ds._display_host("10.0.1.66"), "10.0.1.66")

    def test_zero_bind_shows_lan_ip(self):
        with mock.patch.object(ds, "_detect_lan_ip", return_value="10.0.50.74"):
            self.assertEqual(ds._display_host("0.0.0.0"), "10.0.50.74")
            self.assertEqual(ds._display_host("::"), "10.0.50.74")

    def test_zero_bind_fallback_localhost(self):
        with mock.patch.object(ds, "_detect_lan_ip", return_value=None):
            self.assertEqual(ds._display_host("0.0.0.0"), "127.0.0.1")

    def test_lan_ip_falls_back_to_interface_enumeration(self):
        """：没有默认路由/外网被墙时，**必须**靠枚举网卡拿到地址。

        修前的实现只用「UDP connect 8.8.8.8 取源地址」，那种网络下返回 None →
        `--host 0.0.0.0` 打印的 URL 回退成 127.0.0.1 → 他机连不上却看着像可用。
        """
        class _NoRoute(socket.socket):
            def connect(self, *a, **k):
                raise OSError("network unreachable")
        with mock.patch.object(ds.socket, "socket", _NoRoute), \
             mock.patch.object(ds, "_iface_ips",
                               return_value=["127.0.0.1", "172.17.0.1", "10.0.50.74"]):
            self.assertEqual(ds._detect_lan_ip(), "10.0.50.74")   # 私有且非容器网段

    def test_lan_ip_prefers_private_and_rejects_unusable(self):
        """私有地址优先；回环/链路本地/组播/保留一律不算可用地址。"""
        class _NoRoute(socket.socket):
            def connect(self, *a, **k):
                raise OSError("network unreachable")
        with mock.patch.object(ds, "_usable_lan_ip", wraps=ds._usable_lan_ip) as _u:
            for ip, ok in (("127.0.0.1", False), ("127.0.1.1", False), ("169.254.1.1", False),
                           ("0.0.0.0", False), ("224.0.0.1", False), ("::1", False),
                           ("10.0.1.5", True), ("10.1.2.3", True), ("不是IP", False)):
                self.assertEqual(ds._usable_lan_ip(ip), ok, ip)
        with mock.patch.object(ds.socket, "socket", _NoRoute), \
             mock.patch.object(ds, "_iface_ips", return_value=["169.254.9.9", "10.0.0.8"]):
            self.assertEqual(ds._detect_lan_ip(), "10.0.0.8")

    def test_lan_ip_none_when_nothing_usable(self):
        class _NoRoute(socket.socket):
            def connect(self, *a, **k):
                raise OSError("network unreachable")
        with mock.patch.object(ds.socket, "socket", _NoRoute), \
             mock.patch.object(ds, "_iface_ips", return_value=["127.0.0.1"]):
            self.assertIsNone(ds._detect_lan_ip())

    def test_iface_ips_parses_ifconfig_and_never_raises(self):
        """`ifconfig -a` 解析（macOS/老 Linux 路径）；命令缺失/超时一律空串，不抛。"""
        out = ("lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384\n"
               "\tinet 127.0.0.1 netmask 0xff000000\n"
               "en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500\n"
               "\tinet 10.0.64.7 netmask 0xffffff00 broadcast 10.0.64.255\n")
        with mock.patch.object(ds, "_run_quiet", side_effect=lambda cmd: out if cmd[0] == "ifconfig" else ""):
            self.assertEqual(ds._iface_ips(), ["127.0.0.1", "10.0.64.7"])
        with mock.patch.object(ds, "_run_quiet", return_value=""):
            self.assertEqual(ds._iface_ips(), [])

    def test_detect_lan_ip_returns_local(self):
        # 真实探测不打外部包：只保证不返回 127 开头的本机地址
        ip = ds._detect_lan_ip()
        if ip is not None:
            self.assertFalse(ip.startswith("127."))

    def test_invalid_host_returns_error(self):
        res = ds.serve_preview_files(["/tmp/x.png"], host=123)
        self.assertFalse(res["success"])
        self.assertIn("无效监听地址", res["error"])


class TestSshTunnelHint(unittest.TestCase):
    """：SSH 回环预览自动生成**客户端侧** `ssh -L` 转发命令。

    三块：① `SSH_CONNECTION` 解析（取服务端字段、**不可信输入**严格校验）；
    ② 命令拼装（只在"绑回环 + 有非回环地址"时给）；③ 登录名建议值（`SUDO_USER` 优先，
    **不调 whoami**——实测 `sudo` 下 whoami 给 root，而命令要的是 SSH 登录账号）。
    """

    _ADDR = "203.0.113.9"

    def _env(self, ssh=None, user=None):
        """当前环境副本 + 覆写 SSH 相关变量（非法值也能注入，用于注入面用例）。"""
        e = {k: v for k, v in os.environ.items()
             if k not in ("SSH_CONNECTION", "SSH_TTY", "SUDO_USER", "USER", "LOGNAME")}
        if ssh is not None:
            e["SSH_CONNECTION"] = ssh
        if user is not None:
            e["SUDO_USER"] = user
        return e

    # ---- ① SSH_CONNECTION 解析 ----

    def test_server_addr_comes_from_third_field(self):
        with mock.patch.dict(os.environ, self._env("198.51.100.7 51234 203.0.113.9 22"),
                             clear=True):
            self.assertEqual(ds._ssh_connection_addr(), self._ADDR)
            self.assertEqual(ds._ssh_connection_port(), 51234)

    def test_server_addr_accepts_ipv6(self):
        with mock.patch.dict(os.environ, self._env("UNKNOWN UNKNOWN 2001:db8::7 22"),
                             clear=True):
            self.assertEqual(ds._ssh_connection_addr(), "2001:db8::7")

    def test_non_usable_server_addr_falls_back(self):
        # UNKNOWN / 回环 / 字段不足 / 非法 IP 一律 None（调用方回退网卡探测）
        for raw in ("UNKNOWN UNKNOWN UNKNOWN 22", "1.2.3.4 5 127.0.0.1 22",
                    "1.2.3.4 5 ::1 22", "1.2.3.4 5", "", "garbage"):
            with mock.patch.dict(os.environ, self._env(raw), clear=True):
                self.assertIsNone(ds._ssh_connection_addr(), raw)
        with mock.patch.dict(os.environ, self._env(None), clear=True):
            self.assertIsNone(ds._ssh_connection_addr())

    def test_usable_tunnel_addr_rejects_loopback_keeps_public(self):
        self.assertTrue(ds._usable_tunnel_addr("203.0.113.9"))
        self.assertTrue(ds._usable_tunnel_addr("10.0.0.5"))
        for bad in ("127.0.0.1", "::1", "169.254.1.1", "0.0.0.0", "not-an-ip", ""):
            self.assertFalse(ds._usable_tunnel_addr(bad), bad)

    def test_malicious_ssh_connection_cannot_inject_shell(self):
        """`SSH_CONNECTION` 是**环境注入的不可信输入**——绝不能把未校验串拼进一条
        用户会直接复制执行的命令（否则 `ssh -L ...; rm -rf ~` 这类就是命令注入）。"""
        evil = "1.2.3.4 5 '; touch /tmp/pwned; echo ' 22"
        with mock.patch.dict(os.environ, self._env(evil), clear=True):
            self.assertIsNone(ds._ssh_connection_addr())
            cmd = ds._tunnel_hint("127.0.0.1", ds._ssh_connection_addr(),
                                  ds._suggested_login_user(), 46277, "tok")
            self.assertIsNone(cmd)                          # 地址不可信 → 整条不给
            good = ds._tunnel_hint("127.0.0.1", self._ADDR, "user", 46277, "tok")
            self.assertNotIn("touch", good)
            self.assertNotIn(";", good.split("   #")[0])    # 命令体里没有分号注入

    # ---- ② 命令拼装 ----

    def test_command_uses_real_port_and_exit_on_forward_failure(self):
        cmd = ds._tunnel_hint("127.0.0.1", self._ADDR, "user", 46277)
        self.assertTrue(cmd.startswith("ssh -N -o ExitOnForwardFailure=yes "
                                       "-L 46277:localhost:46277 user@203.0.113.9"), cmd)
        # `-N` 不得配 `-f`（否则复制过去看不到任何输出，失败也无从察觉）
        self.assertNotIn(" -f", cmd)

    def test_command_skipped_when_directly_reachable_or_addr_unknown(self):
        # 直连可达（0.0.0.0 / 具体绑址）不给隧道命令——不与既有提示抢注意力
        self.assertIsNone(ds._tunnel_hint("0.0.0.0", self._ADDR, "user", 46277))
        self.assertIsNone(ds._tunnel_hint("10.0.0.7", self._ADDR, "user", 46277))
        # 没有可用地址 / 端口非法：宁可没有，也不给一条连不上的命令
        self.assertIsNone(ds._tunnel_hint("127.0.0.1", None, "user", 46277))
        self.assertIsNone(ds._tunnel_hint("127.0.0.1", "127.0.0.1", "user", 46277))
        self.assertIsNone(ds._tunnel_hint("127.0.0.1", self._ADDR, "user", None))
        self.assertIsNone(ds._tunnel_hint("127.0.0.1", self._ADDR, "user", 0))

    def test_command_includes_url_and_port_hint_but_user_may_be_blank(self):
        cmd = ds._tunnel_hint("::1", self._ADDR, None, 46277, "tok123")
        # user 未探到（None）：冒号前留空，命令仍可执行，用户补一个词
        self.assertIn("@203.0.113.9", cmd)
        self.assertIn("46277", cmd)
        self.assertNotIn("user", cmd)
        # token 在隧道里原样保留 → 命令里带上完整 URL，避免用户只抄 localhost 丢 token
        self.assertIn("http://127.0.0.1:46277/tok123/", cmd)

    def test_command_adds_sshd_port_hint_from_client_source_port(self):
        """sshd 监听端口从环境拿不到，但客户端源端口可作**提示**：
        非 22 时提醒用户自行加 `-p`。"""
        with mock.patch.dict(os.environ, self._env("198.51.100.7 51234 203.0.113.9 22"),
                             clear=True):
            cmd = ds._tunnel_hint("127.0.0.1", self._ADDR, "user", 46277)
            self.assertIn("-p", cmd)
            self.assertIn("51234", cmd)
        with mock.patch.dict(os.environ, self._env(None), clear=True):
            self.assertNotIn("-p", ds._tunnel_hint("127.0.0.1", self._ADDR, "user", 46277))

    # ---- ③ 登录名建议值 ----

    def test_sudo_user_wins_over_effective_root(self):
        """实测：`user` SSH 登入后 `sudo peek` —— whoami/getpass 都给 root，
        而命令里要的是 **SSH 登录账号** user。"""
        with mock.patch.dict(os.environ, self._env(None, user="user"), clear=True), \
             mock.patch.object(ds.getpass, "getuser", return_value="root"):
            self.assertEqual(ds._suggested_login_user(), "user")

    def test_sudo_user_ignored_under_real_root(self):
        with mock.patch.dict(os.environ, self._env(None, user="user"), clear=True), \
             mock.patch.object(ds.getpass, "getuser", return_value="root"), \
             mock.patch.object(ds.os, "getuid", return_value=0):
            self.assertEqual(ds._suggested_login_user(), "root")

    def test_login_user_falls_back_and_filters_unsafe_chars(self):
        with mock.patch.dict(os.environ, self._env(None), clear=True), \
             mock.patch.object(ds.getpass, "getuser", return_value="bob"):
            self.assertEqual(ds._suggested_login_user(), "bob")
        # shell 不安全的名字（域\账号）宁可退回 None：命令照打、冒号前留空
        with mock.patch.dict(os.environ, self._env(None), clear=True), \
             mock.patch.object(ds.getpass, "getuser", return_value="DOMAIN\\bob"):
            self.assertIsNone(ds._suggested_login_user())
        with mock.patch.dict(os.environ, self._env(None), clear=True), \
             mock.patch.object(ds.getpass, "getuser", return_value="-rf"):
            self.assertIsNone(ds._suggested_login_user())


class TestPreviewHostResolution(unittest.TestCase):
    """：host 引擎自动解析矩阵——显式 > PEEK_HOST env > SSH×私网 →
    0.0.0.0 > 127.0.0.1。需要（SSH=没有本地浏览器）× 安全（私网=暴露面仅局域网）
    两个信号同时成立才默认 0.0.0.0；探测失败/非法 IP 一律保守回环；永不抛异常。"""

    def _resolve(self, explicit=None, ssh=False, ip="10.0.1.5", env=None):
        e = {k: v for k, v in os.environ.items()
             if k not in ("PEEK_HOST", "SSH_CONNECTION", "SSH_TTY")}
        if env:
            e["PEEK_HOST"] = env
        if ssh:
            e["SSH_CONNECTION"] = "10.0.1.2 50000 10.0.1.5 22"
        with mock.patch.dict(os.environ, e, clear=True), \
             mock.patch.object(ds, "_detect_lan_ip", return_value=ip):
            return ds._resolve_preview_host(explicit)

    def test_explicit_wins_over_everything(self):
        self.assertEqual(self._resolve("0.0.0.0", ssh=True), "0.0.0.0")
        self.assertEqual(self._resolve("10.0.1.9", ssh=True, env="10.0.0.1"), "10.0.1.9")

    def test_env_pins_machine_policy(self):
        self.assertEqual(self._resolve(env="127.0.0.1", ssh=True), "127.0.0.1")
        self.assertEqual(self._resolve(env="0.0.0.0"), "0.0.0.0")

    def test_ssh_private_lan_auto_exposes(self):
        # 主场景：SSH 无头盒子 × 家庭局域网 → 0.0.0.0（手机直开，ssh -L 消失）
        self.assertEqual(self._resolve(ssh=True, ip="10.0.1.5"), "0.0.0.0")
        self.assertEqual(self._resolve(ssh=True, ip="10.1.2.3"), "0.0.0.0")

    def test_local_session_stays_loopback(self):
        # 本机有浏览器，不需要暴露——最小暴露原则（私网也不自动开）
        self.assertEqual(self._resolve(ssh=False, ip="10.0.1.5"), "127.0.0.1")

    def test_ssh_public_ip_conservative(self):
        # SSH + 公网 IP（VPS）：需要但不安全 → 回环 + ssh -L 指引由调用方输出
        # （IP 选真实公网地址——RFC 5737 文档段被 ipaddress 视为 is_private）
        self.assertEqual(self._resolve(ssh=True, ip="8.8.4.4"), "127.0.0.1")

    def test_detect_failure_conservative(self):
        self.assertEqual(self._resolve(ssh=True, ip=None), "127.0.0.1")
        self.assertEqual(self._resolve(ssh=True, ip="not-an-ip"), "127.0.0.1")

    def test_serve_uses_resolved_host_end_to_end(self):
        # 端到端：SSH×私网环境下 serve → 绑定 0.0.0.0、URL 显示局域网 IPv4
        e = {k: v for k, v in os.environ.items()
             if k not in ("PEEK_HOST", "SSH_CONNECTION", "SSH_TTY")}
        e["SSH_CONNECTION"] = "10.0.1.2 50000 10.0.1.5 22"
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        with open(os.path.join(d, "a.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
        with mock.patch.dict(os.environ, e, clear=True), \
             mock.patch.object(ds, "_detect_lan_ip", return_value="10.0.50.74"), \
             mock.patch.object(ds, "_state_path", return_value=os.path.join(d, "st.json")):
            try:
                res = ds.serve_preview_files([d], ttl_minutes=0)
                self.assertTrue(res["success"], res)
                self.assertEqual(res["host"], "0.0.0.0")
                self.assertIn("10.0.50.74", res["url"])
            finally:
                ds.shutdown_preview()  # 杀 daemon + 清状态（读同一 patch 后 _state_path）

    def test_serve_warns_when_lan_ip_undetectable(self):
        """：绑 0.0.0.0 却探测不到局域网 IP 时，**终端必须明确警告**。

        否则用户拿到的是一个 `http://127.0.0.1:...` 链接（看着正常），发出去别人打不开。
        警告只能写在 `--json` 的 hint 里等于没写——终端才是主路径。
        """
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        with open(os.path.join(d, "a.txt"), "wb") as f:
            f.write(b"x")
        with mock.patch.object(ds, "_detect_lan_ip", return_value=None), \
             mock.patch.object(ds, "_state_path", return_value=os.path.join(d, "st.json")):
            try:
                res = ds.serve_preview_files([d], ttl_minutes=0, host="0.0.0.0")
                self.assertTrue(res["success"], res)
                self.assertTrue(res["url"].startswith("http://127."), res["url"])
                self.assertIn("[WARN]", res["hint"])
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    ds.main(["serve", os.path.join(d), "--host", "0.0.0.0"])
                self.assertIn("[WARN]", err.getvalue())
                self.assertIn("127.0.0.1", out.getvalue())
            finally:
                ds.shutdown_preview()

    def test_serve_prints_tunnel_when_public_ip_guards_loopback(self):
        """ 端到端（公网机 / VPS）：SSH×公网 → 绑回环 → 连接是 127.0.0.1
        （本机浏览器打不开），故必须给出**客户端侧** `ssh -L` 命令，且地址取
        `SSH_CONNECTION` 的服务端字段（客户端刚连通过的那个，必然可达）。"""
        e = {k: v for k, v in os.environ.items()
             if k not in ("PEEK_HOST", "SSH_CONNECTION", "SSH_TTY", "SUDO_USER", "USER")}
        e["SSH_CONNECTION"] = "198.51.100.7 51234 203.0.113.9 22"
        e["SUDO_USER"] = "user"
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        with open(os.path.join(d, "a.txt"), "wb") as f:
            f.write(b"x")
        with mock.patch.dict(os.environ, e, clear=True), \
             mock.patch.object(ds, "_detect_lan_ip", return_value="8.8.4.4"), \
             mock.patch.object(ds, "_state_path", return_value=os.path.join(d, "st.json")):
            try:
                res = ds.serve_preview_files([d], ttl_minutes=0)
                self.assertTrue(res["success"], res)
                self.assertEqual(res["host"], "127.0.0.1")
                self.assertTrue(res["url"].startswith("http://127.0.0.1:"), res["url"])
                port = res["url"].split("/")[2].split(":")[1]
                self.assertIn("ssh -N -o ExitOnForwardFailure=yes -L %s:localhost:%s "
                              "user@203.0.113.9" % (port, port), res["tunnel"])
                # 地址必须取 SSH_CONNECTION 的服务端字段，而不是网卡探测值
                self.assertNotIn("8.8.4.4", res["tunnel"])
                # CLI 契约：命令走 stderr，stdout 仍只有 URL（脚本可继续解析）
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = ds.main(["serve", d, "--ttl", "0"])
                self.assertEqual(code, 0)
                # CLI 会**替换**服务（新 token/端口），故按它自己的输出断言
                cli_url = out.getvalue().strip().splitlines()[0]
                self.assertTrue(cli_url.startswith("http://127.0.0.1:"), cli_url)
                cli_port = cli_url.split("/")[2].split(":")[1]
                self.assertIn("ssh -N -o ExitOnForwardFailure=yes -L %s:localhost:%s "
                              "user@203.0.113.9" % (cli_port, cli_port), err.getvalue())
                self.assertNotIn("ssh -N", out.getvalue())
            finally:
                ds.shutdown_preview()

    def test_serve_skips_tunnel_when_directly_reachable(self):
        """局域网直连（绑 0.0.0.0 + 私网地址）不给隧道命令：URL 本身已可达，
        再给一条 ssh 命令只会分散对暴露面的注意力。"""
        e = {k: v for k, v in os.environ.items()
             if k not in ("PEEK_HOST", "SSH_CONNECTION", "SSH_TTY")}
        e["SSH_CONNECTION"] = "10.0.1.2 50000 10.0.1.5 22"
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        with open(os.path.join(d, "a.txt"), "wb") as f:
            f.write(b"x")
        with mock.patch.dict(os.environ, e, clear=True), \
             mock.patch.object(ds, "_detect_lan_ip", return_value="10.0.50.74"), \
             mock.patch.object(ds, "_state_path", return_value=os.path.join(d, "st.json")):
            try:
                res = ds.serve_preview_files([d], ttl_minutes=0)
                self.assertTrue(res["success"], res)
                self.assertEqual(res["host"], "0.0.0.0")
                self.assertIsNone(res["tunnel"])
            finally:
                ds.shutdown_preview()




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


class TestServePort(PreviewTestBase):
    """：`--port` / `PEEK_PORT` 固定监听端口 + 暴露时的安全组提醒。

    动机：云厂商安全组按端口放行，而旧版每 `serve` 一次就换一次内核临时口——规则每次失效。
    纪律：**越界/非法端口启动即报错，绝不静默退回随机**（静默换口会让安全组规则再次悄悄
    失效）；固定口被占时给可操作文案而不是裸 `Address already in use`。
    """

    def _dir_with_file(self):
        d = os.path.join(self._tmp.name, "d")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "a.txt"), "wb") as f:
            f.write(b"x")
        return d

    @staticmethod
    def _free_port():
        """借内核拿一个当前空闲的端口号（绑 0 后立即释放）——测试不写死端口号。"""
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        return port

    def test_fixed_port_binds_and_is_reported(self):
        d = self._dir_with_file()
        port = self._free_port()
        res = ds.serve_preview_files([d], ttl_minutes=0, host="127.0.0.1", port=port)
        self.assertTrue(res["success"], res)
        self.assertEqual(res["port"], port)
        self.assertTrue(res["url"].startswith("http://127.0.0.1:%d/" % port), res["url"])
        # 真能打开（不只是返回体自报）
        with self._urlopen(self._url(res)) as r:
            self.assertEqual(r.status, 200)

    def test_fixed_port_in_use_reports_actionable_error(self):
        """固定口被占：必须点明病因与下一步，不让用户面对裸 errno 去猜。

        用**非 peek 的**占用者（真 socket），避免被"替换语义"（serve 会先关掉自己的
        旧 daemon）掩盖——替换语义下的同口重启是允许的（见下一条）。
        """
        d = self._dir_with_file()
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        port = s.getsockname()[1]
        try:
            res = ds.serve_preview_files([d], ttl_minutes=0, host="127.0.0.1", port=port)
            self.assertFalse(res["success"], res)
            self.assertEqual(res.get("error_kind"), "input")
            self.assertIn("已被占用", res["error"])
            self.assertIn("--port", res["error"])
            self.assertEqual(res["error"].count("启动预览服务失败"), 0)  # CLI 层才加前缀
        finally:
            s.close()

    def test_restart_on_same_fixed_port_replaces_old_daemon(self):
        """同口重跑 = 替换语义（不是 bug）：serve 先关旧 daemon 并等它退净，再绑同口。"""
        d = self._dir_with_file()
        port = self._free_port()
        first = ds.serve_preview_files([d], ttl_minutes=0, host="127.0.0.1", port=port)
        self.assertTrue(first["success"], first)
        second = ds.serve_preview_files([d], ttl_minutes=0, host="127.0.0.1", port=port)
        self.assertTrue(second["success"], second)
        self.assertEqual(second["port"], port)

    def test_invalid_port_fails_fast_instead_of_falling_back(self):
        """越界端口**启动即报错**（不静默退回随机）——静默换口会让安全组规则悄悄失效。"""
        for bad in (70000, -1, 65536):
            with self.assertRaises(ValueError) as cm:
                ds._resolve_serve_port(bad)
            self.assertIn("无效端口", str(cm.exception))
        # 非 int（argparse 只把合法整数喂进来；这里防御直接调用方）
        self.assertRaises(ValueError, ds._resolve_serve_port, "abc")

    def test_port_precedence_and_env_fallback(self):
        # PEEK_PORT 是**导入期常量**（config.py 在 import 时读环境）——故用 patch.object
        # 钉住它，而不是 patch.dict（改 os.environ 不会回写到常量上，实测踩过）。
        self.assertEqual(ds._resolve_serve_port(12345), 12345)   # 显式最高
        self.assertEqual(ds._resolve_serve_port(0), 0)           # 0=内核分配，合法
        with mock.patch.object(ds, "PEEK_PORT", 12346):
            self.assertEqual(ds._resolve_serve_port(None), 12346)        # env 兜底
            self.assertEqual(ds._resolve_serve_port(12345), 12345)       # 显式压过 env
        with mock.patch.object(ds, "PEEK_PORT", "abc"):
            self.assertRaises(ValueError, ds._resolve_serve_port, None)  # env 写错也报错

    def test_peek_port_env_works_in_real_subprocess(self):
        """环境变量这条链路必须用**真子进程**验：`PEEK_PORT` 由 config.py 在 import 时读取。"""
        d = self._dir_with_file()
        port = self._free_port()
        env = dict(os.environ, PEEK_PORT=str(port))
        try:
            proc = subprocess.run(
                [sys.executable, ds._script_path(), "serve", d, "--ttl", "0",
                 "--host", "127.0.0.1"],
                capture_output=True, text=True, timeout=60, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn(":%d/" % port, proc.stdout)
        finally:
            ds.shutdown_preview()   # 子进程起的 daemon：本进程按 patch 后的状态文件收掉

    def test_cli_port_contract_and_sg_hint(self):
        """CLI 契约：`--port` 透传 + 绑非回环时提示安全组要放行的端口（走 stderr）。"""
        d = self._dir_with_file()
        port = self._free_port()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ds.main(["serve", d, "--ttl", "0", "--host", "0.0.0.0",
                            "--port", str(port)])
        self.assertEqual(code, 0, err.getvalue())
        self.assertIn(":%d/" % port, out.getvalue())
        self.assertIn("安全组", err.getvalue())
        self.assertIn(str(port), err.getvalue())
        # 语法错误（越界端口）走失败路径，且 stdout 不放 URL
        out2, err2 = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
            code2 = ds.main(["serve", d, "--port", "70000"])
        self.assertEqual(code2, 1)
        self.assertIn("无效端口", err2.getvalue())
        self.assertEqual(out2.getvalue(), "")

    def test_no_sg_hint_for_loopback_binding(self):
        d = self._dir_with_file()
        port = self._free_port()
        res = ds.serve_preview_files([d], ttl_minutes=0, host="127.0.0.1", port=port)
        self.assertTrue(res["success"], res)
        self.assertIsNone(res["sg_hint"])       # 回环 = 无暴露面，不提示安全组


class TestPreviewPageContract(PreviewTestBase):
    """ /：新页面契约的**服务端与静态**部分（浏览器行为见下一类）。"""

    def _serve_files(self):
        """6 个文件、大小/类型可区分：2 图 / 2 文本 / 1 网页 / 1 其他。"""
        d = os.path.join(self._tmp.name, "mix")
        os.makedirs(d, exist_ok=True)
        self._write(os.path.join("mix", "big.png"), b"\x89PNG\r\n\x1a\n" + b"x" * 400)
        self._write(os.path.join("mix", "mid.png"), b"\x89PNG\r\n\x1a\n" + b"x" * 200)
        self._write(os.path.join("mix", "note.txt"), b"hi")
        self._write(os.path.join("mix", "small.txt"), b"hello")
        self._write(os.path.join("mix", "page.html"), b"<html><body>hi</body></html>")
        self._write(os.path.join("mix", "pack.zip"), b"PK\x03\x04")
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        return res, self._urlopen(res["url"]).read().decode("utf-8")

    def test_page_has_four_zones(self):
        """四区结构（顶栏/筛选栏/内容区/浮层）都在页面上。"""
        _, page = self._serve_files()
        for marker in ('class="tb"', 'id="appbar"', 'id="sidebar"', 'id="content"',
                       'id="pager"', 'id="actionbar"', 'id="pv"', 'id="pvBody"', 'id="scrim"',
                       'id="cmdAsk"', 'id="acctBtn"', 'id="toast"'):
            self.assertIn(marker, page)

    def test_command_bar_confirm_contract(self):
        """短确认统一到命令栏 confirm 模式；确认类弹层只留同名冲突。

        缺陷态（旧模板）必失败：旧版没有 #cmdAsk/#cmdActs/#confirmOk，却有
        delOv/emptyOv/logoutOv/closeOv/pluginImportOv 等弹层和原生 confirm()。
        """
        tpl = ds._INDEX_TEMPLATE
        # 命令栏 confirm 结构：问句 + cancel/confirm，默认隐藏
        for node in ('id="cmdAsk"', 'id="cmdActs"',
                     'id="confirmCancel"', 'id="confirmOk"'):
            self.assertIn(node, tpl, "命令栏确认应含 %s" % node)
        self.assertRegex(tpl, r'<span id="cmdAsk"[^>]*\shidden></span>')
        self.assertRegex(tpl, r'<span id="cmdActs"[^>]*\shidden>')
        # 账户菜单两步确认（logout / close preview / end share；TTL 同入口），默认隐藏
        for node in ('id="acctConfirm"', 'id="acctCancel"'):
            self.assertIn(node, tpl, "账户菜单应含 %s" % node)
        self.assertRegex(tpl, r'<button[^>]*id="acctConfirm"[^>]*\shidden>')
        self.assertRegex(tpl, r'<button[^>]*id="acctCancel"[^>]*\shidden>')
        self.assertIn('acctAsk("close",$("ttl"))', tpl)          # TTL 关闭服务走同一入口
        # 插件模式命令栏隐藏 → 旧数据导入改 pane 内横幅
        for node in ('id="pluginView"', 'id="pluginBanner"', 'id="pluginBannerText"',
                     'id="pluginImportLater"', 'id="pluginImportOk"'):
            self.assertIn(node, tpl, "插件横幅应含 %s" % node)
        self.assertRegex(tpl, r'<div class="plugin-banner" id="pluginBanner"[^>]*\shidden>')
        # 已删弹层与按钮/子节点不得残留（存在即为旧模板/回退）
        gone = (
            "delOv", "emptyOv", "shareDelOv", "shareRegenOv", "shareCleanOv",
            "editDelOv", "logoutOv", "closeOv", "shareCloseOv", "pluginImportOv",
            "delOk", "emptyOk", "shareDelOk", "shareRegenOk", "shareCleanOk",
            "editDelOk", "closeOk", "logoutOk", "shareCloseOk", "pluginImportN",
            "delN", "delTitle", "delBody", "emptyN", "emptyRoots", "shareDelName",
            "shareCleanN", "editDelN", "logoutWho", "shareCloseTitle", "shareCloseBody",
        )
        for gid in gone:
            self.assertNotIn('id="%s"' % gid, tpl, "不应再有 id=%s" % gid)
        # 模板不得再用原生 confirm()（函数名 confirmAccept/cancelConfirm 不算）
        self.assertIsNone(re.search(r"\bconfirm\s*\(", tpl),
                          "模板里不得再出现原生 confirm()")
        # 真正执行确认的行为都在，且指针确认有 ~220ms 臂延迟 + 默认焦点 cancel
        self.assertIn("function startConfirm(", tpl)
        self.assertIn("function cancelConfirm(", tpl)
        self.assertIn("function confirmAccept(", tpl)
        self.assertIn("Date.now()+220", tpl)
        self.assertIn('document.activeElement===$("confirmOk")', tpl)
        self.assertIn('ck==="y"||ck==="Y"', tpl)
        # 确认条内 ←/→ 在 cancel/confirm 间移焦
        self.assertIn('ck==="ArrowLeft"', tpl)
        self.assertIn('ck==="ArrowRight"', tpl)
        self.assertIn('$("confirmCancel").focus()', tpl)
        self.assertIn('$("confirmOk").focus()', tpl)
        for mode in ("trash:", "empty:", "revoke:", "regenerate:", "clean:",
                     "delete revisions:", "unpublish:", "rotate:", "reset:", "zip:"):
            self.assertIn('mode:"%s"' % mode, tpl, "迁移后的确认应带动作名 %s" % mode)
        # 唯一保留的确认类弹层：同名冲突（四选一，不是 yes/no）
        self.assertIn('id="conflictOv"', tpl)
        self.assertIn('id="conflictAll"', tpl)
        # util pane 与手机详情抽屉保留
        for kept in ('id="shareOv"', 'id="hostingOv"', 'id="shareHistoryOv"',
                     'id="xsheet"'):
            self.assertIn(kept, tpl, " 只删确认类弹层，应保留 %s" % kept)
        # 弹窗头部只剩 conflictOv + shareHistoryOv 两个
        self.assertEqual(tpl.count('<span class="mhd-mark"'), 2)
        self.assertEqual(tpl.count('class="mx" data-close='), 2)
        self.assertIn('class="mx" data-close="conflictOv"', tpl)
        self.assertIn('class="mx" data-close="shareHistoryOv"', tpl)
        # 事件委托预算： 复用既有委托，不新增
        self.assertLessEqual(tpl.count("addEventListener"), 67)

    def test_marks_ui_removed_and_paths_present(self):
        """页面不再有抽屉/提交/marked only；新增 paths 复制入口。"""
        _, page = self._serve_files()
        for gone in ('id="drawer"', 'id="queueBtn"', 'id="submit"', 'id="qcOv"', "marked only"):
            self.assertNotIn(gone, page, "marks 退役后不应再有 %s" % gone)
        self.assertIn('id="pathsBtn"', page)
        self.assertIn("function copyPaths(", page)
        self.assertIn("function selectedPaths(", page)

    def test_move_busy_and_cancel_contract(self):
        """paste 期间有 dock 操作态与 AbortController 取消入口。"""
        _, page = self._serve_files()
        for marker in ('id="movBox"', 'id="movName"', 'id="movFill"',
                       "AbortController", "MOV.busy", "function movBegin(",
                       "function movEnd(", "signal:signal", 'id="upCancel"',
                       "function movJobStart(", "function movPoll(",
                       "function resumeMoveJob(", "peek-mov-job", "/fs/job/"):
            self.assertIn(marker, page)
        self.assertIn("if(MOV.job){movCancelJob();return;}", page)

    def test_system_paste_contract(self):
        """系统剪贴板 paste 处理器不再限于 USB；按钮在 new folder 前。"""
        _, page = self._serve_files()
        self.assertIn("function pasteFromClipboard(", page)
        self.assertIn("function _clipboardFiles(", page)
        self.assertIn("function _savePastedText(", page)
        self.assertIn("function _pastedMdName(", page)
        self.assertIn("2*1024*1024", page)
        self.assertIn("_pasteDirWritable()", page)
        self.assertIn("if(e.shiftKey)return;", page)
        self.assertLess(page.index('id="pasteBtn"'), page.index('id="newFolderBtn"'),
                        "paste 按钮应在 new folder 前")

    def test_appbar_node_set_is_constant(self):
        """/顶栏节点集恒定——不得有"有内容才出现"的条件元素。

        旧页面把 4 个条件按钮放进工具条，一显隐就右推其后节点；
        新结构把它们全部移进浮层。这里断言顶栏内**没有** `display:none` 条件节点。
        命令行恢复**顶栏下方**（底部全屏圆角会裁剪）。
        """
        tpl = ds._INDEX_TEMPLATE
        start = tpl.index('id="appbar"')
        bar = tpl[start:tpl.index("</header>", start)]
        self.assertNotIn('style="display:none"', bar)
        # 搜索/视图/排序移到 cmd / stat，仍是**静态常驻**节点，不在顶栏里按内容显隐。
        for ctl in ('id="ttl"', 'id="refresh"', 'id="theme"'):
            self.assertIn(ctl, bar, "顶栏应含常驻节点 %s" % ctl)
        for ctl in ('id="q"', 'id="viewToggle"', 'id="sort"', 'id="filterBtn"',
                    'id="sortDir"'):
            self.assertIn(ctl, tpl, "应含常驻控件 %s" % ctl)
        # 列表/网格合并为单个无边框按钮，旧的两个 id 不再存在
        self.assertFalse('id="vList"' in tpl or 'id="vGrid"' in tpl,
                         "视图切换应只剩 #viewToggle")
        cmd = tpl.index('class="cmd"')
        self.assertGreater(cmd, tpl.index("</header>"),
                           "命令行应位于顶栏之后")
        self.assertLess(cmd, tpl.index('id="sidebar"'),
                        "命令行应在主体之前")
        self.assertLess(cmd, tpl.index('id="content"'),
                        "命令行应在内容区之前")

    def test_index_injects_full_file_metadata(self):
        """/单一数据源——索引含 n/k/u/d/t/s/mt/p/dir，客户端据此渲染两视图。"""
        res, page = self._serve_files()
        m = re.search(r"window\.DS_FILES=(\[[^\n]*\]);", page)
        self.assertIsNotNone(m, "应注入 FILES 索引")
        rows = json.loads(m.group(1))
        self.assertEqual(len(rows), 6)
        one = next(r for r in rows if r["n"] == "big.png")
        for field in ("n", "k", "u", "d", "t", "s", "mt", "p", "dir"):
            self.assertIn(field, one)
        self.assertEqual(one["t"], "img")
        self.assertTrue(one["u"].startswith("/%s/f/" % res["token"]))
        self.assertTrue(one["d"].startswith("/%s/dl/" % res["token"]))
        self.assertIn("window.DS_ROOTS=", page)
        self.assertIn("window.DS_TOKEN='%s'" % res["token"], page)

    def test_noscript_fallback_lists_all_files(self):
        """无 JS 时仍能列出并打开文件（服务端渲染的兜底清单）。

        网页类走 `raw/` 命名空间（保住相对引用），其余走 `f/`；两条链接都在。
        """
        res, page = self._serve_files()
        # `<head>` 里另有一个 `<noscript><style>`（无 JS 时把滚动权交回文档），
        # 故这里按"含兜底清单 `<ul>`"挑，而不是取第一个 noscript。
        lists = [b for b in re.findall(r"<noscript>(.*?)</noscript>", page, re.S) if "<ul>" in b]
        self.assertEqual(len(lists), 1, "应恰有一个 <noscript> 兜底清单")
        ns = lists[0]
        for name in ("big.png", "note.txt", "page.html", "pack.zip"):
            self.assertIn(name, ns, "兜底清单应含 %s" % name)
        # html 走 raw/<根别名>/<根内相对路径>（层级命名空间）
        self.assertIn("/%s/raw/r1/page.html" % res["token"], ns)
        self.assertIn("/%s/f/1-big.png" % res["token"], ns)
        self.assertEqual(ns.count("下载"), 6)

    def test_no_external_resources(self):
        """零外部依赖——页面不得引用任何 http(s) 资源。"""
        _, page = self._serve_files()
        self.assertNotIn('="http', page)
        self.assertNotIn("href=\"//", page)
        self.assertNotIn("cdn", page.lower())

    def test_frontend_p2_guards_contract(self):
        """视图拖放守卫 / 插件单次握手 / 轮询降噪 / Markdown 控制字符。"""
        tpl = ds._INDEX_TEMPLATE
        drop = re.search(r"function _dropOK\(\)\{(.*?)\}", tpl, re.S)
        self.assertIsNotNone(drop)
        for view in ("HOSTING_VIEW", "EDITED_VIEW", "PLUGIN_VIEW"):
            self.assertIn("!" + view, drop.group(1))
        accept = re.search(r"function accept\(ev,pluginId\)\{(.*?)reset\(\);", tpl, re.S)
        self.assertIsNotNone(accept)
        self.assertIn("if(port)return false", accept.group(1))
        self.assertIn("SERVICE_WATCH_WARNED", tpl)
        self.assertIn(r"[\u0000-\u001F\u007F]", tpl)

    def test_server_pagination_removed(self):
        """/服务端分页与 `/p/<n>` 路由一并移除（改客户端分页）。"""
        res, page = self._serve_files()
        self.assertNotIn("/p/", page)
        for dead in ("__ITEMS__", "__NAV__", "__PAGE__", "__PAGES__", "pagination_bar"):
            self.assertNotIn(dead, page)
        self.assertFalse(hasattr(ds, "_pagination_bar"))
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self._urlopen("http://127.0.0.1:%s/%s/p/1" % (self._port(res["url"]), res["token"]))
        self.assertEqual(cm.exception.code, 404)

    def test_ttl_capsule_and_close_modal(self):
        """ / TTL 倒计时胶囊（服务端算剩余秒数）+ 点击进账户菜单两步关闭。

        旧实现点 TTL 开 #closeOv 弹层；顶栏确认统一到 #acctMenu 内的
        #acctConfirm/#acctCancel 两步（TTL 也走同一入口），不再有 #closeOv/#closeOk。
        """
        d = os.path.join(self._tmp.name, "ttl")
        os.makedirs(d, exist_ok=True)
        self._write(os.path.join("ttl", "a.png"), _png_bytes())
        res = ds.serve_preview_files([d], ttl_minutes=5)
        page = self._urlopen(res["url"]).read().decode("utf-8")
        m = re.search(r'id="ttl" data-ttl-left="(\d+)"', page)
        self.assertIsNotNone(m, "TTL 胶囊应注入剩余秒数")
        self.assertGreater(int(m.group(1)), 0)
        self.assertIn('id="acctConfirm"', page)
        self.assertIn('id="acctCancel"', page)
        self.assertIn('acctAsk("close",$("ttl"))', page)
        self.assertNotIn('id="closeOv"', page)
        self.assertNotIn('id="closeOk"', page)
        # ttl=0 → 静态文案"不自动关闭"（胶囊仍可点，用于主动关服务）
        res0 = ds.serve_preview_files([d], ttl_minutes=0)
        page0 = self._urlopen(res0["url"]).read().decode("utf-8")
        self.assertIn("不自动关闭", page0)
        self.assertIn('id="ttl" data-ttl-left="-1"', page0)

    def test_template_guards_and_delegation(self):
        """/23/40/52/64/71/72：关键守卫必须在模板里，且事件走委托。"""
        tpl = ds._INDEX_TEMPLATE
        self.assertIn("},120);", tpl)                    # 搜索防抖 ≤150ms
        self.assertIn("2097152", tpl)                    # 文本行内预览 2MiB 守卫
        self.assertIn("prefers-reduced-motion", tpl)     # 
        self.assertIn('im.loading="lazy"', tpl)          # 
        self.assertIn('im.decoding="async"', tpl)
        self.assertIn("PAGE_SIZES=[100,300,500,1000]", tpl)   # 每页循环
        self.assertIn('$("content").addEventListener("click"', tpl)   # 委托
        self.assertIn('$("content").addEventListener("change"', tpl)
        self.assertNotIn("onclick=", tpl)                # 无内联事件处理器
        # refresh 必须带 CSRF；轮询只请求签名，手动刷新强制 full
        self.assertIn('var rurl=BASE+"/refresh"+(onlyIfChanged?"":"?full=1")', tpl)
        # 轮询带 since=索引修订号；响应 rev 更旧时丢弃；上传响应更新 rev
        self.assertIn('if(onlyIfChanged&&SERVICE_REV!==null)rurl+="?since="'
                      "+encodeURIComponent(SERVICE_REV)", tpl)
        self.assertIn("j.rev<SERVICE_REV", tpl)
        self.assertIn("function noteRev(j)", tpl)
        self.assertIn("window.DS_REV=__REV__;", tpl)
        self.assertIn("document.addEventListener(\"visibilitychange\"", tpl)
        self.assertIn("window.addEventListener(\"pageshow\"", tpl)
        # 搜索框/命令输入有焦点不再暂停轮询（编辑态仍由 LBED.on 暂停）
        self.assertNotIn("var a = document.activeElement;", tpl)
        self.assertIn('fetch(rurl,{method:"POST",headers:'
                      '{"X-CSRF-Token":CSRF,"X-State-Epoch":EPOCH}})', tpl)
        self.assertIn("var EXPANDED", tpl)
        self.assertIn('setAttribute("data-tree"', tpl)
        self.assertIn('data-root-tree', tpl)           # 单根也可折叠
        # 手机命令栏输入框固定 16px（iOS 聚焦 <16px 会自动放大）；桌面仍 13px
        self.assertIn("@media (max-width:820px){ .cmd input{ font-size:16px; } }", tpl)
        self.assertIn('EXPANDED[rp]', tpl)
        self.assertIn('id="sdResizer"', tpl)            # PC 侧栏可拖宽
        self.assertIn('initSidebarWidth', tpl)
        self.assertIn('peek-side-w', tpl)
        self.assertIn('el("span","guides")', tpl)       # DIR 树引导线
        self.assertIn('.sd .frow .guides', tpl)
        self.assertIn('.sd-resizer', tpl)
        self.assertIn("(rec.sub||0)>0", tpl)          # 只看有没有子目录
        self.assertIn('" leaf"', tpl)                  # 无子目录用 leaf，别撞全局 .empty
        self.assertNotIn(".sd .frow .car.empty", tpl)
        self.assertIn(".sd .frow .car.open", tpl)
        # M5 文件管理/回收站入口与弹层
        self.assertIn('id="newFolderBtn"', tpl)
        self.assertIn('id="copyBtn"', tpl)
        self.assertIn('id="trashBtn"', tpl)
        # delOv/emptyOv 已收进命令栏 confirm，不再存在
        self.assertNotIn('id="delOv"', tpl)
        self.assertNotIn('id="emptyOv"', tpl)
        self.assertIn('startConfirm({mode:"trash:"', tpl)
        self.assertIn('startConfirm({mode:"empty:"', tpl)
        self.assertNotIn('id="retOv"', tpl)        # 保留期切换不再确认
        self.assertIn('id="retTok"', tpl)
        self.assertIn('setAttribute("data-trash"', tpl)
        self.assertIn('id="restoreBtn"', tpl)
        self.assertIn('id="emptyBtn"', tpl)
        # 应用外壳要多一个顶栏 wheel 转发（顶栏在滚动容器 .body 之外），上限 30→31
        # 新增 filterClose / sortDir / 当前行捕获监听；上限 31→36
        # M4 上传的文件选择 change 只能独立监听（click/cancel 已折进 actionbar 委托）；36→37
        # M5 的 menu/modal 确认共用一个 document click 委托；37→38
        # 保留期输入需要独立的 input 过滤监听；38→39
        # 拖放需要 dragenter/dragover/dragleave/drop 四个 document 级监听，
        # 委托预算从 39 提到 43。
        # 命令行输入失焦需要一个独立 blur 监听；44→45。
        # 筛选集入口/新增/保存/逐行删除四个监听已随  命令化移除（45→41）。
        # 手机端绿点可用性需要 matchMedia change 监听（特性检测 + 绑定各含一次）；41→43。
        # 侧栏拖拽需要 pointerdown/dblclick/resize + document 的 move/up/cancel；43→49。
        # 编辑缓冲 beforeunload 守卫新增一个独立监听（64→65）。
        self.assertLessEqual(tpl.count("addEventListener"), 67)  # resizer/sidebar + 文本预览 copy
        # 自动刷新在按钮 disabled 时排队，避免复制后丢索引
        self.assertIn("var RESCAN_PENDING=null;", tpl)
        self.assertIn("function _rescanDrain()", tpl)
        self.assertIn("height:var(--win-h);", tpl)               # 窗口固定高（不随筛选缩）
        self.assertIn("width:min(var(--win-w)", tpl)           # 终端窗口宽
        self.assertIn("html,body{ height:100%; }", tpl)
        self.assertIn("position:sticky", tpl)            # 表头吸顶
        self.assertIn("@media (hover:none)", tpl)        # 触屏不靠 hover 暴露操作
        self.assertIn("@media (max-width:820px)", tpl)   # 手机断点
        self.assertIn("if(c&&c.focus)c.focus();", tpl)   # 打开浮层移入焦点
        self.assertIn('id="pickAll"', tpl)               # 两视图通用的全选控件
        self.assertIn(".cbx{", tpl)                      # 自绘复选框
        self.assertIn("appearance:none", tpl)
        self.assertIn(":indeterminate::after", tpl)      # 半选态
        self.assertNotIn("headPick", tpl)                # 表头重复复选框已移除
        self.assertIn('id="sortDir"', tpl)               # 排序方向控件
        self.assertIn('id="filterClose"', tpl)           # 手机筛选 sheet 关闭
        self.assertIn("#actionbar{ position:static;", tpl)  # 选中条内嵌常驻
        self.assertGreaterEqual(tpl.count('type="button"'), 12)  # 原生 button

    def test_favicon_and_icon_palette_are_explicit(self):
        """favicon 换成几何化图形（不再手绘感），且**每个类型桶都显式取色**。

        背景：用户看到"文件夹/图片是蓝的、音乐/文档是灰的"而怀疑有兩套图标——实际是
        `video/audio/txt` **没有颜色规则、落到默认灰**。这里钉住"每个桶都有规则"。
        """
        tpl = ds._INDEX_TEMPLATE
        self.assertIn('rel="icon"', tpl)                 # 浏览器标签页图标
        self.assertIn("data:image/svg+xml", tpl)         # 内联、零外链
        for cls in (".ticon.t-img", ".ticon.t-video", ".ticon.t-audio",
                    ".ticon.t-html", ".ticon.t-txt", ".ticon.t-disk", ".ticon.t-other"):
            self.assertIn(cls, tpl, "%s 应有显式配色（否则又回落到默认灰）" % cls)
        for tok in ("--color-info", "--color-violet", "--color-orange",
                    "--color-text-secondary", "--color-text-tertiary"):
            self.assertIn(tok, tpl, "类型桶配色应取 token：%s" % tok)
        self.assertIn(".ficon{ color: var(--color-warning); }", tpl)  # 目录主色

    def test_brand_leaf_and_favicon_follow_accent(self):
        """品牌标记换成 TinyVectors 叶片；顶栏/登录页同一条 path，favicon 跟随主题/accent。

        许可：叶片不是原创（来源 TinyVectors.com），README/模板必须保留出处；这里钉住
        几何、16px、accent 取色、运行时从页面 path 读几何与无 JS fallback。
        """
        tpl = ds._INDEX_TEMPLATE
        login = ds._LOGIN_TEMPLATE
        paths = []
        for page, cls in ((tpl, "logo"), (login, "login-logo")):
            self.assertIn('class="%s"' % cls, page)
            self.assertIn('class="%s" viewBox="249 40 500 920" width="16" height="16"' % cls, page)
            self.assertIn('data-brand="leaf"', page)
            self.assertNotIn('class="folder"', page)
            self.assertNotIn('class="gap"', page)
            self.assertNotIn('class="file"', page)
            self.assertNotIn('x="10" y="22" width="44" height="32"', page)
            m = re.search(r'<path[^>]*data-brand="leaf"[^>]*\sd="([^"]+)"', page)
            self.assertTrue(m, "叶片 path 必须在模板里")
            paths.append(m.group(1))
            self.assertIn("tinyvectors.com", page)   # 出处
        self.assertEqual(paths[0], paths[1])         # 两页同一 path，防漂移
        self.assertTrue(paths[0].startswith("M462.2 942.6"))
        for page in (tpl, login):
            self.assertIn('id="brandIcon"', page)
            self.assertIn('href="data:image/svg+xml,', page)
            self.assertIn("M462.2", page)            # 无 JS fallback 也含同一 path
            self.assertNotIn("%237ee787", page)      # 不写死绿色
            self.assertIn("function syncBrandFavicon(", page)
            self.assertIn('tok("--color-accent"', page)
            self.assertIn('tok("--color-surface"', page)
            self.assertNotIn('tok("--color-border"', page)
            self.assertIn("getBBox", page)
            self.assertIn(".logo path", page)
            self.assertIn("x='6' y='6' width='52' height='52'", page)
            self.assertIn("syncBrandFavicon();", page)
        self.assertNotIn("--color-brand-folder", tpl)
        self.assertIn("fill: var(--color-accent)", tpl)
        self.assertIn(".tb .logo{ width:16px; height:16px", tpl)
        self.assertIn(".login-logo{width:16px; height:16px", login)
        self.assertIn("fill:var(--color-accent)", login)
        self.assertIn("if(j.accent){", tpl)
        self.assertIn("dataset.accent=j.accent;", tpl)

    def test_brand_favicon_fallback_is_derived_from_inline_path(self):
        """无 JS fallback 必须由模板内联 path 派生，不能再手写一份几何/颜色。"""
        for page in (ds._INDEX_TEMPLATE, ds._LOGIN_TEMPLATE):
            self.assertNotIn("__BRAND_FAVICON__", page)
            m = re.search(r'href="data:image/svg\+xml,([^"]+)"', page)
            self.assertTrue(m, "favicon 必须是内联 data URI")
            uri = urllib.parse.unquote(m.group(1))
            self.assertIn("<path fill='#2d7d4f'", uri)
            self.assertIn("M462.2", uri)
            self.assertIn("viewBox='249 40 500 920'", uri)
            self.assertNotIn("stroke=", uri)
            self.assertIn("x='6' y='6' width='52' height='52'", uri)

    def test_actionbar_keeps_list_actions_in_preview(self):
        """预览打开时底栏仍显示列表操作；预览图标留在 `.pvfoot`。

         三栏后桌面预览仍显示列表，但 `renderActionBar()` 还按 “预览替换
        列表”逻辑：PV_VIEW 时隐藏 selBox/全部文件按钮并提前 return，底栏变空。这里钉住
        PV_VIEW 分支不隐藏 selBox、不 return，且后续列表分支仍在。
        """
        tpl = ds._INDEX_TEMPLATE
        start = tpl.index("function renderActionBar(){")
        end = tpl.index("function syncButtonSeps(", start)
        body = tpl[start:end]
        pv_start = body.index("if(PV_VIEW){")
        pv_end = body.index("\n  }", pv_start)
        pv_block = body[pv_start:pv_end]
        self.assertIn('$("pvActs").hidden=false', pv_block)
        self.assertIn('$("pvInfo").hidden=false', pv_block)
        self.assertNotIn('$("selBox").hidden=true', pv_block)
        self.assertNotIn("return;", pv_block)
        self.assertIn('if(UP.busy){$("upCancel").hidden=false;return;}\n  $("selBox").hidden=false;', body)
        self.assertIn('$("pathsBtn").hidden=USB_VIEW||!n', body)
        self.assertIn('$("copyBtn").hidden=false;$("cutBtn").hidden=false', body)

    def test_lightbox_iframe_backdrop_contract(self):
        """ / 网页预览的圆角白边——白底必须挪进文档内部，且只在页面没写背景时注入。

        静态守卫三件事：iframe 与圆角容器都不得自带白底（任何被圆角裁的白层都会在抗锯齿处
        混出亮边）；有 `_sbBackdrop` 这个"只在页面无背景时注入"的兜底；且只在灯箱 iframe 调用。
        """
        tpl = ds._INDEX_TEMPLATE
        for needle, why in (
                ("#pvBody iframe.view{", "iframe 样式应在"),
                ("background:transparent", "iframe 不得自带底色（白底由文档内部兜底）"),
                ("#pvBody{", "预览正文容器应带内边距，iframe 不贴圆角"),
                ('id="peek-bd"', "应有文档内部白底兜底"),
                ("_sbBackdrop(fr.contentDocument)", "只在灯箱 iframe 调用兜底"),
                ("has(d.documentElement)||has(d.body)", "页面自带背景则不插手"),
                ('el("div","view viewwrap")', "容器应复用 .view")):
            self.assertTrue(needle in tpl, "%s：%s" % (why, needle))

    def test_lightbox_fit_and_size_contract(self):
        """ / 图片适应窗口（不裁切、不放大、不出滚动条）+ 舞台尺寸 + 手机全屏。

        竖向图片的根因（真机 + headless 复现）：#pvBody 原为 `display:grid`，grid 隐式行高
        `auto` 让 `max-height:100%` 失去确定参照，只剩 max-width 生效 → 高度溢出并出滚动条。
        改为 flex 后百分比 max-height 可解析；图片仍保留 max-width/max-height（不放大）。
        """
        tpl = ds._INDEX_TEMPLATE
        self.assertIn(
            "#pvBody{ flex:1; min-height:0; min-width:0; overflow:auto; padding:0; "
            "display:flex; align-items:center; justify-content:center;", tpl)
        self.assertNotIn("#pv.editing{ outline: var(--focus-ring) solid var(--color-accent);", tpl)
        self.assertIn(".pvh-mode{ color: var(--color-text-tertiary); font-size: var(--text-xs);", tpl)
        self.assertIn("#pvBody .view{ max-width:100%; max-height:100%; }", tpl)
        # 预览是 .mn 的内容视图，不再有浮层面板/独立尺寸 token
        self.assertIn(".pv{ display:none; flex:1; min-height:0;", tpl)
        self.assertIn(".mn.pv-mode .pv{ display:flex; flex-direction:column; }", tpl)
        self.assertNotIn("--lb-w:", tpl)

    def test_preview_scrollbar_injection_contract(self):
        """ / 预览形态（灯箱 iframe 内的用户文档 / 单文件页）也要注入滚动条样式。

        静态守卫三件事：模板里带注入器、单文件覆盖层带同一份、注入前有"尊重页面自带样式"的让位判断。
        """
        tpl = ds._INDEX_TEMPLATE
        ov = ds._SINGLE_OVERLAY
        for t, name in ((tpl, "_INDEX_TEMPLATE"), (ov, "_SINGLE_OVERLAY")):
            self.assertTrue('id="peek-sb"' in t, "%s 应注入 id=peek-sb 的样式" % name)
            self.assertTrue(":root{scrollbar-width:thin" in t, "%s 应带同款滚动条 CSS" % name)
            self.assertTrue("_sbFit" in t, "%s 注入前应判断页面是否自带滚动条样式" % name)
            self.assertTrue("scrollbar-color" in t)
        self.assertTrue("_sbInject(fr.contentDocument)" in tpl, "灯箱 iframe 应注入")
        self.assertTrue("_sbInject(document)" in ov, "单文件页应注入自身")
        self.assertTrue("__SB_CSS__" not in tpl, "占位符必须已被替换")
        self.assertTrue("__SB_JS__" not in ov, "占位符必须已被替换")

    def test_mobile_layout_contract(self):
        """ /、手机适配的关键结构必须在模板里（静态守卫，缺依赖也能跑）。"""
        tpl = ds._INDEX_TEMPLATE
        for needle, why in (
                ("@media (max-width:820px)", "手机断点"),
                (".sd.sheet", "侧栏变筛选 sheet"),
                ("#content table.filelist thead th.c-size{ display:none; }", "手机隐藏大小列"),
                ("inset:calc((var(--cbx-hit) - var(--cbx-size)) / -2)", "复选框命中区 ≥36"),
                ('id="xsheet"', "详情抽屉"),
                ('data-close="xsheet"', "抽屉关闭走既有委托"),
                (".sd.sheet .sdhead .x", "sheet 关闭按钮"),
                (".pvh-facts #lbMeta{ display:none; }", "手机预览头只留文件名/序号/新窗口"),
                ('id="filterBtn"', "手机筛选入口"),
                ('id="filterClose"', "sheet 关闭入口")):
            self.assertTrue(needle in tpl, "%s：%s" % (why, needle))
        # 侧栏按钮在顶栏最右（theme 之后）；返回 ↰ 用新图标
        start = tpl.index('id="appbar"')
        self.assertIn('id="filterBtn"', tpl[start:tpl.index('</header>', start)])
        self.assertLess(tpl.index('id="refresh"'), tpl.index('id="theme"'))
        self.assertLess(tpl.index('id="theme"'), tpl.index('id="filterBtn"'))
        self.assertIn('data-icon="panel"', tpl)
        self.assertIn("panel-bottom", tpl)
        self.assertIn("up-level", tpl)

    def test_scrollbar_style_is_themed(self):
        """滚动条自绘细圆角 + **悬停才显形**，颜色取主题变量。

        背景： 把滚动容器收进卡片后，默认滚动条暴露在卡片右缘，与这套自绘控件割裂。
         先做"常显细圆角"， 依用户真机对比改为**悬停显形**；触屏没有 hover，
        故 `@media (hover:none)` 必须退回常显（同 「不得只在 hover 下暴露唯一操作」）。
        """
        tpl = ds._INDEX_TEMPLATE
        # 一律 assertTrue(needle in tpl)：assertIn 失败时会把整个模板打进报告（实测刷屏）
        for needle, why in (
                ("scrollbar-width:thin", "标准属性（Firefox/Chrome）"),
                ("scrollbar-color:transparent transparent", "默认隐形"),
                ("#pvBody .md:hover", "Markdown 滚动区悬停显形"),
                ("#pvBody .md pre:hover", "Markdown 代码块滚动条"),
                ("#pvBody .md .md-table:hover", "Markdown 表格滚动条"),
                ("::-webkit-scrollbar{ width:12px", "自绘（WebKit/Blink）"),
                ("border-radius:999px", "圆角胶囊"),
                ("#content:hover::-webkit-scrollbar-thumb", "悬停显形（thumb）"),
                ("@media (hover:none){", "触屏常显兜底"),
                ("scrollbar-color: color-mix(in srgb, var(--color-text-tertiary)", "取主题 token")):
            self.assertTrue(needle in tpl, "%s：%s" % (why, needle))
        for sel in ("#content", "#sidebar", "#pvBody pre.txt", "#pvBody .lb-ta",
                    "#pvBody .md", "#pvBody .md pre", "#pvBody .md .md-table"):
            self.assertTrue(sel + "::-webkit-scrollbar-thumb" in tpl, "%s 应同一套滚动条" % sel)
        self.assertTrue("scrollbar-color:#" not in tpl, "不得硬编码滚动条色值")

    def test_bidi_isolation_for_left_truncation(self):
        """`direction:rtl` 左截断的值必须用 `<bdi>` 隔离（否则 "37.1 KB" 会被
        bidi 重排成 "KB 37.1"——设计稿阶段实证的缺陷）。"""
        tpl = ds._INDEX_TEMPLATE
        self.assertIn("direction:rtl", tpl)
        self.assertIn("unicode-bidi:isolate", tpl)
        self.assertGreaterEqual(tpl.count('el("bdi"'), 5)   # 值一律经 <bdi> 隔离后插入

    def test_terminal_window_and_inline_actionbar(self):
        """终端窗口 1080×88vh；底部选中条改为**内嵌常驻**（不再浮动/按视口居中）。
        浮动条居中契约随之。"""
        tpl = ds._INDEX_TEMPLATE
        self.assertIn("height:var(--win-h);", tpl)
        self.assertIn("width:min(var(--win-w)", tpl)
        self.assertIn("@media (min-width:1920px)", tpl)   # 大屏满宽
        self.assertIn(".win{ width:100%; }", tpl)
        self.assertIn("#actionbar{ position:static;", tpl)
        self.assertIn('class="ft" id="actionbar"', tpl)
        self.assertIn('$("pathsBtn").disabled=USB_VIEW||!n', tpl)
        # type/size/modified 的表头与值都居中（C；NAME 左）
        self.assertIn("td.c-type{ color: var(--color-text-secondary); font-size: var(--text-xs); text-align:var(--align-num); }", tpl)

    def test_dock_buttons_use_no_static_accent(self):
        """dock 不出现静态 accent 边框；英文文本按钮统一 pvtog 文本样式。

        回归点是 `.b p` 让 dock 变成一排常亮绿按钮； 进一步按 pvtog
        去框、去底、加虚线底边，但保留文字色阶与当前字号，primary 只保留 accent 文字。
        """
        tpl = ds._INDEX_TEMPLATE
        start = tpl.index('<div class="ft" id="actionbar"')
        end = tpl.index('<aside class="pv-pane"', start)  # dock 后是预览/工具 pane
        dock = tpl[start:end]
        self.assertNotIn('class="b p"', dock)
        self.assertNotIn('class="xb p"', dock)
        for bid in ("newFolderBtn", "newFileBtn", "uploadBtn", "restoreBtn", "zipDl"):
            self.assertIn('class="b" id="%s"' % bid, dock)
        self.assertIn('class="b q" id="clearSel"', dock)      # quiet 档仍在
        # primary 仍保留给命令栏确认与手机 sheet 主动作
        # 旧弹层的 logoutOk 随弹层删除，primary 改由命令栏 #confirmOk 承接
        self.assertIn('class="b p" id="confirmOk"', tpl)
        self.assertIn('class="xb p" id="xopen"', tpl)
        self.assertIn(".b.p{ color: var(--color-accent);", tpl)
        # pvtog 形状：无框/无底/无圆角/padding 0/虚线底边；字号仍是 text-sm
        self.assertIn(".b{\n  border:0;\n  border-bottom: var(--border-w) dotted currentColor;\n"
                      "  background:none;", tpl)
        self.assertIn("padding:0;\n  font-size: var(--text-sm);", tpl)
        self.assertIn(".b:hover:not(:disabled){ color: var(--color-accent);", tpl)
        self.assertIn(".xsheet .xb{ border:0; border-bottom: var(--border-w) dotted currentColor;",
                      tpl)
        self.assertIn("function syncButtonSeps(root)", tpl)
        self.assertIn('sep.textContent="·"', tpl)
        # 中点扩到弹层 / 手机抽屉 / 历史行 / hosting footer / 预览头；
        # 判据覆盖链接、display 显隐与文本按钮（纯图标跳过）
        self.assertIn(".ft .sp .sep, .smft .sp .sep, .modal .mft .sep, .xacts .sep, "
                      ".histrow .acts .sep, .pvh-facts .sep{", tpl)
        self.assertIn('watchButtonSeps(document.querySelector("#actionbar > .sp:not(.pvacts)"))',
                      tpl)
        self.assertIn('document.querySelectorAll(".smft .sp")', tpl)
        self.assertIn('watchButtonSeps(document.querySelector(".pvh-facts"))', tpl)
        self.assertIn('watchButtonSeps($("xacts"))', tpl)
        self.assertIn('document.querySelectorAll(".modal .mft")', tpl)
        self.assertIn('n.tagName==="A"', tpl)
        self.assertIn('(n.textContent||"").trim()!==""', tpl)
        self.assertIn('attributeFilter:["hidden","style"]', tpl)
        self.assertIn("syncButtonSeps(acts);", tpl)

    def test_lightbox_text_source_and_edit_contract(self):
        """HTML/SVG 默认沙箱渲染；edit 即源码；编辑态冻结导航。"""
        tpl = ds._INDEX_TEMPLATE
        self.assertIn('id="lbEdit"', tpl)
        self.assertIn("edit:'<path", tpl)
        self.assertIn("function _lbTextual", tpl)
        self.assertIn("function _lbSave", tpl)
        self.assertIn("function _lbPvUrl", tpl)
        self.assertIn("function _lbFetchSourceForEdit", tpl)
        self.assertIn('fr.setAttribute("sandbox","allow-scripts")', tpl)
        self.assertIn('post("/fs/write"', tpl)
        self.assertIn('id="pvDirty"', tpl)
        self.assertIn('id="pvDiscard"', tpl)
        self.assertIn('id="pvSave"', tpl)
        self.assertIn("lb-ed", tpl)
        self.assertIn("lb-ta", tpl)
        # pv 分支先于源码/普通 img/iframe；HTML/SVG 仍不是直接下载
        self.assertIn("if(_dlx&&_dlx.dl&&!_dlx.tx)", tpl)
        self.assertIn('if(pv&&x.t==="html")', tpl)
        self.assertLess(tpl.index('if(pv&&x.t==="html")'), tpl.index("if(_lbTextual(x))"))
        self.assertIn('typeName(x.t)+((x.tx&&!x.pv)?" · 源码":"")', tpl)
        # 预览是 .mn 内嵌视图；编辑态冻结导航/下载/新窗口而不是隐藏
        self.assertIn("var PV_VIEW=false;", tpl)
        self.assertIn('id="pvBody"', tpl)
        self.assertIn('id="pvActs"', tpl)
        self.assertIn('id="pvHead"', tpl)
        self.assertIn("_pvFreeze(true)", tpl)
        self.assertIn("_pvFreeze(false)", tpl)
        self.assertIn("function _pvCanLeave", tpl)
        self.assertIn("先保存或退出编辑", tpl)
        # 编辑 textarea 无边框；去掉整框 accent outline，改 header editing 标签
        self.assertIn("#pvBody .lb-ta{ flex:1; min-height:0; width:100%; resize:none; box-sizing:border-box; border:0;", tpl)
        self.assertIn('$("pv").classList.add("editing")', tpl)
        self.assertIn('$("pv").classList.remove("editing")', tpl)
        self.assertIn('id="pvhMode"', tpl)
        self.assertIn('$("pvhMode").hidden=false', tpl)
        self.assertIn('$("pvhMode").hidden=true', tpl)
        self.assertIn("function _lbEditDirty", tpl)
        # 编辑态源码行号 gutter（PC、wrap=off、滚动同步）
        self.assertIn("function _lbEditApplyLines", tpl)
        self.assertIn("function _lbLnRefresh", tpl)
        self.assertIn('ta.setAttribute("wrap","off")', tpl)
        # gutter 自身滚动同步（不能对整块做 translateY，否则滚动后盒子移出视口）
        self.assertIn("pre.scrollTop=ta.scrollTop", tpl)
        self.assertNotIn('pre.style.transform="translateY("', tpl)
        self.assertIn("#pvBody .lb-ed.has-ln{ flex-direction:row;", tpl)
        self.assertIn("#pvBody .lb-ln{", tpl)
        # 冻结态浅色、无 hover 高亮、有过渡
        self.assertIn(".pvi:disabled", tpl)
        self.assertIn(".pvi:hover:not(:disabled):not([aria-disabled=\"true\"])", tpl)
        self.assertIn("transition: color var(--dur-fast)", tpl)
        self.assertIn('b.setAttribute("data-icon",on?"eye":"edit")', tpl)

    def test_preview_reflow_fullscreen_task_contract(self):
        """.txt reflow、任务勾选写盘与预览全屏的静态契约。"""
        tpl = ds._INDEX_TEMPLATE
        for key in ('id="lbReflow"', 'id="lbFull"', 'function _reflowText',
                    'function _reflowProse', 'function _mdTaskOffsets',
                    'function _mdWireTasks', 'function _lbTaskSave',
                    'function _pvFullSet', 'html.pv-full .tb',
                    '#pvBody .md .md-task:not(:disabled)'):
            self.assertIn(key, tpl)
        self.assertIn('lsGet("peek-reflow")', tpl)
        self.assertNotIn("requestFullscreen", tpl)   # CSS 全屏，不用 Fullscreen API
        # 预览头文件名可改名入口
        self.assertIn('.pvh-name #lbCap.rn{ cursor:pointer; text-decoration: underline dotted', tpl)
        self.assertIn('html.pv-full .pvh-name #lbCap.rn{ text-decoration:none;', tpl)
        self.assertIn('if(t.id==="lbCap")', tpl)
        self.assertIn('startCmd("rename",{file:nx.k})', tpl)
        self.assertIn('if(target&&target.file)', tpl)

    def test_drag_drop_upload_contract(self):
        """整页拖放；文件夹递归枚举，plan/dirs/path 上传。"""
        tpl = ds._INDEX_TEMPLATE
        self.assertIn('id="dropZone"', tpl)
        self.assertIn("function _serveDrop", tpl)
        self.assertIn("function folderStart", tpl)
        self.assertIn('document.addEventListener("drop"', tpl)
        self.assertIn("folderStart(items,dirs)", tpl)
        self.assertNotIn("文件夹上传暂不支持", tpl)
        self.assertIn("/upload/plan", tpl)
        self.assertIn("/upload/dirs", tpl)
        self.assertIn("&path=", tpl)
        self.assertIn("回收站视图不能上传", tpl)
        self.assertIn(".dropzone", tpl)
        # 同名冲突弹层与策略参数
        self.assertIn('id="conflictOv"', tpl)
        self.assertIn('data-conflict="rename"', tpl)
        self.assertIn("on_conflict=", tpl)
        self.assertIn("_askConflict", tpl)
        # token 勾选框 + 短文案 + 触屏兜底提示
        self.assertIn('class="cbx" id="conflictAll"', tpl)
        self.assertIn("应用到全部", tpl)
        self.assertIn("覆盖旧文件；旧文件移到回收站", tpl)
        self.assertIn("conflict-hint", tpl)
        self.assertNotIn("选择处理方式", tpl)

    def test_window_title_header_and_controls(self):
        """平铺顶栏（品牌+作用域+图标）；无窗口点/缩放；登出/关闭走菜单两步。"""
        tpl = ds._INDEX_TEMPLATE
        self.assertIn("<title>__PAGE_TITLE__</title>", tpl)
        self.assertIn('class="path" title="__SCOPE_ROOTS__"', tpl)
        self.assertIn('class="brand"', tpl)
        self.assertIn('class="logo"', tpl)
        self.assertIn("thead th.c-time{ text-align:var(--align-num); }", tpl)          # 表头居中
        self.assertIn("td.c-type{ color: var(--color-text-secondary); font-size: var(--text-xs); text-align:var(--align-num); }", tpl)
        self.assertIn('id="acctBtn"', tpl)
        self.assertIn('id="acctMenu"', tpl)
        self.assertIn('id="acctAction"', tpl)
        self.assertIn('data-icon="close"', tpl)
        self.assertNotIn('id="winZoom"', tpl)
        self.assertNotIn('peek-zoom', tpl)
        self.assertNotIn('function syncZoom()', tpl)
        # 顶栏确认改 #acctMenu 内两步（logout / close preview / end share），
        # 旧 closeOv/logoutOv 弹层已删除。
        self.assertNotIn('id="closeOv"', tpl)
        self.assertNotIn('id="logoutOv"', tpl)
        self.assertIn('id="acctConfirm"', tpl)
        self.assertIn('id="acctCancel"', tpl)
        self.assertIn('acctAsk(SERVICE?"logout":"close",$("acctBtn"))', tpl)
        self.assertIn("function acctRun(", tpl)
        # 服务模式由品牌菜单承接退出登录；顶栏不再有 logout/X 按钮，只留隐藏表单带 CSRF
        self.assertIn('id="logoutForm"', tpl)
        self.assertNotIn('id="logout"', tpl)
        # 全视口平铺壳，不再有窗口边框/阴影/缩放
        self.assertIn('.app{ display:block; padding:0; background: var(--color-canvas); }', tpl)
        self.assertIn('width:100%; height:100vh; height:100dvh;', tpl)
        self.assertIn('.tb .brand{', tpl)
        # 主壳顶栏整行文字用同一 compensation 上移 1.5px；图标/行高不动
        self.assertIn("--topbar-text-shift: -1.5px;", tpl)
        self.assertIn(".tb .brand b,\n.tb .brand .caret,\n.tb .path,\n.tb .ttl{"
                      " position:relative; top:var(--topbar-text-shift); }", tpl)
        self.assertIn('id="pvResizer"', tpl)
        # 复选框仍手绘、无字体字形
        self.assertNotIn('content:"✓"', tpl)
        self.assertIn("center/var(--cbx-dash-w) var(--cbx-dash-h) no-repeat", tpl)  # 半选横条背景居中
        self.assertIn("mask:url(\"data:image/svg+xml", tpl)  # 勾用 SVG mask
        self.assertIn("center/var(--cbx-mark) var(--cbx-mark) no-repeat", tpl)
        self.assertNotIn("tr.cur-row .cbx:checked", tpl)  # 当前行不再用透明 tint 勾

    def test_icon_set_inline_svg(self):
        """内联 SVG 图标（UI + 文件类型），无字体字形。"""
        tpl = ds._INDEX_TEMPLATE
        # ICONS 是 JS 对象字面量，重复 key 会静默覆盖（曾让三横顶掉面板 icon）
        blk = tpl[tpl.index("var ICONS={") + len("var ICONS={"):]
        blk = blk[:blk.index("};")]
        keys = re.findall(r'^\s*"?([a-z-]+)"?\s*:', blk, re.M)
        self.assertEqual(len(keys), len(set(keys)), "ICONS 存在重复 key：%s" % keys)
        self.assertEqual(len(keys), 33, "ICONS 应为 33 个")
        for name in ("refresh", "theme", "edit", "eye", "eye-off", "panel", "panel-bottom",
                     "up-level", "arrow-up", "arrow-down",
                     "list", "grid", "expand", "enter", "chevron-left", "chevron-right", "close",
                     "external", "download", "copy", "folder", "img", "txt", "html", "video", "audio",
                     "disk", "other", "wastebasket", "link", "hosting", "edited", "plugins"):
            key = '"%s":' % name if "-" in name else name + ":"
            self.assertIn(key, tpl)
        self.assertIn("function svgIcon(", tpl)
        self.assertIn('stroke-width="1.7"', tpl)
        self.assertIn("function paintIcons(", tpl)
        self.assertIn("data-icon=", tpl)
        # copy = 当前双页 + 前页 T，避免与“复制文件”混淆
        self.assertIn('M11 13h5M13.5 13v4', tpl)
        # SYSTEM 行不再接 16px 图标，只留与 DIR 叶子一致的 3px 暗点
        self.assertNotIn("SYS_ICON", tpl)
        self.assertNotIn('el("span","sico")', tpl)
        self.assertNotIn(".sd .frow .sico{", tpl)
        self.assertIn('row.classList.add("sys")', tpl)
        self.assertIn(".sd .frow.sys .dot{ display:none; }", tpl)
        # refresh 的视觉 bbox 中心回到 (12,12)——圆弧与箭头整体下移 1 单位
        self.assertIn('M20 12a8 8 0 1 1-2.34-5.66', tpl)
        self.assertIn('M20 5v5h-5', tpl)
        # theme 改为线稿对比圆（唯一实心图标取消）；顶栏图标去框、间距 4px
        self.assertIn('M12 4v16', tpl)
        self.assertNotIn('fill="currentColor"', tpl)
        self.assertIn(".tb .icon + .icon{ margin-left: calc(var(--space-1) - var(--space-3)); }", tpl)
        self.assertIn("border: var(--border-w) solid transparent;\n  background: transparent;", tpl)
        # 原生 button 默认 padding 1px 6px 会把 16px 图标推右 3px，图标按钮必须清零
        self.assertIn("width:var(--icon-btn); height:var(--icon-btn); display:grid; place-items:center;\n  padding:0;", tpl)
        self.assertIn(".x{ display:grid; place-items:center; padding:0; }", tpl)
        for glyph in (">↻<", ">◐<", ">☰<", ">≡<", ">▦<", ">⤢<", ">‹<", ">›<", ">↗<"):
            self.assertNotIn(glyph, tpl)
        self.assertIn('svgIcon("up-level",16)', tpl)   # 返回上一层 ↰
        # 分页箭头改为文本 < >；chevron-left 仍用于预览头（16）与 DIR 树（12）
        self.assertIn('el("button","pg prev","<")', tpl)
        self.assertIn('svgIcon("enter",14)', tpl)

    def test_design_tokens_cover_controls(self):
        """组件/尺寸 token 已定义并被使用；断点占位已替换；C 对齐走 token。"""
        tpl = ds._INDEX_TEMPLATE
        for tok in ("--win-w: 1440px", "--win-h: 88vh",
                    "--cbx-size: 14px", "--cbx-hit: 32px", "--cbx-mark: 10px",
                    "--cbx-dash-w: 8px", "--cbx-dash-h: 1.5px", "--hit: 32px",
                    "--align-num: center", "--col-type: 60px", "--pv-ctl: 30px",
                    "--pv-w: clamp(420px, 48vw, 920px)", "--pv-resizer-w: 6px",
                    "--control-sm: 22px", "--icon-btn: 24px", "--focus-ring: 2px",
                    "--z-toast: 1001"):
            self.assertIn(tok, tpl)
        self.assertIn("width:min(var(--win-w), 100%)", tpl)
        self.assertIn("height:var(--win-h);", tpl)
        self.assertIn("text-align:var(--align-num)", tpl)
        self.assertIn(".modal .mhd-mark{ width:6px; height:6px;", tpl)
        self.assertIn(".modal .mx{", tpl)
        self.assertIn("center/var(--cbx-mark) var(--cbx-mark)", tpl)
        self.assertIn("center/var(--cbx-dash-w) var(--cbx-dash-h)", tpl)
        self.assertIn("@media (max-width:820px)", tpl)
        self.assertNotIn("__BP_", tpl)

    def test_empty_state_and_pager_hidden_rule(self):
        """/无匹配时的空态 + 清除入口，且**不显示分页条**。"""
        tpl = ds._INDEX_TEMPLATE
        self.assertIn("no matching files", tpl)
        self.assertIn("nothing to show here", tpl)
        self.assertIn('b.id="efClear"', tpl)
        self.assertIn('el("button","b q","clear")', tpl)   # 复用 dock clear 的 token 按钮
        # `N items · < 1/2 >` + 右侧循环按钮；点 1/2 进命令栏 page 模式
        self.assertIn('el("span","info",(total||0)+" items")', tpl)
        self.assertIn('el("button","pages",state.page+"/"+pages)', tpl)
        self.assertIn('el("button","sz",state.pageSize+"/page")', tpl)
        self.assertIn("PAGE_SIZES=[100,300,500,1000]", tpl)
        self.assertIn("startPageCmd(", tpl)
        self.assertNotIn('el("span","numset")', tpl)
        self.assertNotIn('if(!total){p.style.display="none";return;}', tpl)

    def test_ls_expands_lazily_and_stays_within_roots(self):
        """按需展开只认**服务端发布的目录 id**；软链外逃不发布；未发布 id 一律 404；
        新登记的文件写回状态文件（重启/调试时从同一份 `files` 恢复白名单）。"""
        root = os.path.join(self._tmp.name, "root")
        os.makedirs(os.path.join(root, "子", "更深"))
        self._write(os.path.join("root", "顶层.txt"), b"x")
        self._write(os.path.join("root", "子", "中层.txt"), b"x")
        if os.name == "posix":
            os.symlink("/etc", os.path.join(root, "逃逸"))
        res = ds.serve_preview_files([root], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        base = "http://127.0.0.1:%s/%s" % (self._port(res["url"]), res["token"])
        page = self._urlopen(res["url"]).read().decode()
        dirs = json.loads(re.search(r"window\.DS_DIRS=(\[[^\n]*\]);", page).group(1))
        names = [x["name"] for x in dirs]
        self.assertIn("子", names)                       # 目录是一等条目
        self.assertNotIn("逃逸", names)                   # 软链指向根外：不发布 → 不可导航
        self.assertNotIn("中层.txt", page)                # 懒展开：进入前不载入子目录文件
        sub = next(x for x in dirs if x["name"] == "子")
        payload = json.loads(self._urlopen(base + "/ls/" + sub["id"]).read().decode())
        self.assertEqual([f["n"] for f in payload["files"]], ["中层.txt"])
        self.assertEqual([x["name"] for x in payload["dirs"]], ["更深"])
        key = payload["files"][0]["k"]
        from urllib.parse import quote
        self.assertEqual(self._urlopen(base + "/f/" + quote(key, safe="-._~")).read(), b"x")  # 已进白名单
        state_files = (ds._read_state() or {}).get("files") or []
        self.assertIn(os.path.join(root, "子", "中层.txt"), state_files)    # 落盘（跨进程可见）
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self._urlopen(base + "/ls/d999")              # 未发布的目录 id
        self.assertEqual(cm.exception.code, 404)

    def test_media_types_mime_and_range(self):
        """宽集媒体登记 MIME 与分桶；`/f/` 出正确类型且支持 Range——这是**客户端解码**
        的前提（peek 不转码）；模板里不得出现 autoplay。"""
        cases = {".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".ogv": "video/ogg",
                 ".mov": "video/quicktime", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo",
                 ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav", ".flac": "audio/flac",
                 ".opus": "audio/ogg", ".ogg": "audio/ogg"}
        for ext, mime in cases.items():
            self.assertEqual(ds._CONTENT_TYPES.get(ext), mime, ext)
        for ext in (".mp4", ".webm", ".mkv", ".mov"):
            self.assertEqual(ds._index_type(ext), "video", ext)
        for ext in (".mp3", ".flac", ".opus", ".wav"):
            self.assertEqual(ds._index_type(ext), "audio", ext)
        d = os.path.join(self._tmp.name, "media")
        os.makedirs(d)
        self._write(os.path.join("media", "v.mp4"), b"\x00" * 500)
        self._write(os.path.join("media", "a.wav"), _wav_bytes())
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        page = self._urlopen(res["url"]).read().decode()
        rows = json.loads(re.search(r"window\.DS_FILES=(\[[^\n]*\]);", page).group(1))
        self.assertEqual({x["n"]: x["t"] for x in rows}, {"a.wav": "audio", "v.mp4": "video"})
        base = "http://127.0.0.1:%s/%s" % (self._port(res["url"]), res["token"])
        vid = next(x for x in rows if x["t"] == "video")
        req = urllib.request.Request(base + "/f/" + vid["k"], headers={"Range": "bytes=0-99"})
        with urllib.request.urlopen(req, timeout=5) as f:
            self.assertEqual(f.status, 206)                       # 拖动进度条的底层
            self.assertEqual(f.headers.get("Content-Type"), "video/mp4")
            self.assertTrue(f.headers.get("Content-Range").startswith("bytes 0-99/"))
        tpl = ds._INDEX_TEMPLATE
        self.assertIn("createElement(x.t)", tpl)                  # 按桶建 <video>/<audio>
        self.assertIn('m.preload="metadata"', tpl)                # 只取元数据，不整片下载
        self.assertNotIn("m.autoplay", tpl)                      #  明确不自动播放（注释提及不算）
        self.assertNotIn('autoplay="', tpl)
        self.assertIn("播放器", tpl)                               # 解码失败时的可操作提示

def _chrome_exe():
    """headless chrome 可执行文件；缺依赖时相关用例 skip 而非 fail。"""
    hits = sorted(glob.glob(
        "/tmp/browsers/chrome-headless-shell/*/chrome-headless-shell-linux-*/chrome-headless-shell"))
    return hits[-1] if hits else None


# hover 能力仿真：headless 默认报 `(hover:none)`，于是
# `@media (hover:none)` 的触屏兜底会把"悬停显形"整条路径盖住——首版断言其实
# 测的是"触屏常显"，是**假绿**。这两条 Blink 设置让 headless 如实报 `(hover:hover)`，
# 从而能真正验证"默认隐形 → 悬停显形"；触屏兜底则由不注入该参数的 mobile 场景覆盖。
_HOVER_CAPABLE = {"PEEK_CHROME_ARGS": "--blink-settings=primaryHoverType=2,availableHoverTypes=2"}


_PROBE_JS = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'].concat(
      (process.env.PEEK_CHROME_ARGS || '').split(' ').filter(Boolean)) });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push('pageerror: ' + e.message));
  p.on('console', m => { if (m.type() === 'error') errs.push('console: ' + m.text()); });
  const URL = URLV, SCEN = SCENV, report = {};
  const fs = require('fs');
  const path = require('path');
  const SRCDIR = process.env.PEEK_PROBE_DIR || '';
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const rows = () => p.$$eval('#content tbody tr', a => a.length);
  const cards = () => p.$$eval('#content .card', a => a.length);
  /* 视图切换是单按钮翻转——只在当前视图不等于目标时才点，避免把列表翻成网格。*/
  const setView = async v => { await p.evaluate(v => {
    const b = document.getElementById('viewToggle');
    if (b && b.getAttribute('data-view') !== v) b.click();
  }, v); await wait(200); };
  const txt = (sel) => p.$eval(sel, e => e.textContent);
  const rect = (sel) => p.$eval(sel, e => { const r = e.getBoundingClientRect();
    return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) }; });

  const MOB = (SCEN === 'mobile');   // 手机场景用真机视口 + 触屏仿真
  await p.setViewport(MOB ? { width: 390, height: 844, isMobile: true, hasTouch: true, deviceScaleFactor: 1 }
                          : { width: 1440, height: 900 });
  await p.goto(URL, { waitUntil: 'networkidle0' });
  await wait(300);

  if (SCEN === 'icons') {
    /* 量每个类型桶字形的**内容包围盒**（所有子元素并集）。
       注意 getBBox() 直接调在 <svg> 根上只返回**最后一个**子元素的范围（实测踩过），
       必须逐个 querySelectorAll 再求并集。*/
    report.icons = await p.$$eval('#content tbody td.c-icon', tds => tds.map(td => {
      const svg = td.querySelector('svg');
      if (!svg) return null;
      let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
      svg.querySelectorAll('path,rect,circle,line,polyline,polygon').forEach(e => {
        const b = e.getBBox();
        x0 = Math.min(x0, b.x); y0 = Math.min(y0, b.y);
        x1 = Math.max(x1, b.x + b.width); y1 = Math.max(y1, b.y + b.height);
      });
      const span = td.querySelector('span') || { className: '' };
      const m = String(span.className).match(/t-(\w+)/);
      const k = m ? m[1] : (String(span.className).indexOf('ficon') >= 0 ? 'folder' : '?');
      return { k: k, w: +(x1 - x0).toFixed(2), h: +(y1 - y0).toFixed(2),
               box: +svg.getBoundingClientRect().width.toFixed(1) };
    }).filter(Boolean));
  }

  if (SCEN === 'refresh') {
    /* 页面「刷新」必须是**重新扫描磁盘**，而不是 location.reload()。
       这里真写一个文件、真点按钮，断言新文件出现在列表里、且原有行一条不丢。*/
    const names = () => p.$$eval('#content tbody tr td.name a', a => a.map(x => x.textContent));
    report.before = await names();
    fs.writeFileSync(path.join(SRCDIR, 'later-added.txt'), 'x');
    await p.click('#refresh');
    await wait(900);
    report.after = await names();
    report.hrefStable = (await p.evaluate(() => location.href)) === URL;
    report.toast = await txt('#toast');

    /* 反向：删掉一个已有文件，再刷新应当消失（客户端按服务端返回值收敛索引）*/
    fs.unlinkSync(path.join(SRCDIR, 'later-added.txt'));
    await p.click('#refresh');
    await wait(900);
    report.afterDelete = await names();
  }

  if (SCEN === 'account') {
    /* 品牌菜单替代右上角 X；serve 下动作是 close preview。
       顶栏确认改菜单内两步（#acctConfirm/#acctCancel），TTL 关闭服务走同一入口。*/
    const acctState = () => p.evaluate(() => ({
      menuOpen: !document.getElementById('acctMenu').hidden,
      confirmHidden: document.getElementById('acctConfirm').hidden,
      cancelHidden: document.getElementById('acctCancel').hidden,
      actionHidden: document.getElementById('acctAction').hidden,
      confirmText: document.getElementById('acctConfirm').textContent,
      actionText: document.getElementById('acctAction').textContent,
      focus: document.activeElement && document.activeElement.id,
    }));
    report.menuBefore = await p.$eval('#acctMenu', e => e.hidden);
    report.brandTitle = await p.$eval('#acctBtn', e => e.title);
    await p.click('#acctBtn');
    await wait(120);
    report.menuOpen = await p.$eval('#acctMenu', e => !e.hidden);
    report.expanded = await p.$eval('#acctBtn', e => e.getAttribute('aria-expanded'));
    report.label = await p.$eval('#acctAction', e => e.textContent);
    report.focus = await p.evaluate(() => document.activeElement && document.activeElement.id);
    await p.keyboard.press('Escape');
    await wait(120);
    report.menuClosed = await p.$eval('#acctMenu', e => e.hidden);
    report.expandedClosed = await p.$eval('#acctBtn', e => e.getAttribute('aria-expanded'));
    report.focusBack = await p.evaluate(() => document.activeElement && document.activeElement.id);
    /* TTL 关闭服务不再弹 closeOv，改为账户菜单两步；默认焦点 cancel。*/
    await p.click('#ttl');
    await wait(150);
    report.ttlAsk = await acctState();
    await p.click('#acctCancel');
    await wait(120);
    report.ttlReset = await acctState();
    /* 动作项 → confirm/cancel 两步；点 cancel 复位到动作项。*/
    await p.click('#acctAction');
    await wait(150);
    report.acctArm = await acctState();
    await p.click('#acctCancel');
    await wait(120);
    report.acctReset = await acctState();
    await p.keyboard.press('Escape');
    await wait(100);
  }

  if (SCEN === 'render') {
    report.href0 = await p.evaluate(() => location.href);
    report.initial = { rows: await rows(), count: await txt('#count'),
                       pagerShown: await p.$eval('#pager', e => e.style.display !== 'none') };
    // paths 按钮随选择出现（marks 退役后的交接入口）
    report.paths = await p.evaluate(() => {
      const b = document.getElementById('pathsBtn');
      const start = b ? b.hidden : null;
      const cb = document.querySelector('#content tbody [data-pick]');
      if (cb) cb.click();
      return { exists: !!b, hiddenAtStart: start, visibleAfterPick: b ? !b.hidden : false };
    });
    report.sidebarCounts = await p.$$eval('#fType .frow', a => a.map(x => x.querySelector('.n').textContent));
    report.sidebarLabels = await p.$$eval('#fType .frow .lb2 bdi', a => a.map(x => x.textContent));
    // 自绘复选框（原生控件在深色主题下不可控，实机量算 appearance:auto/16px/radius:0）
    report.cbx = await p.evaluate(() => { const e = document.querySelector('#content .cbx');
      const s = getComputedStyle(e); return { appearance: s.appearance, w: s.width, radius: s.borderRadius }; });
    // 列表勾选框必须与类型图标同一条垂直中心线——旧版 `.cbx` 按 baseline 对齐，
    // 表格基线下方还有字体下沿空间，实测中心线高出 2.83px（用户真机报“勾选框偏高”）。
    report.pickGeom = await p.evaluate(() => {
      const iconTd = document.querySelector('#content tbody td.c-icon');
      const row = iconTd.closest('tr');
      const cb = row.querySelector('td:first-child .cbx');
      const icon = iconTd.querySelector('svg');
      const cy = e => { const r = e.getBoundingClientRect(); return r.y + r.height / 2; };
      const cx = e => { const r = e.getBoundingClientRect(); return r.x + r.width / 2; };
      const pa = document.querySelector('#pickAll');
      return { cb: +cy(cb).toFixed(2), icon: +cy(icon).toFixed(2),
               diff: +(cy(cb) - cy(icon)).toFixed(2),
               pickAll: +cx(pa).toFixed(2), rowX: +cx(cb).toFixed(2),
               xdiff: +(cx(pa) - cx(cb)).toFixed(2) };
    });
    // 顶栏 refresh/theme 去框扁平、间距收到 4px（字形边缘 12px）；主题为线稿对比圆
    report.topbarIcons = await p.evaluate(() => {
      const btn = id => document.getElementById(id).getBoundingClientRect();
      const svg = id => document.querySelector('#' + id + ' svg').getBoundingClientRect();
      // refresh 与 theme 之间多了 filterBtn，按相邻对量间距（每对都应是 4/12px）
      const ids = ['refresh', 'theme', 'filterBtn'];
      const boxes = ids.map(btn), svgs = ids.map(svg);
      const gaps = boxes.slice(1).map((b, i) => +(b.x - (boxes[i].x + boxes[i].width)).toFixed(2));
      const glyphGaps = svgs.slice(1).map((b, i) => +(b.x - (svgs[i].x + svgs[i].width)).toFixed(2));
      const cs = getComputedStyle(document.getElementById('theme'));
      return { gaps, glyphGaps,
               border: cs.borderTopColor, background: cs.backgroundColor,
               themePath: document.querySelector('#theme svg path').getAttribute('d') };
    });
    /* 顶栏整行文字视觉居中。`.tb` 用 align-items:center 对齐的是字体行盒，
       等宽字形的墨迹中心在不同字体下偏移不同（用户真机量算约 1.5px）；因此不做
       绝对像素断言，而是在同浏览器里把补偿 token 置 0 再恢复，验证整行文字都由
       同一条规则上移 1.5px（旧 CSS 没有这条规则 → 差值 0，应 FAIL）。*/
    report.topbarText = await (async () => {
      const targets = { brand: '#acctBtn b', path: '.tb .path', ttl: '#ttl' };
      const measure = async sel => {
        const box = await p.$eval(sel, e => {
          const r = e.getBoundingClientRect();
          return { on: r.width > 0 && r.height > 0,
                   x: Math.round(r.x), y: Math.round(r.y),
                   width: Math.ceil(r.width), height: Math.ceil(r.height) };
        }).catch(() => null);
        if (!box || !box.on) return null;
        const pad = 4;
        const clip = { x: Math.max(0, box.x - pad), y: Math.max(0, box.y - pad),
                       width: box.width + pad * 2, height: box.height + pad * 2 };
        const b64 = await p.screenshot({ clip, encoding: 'base64' });
        return await p.evaluate(async (b64, clip) => {
          const img = new Image(); img.src = 'data:image/png;base64,' + b64; await img.decode();
          const c = document.createElement('canvas'); c.width = img.width; c.height = img.height;
          const x = c.getContext('2d'); x.drawImage(img, 0, 0);
          const d = x.getImageData(0, 0, img.width, img.height).data;
          const bg = [d[0], d[1], d[2]];
          let top = null, bottom = null;
          for (let yy = 0; yy < img.height; yy++) {
            for (let xx = 0; xx < img.width; xx++) {
              const i = (yy * img.width + xx) * 4;
              const dist = Math.abs(d[i] - bg[0]) + Math.abs(d[i + 1] - bg[1])
                         + Math.abs(d[i + 2] - bg[2]);
              if (dist > 60) { if (top === null) top = yy; bottom = yy; }
            }
          }
          return top === null ? null : clip.y + (top + bottom + 1) / 2;
        }, b64, clip);
      };
      const shifted = {}, zero = {};
      for (const [key, sel] of Object.entries(targets)) shifted[key] = await measure(sel);
      await p.evaluate(() => document.documentElement.style.setProperty('--topbar-text-shift', '0px'));
      await wait(50);
      for (const [key, sel] of Object.entries(targets)) zero[key] = await measure(sel);
      await p.evaluate(() => document.documentElement.style.removeProperty('--topbar-text-shift'));
      const out = {};
      for (const key of Object.keys(targets)) {
        out[key] = (shifted[key] === null || zero[key] === null)
          ? null : +(shifted[key] - zero[key]).toFixed(2);
      }
      return out;
    })();
    // 前导图标列 + 名称左对齐（文件夹名与文件名同一起点）
    report.iconCells = await p.$$eval('#content tbody td.c-icon svg', a => a.length);
    report.nameAligned = await p.evaluate(() => new Set(
      Array.from(document.querySelectorAll('#content tbody .name a'))
        .map(a => Math.round(a.getBoundingClientRect().left))).size);
    report.clearDefault = await p.$eval('#clearFilters', e => e.hidden);
    await p.evaluate(() => document.querySelector('#fType [data-v="img"]').click());
    await wait(150);
    report.clearAfterType = await p.$eval('#clearFilters', e => e.hidden);
    report.byType = { rows: await rows(), chips: await p.$$eval('#chips .chip', a => a.map(x => x.textContent)),
                      count: await txt('#count') };
    await p.type('#q', 'png'); await wait(300);
    report.bySearch = { rows: await rows(),
      sidebarLabels: await p.$$eval('#fType .frow .lb2 bdi', a => a.map(x => x.textContent)),
      sidebarCounts: await p.$$eval('#fType .frow', a => a.map(x => x.querySelector('.n').textContent)) };
    report.clearAfterSearch = await p.$eval('#clearFilters', e => e.hidden);
    await p.evaluate(() => document.getElementById('clearFilters').click());
    await wait(150);
    report.afterClear = { rows: await rows(),
                          chips: await p.$$eval('#chips .chip', a => a.map(x => x.textContent)) };
    await p.evaluate(() => document.querySelector('#fType [data-v=""]').click());
    await wait(150);
    await p.evaluate(() => document.querySelector('th[data-k="size"]').click());
    await wait(150);
    report.bySize = { first: await p.$eval('#content tbody tr:first-child .name a', e => e.textContent),
                      dir: await p.$eval('th[data-k="size"]', e => e.getAttribute('data-dir')) };
    await setView('grid');
    report.grid = { cards: await cards() };
    await p.type('#q', 'zzz-不存在'); await wait(300);
    report.empty = { hasEmpty: await p.$eval('#content', e => !!e.querySelector('.empty')),
                     pagerShown: await p.$eval('#pager', e => e.style.display !== 'none'),
                     /* 空态下 .body 的宽度——≥1101px 它是列向 flex 项，width:auto
                        会 shrink-to-fit，整行缩窄居中（实测 1535 视口下只剩 713px）。*/
                     bodyW: await p.evaluate(() => Math.round(
                       document.querySelector('.bd').getBoundingClientRect().width)),
                     vw: await p.evaluate(() => innerWidth) };
    await p.evaluate(() => document.getElementById('efClear').click());
    await wait(150);
    report.afterEmptyClear = { rows: await rows(), cards: await cards() };
    // 所有客户端操作都不得触发导航
    report.hrefStable = (await p.evaluate(() => location.href)) === report.href0;
    // 过滤后打开灯箱，导航集合应是**过滤结果**（2 张图）
    await setView('list');
    await p.evaluate(() => document.querySelector('#fType [data-v="img"]').click()); await wait(200);
    await p.evaluate(() => document.querySelector('#content tbody .name a').click()); await wait(350);
    report.lbFilteredIdx = await txt('#lbIdx');
    await p.keyboard.press('Escape'); await wait(150);
  }

  if (SCEN === 'zip') {
    /* 真勾选 → 真点「批量下载」→ 真发 POST /zip → 浏览器把归档落盘。
       条目名/压缩方式/白名单由服务端契约用例把关，这里验客户端接线与浏览器落盘
       （刻意走隐藏表单导航：fetch→blob() 会把整个归档读进内存）。*/
    const DL = process.env.PEEK_PROBE_DL || '';
    let cdp = null;
    try { cdp = await p.createCDPSession(); }
    catch (e) { try { cdp = await p.target().createCDPSession(); } catch (e2) { cdp = null; } }
    if (cdp) {
      try {
        await cdp.send('Browser.setDownloadBehavior',
                       { behavior: 'allow', downloadPath: DL, eventsEnabled: true });
      } catch (e) {
        try { await cdp.send('Page.setDownloadBehavior', { behavior: 'allow', downloadPath: DL }); }
        catch (e2) { report.cdpError = String(e2).slice(0, 160); }
      }
    }
    await setView('list'); await wait(50);
    await p.evaluate(() => { const c = document.querySelectorAll('#content tbody [data-pick]'); c[0].click(); c[1].click(); });
    await wait(200);
    report.sel = { bar: await p.$eval('#actionbar', e => getComputedStyle(e).display !== 'none'), n: await txt('#selN') };
    const reqP = p.waitForRequest(r => r.url().includes('/zip') && r.method() === 'POST', { timeout: 8000 });
    await p.click('#zipDl');
    const req = await reqP;
    report.zip = { keys: ((req.postData() || '').match(/(?:^|&)k=/g) || []).length,
                   url: req.url(),
                   action: await p.$eval('#zipForm', e => e.getAttribute('action')),
                   toast: await txt('#toast') };
    const nfs = require('fs'), npath = require('path');
    let saved = null;
    for (let i = 0; i < 60 && !saved; i++) {
      await wait(200);
      let names = [];
      try { names = nfs.readdirSync(DL); } catch (e) { names = []; }
      const zips = names.filter(n => n.endsWith('.zip')).map(n => npath.join(DL, n));
      if (zips.length) saved = zips[zips.length - 1];
    }
    if (saved) {
      const buf = nfs.readFileSync(saved);
      report.zipFile = { name: npath.basename(saved), size: buf.length,
                         isPK: buf[0] === 0x50 && buf[1] === 0x4b };
    }
  }

  if (SCEN === 'layout') {
    report.columns = { sidebar: (await rect('#sidebar')).y, panel: (await rect('#panelbox')).y };
    report.before = { appbar: await rect('.appbar'), content: await rect('#content') };
    await p.evaluate(() => { document.querySelector('#content tbody [data-pick]').click(); });
    await wait(350);
    report.after = { appbar: await rect('.appbar'), content: await rect('#content'),
                     barPosition: await p.$eval('#actionbar', e => getComputedStyle(e).position),
                     barShown: await p.$eval('#actionbar', e => e.classList.contains('show')) };
    await p.evaluate(() => { document.querySelector('#content tbody .name a').click(); });
    await wait(350);
    report.lightbox = { open: await p.$eval('.mn', e => e.classList.contains('pv-mode')),
                        meta: await p.$eval('#lbMeta', e => e.textContent),
                        dl: await p.$eval('#lbDl', e => e.getAttribute('href')) };
    await p.keyboard.press('Escape'); await wait(250);
    report.lightboxClosed = !(await p.$eval('.mn', e => e.classList.contains('pv-mode')));
    // 把视口压矮以强制可滚，滚下去后顶栏仍钉在视口顶部。
    // 滚动发生在卡片内的 #content（文档与 .body 都不滚）——见。
    await p.setViewport({ width: 1440, height: 400 }); await wait(250);
    await p.evaluate(() => { const c = document.getElementById('content'); c.scrollTop = c.scrollHeight; }); await wait(250);
    report.docScrollable = await p.evaluate(() => document.scrollingElement.scrollHeight > window.innerHeight + 1);
    report.contentScrollTop = await p.evaluate(() => Math.round(document.getElementById('content').scrollTop));
    report.stickyTop = await p.evaluate(() => Math.round(document.querySelector('.appbar').getBoundingClientRect().top));
    await p.setViewport({ width: 1440, height: 900 }); await wait(150);
    report.widths = {};
    for (const w of [1440, 1024, 768, 390]) {
      await p.setViewport({ width: w, height: 900 }); await wait(250);
      report.widths[String(w)] = await p.evaluate(() => ({
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        sidebarVisible: getComputedStyle(document.getElementById('sidebar')).display !== 'none',
        filterBtnVisible: getComputedStyle(document.getElementById('filterBtn')).display !== 'none',
      }));
    }
    await p.setViewport({ width: 768, height: 900 }); await wait(200);
    await p.evaluate(() => document.getElementById('filterBtn').click()); await wait(300);
    report.sheet = await p.$eval('#sidebar', e => e.classList.contains('sheet'));
    const p2 = await b.newPage();
    await p2.setJavaScriptEnabled(false);
    await p2.goto(URL, { waitUntil: 'load' });
    report.nojs = { items: await p2.$$eval('.ns li', a => a.length) };
  }

  if (SCEN === 'shell') {
    /* / 卡片式外壳——右卡片（含卡片头与分页条）**整体不动**，
       只有卡片内的列表滚动；列名吸顶；左栏固定并可按高度自适应压缩。
       真量：文档不滚、列表滚；滚到底卡片/卡片头/分页条/左栏/表头矩形全不变；
       滚轮落在左栏/卡片头/分页条/顶栏上都滚列表；操作条不得遮挡分页条。*/
    const top = (sel) => p.evaluate(s => { const e = document.querySelector(s);
      return e ? Math.round(e.getBoundingClientRect().top) : null; }, sel);
    const contentTop = () => p.evaluate(() => Math.round(document.getElementById('content').scrollTop));
    const wheelAt = async (x, y) => {
      await p.evaluate(() => { document.getElementById('content').scrollTop = 0;
        document.scrollingElement.scrollTop = 0; });
      await wait(150);
      await p.mouse.move(x, y); await p.mouse.wheel({ deltaY: 400 }); await wait(300);
      return contentTop();
    };
    // + 滚动条"默认隐形 → 悬停显形"必须在**任何 post-load setViewport 之前**量——
    // 实测 Puppeteer 在 goto 之后再调 setViewport 会把 hover 能力重置回 none，那之后就只剩触屏兜底。
    report.scrollbarWidth = await p.evaluate(() => getComputedStyle(document.getElementById('content')).scrollbarWidth);
    report.hoverCapable = await p.evaluate(() => matchMedia('(hover:hover)').matches);
    report.scrollbarIdle = await p.evaluate(() => getComputedStyle(document.getElementById('content')).scrollbarColor);
    await p.hover('#content'); await wait(250);
    report.scrollbarHover = await p.evaluate(() => getComputedStyle(document.getElementById('content')).scrollbarColor);
    await p.mouse.move(2, 2); await wait(150);
    await p.setViewport({ width: 1440, height: 420 }); await wait(300);
    report.docScrollable = await p.evaluate(() => document.scrollingElement.scrollHeight > window.innerHeight + 1);
    report.contentScrollable = await p.evaluate(() => { const c = document.getElementById('content');
      return c.scrollHeight > c.clientHeight + 1; });
    report.sidebarOverflowTall = await p.evaluate(() => { const s = document.getElementById('sidebar');
      return s.scrollHeight > s.clientHeight + 1; });
    report.atTop = { card: await top('#panelbox'), head: await top('.phead'), pager: await top('.pager'),
                     sidebar: await top('#sidebar'), th: await top('#content thead th') };
    await p.evaluate(() => { const c = document.getElementById('content'); c.scrollTop = c.scrollHeight; }); await wait(250);
    report.atBottom = { card: await top('#panelbox'), head: await top('.phead'), pager: await top('.pager'),
                        sidebar: await top('#sidebar'), th: await top('#content thead th'),
                        firstRow: await top('#content tbody tr') };
    report.sidebarClipped = await p.evaluate(() => Math.round(document.getElementById('sidebar').getBoundingClientRect().bottom) > window.innerHeight + 1);
    report.wheelSidebar = await wheelAt(120, 200);      // 落点：筛选栏
    report.wheelCardHead = await wheelAt(700, 120);     // 落点：卡片头
    report.wheelPager = await wheelAt(700, 400);        // 落点：分页条
    report.wheelAppbar = await wheelAt(300, 22);        // 落点：顶栏
    // 操作条不得二维遮挡分页条（分页条钉底后必须给操作条让位）
    report.barPagerOverlap = await p.evaluate(() => new Promise(res => {
      const g = s => { const r = document.querySelector(s).getBoundingClientRect();
        return { t: r.top, b: r.bottom, l: r.left, r: r.right }; };
      document.querySelector('#content tbody [data-pick]').click();
      setTimeout(() => { const pg = g('.pager'), ab = g('#actionbar');
        res(ab.l < pg.r && ab.r > pg.l && ab.t < pg.b && ab.b > pg.t); }, 400);
    }));
    await p.evaluate(() => document.getElementById('clearSel').click()); await wait(200);
    // 矮窗口兜底：左栏自身可滚，但顶部仍不动、底部不被裁
    await p.setViewport({ width: 1440, height: 300 }); await wait(300);
    report.sidebarOverflowShort = await p.evaluate(() => { const s = document.getElementById('sidebar');
      return s.scrollHeight > s.clientHeight + 1; });
    const short0 = await top('#sidebar');
    await p.evaluate(() => { const c = document.getElementById('content'); c.scrollTop = c.scrollHeight;
      const s = document.getElementById('sidebar'); s.scrollTop = s.scrollHeight; }); await wait(250);
    report.sidebarTopBeforeShort = short0;
    report.sidebarTopAtBottomShort = await top('#sidebar');
    report.sidebarClippedShort = await p.evaluate(() => Math.round(document.getElementById('sidebar').getBoundingClientRect().bottom) > window.innerHeight + 1);
    // 关掉 JS 时外壳不得把 <noscript> 兜底清单裁死（滚动权要交回文档）
    const pn = await b.newPage();
    await pn.setJavaScriptEnabled(false);
    await pn.setViewport({ width: 1440, height: 400 });
    await pn.goto(URL, { waitUntil: 'load' });
    report.nojsShell = await pn.evaluate(() => ({
      display: getComputedStyle(document.body).display,
      docScrollable: document.scrollingElement.scrollHeight > window.innerHeight + 1,
    }));
  }

  if (SCEN === 'mobile') {
    /* /、手机两行顶栏（TTL/清单自适应）、列表收敛、详情抽屉、触控命中区，
       末尾再把同一页切回 1440 宽做桌面回归。*/
    report.appbarHeight = await p.evaluate(() => Math.round(document.querySelector('.appbar').getBoundingClientRect().height));
    report.ttlAboveSearch = await p.evaluate(() => {
      const t=document.getElementById('ttl').getBoundingClientRect();
      const s=document.querySelector('.search').getBoundingClientRect();
      return t.bottom <= s.top + 1;      // 两行：TTL 在搜索框上一行
    });
    report.mobile = await p.evaluate(() => {
      const cs=e=>getComputedStyle(e), de=document.documentElement;
      const cbx=document.querySelector('#content tbody .cbx'), r=cbx.getBoundingClientRect();
      const hits=(dx,dy)=>{const e=document.elementFromPoint(Math.round(r.left+dx),Math.round(r.top+dy));
        return !!(e && String(e.className||e.tagName).indexOf('cbx')>=0);};
      return {overflow:de.scrollWidth-de.clientWidth,
        themeHidden:cs(document.getElementById('theme')).display==="none",
        iconShown:cs(document.querySelector('#vList .i')).display!=="none",
        labelHidden:cs(document.querySelector('#vList .t')).display==="none",
        sizeColHidden:cs(document.querySelector('th[data-k=size]')).display==="none",
        pagerHidden:cs(document.querySelector('.pager')).display==="none",
        cbxHit8:hits(-8,-8), cbxHitBelow:hits(9,26)};
    });
    // TTL / 清单必须**自适应内容**：最宽值（不自动关闭 / 1:59:59 / 清单 999）都不得溢出
    report.wideValues = await p.evaluate(() => {
      const ttl=document.getElementById('ttl'), bar=document.querySelector('.appbar');
      const ov=e=>e.scrollWidth-e.clientWidth, out={};
      ttl.textContent='不自动关闭';
      out.ttl=ov(ttl); out.appbar=ov(bar);
      ttl.textContent='1:59:59'; out.ttlLong=ov(ttl);
      out.doc=document.documentElement.scrollWidth-document.documentElement.clientWidth;
      return out;
    });
    const rowBlank = () => p.evaluate(() => {
      const tr=[...document.querySelectorAll('#content tbody tr')].find(t=>t.querySelector('.ticon'));
      const r=tr.getBoundingClientRect();
      document.elementFromPoint(Math.round(r.right-22), Math.round(r.top+r.height/2))
        .dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true}));
    });
    await rowBlank(); await wait(400);
    report.sheet = await p.evaluate(() => {
      const s=document.getElementById('xsheet');
      return {open:s.classList.contains('open'), name:document.getElementById('xname').textContent,
        meta:document.getElementById('xmeta').textContent, path:document.getElementById('xpath').textContent,
        openShown:getComputedStyle(document.getElementById('xopen')).display!=="none",
        enterShown:getComputedStyle(document.getElementById('xenter')).display!=="none",
        scrim:document.getElementById('scrim').classList.contains('show'),
        focus:document.activeElement && document.activeElement.id};
    });
    await p.keyboard.press('Escape'); await wait(300);
    report.sheetClosedByEsc = await p.evaluate(() => !document.getElementById('xsheet').classList.contains('open'));
    // 抽屉里的「预览」必须与点名称同语义：走灯箱、不离开画廊
    await rowBlank(); await wait(350);
    await p.evaluate(() => document.getElementById('xopen').click()); await wait(500);
    report.sheetPreview = await p.evaluate(() => ({lb:document.querySelector('.mn').classList.contains('pv-mode'),
      sheet:document.getElementById('xsheet').classList.contains('open')}));
    await p.keyboard.press('Escape'); await wait(250);
    await p.evaluate(() => { const a=[...document.querySelectorAll('#content tbody .name a')]
      .find(x=>x.textContent.endsWith('.txt')); a.click(); });
    await wait(450);
    report.nameOpensLb = await p.evaluate(() => ({lb:document.querySelector('.mn').classList.contains('pv-mode'),
      sheet:document.getElementById('xsheet').classList.contains('open')}));
    // 触屏兜底：本场景**不**注入 hover 能力（headless 天然 hover:none），
    // 灯箱文本预览的滚动条必须"常显"——否则触屏用户看不到任何滚动位置提示
    report.touchFallback = await p.evaluate(() => {
      const pre=document.querySelector('#pvBody pre.txt');
      return pre?getComputedStyle(pre).scrollbarColor:null; });
    await p.keyboard.press('Escape'); await wait(250);
    await p.evaluate(() => document.querySelector('#content tbody .cbx').click()); await wait(300);
    report.cbxOk = await p.evaluate(() => ({checked:document.querySelector('#content tbody .cbx').checked,
      sheet:document.getElementById('xsheet').classList.contains('open')}));
    // /手机操作条应为三按钮（提交/批量下载/清除；M4 的 upload 在预览态隐藏）、
    // 长标签收起、且不横向溢出
    report.actionbarMobile = await p.evaluate(() => {
      const ab=document.getElementById('actionbar');
      const lw=document.querySelector('.actionbar .onlyWide');
      return {shown:ab.classList.contains('show'),
              buttons:Array.from(ab.querySelectorAll('button')).filter(b=>getComputedStyle(b).display!=='none').length,
              overflow:ab.scrollWidth-ab.clientWidth,
              longHidden:lw?getComputedStyle(lw).display==='none':false,
              hasZip:!!document.getElementById('zipDl')};
    });
    await p.evaluate(() => { const tr=document.querySelector('#content tbody tr.drow');
      const r=tr.getBoundingClientRect();
      document.elementFromPoint(Math.round(r.right-22), Math.round(r.top+r.height/2))
        .dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true})); });
    await wait(400);
    report.folderSheet = await p.evaluate(() => ({open:document.getElementById('xsheet').classList.contains('open'),
      enterShown:getComputedStyle(document.getElementById('xenter')).display!=="none",
      openHidden:getComputedStyle(document.getElementById('xopen')).display==="none",
      meta:document.getElementById('xmeta').textContent}));
    await p.keyboard.press('Escape'); await wait(250);
    // 桌面回归：同一页在 1440 宽下必须还是"一行顶栏 + 文字标签 + 主题按钮 + 大小列"
    await p.setViewport({ width: 1440, height: 900 }); await wait(350);
    report.desktop = await p.evaluate(() => {
      const cs=e=>getComputedStyle(e);
      return {appbarH:Math.round(document.querySelector('.appbar').getBoundingClientRect().height),
        themeShown:cs(document.getElementById('theme')).display!=="none",
        iconHidden:cs(document.querySelector('#vList .i')).display==="none",
        labelShown:cs(document.querySelector('#vList .t')).display!=="none",
        sizeColShown:cs(document.querySelector('th[data-k=size]')).display!=="none",
        sheetDisplay:cs(document.getElementById('xsheet')).display,
        overflow:document.documentElement.scrollWidth-document.documentElement.clientWidth};
    });
  }

  if (SCEN === 'scale') {
    // 5000 文件规模的首屏与交互预算。单次测量会被负载抖动放大，
    // filter/sort/page 各测 3 次取中位数；阈值与规格不变。
    report.ready = parseInt(await p.evaluate(() => document.documentElement.getAttribute('data-ready') || '-1'), 10);
    report.rows = await rows();
    report.count = await txt('#count');
    const median = a => a.slice().sort((x, y) => x - y)[Math.floor(a.length / 2)];
    const filterTimes = [];
    for (let i = 0; i < 3; i++) {
      await p.evaluate(() => { const a = document.querySelector('#fType [data-v=""]'); if (a) a.click(); });
      await wait(50);
      filterTimes.push(await p.evaluate(() => { const t = performance.now();
        document.querySelector('#fType [data-v="txt"]').click(); return performance.now() - t; }));
    }
    report.filterMs = median(filterTimes);
    const sortTimes = [];
    for (let i = 0; i < 3; i++) {
      sortTimes.push(await p.evaluate(() => { const t = performance.now();
        document.querySelector('th[data-k="size"]').click(); return performance.now() - t; }));
    }
    report.sortMs = median(sortTimes);
    const pageTimes = [];
    for (let i = 0; i < 3; i++) {
      await p.evaluate(() => { const b = document.querySelector('#pager [data-go="1"]'); if (b) b.click(); });
      await wait(30);
      pageTimes.push(await p.evaluate(() => { const t = performance.now();
        const b = document.querySelector('#pager [data-go="2"]'); if (b) b.click(); return performance.now() - t; }));
    }
    report.pageMs = median(pageTimes);
    report.rowsPage2 = await rows();
  }

  if (SCEN === 'folders') {
    const st = () => p.evaluate(() => ({
      dirRows: document.querySelectorAll('#content tbody tr.drow').length,
      names: Array.from(document.querySelectorAll('#content tbody tr .name a')).map(a => a.textContent),
      crumb: document.getElementById('crumb').textContent,
    }));
    report.initial = await st();
    await p.evaluate(() => { const a = document.querySelector('#content tbody tr.drow a[data-enter]'); a.click(); });
    await wait(700);
    report.inChild = await st();
    await p.evaluate(() => document.getElementById('crumbUp').click());
    await wait(400);
    report.up = await st();
    report.dirIconCells = await p.$$eval('#content tbody tr.drow td.c-icon svg', a => a.length);
    report.iconInNameCell = await p.$$eval('#content tbody tr .name .ficon', a => a.length);
    await setView('grid'); await wait(100);
    report.gridFolders = await p.$$eval('#content .card.folder', a => a.length);
    report.badId = await p.evaluate(async () => (await fetch('/' + window.DS_TOKEN + '/ls/d999')).status);
    report.sidebarDirs = await p.$$eval('#fDir .frow .lb2', a => a.map(x => x.textContent));
  }

  if (SCEN === 'media') {
    await setView('grid'); await wait(150);
    report.gridGlyphs = await p.$$eval('#content .card .thumb .ticon', a => a.length);
    report.gridMediaPreload = await p.$$eval('#content .card video, #content .card audio', a => a.length);
    await setView('list'); await wait(50);
    // 音频：真解码（合成 WAV，Chrome 可解码 PCM）——readyState/duration 是硬证据
    await p.evaluate(() => { const a = [...document.querySelectorAll('#content tbody .name a')]
      .find(x => x.textContent.endsWith('.wav')); a.click(); });
    await p.waitForSelector('#pvBody audio', { timeout: 5000 });
    await wait(1300);
    report.audio = await p.evaluate(() => { const a = document.querySelector('#pvBody audio');
      return { controls: a.controls, preload: a.preload, autoplay: a.autoplay, paused: a.paused,
               readyState: a.readyState, duration: +(a.duration || 0).toFixed(2) }; });
    report.rawForMedia = await p.$eval('#lbRaw', e => getComputedStyle(e).display !== 'none');
    await p.keyboard.press('Escape'); await wait(250);
    // 视频：点击瞬间读元素与属性（消除竞态），随后这个**故意无效**的 mp4 应触发回退提示
    report.video = await p.evaluate(() => {
      const a = [...document.querySelectorAll('#content tbody .name a')].find(x => x.textContent.endsWith('.mp4'));
      a.click();
      const v = document.querySelector('#pvBody video');
      return v ? { tag: v.tagName, controls: v.controls, preload: v.preload,
                   autoplay: v.autoplay, playsinline: v.hasAttribute('playsinline') } : null; });
    await wait(1500);
    report.videoFallback = await p.$eval('#pvBody', e => e.textContent.indexOf('解不了') >= 0);
  }

  if (SCEN === 'html') {
    await p.evaluate(() => { const a = [...document.querySelectorAll('#content tbody .name a')]
      .find(x => x.textContent.endsWith('.html')); a.click(); });
    await wait(1000);
    report.iframe = await p.evaluate(() => {
      const f = document.querySelector('#pvBody iframe');
      if (!f) return null;
      let text = null;
      try { text = f.contentDocument && f.contentDocument.body ? f.contentDocument.body.textContent.trim() : null; }
      catch (e) { text = 'cross-origin'; }
      const r = f.getBoundingClientRect();
      return { src: f.getAttribute('src'), text: text,
               w: Math.round(r.width), h: Math.round(r.height),
               vw: window.innerWidth, vh: window.innerHeight };
    });
    report.noticeGone = await p.$eval('#pvBody', e => e.textContent.indexOf('不支持行内预览') < 0);
    // iframe 里是**用户自己的文档**，其根滚动条应由我们的注入样式接管
    report.iframeSb = await p.evaluate(() => {
      const f = document.querySelector('#pvBody iframe'); if (!f) return null;
      try {
        const d = f.contentDocument, w = f.contentWindow;
        return { injected: !!d.getElementById('peek-sb'),
                 width: w.getComputedStyle(d.documentElement).scrollbarWidth,
                 idle: w.getComputedStyle(d.documentElement).scrollbarColor };
      } catch (e) { return { error: String(e).slice(0, 60) }; }
    });
    if (report.iframeSb && report.iframeSb.injected) {
      const c = await p.evaluate(() => { const b = document.querySelector('#pvBody iframe').getBoundingClientRect();
        return { x: Math.round(b.left + b.width / 2), y: Math.round(b.top + b.height / 2) }; });
      await p.mouse.move(c.x, c.y); await wait(250);
      report.iframeSb.hover = await p.evaluate(() => {
        const d = document.querySelector('#pvBody iframe').contentDocument;
        return d.defaultView.getComputedStyle(d.documentElement).scrollbarColor; });
    }
    /* 圆角白边回归——把 iframe 文档改成深色页，量四角还有没有被抗锯齿混出的白边。
       （深色页必有白边是修复前的真实缺陷：实测角部最亮 78/255、9 个像素 >60。）*/
    report.fringe = await p.evaluate(() => {
      const f = document.querySelector('#pvBody iframe'), w = document.querySelector('#pvBody .viewwrap');
      let bd = false;
      try { bd = !!f.contentDocument.getElementById('peek-bd'); } catch (e) {}
      try { const d = f.contentDocument;
        d.documentElement.style.background = '#0f1419'; d.body.style.background = '#0f1419'; } catch (e) {}
      const r = (w || f).getBoundingClientRect();
      return { wrapped: !!w, iframeBg: getComputedStyle(f).backgroundColor,
        wrapBg: w ? getComputedStyle(w).backgroundColor : null,
        wrapOverflow: w ? getComputedStyle(w).overflow : null,
        backstop: bd, x: Math.round(r.x), y: Math.round(r.y) };
    });
    {
      const b64 = await p.screenshot({ clip: { x: report.fringe.x, y: report.fringe.y, width: 24, height: 24 },
        encoding: 'base64' });
      report.fringe.cornerMax = await p.evaluate(async (b64) => {
        const img = new Image(); img.src = 'data:image/png;base64,' + b64; await img.decode();
        const c = document.createElement('canvas'); c.width = img.width; c.height = img.height;
        const x = c.getContext('2d'); x.drawImage(img, 0, 0);
        const d = x.getImageData(0, 0, img.width, img.height).data;
        let mx = 0;
        for (let i = 0; i < d.length; i += 4) { const v = Math.max(d[i], d[i+1], d[i+2]); if (v > mx) mx = v; }
        return mx;
      }, b64);
    }
  }

  report.errors = errs;
  await b.close();
  console.log(JSON.stringify(report));
})();
"""


def _run_browser_probe(case, scenario, url, timeout=180, extra_env=None):
    """跑一次浏览器探针并返回 JSON 报告（缺依赖时 skip）。"""
    node, exe = shutil.which("node"), _chrome_exe()
    core = "/tmp/node_modules/puppeteer-core"
    if not (node and exe and os.path.isdir(core)):
        case.skipTest("缺 node / puppeteer-core / chrome-headless-shell（装在 /tmp）")
    js = (_PROBE_JS.replace("CORE", json.dumps(core)).replace("EXE", json.dumps(exe))
          .replace("URLV", json.dumps(url)).replace("SCENV", json.dumps(scenario)))
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
        path = f.name
    env = dict(os.environ)
    env.update(extra_env or {})        # 探针需要知道被服务目录才能真写文件
    if os.path.exists("/tmp/peek-fonts/fonts.conf"):     # 本机无中文字体时的局部 fontconfig
        env["FONTCONFIG_FILE"] = "/tmp/peek-fonts/fonts.conf"
    try:
        proc = subprocess.run([node, path], capture_output=True, text=True, timeout=timeout, env=env)
    finally:
        os.unlink(path)
    case.assertEqual(proc.returncode, 0, "浏览器探针失败: %s" % (proc.stderr or "")[-400:])
    return json.loads(proc.stdout.strip().splitlines()[-1])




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


_JS_SINGLE_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [], failed = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 160)));
  // 完整 Chromium（非 headless-shell）会主动取 /favicon.ico；这不是页面相对引用，
  // 过滤掉以保持 断言只覆盖页面自身资源。
  p.on('response', r => {
    if (r.status() >= 400 && !r.url().endsWith('/favicon.ico')) {
      failed.push(r.status() + ' ' + r.url());
    }
  });
  await p.goto(URLV, { waitUntil: 'networkidle0' });
  const out = await p.evaluate(() => {
    const im = document.images[0];
    return {
      contentType: document.contentType,
      hasParserError: !!document.querySelector('parsererror'),
      svgCount: document.querySelectorAll('svg').length,
      imgCount: document.images.length,
      imgNaturalWidth: im ? im.naturalWidth : null,
      bodyText: (document.body ? (document.body.innerText || '') : '').slice(0, 300)
    };
  });
  out.errors = errs;
  out.httpFailures = failed;
  await b.close();
  console.log(JSON.stringify(out));
})();
"""


def _run_single_file_probe(case, url, timeout=120):
    """单文件预览的真机探针：判定"是否错误页 / 图是否真的渲染出来"。

    与 `_run_browser_probe` **刻意分开**：画廊场景那套按 SCENARIO 走一大串 UI 量算，
    单文件只需三件事——内容类型、XML 解析错误、图片是否真的解码成功（`naturalWidth`）。
    缺依赖时 skip 而非 fail（同画廊口径）。
    """
    node, exe = shutil.which("node"), _chrome_exe()
    core = "/tmp/node_modules/puppeteer-core"
    if not (node and exe and os.path.isdir(core)):
        case.skipTest("缺 node / puppeteer-core / chrome-headless-shell（装在 /tmp）")
    js = (_JS_SINGLE_PROBE.replace("CORE", json.dumps(core))
          .replace("EXE", json.dumps(exe)).replace("URLV", json.dumps(url)))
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


_JS_WHEEL_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  await p.setViewport({ width: 1280, height: 800 });
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 160)));
  await p.goto(URLV, { waitUntil: 'load' });
  await p.evaluate(() => {
    const a = [...document.querySelectorAll('a[data-open]')].find(x => x.textContent === 'long.txt');
    if (!a) throw new Error('long.txt row missing');
    a.click();
  });
  await p.waitForSelector('.mn.pv-mode');
  await p.waitForFunction(() => {
    const e = document.querySelector('#pvBody pre.txt');
    return e && e.textContent.indexOf('line 499') >= 0;
  }, { timeout: 10000 });
  const box = await p.$eval('#pvBody pre.txt', e => {
    const r = e.getBoundingClientRect();
    return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
  });
  const before = await p.evaluate(() => ({
    pre: document.querySelector('#pvBody pre.txt').scrollTop,
    body: document.querySelector('#pvBody').scrollTop,
    content: document.querySelector('#content').scrollTop
  }));
  await p.mouse.move(box.x, box.y);
  await p.mouse.wheel({ deltaY: 600 });
  await new Promise(r => setTimeout(r, 400));
  const after = await p.evaluate(() => ({
    pre: document.querySelector('#pvBody pre.txt').scrollTop,
    body: document.querySelector('#pvBody').scrollTop,
    content: document.querySelector('#content').scrollTop
  }));
  console.log(JSON.stringify({ before, after, errors: errs }));
  await b.close();
})();
"""


def _run_wheel_probe(case, url, timeout=120):
    """灯箱文本预览的滚轮必须滚动 pre 自身，而不是被转发给列表。"""
    node, exe = shutil.which("node"), _chrome_exe()
    core = "/tmp/node_modules/puppeteer-core"
    if not (node and exe and os.path.isdir(core)):
        case.skipTest("缺 node / puppeteer-core / chrome-headless-shell（装在 /tmp）")
    js = (_JS_WHEEL_PROBE.replace("CORE", json.dumps(core))
          .replace("EXE", json.dumps(exe)).replace("URLV", json.dumps(url)))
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


_JS_MD_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  await p.setViewport({ width: 1280, height: 900 });
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  await p.goto(URLV, { waitUntil: 'load' });
  await p.evaluate(() => {
    const a = [...document.querySelectorAll('a[data-open]')].find(x => x.textContent === 'doc.md');
    if (!a) throw new Error('doc.md row missing');
    a.click();
  });
  await p.waitForSelector('.mn.pv-mode');
  await p.waitForFunction(() => document.querySelector('#pvBody .md'), { timeout: 5000 });
  const out = await p.evaluate(() => {
    const md = document.querySelector('#pvBody .md');
    const q = s => md.querySelector(s);
    const im = q('img');
    const sb = e => e ? { width: getComputedStyle(e).scrollbarWidth,
                          color: getComputedStyle(e).scrollbarColor } : null;
    return {
      h1: q('h1') ? q('h1').textContent : null,
      strong: q('strong') ? q('strong').textContent : null,
      em: q('em') ? q('em').textContent : null,
      del: q('del') ? q('del').textContent : null,
      inlineCode: q('p code') ? q('p code').textContent : null,
      preCode: q('pre code') ? q('pre code').textContent : null,
      tableRows: md.querySelectorAll('table tr').length,
      tasks: md.querySelectorAll('input[type=checkbox]').length,
      taskChecked: md.querySelector('input[type=checkbox]')
        ? md.querySelector('input[type=checkbox]').checked : null,
      nested: md.querySelectorAll('ul ul li').length,
      imgW: im ? im.naturalWidth : null,
      imgSrc: im ? im.getAttribute('src') : null,
      xss: document.documentElement.dataset.xss || null,
      jsLinks: md.querySelectorAll('a[href^="javascript:"]').length,
      rawImg: md.querySelector('img[src="x"]') ? 1 : 0,
      setext: q('h2') ? q('h2').textContent : null,
      hardBreak: q('p br') ? 1 : 0,
      fnRef: q('sup.fnref') ? q('sup.fnref').textContent : null,
      fnBack: q('.md-footnotes .fn-back') ? q('.md-footnotes .fn-back').getAttribute('href') : null,
      fnStrong: q('.md-footnotes strong') ? q('.md-footnotes strong').textContent : null,
      fnRawImg: q('.md-footnotes img[src="x"]') ? 1 : 0,
      refHref: (function(){var a=md.querySelector('a[href="https://example.com/path"]');return a?a.textContent:null;})(),
      lang: q('pre[data-lang]') ? q('pre[data-lang]').getAttribute('data-lang') : null,
      tokK: q('pre .tok-k') ? q('pre .tok-k').textContent : null,
      tokN: q('pre .tok-n') ? q('pre .tok-n').textContent : null,
      scroll: { md: sb(md), pre: sb(q('pre')), table: sb(q('.md-table')) }
    };
  });
  out.errors = errs;
  console.log(JSON.stringify(out));
  await b.close();
})();
"""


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


def _run_md_probe(case, url, timeout=120):
    node, exe = shutil.which("node"), _chrome_exe()
    core = "/tmp/node_modules/puppeteer-core"
    if not (node and exe and os.path.isdir(core)):
        case.skipTest("缺 node / puppeteer-core / chrome-headless-shell（装在 /tmp）")
    js = (_JS_MD_PROBE.replace("CORE", json.dumps(core))
          .replace("EXE", json.dumps(exe)).replace("URLV", json.dumps(url)))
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


_JS_EXTRAS_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e)));
  await p.setViewport({ width: 1440, height: 900 });
  await p.goto(URLV, { waitUntil: 'networkidle0' });
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const open = async (name) => {
    await p.evaluate(n => {
      const a = [...document.querySelectorAll('a[data-open]')].find(x => x.textContent === n);
      if (!a) throw new Error(n + ' row missing');
      a.click();
    }, name);
    await p.waitForFunction(() => {
      const e = document.querySelector('#pvBody pre.txt');
      return e && e.textContent.length > 20;
    }, { timeout: 5000 });
    await wait(250);
  };
  const text = () => p.$eval('#pvBody pre.txt', e => e.textContent);
  const info = () => p.evaluate(() => {
    const refl = document.getElementById('lbReflow');
    const win = document.querySelector('.win').getBoundingClientRect();
    return {
      reflowHidden: refl.hidden, reflowText: refl.textContent,
      reflowPressed: refl.getAttribute('aria-pressed'),
      winW: Math.round(win.width), winH: Math.round(win.height),
      tb: getComputedStyle(document.querySelector('.tb')).display,
      sd: getComputedStyle(document.querySelector('.sd')).display,
      fullClass: document.documentElement.classList.contains('pv-full'),
      fullPressed: document.getElementById('lbFull').getAttribute('aria-pressed'),
      resizer: getComputedStyle(document.getElementById('pvResizer')).display
    };
  });
  const out = {};
  await open('prose.txt');
  out.prose = await text();
  out.normal = await info();
  await p.click('#lbReflow');
  await wait(200);
  out.raw = await text();
  out.toggled = await info();
  await p.click('#lbReflow');
  await wait(200);
  out.again = await text();
  await p.click('#lbFull');
  await wait(300);
  out.full = await info();
  await p.keyboard.press('Escape');
  await wait(300);
  out.afterEsc = await info();
  await open('code.txt');
  out.code = await text();
  await open('cn.txt');
  out.cn = await text();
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


_JS_DIR_TREE_PROBE = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e)));
  await p.setViewport({ width: 1440, height: 900 });
  await p.goto(URLV, { waitUntil: 'networkidle0' });
  await p.waitForSelector('#fDir .frow', { timeout: 5000 });
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const current = () => p.$$eval('#fDir .frow.on', a => a.length
    ? (a[0].getAttribute('data-v') || '') : null);
  const labels = () => p.$$eval('#fDir .frow .lb2 bdi', a => a.map(x => x.textContent));
  const waitCur = suf => p.waitForFunction(s => {
    const e = document.querySelector('#fDir .frow.on');
    return !!e && (e.getAttribute('data-v') || '').endsWith(s);
  }, { timeout: 5000 }, suf);
  const rowBy = label => `[...document.querySelectorAll('#fDir .frow')].find(x => {
    const b = x.querySelector('.lb2 bdi');
    return b && b.textContent === ${JSON.stringify(label)};
  })`;
  const clickRow = label => p.evaluate(l => {
    const r = [...document.querySelectorAll('#fDir .frow')].find(x => {
      const b = x.querySelector('.lb2 bdi');
      return b && b.textContent === l;
    });
    if (!r) throw new Error('row ' + l + ' missing');
    r.click();
  }, label);
  const out = {};
  out.initial = await current();
  out.initialLabels = await labels();
  out.rootCaret = await p.evaluate(() => {
    const car = document.querySelector('#fDir .frow .car[data-root-tree]');
    if (!car) return null;
    const row = car.closest('.frow');
    const label = row.querySelector('.lb2 bdi').textContent;
    const cls = car.className;
    car.click();
    return { label, cls };
  });
  await wait(250);
  out.rootOpen = { cur: await current(), labels: await labels() };
  out.guides = await p.evaluate(() => {
    const gs = [...document.querySelectorAll('#fDir .frow .guides')];
    const rows = gs.map(g => g.closest('.frow'));
    return { count: gs.length,
             lines: gs.reduce((n, g) => n + g.querySelectorAll('.gv,.gh').length, 0),
             depths: rows.map(r => r.getAttribute('data-depth')) };
  });
  out.guideOverlap = await p.evaluate(() => {
    let max = 0;
    document.querySelectorAll('#fDir .frow[data-depth="1"]').forEach(r => {
      const gh = r.querySelector('.guides .gh'), car = r.querySelector('.car');
      if (!gh || !car) return;
      max = Math.max(max, Math.round(gh.getBoundingClientRect().right - car.getBoundingClientRect().left));
    });
    return max;
  });
  await clickRow('./a');
  await waitCur('/a');
  out.a = { cur: await current(), labels: await labels() };
  await clickRow('./b');
  await waitCur('/b');
  out.b = { cur: await current(), labels: await labels() };
  await clickRow('./a');
  await waitCur('/a');
  out.aAgain = { cur: await current(), labels: await labels() };
  await clickRow('./a');
  await wait(250);
  out.aCollapsed = { cur: await current(), labels: await labels() };
  await p.evaluate(() => {
    const r = [...document.querySelectorAll('#fDir .frow')].find(x => {
      const b = x.querySelector('.lb2 bdi');
      return b && b.textContent === './a';
    });
    const c = r && r.querySelector('.car[data-tree]');
    if (!c) throw new Error('caret missing');
    c.click();
  });
  await wait(250);
  out.aCaret = { cur: await current(), labels: await labels() };
  await clickRow('./empty');
  await waitCur('/empty');
  out.empty = {
    cur: await current(),
    labels: await labels(),
    leaf: await p.evaluate(() => {
      const r = [...document.querySelectorAll('#fDir .frow')].find(x => {
        const b = x.querySelector('.lb2 bdi');
        return b && b.textContent === './empty';
      });
      const car = r && r.querySelector('.car');
      return { cls: car ? car.className : null,
               hasTree: !!(car && car.getAttribute('data-tree')),
               visibility: car ? getComputedStyle(car).visibility : null };
    })
  };
  await p.evaluate(() => document.querySelector('#fDir .frow').click());
  await p.waitForFunction(() => {
    const e = document.querySelector('#fDir .frow.on');
    return !!e && (e.getAttribute('data-v') || '') === '';
  }, { timeout: 5000 });
  out.root = { cur: await current() };
  const resizer = await p.$('#sdResizer');
  const rbox = resizer && await resizer.boundingBox();
  const w0 = await p.$eval('#sidebar', e => Math.round(e.getBoundingClientRect().width));
  let w1 = w0;
  if (rbox) {
    await p.mouse.move(rbox.x + rbox.width / 2, rbox.y + rbox.height / 2);
    await p.mouse.down();
    await p.mouse.move(rbox.x + rbox.width / 2 + 40, rbox.y + rbox.height / 2, { steps: 5 });
    await p.mouse.up();
    await wait(250);
    w1 = await p.$eval('#sidebar', e => Math.round(e.getBoundingClientRect().width));
  }
  out.resize = { w0, w1,
    stored: await p.evaluate(() => localStorage.getItem('peek-side-w')),
    display: await p.evaluate(() => getComputedStyle(document.getElementById('sdResizer')).display) };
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


_JS_MOBILE_CMD_FONT = r"""
const puppeteer = require(CORE);
(async () => {
  const b = await puppeteer.launch({ executablePath: EXE,
    args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const p = await b.newPage();
  const errs = [];
  p.on('pageerror', e => errs.push(String(e).slice(0, 200)));
  async function at(width) {
    await p.setViewport({ width: width, height: 900, deviceScaleFactor: 1 });
    await p.goto(URLV, { waitUntil: 'networkidle0' });
    await p.waitForSelector('#q');
    const before = await p.evaluate(() =>
      getComputedStyle(document.getElementById('q')).fontSize);
    await p.focus('#q');
    await new Promise(r => setTimeout(r, 50));
    const after = await p.evaluate(() =>
      getComputedStyle(document.getElementById('q')).fontSize);
    return { before: before, after: after };
  }
  const mobile = await at(390);
  const desktop = await at(1280);
  console.log(JSON.stringify({ mobile: mobile.before, mobileAfterFocus: mobile.after,
                               desktop: desktop.before, errors: errs }));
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


class TestPreviewExtrasBrowser(PreviewTestBase):
    """.txt reflow 与预览全屏（真浏览器）。"""

    def test_browser_txt_reflow_and_fullscreen(self):
        d = os.path.join(self._tmp.name, "extras")
        os.makedirs(d)
        prose = (
            "Sir Walter Elliot, of Kellynch Hall, in Somersetshire, was a man who,\n"
            "for his own amusement, never took up any book but the Baronetage; there\n"
            "he found occupation for an idle hour, and consolation in a distressed\n"
            "one; there his faculties were roused into admiration and respect.\n\n"
            "This is the second paragraph, also hard wrapped at about seventy columns\n"
            "so that without reflow the right side of the preview stays empty even in\n"
            "a wide fullscreen window; the toggle should join these lines.\n"
        )
        code = (
            "def hello(name):\n    return {'ok': True, 'name': name}\n\n"
            "for i in range(3):\n    print(i, hello('x'))\n"
        )
        cn = (
            "宁荣两府人物众多故事从姑苏阊门十里街仁清巷葫芦庙旁住着的甄士隐说起。\n"
            "他禀性恬淡不以功名为念每日观花修竹酌酒吟诗倒也算是神仙一流人品。\n"
        )
        with open(os.path.join(d, "prose.txt"), "w", encoding="utf-8") as fh:
            fh.write(prose)
        with open(os.path.join(d, "code.txt"), "w", encoding="utf-8") as fh:
            fh.write(code)
        with open(os.path.join(d, "cn.txt"), "w", encoding="utf-8") as fh:
            fh.write(cn)
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.addCleanup(ds.shutdown_preview)      # ttl=0 不会自关；显式收尸防残留
        self.assertTrue(res["success"], res)
        js = _JS_EXTRAS_PROBE.replace("URLV", json.dumps(res["url"]))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        # 默认 reflow：两段各 4/3 行被合并，换行数明显减少；切换 raw 后还原
        self.assertLess(r["prose"].count("\n"), prose.count("\n") - 2, r["prose"])
        self.assertEqual(r["raw"].strip(), prose.strip())
        self.assertEqual(r["again"].strip(), r["prose"].strip())
        self.assertEqual(r["normal"]["reflowPressed"], "true")
        self.assertEqual(r["toggled"]["reflowPressed"], "false")
        # 代码块在启发式下保持原样
        self.assertEqual(r["code"].strip(), code.strip())
        # 中文硬折行按显示宽度合并，且边界不插空格
        self.assertIn("甄士隐说起。他禀性", r["cn"])
        # 全屏：视口铺满、顶栏/侧栏隐藏；Esc 退出
        self.assertTrue(r["full"]["fullClass"])
        self.assertEqual(r["full"]["fullPressed"], "true")
        self.assertEqual(r["full"]["tb"], "none")
        self.assertEqual(r["full"]["sd"], "none")
        self.assertEqual((r["full"]["winW"], r["full"]["winH"]), (1440, 900))
        self.assertEqual(r["full"]["resizer"], "none")       # 全屏隐藏拖拽条
        self.assertFalse(r["afterEsc"]["fullClass"])
        self.assertEqual(r["afterEsc"]["tb"], "flex")
        # 平铺壳默认全视口，不再有“小窗”状态
        self.assertEqual(r["normal"]["winW"], 1440)
        self.assertEqual(r["afterEsc"]["winW"], 1440)
        self.assertNotEqual(r["normal"]["resizer"], "none")
        self.assertNotEqual(r["afterEsc"]["resizer"], "none")


    def test_browser_dir_single_click_tree(self):
        """DIR 非当前一次进入、当前收起；caret 只展开/收起；叶子暗点。"""
        d = os.path.join(self._tmp.name, "tree")
        for sub in ("a/a1", "b/b1", "empty"):
            os.makedirs(os.path.join(d, sub))
        with open(os.path.join(d, "root.txt"), "w", encoding="utf-8") as fh:
            fh.write("root\n")
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.addCleanup(ds.shutdown_preview)
        self.assertTrue(res["success"], res)
        js = _JS_DIR_TREE_PROBE.replace("URLV", json.dumps(res["url"]))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["initial"], "")
        self.assertNotIn("./a", r["initialLabels"], "单根默认折叠")
        self.assertIsNotNone(r["rootCaret"])
        self.assertEqual(r["rootCaret"]["cls"], "car live")
        self.assertEqual(r["rootOpen"]["cur"], "")
        self.assertIn("./a", r["rootOpen"]["labels"])
        self.assertGreater(r["guides"]["count"], 0, "DIR 行应有 guide 层")
        self.assertGreater(r["guides"]["lines"], 0, "guide 应画出线")
        self.assertIn("1", r["guides"]["depths"])
        self.assertLessEqual(r["guideOverlap"], 1, "横线不得穿过展开符")
        self.assertNotEqual(r["resize"]["display"], "none", "PC 显示拖拽条")
        self.assertGreater(r["resize"]["w1"], r["resize"]["w0"], "拖拽应加宽侧栏")
        self.assertEqual(r["resize"]["stored"], str(r["resize"]["w1"]))
        self.assertTrue(r["a"]["cur"].endswith("/a"))
        self.assertIn("./a1", r["a"]["labels"])
        self.assertTrue(r["b"]["cur"].endswith("/b"))
        # 关键回归：a 已展开但不是当前；旧行为第一次只收起，不会进入
        self.assertTrue(r["aAgain"]["cur"].endswith("/a"),
                        "展开的非当前目录必须一次单击进入: %s" % r["aAgain"])
        self.assertIn("./a1", r["aAgain"]["labels"])
        # 当前目录再点 = 收起，不导航
        self.assertTrue(r["aCollapsed"]["cur"].endswith("/a"))
        self.assertNotIn("./a1", r["aCollapsed"]["labels"])
        # caret 只展开/收起，不导航
        self.assertTrue(r["aCaret"]["cur"].endswith("/a"))
        self.assertIn("./a1", r["aCaret"]["labels"])
        # 无子目录的叶子：一次进入；caret 槽显示暗点，不是可点箭头
        self.assertTrue(r["empty"]["cur"].endswith("/empty"))
        self.assertEqual(r["empty"]["leaf"]["cls"], "car leaf")
        self.assertFalse(r["empty"]["leaf"]["hasTree"])
        self.assertNotEqual(r["empty"]["leaf"]["visibility"], "hidden")
        # 顶部根行单击回根
        self.assertEqual(r["root"]["cur"], "")


_MD_NODE_SHIM = r"""
/* 最小 DOM shim —— 只满足模板 Markdown 区块用到的 API。*/
function _mdShimEl(tag){
  var o={tagName:tag,nodeType:1,childNodes:[],_attrs:{},style:{},className:"",
    textContent:"",
    appendChild:function(n){this.childNodes.push(n);return n;},
    setAttribute:function(k,v){this._attrs[k]=String(v);},
    getAttribute:function(k){
      if(k==="href"&&this.href!==undefined)return this.href;
      return Object.prototype.hasOwnProperty.call(this._attrs,k)
        ? this._attrs[k] : null;}};
  return o;
}
var document={
  createElement:_mdShimEl,
  createTextNode:function(t){return {nodeType:3,textContent:String(t)};},
  createDocumentFragment:function(){return _mdShimEl("#fragment");},
  querySelector:function(){return null;}
};
"""

_MD_NODE_DRIVER = r"""
function _mdWalk(node,visit){
  if(node.nodeType===3)return;
  visit(node);
  (node.childNodes||[]).forEach(function(child){_mdWalk(child,visit);});
}
function _mdText(node){
  if(node.nodeType===3)return node.textContent;
  var out=String(node.textContent||"");
  (node.childNodes||[]).forEach(function(child){out+=_mdText(child);});
  return out;
}
function _mdAll(node,tag){
  var out=[];
  _mdWalk(node,function(el){if(el.tagName===tag)out.push(el);});
  return out;
}
var report={};
try{
  var base="http://127.0.0.1:9/T/raw/r1/";
  var sample=[
    "# Title","",
    "**bold** *em* `code` ~~del~~","",
    "- [x] done","- item","",
    "| A | B |","|---|---|","| 1 | 2 |","",
    "```js","const x = 1;","```","",
    "![pic](pic.png)","",
    "[rel](sub/page.html)","",
    "[ok](https://example.com/a)","",
    "[bad](javascript:alert(1))","",
    "<img src=x onerror=alert(1)>"].join("\n");
  var root=mdRender(sample,base);
  report.h1=_mdText(_mdAll(root,"h1")[0]);
  report.strong=_mdText(_mdAll(root,"strong")[0]);
  report.em=_mdText(_mdAll(root,"em")[0]);
  report.code=_mdText(_mdAll(root,"code")[0]);
  report.del=_mdText(_mdAll(root,"del")[0]);
  report.preLang=_mdAll(root,"pre")[0]._attrs["data-lang"];
  report.preText=_mdText(_mdAll(root,"pre")[0]);
  report.tasks=_mdAll(root,"input").length;
  report.taskChecked=_mdAll(root,"input")[0].checked;
  report.imgs=_mdAll(root,"img").length;
  report.imgSrc=_mdAll(root,"img")[0].src;
  report.tableRows=_mdAll(root,"tr").length;
  report.hrefs=_mdAll(root,"a").map(function(a){return a.href;});
  report.text=_mdText(root);
}catch(e){report.error=String(e&&e.stack||e);}
try{
  var t0=Date.now();
  var r1=mdRender("[".repeat(20000),"");
  report.bracketMs=Date.now()-t0;
  report.bracketLen=_mdText(r1).length;
}catch(e){report.bracketError=String(e&&e.stack||e);}
try{
  var t1=Date.now();
  var r2=mdRender("a"+"`".repeat(20000),"");
  report.backtickMs=Date.now()-t1;
  report.backtickLen=_mdText(r2).length;
}catch(e){report.backtickError=String(e&&e.stack||e);}
console.log(JSON.stringify(report));
"""


class TestMarkdownWorkBudgetNode(unittest.TestCase):
    """Markdown 解析工作量预算/索引——用真 node 执行模板里的新代码。

    真浏览器用例（`TestMarkdownRenderBrowser`）依赖 `/tmp` 的 puppeteer，本机常缺失；
    这里从 `shell.html` 抽出 Markdown 区块，在 node + 最小 DOM shim 里**真实执行**
    `mdRender`：既验病态输入不再 O(n²)（缺陷态 2 万个未闭合 `[`/反引号实测 4.3s/4.5s，
    新实现 16ms/19ms），也验正常输出与 安全/结构语义不变。
    """

    @staticmethod
    def _template_source():
        root = os.path.dirname(os.path.abspath(ds.__file__))
        path = os.path.join(root, "src", "peekserver", "templates", "shell.html")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                return fh.read()
        return getattr(ds, "_INDEX_TEMPLATE", "")

    def _markdown_block(self):
        source = self._template_source()
        start = source.find("/* ---------- Markdown")
        end = source.find("/* ---------- 灯箱")
        self.assertGreaterEqual(start, 0, "模板缺少 Markdown 区块起始标记")
        self.assertGreater(end, start, "模板缺少 Markdown 区块结束标记")
        return source[start:end]

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_markdown_budget_and_normal_output(self):
        """2 万未闭合 `[`/反引号 <1s；正常样例输出/安全语义不变。"""
        block = self._markdown_block()
        # 抽出的必须是新实现（预算/索引缺失说明模板或构建产物没同步，不能静默略过）
        for needle in ("_MD_BUDGET", "_mdBracketIndex", "_mdBacktickIndex", "mdOver"):
            self.assertIn(needle, block)
        with tempfile.TemporaryDirectory() as tmp:
            script = os.path.join(tmp, "md_probe.js")
            with open(script, "w", encoding="utf-8") as fh:
                fh.write(_MD_NODE_SHIM + block + _MD_NODE_DRIVER)
            proc = subprocess.run([shutil.which("node"), script],
                                  capture_output=True, text=True, timeout=90)
        self.assertEqual(proc.returncode, 0, proc.stderr[-3000:])
        report = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertNotIn("error", report)
        # 正常样例：结构与文本
        self.assertEqual(report["h1"], "Title")
        self.assertEqual(report["strong"], "bold")
        self.assertEqual(report["em"], "em")
        self.assertEqual(report["code"], "code")
        self.assertEqual(report["del"], "del")
        self.assertEqual(report["preLang"], "js")
        self.assertIn("const x = 1;", report["preText"])
        self.assertEqual(report["tasks"], 1)
        self.assertTrue(report["taskChecked"])
        self.assertEqual(report["tableRows"], 2)
        # 相对图片按 base 解析；原始 HTML 只当文本（不产生额外 img 节点）
        self.assertEqual(report["imgs"], 1)
        self.assertEqual(report["imgSrc"], "http://127.0.0.1:9/T/raw/r1/pic.png")
        self.assertIn("onerror", report["text"])
        # URL 白名单：相对链接解析、https 保留、javascript: 丢弃（标签文本保留）
        self.assertEqual(sorted(report["hrefs"]), [
            "http://127.0.0.1:9/T/raw/r1/sub/page.html",
            "https://example.com/a"])
        self.assertNotIn("javascript:", " ".join(report["hrefs"]))
        self.assertIn("bad", report["text"])
        # 病态输入：必须快速返回且不丢字符（缺陷态旧实现 4s+ 已证实）
        self.assertNotIn("bracketError", report)
        self.assertLess(report["bracketMs"], 1000, report)
        self.assertEqual(report["bracketLen"], 20000)
        self.assertNotIn("backtickError", report)
        self.assertLess(report["backtickMs"], 1000, report)
        self.assertEqual(report["backtickLen"], 20001)


class TestMarkdownRenderBrowser(PreviewTestBase):
    """CommonMark 子集渲染 + XSS 边界（真浏览器）。"""

    def test_browser_markdown_render_and_xss(self):
        d = os.path.join(self._tmp.name, "md")
        os.makedirs(d)
        with open(os.path.join(d, "pic.png"), "wb") as fh:
            fh.write(_real_png_bytes())
        with open(os.path.join(d, "doc.md"), "w", encoding="utf-8") as fh:
            fh.write(
                "# Title\n\n"
                "**bold** *em* `code` ~~del~~\n\n"
                "- [x] done\n- item\n  - nested\n\n"
                "1. one\n2. two\n\n"
                "> quote\n\n"
                "| A | B |\n|---|---|\n| 1 | 2 |\n\n"
                "```js\nconst x = 1;\n```\n\n"
                "![pic](pic.png)\n\n"
                "Setext Two\n----------\n\n"
                "Foot[^f1] hard  \nline.\n\n"
                "[ref link][r1]\n\n"
                "<img src=x onerror=\"document.documentElement.dataset.xss='img'\">\n\n"
                "[bad](javascript:document.documentElement.dataset.xss='link')\n\n"
                "[bad2][r2]\n\n"
                "[^f1]: note **bold** <img src=x onerror=\"document.documentElement.dataset.xss='fn'\">\n\n"
                "[r1]: https://example.com/path \"T\"\n\n"
                "[r2]: javascript:document.documentElement.dataset.xss='ref'\n"
            )
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        r = _run_md_probe(self, res["url"])
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["h1"], "Title")
        self.assertEqual(r["strong"], "bold")
        self.assertEqual(r["em"], "em")
        self.assertEqual(r["del"], "del")
        self.assertEqual(r["inlineCode"], "code")
        self.assertIn("const x = 1;", r["preCode"])
        self.assertEqual(r["tableRows"], 2)
        self.assertEqual(r["tasks"], 1)
        self.assertTrue(r["taskChecked"])
        self.assertEqual(r["nested"], 1)
        self.assertGreater(r["imgW"], 0, "相对图片必须按 rb 解析并真的解码")
        self.assertIsNone(r["xss"], "原始 HTML / javascript: 不得执行")
        self.assertEqual(r["jsLinks"], 0)
        self.assertEqual(r["rawImg"], 0)
        self.assertEqual(r["fnRawImg"], 0)
        self.assertEqual(r["setext"], "Setext Two")
        self.assertEqual(r["hardBreak"], 1)
        self.assertEqual(r["fnRef"], "[1]")
        self.assertEqual(r["fnBack"], "#fnref-1")
        self.assertEqual(r["fnStrong"], "bold")
        self.assertEqual(r["refHref"], "ref link")
        self.assertEqual(r["lang"], "js")
        self.assertEqual(r["tokK"], "const")
        self.assertEqual(r["tokN"], "1")
        for key in ("md", "pre", "table"):
            self.assertEqual(r["scroll"][key]["width"], "thin",
                             "%s 应使用同一套细滚动条" % key)
            self.assertTrue("0, 0, 0, 0" in r["scroll"][key]["color"]
                            or "transparent" in r["scroll"][key]["color"],
                            "%s 滚动条默认应隐形: %s"
                            % (key, r["scroll"][key]["color"]))


class TestPreviewPageBrowser(PreviewTestBase):
    """ /：真实浏览器行为（几何、交互、响应式）。

    依赖装在 `/tmp`（`puppeteer-core` + `chrome-headless-shell`， §2「布局回归用真机
    量算」）；缺依赖时 **skip 而非 fail**（保住零依赖环境的 CI 三件套）。
    """

    SCENARIOS = {}

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.SCENARIOS = {}

    def _probe(self, scenario):
        if scenario in TestPreviewPageBrowser.SCENARIOS:
            return TestPreviewPageBrowser.SCENARIOS[scenario]
        if scenario == "shell":                        # 外壳滚动模型需要长列表
            d = os.path.join(self._tmp.name, "shell")
            os.makedirs(d, exist_ok=True)
            for i in range(40):
                self._write(os.path.join("shell", "f%02d.txt" % i), b"x")
            res = ds.serve_preview_files([d], ttl_minutes=0)
            self.assertTrue(res["success"], res)
            report = _run_browser_probe(self, scenario, res["url"], extra_env=_HOVER_CAPABLE)
            TestPreviewPageBrowser.SCENARIOS[scenario] = report
            return report
        if scenario == "mobile":                       # 手机场景需要 文件 + 目录
            d = os.path.join(self._tmp.name, "mob")
            os.makedirs(os.path.join(d, "子目录"), exist_ok=True)
            for i in range(3):
                self._write(os.path.join("mob", "f%d.txt" % i), b"x")
            self._write(os.path.join("mob", "子目录", "内.txt"), b"y")
            res = ds.serve_preview_files([d], ttl_minutes=0)
            self.assertTrue(res["success"], res)
            report = _run_browser_probe(self, scenario, res["url"])
            TestPreviewPageBrowser.SCENARIOS[scenario] = report
            return report
        if scenario == "zip":                          # 批量下载要文本 + 二进制
            d = os.path.join(self._tmp.name, "zip")
            os.makedirs(d, exist_ok=True)
            self._write(os.path.join("zip", "note.md"), "hello peek ".encode() * 2000)
            self._write(os.path.join("zip", "blob.bin"), bytes(range(256)) * 200)
            res = ds.serve_preview_files([d], ttl_minutes=0)
            self.assertTrue(res["success"], res)
            dl = os.path.join(self._tmp.name, "downloads")
            os.makedirs(dl, exist_ok=True)
            report = _run_browser_probe(self, scenario, res["url"],
                                        extra_env={"PEEK_PROBE_DL": dl})
            TestPreviewPageBrowser.SCENARIOS[scenario] = report
            return report
        d = os.path.join(self._tmp.name, "mix")
        os.makedirs(d, exist_ok=True)
        self._write(os.path.join("mix", "big.png"), b"\x89PNG\r\n\x1a\n" + b"x" * 400)
        self._write(os.path.join("mix", "mid.png"), b"\x89PNG\r\n\x1a\n" + b"x" * 200)
        self._write(os.path.join("mix", "note.txt"), b"hi")
        self._write(os.path.join("mix", "small.txt"), b"hello")
        self._write(os.path.join("mix", "page.html"), b"<html><body>hi</body></html>")
        self._write(os.path.join("mix", "pack.zip"), b"PK\x03\x04")
        if scenario == "media":                        # 真 WAV（可解码）+ 无效 mp4（验回退）
            self._write(os.path.join("mix", "提示音.wav"), _wav_bytes())
            self._write(os.path.join("mix", "假视频.mp4"), b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 400)
        if scenario == "folders":                      # 目录导航需要一层子目录
            os.makedirs(os.path.join(d, "子"), exist_ok=True)
            self._write(os.path.join("mix", "子", "子文件.txt"), b"child")
        if scenario == "icons":                        # 七个类型桶都要有代表
            os.makedirs(os.path.join(d, "图集"), exist_ok=True)
            self._write(os.path.join("mix", "未识别.bin"), b"\x00\x01\x02" + b"x" * 30)
            self._write(os.path.join("mix", "影片.mp4"), b"\x00\x00\x00\x18ftypmp42")
            self._write(os.path.join("mix", "声音.mp3"), b"ID3")
            self._write(os.path.join("mix", "镜像.iso"), b"\x00" + b"CD001")
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        report = _run_browser_probe(self, scenario, res["url"],
                                    extra_env=(_HOVER_CAPABLE if scenario == "html" else None))
        TestPreviewPageBrowser.SCENARIOS[scenario] = report
        return report

    def test_browser_render_filter_sort_and_empty(self):
        """/11/12/20/21/22/24/25：单一管线——渲染、计数、类型筛选+chips、
        搜索防抖、清除、表头排序、视图切换、空态隐藏分页。"""
        r = self._probe("render")
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        self.assertEqual(r["initial"]["rows"], 6)
        self.assertEqual(r["initial"]["count"], "total 6 · dirs 0 · shown 6")
        self.assertTrue(r["initial"]["pagerShown"])
        self.assertEqual(r["byType"]["rows"], 2)                    # 2 张图
        self.assertTrue(any("image" in c for c in r["byType"]["chips"]),
                        "已激活筛选应显示为 chip: %s" % r["byType"]["chips"])
        self.assertTrue(r["clearDefault"], "无筛选时 filters 的 clear 应隐藏")
        self.assertTrue(r["clearAfterType"], "只有类型筛选时 clear 也隐藏")
        self.assertFalse(r["clearAfterSearch"], "搜索词非空时 clear 应出现")
        self.assertEqual(r["byType"]["count"], "total 6 · dirs 0 · shown 2")  # 唯一计数真值
        self.assertEqual(r["bySearch"]["rows"], 2)                  # 类型+搜索 AND
        self.assertEqual(r["afterClear"]["rows"], 2)                # 只清搜索，类型仍生效
        self.assertTrue(any("image" in c for c in r["afterClear"]["chips"]),
                        "清搜索词不应移除类型 chip")
        # 空 TYPE 行隐藏；只剩当前目录实际存在的类型
        self.assertEqual(r["sidebarLabels"], ["all", "image", "text", "html", "other"])
        self.assertEqual(r["sidebarCounts"], ["6", "2", "2", "1", "1"])
        self.assertEqual(r["bySearch"]["sidebarLabels"], r["sidebarLabels"],
                         "搜索不应让已有 TYPE 行消失")
        self.assertEqual(r["bySearch"]["sidebarCounts"][1], "2")   # image
        self.assertEqual(r["bySearch"]["sidebarCounts"][2], "0")   # text 计数可随搜索变 0
        self.assertEqual(r["cbx"], {"appearance": "none", "w": "14px", "radius": "0px"})  # 方角
        self.assertEqual(r["iconCells"], 6)          # 每个文件都有前导类型图标
        self.assertEqual(r["nameAligned"], 1)        # 所有名称左边缘一致
        self.assertTrue(r["hrefStable"], "客户端操作不得触发页面导航")
        self.assertEqual(r["lbFilteredIdx"], "1 / 2", "灯箱导航集合应为过滤结果")
        self.assertEqual(r["bySize"]["first"], "big.png")           # 大小列首点 → 降序
        self.assertEqual(r["bySize"]["dir"], "desc")
        self.assertEqual(r["grid"]["cards"], 6)                     # 网格与列表同一集合
        self.assertTrue(r["empty"]["hasEmpty"])
        self.assertTrue(r["empty"]["pagerShown"])                   # footer 常驻（0 items）
        # 清除后仍在网格视图（空态点"清除筛选"不应改变视图）
        self.assertEqual(r["afterEmptyClear"]["cards"], 6)

    def test_browser_paths_button_follows_selection(self):
        """marks 退役后，选中项出现 `paths`（复制绝对路径）入口。"""
        r = self._probe("render")
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        self.assertTrue(r["paths"]["exists"], "应存在 #pathsBtn")
        self.assertTrue(r["paths"]["hiddenAtStart"], "0 选中时应隐藏")
        self.assertTrue(r["paths"]["visibleAfterPick"], "选中后应出现")

    def test_browser_list_checkbox_aligned_with_type_icon(self):
        """ / 列表勾选框与类型图标同一条垂直中心线（偏差 ≤1px）。

        缺陷态：`.cbx` 是 inline-block、默认 `vertical-align:baseline`；表格单元格把它
        放在基线上，基线下方还有字体下沿空间，实测中心线高出类型图标 **2.83px**。
        修复：`#content table.filelist .cbx{vertical-align:middle}`。本用例在旧行为上
        应 FAIL（−2.83px），修复后为 0.00px。"""
        r = self._probe("render")
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        geom = r["pickGeom"]
        self.assertLessEqual(abs(geom["diff"]), 1.0,
                             "勾选框与类型图标中心线偏差过大（应 ≤1px）: %s" % geom)
        # 标题栏全选框与行勾选框同一条垂直中心线（旧版差 +4px）
        self.assertLessEqual(abs(geom["xdiff"]), 1.0,
                             "全选框与行勾选框中心线偏差过大（应 ≤1px）: %s" % geom)

    def test_browser_topbar_icons_flat_and_tight(self):
        """顶栏 refresh/theme 去框扁平；按钮间距 4px、字形边缘 12px；theme 为线稿对比圆。

        缺陷态（0.6.4）：两个 24px 按钮各带边框/底色、flex gap 12px → 字形边缘 20px；
        theme 是唯一实心半圆。修复后按钮间距 4px（32px 命中区恰好相接不重叠）。
        顶栏整行文字由同一条规则上移 1.5px（测试用 token 置 0/恢复对照）。"""
        r = self._probe("render")
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        icons = r["topbarIcons"]
        for g in icons["gaps"]:
            self.assertLessEqual(abs(g - 4), 1.0, "图标按钮间距应为 4px: %s" % icons)
        for g in icons["glyphGaps"]:
            self.assertLessEqual(abs(g - 12), 1.0, "图标字形边缘间距应为 12px: %s" % icons)
        self.assertEqual(icons["border"], "rgba(0, 0, 0, 0)", "图标按钮不得有边框: %s" % icons)
        self.assertEqual(icons["background"], "rgba(0, 0, 0, 0)", "图标按钮不得有底色: %s" % icons)
        self.assertEqual(icons["themePath"], "M12 4v16", "theme 应为线稿对比圆: %s" % icons)
        text = r["topbarText"]
        for key in ("brand", "path", "ttl"):
            self.assertIsNotNone(text[key], "顶栏 %s 文字应可量测: %s" % (key, text))
            self.assertLessEqual(abs(text[key] + 1.5), 0.75,
                                 "顶栏 %s 文字应由整行规则上移 1.5px: %s"
                                 % (key, text))


    def test_browser_batch_zip_download(self):
        """真勾选 → 真点「批量下载」→ 真发 POST /zip → 归档落到磁盘（PK 魔数）。

        条目名/压缩方式/白名单由 `TestBatchZipDownload` 的契约用例把关；真机只验**客户端接线
        与浏览器落盘**——刻意走隐藏表单导航（fetch→blob() 会把整个归档读进内存）。"""
        r = self._probe("zip")
        self.assertEqual(r.get("errors"), [], "页面不得有 JS 错误")
        self.assertTrue(r["sel"]["bar"])
        self.assertEqual(r["sel"]["n"], "[2]")
        self.assertEqual(r["zip"]["keys"], 2, "隐藏表单应带上两个勾选 key")
        self.assertIn("/zip", r["zip"]["url"])
        self.assertIn("/zip", r["zip"]["action"])
        self.assertIn("正在打包", r["zip"]["toast"])
        self.assertTrue(r.get("zipFile"), "浏览器应把归档落盘（zipFile=%r, cdpError=%r）"
                        % (r.get("zipFile"), r.get("cdpError")))
        self.assertTrue(r["zipFile"]["isPK"], "落盘文件应以 zip 的 PK 魔数开头")
        self.assertGreater(r["zipFile"]["size"], 100)

    def test_browser_folder_navigation(self):
        """目录是一等条目、点进按需拉取、面包屑可返回、网格同样能进。

        安全性：软链外逃不发布、未发布的目录 id 一律 404——该 404 会记一条 console error，
        故本用例**不断言**"无 JS 错误"（那条错误正是我们故意触发的）。
        """
        r = self._probe("folders")
        self.assertEqual(r["initial"]["dirRows"], 1)                # 顶层有一个目录条目
        self.assertEqual(r["initial"]["names"][0], "子")             # 目录恒排在文件前
        self.assertNotIn("子文件.txt", r["initial"]["names"])        # 懒展开：进入前不载入
        self.assertIn("mix", r["initial"]["crumb"])                  # 顶层显示服务根名
        self.assertEqual(r["inChild"]["dirRows"], 0)
        self.assertEqual(r["inChild"]["names"], ["子文件.txt"])       # 进入后才载入该层
        self.assertIn("子", r["inChild"]["crumb"])                   # 面包屑反映位置
        self.assertEqual(r["up"]["dirRows"], 1)                     # ↑ 回到顶层
        self.assertEqual(r["gridFolders"], 1)                       # 网格里也是文件夹卡片
        self.assertEqual(r["badId"], 404)                           # 未发布的 id
        self.assertTrue(any("子" in x for x in r["sidebarDirs"]))                        # 侧栏目录树含已发现目录
        self.assertEqual(r["dirIconCells"], 1)                      # 目录图标在独立列
        self.assertEqual(r["iconInNameCell"], 0)                    # 图标不再塞进名称列

    def test_browser_html_preview_renders_in_iframe(self):
        """多文件模式下点 HTML 的「预览」应**直接渲染**（iframe），而不是提示"不支持"。

        此前灯箱没有 html 分支，用户只能自己找「新窗口打开」；且注入索引里的
        链接是 `f/<键>` 而非 `raw/<原名>`，页内相对引用会 404。"""
        r = self._probe("html")
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        self.assertIsNotNone(r["iframe"], "应创建 iframe 渲染 HTML")
        self.assertIn("/raw/", r["iframe"]["src"])            # raw/ 命名空间（相对引用前提）
        self.assertIn("hi", (r["iframe"]["text"] or ""))      # **真的把文档渲染进去了**
        # iframe 默认只有 ~300×150：必须显式给尺寸，否则页面缩成中间一小块（真机截图发现）
        self.assertGreater(r["iframe"]["w"], 320)  # 预览在 410px pane 内
        self.assertGreater(r["iframe"]["h"], r["iframe"]["vh"] * 0.5)
        self.assertTrue(r["noticeGone"])                      # 不再出现"不支持行内预览"
        # iframe 内的**用户文档**根滚动条也要套用我们那套（thin + 默认隐形 + 悬停显形）
        self.assertIsNotNone(r["iframeSb"], "应能读到 iframe 文档（同源）")
        self.assertTrue(r["iframeSb"].get("injected"), "预览形态应注入滚动条样式")
        self.assertEqual(r["iframeSb"].get("width"), "thin", "iframe 根滚动条应为细样式")
        self.assertTrue(str(r["iframeSb"].get("idle", "")).startswith("rgba(0, 0, 0, 0)"),
                        "桌面（hover:hover）默认应隐形")
        self.assertFalse(str(r["iframeSb"].get("hover", "")).startswith("rgba(0, 0, 0, 0)"),
                         "鼠标移入 iframe 后应显形")
        # 网页预览的圆角不得有被抗锯齿混出的白边（用户报"像扣图没抠干净"）
        self.assertTrue(r["fringe"]["wrapped"], "iframe 应包在圆角容器里")
        self.assertEqual(r["fringe"]["iframeBg"], "rgba(0, 0, 0, 0)", "iframe 自身不得带白底")
        self.assertEqual(r["fringe"]["wrapBg"], "rgba(0, 0, 0, 0)",
                         "圆角容器也不得带白底（任何被圆角裁的白层都会混出亮边）")
        self.assertEqual(r["fringe"]["wrapOverflow"], "hidden", "圆角由容器可靠裁剪")
        self.assertTrue(r["fringe"]["backstop"],
                        "页面自己没写背景时应注入内部白底")
        self.assertLessEqual(r["fringe"]["cornerMax"], 60,
                             "深色页圆角不得出现白边（修复前实测最亮 78）")

    def test_browser_media_playback_and_fallback(self):
        """媒体走**浏览器原生控件 + 客户端解码**。

        - 合成 PCM WAV → 真解码（`readyState>=1`、`duration>0`），证明"能播"不是嘴上说说；
        - 无效 mp4 → 先拿到 `<video controls preload=metadata>`（且**无 autoplay**、有 playsinline），
          随后解码失败必须出现**可操作**回退提示（该场景会有媒体错误日志，故不断言"无 JS 错误"）；
        - 网格对媒体只给字形，**不预载**（否则一页几十个视频会同时拉流）。
        """
        r = self._probe("media")
        self.assertEqual(r["gridGlyphs"], 2)              # 视频 + 音频各一个字形
        self.assertEqual(r["gridMediaPreload"], 0)        # 列表页不预载媒体
        self.assertEqual(r["audio"]["controls"], True)
        self.assertEqual(r["audio"]["preload"], "metadata")
        self.assertFalse(r["audio"]["autoplay"])          # 不自动播放
        self.assertTrue(r["audio"]["paused"])
        self.assertGreaterEqual(r["audio"]["readyState"], 1)   # 真的解码出了元数据
        self.assertGreater(r["audio"]["duration"], 0.1)        # 真的读出了时长
        self.assertTrue(r["rawForMedia"])                 # 解码失败时的逃生口
        self.assertIsNotNone(r["video"], "应创建 <video> 元素")
        self.assertEqual(r["video"]["tag"], "VIDEO")
        self.assertTrue(r["video"]["controls"])
        self.assertEqual(r["video"]["preload"], "metadata")
        self.assertFalse(r["video"]["autoplay"])
        self.assertTrue(r["video"]["playsinline"])
        self.assertTrue(r["videoFallback"], "无法解码时必须给可操作回退提示")

    def test_browser_refresh_rescans_disk(self):
        """（用户实机缺陷）：点「刷新」要能刷出**新增**文件。

        真浏览器 + 真写盘：`before` → 写入一个新文件 → 点 #refresh → 断言新文件出现在
        列表、原有行一条不丢、`location.href` 未变（不是整页 reload）；再删掉该文件重复
        一次，断言它会消失（客户端按服务端返回值收敛索引，而不是只做并集）。
        """
        d = os.path.join(self._tmp.name, "rscan")
        os.makedirs(d)
        for n in ("alpha.txt", "beta.txt"):
            self._write(os.path.join("rscan", n), n.encode())
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        r = _run_browser_probe(self, "refresh", res["url"], extra_env={"PEEK_PROBE_DIR": d})
        self.assertEqual(sorted(r["before"]), ["alpha.txt", "beta.txt"])
        self.assertIn("later-added.txt", r["after"], r)
        for n in ("alpha.txt", "beta.txt"):            # 原有行不得丢
            self.assertIn(n, r["after"], r)
        self.assertTrue(r["hrefStable"], "刷新不得整页导航（旧实现是 location.reload）")
        self.assertIn("新增", r["toast"])
        self.assertEqual(sorted(r["afterDelete"]), ["alpha.txt", "beta.txt"], r)



    def test_type_icon_glyphs_have_similar_visual_weight(self):
        """：各类型桶的图标**视觉重量要一致**（用户实机反馈"文档类偏小"）。

        实测根因：同为 16px 方框与 1.7 描边，folder/img/video 的字形占 x3..21（宽 18），
        而 txt/html/other 只占 **x6..18（宽 12）**——同一方框里窄三分之一。

        这里按 24 视图单位做**比例断言**（不写死像素→缩放/主题/配色改动都不受影响）。
        刻意**在真浏览器里量**（`getBBox` 并集）：Python 侧解析 SVG 路径要处理圆弧/相对
        坐标，本用例第一版就栽在 `a2 2 0 0 1 2-2` 上，不值得为断言再造半个解析器。
        """
        r = self._probe("icons")
        exts = {x["k"]: (x["w"], x["h"]) for x in r["icons"]}
        for bucket in ("folder", "txt", "html", "other", "img", "video", "audio", "disk"):
            self.assertIn(bucket, exts, "应覆盖 %s 桶" % bucket)
        for k, (w, h) in exts.items():
            self.assertGreaterEqual(min(w, h), 14, "%s 字形太小：%s" % (k, (w, h)))
            self.assertLessEqual(max(w, h), 20, "%s 字形过大：%s" % (k, (w, h)))
        ref = min(exts["folder"][0], exts["img"][0])     # 参照：宽 18
        for k in ("txt", "html", "other"):
            self.assertLessEqual(abs(exts[k][0] - ref), 2,
                                 "%s 宽 %s 与参照 %s 差太多（「文档偏小」回归）" % (k, exts[k][0], ref))

    def test_browser_mobile_command_input_font(self):
        """390px 命令栏输入框 16px（iOS 聚焦不放大），1280px 仍 13px。"""
        d = os.path.join(self._tmp.name, "cmdzoom")
        os.makedirs(d)
        self._write(os.path.join("cmdzoom", "a.txt"), b"x")
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        js = _JS_MOBILE_CMD_FONT.replace("URLV", json.dumps(res["url"]))
        r = _run_probe_js(self, js)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["mobile"], "16px")
        self.assertEqual(r["mobileAfterFocus"], "16px")
        self.assertEqual(r["desktop"], "13px")

    def test_browser_account_menu(self):
        """右上角 X 退役；点品牌开菜单，Esc 关闭并回焦；
        关闭服务经菜单内两步确认（含 TTL 入口），cancel 复位且默认焦点 cancel。"""
        r = self._probe("account")
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        self.assertTrue(r["menuBefore"])
        self.assertIn("账户", r["brandTitle"])
        self.assertTrue(r["menuOpen"])
        self.assertEqual(r["expanded"], "true")
        self.assertEqual(r["label"], "close preview")
        self.assertEqual(r["focus"], "acctAction")
        self.assertTrue(r["menuClosed"])
        self.assertEqual(r["expandedClosed"], "false")
        self.assertEqual(r["focusBack"], "acctBtn")
        # TTL 关闭服务 → 账户菜单两步（不再弹 closeOv），默认焦点 cancel
        self.assertTrue(r["ttlAsk"]["menuOpen"])
        self.assertFalse(r["ttlAsk"]["confirmHidden"])
        self.assertFalse(r["ttlAsk"]["cancelHidden"])
        self.assertTrue(r["ttlAsk"]["actionHidden"])
        self.assertEqual(r["ttlAsk"]["confirmText"], "confirm close")
        self.assertEqual(r["ttlAsk"]["focus"], "acctCancel")
        self.assertTrue(r["ttlReset"]["confirmHidden"])
        self.assertTrue(r["ttlReset"]["cancelHidden"])
        self.assertFalse(r["ttlReset"]["actionHidden"])
        self.assertEqual(r["ttlReset"]["actionText"], "close preview")
        self.assertEqual(r["ttlReset"]["focus"], "acctAction")
        # 动作项同样两步；cancel 复位到动作项
        self.assertTrue(r["acctArm"]["menuOpen"])
        self.assertFalse(r["acctArm"]["confirmHidden"])
        self.assertFalse(r["acctArm"]["cancelHidden"])
        self.assertTrue(r["acctArm"]["actionHidden"])
        self.assertEqual(r["acctArm"]["confirmText"], "confirm close")
        self.assertEqual(r["acctArm"]["focus"], "acctCancel")
        self.assertTrue(r["acctReset"]["confirmHidden"])
        self.assertTrue(r["acctReset"]["cancelHidden"])
        self.assertFalse(r["acctReset"]["actionHidden"])
        self.assertEqual(r["acctReset"]["actionText"], "close preview")


class TestSingleFileRenderBrowser(PreviewTestBase):
    """：单文件预览的**真机渲染契约**（缺依赖 skip 而非 fail）。

    单文件模式此前只有子串断言：SVG 的覆盖层注在 `</svg>` 之后、整个文档变成 XML 错误
    页，用例却因为只查 `id="peekTtl"` 在场而一直绿。这里钉"用户真正看到的东西"。
    """

    def test_browser_single_svg_renders_without_parser_error(self):
        """单 SVG 必须是可渲染的 HTML 壳，而不是 XML 错误页。"""
        f = self._write("s.svg", b"<svg xmlns='http://www.w3.org/2000/svg' width='20' height='20'>"
                                 b"<rect width='20' height='20' fill='red'/></svg>")
        res = ds.serve_preview_files([f], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        r = _run_single_file_probe(self, res["url"])
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        self.assertFalse(r["hasParserError"], "SVG 不得变成 XML 错误页")
        self.assertEqual(r["contentType"], "text/html")
        self.assertGreaterEqual(r["svgCount"], 1, "原 SVG 必须真的渲染出来")
        self.assertNotIn("__PEEK_SINGLE_BODY__", r["bodyText"])

    def test_browser_single_html_relative_image_loads(self):
        """单 HTML 的 `src="a.png"` 必须真的解码成功（不是静默 404）。"""
        self._write("a.png", _real_png_bytes())
        f = self._write("p.html", b"<html><body><h1>pic</h1><img src='a.png'></body></html>")
        res = ds.serve_preview_files([f], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        r = _run_single_file_probe(self, res["url"])
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        self.assertEqual(r["httpFailures"], [], "页内相对引用不得 404")
        self.assertGreater(r["imgNaturalWidth"], 0, "相对引用的图片必须真的解码成功")
        self.assertNotIn("__PEEK_SINGLE_BODY__", r["bodyText"])


class TestPreviewScrollBrowser(PreviewTestBase):
    """灯箱文本预览的滚轮回归（真浏览器，缺依赖 skip）。"""

    def test_browser_wheel_scrolls_text_lightbox(self):
        d = os.path.join(self._tmp.name, "scroll")
        os.makedirs(d)
        with open(os.path.join(d, "long.txt"), "w", encoding="utf-8") as fh:
            fh.write("".join("line %d\n" % i for i in range(500)))
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        r = _run_wheel_probe(self, res["url"])
        self.assertEqual(r["errors"], [])
        self.assertGreater(r["after"]["pre"], 0,
                           "滚轮必须滚动灯箱文本，而不是被转发给列表")


class TestPreviewPageScale(PreviewTestBase):
    """5000 文件规模的首屏与交互预算。

    本机（树莓派 / SD 卡）实测：首屏可交互 **794ms**、类型筛选 **36ms**、排序 **28ms**、
    翻页 **22ms**（本用例的断言留了约 2× 余量以免在负载波动时抖动；规格目标仍是
    `<1s / <50ms`，实测值记在#22）。优化前这三项分别是
    895 / 139 / 135 / 138ms，瓶颈是每次重排都重建 zh collator。
    """

    def test_5000_files_first_paint_and_interaction_budget(self):
        d = os.path.join(self._tmp.name, "many")
        os.makedirs(d, exist_ok=True)
        for i in range(5000):
            with open(os.path.join(d, "f%05d.txt" % i), "w"):
                pass
        res = ds.serve_preview_files([d], ttl_minutes=0)
        self.assertTrue(res["success"], res)
        r = _run_browser_probe(self, "scale", res["url"])
        self.assertEqual(r["errors"], [], "页面不得有 JS 错误")
        self.assertEqual(r["rows"], 100)                          # 每页 100（默认）
        self.assertEqual(r["count"], "total 5000 · dirs 0 · shown 5000")   # 唯一计数真值
        self.assertLessEqual(r["ready"], 1200, "首屏可交互（规格 <1000ms）")
        self.assertLessEqual(r["filterMs"], 80, "类型筛选（规格 <50ms）")
        self.assertLessEqual(r["sortMs"], 80, "排序（规格 <50ms）")
        self.assertLessEqual(r["pageMs"], 80, "翻页（规格 <50ms）")
        self.assertEqual(r["rowsPage2"], 100)                     # 翻到第 2 页仍有 100 行


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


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


@unittest.skipUnless(os.name == "posix", "服务模式依赖 POSIX 文件锁/权限")
class TestServiceRun(unittest.TestCase):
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

    @staticmethod
    def _plugin_gc_seed(conn, blob_dir, blob_id, created_at):
        """GC 用例的 blob 行 + 文件（不提交事务，由调用方 commit）。"""
        conn.execute(
            "INSERT INTO blobs(id,size,type,created_at) VALUES(?,?,?,?)",
            (blob_id, 4, "application/octet-stream", created_at))
        with open(os.path.join(blob_dir, blob_id), "wb") as fh:
            fh.write(b"data")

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

    # ---- M4 上传 ----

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

    # ---- M5 文件管理 + 回收站 ----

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


    # ----  M9 分享 ----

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


    # ----  批4 回归：用例以旧实现为缺陷态（见各 docstring 的"缺陷态"段） ----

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
