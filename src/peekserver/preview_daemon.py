# preview_daemon.py — serve 预览的 daemon 生命周期 / 状态文件 / TTL / 清扫
# 父进程只做启动握手与事后关闭；daemon 子进程承载 HTTP 服务。状态文件契约仍与 ds
# 兼容（~/.ds/.preview.json 的 token/pid/port/files/ttl/expires）。

try:
    from .config import _PEEK_VERSION, PEEK_HANDSHAKE, PEEK_HOST, PEEK_TTL, _pid_alive
    from .core import (
        _AUDIO_EXTS,
        _VIDEO_EXTS,
        _clear_state,
        _clear_state_at,
        _detect_lan_ip,
        _display_host,
        _expand_paths,
        _read_state,
        _read_state_at,
        _state_path,
        _wait_pid_dead,
        _write_state_at,
    )
    from .preview_serve import (
        _PreviewServer,
        _resolve_preview_host,
        _resolve_serve_port,
        _ssh_connection_addr,
        _suggested_login_user,
        _tunnel_hint,
    )
    from .preview_state import (
        _HARD_MAX_FILES,
        _SINGLE_ASSET_MAX,
        NO_SERVABLE_FILES_MSG,
        _dedup_files,
        _navigable_subdirs,
        _raw_map_build,
        _real_roots,
    )
except ImportError:
    pass  # 合并模式：config/core/preview 先拼接，名字已在全局空间

import contextlib
import functools
import json
import os
import secrets
import signal
import subprocess
import sys
import tempfile
import threading
import time

# peek 自身入口的可能文件名（daemon re-exec 身份判据，见 _script_path）。
# **刻意不含 `__main__.py`**：`python -m peekserver` 下 argv[0] 正是它，但把它当
# 脚本执行会因相对导入 `from .cli import main` 直接 ImportError——那种情形应返回 None，
# 由调用方改用 `[python, -m, peekserver]`。
_PEEK_ENTRY_NAMES = {"peekserver.py", "peekserver", "ds.py", "ds"}


# serve/close/sweep 会同时读改写同一状态文件；同进程用 RLock 重入，
# 跨进程用状态文件旁的 flock 串行化（daemon 自己的 ready 写入仍是原子 replace）。
_PREVIEW_STATE_RLOCK = threading.RLock()
_PREVIEW_STATE_LOCAL = threading.local()


@contextlib.contextmanager
def _preview_state_lock():
    with _PREVIEW_STATE_RLOCK:
        depth = getattr(_PREVIEW_STATE_LOCAL, "depth", 0)
        if depth:
            _PREVIEW_STATE_LOCAL.depth = depth + 1
            try:
                yield
            finally:
                _PREVIEW_STATE_LOCAL.depth = depth
            return
        lock_path = _state_path() + ".lock"
        fd = None
        fcntl = None
        try:
            os.makedirs(os.path.dirname(lock_path) or ".", exist_ok=True)
        except OSError:
            pass
        try:
            fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        except OSError:
            fd = None
        if fd is not None:
            try:
                import fcntl as _fcntl
                fcntl = _fcntl
                fcntl.flock(fd, fcntl.LOCK_EX)
            except (ImportError, OSError):
                pass
        _PREVIEW_STATE_LOCAL.depth = 1
        try:
            yield
        finally:
            _PREVIEW_STATE_LOCAL.depth = 0
            if fd is not None:
                if fcntl is not None:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_UN)
                    except OSError:
                        pass
                try:
                    os.close(fd)
                except OSError:
                    pass


def _locked_preview_state(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with _preview_state_lock():
            return fn(*args, **kwargs)
    return wrapper


def _script_path():
    """返回 PeekServer 可执行入口路径（daemon 子进程 re-exec 用）；定位不到返回 None。

    判据必须**只看入口名是否像 PeekServer 自己**（`_PEEK_ENTRY_NAMES`），两条纪律缺一不可：
    - **不盲信 `sys.argv[0]`**：当 PeekServer 被**别的程序 import** 后调用 `serve_preview_files`
      时，`sys.argv[0]` 是**宿主程序**的路径，照抄会把宿主当 daemon 再执行一遍
      （真机排查中实测：探针脚本因此自我递归出几十个进程）。
    - **也不接受"任意 `__file__`"**：包模式下 `__file__` 是包内模块文件（如
      `src/peekserver/preview_daemon.py`），当入口 re-exec 会**静默退出 0 且服务根本没起**
      （模块没有 `__main__` 块）；
      `-m peekserver` 模式下 `argv[0]` 是 `peekserver/__main__.py`，当脚本跑会
      `ImportError: attempted relative import with no known parent package`。
      故 `__main__.py` 也不在入口名集合里。

    返回 None 时调用方以 `[python, -m, peekserver]` 起 daemon（包模式的正确形态）——
    单文件产物（`peekserver.py`）与 PATH 上的 console script（`peekserver`）仍各自定位到自己。
    """
    for cand in (sys.argv[0], __file__):
        if cand and os.path.isfile(cand) and os.path.basename(cand) in _PEEK_ENTRY_NAMES:
            return os.path.abspath(cand)
    return None


def _start_daemon_reaper(proc):
    """成功路径独占收尸：daemon 退出（TTL 到 / SIGTERM / 异常）后由
    本线程 `proc.wait()`（= waitpid）回收——否则 Popen 对象随 serve_preview_files
    返回被 GC（Python 3.12+ 的 __del__ 只告警不 wait），daemon 在父进程存活期间
    变僵尸进程（用户可见"预览进程一直驻留"；替换语义还会被 `_pid_alive` 白等）。

    线程为 daemon：父进程（ds 会话）先退出则随进程消亡，daemon 转由 init 回收
    （分离 daemon 语义不变）。同一 proc 只允许这一个 waiter——失败路径的
    `finally` 里 `proc.wait()` 在未起 reaper 时执行，二者互斥不冲突。"""
    def _reap():
        try:
            proc.wait()
        except Exception:
            pass
    t = threading.Thread(target=_reap, name="ds-preview-reaper", daemon=True)
    t.start()


@_locked_preview_state
def serve_preview_files(paths, ttl_minutes=None, recursive=False, host=None, port=None,
                        upload=False, overwrite=False):
    """启动（或替换）临时预览服务（分离 daemon 承载， 第二轮； 加 host）。

    paths：文件或目录（目录展开其中可预览文件，默认一层；recursive=True 递归）。
    host（引擎自动解析）：None → `_resolve_preview_host` 按 显式 env
    （PEEK_HOST）> SSH 会话×私网 → 0.0.0.0 > 127.0.0.1 判定；显式传入
    （用户明确要求）永远最高优先。返回的 url 已按绑定地址显示（0.0.0.0 时为
    局域网 IPv4）——打印即披露。
    port：`--port` > `PEEK_PORT` > 0（内核在系统临时端口范围内分配）。
    固定值供云安全组/防火墙按端口放行；**越界/非法直接报错，不静默退回随机**
    （否则安全组规则会再次悄悄失效）。
    返回 {success, url, host, served, dirs, requested, pages, truncated, token,
    ttl_minutes, tunnel, sg_hint, hint}；失败 success=False。
    `dirs`是**可进入的目录数**：纯子目录目录也能起服务时，`served` 为 0 但 `dirs` > 0。
    """
    requested_n = 0
    upload_dir = None
    try:
        if overwrite and not upload:
            raise ValueError("--overwrite 需要 --upload")
        if upload:
            raw_paths = list(paths) if paths else [os.getcwd()]
            if len(raw_paths) != 1:
                raise ValueError("--upload 只支持一个目录（收到 %d 个路径）" % len(raw_paths))
            upload_dir = os.path.realpath(os.path.abspath(
                os.path.expanduser(str(raw_paths[0]))))
            if not os.path.isdir(upload_dir):
                raise ValueError("--upload 需要一个目录：%s" % upload_dir)
            if upload_dir == os.path.sep:
                raise ValueError("不能对根目录开启上传")
            if not os.access(upload_dir, os.W_OK):
                raise ValueError("目录不可写：%s" % upload_dir)
        bind_host = _resolve_preview_host(host)
        if not isinstance(bind_host, str) or not bind_host.strip():
            raise ValueError("无效监听地址: %r" % (host,))
        bind_host = bind_host.strip()
        bind_port = _resolve_serve_port(port)
        expanded = _expand_paths(paths, recursive)
        requested_n = len(expanded)
        # realpath 化 + 按 realpath 去重（软链别名不再重复上页面），展示名保留首见 basename
        files, names = _dedup_files(expanded)
        roots = _real_roots(paths)
        #  单文件锚点：**在补登记兄弟之前**判定（补完集合长度就不是 1 了），
        # 并随配置传给 daemon——否则 daemon 会因集合>1 退化成画廊页。
        anchor = None
        if len(files) == 1 and os.path.splitext(files[0])[1].lower() in (
                ".html", ".htm", ".svg", *_VIDEO_EXTS, *_AUDIO_EXTS):
            anchor = files[0]
        #  单文件 HTML/SVG：把所在目录补作服务根并**把直属兄弟文件一并登记**——
        # 单文件模式没有目录导航，不在这里补齐，页内 `src="pic.png"` 就查无可查。
        # 登记集合会随配置传给 daemon（daemon 端单文件模式的兄弟也由父进程决定）。
        siblings = []
        if anchor and os.path.splitext(anchor)[1].lower() not in (_VIDEO_EXTS | _AUDIO_EXTS):
            d = os.path.dirname(anchor)
            if d not in roots:
                roots = roots + [d]
            try:
                for nm in sorted(os.listdir(d)):
                    if nm.startswith("."):
                        continue
                    p = os.path.realpath(os.path.join(d, nm))
                    if os.path.isfile(p) and p != anchor:
                        siblings.append(p)
            except OSError:
                siblings = []
            siblings = siblings[:_SINGLE_ASSET_MAX]
            files = files + [p for p in siblings if p not in set(files)]
            for p in siblings:
                names.setdefault(p, os.path.basename(p))
        # raw/ 的层级命名空间按**服务根**建表（键带 root 前缀，同名不遮蔽）——
        # daemon 里 `_PreviewServer.start` 也要用同一张表，故经配置随 `files` 一起传过去
        # （旧版只活在 daemon 内存，`ls` 新登记的文件能算对，父进程却算不出 raw 键）。
        _roots_real = [os.path.realpath(r) for r in roots]
        #：不再按可渲染类型过滤——展开的**全部文件**进 files（下载/列表/标记全用；
        # 安全面不变：仍是展开集合内的白名单文件，路由仍查表、无穿越）。可预览性由
        # _serve_index 按 _index_type != "other" 判（网格画廊只放可预览卡片，列表视图全量）。
        truncated = 0
        if len(files) > _HARD_MAX_FILES:
            truncated = len(files) - _HARD_MAX_FILES
            files = files[:_HARD_MAX_FILES]
        # 目录是一等条目——服务根下只有子目录、没有直属文件时，页面仍能
        # 列出这些目录并按需展开，故"无文件"不再拒绝启动；只有"既无文件、又无可发布子目录"
        # （真正空目录 / 只有隐藏项）才是输入错误。`served` 仍只数文件，目录另以 `dirs` 披露
        # （否则终端只说"可服务 0 个文件"，把有内容的预览说成空的）。
        navigable_dirs = _navigable_subdirs(_roots_real)
        if not files and not navigable_dirs and not upload:
            raise ValueError(NO_SERVABLE_FILES_MSG)
        # 截断后收紧展示名表（daemon 侧按此渲染），避免残留已丢弃文件的表项
        names = {p: names[p] for p in files if p in names}
        # raw/ 层级命名空间按**服务根**建表（键带 root 前缀，同名不遮蔽）——键的
        # 编号必须与 daemon 端 `_PreviewServer.start` 的取号规则一致（`files` 顺序 + 1），
        # 故**截断之后**才建表；daemon 经 cfg 拿到同一张表，两端的 `raw/` URL 不会漂移。
        # 显式文件参数没有归属根，多个目录的同名文件都会退回裸 basename 撞键
        # （旧实现后者静默覆盖前者 → 两条 entry 的 raw URL 相同、点第一个打开第二个）。
        # 故与 daemon 共用 `_raw_map_build`，按文件顺序唯一化（`x.html`、`x.html~2`…）。
        raw_map, _file_raw_key = _raw_map_build(_roots_real, files, names)
        # 替换语义：先关旧预览并等它退净（旧 daemon 的清理会操作共享状态文件，
        # 不等会让旧进程的清状态动作清掉新服务的 ready——真机竞态）
        old = _read_state()
        shutdown_preview()
        if old and old.get("pid"):
            _wait_pid_dead(old["pid"])
        token = secrets.token_hex(8)
        ttl = ttl_minutes if ttl_minutes is not None else PEEK_TTL
        script = _script_path()
        # 包模式（pip install -e .）：定位不到单文件入口，用 `-m peekserver` 起 daemon
        # （绝不能用 sys.argv[0]——那可能是导入 peek 的宿主程序，见 _script_path）。
        cmd_prefix = [sys.executable, script] if script \
            else [sys.executable, "-m", "peekserver"]
        # 状态文件路径显式传给子进程（argv）——子进程与原进程读写同一文件
        # （生产 = ~/.ds/.preview.json；测试可 patch _state_path 隔离，两端一致）。
        state_path = _state_path()
        _write_state_at(state_path, {"stage": "starting", "token": token, "files": files,
                                     "names": names, "raw_map": raw_map, "single": anchor,
                                     "expand": {"paths": [str(x) for x in (paths or [])],
                                                "recursive": bool(recursive)},
                                     "ttl_minutes": ttl, "host": bind_host,
                                     "port": bind_port, "roots": roots,
                                     "upload": bool(upload), "upload_dir": upload_dir,
                                     "overwrite": bool(overwrite)})
        # daemon 崩溃诊断：stderr 不再 DEVNULL——捕获到匿名临时文件（delete-on-close，
        # 父进程关闭即无磁盘残留，daemon 持 dup fd 写匿名 inode）。失败时读回给用户。
        daemon_err = tempfile.NamedTemporaryFile()
        proc = subprocess.Popen(
            cmd_prefix + ["daemon", state_path],
            start_new_session=True, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=daemon_err,
        )
        try:
            # 握手超时用 PEEK_HANDSHAKE（默认 30s，可配）：受限内存设备上
            # 双 Python 驻留 + swap 压力会把 daemon 就绪拖到十几秒，固定 5s 会过早放弃。
            # 语义「daemon 最终就绪则成功，否则报错」——存活进程不轻易被杀。
            deadline = time.monotonic() + PEEK_HANDSHAKE
            timed_out = False
            st = None
            while True:
                st = _read_state_at(state_path)
                if st and st.get("stage") in ("ready", "error"):
                    break
                if proc.poll() is not None:  # 进程已退出：救不回来了，尽快报错
                    break
                if time.monotonic() >= deadline:  # 安全兜底：进程仍活着但迟迟不就绪
                    timed_out = True
                    break
                time.sleep(0.05)
            # daemon 崩溃诊断：优先 state 已写入的 error；缺失时退回捕获的 stderr + 退出码，
            # 不再甩「未知错误」（daemon 的 stderr 此前被 DEVNULL 吞掉，真实异常丢失）。
            daemon_detail = None
            daemon_err.flush()
            daemon_err.seek(0)
            raw = daemon_err.read(4096).decode("utf-8", "replace").strip()
            if raw:
                daemon_detail = raw
            if daemon_detail is None and proc.poll() is not None:
                daemon_detail = "daemon 退出码 %s" % proc.returncode
            if st is None or st.get("stage") != "ready":
                if (st or {}).get("error"):
                    detail = st["error"]
                elif daemon_detail:
                    detail = daemon_detail
                elif timed_out:
                    detail = "daemon 未在 %s 秒内就绪" % PEEK_HANDSHAKE
                else:
                    detail = "未知错误"
                # daemon 侧的用户输入类失败（固定端口被占 / 地址不属于本机）也要
                # 带上 error_kind——此前只有**父进程**抛 ValueError 时才标 input，daemon
                # 报回来的同类错误被判成"非输入"，CLI 端就不点明病因了。
                payload = {"success": False, "error": "预览服务启动失败: %s" % detail}
                if (st or {}).get("error_kind"):
                    payload["error_kind"] = st["error_kind"]
                return payload
            port = int(st.get("port", 0))
            if not port:
                return {"success": False, "error": "预览服务启动失败: 端口未就绪"}
            #：成功路径独占收尸——daemon 退出（TTL/SIGTERM）即被本线程
            # waitpid 回收，父进程存活期间不残留僵尸进程（见 _start_daemon_reaper）。
            _start_daemon_reaper(proc)
        finally:
            # delete-on-close：成功后 daemon 仍持 dup fd 写匿名 inode（无磁盘残留），
            # 失败路径已在此前从 fd 读回诊断。
            daemon_err.close()
            #  孤儿防护：握手失败（异常/超时/未 ready）时 kill 已 spawn 的子进程，
            # 否则它可能成为无状态记录的僵尸 daemon（真机残留；成功路径不改）。
            if not st or st.get("stage") != "ready" or not st.get("port"):
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except Exception:
                    pass
                _clear_state_at(state_path)
        #：URL 显示地址——绑 0.0.0.0/:: 时展示探测到的局域网 IPv4
        # （手机/他机可点开；探测失败回退 127.0.0.1）；其余按绑定地址显示。
        display_host = _display_host(bind_host)
        url = "http://%s:%d/%s/" % (display_host, port, token)
        pages = int(st.get("pages", 1))
        served = int(st.get("served", len(files)))
        ttl_note = st.get("ttl_note", "")
        lan_note = ""
        if bind_host in ("0.0.0.0", "::"):
            lan_note = "（监听 0.0.0.0：局域网/公网可见，注意暴露面——token+TTL 兜底，用完关闭）"
            if display_host.startswith("127."):
                # 绑了全网卡却探测不到可用地址时，URL 只能是回环——**他机连不上**。
                # 这种"看着像可用"的链接必须明确喊出来，否则用户会把 127.0.0.1 发给别人。
                lan_note += ("；[WARN] 探测不到本机局域网 IP，上面的链接只对本机有效——"
                             "请显式指定本机地址：`--host <你的IP>`（或设 PEEK_HOST）")
        #：绑定回环时浏览器可能不在本机（SSH 远端），补一条**客户端侧**的
        # `ssh -L` 命令。地址优先 `SSH_CONNECTION` 的服务端字段（客户端刚连通的那个
        # 地址，必然可达），回退网卡探测；两者都无 → None（不做假按钮，同）。
        tunnel = _tunnel_hint(bind_host, _ssh_connection_addr() or _detect_lan_ip(),
                              _suggested_login_user(), port, token)
        #：绑非回环 = 已暴露给本机之外——云主机/NAT/VPS 上最常见的坑是
        # "链接发出去了但安全组没放行该端口"。这里只做**提醒**（不改绑定、不改安全面）；
        # 回环绑定不给（没有暴露面）。
        sg_hint = None
        if bind_host not in ("127.0.0.1", "::1", "localhost"):
            sg_hint = ("若从其他机器/公网访问，需在云安全组或防火墙放行端口 %d"
                       "（固定端口可加 `--port <端口>`，避免每次改规则）" % port)
        return {
            "success": True, "url": url, "host": bind_host, "token": token,
            "port": port, "sg_hint": sg_hint,
            "served": served, "requested": requested_n, "pages": pages,
            "dirs": len(navigable_dirs),
            "truncated": truncated, "ttl_minutes": ttl, "ttl_note": ttl_note,
            "upload": bool(upload), "upload_dir": upload_dir,
            "overwrite": bool(overwrite), "tunnel": tunnel,
            "hint": ("收尾弹询回车即关（提示词维持 [y/N] 继续/退出？）；无弹询时链接保留到 "
                     + ttl_note + "；也可主动 close_preview。" + lan_note),
        }
    except ValueError as e:
        # 输入类错误（路径不存在 / 无可服务文件 / 非法监听地址）：非服务故障，
        # 携带 error_kind 让 CLI 端直接点明病因，不再误框为「预览启动失败」。
        return {"success": False, "error": str(e), "error_kind": "input"}
    except Exception as e:
        _clear_state()
        return {"success": False, "error": "预览服务异常: %s" % e}


def close_preview_tool():
    """关闭当前预览服务（幂等；未开启返回 closed=False，不报错）。"""
    st = _read_state()
    shutdown_preview()
    return {"success": True, "closed": bool(st and st.get("pid"))}


def preview_active():
    """预览服务是否存活（function_tools 注入工具定义 / main·ui 钩子判定）。"""
    st = _read_state()
    if not st or st.get("stage") != "ready":
        return False
    if not _pid_alive(st.get("pid")):
        return False
    if st.get("expires") and time.time() > float(st["expires"]):
        return False
    return True


def preview_version_mismatch():
    """当前 daemon 与本次 CLI 是否**不是同一份代码**（返回 (daemon_ver, this_ver)）。

    动机：身份校验要求**标记写入方**记录 `dev`+`ino`——升级后若只换二进制、
    没重跑 `peekserver serve`，旧 daemon 仍在跑旧代码、写出的标记**没有身份字段**，于是
    退回 `isfile` 判据，"重建同名文件被旧标记误删"的旧 bug 会看起来"没修好"。
    这里让工具自己把这件事喊出来，而不是让用户去猜。
    """
    st = _read_state() or {}
    return st.get("version"), _PEEK_VERSION


def _read_cmdline(pid):
    """读 `/proc/<pid>/cmdline` 并按 NUL 切成 argv；不可读返回 None。

    `/proc` 不存在（非 Linux）或进程已退出 → None——调用方据此退回保守行为，
    绝不因"探测能力缺失"而误杀或漏杀。
    """
    try:
        with open("/proc/%d/cmdline" % int(pid), "rb") as f:
            raw = f.read()
    except (OSError, ValueError, TypeError):
        return None
    if not raw:
        return None
    return [a.decode("utf-8", "replace") for a in raw.split(b"\0") if a]


def _is_preview_daemon_argv(argv):
    """argv 是否**确为**本项目预览 daemon 的调用。

    单文件/console script：`[<python>, <peek 入口>, "daemon", <config>]`；
    包模式：`[<python>, "-m", "peekserver", "daemon", <config>]`。三条要求：
    - 首参数含 `python`（排除"首参数恰好叫 daemon 的可执行文件"）；
    - `daemon` 恰在**子命令位**（script 形态 rest[1]、`-m` 形态 rest[2]
      ——**位置**判据；构建脚本里作为路径段出现的 `daemon` 不在这个位置，故不被误认）；
    - `daemon` 之后**恰有一个**参数（父进程交给 daemon 的配置/状态文件路径），
      且它看起来是路径（含 `/` 或以 `.json` 结尾）。

    判据**刻意不看配置文件名**：生产是 `~/.ds/.preview.json`，但 `PEEK_CONFIG_DIR`
    与测试都把它隔离成别的名字（真机教训——初版按 `.preview.json` 结尾判，结果
    `close` 连自己的 daemon 都不杀了）。

    **不覆盖 ds 侧的旧形态**（实测）：`ds.py --preview-daemon <config>` 的子命令段是
    `--preview-daemon` 而非 `daemon`，本判据判 False——抽取后 ds 的执行体已改为调用
    `peekserver serve`/`peekserver daemon`，故 ds 自己不起这种进程；真有残留时靠 TTL 兜底。
    """
    if len(argv) < 4 or "python" not in os.path.basename(argv[0]).lower():
        return False
    rest = argv[1:]
    if rest[0] == "-m":
        # 包模式：`-m peekserver daemon <config>`
        if len(rest) != 4 or rest[2] != "daemon":
            return False
        config = rest[3]
    else:
        # 单文件/console script：`<peek 入口> daemon <config>`
        if len(rest) != 3 or rest[1] != "daemon":
            return False
        config = rest[2]
    return ("/" in config) or config.endswith(".json")


def _pid_is_preview_daemon(pid):
    """pid 是否确为本项目的预览 daemon（B58，评审； 收窄判据）。

    状态文件可能残留已被 SIGKILL 的旧 pid，而 pid 会被系统复用——原先只
    `_pid_alive` 就 SIGTERM，可能误杀无关进程（ds 常以 root 运行）。判据见
    `_is_preview_daemon_argv`；`/proc` 不可读时返回 True，保持原回收行为
    （不因探测能力缺失而放弃清理）。
    """
    argv = _read_cmdline(pid)
    if argv is None:
        return True
    return _is_preview_daemon_argv(argv)


def _find_preview_daemons(exclude=()):
    """扫进程表，返回本机所有预览 daemon 的 pid（升序）。

    给 `close --all` 与 `sweep` 用：状态文件只记得**一个** pid，文件丢失/被覆盖后
    孤儿 daemon 谁都收不到，只能等 TTL。判据与 `_pid_is_preview_daemon` 同源；
    `exclude` 里的 pid（通常是状态文件记的当前会话）不参与扫描结果——
    活跃会话由既有路径按 `_wait_pid_dead` 纪律关闭，扫描不抢它的活。

    非 Linux（无 `/proc`）返回空列表：能力缺失时静默退回"只认状态文件那一个"。
    **僵尸不算**（与 `_kill_daemons` 同口径）：已停未被收尸的进程不再持有服务，
    但它仍出现在 `/proc` 且 argv 可读——不排除的话，测试进程里"已退出但父进程尚未
    wait 的 daemon"会被当成"还在跑"（实测因此误报）。
    """
    try:
        names = os.listdir("/proc")
    except OSError:
        return []
    skip = {int(p) for p in exclude if p}
    found = []
    for name in names:
        if not name.isdigit():
            continue
        pid = int(name)
        if pid in skip:
            continue
        argv = _read_cmdline(pid)
        if argv and _is_preview_daemon_argv(argv) and not _pid_is_zombie(pid):
            found.append(pid)
    return sorted(found)


def _pid_is_zombie(pid):
    """pid 是否已停但未被收尸（Linux `/proc/<pid>/stat` 第 3 列 = `Z`）。"""
    try:
        with open("/proc/%d/stat" % int(pid), "rb") as f:
            data = f.read().decode("utf-8", "replace")
    except (OSError, ValueError, TypeError):
        return False
    # comm 可能含空格/括号：取最后一个 ')' 之后的字段，state 紧跟其后
    rp = data.rfind(")")
    if rp < 0:
        return False
    fields = data[rp + 1:].split()
    return bool(fields) and fields[0] == "Z"


def _kill_daemons(pids):
    """SIGTERM 一批 daemon 并等其退净；返回**仍未退净**的 pid 列表。

    身份由调用方用 `_find_preview_daemons` 的判据保证（不在这里重复校验）。

    **僵尸也算退净**：`os.kill(pid, 0)` 对僵尸恒成功，但僵尸只是等父进程 `waitpid`
    的空壳、不再持有端口或服务（真机里 daemon 的父进程已不在，会被 init 回收）。
    被测/被调进程若正好是**本进程的子进程**，调用方应自行 `wait()`；这里只负责
    如实区分"还活着"与"已停但未收尸"。
    """
    for pid in pids:
        try:
            os.kill(int(pid), signal.SIGTERM)
        except (OSError, ValueError, TypeError):
            pass
    for pid in pids:
        try:
            _wait_pid_dead(int(pid))
        except (OSError, ValueError, TypeError):
            pass
    return [pid for pid in pids if _pid_alive(pid) and not _pid_is_zombie(pid)]


@_locked_preview_state
def shutdown_preview(all_sessions=False):
    """关闭当前预览服务（幂等、无服务时 no-op、绝不抛异常）：
    kill daemon（SIGTERM，子进程自行清理）+ 等其退净 + 清状态文件。

    `all_sessions=True`（`peekserver close --all`）：先按状态文件关当前会话，
    再扫进程表收掉**其余** peekserver daemon（孤儿——状态文件丢失/被覆盖时谁都收不到，
    只能等 TTL）。返回 `{"success", "killed": [...], "remaining": [...]}`；上一版返回
    None，调用方无从知晓孤儿是否真被收掉。

    `success` 是 **CLI/调用方的契约字段**（`_emit` 缺省按失败处理）——真机踩过：
    只返回 `killed`/`remaining` 时 `peekserver close --all` 明明收干净了却打印
    `[ERROR] 关闭失败`。
    """
    st = _read_state()
    pid = st.get("pid") if st else None
    if pid and _pid_is_preview_daemon(pid):
        try:
            os.kill(int(pid), signal.SIGTERM)
        except (OSError, ValueError, TypeError):
            pass
        # 等退净（测试暴露）：daemon 的 SIGTERM 处理器异步清状态文件，
        # 不等它退出就返回 → 迟到的清理会删掉下一次 serve 刚写入的 starting
        # 状态（serve 替换路径本就 _wait_pid_dead，此处对齐同一纪律）。
        try:
            _wait_pid_dead(int(pid))
        except (OSError, ValueError, TypeError):
            pass
    _clear_state()
    killed, remaining = [], []
    if all_sessions:
        # 当前会话已退净，扫描看不到它；剩下的 peekserver daemon 就是孤儿
        killed = _find_preview_daemons()
        remaining = _kill_daemons(killed)
    return {"success": True, "killed": killed, "remaining": remaining}


@_locked_preview_state
def preview_sweep():
    """启动清扫：清死进程/过期/未完成 spawn 的
    状态残留（用户重启后残留的孤儿服务由 TTL 自关，此处只做状态文件卫生——活跃服务不动）。

    返回 `{"success", "orphans", "killed", "remaining"}`：孤儿 = 进程表里的 peekserver daemon 减去状态文件记的当前会话
    ——状态文件丢失后，这是唯一能收掉那些 daemon 的路径。
    """
    st = _read_state()
    if st:
        if st.get("stage") != "ready":
            # B65（评审）：starting/error 可能是**并发 serve 刚写入**的状态——
            # 无条件清掉会让启动方轮询不到 ready，30s 超时后杀掉自己刚起的 daemon。
            # 状态文件仍"新鲜"（mtime 在握手窗口内）就不动它，只清真正陈旧的残留。
            try:
                age = time.time() - os.path.getmtime(_state_path())
            except OSError:
                age = None
            if age is None or age > max(5.0, float(PEEK_HANDSHAKE)):
                _clear_state()
            else:
                # 新鲜 starting/error 说明某个 serve 正在启动/收尾；此时
                # 状态里还没有 pid，按进程表算孤儿会误杀刚 spawn 的 daemon。
                return {"success": True, "orphans": 0, "killed": [],
                        "remaining": []}
        else:
            pid = st.get("pid")
            expired = bool(st.get("expires")) and time.time() > float(st["expires"])
            if expired:
                try:
                    # B58（评审）：过期也只在身份确为预览 daemon 时才杀（pid 可能已被复用）
                    if _pid_alive(pid) and _pid_is_preview_daemon(pid):
                        os.kill(int(pid), signal.SIGTERM)
                        #  修：杀了要**等它退净**（对齐 shutdown_preview/serve 的同一纪律）。
                        # 不等会有真实后果：调用方（或下一次 serve）在旧进程仍存活时继续，
                        # 而它的 SIGTERM 处理器还会异步去清共享状态文件。实测暴露方式——
                        # 测试里"已 sweep 掉的 daemon"仍在跑，被随后的用例当成"本机已有预览"。
                        _wait_pid_dead(int(pid))
                except OSError:
                    pass
                _clear_state()
            elif not _pid_alive(pid):
                _clear_state()
    orphans = _find_preview_daemons(exclude=[(st or {}).get("pid")])
    remaining = _kill_daemons(orphans)
    return {"success": True, "orphans": len(orphans), "killed": orphans,
            "remaining": remaining}


def preview_run_daemon(config_path):
    """分离 daemon 子进程入口（隐藏 `--preview-daemon` 分支，main.py 调用）。

    无交互、无 API：加载配置 → 启动服务 → 写回 ready（真实端口/pid/过期）→ 常驻；
    TTL 到或收到 SIGTERM 时关闭并清状态文件。任何异常写 stage=error 后退出。
    状态读写**始终使用 argv 传入的 config_path**（与父进程同一文件）。
    使用 os._exit 绕开父进程注册的 atexit（子进程独立接管清理）。
    """

    def _sigterm(sig, frame):
        server.close()
        _clear_state_at(config_path)
        os._exit(0)

    try:
        with open(config_path) as f:
            cfg = json.loads(f.read())
        server = _PreviewServer()
        signal.signal(signal.SIGTERM, _sigterm)
        info = server.start(cfg.get("files", []), ttl_minutes=cfg.get("ttl_minutes"),
                            token=cfg.get("token"), host=cfg.get("host"),
                            roots=cfg.get("roots") or [],
                            names=cfg.get("names") or {},
                            raw_map=cfg.get("raw_map") or {},
                            single=cfg.get("single"),
                            expand=cfg.get("expand"),
                            port=cfg.get("port") or 0,
                            upload=bool(cfg.get("upload")),
                            upload_dir=cfg.get("upload_dir"),
                            overwrite=bool(cfg.get("overwrite")))   # 
        #：mark 路由写队列用同一个状态文件（handler 经 st.state_path 定位）
        if server.state is not None:
            server.state["state_path"] = config_path
            #：页面「关闭服务」按钮 → daemon close（停服+清状态+退出）
            server.state["close_cb"] = server.close
        bind_host = cfg.get("host") or PEEK_HOST
        payload = {
            "stage": "ready", "version": _PEEK_VERSION,
            "token": cfg.get("token", info["token"]),
            "pid": os.getpid(), "port": info["port"], "files": cfg.get("files", []),
            "served": info["served"], "pages": info["pages"],
            "host": bind_host, "ttl_minutes": info["ttl_minutes"],
            "ttl_note": info["ttl_note"], "expires": info["expires"],
            "roots": cfg.get("roots") or [],
            # 展示名与 raw/ 查表也落盘——调试/重启都要读同一份，
            # 且 `_persist_files` 之后 merged 的 `files` 与它们必须同源
            "names": cfg.get("names") or {}, "raw_map": cfg.get("raw_map") or {},
            "single": cfg.get("single"), "single_media": info["single_media"],
            "expand": cfg.get("expand") or {},
        }
        _write_state_at(config_path, payload)
        while server.active:
            time.sleep(0.5)
        _clear_state_at(config_path)
        os._exit(0)
    except SystemExit:
        raise
    except Exception as e:
        try:
            _write_state_at(config_path, {"stage": "error", "error": str(e),
                                          "error_kind": "input"})
        except Exception:
            pass
        try:
            os._exit(1)
        except SystemExit:
            raise


def preview_capability_hint():
    """查询/对话模式预览建议（main._build_system_prompt 注入）。

     同类：AI 不自知能力就不会建议使用。查询/对话模式无工具注入，但用户
    "帮我预览/看看这个文件夹"类需求真实存在——告知 AI 可建议用户自行运行
    `ds -P 路径`（零 token、无 key 可用），exec 模式仍由 AI 直接调 serve_preview。
    恒定注入（preview 模块在即能力在），一行成本。
    """
    return (
        "\n\n【产物预览建议】终端无法展示图片/HTML 渲染效果/文件夹总览时，可建议用户"
        "自行运行 `ds -P 路径` 启动临时预览（打印浏览器链接、TTL 自动关闭、无需 API key；"
        "局域网设备直开加 --host 0.0.0.0）；执行模式（-x）下则由你直接调 serve_preview 工具。\n"
    )
