"""Markdown/单文件/滚动媒体预览测试与探针。"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

import peekserver as ds
from tests.helpers import (
    PreviewServerTestCase,
    _chrome_exe,
    _real_png_bytes,
)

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


class TestMarkdownRenderBrowser(PreviewServerTestCase):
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


class TestSingleFileRenderBrowser(PreviewServerTestCase):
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


class TestPreviewScrollBrowser(PreviewServerTestCase):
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
