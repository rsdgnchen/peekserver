"""筛选集与强调色命令/契约测试。"""

import contextlib
import io
import json
import os
import re
import shutil
import stat
import tempfile
import urllib.error
import urllib.parse
import urllib.request

import peekserver as ds
from tests.helpers import (
    ServiceRunTestCase,
)


class TestServiceFilterAccent(ServiceRunTestCase):
    """筛选集/强调色用例。"""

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
