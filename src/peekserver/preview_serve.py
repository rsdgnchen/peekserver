# preview_serve.py — serve 预览服务、SSH/端口解析与服务锁
# _PreviewServer 与 SSH/隧道/端口小工具；_PreviewHandler 仍在 preview.py。
# 依赖方向：preview_state/preview 在前；preview_daemon 从本模块导入。

try:
    from .config import PEEK_HOST, PEEK_PORT, PEEK_TTL
    from .core import (
        _AUDIO_EXTS,
        _VIDEO_EXTS,
        _BoundedThreadingHTTPServer,
        _detect_lan_ip,
        _root_alias,
    )
    from .preview import _PreviewHandler
    from .preview_state import (
        _PER_PAGE,
        _SINGLE_ASSET_MAX,
        NO_SERVABLE_FILES_MSG,
        _navigable_subdirs,
        _raw_map_build,
        _subdirs_of,
    )
    from .upload import _SERVE_UPLOAD_MAX_FILES
except ImportError:
    pass  # 合并模式：config/core/preview/preview_state/upload 先拼接，名字已在全局空间

import errno
import getpass
import ipaddress
import os
import re
import secrets
import threading
import time


def _is_ssh_session():
    """SSH 会话判定：SSH_CONNECTION（sshd/dropbear 均设置）或 SSH_TTY。"""
    return bool(os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"))


def _usable_tunnel_addr(ip):
    """该地址能否作为 ssh 转发目标：排除回环/链路本地/未指定/组播/保留。

    与 `_usable_lan_ip` 的差别：这里**不排除公网地址**——正相反，公网/VPS 地址才是
    `ssh -L` 的主场景；而被排除的是"转发过去也没有意义"的回环（含 `::1`）与
    "客户端不可能路由到"的链路本地/未指定。
    """
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return not (a.is_loopback or a.is_link_local or a.is_unspecified
                or a.is_multicast or a.is_reserved)


def _ssh_connection_addr():
    """从 `SSH_CONNECTION` 取**服务端地址**（第 3 字段）——ssh 转发目标的首选。

    格式 `<客户端IP> <客户端端口> <服务端IP> <服务端端口>`（未知字段为 `UNKNOWN`）。
    取第 3 字段的理由：它是**客户端当初连通的那个地址**，必然可达；而本机网卡探测
    在"公网进、NIC 只有私网"（云主机 / 1:1 NAT / 容器，见  边界）时会给出一个
    客户端根本够不到的地址。第 1 字段是客户端地址，对"连回来"没有意义，故不用。

    **`SSH_CONNECTION` 是不可信输入**（由环境注入，可被设成任意串），故这里只接受
    严格合法的 IP；任何异常/非法/回环/`UNKNOWN` 一律返回 None——调用方回退网卡探测。
    永不抛异常。
    """
    raw = os.environ.get("SSH_CONNECTION", "")
    if not raw.strip():
        return None
    parts = raw.split()
    cand = parts[2] if len(parts) >= 3 else ""
    if cand and _usable_tunnel_addr(cand):
        return cand
    return None


def _ssh_connection_port():
    """从 `SSH_CONNECTION` 取**客户端源端口**（第 2 字段，非 sshd 监听端口）。

    只是给客户端 `-p` 补一条可选提示——sshd 的监听端口从环境里拿不到。
    非法/未知 → None。
    """
    parts = os.environ.get("SSH_CONNECTION", "").split()
    if len(parts) < 2:
        return None
    try:
        port = int(parts[1])
    except (TypeError, ValueError):
        return None
    return port if 0 < port < 65536 else None


def _suggested_login_user():
    """隧道命令里建议的登录名：`SUDO_USER` → `getpass.getuser()` → `$USER`。

    **为什么不用 `whoami`**（实测否决）：`whoami` 回答"进程有效 UID 叫什么"，而这里是
    "你当初用哪个账号 SSH 登进来的"——`user` 登入后 `sudo peek` 时 `whoami` 给 **root**、
    `SUDO_USER` 给 **user**（`getpass` 也跟着 `USER=root` 走），两者在 `sudo`/服务账号下
    **必然分叉**；且外部命令还要吃"缺命令优雅降级"与 **PATH 劫持**（输出直接进一条给人
    复制执行的命令）两条纪律。故这里纯 stdlib、零子进程。

    返回值只放宽到 shell 安全字符集（`[A-Za-z0-9._-]`，不以 `-` 开头）：它会被拼进一条
    **用户会直接执行**的命令，域/反斜杠账号名宁可退回 None（命令仍打印，冒号前留空由用户补），
    也不冒险拼出可被 shell 解析成别的东西的串。定位是**建议值**，必要时用户改一个词。
    """
    name = ""
    if hasattr(os, "getuid") and os.getuid() != 0:
        name = os.environ.get("SUDO_USER", "").strip()
    if not name:
        try:
            name = (getpass.getuser() or "").strip()
        except (ImportError, KeyError, OSError):
            name = ""
    if not name:
        name = os.environ.get("USER", "").strip()
    if not re.match(r"^[A-Za-z0-9._][A-Za-z0-9._-]*$", name):
        return None
    return name


def _tunnel_hint(bind_host, addr, user, port, token=""):
    """服务端侧能拼出的 `ssh -L` 转发命令；不适用时返回 None。

    只在"**绑定回环**、且能确定一个非回环地址"时给——那正是浏览器在本机、而服务在
    远端/回环的场景（SSH×非私网 / 探测失败 / NAT 主机）。局域网直连（`0.0.0.0` + 私网）
    与本机会话**不给**：前者的 URL 已经直接可达，后者浏览器就在同一台机器（避免噪音、
    不与既有提示抢注意力）。

    命令里的两个刻意选择：
    - 端口用**真实随机端口**（`<port>`），不是模板值；
    - `-o ExitOnForwardFailure=yes`：客户端那个监听口被占时 ssh **立刻失败**，而不是
      "登录成功却没转发"——那会又造出一条"看着像可用"的假链接（本项目已踩过同类）。
    `user` 为 None 时冒号前留空（`@addr` 仍合法、可执行，用户补一个词即可）。
    """
    try:
        port = int(port)
    except (TypeError, ValueError):
        return None
    if not (0 < port < 65536):
        return None
    if (bind_host or "") not in ("127.0.0.1", "::1", "localhost"):
        return None
    if not addr or not _usable_tunnel_addr(addr):
        return None
    cmd = ("ssh -N -o ExitOnForwardFailure=yes -L %d:localhost:%d %s@%s"
           % (port, port, user or "", addr))
    if token:
        cmd += "   # 然后浏览器打开 http://127.0.0.1:%d/%s/" % (port, token)
    port_hint = _ssh_connection_port()
    if port_hint and port_hint != 22:
        cmd += "（若 sshd 非 22 端口，自行加 -p：本次 SSH 客户端源端口 %d 仅供参考）" % port_hint
    return cmd


def _resolve_serve_port(explicit=None):
    """监听端口：`--port` > `PEEK_PORT` > 0（内核在系统临时端口范围内分配）。

    **越界/非数字一律报错，绝不静默退回随机口**：静默换口会让云安全组那类"按端口放行"
    的规则再次悄悄失效——那正是本能力要消灭的失败模式。故这里与 `_resolve_preview_host`
    的"尽力而为、永不抛"**刻意相反**：端口是用户显式意图，模糊不得。

    0 是合法值（= 交给内核，行为同旧版）；范围 1–65535。无效显式值（TypeError/非法
    字符串/空白）同样报错，不做猜测。
    """
    raw = explicit if explicit is not None else PEEK_PORT
    try:
        port = int(raw)
    except (TypeError, ValueError):
        raise ValueError("无效端口: %r（应为 1-65535 的整数，或 0=自动分配）" % (raw,))
    if port != 0 and not (1 <= port <= 65535):
        raise ValueError("无效端口: %s（应为 1-65535，或 0=自动分配）" % port)
    return port


def _bind_error_detail(host, port, exc):
    """监听失败的可操作文案：别让用户面对裸 `Address already in use` 去猜。

    三种最常见病因分开说：端口被占（固定口下**必须**点明"可能是另一个 peek 实例"）、
    地址不属于本机（云主机公网 IP 不在网卡上的典型报错，见）、其余原样回传。
    """
    detail = " %s" % (exc or "")
    if getattr(exc, "errno", None) == errno.EADDRINUSE:
        return ("端口 %s 已被占用（可能是另一个 peek 实例，或其他服务占用了该端口）——"
                "换一个 --port，或先 `peekserver close --all`" % port)
    if getattr(exc, "errno", None) == errno.EADDRNOTAVAIL:
        return ("地址 %s 不属于本机（云主机的公网 IP 常不在网卡上，见 README「云主机」）%s"
                % (host, detail))
    return detail.strip()


def _resolve_preview_host(explicit=None):
    """预览监听地址解析：显式参数 > PEEK_HOST env > SSH×私网 → 0.0.0.0 > 127.0.0.1。

    - explicit：调用方显式指定（AI 工具 host 参数 / ds -P --host）——永远最高优先；
    - env：PEEK_HOST 已设置（shell profile 钉死机器策略）→ 直接采用；
    - SSH 会话 × 默认路由私网 IP → 0.0.0.0：无头盒子的主场景（本机无浏览器、
      暴露面=局域网），返回的 URL 即局域网地址——**打印即披露**，不存在暗地暴露；
    - 其余（本机会话有浏览器不需要 / 公网 IP VPS 不安全 / 探测失败）→ 127.0.0.1（最小暴露）。

    已知误判（文档写明，env/旗标兜底）：云上 1:1 NAT（网卡私网实际半公开 VPC）
    会判"私网"；多宿主只按默认路由判。永不抛异常。
    """
    if explicit:
        if not isinstance(explicit, str) or not explicit.strip():
            return explicit  # 非字符串/空白显式值：原样交回调用方类型校验（保留无效监听地址报错）
        return explicit.strip()
    if os.environ.get("PEEK_HOST"):
        return os.environ["PEEK_HOST"].strip()
    if _is_ssh_session():
        ip = _detect_lan_ip()
        if ip:
            try:
                if not ipaddress.ip_address(ip).is_private:
                    return PEEK_HOST  # 公网 IP（VPS 类）：回环保守
                return "0.0.0.0"
            except ValueError:
                pass  # 非法 IP 形态：保守回环
    return PEEK_HOST

def _serve_upload_count(root):
    """临时收发箱已存在的文件数（跳过隐藏目录；1000 硬顶的近似计数）。"""
    total = 0
    try:
        for _base, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            total += len(files)
            if total >= _SERVE_UPLOAD_MAX_FILES:
                return total
    except OSError:
        pass
    return total


class _PreviewServer:
    """预览 HTTP 服务（运行于分离 daemon 子进程内，见 serve_preview_files）。"""

    def __init__(self):
        self._httpd = None
        self._thread = None
        self._timer = None
        self.token = ""
        self.state = None

    @property
    def active(self):
        return self._httpd is not None

    def start(self, paths, ttl_minutes=None, token=None, host=None, roots=None, names=None,
              raw_map=None, single=None, expand=None, port=0,
              upload=False, upload_dir=None, overwrite=False):
        """启动预览。paths 为已展开的**真实路径**文件列表（父进程已 realpath 化
        并按 realpath 去重）；token 可显式指定（分离 daemon 携带父进程生成的 token，
        保证状态文件/URL 与服务一致——否则服务自生新 token 而父进程 URL 用旧 token，
        404 真机竞态）。
        `names`：`realpath -> 展示用 basename`（父进程写入状态文件、daemon 经
        `preview_run_daemon` 传回）——缺省回退 realpath 的 basename。
        `raw_map`：`raw/` 路由的查表（键 = root 前缀 + 根内相对路径）。父进程已按
        "截断后的 files"建好（含单文件模式自动补登记的兄弟资产），故**传进来即权威**；
        缺省（如直接调用/测试）才按本进程的 `files` 现建一份。两边都经
        `_raw_map_build` 唯一化无根归属的同名文件键，故 URL 不会互相覆盖。
        host：监听地址（默认跟随 PEEK_HOST，默认 127.0.0.1；
        绑 0.0.0.0/:: 时 URL 显示层由 _display_host 展示局域网 IP）。
        upload：临时收发箱；upload_dir 必须是一个服务根目录（或其后代），
        overwrite=True 才允许目录上传覆盖同名文件。"""
        if paths is None or not isinstance(paths, list):
            raise ValueError("文件列表为空")
        abs_files = []
        for p in paths:
            ap = os.path.abspath(os.path.expanduser(str(p)))
            if not os.path.isfile(ap):
                raise ValueError(f"文件不存在: {p}")
            abs_files.append(ap)

        # 单 HTML/SVG：裸 serve（浏览器渲染）；单视频/音频：裸播放页；
        # 其余（含多文件）走固定模板分页画廊。
        # **锚点由调用方指定**（`single=`,）：单文件模式现在会顺带登记兄弟
        # 资产，集合长度不再等于 1，故不能再用 `len(abs_files)==1` 判断——否则
        # `serve page.html` 会退化成画廊页（真机踩到）。未指定时才按集合长度推断。
        single_media = False
        if single is not None:
            try:
                single = os.path.realpath(os.path.abspath(os.path.expanduser(str(single))))
            except (TypeError, ValueError):
                single = None
            if single is not None and not os.path.isfile(single):
                single = None
            if single is not None and single not in abs_files:
                single = None
        if single is None and len(abs_files) == 1:
            ext = os.path.splitext(abs_files[0])[1].lower()
            if ext in (".html", ".htm", ".svg", *_VIDEO_EXTS, *_AUDIO_EXTS):
                single = abs_files[0]
        if single is not None:
            single_media = os.path.splitext(single)[1].lower() in (_VIDEO_EXTS | _AUDIO_EXTS)

        #  目录导航：只发布"服务根之内的子目录"，每个发布过的目录拿一个 id；
        # 客户端靠 id 请求下一层（路径永不来自客户端 → 无穿越面）。
        #  单文件 HTML/SVG：把**该文件所在目录**补作服务根并自动登记其直属兄弟文件——
        # 否则单文件模式下的相对引用（src="pic.png"）无处可查（旧行为：404）。
        roots_real = []
        for r in (roots or []):
            try:
                rr = os.path.realpath(r)
            except OSError:
                continue
            if os.path.isdir(rr) and rr not in roots_real:
                roots_real.append(rr)
        if upload:
            if not upload_dir:
                raise ValueError("上传目录为空")
            upload_dir = os.path.realpath(upload_dir)
            if not os.path.isdir(upload_dir) or not os.access(upload_dir, os.W_OK):
                raise ValueError("上传目录不可写：%s" % upload_dir)
            if not any(upload_dir == r or upload_dir.startswith(r + os.sep)
                       for r in roots_real):
                raise ValueError("上传目录不在服务根内：%s" % upload_dir)
        # 放开"无直属文件即拒绝"——目录是一等条目，服务根下只有子目录时
        # 页面照样能列出它们并按需展开；只有"既无文件、又无可发布子目录"才是用户输入问题
        # （真正空目录 / 只有隐藏项）。判定与目录发布口径同源（`_navigable_subdirs`）。
        if not abs_files and not _navigable_subdirs(roots_real) and not upload:
            raise ValueError(NO_SERVABLE_FILES_MSG)
        siblings = []
        if single and not single_media:
            d = os.path.dirname(os.path.abspath(single))
            if d not in roots_real:
                roots_real.append(d)
            try:
                for nm in sorted(os.listdir(d))[:_SINGLE_ASSET_MAX]:
                    if nm.startswith("."):
                        continue
                    p = os.path.join(d, nm)
                    if os.path.isfile(p):
                        siblings.append(os.path.realpath(p))
            except OSError:
                pass

        token = token or secrets.token_hex(8)
        names = names or {}
        ordered = list(abs_files) + [p for p in siblings if p not in set(abs_files)]
        # 键/URL/展示名用**首见的原始 basename**（软链别名不被 realpath 改掉），
        # ap 才是真实路径（IO/身份/详情面板）；兄弟资产顺延取号。
        for ap in ordered:
            names.setdefault(ap, os.path.basename(ap))
        # raw/ 层级命名空间按服务根建表；无根归属（显式文件参数）的同名文件
        # 会撞键，故交给单一 helper 按文件顺序唯一化（`x.html`、`x.html~2`…）——
        # 父进程写进 cfg 的表与这里现建的回退表同一规则，两端 raw/ URL 不会漂移。
        raw_built, file_raw_built = _raw_map_build(roots_real, ordered, names)
        if raw_map and len(raw_map) == len(ordered):
            # 父进程传表即权威（文件键编号与它一致；值按 ordered 顺序一一对应）。
            files = dict(zip(raw_map.values(), ordered))
            raw_by_key = {fk: rk for rk, fk in raw_map.items()}
        else:
            # 缺省（直接调用/测试），或 daemon 起服前目录又变了导致表与集合数量不符：
            # 退回本进程现建的表（与父进程同一 helper，已存在文件的键完全一致）。
            raw_map = raw_built
            files = dict(zip(file_raw_built, ordered))
            raw_by_key = file_raw_built

        ttl = ttl_minutes if ttl_minutes is not None else PEEK_TTL
        ttl_note = "不自动关闭" if not ttl or ttl <= 0 else "%s 分钟后自动关闭" % ttl
        dir_ids, dir_paths, dirs = {}, {}, {}
        next_dir = 1
        for r in roots_real:
            recs = []
            for rec in _subdirs_of(r, roots_real):
                did = "d%d" % next_dir
                next_dir += 1
                dir_ids[rec["path"]] = did
                dir_paths[did] = rec["path"]
                recs.append(dict(rec, id=did))
            dirs[r] = recs
        self.token = token
        self.state = {"token": token, "single": single, "files": files,
                      "raw_map": raw_map,
                      # 文件键 -> 唯一化后的 raw 键（`_file_entry` 生成 url/k2 用；
                      # 服务模式键天然唯一，不依赖此表）。
                      "raw_by_key": raw_by_key,
                      "raw_aliases": [_root_alias(roots_real, r) for r in roots_real],
                      "roots_real": roots_real, "dir_ids": dir_ids, "dir_paths": dir_paths,
                      "dirs": dirs, "next_dir": next_dir, "next_key": len(ordered) + 1,
                      "by_abspath": {ap: k for k, ap in files.items()},
                      "single_media": single_media, "expand": expand or {},
                      "ttl_note": ttl_note, "roots": roots or [],
                      "upload": bool(upload),
                      "upload_dir": (os.path.realpath(upload_dir) if upload_dir else None),
                      "overwrite": bool(overwrite),
                      "upload_count": (_serve_upload_count(upload_dir)
                                       if upload and upload_dir else 0)}
        _PreviewHandler.state = self.state
        try:
            #：port=0 由内核在系统临时端口范围内分配（缺省，行为同旧版）；
            # 固定端口供云安全组/防火墙按端口放行。显式固定口被占时这里直接失败，
            # 文案由 `_bind_error_detail` 给出可操作指引（不让用户猜裸 errno）。
            httpd = _BoundedThreadingHTTPServer(
                (host or PEEK_HOST, port), _PreviewHandler)
        except OSError as e:
            _PreviewHandler.state = None
            self.state = None
            # 不带"启动预览服务失败"前缀：daemon 入口（preview_run_daemon）读回 error 时
            # 会补一次，前缀会重成两句（真机见过「启动预览服务失败: 启动预览服务失败: …」）。
            raise ValueError(_bind_error_detail(host or PEEK_HOST, port, e))
        httpd.daemon_threads = True
        # 连接级超时在 `_PreviewHandler.timeout`；`httpd.timeout` 被
        # `serve_forever` 忽略，旧行的 0.5 是死代码，已删除。
        self._httpd = httpd
        self._thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        self._thread.start()
        port = httpd.server_address[1]
        pages = 1 if single else max(1, (len(abs_files) + _PER_PAGE - 1) // _PER_PAGE)
        expires = None
        if ttl and ttl > 0:
            # 状态文件跨进程/跨 daemon 读取，只能使用墙钟；进程内驻留等处用 monotonic。
            expires = time.time() + ttl * 60.0
            self._timer = threading.Timer(ttl * 60.0, self.close)
            self._timer.daemon = True
            self._timer.start()
        #：expires 注入 handler 状态——_serve_index 据此渲染 TTL 实时倒计时
        # （URL 由父进程握手后才对外可知，先起服后注入无实际可见窗口）
        self.state["expires"] = expires
        return {"success": True, "token": token, "port": port, "single": bool(single),
                "single_media": bool(single_media),
                "served": len(abs_files), "pages": pages,
                "ttl_minutes": ttl, "ttl_note": ttl_note, "expires": expires}

    def close(self):
        """关闭服务（幂等、线程安全：TTL 线程 / SIGTERM 处理器可重复调用）。"""
        timer, self._timer = self._timer, None
        if timer is not None:
            timer.cancel()
        httpd, self._httpd = self._httpd, None
        self._thread = None
        if httpd is not None:
            try:
                httpd.shutdown()
                httpd.server_close()
            except OSError:
                pass
        _PreviewHandler.state = None
        self.state = None
        self.token = ""
