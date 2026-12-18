"""预览/主壳页面静态契约测试。"""

import json
import os
import re
import unittest
import urllib.error
import urllib.parse
import urllib.request

import peekserver as ds
from tests.helpers import (
    PreviewServerTestCase,
    _png_bytes,
    _wav_bytes,
)


class TestPreviewPageContract(PreviewServerTestCase):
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
        self.assertLessEqual(tpl.count("addEventListener"), 68)

    def test_search_dropdown_contract(self):
        """顶部搜索下拉是锚定在 .cmd 下方、展示当前视图匹配文件/目录的同宽下拉。"""
        tpl = ds._INDEX_TEMPLATE
        self.assertRegex(
            tpl,
            r'<input id="q"[^>]*role="combobox"[^>]*aria-autocomplete="list"'
            r'[^>]*aria-controls="sdrop"[^>]*aria-expanded="false"')
        self.assertRegex(
            tpl,
            r'<div class="sdrop" id="sdrop" role="listbox" '
            r'aria-label="搜索结果" hidden></div>')
        for marker in (
                'var SDROP={open:false', 'SDROP_MAX=50',
                'function sdropAllowed(', 'function sdropBuild(',
                'function sdropSync(', 'function sdropActivate(',
                'function sdropSelect(', 'function sdropMove(',
                'if(!v||v!==state.filters.q){sdropClose();return;}',
                'if(CONFIRM||CMD)return false;',
                'if(WCMD&&(!webCmdAllowed()||WCMD.busy))return false;',
                'if(document.querySelector(".modal.open,.xsheet.open"))return false;',
                'if(PLUGIN_VIEW||TRASH_VIEW||SHARES_VIEW||EDITED_VIEW||HOSTING_VIEW||RECV_VIEW)return false;',
                'var dirs=visibleDirs(),files=sorted()',
                'sdropClose();enterDir(d.id);', 'sdropClose();openLb(x.k,q);',
                'setAttribute("role","option")', 'data-sdrop',
                'aria-activedescendant', 'no matching files',
                '↑↓ select · ↵ open · esc close',
                'document.addEventListener("mousedown"'):
            self.assertIn(marker, tpl, "搜索下拉契约缺少 %r" % marker)
        rowfn = tpl[tpl.index('function sdropRow('):tpl.index('function sdropBuild(')]
        self.assertIn('el("span","sname",nm)', rowfn)
        self.assertNotIn('innerHTML=', rowfn)
        for marker in (
                'sdropRow("dir"', 'sdropRow("file"',
                'if(e.key==="ArrowDown"){e.preventDefault();sdropMove(1);return;}',
                'if(e.key==="ArrowUp"){e.preventDefault();sdropMove(-1);return;}',
                'sdropActivate(SDROP.idx)',
                'if(e.key==="/"'):
            self.assertIn(marker, tpl, "搜索下拉交互缺少 %r" % marker)
        for marker in (
                '.cmd{\n  display:flex; align-items:center; gap: var(--space-2);\n'
                '  position:relative;',
                '.sdrop{\n  position:absolute; left:0; right:0; top:100%;',
                'max-height:55vh; overflow:auto;',
                '.sdrop .srow.on{ background:var(--color-accent-soft); }',
                '.sdrop .srow .sname{'):
            self.assertIn(marker, tpl, "搜索下拉样式缺少 %r" % marker)
        self.assertEqual(tpl.count('document.addEventListener("mousedown"'), 1)
        self.assertLessEqual(tpl.count("addEventListener"), 68)

    def test_search_clear_button_contract(self):
        """搜索框有内容时以 × 替换 ↵ filter；只清搜索词，命令态不显示。"""
        tpl = ds._INDEX_TEMPLATE
        btn = re.search(r'<button[^>]*id="qClear"[^>]*>', tpl)
        self.assertIsNotNone(btn, "模板应含 #qClear 清除按钮")
        tag = btn.group(0)
        for attr in ('type="button"', 'aria-label="清空搜索词"',
                     'title="清空搜索词"', 'data-icon="close"'):
            self.assertIn(attr, tag)
        self.assertIn(" hidden", tag)
        self.assertIn("function syncSearchClear(){", tpl)
        for marker in (
                'var cmdMode=!!(CMD||WCMD||CONFIRM),has=!!q.value.length;',
                'b.hidden=cmdMode||!has;',
                'if(h&&!CONFIRM)h.hidden=!cmdMode&&has;'):
            self.assertIn(marker, tpl, "清除按钮显隐契约缺少 %r" % marker)
        for marker in (
                'function clearSearch(keepFocus){',
                'clearTimeout(qT);qT=null;',
                'state.filters.q="";$("q").value="";state.page=1;sdropClose();',
                'if(TRASH_VIEW)loadTrash();else render();',
                'if(keepFocus){try{$("q").focus();}catch(e){}}'):
            self.assertIn(marker, tpl, "清除搜索助手缺少 %r" % marker)
        for marker in (
                'if(t&&t.closest&&t.closest("#qClear")){e.preventDefault();return;}',
                'var qclr=t&&t.closest?t.closest("#qClear"):null;',
                'if(qclr){clearSearch(true);return;}'):
            self.assertIn(marker, tpl, "清除按钮交互缺少 %r" % marker)
        for marker in (
                '.cmd .qclr{',
                '.cmd .qclr:hover{ color: var(--color-accent); }',
                '.cmd .qclr::before{ content:""; position:absolute; '
                'inset:calc((var(--hit) - var(--icon-btn)) / -2); }',
                '.cmd .qclr[hidden], .cmd .k[hidden]{ display:none; }'):
            self.assertIn(marker, tpl, "清除按钮样式缺少 %r" % marker)
        self.assertEqual(tpl.count("addEventListener"), 68,
                         " 不新增事件绑定（保持 68）")

    def test_command_dropdown_contract(self):
        """命令下拉；前缀匹配、命令优先、fill/run、Tab、blur 延后（peekserver 兼容）。"""
        tpl = ds._INDEX_TEMPLATE
        cmds = tpl[tpl.index('var SDROP_CMDS=['):tpl.index('function sdropAllowed(')]
        self.assertEqual(re.findall(r'code:"(peekserver [^"]+)"', cmds), [
            "peekserver accent", "peekserver accent green",
            "peekserver accent blue", "peekserver accent violet",
            "peekserver accent teal", "peekserver accent rose",
            "peekserver set", "peekserver unset"])
        for gone in ("peekserver sets", "peekserver run", "peekserver close"):
            self.assertNotIn(gone, cmds, "命令下拉不得扩 CLI 白名单：%s" % gone)
        self.assertIn('act:"run"', cmds)
        self.assertIn('cat:"accent"', cmds)
        self.assertIn('cat:"filter set"', cmds)
        self.assertIn('fill:"peekserver set "', cmds)
        self.assertIn('fill:"peekserver unset "', cmds)
        for marker in (
                'if(CONFIRM||CMD)return false;',
                'if(WCMD&&(!webCmdAllowed()||WCMD.busy))return false;'):
            self.assertIn(marker, tpl, "命令下拉 WCMD 允许条件缺少 %r" % marker)
        matchfn = tpl[tpl.index('function sdropCmdMatches('):tpl.index('function sdropCollectForQuery(')]
        self.assertIn('code.indexOf(qn)===0', matchfn)
        self.assertNotIn('indexOf(qn)>=0', matchfn)
        self.assertIn('replace(/[ \\t]+/g," ").toLowerCase()', tpl)
        rowfn = tpl[tpl.index('function sdropCmdRow('):tpl.index('function sdropCmdQuery(')]
        for marker in ('el("div","srow scmdrow")', 'setAttribute("data-sdrop-kind","cmd")',
                       'var code=sdropCmdDisplay(cmd.code,slash);',
                       'setAttribute("data-sdrop-value",code)',
                       'setAttribute("data-sdrop-act",cmd.act)',
                       'el("span","scmd","$")', 'el("span","sname",code)',
                       'el("span","ssub",cmd.label)'):
            self.assertIn(marker, rowfn)
        self.assertNotIn('innerHTML=', rowfn)
        cmdbuild = tpl[tpl.index('function sdropCommandBuild('):tpl.index('function sdropSync(')]
        for marker in (
                'var cmds=sdropCmdMatches(raw);',
                'if(!cmds.length){sdropClose();return;}',
                'var rest=qn.replace(/^peekserver(?:\\s+|$)/,"").trim();',
                'if(rest){var m=sdropCollectForQuery(rest);dirs=m.dirs;files=m.files;}',
                'var remaining=SDROP_MAX;',
                'el("div","ssec","commands")',
                '↑↓ select · ↵ run · tab complete · esc close'):
            self.assertIn(marker, cmdbuild, "命令下拉构建缺少 %r" % marker)
        self.assertLess(cmdbuild.index('el("div","ssec","commands")'),
                        cmdbuild.index('el("div","ssec","files")'),
                        "命令区必须在文件区之前")
        self.assertIn('if(WCMD){sdropCommandBuild(raw);return;}', tpl)
        collect = tpl[tpl.index('function sdropCollectForQuery('):tpl.index('function sdropCmdFill(')]
        self.assertIn('f.q=String(q||"").toLowerCase();', collect)
        self.assertIn('finally{f.q=old;}', collect)
        fillfn = tpl[tpl.index('function sdropCmdFill('):tpl.index('function sdropCmdRun(')]
        self.assertIn('if(typeof slash!=="boolean")slash=q?sdropCmdSlash(q.value):false;', fillfn)
        self.assertIn('q.value=sdropCmdDisplay(cmd.fill||cmd.code,slash);', fillfn)
        self.assertIn('q.setSelectionRange(q.value.length,q.value.length)', fillfn)
        self.assertIn('q.focus();', fillfn)
        runfn = tpl[tpl.index('function sdropCmdRun('):tpl.index('function sdropCmdActivate(')]
        self.assertIn('if(!WCMD||WCMD.busy)return;', runfn)
        self.assertIn('if(typeof slash!=="boolean")slash=q?sdropCmdSlash(q.value):false;', runfn)
        self.assertIn('if(q)q.value=sdropCmdDisplay(cmd.code,slash);', runfn)
        self.assertIn('submitWebCmd();', runfn)
        self.assertIn('if(row.kind==="cmd"){sdropCmdActivate(row.cmd,row.slash);return;}', tpl)
        self.assertIn('if(WCMD)endWebCmd(true);', tpl)
        # 键盘/点击/失焦：WCMD 可展开；Tab 只补全命令行；点击行取消延后的命令态结束
        self.assertIn('if(SDROP.open&&!CMD){', tpl)
        self.assertNotIn('if(SDROP.open&&!CMD&&!WCMD){', tpl)
        self.assertIn('if(srowT&&srowT.kind==="cmd"){e.preventDefault();sdropCmdFill(srowT.cmd,srowT.slash);}', tpl)
        self.assertIn('if(SDROP.blurT){clearTimeout(SDROP.blurT);SDROP.blurT=null;}', tpl)
        self.assertIn('SDROP.blurT=setTimeout(function(){', tpl)
        wcmd_branch = tpl[tpl.index(
            'if(webCmdAllowed()&&webCmdEligible(raw)){'
        ):tpl.index('if(WCMD){endWebCmd(false);sdropClose();}')]
        self.assertIn('if(!WCMD)beginWebCmd();', wcmd_branch)
        self.assertIn('sdropSync();', wcmd_branch)
        endfn = tpl[tpl.index('function endWebCmd('):tpl.index('function submitWebCmd(')]
        self.assertIn('sdropClose();', endfn)
        for marker in ('.sdrop .srow .scmd{', '.sdrop .srow.scmdrow .sname{'):
            self.assertIn(marker, tpl, "命令下拉样式缺少 %r" % marker)
        self.assertEqual(tpl.count("addEventListener"), 68,
                         "不新增事件绑定（保持 68）")

    def test_slash_command_dropdown_contract(self):
        """`/` 为命令主触发；斜杠展示/补全、提交归一化为 peekserver 规范命令。"""
        tpl = ds._INDEX_TEMPLATE
        self.assertIn(
            'function webCmdEligible(v){var s=String(v||"");'
            'return s.charAt(0)==="/"||/^peekserver(?:\\s|$)/.test(s);}',
            tpl)
        self.assertIn('function sdropCmdSlash(raw){return String(raw||"").charAt(0)==="/";}', tpl)
        displayfn = tpl[tpl.index('function sdropCmdDisplay('):tpl.index('function sdropCmdRow(')]
        self.assertIn('return slash?"/"+s.replace(/^peekserver\\s+/,""):s;', displayfn)
        qfn = tpl[tpl.index('function sdropCmdQuery('):tpl.index('function sdropCmdMatches(')]
        self.assertIn('if(s.charAt(0)==="/")s="peekserver "+s.slice(1).replace(/^\\s+/,"");', qfn)
        buildfn = tpl[tpl.index('function sdropCommandBuild('):tpl.index('function sdropSync(')]
        for marker in (
                'var slash=sdropCmdSlash(raw);',
                'var qn=sdropCmdQuery(raw);',
                'var rest=qn.replace(/^peekserver(?:\\s+|$)/,"").trim();',
                'sdropCmdRow(cmds[ci],box,slash);'):
            self.assertIn(marker, buildfn, "斜杠命令构建缺少 %r" % marker)
        submitfn = tpl[tpl.index('function submitWebCmd('):tpl.index('function cmdSubmit(')]
        for marker in (
                'var raw=String($("q").value||"").trim();',
                'var cmd=raw.charAt(0)==="/" ? ("peekserver "+raw.slice(1).replace(/^\\s+/,"")).trim() : raw;',
                'post("/api/command",{cmd:cmd})',
                '/set <name> [=] <ext>...、/unset <name> 或 /accent <name>'):
            self.assertIn(marker, submitfn, "斜杠命令提交缺少 %r" % marker)
        # `/` 仅前端别名：服务端仍只解析 peekserver 规范命令，不扩白名单/不改 CLI。
        settings_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "src", "peekserver", "settings.py")
        with open(settings_path, encoding="utf-8") as fh:
            settings_src = fh.read()
        self.assertIn('usage: peekserver set <name> [=] <ext>...', settings_src)
        self.assertIn('用法：peekserver accent [green|blue|violet|teal|rose]', settings_src)
        self.assertEqual(tpl.count("addEventListener"), 68,
                         " 不新增事件绑定（保持 68）")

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
        self.assertIn("qT=setTimeout(applySearch,120);", tpl)  # 普通输入保留 120ms 防抖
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
        # 轮询与手动/写后刷新都带已同步的 rev；上传单条回执不能确认全量。
        self.assertIn('if(SERVICE_REV!==null)rurl+=(onlyIfChanged?"?since=":"&since=")'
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
        self.assertLessEqual(tpl.count("addEventListener"), 68)  # resizer/sidebar/文本 copy/搜索下拉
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
