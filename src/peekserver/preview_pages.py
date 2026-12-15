# preview_pages.py — 预览画廊页、单文件页与媒体播放页
# _PreviewPagesMixin 的 _serve_index/_serve_single_page/_serve_media_page；上传助手在
# preview_upload.py。依赖方向：preview_service/preview_state/preview_upload/template 在前。

try:
    from .auth import _csp_nonce, _page_csp
    from .core import (
        _AUDIO_EXTS,
        _CONTENT_TYPES,
        _STATE_LOCK,
        _display_path,
        _raw_parts,
    )
    from .hosting import _hosting_cap_mode
    from .plugins import _resolve_plugins
    from .preview_service import _service_counts
    from .preview_state import (
        _NOSCRIPT_MAX,
        _SINGLE_INJECT_MAX,
        _editable_file,
        _file_entry,
        _fmt_ttl_left,
        _json_for_script,
        _noscript_note,
        _renamable_file,
        _state_base,
    )
    from .preview_upload import _serve_publish_dirs, _serve_watch_sig
    from .settings import _ACCENT_DEFAULT, _accent_current
    from .shares import _SHARE_HISTORY_MAX_BYTES
    from .template import (
        _INDEX_TEMPLATE,
        _SINGLE_MEDIA_BODY,
        _SINGLE_OVERLAY,
        _render_placeholders,
    )
    from .trash import _trash_count
except ImportError:
    pass  # 合并模式：auth/core/hosting/plugins/preview_*/settings/shares/template/trash 先拼接

import os
import re
import stat
import time
from html import escape as _html_escape
from urllib.parse import quote as _quote


class _PreviewPagesMixin:
    """预览画廊/单文件/媒体页渲染。"""

    def _serve_index(self, st):
        """渲染预览页（四区壳 + **单一客户端渲染路径**）。

        服务端只做三件事：注入**当前仍在磁盘上**的文件索引、给出**无 JS 兜底清单**、
        替换模板占位符。筛选/排序/分页/计数全部在客户端完成（/），故不再有
        `page`/`pages`/`__ITEMS__`/`__NAV__`——服务端分页与"网格服务端渲染 + 列表客户端
        渲染"的双路径一并移除（那是"三套计数/翻页空页"的老根因）。
        """
        if not st.get("service"):
            _serve_publish_dirs(st)
        files_map = st["files"]
        #  实时过滤：标记处理后文件可能被 AI 删除——磁盘上已不存在的从索引剔除
        # （刷新即见真实状态；下载/标记路由仍查表，已删文件自然 404，安全面不变）。
        # 每文件只 stat 一次；root/rel/alias 走扫描缓存，避免重复 getsize/getmtime/realpath。
        names = []
        files_all = []
        meta = st.get("file_meta") or {}
        #：链接一律 **token 绝对前缀**——相对路径在子路径下会解析错。
        base = _state_base(st)
        #  文件管理器：全集合索引（跨页灯箱导航 + 列表视图 + 过滤用）。
        # ensure_ascii=True：脚本内注入 ASCII 安全（拒绝任何 </script> 注入面）。
        # 快照在 _STATE_LOCK 内取（写侧注册新文件持同一把 RLock）。
        with _STATE_LOCK:
            file_items = list(files_map.items())
        for key, path in file_items:
            try:
                stat_result = os.stat(path)
            except OSError:
                continue
            if not stat.S_ISREG(stat_result.st_mode):
                continue
            names.append(key)
            # 展示名走 `st["names"]`（去重时保留的"首见 basename"），真实路径用于 IO
            # `roots_real` 用于生成层级 raw/ URL（根内相对路径）
            m = meta.get(path)
            rp = (m["root"], m["rel"], m["alias"]) if m else None
            entry = _file_entry(key, path, base,
                                (st.get("names") or {}).get(path),
                                st.get("roots_real"),
                                force_download_html=bool(st.get("force_download_html")),
                                st=st, stat_result=stat_result, raw_parts=rp)
            root = m["root"] if m else _raw_parts(st.get("roots_real") or [], path)[0]
            # 可编辑标记（服务模式 + 可编辑扩展名 + 非只读根）；页面与 /ls 共用判据
            if _editable_file(st, path, root=root):
                entry["w"] = 1
            if _renamable_file(st, path, root=root):
                entry["rn"] = 1           # 
            files_all.append(entry)
        index_json = _json_for_script(files_all)  # B46：防 </script> 闭合逃逸（XSS）
        #  目录条目：把已发布的目录（含 id 与直接子项数）一次性注入，客户端用它渲染
        # 文件夹行/卡片与左侧目录树；更深层由 `/<token>/ls/<id>` 按需拉取。
        # 读侧快照（锁内取），避免并发写侧改 st["dirs"] 时迭代报错。
        with _STATE_LOCK:
            dirs_all = [rec for recs in list((st.get("dirs") or {}).values())
                        for rec in list(recs)]
        dirs_json = _json_for_script(dirs_all)  # B46：同上

        #  无 JS 兜底：服务端渲染全部文件的预览/下载链接——灯箱/列表/网格都依赖
        # JS，这是"关掉 JS 仍能打开文件"的唯一保证（HTML 走 raw/ 命名空间以保住相对引用）。
        # 段与注入索引**同源**（都取 x["u"]/x["d"]），避免两处各拼一份 URL 而漂移。
        ns = []
        for x in files_all[:_NOSCRIPT_MAX]:
            # HTML 的 `raw/` URL 与注入索引同源（x["u"]），避免两处各拼一份而漂移
            seg = x["u"] if x["t"] == "html" else _quote(base + "f/" + x["k"], safe="/-._~")
            ns.append('<li><a href="%s">%s</a> · <a href="%s">下载</a><br>%s</li>'
                      % (_html_escape(seg), _html_escape(x["n"]),
                         _html_escape(x["d"]), _html_escape(_display_path(st, x["p"]))))
        ns_note = _noscript_note(len(files_all))
        if ns_note:
            ns.append(ns_note)
        #  TTL 倒计时：剩余秒数按服务端 expires 计算（免客户端时钟偏差）；
        # 无 expires（ttl=0）→ -1，前端展示"不自动关闭"静态文案（仍可点击关闭）。
        expires = st.get("expires")
        ttl_left = max(0, int(float(expires) - time.time())) if expires else -1
        ttl_text = "不自动关闭" if ttl_left < 0 else _fmt_ttl_left(ttl_left)
        roots = st.get("roots") or []
        root_names = st.get("root_names") or {}
        roots_json = _json_for_script(roots)  # B46：同上
        root_names_json = _json_for_script(root_names)
        root_ids_json = _json_for_script(st.get("root_ids") or {})
        # USB 是独立匿名面：不读 shares/hosting/edited，也不扫 .trash。
        usb_view = bool(st.get("usb"))
        trash_count = _trash_count(st) if st.get("service") and not usb_view else 0
        if st.get("service") and not usb_view:
            _counts = _service_counts(st)       # shares/hosting/edited 一次连接
            share_count = _counts["shares"]
            hosting_count = _counts["hosting"]
            edited_count = _counts["edited"]
        else:
            share_count = hosting_count = edited_count = 0
        hosting_cap = (_hosting_cap_mode(st.get("data_dir") or "")
                       if st.get("service") and not usb_view else 0)
        plugins = _resolve_plugins(st.get("plugins") or [], st.get("pv_secret"))
        plugins_json = _json_for_script(plugins)
        trash_retention = (int((st.get("trash") or {}).get("retention_days", 0))
                           if st.get("service") else 0)
        # 页面显示保留期来源（ui/config/default）与 config 回退值。
        trash_retention_src = ((st.get("trash_src") or "default")
                               if st.get("service") else "default")
        service_flag = "1" if st.get("service") else "0"
        url_base = base.rstrip("/")
        labels = [root_names.get(r, r) for r in roots]
        roots_label = "、".join(labels)
        service_name = (st.get("name") or "").strip()
        display_name = service_name or roots_label
        page_title = "PeekServer · " + service_name if service_name else "PeekServer"
        nonce = _csp_nonce()
        accent = (_accent_current(st.get("data_dir") or "")
                  if st.get("service") else _ACCENT_DEFAULT)
        body = _render_placeholders(_INDEX_TEMPLATE, {
            "__ACCENT__": accent,
            "__SCOPE_TITLE__": _html_escape(display_name),
            "__SCOPE_ROOTS__": _html_escape(roots_label),
            "__PAGE_TITLE__": _html_escape(page_title),
            "__TTL__": ttl_text,
            "__TTL_LEFT__": str(ttl_left),
            "__TOKEN__": st["token"],  #：标记提交 fetch 用（与 URL 路径同 token）
            "__CSRF__": st.get("csrf") or "",
            "__USERNAME__": _html_escape(st.get("username") or ""),
            "__BASE__": url_base,
            "__SERVICE__": service_flag,
            "__USB_VIEW__": "1" if st.get("usb") else "0",
            "__ADMIN_URL__": _json_for_script(st.get("usb_admin_url") or ""),
            "__UPLOAD__": "1" if (not st.get("service") and st.get("upload")) else "0",
            "__WATCH_SIG__": (_serve_watch_sig(st)
                              if (not st.get("service") and st.get("upload")) else ""),
            "__EPOCH__": str(st.get("epoch") or ""),
            "__REV__": (str(int(st.get("index_rev") or 0))
                        if st.get("service") else "null"),
            "__SHOW_HIDDEN__": "1" if st.get("show_hidden") else "0",
            "__ROOT_NAMES__": root_names_json,
            "__ROOT_IDS__": root_ids_json,
            "__ROOT_READONLY__": _json_for_script(
                st.get("root_read_only") or {}),
            "__RECV_VIEW__": "0",
            "__RECV_CAP__": "0",
            "__RECV_BYTES__": "0",
            "__RECV_FILES__": "0",
            "__TRASH_COUNT__": str(trash_count),
            "__SHARE_COUNT__": str(share_count),
            "__HOSTING_COUNT__": str(hosting_count),
            "__HOSTING_CAP__": str(hosting_cap),
            "__PLUGINS__": plugins_json,
            "__SHARE_VIEW__": "0",
            "__HOST_VIEW__": "0",
            "__SHARE_ALLOW_EDIT__": "0",
            "__EDITED_COUNT__": str(edited_count),
            "__SHARE_EDIT_BYTES__": "0",
            "__SHARE_EDIT_CAP__": str(_SHARE_HISTORY_MAX_BYTES),
            "__SHARE_STATUS__": "read-only",
            "__SHARE_TTL__": "0",
            "__TRASH_RETENTION__": str(trash_retention),
            "__TRASH_RETENTION_SRC__": trash_retention_src,
            "__NOSCRIPT__": "\n".join(ns),
            "__ROOTS__": roots_json,
            "__DIRS__": dirs_json,
            "__FILES__": index_json,
            "__CSP_NONCE__": nonce,
        })
        self._send_bytes(body.encode("utf-8"), "text/html; charset=utf-8",
                         extra={"Cache-Control": "no-store",
                                "Content-Security-Policy": _page_csp(nonce),
                                "X-Frame-Options": "DENY"})

    def _serve_single_page(self, st, abspath):
        """单 HTML/SVG 页面：原样渲染文件 +
        注入一条悬浮 TTL 胶囊。

        三种情况**退回裸 serve**（`_serve_file`），宁可没有胶囊也不改坏用户字节：
        - 读失败/超 `_SINGLE_INJECT_MAX`（注入需整文件进内存）；
        - 非 UTF-8 可解码内容（解码失败即无法安全做字符串插入）；
        - 扩展名不是 html/htm/svg（防御性；single 本就只在两者间产生）。

        HTML：插在最后一个 `</body>` **之后**（找不到则追加到末尾）——只**新增**节点、
        不改动原有 DOM，且原文件字节保持连续。
        SVG：**不能**把覆盖层追加到 `</svg>` 之后——SVG 以 `image/svg+xml`
        提供，XML 解析器会把根元素之后的内容判为 `junk after document element`，整张
        图变成错误页（真机 headless Chrome 实测）。故改走 **HTML 壳**：剥掉前导 XML
        声明/DOCTYPE 后把 `<svg…>…</svg>` **逐字内联**进 HTML（内容类型随之变
        `text/html`），覆盖层追加在内联 SVG 之后；原 SVG 标记本身一字不改。
        """
        ext = os.path.splitext(abspath)[1].lower()
        try:
            if os.path.getsize(abspath) > _SINGLE_INJECT_MAX:
                raise OSError("too large for overlay injection")
            with open(abspath, "rb") as f:
                raw = f.read()
            text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            self._serve_file(abspath)
            return
        if ext not in (".html", ".htm", ".svg"):
            self._serve_file(abspath)
            return
        expires = st.get("expires")
        ttl_left = max(0, int(float(expires) - time.time())) if expires else -1
        ttl_text = "不自动关闭" if ttl_left < 0 else _fmt_ttl_left(ttl_left)
        # `__PEEK_SINGLE_BODY__` 是媒体页（_serve_media_page）的注入口，单页没有
        # 正文可填，必须替换成空串——否则裸占位符会当文本节点渲染进用户文档（真机可见）。
        overlay = _render_placeholders(_SINGLE_OVERLAY, {
            "__PEEK_SINGLE_BODY__": "",
            "__TTL_LEFT__": str(ttl_left),
            "__TTL__": ttl_text,
            "__TOKEN__": st["token"],
        })
        if ext == ".svg":
            # 前导 XML 声明/DOCTYPE 在内联位置是多余的（HTML 会当 bogus comment），剥掉；
            # 只动前导，`<svg` 起始之后的原标记逐字保留。`html,body{margin:0}` 抵消
            # HTML 壳引入的 8px 默认边距——独立 SVG 文档本来没有这层边距。
            svg = re.sub(r"^\s*<\?xml[^>]*\?>", "", text, count=1)
            svg = re.sub(r"^\s*<!DOCTYPE[^>]*>", "", svg, count=1, flags=re.IGNORECASE)
            page = ('<!doctype html>\n<html lang="zh-cn"><head><meta charset="utf-8">'
                    '<meta name="viewport" content="width=device-width, initial-scale=1">'
                    '<style>html,body{margin:0}</style></head><body>\n'
                    + svg + overlay + "\n</body></html>")
            self._send_bytes(page.encode("utf-8"), "text/html; charset=utf-8")
            return
        end = "</body>"
        idx = text.rfind(end)
        if idx >= 0:
            cut = idx + len(end)     # 插在 </body> 之后：原文档整段保持连续
            text = text[:cut] + overlay + text[cut:]
        else:
            text = text + overlay
        self._send_bytes(text.encode("utf-8"),
                         _CONTENT_TYPES.get(ext, "text/html; charset=utf-8"))
        return

    def _serve_media_page(self, st, abspath):
        """单文件视频/音频的**裸播放页**，复用 `_SINGLE_OVERLAY` 的胶囊。

        与单 HTML 的"裸 serve"同机理：URL 本身就是播放器，不必先进画廊再点灯箱。
        继承 全部取舍——原生控件、`preload="metadata"`（只取时长，不整片下载）、
        **不自动播放**、只流字节不转码；解码能力在客户端，失败给可操作提示。
        """
        ext = os.path.splitext(abspath)[1].lower()
        tag = "audio" if ext in _AUDIO_EXTS else "video"
        name = os.path.basename(abspath)
        src = _quote("/" + st["token"] + "/f/" + self._key_of(st, abspath), safe="/-._~")
        # `video` 加 playsinline：移动端不强制全屏接管
        attrs = ' controls preload="metadata" playsinline' if tag == "video" else \
                ' controls preload="metadata"'
        body = _render_placeholders(_SINGLE_MEDIA_BODY, {
            "__PEEK_MEDIA_TAG__":
                '<%s id="peekMedia" src="%s"%s></%s>' % (tag, src, attrs, tag),
            "__PEEK_MEDIA_NAME__": _html_escape(name),
            "__PEEK_MEDIA_DL__": _html_escape(_quote(
                "/" + st["token"] + "/dl/" + self._key_of(st, abspath), safe="/-._~")),
            "__PEEK_MEDIA_SRC__": _html_escape(src),
        })
        expires = st.get("expires")
        ttl_left = max(0, int(float(expires) - time.time())) if expires else -1
        ttl_text = "不自动关闭" if ttl_left < 0 else _fmt_ttl_left(ttl_left)
        page = _render_placeholders(_SINGLE_OVERLAY, {
            "__PEEK_SINGLE_BODY__": body,
            "__TTL_LEFT__": str(ttl_left),
            "__TTL__": ttl_text,
            "__TOKEN__": st["token"],
        })
        self._send_bytes(page.encode("utf-8"), "text/html; charset=utf-8")

    @staticmethod
    def _key_of(st, abspath):
        """abspath → 白名单键（单文件媒体的播放/下载链接用；查不到时退回 basename）。"""
        return (st.get("by_abspath") or {}).get(abspath) or os.path.basename(abspath)
