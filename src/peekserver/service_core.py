# service_core.py — 常驻服务骨架：单实例锁/有界线程服务器/_ServiceServer/run_service
# 只做绑定、线程、关闭与启动编排；HTTP 路由在 routes_base.py 与 routes_*.py，
# 索引状态在 preview.py。

import http.server
import os
import secrets
import signal
import sys
import threading

try:
    from .auth import (
        _auth_has_user,
        _auth_init,
    )
    from .config import (
        _PLUGIN_STORAGE_QUOTA_DEFAULT,
        _service_data_dir,
        _service_host,
        _service_port,
        _validate_allow_roots,
    )
    from .core import (
        _cleanup_stale_temps,
        _cleanup_stale_temps_bg,
        _display_host,
        _ensure_dir_700,
        _within_roots,
    )
    from .plugins import (
        _ensure_plugins_dir,
        _load_plugins,
        _plugin_upload_sweep,
        _plugin_upload_sweeper,
    )
    from .preview import (
        _bind_error_detail,
        _PreviewHandler,
        _service_state,
    )
    from .routes_base import (
        _ServiceHandler,
    )
    from .service_config import (
        _config_auth,
        _config_hosting,
        _config_plugin_quota,
        _config_plugins_dir,
        _config_roots,
        _config_server_name,
        _config_trash,
        _config_unknown_keys,
        _config_upload,
        _load_service_config,
        _service_name,
    )
    from .settings import (
        _load_seen_roots,
        _load_settings,
        _removed_roots,
        _save_seen_roots,
    )
    from .shares import (
        _share_purge,
        _share_reset_on_start,
        _share_sweeper,
    )
    from .trash import (
        _trash_sweeper,
    )
    from .upload import (
        _UPLOAD_DEFAULT_MAX,
    )
except ImportError:
    pass  # 合并模式：先拼接的模块已在全局空间


# 每连接一线程，必须给并发连接设上限；满时直接 503，避免匿名慢连接
# 把线程/fd 打满（`timeout` 只限制单连接空闲时长，不限制连接条数）。
_SERVICE_MAX_CONNECTIONS = 128


_SERVICE_LOCK_NAME = "service.lock"


def _acquire_service_lock(data_dir):
    """数据目录单实例锁（flock，进程退出自动释放）。返回 fd。"""
    path = os.path.join(data_dir, _SERVICE_LOCK_NAME)
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError as e:
        raise ValueError("无法创建服务锁 %s: %s" % (path, e))
    try:
        import fcntl
    except ImportError:
        os.close(fd)
        raise ValueError("服务模式需要 POSIX 文件锁（fcntl）；Windows 请用 WSL 或 serve 预览")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise ValueError("另一个 PeekServer 实例正在使用数据目录: %s" % data_dir)
    try:
        os.ftruncate(fd, 0)
        os.write(fd, ("%d\n" % os.getpid()).encode("ascii"))
        os.fsync(fd)
    except OSError:
        pass
    return fd


def _release_service_lock(fd):
    try:
        os.close(fd)
    except OSError:
        pass


class _BoundedThreadingHTTPServer(http.server.ThreadingHTTPServer):
    """有界连接槽的 ThreadingHTTPServer。

    `ThreadingMixIn` 每 accept 一个连接就起一个线程；`timeout` 只能让单连接在
    60s 空闲后断开，挡不住“同时开 N 条连接保持慢发”的匿名耗尽。这里用
    `BoundedSemaphore` 限制同时处理的连接数，满时直接 503 + close，不进入排队。
    """

    def __init__(self, addr, handler, max_connections=_SERVICE_MAX_CONNECTIONS):
        self.max_connections = max(1, int(max_connections))
        self._slots = threading.BoundedSemaphore(self.max_connections)
        super().__init__(addr, handler)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            try:
                request.sendall(b"HTTP/1.0 503 Service Unavailable\r\n"
                                b"Connection: close\r\nContent-Length: 0\r\n\r\n")
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


class _ServiceServer:

    """常驻 HTTP 服务：绑定、线程、关闭；状态只活在内存，重启后重建。"""

    def __init__(self, roots, host, port, data_dir, auth, upload=None, trash=None,
                 name="", hosting=None, plugins_dir=None, plugin_quota=None,
                 protected_paths=None):
        self.roots = roots
        self.host = host
        self.port = port
        self.data_dir = data_dir
        self.auth = auth
        self.upload = upload or {"max_bytes": _UPLOAD_DEFAULT_MAX}
        # 保留期默认关闭（0）；这里与 `_config_trash` 保持同一默认，
        # 避免未显式传 config 的构造路径静默启用 30 天硬删。
        self.trash = trash or {"retention_days": 0}
        self.hosting = hosting or {"public_base": ""}
        self.plugins_dir = plugins_dir or os.path.join(data_dir, "plugins")
        # 服务自身数据/插件目录永远不发布、不写；config 目录由调用方补。
        protected = list(protected_paths or [])
        protected.extend([data_dir, self.plugins_dir])
        # 上次进程被杀/重启可能留下大临时文件；启动时先清顶层遗留。
        stale = _cleanup_stale_temps([root["path"] for root in roots])
        if stale:
            print("[run] 清理遗留临时文件 %d 个" % stale, file=sys.stderr, flush=True)
        # 子目录里的带标记遗留有界后台清理；不阻塞启动。
        threading.Thread(target=_cleanup_stale_temps_bg,
                         args=([root["path"] for root in roots],), daemon=True).start()
        self.state = _service_state(roots, protected_paths=protected)
        self.state["name"] = name
        self.state["pv_secret"] = secrets.token_bytes(32)
        # 分享解锁签名密钥持久化；启动时顺手清掉超过保留期的旧分享。
        _share_purge(data_dir)
        self.state["auth"] = auth
        self.state["data_dir"] = data_dir
        self.state["upload"] = self.upload
        self.state["trash"] = self.trash
        self.state["hosting_public_base"] = (self.hosting or {}).get("public_base", "")
        # app 插件清单只在启动时读取；新增/修改后重启生效。
        self.plugins = _load_plugins(self.plugins_dir)
        self.state["plugins"] = self.plugins
        self.state["plugin_quota"] = int(plugin_quota or _PLUGIN_STORAGE_QUOTA_DEFAULT)
        if self.plugins:
            print("[plugins] 已加载 %d 个 app 插件：%s"
                  % (len(self.plugins), ", ".join(p["title"] for p in self.plugins)),
                  file=sys.stderr, flush=True)
        self.port_actual = None
        self._httpd = None
        self._thread = None

    def _prepare_plugins(self):
        """static 插件只准备 data 目录并标记 available；没有 gateway/端口。"""
        for plugin in self.plugins:
            data_path = plugin.get("data_path")
            if data_path:
                try:
                    os.makedirs(data_path, mode=0o700, exist_ok=True)
                    os.chmod(data_path, 0o700)
                except OSError as exc:
                    print("[plugins] %s 数据目录不可用：%s" % (plugin["id"], exc),
                          file=sys.stderr, flush=True)
                    plugin["available"] = False
                    continue
            plugin["available"] = True

    def start(self):
        try:
            httpd = _BoundedThreadingHTTPServer(
                (self.host, self.port), _ServiceHandler,
                max_connections=_SERVICE_MAX_CONNECTIONS)
        except OSError as e:
            raise ValueError(_bind_error_detail(self.host, self.port, e))
        httpd.daemon_threads = True
        _PreviewHandler.state = self.state
        self._httpd = httpd
        self.port_actual = httpd.server_address[1]
        self._thread = threading.Thread(target=httpd.serve_forever,
                                        kwargs={"poll_interval": 0.2}, daemon=True)
        self._thread.start()
        self._prepare_plugins()
        # 启动先清超龄的未完成分片会话，避免断点续传数据长期占配额。
        try:
            _plugin_upload_sweep(self.plugins)
        except Exception:
            pass
        return self

    def close(self):
        httpd, self._httpd = self._httpd, None
        self._thread = None
        if httpd is not None:
            try:
                httpd.shutdown()
                httpd.server_close()
            except OSError:
                pass
        if _PreviewHandler.state is self.state:
            _PreviewHandler.state = None


def run_service(allow, host=None, port=None, data_dir=None, allow_root_user=False,
                config_path=None, name=None):
    """启动常驻服务（前台阻塞，直到 SIGTERM/SIGINT）。

    配置优先级：CLI > 环境变量 > JSON 配置文件 > 默认值；`--allow` 非空时覆盖配置 roots。
    返回退出信息；输入/绑定错误抛 ValueError（CLI 转成退出码 1）。
    """
    if os.name == "posix" and hasattr(os, "geteuid") and os.geteuid() == 0:
        if not allow_root_user:
            raise ValueError("服务模式默认拒绝以 root 运行；请用专用非 root 用户，"
                             "或显式加 --allow-root-user（仅容器/受控环境）")
        print("[WARN] 以 root 运行 PeekServer；请确认允许根与数据目录的权限边界",
              file=sys.stderr, flush=True)
    cfg, cfg_file = _load_service_config(config_path)
    unknown_cfg = _config_unknown_keys(cfg)
    if unknown_cfg:
        print("[WARN] 配置含未知键，已忽略：%s" % "、".join(unknown_cfg),
              file=sys.stderr, flush=True)
    cfg_server = cfg.get("server") or {}
    if not isinstance(cfg_server, dict):
        raise ValueError("配置 server 必须是对象")
    if name is None:
        env_name = os.environ.get("PEEKSERVER_NAME")
        name = env_name if env_name else _config_server_name(cfg)
    name = _service_name(name)
    cfg_roots = _config_roots(cfg, os.path.dirname(cfg_file))
    roots = _validate_allow_roots(allow if allow else cfg_roots)
    host = host if host is not None else (os.environ.get("PEEKSERVER_HOST")
                                          or cfg_server.get("host"))
    port = port if port is not None else (os.environ.get("PEEKSERVER_PORT")
                                          or cfg_server.get("port"))
    bind_host = _service_host(host)
    bind_port = _service_port(port)
    data_dir = _service_data_dir(data_dir)
    plugins_dir, plugins_src = _config_plugins_dir(cfg, data_dir,
                                                   os.path.dirname(cfg_file))
    plugin_quota = _config_plugin_quota(cfg)
    _ensure_plugins_dir(plugins_dir)
    auth = _config_auth(cfg)
    upload = _config_upload(cfg)
    trash = _config_trash(cfg)
    hosting = _config_hosting(cfg)
    # 保留期来源三态 ui > config > default；config 值单独留一份，
    # 供 UI「reset」删掉 settings 覆盖后回落。
    trash_cfg_days = trash["retention_days"]
    trash_cfg_src = "config" if "trash" in cfg else "default"
    trash_src = trash_cfg_src
    settings = _load_settings(data_dir)
    if "trash_retention_days" in settings:
        try:
            stored = int(settings["trash_retention_days"])
            if 0 <= stored <= 365:
                trash["retention_days"] = stored
                trash_src = "ui"
        except (TypeError, ValueError):
            pass
    _ensure_dir_700(data_dir)
    # 允许根可以包含服务自身目录（尊重显式 --allow），但这些目录永远不发布、
    # 不写；启动时把重叠与 home 根的风险说清楚，而不是替操作者硬性拒绝。
    protected_paths = [data_dir, cfg_file if cfg_file else "", plugins_dir]
    root_paths = [root["path"] for root in roots]
    overlap = []
    for raw in protected_paths:
        if not raw:
            continue
        try:
            real = os.path.realpath(raw)
        except OSError:
            continue
        if _within_roots(real, root_paths) and real not in overlap:
            overlap.append(real)
    if overlap:
        print("[WARN] 允许根包含服务自身数据/配置/插件目录（已隐藏且只读）：",
              file=sys.stderr, flush=True)
        for path in overlap:
            print("  %s" % path, file=sys.stderr, flush=True)
        print("  建议把 --allow 指向专用目录；服务只保护自身目录，不替用户判断其它文件。",
              file=sys.stderr, flush=True)
    home = os.path.realpath(os.path.expanduser("~"))
    if home in root_paths:
        print("[WARN] 允许根包含用户 home；开启 show_hidden 会列出 .ssh/.config 等"
              "隐藏目录，请自行确认风险", file=sys.stderr, flush=True)
    # 上次记录的根若已被移除，其 .trash 不再被扫描；提示一次后更新记录。
    removed = _removed_roots(_load_seen_roots(data_dir),
                             [root["path"] for root in roots])
    if removed:
        print("[WARN] 检测到 %d 个已移除的根，其 .trash 不再被扫描：" % len(removed),
              file=sys.stderr, flush=True)
        for rec in removed:
            print("  %s" % rec["path"], file=sys.stderr, flush=True)
        print("  查看：peekserver trash list --root-path '<目录>'",
              file=sys.stderr, flush=True)
        print("  清理：peekserver trash empty --root-path '<目录>' --yes",
              file=sys.stderr, flush=True)
    _auth_init(data_dir)
    if not _auth_has_user(data_dir, auth["username"]):
        raise ValueError("未初始化管理员：先运行 `peekserver user set-password "
                         "--data-dir %s`" % data_dir)
    lock_fd = _acquire_service_lock(data_dir)
    service = None
    stop = threading.Event()

    def _stop(signum, frame):
        stop.set()

    old_term = old_int = None
    try:
        # 清分享/覆盖 roots.json 必须在单实例锁之后，避免误启第二个实例
        # 或启动失败路径清掉运行中实例的链接。
        _save_seen_roots(data_dir, [{"path": root["path"], "name": root["name"]}
                                   for root in roots])
        released = _share_reset_on_start(data_dir)
        if released:
            print("[run] 已释放 %d 条链接（重启即失效）" % released,
                  file=sys.stderr, flush=True)
        service = _ServiceServer(roots, bind_host, bind_port, data_dir, auth,
                                 upload, trash, name=name, hosting=hosting,
                                 plugins_dir=plugins_dir, plugin_quota=plugin_quota,
                                 protected_paths=protected_paths)
        # 来源与 config 回退值随 state 下发；在 start() 前写入，避免首个请求读不到。
        service.state["trash_src"] = trash_src
        service.state["trash_cfg_days"] = trash_cfg_days
        service.state["trash_cfg_src"] = trash_cfg_src
        service.start()
        old_term = signal.signal(signal.SIGTERM, _stop)
        old_int = signal.signal(signal.SIGINT, _stop)
        url_host = _display_host(bind_host)
        url = "http://%s:%d/" % (url_host, service.port_actual)
        if bind_host not in ("127.0.0.1", "::1", "localhost"):
            print("[WARN] 绑定非回环地址：HTTP 明文，密码/session 可能被窃听；"
                  "仅限可信局域网/VPN，公网请用 Caddy/Nginx 终止 TLS", file=sys.stderr,
                  flush=True)
        print("PeekServer 服务已启动：%s" % url, flush=True)
        print("  允许根：%s" % "、".join(root["path"] for root in roots), flush=True)
        print("  配置文件：%s%s" % (cfg_file, "" if os.path.isfile(cfg_file)
                                     else "（不存在，使用默认值）"), flush=True)
        print("  数据目录：%s" % data_dir, flush=True)
        print("  插件目录：%s（来源 %s）" % (plugins_dir, plugins_src), flush=True)
        print("  管理员：%s（登录页 /login）" % auth["username"], flush=True)
        print("  回收站保留：%s（来源 %s）" % (
            "不自动清理" if not trash["retention_days"]
            else "%d 天" % trash["retention_days"], trash_src), flush=True)
        print("  按 Ctrl+C 或 SIGTERM 停止", flush=True)
        threading.Thread(target=_trash_sweeper,
                         args=(roots, trash, data_dir, stop),
                         daemon=True).start()
        threading.Thread(target=_share_sweeper,
                         args=(data_dir, stop),
                         daemon=True).start()
        threading.Thread(target=_plugin_upload_sweeper,
                         args=(service.plugins, stop),
                         daemon=True).start()
        stop.wait()
        print("PeekServer 服务已停止", flush=True)
        return {"success": True, "url": url, "host": bind_host,
                "port": service.port_actual, "roots": roots}
    finally:
        if old_term is not None:
            signal.signal(signal.SIGTERM, old_term)
        if old_int is not None:
            signal.signal(signal.SIGINT, old_int)
        stop.set()
        if service is not None:
            service.close()
        _release_service_lock(lock_fd)
