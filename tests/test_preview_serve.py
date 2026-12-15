"""serve 预览服务、批处理 zip 与生命周期测试。"""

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
import zipfile
from unittest import mock

import peekserver as ds
from tests.helpers import (
    PreviewServerTestCase,
    _png_bytes,
    _wav_bytes,
)


class TestPreviewServer(PreviewServerTestCase):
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


class TestHttpReadTimeout(PreviewServerTestCase):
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


class TestBatchZipDownload(PreviewServerTestCase):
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
