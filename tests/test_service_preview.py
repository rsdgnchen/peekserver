"""服务模式下的预览路由、/pv token 与 zip 测试。"""

import io
import json
import os
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile

import peekserver as ds
from tests.helpers import (
    ServiceRunTestCase,
)


class TestServicePreview(ServiceRunTestCase):
    """服务模式预览/zIp 用例。"""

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
