# cli.py — peek 命令行入口（单文件产物的 main）
# 与 ds 的边界：ds 保留 serve_preview / close_preview 两个工具名，执行体调用本 CLI 的
# `serve`/`close` 子命令；预览会话状态文件仍是 `~/.ds/.preview.json`。
# **marks 队列已退役**：ds 改为接收用户在页面「paths」里复制的路径列表。
# 输出契约：人类模式打印可读信息；`--json` 打印**单行 JSON**（ds 用 json.loads 解析）。
# 退出码：0 成功；1 失败（错误信息走 stderr，ds 按失败处理）。

import argparse
import getpass
import http.client
import json as _json
import os
import shutil
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

# 包模式（`pip install -e .` / `python -m peekserver`）的符号解析：CLI 调用的服务
# 符号由各域模块提供、版本号由 config.py 提供。**缺了这段，包模式整体 NameError**——
# 而合并产物（build.sh 按 ORDER 拼接）里名字已在全局空间，相对导入必然 ImportError，
# 故与 server.py 对 `.config` 的同款写法吞掉。静态分析看不到这层，故 pyproject 对 cli.py
# 豁免 F821（跨模块引用）+ 这里的 E402/F401。
try:
    from .auth import _auth_init, auth_set_password, auth_unlock  # noqa: E402, F401
    from .config import (  # noqa: E402, F401
        _PEEK_VERSION,
        _peekserver_data_dir,
        _validate_allow_roots,
    )
    from .core import _read_state  # noqa: E402, F401
    from .fs import _fs_empty_trash, _fs_restore, _FsError  # noqa: E402, F401
    from .hosting import (  # noqa: E402, F401
        _hosting_cap_mode,
        _hosting_publish_paths,
        _hosting_set_cap,
        _HostingError,
    )
    from .preview_daemon import (  # noqa: E402, F401
        close_preview_tool,
        preview_active,
        preview_run_daemon,
        preview_sweep,
        serve_preview_files,
        shutdown_preview,
    )
    from .service_config import (  # noqa: E402, F401
        _config_hosting,
        _config_plugins_dir,
        _config_roots,
        _load_service_config,
        service_auth_username,
        service_config_init,
        service_config_path,
        service_config_show,
        service_config_validate,
    )
    from .service_core import run_service  # noqa: E402, F401
    from .settings import (  # noqa: E402, F401
        _ACCENT_NAMES,
        _FILTER_SETS_MAX,
        _accent_current,
        _accent_set,
        _filter_sets_list,
        _filter_sets_set,
        _filter_sets_unset,
        _load_seen_roots,
        _retired_root,
    )
    from .shares import _share_create, _ShareError  # noqa: E402, F401
    from .trash import _trash_scan  # noqa: E402, F401
    from .usb import run_usb  # noqa: E402, F401
except ImportError:
    pass  # 合并模式：名字由先拼接的模块提供（build.sh ORDER）


def _emit(payload, as_json, human_fn):
    """按模式输出：JSON 模式打单行 JSON；人类模式交给 human_fn。"""
    if payload is None:
        payload = {"success": True}
    ok = bool(payload.get("success", True))
    if as_json:
        print(_json.dumps(payload, ensure_ascii=False))
    else:
        human_fn(payload)
    return 0 if ok else 1


def _cmd_serve(args):
    res = serve_preview_files(args.paths or [os.getcwd()],
                              ttl_minutes=args.ttl, recursive=args.recursive,
                              host=args.host, port=args.port,
                              upload=args.upload, overwrite=args.overwrite)

    def human(r):
        if not r.get("success"):
            print("[ERROR] %s" % r.get("error", "预览服务启动失败"), file=sys.stderr)
            return
        print(r["url"])
        # 目录是一等条目——只有子目录、没有直属文件时 `served` 为 0，
        # 只说"可服务 0 个文件"会让人以为没东西可看；有可进入的目录就如实说一句
        # （`--json` 的 `dirs` 字段同源）。
        dirs = r.get("dirs") or 0
        print("  可服务 %s 个文件%s，%s 页；%s"
              % (r.get("served"), "、%s 个目录可进入" % dirs if dirs else "",
                 r.get("pages"), r.get("ttl_note") or "TTL 自动关闭"))
        if r.get("upload"):
            print("  可上传：%s%s" % (r.get("upload_dir") or "",
                  "（允许覆盖同名文件）" if r.get("overwrite") else "（同名 409）"))
        #：绑非回环（已暴露）时点明安全组要放行的端口——云主机/NAT 上最常见的坑
        # 是"链接发出去了但安全组没放行"。走 stderr：stdout 仍只有 URL（脚本契约）。
        if r.get("sg_hint"):
            print("  %s" % r["sg_hint"], file=sys.stderr)
        if r.get("truncated"):
            print("  [WARN] 超出上限被截断 %s 个文件" % r["truncated"])
        # 绑了 0.0.0.0 却探测不到局域网 IP 时，链接停在 127.0.0.1——**他机连不上**。
        # 这条警告只写在 `--json` 的 hint 里等于没写（终端才是主路径），必须打出来。
        if r.get("host") in ("0.0.0.0", "::") and str(r.get("url", "")).startswith("http://127."):
            print("  [WARN] 探测不到本机局域网 IP，上面的链接只对本机有效——"
                  "请显式指定：peekserver serve --host <你的IP>（或设 PEEK_HOST）", file=sys.stderr)
        #：绑回环时浏览器可能不在本机（SSH 远端 / VPS / NAT 主机）——把
        # **客户端侧**的 `ssh -L` 命令原样打出来供复制。走 stderr：stdout 仍只有 URL
        # （脚本契约），需要机器消费时用 `--json` 的 `tunnel` 字段。
        tunnel = r.get("tunnel")
        if tunnel:
            print("  %s" % tunnel, file=sys.stderr)
            print("    在**你自己的电脑**上执行上面这条命令，再打开上面的链接"
                  "（URL 里的 token 在隧道里原样保留）。", file=sys.stderr)
    return _emit(res, args.json, human)


def _cmd_close(args):
    #：--all 落实"全部"——除状态文件里的当前会话外，还扫进程表收孤儿 daemon
    res = shutdown_preview(all_sessions=True) if args.all else close_preview_tool()

    def human(r):
        if not r.get("success"):
            print("[ERROR] %s" % r.get("error", "关闭失败"))
            return
        if args.all:
            killed = r.get("killed") or []
            print("已关闭（含 %d 个孤儿 daemon）" % len(killed) if killed else "已关闭")
        else:
            print("已关闭")
    return _emit(res, args.json, human)


def _cmd_status(args):
    # preview_active() 只回答"在不在"；URL/TTL 等细节在状态文件里
    st = _read_state()
    alive = preview_active()
    res = {"success": True, "active": alive, "state": st if alive else None}

    def human(r):
        if not r["active"]:
            print("（无活动预览）")
            return
        d = r["state"] or {}
        host = d.get("display_host") or d.get("host") or "127.0.0.1"
        url = "http://%s:%s/%s/" % (host, d.get("port"), d.get("token"))
        print("%s  pid=%s  ttl=%s分钟" % (url, d.get("pid"), d.get("ttl_minutes")))
    return _emit(res, args.json, human)


def _cmd_sweep(args):
    res = preview_sweep()

    def human(r):
        print("清扫完成：%s" % _json.dumps(r, ensure_ascii=False))
    return _emit(res, args.json, human)


def _cmd_filter_set(args):
    """新增/同名覆盖筛选集；`=` 是可选分隔符。"""
    exts = [x for x in args.exts if x != "="]
    data_dir = _peekserver_data_dir(args.data_dir)
    sets, error = _filter_sets_set(data_dir, args.name, exts)
    if error:
        print("[ERROR] %s" % error, file=sys.stderr)
        return 1
    key = args.name.strip().casefold()
    target = next((s for s in sets if s["name"].casefold() == key), None)

    def human(r):
        if target:
            print("[OK] set %s: %s" % (target["name"], " ".join(target["exts"])))
        else:
            print("[OK] set: %d sets" % len(r.get("sets") or []))
    return _emit({"success": True, "sets": sets, "max": _FILTER_SETS_MAX},
                 args.json, human)


def _cmd_filter_unset(args):
    """按名称删除筛选集；全部自定义集合都可删。"""
    data_dir = _peekserver_data_dir(args.data_dir)
    sets, error = _filter_sets_unset(data_dir, args.name)
    if error:
        print("[ERROR] %s" % error, file=sys.stderr)
        return 1
    return _emit({"success": True, "sets": sets, "max": _FILTER_SETS_MAX},
                 args.json, lambda r: print("[OK] unset %s" % args.name))


def _cmd_filter_sets(args):
    """列出当前筛选集。"""
    data_dir = _peekserver_data_dir(args.data_dir)
    sets, error = _filter_sets_list(data_dir)
    if error:
        print("[ERROR] %s" % error, file=sys.stderr)
        return 1

    def human(r):
        rows = r.get("sets") or []
        if not rows:
            print("(no filter sets)")
            return
        width = max(6, max(len(s["name"]) for s in rows))
        print("%-*s  %s" % (width, "NAME", "EXTENSIONS"))
        for item in rows:
            print("%-*s  %s" % (width, item["name"], " ".join(item["exts"])))
    return _emit({"success": True, "sets": sets, "max": _FILTER_SETS_MAX},
                 args.json, human)


def _cmd_accent(args):
    """切换界面强调色；无参显示当前与可选值。"""
    data_dir = _peekserver_data_dir(args.data_dir)
    if not args.name:
        current = _accent_current(data_dir)
        payload = {"success": True, "accent": current,
                   "choices": list(_ACCENT_NAMES)}

        def human(r):
            print("accent: %s" % r["accent"])
            print("available: %s" % " ".join(r["choices"]))
        return _emit(payload, args.json, human)
    name, error = _accent_set(data_dir, args.name)
    if error:
        print("[ERROR] %s" % error, file=sys.stderr)
        return 1
    return _emit({"success": True, "accent": name}, args.json,
                 lambda r: print("[OK] accent: %s" % r["accent"]))


# 公开子命令名（未写子命令时据此判断"其实是 serve"）
_SUBCOMMANDS = frozenset({"serve", "run", "usb", "user", "close", "status", "sweep",
                          "set", "unset", "sets", "accent",
                          "config", "trash", "link", "daemon"})


def _cmd_config_path(args):
    """打印实际配置文件路径（不创建、不读取）。"""
    payload = {"success": True, "path": service_config_path(args.config)}
    return _emit(payload, args.json, lambda r: print(r["path"]))


def _cmd_config_init(args):
    """生成完整配置模板；默认不覆盖，`--allow` 可种子 roots。"""
    try:
        res = service_config_init(args.config, args.allow, args.force)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1

    def human(r):
        print("[OK] 已写入 %s" % r["path"])
        if not r.get("roots"):
            print("  roots 为空：请编辑该文件，或重新执行 config init --allow DIR")
        print("  下一步：peekserver user set-password")
        print("          peekserver run --config %s" % r["path"])
    return _emit(res, args.json, human)


def _cmd_config_show(args):
    """显示生效配置与来源（config/env/default/settings）。"""
    res = service_config_show(args.config, args.data_dir)
    if not res.get("success"):
        print("[ERROR] %s" % res.get("error", "配置读取失败"), file=sys.stderr)
        return 1

    def human(r):
        print("配置文件：%s%s" % (r["path"], "" if r["exists"] else "（不存在，使用默认值）"))
        print("数据目录：%s" % r["data_dir"])
        print("设置文件：%s" % r["settings_path"])
        print("server.host = %s  (%s)" % (r["server"]["host"], r["sources"]["server.host"]))
        print("server.port = %s  (%s)" % (r["server"]["port"], r["sources"]["server.port"]))
        print("server.trusted_proxies = %s  (%s)" % (
            _json.dumps(r["server"]["trusted_proxies"], ensure_ascii=False),
            r["sources"]["server.trusted_proxies"]))
        if r["roots"]:
            for root in r["roots"]:
                print("roots: %s  name=%s%s  (%s)" % (
                    root["path"], root["name"], " read_only" if root["read_only"] else "",
                    r["sources"]["roots"]))
        else:
            print("roots = （空）  (%s)" % r["sources"]["roots"])
        print("auth = %s  (%s)" % (_json.dumps(r["auth"], ensure_ascii=False),
                                   r["sources"]["auth"]))
        print("upload = %s  (%s)" % (_json.dumps(r["upload"], ensure_ascii=False),
                                     r["sources"]["upload"]))
        print("trash = %s  (%s)" % (_json.dumps(r["trash"], ensure_ascii=False),
                                    r["sources"]["trash"]))
        print("hosting = %s  (%s)" % (_json.dumps(r["hosting"], ensure_ascii=False),
                                      r["sources"]["hosting"]))
        for warning in r.get("warnings") or []:
            print("[WARN] %s" % warning)
    return _emit(res, args.json, human)


def _cmd_config_validate(args):
    """校验配置文件；类型/范围/根错误退出 1，未知键只警告。"""
    res = service_config_validate(args.config)

    def human(r):
        for error in r["errors"]:
            print("[ERROR] %s" % error, file=sys.stderr)
        for warning in r["warnings"]:
            print("[WARN] %s" % warning, file=sys.stderr)
        if r["success"]:
            print("[OK] 配置有效：%s" % r["path"])
    return _emit(res, args.json, human)


def _trash_size(n):
    if n is None:
        return "dir"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return ("%d %s" % (n, unit)) if unit == "B" else ("%.1f %s" % (n, unit))
        n = n / 1024.0
    return str(n)


def _trash_cli_state(args):
    """构造回收站 CLI 的最小 state。

    `--root-path` 给出时**只**扫这些目录（已移除的孤儿根），不混入
    配置 roots；否则 roots 优先 `--allow`，再读配置文件。
    """
    explicit = list(getattr(args, "root_path", None) or [])
    if explicit:
        roots = [_retired_root(path) for path in explicit]
    else:
        cfg, path = _load_service_config(getattr(args, "config", None))
        raw = list(getattr(args, "allow", None) or [])
        if not raw:
            raw = _config_roots(cfg, os.path.dirname(path))
        roots = _validate_allow_roots(raw)
    names = [root["name"] for root in roots]
    wanted = getattr(args, "root", None)
    if wanted:
        roots = [root for root in roots if root["name"] == wanted]
        if not roots:
            raise ValueError("没有名为 %s 的根；可用根：%s"
                             % (wanted, "、".join(names) or "（空）"))
    data_dir = _peekserver_data_dir(getattr(args, "data_dir", None))
    if os.path.exists(os.path.join(data_dir, "service.lock")):
        print("[WARN] 服务正在运行；操作后请在页面刷新", file=sys.stderr)
    st = {
        "roots_real": [root["path"] for root in roots],
        "root_names": {root["path"]: root["name"] for root in roots},
        "root_read_only": {root["path"]: bool(root["read_only"]) for root in roots},
    }
    return st, data_dir


def _cmd_trash_list(args):
    try:
        st, _data_dir = _trash_cli_state(args)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1
    items, _index = _trash_scan(st)
    payload = {"success": True, "items": items, "count": len(items)}

    def human(r):
        if not r["items"]:
            print("（回收站为空）")
            return
        for item in r["items"]:
            print("%s  %-12s  %-9s  %s  %s" % (
                item["id"], item["root_name"],
                "dir" if item["dir"] else _trash_size(item["size"]),
                time.strftime("%Y-%m-%d %H:%M", time.localtime(item["ts"])),
                item["rel"]))
    return _emit(payload, args.json, human)


def _cmd_trash_restore(args):
    try:
        st, data_dir = _trash_cli_state(args)
        done, errors = _fs_restore(st, args.ids, data_dir)
    except (ValueError, _FsError) as exc:
        print("[ERROR] %s" % getattr(exc, "message", str(exc)), file=sys.stderr)
        return 1
    payload = {"success": not errors, "done": done, "errors": errors}

    def human(r):
        print("restored %d" % r["done"])
        for err in r["errors"]:
            print("[ERROR] %s: %s" % (err.get("name"), err.get("error")), file=sys.stderr)
    return _emit(payload, args.json, human)


def _cmd_trash_empty(args):
    try:
        st, data_dir = _trash_cli_state(args)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1
    if not args.yes:
        items, _index = _trash_scan(st)
        print("[ERROR] 将永久删除 %d 项；确认请加 --yes" % len(items), file=sys.stderr)
        return 1
    done, errors, by_root = _fs_empty_trash(st, data_dir)
    payload = {"success": not errors, "batches": done,
               "by_root": by_root, "errors": errors}

    def human(r):
        print("emptied %d batches" % r["batches"])
        for name, count in sorted((r.get("by_root") or {}).items()):
            print("  %s: %d items" % (name, count))
        for err in r["errors"]:
            print("[ERROR] %s: %s" % (err.get("name"), err.get("error")), file=sys.stderr)
    return _emit(payload, args.json, human)


def _cmd_run(args):
    """常驻服务入口（前台阻塞；错误转成退出码 1）。"""
    try:
        run_service(args.allow, host=args.host, port=args.port,
                    data_dir=args.data_dir, allow_root_user=args.allow_root_user,
                    config_path=args.config, name=args.name)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1
    return 0


def _cmd_usb(args):
    """网络 U 盘：前台监督进程（挂载点出现即服务，消失即 503）。"""
    try:
        run_usb(args.path, label=args.label, host=args.host, port=args.port,
                size=args.size, read_only=args.read_only,
                allow_plain_dir=args.allow_plain_dir,
                allow_public=args.allow_public, admin_url=args.admin_url,
                allow_eject=args.allow_eject,
                data_dir=args.data_dir, name=args.name, poll=args.poll)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
    return 0


def _cmd_user_set_password(args):
    """交互设置/更新单管理员密码（不走命令行参数，避免 shell 历史泄露）。"""
    data_dir = _peekserver_data_dir(args.data_dir)
    try:
        username = args.username or service_auth_username(args.config)
        password = getpass.getpass("新密码（至少 12 位）: ")
        confirm = getpass.getpass("再输一次: ")
        if password != confirm:
            print("[ERROR] 两次输入不一致", file=sys.stderr)
            return 1
        info = auth_set_password(data_dir, username, password)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1
    if info.get("created"):
        print("[OK] 已创建管理员 %s；数据目录 %s" % (username, data_dir))
    else:
        print("[OK] 已设置管理员 %s；已注销 %d 个旧会话；数据目录 %s"
              % (username, int(info.get("revoked") or 0), data_dir))
    return 0


def _cmd_user_unlock(args):
    """清除连续失败计数与锁定（终端本地操作即权限）。"""
    data_dir = _peekserver_data_dir(args.data_dir)
    try:
        username = args.username or service_auth_username(args.config)
        auth_unlock(data_dir, username)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1
    payload = {"success": True, "username": username, "data_dir": data_dir}

    def human(r):
        print("[OK] 已解锁 %s；数据目录 %s" % (r["username"], r["data_dir"]))
    return _emit(payload, args.json, human)


def _cmd_daemon(args):
    """隐藏入口：分离 daemon 承载服务（被 serve 经 subprocess re-exec 调用）。

    无交互、无 API：加载配置 → 起服务 → 写回 ready → 常驻到 TTL/SIGTERM。
    """
    preview_run_daemon(args.config)
    return 0


# ---- link CLI：纯客户端，不需要数据目录/登录 ----

def _link_size(num):
    num = max(0, int(num or 0))
    if num < 1024:
        return "%dB" % num
    for unit in ("K", "M", "G", "T"):
        num /= 1024.0
        if num < 1024 or unit == "T":
            return ("%.1f%s" % (num, unit)) if num < 10 else ("%d%s" % (round(num), unit))
    return "%dB" % int(num)


def _link_redact(url):
    """日志/错误里不出现 token。"""
    try:
        parts = urllib.parse.urlsplit(str(url))
        path = parts.path
        if "/s/" in path:
            path = path.split("/s/", 1)[0] + "/s/<redacted>"
        return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, "", ""))
    except ValueError:
        return "<link>"


def _link_manifest(url):
    base = str(url).rstrip("/")
    sep = "&" if "?" in base else "?"
    req = urllib.request.Request(base + sep + "format=json",
                                 headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = _json.loads(exc.read().decode("utf-8")).get("error", "")
        except (ValueError, OSError):
            pass
        raise ValueError("链接不可用：HTTP %d%s" % (exc.code, (" " + detail) if detail else ""))
    except (urllib.error.URLError, OSError) as exc:
        raise ValueError("无法连接：%s" % getattr(exc, "reason", exc))
    try:
        data = _json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ValueError("链接返回的不是 JSON（服务端版本过旧？）")
    if not data.get("success") or int(data.get("api") or 0) != 1:
        raise ValueError(data.get("error") or "不支持的链接 API")
    return data


def _link_join(base, rel):
    if not rel:
        return base
    return urllib.parse.urljoin(str(base).rstrip("/") + "/", str(rel))


def _link_basename(name):
    name = os.path.basename(str(name or "").replace("\\", "/"))
    if name in ("", ".", ".."):
        raise ValueError("文件名不合法")
    return name


def _link_download(remote, dest, resume=False, expected=None, timeout=120):
    tmp = dest + ".part"
    offset = 0
    try:
        st = os.lstat(tmp)
    except OSError:
        st = None
    if st is not None:
        if stat.S_ISLNK(st.st_mode):
            raise ValueError("下载临时文件是软链，拒绝写入：%s" % tmp)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("下载临时文件不是普通文件：%s" % tmp)
    if resume:
        offset = int(st.st_size) if st is not None else 0
        if st is not None and expected is not None and offset == int(expected):
            os.replace(tmp, dest)
            return dest
    elif st is not None:
        # 不跟随预置 .part 软链；旧的普通 .part 可以覆盖。
        try:
            os.unlink(tmp)
        except OSError as exc:
            raise ValueError("无法清理旧 .part：%s" % exc)
    req = urllib.request.Request(remote)
    if offset:
        req.add_header("Range", "bytes=%d-" % offset)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if offset and resp.getcode() == 200:
                offset = 0
            if offset:
                fd = os.open(tmp, os.O_WRONLY | os.O_APPEND
                             | getattr(os, "O_NOFOLLOW", 0))
                out = os.fdopen(fd, "ab")
            else:
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                             | getattr(os, "O_NOFOLLOW", 0), 0o600)
                out = os.fdopen(fd, "wb")
            with out:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
    except urllib.error.HTTPError as exc:
        if not (exc.code == 416 and offset):
            raise ValueError("下载失败：HTTP %d" % exc.code)
    except (urllib.error.URLError, OSError) as exc:
        raise ValueError("下载失败：%s" % getattr(exc, "reason", exc))
    if expected is not None and os.path.getsize(tmp) != int(expected):
        raise ValueError("大小不符（期望 %s，实际 %s）" % (expected, os.path.getsize(tmp)))
    os.replace(tmp, dest)
    return dest


def _link_zip_parent(into, parts):
    """逐段创建/校验 zip 目标父目录；拒绝软链、非目录与越界。"""
    cur = into
    for part in parts:
        cur = os.path.join(cur, part)
        if os.path.islink(cur):
            raise ValueError("zip 目标含符号链接：%s" % cur)
        if os.path.lexists(cur):
            if not os.path.isdir(cur):
                raise ValueError("zip 目标含非目录：%s" % cur)
        else:
            os.mkdir(cur, 0o755)
    real = os.path.realpath(cur)
    try:
        inside = os.path.commonpath([into, real]) == into
    except ValueError:
        inside = False
    if not inside:
        raise ValueError("zip 路径越界：%s" % cur)
    return cur


def _link_zip_extract(zf, into, overwrite=False, skip_existing=False):
    out, total = [], 0
    into = os.path.realpath(into)
    for info in zf.infolist():
        name = info.filename.replace("\\", "/")
        parts = [p for p in name.split("/") if p not in ("", ".")]
        if any(p == ".." for p in parts) or os.path.isabs(name):
            raise ValueError("zip 路径不安全：%s" % name)
        if name.endswith("/"):
            if parts:
                _link_zip_parent(into, parts)
            continue
        if not parts:
            continue
        mode = (info.external_attr >> 16) & 0o170000
        if mode == 0o120000:
            raise ValueError("zip 含符号链接：%s" % name)
        total += int(info.file_size or 0)
        if total > 10 * 1024 ** 3:
            raise ValueError("zip 解压后超过 10 GiB")
        parent = _link_zip_parent(into, parts[:-1])
        target = os.path.join(parent, parts[-1])
        if os.path.islink(target):
            raise ValueError("zip 目标含符号链接：%s" % target)
        if os.path.lexists(target):
            if skip_existing:
                continue
            if not overwrite:
                raise ValueError("目标已存在：%s" % target)
            if os.path.isdir(target):
                raise ValueError("目标是目录：%s" % target)
            try:
                os.unlink(target)
            except OSError as exc:
                raise ValueError("无法覆盖目标：%s" % exc)
        try:
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                         | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(fd, "wb") as dst, zf.open(info) as src:
                shutil.copyfileobj(src, dst, 256 * 1024)
        except BaseException:
            try:
                os.unlink(target)
            except OSError:
                pass
            raise
        out.append(target)
    return out


def _link_target(into, name, size, used, overwrite, skip_existing):
    base, ext = os.path.splitext(name)
    cand, i = name, 1
    while True:
        path = os.path.join(into, cand)
        if os.path.islink(path):
            raise ValueError("目标含符号链接，拒绝写入：%s" % path)
        if os.path.isdir(path):
            raise ValueError("目标是目录，拒绝写入：%s" % path)
        if cand not in used and not os.path.lexists(path):
            used.add(cand)
            return path, False
        if (skip_existing and os.path.lexists(path)
                and os.path.isfile(path) and os.path.getsize(path) == int(size)):
            return path, True
        if overwrite and cand not in used:
            used.add(cand)
            return path, False
        if cand not in used and os.path.lexists(path):
            raise ValueError("目标已存在：%s（用 --skip-existing/--overwrite）" % path)
        cand = "%s (%d)%s" % (base, i, ext)
        i += 1


def _link_upload(base_url, path, timeout=180):
    size = os.path.getsize(path)
    name = os.path.basename(path)
    parts = urllib.parse.urlsplit(str(base_url).rstrip("/"))
    target = parts.path + "/u"
    boundary = "----PeekCLI" + os.urandom(12).hex()
    quoted = urllib.parse.quote(name, safe="")
    head = ("--%s\r\nContent-Disposition: form-data; name=\"file\"; "
            "filename*=UTF-8''%s\r\nContent-Type: application/octet-stream\r\n\r\n"
            % (boundary, quoted)).encode("utf-8")
    tail = ("\r\n--%s--\r\n" % boundary).encode("ascii")
    total = len(head) + size + len(tail)
    if parts.scheme == "https":
        conn = http.client.HTTPSConnection(parts.hostname, parts.port, timeout=timeout)
    else:
        conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=timeout)
    try:
        conn.putrequest("POST", target, skip_accept_encoding=True)
        conn.putheader("Content-Type", "multipart/form-data; boundary=" + boundary)
        conn.putheader("Content-Length", str(total))
        conn.endheaders()
        conn.send(head)
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(1024 * 1024)
                if not chunk:
                    break
                conn.send(chunk)
        conn.send(tail)
        resp = conn.getresponse()
        raw = resp.read()
        status = resp.status
    finally:
        conn.close()
    try:
        data = _json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        data = {}
    if status != 200 or not data.get("success"):
        raise ValueError(data.get("error") or ("上传失败：HTTP %d" % status))
    return data


def _link_cli_resolve(st, raw):
    """CLI 路径：绝对/相对路径，或 `<根名>/<相对路径>`（Web 复制的命令用后者）。"""
    raw = str(raw or "")
    if not raw:
        raise ValueError("路径不能为空")
    if not os.path.isabs(raw):
        for root in st.get("roots_real") or []:
            name = (st.get("root_names") or {}).get(root) or os.path.basename(root)
            if raw == name:
                return root
            if raw.startswith(name + "/"):
                return os.path.join(root, raw[len(name) + 1:])
    return os.path.abspath(os.path.expanduser(raw))


def _link_cli_base(cfg):
    """公开 URL 的 origin：hosting.public_base 优先，否则回退配置的监听地址。"""
    base = str((_config_hosting(cfg) or {}).get("public_base") or "").rstrip("/")
    if base:
        return base
    server = cfg.get("server") or {}
    host = str(server.get("host") or "127.0.0.1").strip()
    try:
        port = int(server.get("port") or 8080)
    except (TypeError, ValueError):
        port = 8080
    if host in ("", "0.0.0.0", "::"):
        host = "127.0.0.1"
    if ":" in host and not host.startswith("["):
        host = "[%s]" % host
    return "http://%s:%d" % (host, port)


def _link_cli_state(args):
    """本地 CLI 的 roots/data-dir/DB 状态；不经过 HTTP 登录。"""
    cfg, cfg_file = _load_service_config(args.config)
    data_dir = _peekserver_data_dir(args.data_dir)
    raw_roots = list(args.allow or [])
    if not raw_roots:
        raw_roots = _config_roots(cfg, os.path.dirname(cfg_file))
    if not raw_roots:
        raw_roots = _load_seen_roots(data_dir)
    roots = _validate_allow_roots(raw_roots)
    _auth_init(data_dir)
    st = {
        "roots_real": [root["path"] for root in roots],
        "root_names": {root["path"]: root["name"] for root in roots},
        "root_read_only": {root["path"]: bool(root["read_only"]) for root in roots},
        "data_dir": data_dir,
        "files": {},
        "dir_paths": {},
    }
    # 保留命名空间（数据/配置/插件目录）与 Web 面同一份过滤；缺保护列表时
    # `peekserver link hosting <受保护路径>` 仍能发布 data/config/plugins。
    plugins_dir = _config_plugins_dir(cfg, data_dir, os.path.dirname(cfg_file))[0]
    protected = []
    for raw in (data_dir, cfg_file, plugins_dir):
        if raw:
            try:
                protected.append(os.path.realpath(raw))
            except OSError:
                pass
    st["protected_paths"] = protected
    return cfg, st


def _cmd_link_hosting(args):
    """发布文件/目录为公开链接；直接读写 run 的 config/data-dir。"""
    try:
        cfg, st = _link_cli_state(args)
        data_dir = st["data_dir"]
        entries = []
        for raw in args.paths:
            path = _link_cli_resolve(st, raw)
            if os.path.islink(path):
                raise _HostingError(404, "不能发布软链：%s" % raw)
            if os.path.isdir(path):
                entries.append(("dir", path))
            elif os.path.isfile(path):
                entries.append(("file", path))
            else:
                raise _HostingError(404, "路径不存在：%s" % raw)
        if args.traffic is not None:
            _hosting_set_cap(data_dir, {"off": 0, "8": 8, "16": 16}[args.traffic])
        items = _hosting_publish_paths(st, entries)
        base = _link_cli_base(cfg)
        out = [dict(item, url=base + "/h/" + item["token"]) for item in items]
        payload = {"success": True, "items": out, "count": len(out),
                   "traffic": _hosting_cap_mode(data_dir)}
    except (ValueError, _HostingError) as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1

    def human(r):
        print("public · global cap")
        for item in r["items"]:
            print("%s  %s%s" % (
                item["url"], item["name"],
                "  (reused)" if item.get("reused") else ""))

    return _emit(payload, args.json, human)


_LINK_TTL_SECONDS = {"1h": 3600, "6h": 21600, "24h": 86400, "7d": 604800}
_LINK_SPEED_MB = {"off": 0, "30": 30, "50": 50, "100": 100}


def _cmd_link_send(args):
    """本地创建 send 链接；与 Web `peekserver link send ...` 同一参数。"""
    try:
        cfg, st = _link_cli_state(args)
        keys, names = [], {}
        for i, raw in enumerate(args.paths):
            path = _link_cli_resolve(st, raw)
            key = str(i)
            st["files"][key] = path
            names[path] = os.path.basename(path)
            keys.append(key)
        st["names"] = names
        ttl = _LINK_TTL_SECONDS[args.ttl]
        res = _share_create(st, keys, ttl, edit_limit=args.edit,
                            title=args.title, mode="send")
        path = "/s/" + res["token"]
        url = _link_cli_base(cfg) + path
        status = "editable" if res["allow_edit"] else "read-only"
        payload = {"success": True, "mode": "send", "path": path,
                   "token": res["token"], "url": url, "title": res["title"],
                   "expires_at": res["expires_at"], "count": res["count"],
                   "bytes": res["bytes"], "edit_limit": res["edit_limit"],
                   "status": status, "ttl": args.ttl}
    except (ValueError, _ShareError, _FsError) as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1

    def human(r):
        print("send · %s · %s" % (r["ttl"], r["status"]))
        print("%s  %s" % (r["url"], r["title"] or ("%d files" % r["count"])))

    return _emit(payload, args.json, human)


def _cmd_link_receive(args):
    """本地创建 receive 链接；与 Web `peekserver link receive ...` 同一参数。"""
    try:
        cfg, st = _link_cli_state(args)
        path = _link_cli_resolve(st, args.path)
        if os.path.islink(path) or not os.path.isdir(path):
            raise _ShareError(404, "接收目录不存在或不是目录：%s" % args.path)
        st["dir_paths"] = {"0": path}
        ttl = _LINK_TTL_SECONDS[args.ttl]
        res = _share_create(st, [], ttl, mode="receive", target_id="0",
                            recv_cap=args.size * 1024 ** 3,
                            recv_speed=_LINK_SPEED_MB[args.speed],
                            title=args.title)
        share_path = "/s/" + res["token"]
        url = _link_cli_base(cfg) + share_path
        payload = {"success": True, "mode": "receive", "path": share_path,
                   "token": res["token"], "url": url, "title": res["title"],
                   "expires_at": res["expires_at"], "target": res["target"],
                   "recv_cap": res["recv_cap"], "recv_speed": res["recv_speed"],
                   "status": "upload only", "ttl": args.ttl}
    except (ValueError, _ShareError, _FsError) as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1

    def human(r):
        print("receive · %s · upload only" % r["ttl"])
        print("%s  %s" % (r["url"], r["target"]))

    return _emit(payload, args.json, human)


def _cmd_link_info(args):
    try:
        data = _link_manifest(args.url)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1
    payload = dict(data)
    payload["url"] = _link_redact(args.url)

    def human(r):
        print("mode    %s" % r.get("mode"))
        if r.get("title"):
            print("title   %s" % r["title"])
        print("expires %s" % time.strftime("%Y-%m-%d %H:%M:%S",
                                           time.localtime(float(r.get("expires_at") or 0))))
        if r.get("mode") == "receive":
            print("capacity %s / %s · %d files" % (
                _link_size(r.get("used_bytes")), _link_size(r.get("cap_bytes")),
                int(r.get("files") or 0)))
        else:
            print("files   %d · %s" % (int(r.get("count") or 0),
                                       _link_size(r.get("bytes"))))
            for f in r.get("files") or []:
                print("  %4d  %-40s %s" % (int(f["ord"]), f["name"],
                                           _link_size(f["size"])))
    return _emit(payload, args.json, human)


def _cmd_link_pull(args):
    try:
        data = _link_manifest(args.url)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1
    if data.get("mode") != "send":
        print("[ERROR] 这是 receive 链接；用 `peekserver link push` 上传", file=sys.stderr)
        return 1
    if args.zip and args.resume:
        print("[ERROR] --resume 只用于逐文件下载", file=sys.stderr)
        return 1
    into = os.path.abspath(args.into or ".")
    try:
        os.makedirs(into, exist_ok=True)
    except OSError as exc:
        print("[ERROR] 无法创建目标目录：%s" % exc, file=sys.stderr)
        return 1
    results, errors = [], []
    if args.zip:
        tmp = os.path.join(into, ".peek-link-%s.zip" % os.urandom(4).hex())
        try:
            _link_download(_link_join(args.url, data.get("download_all") or ""), tmp)
            with zipfile.ZipFile(tmp) as zf:
                paths = _link_zip_extract(zf, into, overwrite=args.overwrite,
                                          skip_existing=args.skip_existing)
            results = [{"path": p, "size": os.path.getsize(p)} for p in paths]
        except (ValueError, OSError, zipfile.BadZipFile) as exc:
            errors.append(str(exc))
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    else:
        used = set()
        for f in data.get("files") or []:
            try:
                name = _link_basename(f.get("name"))
            except ValueError as exc:
                errors.append(str(exc))
                continue
            try:
                dest, skipped = _link_target(into, name, f.get("size"), used,
                                             args.overwrite, args.skip_existing)
                if skipped:
                    results.append({"name": name, "path": dest, "skipped": True})
                    continue
                _link_download(_link_join(args.url, f["url"]), dest,
                               resume=args.resume, expected=f.get("size"))
                mtime = float(f.get("mtime") or 0)
                if mtime > 0:
                    try:
                        os.utime(dest, (mtime, mtime))
                    except OSError:
                        pass
                results.append({"name": name, "path": dest,
                                "size": os.path.getsize(dest)})
            except (ValueError, OSError) as exc:
                errors.append("%s: %s" % (name, exc))
    payload = {"success": not errors, "into": into, "files": results,
               "errors": errors}

    def human(r):
        for x in r["files"]:
            print(("skip  " if x.get("skipped") else "pull  ") + x["path"] +
                  ("" if x.get("skipped") else "  " + _link_size(x.get("size"))))
        for e in r["errors"]:
            print("[ERROR] %s" % e, file=sys.stderr)
    return _emit(payload, args.json, human)


def _cmd_link_push(args):
    try:
        data = _link_manifest(args.url)
    except ValueError as exc:
        print("[ERROR] %s" % exc, file=sys.stderr)
        return 1
    if data.get("mode") != "receive":
        print("[ERROR] 这是 send 链接；用 `peekserver link pull` 下载", file=sys.stderr)
        return 1
    paths = []
    for path in args.files:
        if os.path.isdir(path):
            print("[ERROR] 目录上传暂不支持：%s" % path, file=sys.stderr)
            return 1
        if not os.path.isfile(path):
            print("[ERROR] 文件不存在：%s" % path, file=sys.stderr)
            return 1
        paths.append(path)
    remaining = int(data.get("cap_bytes") or 0) - int(data.get("used_bytes") or 0)
    uploaded, errors = [], []
    for path in paths:
        size = os.path.getsize(path)
        if size > remaining:
            errors.append("%s: 超出链接剩余容量（%s）" % (path, _link_size(remaining)))
            break
        try:
            res = _link_upload(args.url, path)
        except ValueError as exc:
            errors.append("%s: %s" % (path, exc))
            break
        uploaded.append({"local": path, "name": res.get("name"),
                         "size": int(res.get("size") or size)})
        remaining -= size
    payload = {"success": not errors, "uploaded": uploaded, "errors": errors}

    def human(r):
        for x in r["uploaded"]:
            print("push  %s -> %s  %s" % (x["local"], x["name"],
                                          _link_size(x["size"])))
        for e in r["errors"]:
            print("[ERROR] %s" % e, file=sys.stderr)
    return _emit(payload, args.json, human)


def build_parser():
    p = argparse.ArgumentParser(
        prog="peekserver",
        description="PeekServer：自托管轻量文件服务。`serve` 是临时预览；"
                    "`run` 是常驻服务（JSON 配置 / 登录 / 上传）。",
    )
    p.add_argument("--version", action="version", version="peekserver %s" % _PEEK_VERSION)
    # metavar 固定展示=只列公开子命令（daemon 是内部入口，不宣传）
    sub = p.add_subparsers(dest="command",
                           metavar="{serve,run,usb,user,config,close,status,sweep,set,unset,sets,accent,trash,link}")

    sp = sub.add_parser("serve", help="启动（或替换）预览服务，打印链接")
    sp.add_argument("paths", nargs="*", help="文件或目录（缺省=当前目录）")
    sp.add_argument("--ttl", type=int, default=None, metavar="MIN",
                    help="自动关闭分钟数（0=不自动关；缺省 PEEK_TTL/DS_PREVIEW_TTL）")
    sp.add_argument("--host", default=None, metavar="HOST",
                    help="监听地址（缺省 PEEK_HOST/DS_PREVIEW_HOST）。"
                         "0.0.0.0 = 绑所有网卡、局域网/公网可见（他人可直接打开，"
                         "省掉 ssh -L；靠 token+TTL 兜底，用完请 peekserver close）；"
                         "<具体IP> = 只绑该地址（本机须拥有它）")
    sp.add_argument("--recursive", action="store_true", help="目录递归展开子目录")
    sp.add_argument("--upload", action="store_true",
                    help="开启匿名上传（只允许一个目录；无参 `peekserver` 默认开启）")
    sp.add_argument("--overwrite", action="store_true",
                    help="目录上传允许覆盖同名文件（默认 409；需要 --upload）")
    sp.add_argument("--port", type=int, default=None, metavar="PORT",
                    help="监听端口（1-65535；缺省 PEEK_PORT，再缺省 0=内核自动分配）。"
                         "云安全组/防火墙按端口放行时用它钉死，避免每次改规则")
    sp.add_argument("--json", action="store_true", help="单行 JSON 输出（调用方解析用）")
    sp.set_defaults(func=_cmd_serve)

    rp = sub.add_parser("run", help="启动常驻服务（JSON 配置 / 多允许根 / 登录）")
    rp.add_argument("--allow", action="append", default=None, metavar="DIR",
                    help="允许访问的根目录，可重复；缺省读配置 roots（不是 Unix root 用户）")
    rp.add_argument("--host", default=None, metavar="HOST",
                    help="监听地址（缺省配置 server.host，再缺省 127.0.0.1；"
                         "0.0.0.0=局域网可访问，HTTP 明文，仅限可信网络）")
    rp.add_argument("--port", type=int, default=None, metavar="PORT",
                    help="监听端口（缺省配置 server.port，再缺省 8080；0=自动分配）")
    rp.add_argument("--name", default=None, metavar="NAME",
                    help="实例显示名（缺省配置 server.name；未设置回退根目录名；≤40 字符）")
    rp.add_argument("--data-dir", default=None, metavar="DIR",
                    help="数据目录（缺省 PEEKSERVER_DATA_DIR 或 ~/.local/share/peekserver）")
    rp.add_argument("--config", default=None, metavar="FILE",
                    help="JSON 配置（缺省 PEEKSERVER_CONFIG 或 ~/.config/peekserver/config.json）")
    rp.add_argument("--allow-root-user", action="store_true",
                    help="允许以 root 运行（默认拒绝；仅容器/受控环境）")
    rp.set_defaults(func=_cmd_run)

    up = sub.add_parser("usb", help="网络 U 盘：匿名 LAN 读写一个挂载目录")
    up.add_argument("path", nargs="?", default=None, metavar="DIR",
                    help="U 盘挂载点；缺省时按 --label/标记自动寻盘")
    up.add_argument("--label", default=None, metavar="LABEL",
                    help="按卷标自动寻盘（Linux /dev/disk/by-label）")
    up.add_argument("--host", default=None, metavar="HOST",
                    help="绑定地址；默认自动探测 LAN 私网 IPv4")
    up.add_argument("--port", type=int, default=None, metavar="PORT",
                    help="监听端口（默认 8090）")
    up.add_argument("--size", default=None, metavar="SIZE",
                    help="逻辑容量上限（如 32G/512M）；缺省按设备/剩余空间推算")
    up.add_argument("--read-only", action="store_true", help="只读模式")
    up.add_argument("--allow-plain-dir", action="store_true",
                    help="允许普通目录（默认必须挂载点）")
    up.add_argument("--allow-public", action="store_true",
                    help="允许绑定公网地址（不推荐）")
    up.add_argument("--allow-eject", action="store_true",
                    help="允许匿名 LAN 用户安全弹出可移除 USB 盘（Linux UDisks）")
    up.add_argument("--admin-url", default="", metavar="URL",
                    help="USB 页品牌菜单里的登录入口（如 https://host/）")
    up.add_argument("--name", default="", metavar="NAME", help="页面显示名")
    up.add_argument("--data-dir", default=None, metavar="DIR")
    up.add_argument("--poll", type=float, default=1.0, metavar="SEC",
                    help="挂载点轮询秒数（默认 1.0）")
    up.set_defaults(func=_cmd_usb)

    up = sub.add_parser("user", help="管理员账号维护")
    usub = up.add_subparsers(dest="user_command", metavar="{set-password,unlock}")
    upp = usub.add_parser("set-password", help="设置/更新管理员密码（交互输入）")
    upp.add_argument("--username", default=None, metavar="NAME",
                     help="缺省读配置里的 auth.username")
    upp.add_argument("--data-dir", default=None, metavar="DIR")
    upp.add_argument("--config", default=None, metavar="FILE")
    upp.set_defaults(func=_cmd_user_set_password)

    unp = usub.add_parser("unlock", help="解除登录锁定并清零失败计数")
    unp.add_argument("--username", default=None, metavar="NAME",
                     help="缺省读配置里的 auth.username")
    unp.add_argument("--data-dir", default=None, metavar="DIR")
    unp.add_argument("--config", default=None, metavar="FILE")
    unp.add_argument("--json", action="store_true")
    unp.set_defaults(func=_cmd_user_unlock)

    cp = sub.add_parser("close", help="关闭预览服务")
    cp.add_argument("--all", action="store_true",
                    help="关闭当前预览，并清扫本机其余 peekserver daemon（含状态文件丢失的孤儿）")
    cp.add_argument("--json", action="store_true")
    cp.set_defaults(func=_cmd_close)

    tp = sub.add_parser("status", help="显示当前预览状态")
    tp.add_argument("--json", action="store_true")
    tp.set_defaults(func=_cmd_status)

    wp = sub.add_parser("sweep", help="清扫死进程/过期残留的状态文件")
    wp.add_argument("--json", action="store_true")
    wp.set_defaults(func=_cmd_sweep)

    # 筛选集 CLI；3 条命令与 Web 命令层共用同一 handler
    stp = sub.add_parser("set", help="新增/覆盖筛选集：name [=] ext...")
    stp.add_argument("name", help="筛选集名称（含空格用引号）")
    stp.add_argument("exts", nargs="+", metavar="EXT", help="扩展名；`=` 可省略")
    stp.add_argument("--data-dir", default=None, metavar="DIR")
    stp.add_argument("--json", action="store_true")
    stp.set_defaults(func=_cmd_filter_set)

    usp = sub.add_parser("unset", help="删除筛选集：unset <name>")
    usp.add_argument("name", help="筛选集名称（含空格用引号）")
    usp.add_argument("--data-dir", default=None, metavar="DIR")
    usp.add_argument("--json", action="store_true")
    usp.set_defaults(func=_cmd_filter_unset)

    ssp = sub.add_parser("sets", help="列出当前筛选集")
    ssp.add_argument("--data-dir", default=None, metavar="DIR")
    ssp.add_argument("--json", action="store_true")
    ssp.set_defaults(func=_cmd_filter_sets)

    # 强调色 CLI；与 Web 命令框共用 settings.json 的 accent
    acp = sub.add_parser(
        "accent", help="切换界面强调色：accent [green|blue|violet|teal|rose]")
    acp.add_argument("name", nargs="?",
                     help="green（默认）/ blue / violet / teal / rose；"
                          "旧名 deepseek/garuda/cyan 仍作别名")
    acp.add_argument("--data-dir", default=None, metavar="DIR")
    acp.add_argument("--json", action="store_true")
    acp.set_defaults(func=_cmd_accent)

    # 回收站 CLI（list / restore / empty）；复用服务端同一套扫描与恢复实现
    trp = sub.add_parser("trash", help="回收站维护：list / restore / empty")
    trsub = trp.add_subparsers(dest="trash_command", metavar="{list,restore,empty}")

    def _trash_common(sp):
        sp.add_argument("--root", default=None, metavar="NAME",
                        help="只操作某个允许根（按配置里的 name）")
        sp.add_argument("--root-path", action="append", default=None, metavar="DIR",
                        help="扫描指定目录下的 .trash（用于已从配置移除的根），可重复；"
                             "给出时只操作这些目录")
        sp.add_argument("--config", default=None, metavar="FILE")
        sp.add_argument("--data-dir", default=None, metavar="DIR")
        sp.add_argument("--allow", action="append", default=None, metavar="DIR",
                        help="覆盖配置 roots，可重复（与 run --allow 同义）")
        sp.add_argument("--json", action="store_true")

    trl = trsub.add_parser("list", help="列出回收站条目（opaque id）")
    _trash_common(trl)
    trl.set_defaults(func=_cmd_trash_list)

    trr = trsub.add_parser("restore", help="按 id 恢复条目到原位置")
    trr.add_argument("ids", nargs="+", metavar="ID")
    _trash_common(trr)
    trr.set_defaults(func=_cmd_trash_restore)

    tre = trsub.add_parser("empty", help="永久清空回收站（必须 --yes）")
    _trash_common(tre)
    tre.add_argument("--yes", action="store_true", help="确认永久删除，不可恢复")
    tre.set_defaults(func=_cmd_trash_empty)

    # 配置管理（XDG JSON；应用只读，settings.json 由 UI 写）
    cfgp = sub.add_parser("config", help="配置管理：路径 / 初始化 / 查看 / 校验")
    csub = cfgp.add_subparsers(dest="config_command", metavar="{path,init,show,validate}")

    cpath = csub.add_parser("path", help="打印配置文件路径")
    cpath.add_argument("--config", default=None, metavar="FILE")
    cpath.add_argument("--json", action="store_true")
    cpath.set_defaults(func=_cmd_config_path)

    cinit = csub.add_parser("init", help="生成配置文件（默认不覆盖）")
    cinit.add_argument("--config", default=None, metavar="FILE")
    cinit.add_argument("--allow", action="append", default=None, metavar="DIR",
                       help="写入 roots 的允许根，可重复")
    cinit.add_argument("--force", action="store_true", help="覆盖已存在的配置")
    cinit.add_argument("--json", action="store_true")
    cinit.set_defaults(func=_cmd_config_init)

    cshow = csub.add_parser("show", help="显示生效配置与来源")
    cshow.add_argument("--config", default=None, metavar="FILE")
    cshow.add_argument("--data-dir", default=None, metavar="DIR")
    cshow.add_argument("--json", action="store_true")
    cshow.set_defaults(func=_cmd_config_show)

    cval = csub.add_parser("validate", help="校验配置文件")
    cval.add_argument("--config", default=None, metavar="FILE")
    cval.add_argument("--json", action="store_true")
    cval.set_defaults(func=_cmd_config_validate)

    # 链接客户端（info / pull / push）；管理面仍在 UI
    # hosting 也收在 link 下，与 Web 弹层显示的命令一致
    lp = sub.add_parser(
        "link", help="链接与公开托管（info / pull / push / send / receive / hosting）")
    lsub = lp.add_subparsers(dest="link_command",
                             metavar="{info,pull,push,hosting,send,receive}")
    lh = lsub.add_parser("hosting", help="发布文件/目录为公开链接（本机 run 数据目录）")
    lh.add_argument("paths", nargs="+", metavar="PATH",
                    help="文件/目录；可用 <根名>/<相对路径>（Web 命令即此形式）")
    lh.add_argument("--traffic", choices=("off", "8", "16"), default=None,
                    help="设置全局流量挡位（缺省不改；off/8/16 G）")
    lh.add_argument("--config", default=None, metavar="FILE")
    lh.add_argument("--data-dir", default=None, metavar="DIR")
    lh.add_argument("--allow", action="append", default=None, metavar="DIR",
                    help="覆盖配置 roots，可重复（与 run --allow 同义）")
    lh.add_argument("--json", action="store_true")
    lh.set_defaults(func=_cmd_link_hosting)
    ls = lsub.add_parser("send", help="创建 send 链接（本机 run 数据目录）")
    ls.add_argument("paths", nargs="+", metavar="PATH",
                    help="文件；可用 <根名>/<相对路径>（Web 命令即此形式）")
    ls.add_argument("--title", nargs="?", const="", default="", metavar="TEXT",
                    help="链接标题（≤40 字，可空；省略值即空标题）")
    ls.add_argument("--ttl", choices=("1h", "6h", "24h", "7d"), default="24h",
                    help="有效期（默认 24h）")
    ls.add_argument("--edit", type=int, choices=range(0, 10), default=0,
                    help="可编辑轮数 0-9（默认 0）")
    ls.add_argument("--config", default=None, metavar="FILE")
    ls.add_argument("--data-dir", default=None, metavar="DIR")
    ls.add_argument("--allow", action="append", default=None, metavar="DIR")
    ls.add_argument("--json", action="store_true")
    ls.set_defaults(func=_cmd_link_send)
    lr = lsub.add_parser("receive", help="创建 receive 链接（本机 run 数据目录）")
    lr.add_argument("path", metavar="DIR",
                    help="接收目录；可用 <根名>/<相对路径>")
    lr.add_argument("--title", nargs="?", const="", default="", metavar="TEXT",
                    help="链接标题（≤40 字，可空；省略值即空标题）")
    lr.add_argument("--ttl", choices=("1h", "6h", "24h", "7d"), default="24h",
                    help="有效期（默认 24h）")
    lr.add_argument("--size", type=int, choices=(8, 16), default=8,
                    help="接收容量 8/16 G（默认 8）")
    lr.add_argument("--speed", choices=("off", "30", "50", "100"), default="off",
                    help="上传限速 MB/s（默认 off）")
    lr.add_argument("--config", default=None, metavar="FILE")
    lr.add_argument("--data-dir", default=None, metavar="DIR")
    lr.add_argument("--allow", action="append", default=None, metavar="DIR")
    lr.add_argument("--json", action="store_true")
    lr.set_defaults(func=_cmd_link_receive)
    li = lsub.add_parser("info", help="查看链接清单/容量")
    li.add_argument("url", metavar="URL")
    li.add_argument("--json", action="store_true")
    li.set_defaults(func=_cmd_link_info)

    lpul = lsub.add_parser("pull", help="把 send 链接的文件下载到本地")
    lpul.add_argument("url", metavar="URL")
    lpul.add_argument("--into", default=".", metavar="DIR",
                      help="目标目录（默认当前目录）")
    lpul.add_argument("--zip", action="store_true", help="下载整包 zip 再解压")
    lpul.add_argument("--resume", action="store_true",
                      help="逐文件断点续传（.part + Range）")
    lpe = lpul.add_mutually_exclusive_group()
    lpe.add_argument("--skip-existing", action="store_true",
                     help="已存在且大小相同则跳过")
    lpe.add_argument("--overwrite", action="store_true", help="覆盖已存在文件")
    lpul.add_argument("--json", action="store_true")
    lpul.set_defaults(func=_cmd_link_pull)

    lpu = lsub.add_parser("push", help="把文件上传到 receive 链接")
    lpu.add_argument("url", metavar="URL")
    lpu.add_argument("files", nargs="+", metavar="FILE")
    lpu.add_argument("--json", action="store_true")
    lpu.set_defaults(func=_cmd_link_push)

    # 隐藏入口（daemon）：不出现在 --help，但可被 serve 的 re-exec 调用
    dp = sub.add_parser("daemon")
    dp.add_argument("config")
    dp.set_defaults(func=_cmd_daemon)
    return p


def _argv_requests_serve(argv):
    """判断"未写子命令、其实想 serve"：`peek [路径/旗标...]` 的简写。

    规则：**无参数即 serve**（`peek` 直接预览当前目录）；有参数时剥掉被
    consume 的全局选项（`-h/--help/--version`）后，若剩参数且**首个非选项词不是
    子命令**，也按 `serve` 解析。于是：
      `peek`（无参）        → serve（路径缺省 = 当前目录）
      `peek ./out` / `peek --ttl 5 ./out` / `peek ./out --recursive` → serve
      `peek --help` / `peek --version` → 仍走 argparse 原义
      `peekserver close` / `peekserver status` → 走原子命令
    目录名与子命令重名时（如目录叫 status）用 `./status` 或 `--` 消歧（Unix 惯例）。
    """
    if not argv:
        return True                      # 无参 = 预览当前目录
    rest = list(argv)
    for i, tok in enumerate(rest):
        if tok == "--":
            return True                  # `peek -- <路径>`：显式当路径（消除子命令重名）
        if tok in ("-h", "--help", "--version"):
            del rest[i]
            break
        if not tok.startswith("-"):
            return tok not in _SUBCOMMANDS
    return any(t.startswith("--ttl") or t.startswith("--host") or t.startswith("--port")
               or t == "--recursive" or t in ("--upload", "--overwrite")
               or t.startswith("--json") for t in rest)


def _argv_has_path(argv):
    """是否给了路径参数（`--ttl/--host/--port` 的值不算）。"""
    takes = {"--ttl", "--host", "--port"}
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            return i + 1 < len(argv)
        if tok in takes:
            i += 2
            continue
        if any(tok.startswith(opt + "=") for opt in takes):
            i += 1
            continue
        if tok.startswith("-"):
            i += 1
            continue
        return True
    return False


def main(argv=None):
    parser = build_parser()
    if argv is None:
        argv = sys.argv[1:]
    if not argv:
        # 无参 = 当前目录的临时收发箱（可上传+下载，TTL 默认 15 分钟）
        argv = ["serve", "--upload"]
    elif _argv_requests_serve(argv):
        base = ["serve"]
        if not _argv_has_path(argv) and "--upload" not in argv:
            base.append("--upload")
        argv = base + list(argv)
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
