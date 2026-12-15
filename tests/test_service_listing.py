"""文件列表、筛选、隐藏文件、保护目录与页面契约测试。"""

import json
import os
import re
import shutil
import tempfile
import urllib.error
import urllib.parse
import urllib.request

import peekserver as ds
from tests.helpers import (
    ServiceRunTestCase,
)


class TestServiceListing(ServiceRunTestCase):
    """列表/页面契约用例。"""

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


    def test_authenticated_pages_and_json_disable_caching(self):
        _proc, port = self._start()
        opener = self._login(port)
        base = "http://127.0.0.1:%d" % port
        for path in ("/", "/shares", "/trash", "/hosting"):
            with opener.open(base + path, timeout=3) as resp:
                self.assertEqual(resp.headers.get("Cache-Control"), "no-store", path)


    def test_service_name_in_header_and_title(self):
        """--name 覆盖顶栏；浏览器标题带实例名；根名仍在 title 悬停里。"""
        _proc, port = self._start("--name", "home")
        base = "http://127.0.0.1:%d" % port
        page = self._page(self._login(port), base)
        self.assertIn("<b>home</b>", page)
        self.assertIn("<title>PeekServer · home</title>", page)
        self.assertRegex(page, r'class="path" title="[^"]+"><b>home</b>')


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
