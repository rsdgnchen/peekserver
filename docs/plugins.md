# PeekServer app 插件：业务模型、标准与安全

> **本文是 app 插件的唯一权威文档。** 业务模型、设计取舍、插件包/清单、运行模型、
> 存储桥、安全边界、边缘情况、UI 与测试计划都在这里。

> **实现状态**：`type=static` + `origin=path`；OS 托管 `/apps/<id>/<launch-token>/`，
> 不跑插件进程/端口；iframe sandbox + storage bridge；每插件服务端 SQLite 存储。
> `type=service`、`subdomain` 与安装 UI/热插拔尚未实现，文中标注「后续」的内容
> 不要当成已可用功能。

## 0. 一句话模型

**PeekServer 是 OS，插件是安装进 OS 的 app；登录 OS 是唯一身份来源，app 由 OS 托管，
不要求用户再登录一次，也不为静态 app 常驻后台服务。**

---

## 1. 业务模型

### 1.1 定位

PeekServer 不是“插件市场”，也不是“把任意 URL 嵌进来的 iframe 管理器”。它的目标是：

- 一个自托管的 **Web OS**：文件、预览、分享是 OS 能力；
- app 插件是 OS 里的应用：有自己的界面、自己的数据、自己的网络出口；
- 用户登录一次，打开 app 不再登录；OS 负责生命周期、鉴权、托管和边界。

### 1.2 静态 app 与服务 app

| 类型 | 例子 | 需要什么 | OS 做什么 |
|---|---|---|---|
| `static` | chat-demo、静态 notes/PWA、工具页面 | HTML/JS/CSS/资源 | 按需托管文件；不启动进程 |
| `service` | terminal、需要 SQLite/同步/长任务的后端 | 一个后端进程 | 管理进程生命周期；只绑 loopback；代理请求 |

**静态插件不是服务。** 它没有自己的 `http.server`、没有端口、没有守护进程；OS 读文件
并返回即可。`service` 是例外，必须单独做安全评估（尤其 `exec`）。

### 1.3 一个登录、一个入口、一个端口

- **登录**：只有 PeekServer 登录；插件不重复登录（v1 复用 session，v2 由 OS 托管）。
- **入口**：侧栏 `plugins`（或 `group=system` 进 SYSTEM），点击在右侧 iframe 打开。
- **端口**：目标部署只需要主站的 80/443（或内网/WG 的单个端口）；不要求客户端访问
  额外的插件端口，也不要求每个插件有域名。
- **公开**：插件没有独立的公开 URL；未登录不能使用。已登录用户直接打开 app path 是
  允许的，但 app 仍是 sandboxed opaque origin，不能读 OS。

### 1.4 来源与信任

- 单管理员、自托管；插件由管理员放入插件根目录（drop-in），没有市场/自动下载。
- 插件按“你安装的代码”对待：默认受信来源，但仍用 sandbox 限制它读 OS；插件自己的
  网络/存储仍可能泄露它自己的数据，管理员要像安装桌面 app 一样判断来源。
- 不做签名/市场/自动更新（当前范围）；未来若做，另立设计。

### 1.5 数据归属

- 插件数据属于插件；OS 不读、不写插件的业务数据，只提供受控存储通道。
- v1：`<plugins_root>/<id>/data/`（0700）存在，但 static app 的浏览器数据仍在插件
  origin 的 localStorage/IndexedDB；`data/` 主要留给 service。
- v2（A2，已实现 0.61.0）：bridge 把数据放 `<plugins_root>/<id>/data/storage.sqlite3`
  （OS 存储 API，登录态读写）；A1 的浏览器 IndexedDB 数据仍在原浏览器，不自动迁移。
  两者都不暴露宿主文件 API。
- 卸载默认保留数据；显式 purge 才删除；备份由管理员/插件负责。

### 1.6 部署形态

同一个标准必须同时适配：

- 本机 `127.0.0.1`；
- 内网 LAN（HTTP，可信网络）；
- 云主机（Caddy/Nginx 终止 TLS，只放行 80/443）；
- WireGuard/Tailscale 等私网；
- 未来子域/公网方案（可选，不是 v2 前置条件）。

因此 **不能把“每个插件一个端口”作为标准**，也不能假设客户端能访问 8081。

---

## 2. 设计思路

### 2.1 为什么 v1 的 port gateway 不是终局

v1 给每个 static 插件起一个 gateway 端口，是为了快速得到“独立 origin + session 鉴权”。
它解决了当时的隔离问题，但带来结构性问题：

- 需要额外防火墙端口；云上只放行 80/443 时不可用；
- 主站 HTTPS 时，`http://host:8081` 是 mixed content；
- 每个 static app 都有一个“后台服务”，违背“插件只是文件”的直觉；
- 端口是 cap（auth 在 gateway），不是 OS 的原生 app 加载路径。

**结论：port 模式已从 0.60.0 移除，不再作为任何部署形态的标准。**

### 2.2 核心矛盾：origin、存储、隔离

浏览器有硬约束：

| 方案 | 一个端口 | 独立 origin | 原生 localStorage/IndexedDB | 隔离 OS |
|---|---|---|---|---|
| 同源 path + 无 sandbox | 是 | 否（同源） | 是 | 否 |
| 同源 path + sandbox（无 `allow-same-origin`） | 是 | opaque | **否** | 是 |
| 同源 path + `allow-same-origin` | 是 | 同源 | 是 | 否 |
| 子域（443） | 是 | 是 | 是 | 是（需要 DNS/TLS/SSO） |
| 每插件端口 | 否 | 是 | 是 | 是 |

因此“单端口 + 隔离 + 有持久化存储”不能靠浏览器白拿；必须有 **storage bridge**（同源
path）或 **子域 + SSO**。v2 选 bridge，因为它不依赖 DNS/证书，适合内网/云/WG 全场景。

### 2.3 v2 架构（A1/A2 已实现）

```text
Caddy/Nginx :80/:443
        │
        ▼
PeekServer 127.0.0.1:8080
  ├─ /              OS shell（登录、文件管理、侧栏）
  ├─ /apps/<id>/<token>/  static 插件 assets（launch token 校验后直接返回）
  └─ /api/...       OS API（cookies + CSRF；插件不直接使用）
        │
        ▼ iframe（sandbox，无 allow-same-origin）
  /apps/<id>/<token>/index.html
        │  opaque origin
        ├─ 网络：manifest `network` 白名单
        └─ 存储：postMessage bridge → 主壳 /api/plugins/<id>/storage
                              → <plugins_root>/<id>/data/storage.sqlite3
```

关键点：

- **static 插件没有独立进程/端口**；OS 只是静态文件服务器 + 鉴权 + CSP。
- iframe 不带 `allow-same-origin`，插件是 opaque origin，读不到主站 DOM/cookie/storage。
- 插件 HTML 响应带 `CSP: sandbox ...`，所以**直接打开 `/apps/<id>/<token>/` 也还是 opaque
  origin**；没有主壳 bridge 时 app 应显示“请从 PeekServer 打开”，不能访问 OS。
- 插件 assets 仍在主站 origin 下取（加载脚本/CSS/图片），但文档 origin 是 opaque；
  `connect-src` 只允许 manifest 声明的网络 origin，不包含 `'self'`，避免插件直接打
  OS API。
- 主站 CSP 只需 `frame-src 'self'`；主站 `script-src` 仍 nonce-only，不内联插件 JS。
- 存储 API 只接受主壳登录态 + CSRF + Origin；插件 `connect-src` 不含 `'self'`，
  不能直接调 API。

### 2.4 为什么不允许 `allow-same-origin`

`allow-same-origin` + `allow-scripts` 的第三方 iframe 等价于同源代码：它能读主站
localStorage、IndexedDB、DOM，能带主站 cookie 调 API；sandbox 失去意义。

因此：

- 第三方/普通插件：**不允许** `allow-same-origin`；必须走 bridge。
- 只有第一方、与 OS 同仓库、接受同源风险的“内置页面”才可例外；目前不开放这个类别。

### 2.5 为什么第一版不做子域

子域（`chat-demo.example.com`，同 443）能同时解决 origin 与存储，且不要求改 app；但它需要：

- 域名/通配 DNS、TLS 证书（Caddy/Nginx 配置）；
- 主域与子域的 SSO：父域 cookie 或 main → 子域 launch token；
- 每个插件一个 Host 路由/证书管理。

它是很好的 **可选方案**，但不适合作为“内网、云、WG 都同一套”的默认标准。v2 先用
path + bridge；子域保留为后续扩展（例如不想改的第三方 app）。

### 2.6 static 插件生命周期（v2）

```text
放入 <plugins_root>/<id>/  → 重启/扫描 → 清单校验 → 侧栏出现
打开 → 主壳签发 token → /apps/<id>/<token>/ → iframe sandbox → bridge 握手 → app 运行
关闭 → iframe 卸载 → bridge 释放；assets 不驻留进程
升级 → 替换 assets/清单 → 重启/刷新（不做热插拔）
卸载 → 移除代码；data 默认保留
```

没有“启动插件服务”这一步；只有 `service` 插件才有 start/stop/health。

### 2.7 service 插件的边界（后续）

- 只有确实需要后端能力时才用 `service`：terminal、同步、长任务、需要 SQLite 的服务。
- OS 管理进程：只绑 `127.0.0.1`/Unix socket，由 OS 代理；**不暴露公网端口**。
- 失败只影响该插件；有健康检查/重启上限/日志；`exec` 独立安全评估（local-only/
  step-up/审计）。
- notes 若能做成 static/PWA，就不应该为了“有后端”而变成 service。

---

## 3. 插件包与清单

### 3.1 目录

```text
<plugins_root>/<id>/
  plugin.json          # 清单
  assets/              # static app 的 HTML/JS/CSS/资源；不可执行
  data/                # OS 创建，0700；service/A2 使用
```

- 目录名必须等于 `id`（小写字母/数字/连字符）。
- `plugins_root` 默认 `<data_dir>/plugins`；可用 `plugins.dir` /
  `PEEKSERVER_PLUGINS_DIR` 覆盖。根目录 0700，拒绝 `/`、软链、非目录。
- 插件根之外的文件不属于插件；OS 不把允许根、SQLite、配置暴露给插件。

### 3.2 清单字段

```json
{
  "api": 1,
  "id": "chat-demo",
  "title": "DeepSeek",
  "version": "0.3.4",
  "type": "static",
  "origin": "path",
  "group": "plugins",
  "order": 10,
  "entry": "index.html",
  "assets": "assets",
  "data": "data",
  "capabilities": ["net"],
  "network": ["https://api.deepseek.com"],
  "license": "MIT"
}
```

| 字段 | 必填 | 说明 | v2 状态 |
|---|---|---|---|
| `api` | 是 | 宿主接口版本；当前 **1** | 保持 |
| `id` | 是 | 目录名一致；`[a-z0-9-]+` | 保持 |
| `title` | 是 | 侧栏名，1–40 字符，纯文本 | 保持 |
| `version` | 否 | 显示/审计 | 保持 |
| `type` | 是 | `static` 或 `service` | `static` 默认；`service` 后置 |
| `origin` | 否 | `path`（默认，已实现）/`subdomain`（未实现） | `port` 已移除 |
| `port` | 否 | — | 已移除；旧清单会被跳过 |
| `group` | 否 | `plugins`（默认）/`system` | 保持 |
| `order` | 否 | 同组排序，默认 100 | 保持 |
| `entry` | 否 | 根路径文件，默认 `index.html` | 保持 |
| `assets` | 否 | 静态资源目录，默认 `assets` | 保持 |
| `data` | 否 | 数据目录，默认 `data` | 保持 |
| `capabilities` | 否 | `storage`/`net`/`exec`；未知拒绝 | `exec` 后置 |
| `network` | 否 | 允许的 http(s) origin；app CSP `connect-src` | 保持 |
| `license` | 否 | 许可 | 保持 |
| `min_peek` | 否 | 最低 PeekServer 版本（预留） | 保持 |

`url` 清单（v0.1）已废弃，加载时跳过并提示迁移。`subdomain`/`service` 当前只告警跳过；
v2 实现前不要假装可用。

### 3.3 校验与失败

- 清单必须 JSON 对象；`api=1`；`id` 与目录一致；`title` 非空纯文本；`assets`/`entry`
  必须存在；旧 `origin=port` 清单会被跳过；`network` 只允许 http(s) origin。
- 非法插件**只跳过自己**，打印原因，不影响主站/其他插件。
- 重复 `id`/目录、大小写近似、软链根、越界 path 一律拒绝。
- 清单变更后需要重启/重新扫描；当前无热插拔。

---

## 4. 运行模型

### 4.1 legacy port 模式（已移除）

早期实现为每个 static 插件起独立 gateway 端口；它带来额外端口、mixed content 与
每插件进程，已移除。当前只用 v2 path 托管。

### 4.2 v2：static 由 OS 托管（已实现 A1/A2）

1. 主站路由 `/apps/<id>/<launch-token>/`；token 校验失败/裸 path 返回 401 页面。
2. `assets/` 按 realpath 解析，拒绝 `..`、NUL、软链外逃、根外；不列目录；MIME +
   `nosniff`；`Cache-Control: no-store`（或内容指纹缓存，后定）。
3. `entry` 作为目录/SPA fallback；其余 404。
4. 响应 CSP：`sandbox allow-scripts ...`，`frame-ancestors 'self'`，`connect-src`
   仅 manifest `network`，`frame-src 'none'`，`object-src 'none'`，`base-uri 'none'`，
   `form-action 'none'`；`Referrer-Policy: no-referrer`；不加 `X-Frame-Options`（要
   允许主壳 iframe）。
5. 主壳 iframe：`sandbox="allow-scripts allow-forms allow-downloads allow-popups"`
   （按 app 需要最小增补；**不含** `allow-same-origin`）。
6. 插件通过 bridge 读写自己的存储；A2 后端为 `/api/plugins/<id>/storage`（SQLite）；
   没有 bridge 就报错，不自动降级到同源。
7. **没有 gateway 端口**；主站进程就是 static 文件服务器。chat-demo 实测不再监听 8081。

实现补充（0.59.0）：

- URL 是 `/apps/<id>/<launch-token>/`；token 绑定 plugin id、TTL 1h、HMAC 签名。
  裸 `/apps/<id>/` 返回 401；带 token 的 assets 不依赖 session cookie（sandbox 子资源
  可能不发送 cookie），token 到期后 401。
- sandbox 文档是 opaque origin；assets 响应带 `Access-Control-Allow-Origin: null` /
  `Access-Control-Allow-Credentials: true` / `Cross-Origin-Resource-Policy: cross-origin`，
  避免 Chrome 把脚本/CSS 当作跨源 no-cors 响应 ORB 拦截（实测必需）。
- HTML 响应带 `CSP: sandbox` + `script-src 'self'`；assets 响应不带 sandbox。
- 主站仍只把 `frame-src 'self'` 放进主壳 CSP。

### 4.3 鉴权、直接访问与 401

- 主站 session cookie 是唯一身份；`/apps/` 每次请求校验。
- 未登录：401 页面（复用 PeekServer 终端壳，提示「请登录后使用」）；不加 XFO/
  `frame-ancestors 'none'`，否则主壳 iframe 看不到。
- 登录过期：iframe 内 401；用户回主站登录后刷新/重开插件。
- 直接打开 `/apps/<id>/`：裸 path 401；带 token 的 path 仍受 CSP sandbox（opaque
  origin），没有主壳 bridge，app 显示“请从 PeekServer 打开”，不能读 OS。token URL 是
  OS 签发的启动凭据，复制后在 TTL 内可用；这是能力，不是身份。
- 不在 `/apps/` 下暴露 OS API；主站 API 仍要求 CSRF/Origin；插件 `connect-src`
  不含 `'self'`，不能直接 fetch OS API。
- **launch 刷新**：`GET /api/plugins/<id>/launch`（登录态）返回新的
  `{url, expires}`；主壳在 token 临近/已过期时先刷新再渲染 iframe。
- **握手 nonce**：HTML 响应注入一个带 per-response nonce 的启动脚本，
  读取 iframe URL 的 `peek-launch` 并在 load 后发 hello；主壳校验 `hello.launch`，
  第三方文档被导航进 iframe 后拿不到 nonce，不能接管 bridge。插件磁盘资产不改；
  >4 MiB 的 HTML 跳过注入。iframe 不授予 `microphone`。

### 4.4 生命周期

- 当前：启动扫描；新增/修改重启主站；无 enable/disable UI。
- 目标：drop-in + 重启/显式 rescan；static 无进程；service 才 start/stop/health。
- 卸载：移除代码；data 默认保留；purge 需显式确认。
- 升级：替换 assets/清单；不做热替换；旧 iframe 关闭后新开。

### 4.5 UI

- 侧栏 `plugins`（`group=system` 进 SYSTEM）；行点击打开 `.mn` 全屏插件视图。
- 隐藏文件管理器 `.cmd`/`.stat`/列表/分页/操作条；保留顶栏与侧栏；行 active；
  再点/文件导航退出；手机同宽。
- 状态：加载中、401、404、bridge 超时、插件错误；不要用裸 HTML。
- 主站不内联插件 JS、不放松主站 CSP；插件页由插件自己负责。

---

## 5. 存储桥（storage bridge）

### 5.1 为什么需要

sandbox 不带 `allow-same-origin` 时，插件的 `localStorage`/`IndexedDB` 不可用（访问抛
异常）。chat-demo 的实际用量：

- `settings.ts`：localStorage 8 个 key（API Key、语言、主题、位置、音色、思考、
  搜索、侧栏）；
- `chat/db.ts`：IndexedDB `chat-demo` v11，stores `sessions`、`sessionSummaries`、
  `files`、`sessionsStaging`、`filesStaging`；附件是 **Blob**；有导入暂存事务。

所以 bridge 不是“只包一下 localStorage”，而是要有 **KV + Blob + 批量/事务** 的最小
存储 API。

### 5.2 握手与信任

```text
iframe → parent: {peek:1, kind:"hello"}
parent: 校验 event.source === 该 iframe.contentWindow
parent → iframe: MessagePort / 会话 nonce
iframe → parent: {op:"get"|"put"|"delete"|"batch", ...}
parent: 按 iframe 对应的 plugin id 命名空间执行
```

- **不依赖 `event.origin`**：sandbox 下是 `"null"`，不能作为身份；身份来自主壳持有的
  `iframe.contentWindow` 映射。
- 不接受插件自称的 `pluginId`；父页只认“这个 iframe 是哪个插件”。
- 每次请求有 request id；父页校验操作/大小/类型；错误返回结构化错误，不把宿主异常
  细节泄露给插件。
- bridge 只暴露存储；不暴露文件系统、session、允许根、选中项、OS API。
- **theme/accent 消息**：父页 ready 后经同一私有 port 推
  `{t:"theme", theme:"light"|"dark"}` 与 `{t:"accent", accent:"#rrggbb", name:"blue"}`；
  切主题、改 accent、插件握手时重推。插件只把它写成 `--peek-accent`，自己用 color-mix
  推导 surface/border，不写回服务端；bridge 就绪前用中性灰 fallback，
  避免 Haze 紫/蓝底上刷新闪绿；直接打开无 bridge 时仍提示从 PeekServer 打开。

### 5.3 存储 API（A2 已实现）

父页 bridge 把插件的 `get/getAll/put/delete/clear/batch` 映射到同源 API；插件永远
拿不到 URL/CSRF/session，也读不到宿主文件。

```text
POST /api/plugins/<id>/storage
Content-Type: application/json; X-CSRF-Token: <主壳 CSRF>; Origin: <主站>

{op:"get",    store, key}            -> {success:true, found:true|false, value?}
{op:"getAll", store}                 -> {success:true, values:[...]}
{op:"put",    store, key, value}     -> {success:true}
{op:"delete", store, key}            -> {success:true}
{op:"clear",  store}                 -> {success:true}
{op:"batch",  ops:[{op:"put"|"delete"|"clear",...}]}
                                     -> {success:true, count:N}
```

```text
POST /api/plugins/<id>/blob          # 原始 body，Content-Length 必需
  -> {success:true, id, size, type}
GET  /api/plugins/<id>/blob/<blob_id>  # 登录态；流式返回，attachment

POST /api/plugins/<id>/blob/session          # {size,type} -> {upload_id,chunk,offset}
POST /api/plugins/<id>/blob/session/<uid>    # Content-Range: bytes a-b/total -> {offset}
GET  /api/plugins/<id>/blob/session/<uid>    # 续传查询 -> {offset,size,type}
POST /api/plugins/<id>/blob/session/<uid>/complete -> {id,size,type}
POST /api/plugins/<id>/blob/session/<uid>/cancel
```

- **鉴权**：登录 session + CSRF + Origin；`<id>` 必须是已加载、`origin=path` 且
  `available` 的插件。插件自身 `connect-src` 不含 `'self'`，不能直接调用。
- **分页**：`getAll` 支持 `limit`（1–200）+ `cursor`（上一页 `next` 的 key）；
  单页字节硬顶 8 MiB。bridge 的 `getAll` 内部逐页拉取后拼接，插件侧接口不变；
  无 `limit` 的旧调用保留 32 MiB 硬顶。
- **存储**：每插件一个 `<plugins_root>/<id>/data/storage.sqlite3`，表
  `kv(store,key,value BLOB,updated_at)`；目录 0700、DB 0600；JSON 值以 UTF-8
  存储，`getAll` 按 key 排序。`data` 与 `assets` 不能重叠（否则 DB 会经 `/apps`
  成为可下载资产，加载时拒绝）。
- **Blob（A2.1a）**：父页把 `Blob` 直传 `POST /api/plugins/<id>/blob`，值里只存
  `{"__peek_blob_ref__":{"id","type","size"}}`；读取时按需 `GET .../blob/<id>` 还原为
  `Blob`。单请求流式，绕开 16 MiB 单条/24 MiB 请求限制。
  旧 `{"__peek_blob__":{...b64...}}` 仍可读但不自动迁移；值必须是 JSON 可序列化对象。
- **分片/续传（A2.1b/）**：默认 8 MiB/块（服务端上限 64 MiB），元数据落
  `blob_uploads`、块落 `data/uploads/<uid>.part`（0700/0600）；只接受与 `received`
  严格衔接的 `Content-Range`，偏移不符 409 `offset`，总大小不符 400 `range`；未完成
  会话按 `size` 预留配额（普通写入不能吃掉预留），每插件最多 2 个在途会话（429
  `busy`）；启动 + 每小时清理超过 24h 的会话与孤儿块。bridge 只在 Blob 大于块大小时
  走分片，插件侧接口不变（chat-demo 零改动）。
- **限制**：`plugins.quota_bytes` 默认 1 GiB/插件；单条 value 16 MiB；请求体 24 MiB；
  `batch` ≤1000 ops；配额按 `key+value` 字节 + blob `size` 计；无 `limit` 的
  `getAll` 单次响应 ≤32 MiB（超限 413 `code=too_large`）。超限返回 413 +
  `code=quota|too_large|batch_too_large`；
  `batch` 在单事务内执行，任一失败整体回滚。
- **错误**：400 `bad_request`；404 插件不存在；413 配额/大小；500 `storage_error`；
  未登录 401、CSRF/Origin 403。
- **审计/日志**：只记插件 id、op、结果/条数；不记 key/value/blob 内容，不写日志；
  blob id 在访问日志里脱敏。
- **Blob 边界**：blob 只落 `<plugins>/<id>/data/blobs/`，不经 `/apps`、`/h`、
  `/s` 暴露；下载必须登录态；未被 kv 引用且超过 10 分钟宽限的 blob 由 GC 删除。
- **明文**：v1 不做应用层加密（标准库无 AEAD），依赖 0700/0600 + OS 磁盘加密；
  API key 等敏感值仍由插件以明文经 bridge 读写。
- **迁移**：A1 的浏览器 IndexedDB 数据不自动迁移；首次使用从空存储开始（插件自己的
  导出/导入负责旧数据）。
### 5.4 A1 / A2（A1/A2 已实现）

| | A1 浏览器 IndexedDB | A2 服务端 `data/` |
|---|---|---|
| 存储位置 | 主站 origin 的 IndexedDB，按插件 id 命名空间 | `<plugins_root>/<id>/data/` |
| 跨设备 | 否（每浏览器） | 是 |
| 后端 | 主壳页面 | OS HTTP 存储 API |
| 无痕/清站点/换设备 | **丢失** | 保留（需登录） |
| 离线 | 可用（本地） | 不可用（需服务器） |
| 代价 | 最小；同今天 chat-demo 行为 | 配额/Blob/事务/备份/清理/鉴权/明文落盘 |
| 状态 | **已实现** | **已实现** |

bridge 接口保持稳定；A1→A2 只换父页后端，chat-demo 客户端不改。A1 数据不自动迁移。

### 5.5 第三方 static app 接入 bridge

- 把 `localStorage`/`IndexedDB` 调用换成父页 bridge 的
  `get/getAll/put/delete/clear/batch`；接口稳定，A1→A2 只换父页后端，app 客户端不改。
- 设置通常同步初始化：等 bridge ready 或先读一个快照；不能假设 `localStorage` 存在。
- 附件 Blob 通过 bridge 存取；导入/导出的暂存事务用 `batch` 保持原子性。
- 主题与 accent 由父页经私有 port 推送（`{t:"theme"}` / `{t:"accent"}`）；插件写成
  `--peek-accent` 后自行推导 surface，不写回服务端。
- 旧版浏览器 origin 的 localStorage/IndexedDB 不会自动迁移；导出/导入由 app 自己负责。

### 5.6 官方 chat-demo 的存储与 A1/A2 边界

官方 `deepseek-ai/chat-demo` 本身**没有后端**：

- `src/services/settings.ts` 用 `localStorage` 存 API key/语言/主题/音色等；
- `src/services/chat/db.ts` 用 IndexedDB 存 sessions / files / summaries / staging；
- 附件是 Blob；历史导出/导入是 ZIP，不是服务器同步。

因此官方在无痕、清站点数据、换设备时同样会丢；A1 只是把同一语义搬到主壳
IndexedDB（为了 sandbox/opaque origin 下仍可用）。**用户实测“无痕要重输 key”是预期，
不是设置 bug。**

A2 已把 settings/sessions/files 落到
`<plugins_root>/<id>/data/storage.sqlite3`，通过 PeekServer 登录态跨窗口/设备读取；
API key 仍以明文落盘（0700/0600 + 磁盘加密），插件本身仍需拿到明文才能调 API。
配额/审计见 §5.3；A1 旧数据留在原浏览器，不自动迁移。

A2.1b提供**同源 A1 导入**：打开插件时若检测到旧 `peek-plugin-storage` 里该插件的
行，询问一次 `import/later`；导入把 key 按 `<pid>\0<store>\0<key>` 拆回，值里的 Blob
先走 blob 端点、再以引用入 `batch`；旧库默认保留，只在 `localStorage` 记“已处理”，
同一浏览器不再打扰。导入是通用迁移（不依赖 chat-demo 业务表）。旧 `:8081` origin 是
另一个源、服务已不在，**不能跨源读取**，仍不迁移。

### 5.7 失败与配额

- bridge 未握手/超时：app 显示“请从 PeekServer 打开”，不自动降级同源。
- IndexedDB 不可用/被禁用/超配额：明确报错；可降级内存但提示“不会保存”。
- Blob 过大/结构化克隆失败：拒绝并给上限；不要静默丢附件。
- 父页关闭/iframe 卸载：pending 请求失败；插件不应无限重试。
- 存储写入失败不阻塞聊天（chat-demo 目前也是 console 留痕）；UI 要能提示。

---

## 6. 安全模型

### 6.1 信任边界

- OS 代码：可信。
- 插件代码：管理员安装的代码，**默认受信来源但不是同源代码**；sandbox 限制其读 OS。
- 插件网络/数据：插件自己的责任；OS 只限制出口 origin 和存储命名空间。
- 允许根/主站 SQLite/配置/session：**永远不进入插件可达范围**。

### 6.2 威胁与缓解

| 威胁 | 缓解 |
|---|---|
| 插件读主站 localStorage/IndexedDB/DOM | iframe 无 `allow-same-origin`；HTML CSP `sandbox`；opaque origin |
| 插件带主站 cookie 调 OS API | `connect-src` 不含 `'self'`；`form-action 'none'`；OS API 仍 CSRF/Origin；不在 `/apps/` 暴露 API |
| 直接打开 app path 绕过 sandbox | HTML 响应 `CSP: sandbox ...`，top-level 也 opaque |
| 插件伪造 bridge 身份/读别的插件 | 父页按 `event.source` 映射 iframe；命名空间隔离；不接受自称 id |
| 插件路径穿越/软链读宿主 | `/apps/` 只读 assets；realpath + commonpath；拒绝 `..`/NUL/软链外逃 |
| 插件 HTML 注入/标题 XSS | `title` 纯文本转义；插件自己负责自身 XSS；CSP `script-src 'self'` |
| 插件外链泄漏 token/数据 | `connect-src` 白名单；`Referrer-Policy: no-referrer`；不注入 session |
| 插件弹窗/下载/表单滥用 | sandbox 仅给必要 flag；`allow-popups`/`allow-downloads` 按需；默认最小 |
| 服务插件命令执行 | `exec` 独立评估；local-only/step-up/审计；service 只绑 loopback |
| 供应链/恶意插件 | 管理员安装；无自动下载/市场；插件根 0700；审计/版本记录；sandbox 降低影响 |
| 存储配额/DoS | 父页 cap、单条/总量上限、超限拒绝；不因插件崩溃拖垮主站 |
| 点击劫持 | 主站登录/壳 `XFO DENY`；插件 HTML `frame-ancestors 'self'` |
| 跨站直接访问 app | session cookie + SameSite；未登录 401；插件 origin opaque |

### 6.3 CSP（目标）

插件 HTML 建议：

```text
default-src 'none';
script-src 'self';
style-src 'self' 'unsafe-inline';
img-src 'self' data: blob: <manifest network origins>;
font-src 'self' data:;
media-src 'self' blob:;
connect-src <manifest network origins>;
worker-src 'self' blob:;
frame-src 'none';
object-src 'none';
base-uri 'none';
form-action 'none';
sandbox allow-scripts allow-forms allow-downloads allow-popups;
frame-ancestors 'self';
```

注意：

- `frame-ancestors 'self'` 允许主壳同源 iframe，阻止外部站点嵌入；不要加
  `X-Frame-Options: DENY`（会挡主壳）。
- `sandbox` 令牌与 iframe 的 sandbox 属性是两道；不要给 `allow-same-origin`。
- `connect-src` 不要加 `'self'`；插件自己的静态资源用 script/img 加载，不需要 fetch
  同源；若 app 要 fetch 自己的 JSON，另做白名单/打包，不能放开 OS API。
- `img-src` 只额外放行 manifest 的 `network` origins，不要写裸 `https:`；否则
  `<img>`/CSS 背景可绕过 network 白名单向任意站点发请求。
- 主站 `script-src` 仍 nonce-only；不把插件脚本内联进主站。

### 6.4 网络

- `network` 只允许 http(s) origin；不写通配符/路径；CSP 精确匹配。
- 跨域请求仍受 CORS 限制；例如 `api.deepseek.com` 已验证允许 `Origin: null`
  （实测），所以 sandbox 下可直连；其他 API 要逐个验证。
- 允许的 origin 仍可能被用来外发数据；这是插件信任的一部分；OS 不做内容审查。
- `Referrer-Policy: no-referrer`；不把主站 URL/查询参数带给外部。

### 6.5 数据与文件

- 插件不能读允许根、主站 SQLite/配置、其他插件 data；bridge 只按 plugin id 分区。
- `data/` 不通过 `/apps/` 暴露；A2 的存储 API 已鉴权/CSRF/配额，插件不能直接调用。
- 卸载不删数据；purge 需确认；备份/恢复是插件/管理员责任。
- 日志不写插件敏感内容；审计记录插件 id、op、结果/条数，不记录 key/value/API key。

### 6.6 401 与登录

- 未登录：401 页面，复用 PeekServer 登录壳（当前 v1 文案「请登录后使用」；v2 同样）。
- 不把主站登录页嵌入插件 iframe（XFO/frame-ancestors）；需要登录时用户回主站。
- 不复制登录逻辑到插件 origin；不把 session 注入插件。
- 退出登录/会话过期：插件请求 401；app 显示可重试状态，不缓存敏感数据到磁盘。

---

## 7. 边缘情况

### 7.1 安装/清单

| 情况 | 行为 |
|---|---|
| 清单缺失/JSON 错/`api` 不支持 | 跳过该插件，打印原因；主站正常 |
| `id` 与目录不一致/非法字符 | 拒绝 |
| `assets`/`entry` 不存在 | 拒绝/启动后 404，侧栏标记不可用 |
| 重复 id/目录大小写近似 | 拒绝后一个；日志 |
| 软链插件根/资产逃逸 | 拒绝；不跟随 |
| 插件根不存在/不可读 | 启动时创建 0700；失败则无插件，不拖垮主站 |
| 清单更新/新增 | 重启/扫描后生效；无热插拔 |
| 卸载时仍有 iframe | 关闭/刷新后 404；不保留入口 |

### 7.2 运行/UI

| 情况 | 行为 |
|---|---|
| 未登录打开 `/apps/<id>/` | 401 终端壳；iframe 内同样 |
| 登录过期 | 插件请求 401；用户回主站登录后刷新 |
| 直接打开 app path | CSP sandbox → opaque；无 bridge；提示从 PeekServer 打开 |
| iframe 外打开/嵌套 iframe | 无 bridge；不访问 OS |
| 多个标签/多个 iframe 同时开 | 各自 bridge 会话；存储并发按 batch 顺序；后写覆盖/冲突需 UI 处理 |
| 插件崩溃/白屏 | OS 壳不受影响；重新打开/刷新 |
| bridge 不回/超时 | app 显示错误；不自动降级 localStorage |
| 浏览器不支持 IndexedDB/Blob/MessageChannel | 明确报错；不静默丢数据 |
| 移动端/窄屏 | iframe 全宽；侧栏可折叠；不横向溢出 |
| 弹窗/下载/外链 | sandbox flag 按需；下载走浏览器；不做 OS 文件写入 |
| 键盘焦点/ESC | 壳保持可用；插件自己处理 |

### 7.3 资产/网络/部署

| 情况 | 行为 |
|---|---|
| 只放行 80/443 | v2 可用；v1 8081 不可用（已知） |
| 主站 HTTPS | v2 同源无 mixed content；v1 port 会被拦截 |
| 反向代理子路径 `/peek/` | `/apps/` 需带 base path；绝对路径会坏；v2 需配置/测试 |
| 无域名/只有 IP | v2 path 可用；子域方案不可用 |
| LAN/WG/云 | 同一 path 模型；Host 变化不影响 |
| 插件网络失败/CORS/CSP | app 显示错误；不绕过 CSP；不把请求转给 OS 代理 |
| 服务插件崩溃 | 健康检查失败；插件不可用；主站正常 |
| 服务端口冲突（若未来） | 只 loopback/Unix socket；失败禁用该插件 |
| 代理缓存 | `/apps/` 默认 no-store；静态指纹缓存另定 |

### 7.4 存储/数据

| 情况 | 行为 |
|---|---|
| IndexedDB 被禁用/隐私模式 | 报错/内存模式并提示不保存 |
| 超配额 | 拒绝写入，提示清理；不阻塞聊天 UI |
| Blob 结构化克隆失败/过大 | 拒绝并给上限；不静默丢附件 |
| 导入中断/关闭页面 | 暂存清理；正式数据不变（chat-demo 现有事务语义） |
| 导出大文件 | 流式/分片；避免一次性内存 |
| v1→v2 数据迁移 | 旧 origin 数据不会自动出现；同源 A1 在打开插件时可一次性导入；`:8081` 旧 origin 仍不可读；API key 重填 |
| 插件升级数据格式 | 版本字段/迁移脚本；失败保留旧数据 |
| 卸载/重装 | data 默认保留；重装读旧 data；purge 清空 |
| 多个 PeekServer 实例 | 数据目录独立；插件根独立；不共享 |

### 7.5 安全边缘

| 情况 | 行为 |
|---|---|
| 插件尝试读 `document.cookie`/localStorage | opaque origin 抛错/不可用 |
| 插件 fetch OS API | `connect-src` 不含 self；CSP 拦截；OS API 仍 CSRF |
| 插件读别的插件数据 | bridge 命名空间隔离；不可达 |
| 插件直接开 `/apps/other/` | 需要登录；仍是 sandbox；无 bridge；不能读 OS |
| 恶意 `title`/HTML | 转义；纯文本 |
| 路径 `..`/NUL/软链 | 404/拒绝；不泄露真实路径 |
| 401 页面被外部 iframe | `frame-ancestors` 允许主站；外部站点因 cookie/Frame 限制不可用 |
| 插件用 `window.open` 钓鱼 | sandbox 最小 flag；用户自己判断；不做 OS 登录注入 |
| 服务 exec | 单独评估；不随 plugin 自动开启 |

---

## 8. UI/UX

- 侧栏：`plugins` 段；`group=system` 进 SYSTEM；图标/标题/版本可选。
- 打开：`.mn` 全屏插件视图；隐藏文件管理器的命令行/统计/列表/分页/操作条；
  保留顶栏和侧栏；行 active；再点/点文件退出。
- 加载：iframe 加载态；401/404/bridge 超时的明确文案；不要裸 `401`。
- 直接 path：显示“请从 PeekServer 打开”说明页（或 app 自己的错误页），不暴露 OS。
- 手机：同宽；侧栏可折叠；不依赖 hover。
- 主题：插件自己负责；主站 token 不注入插件；不要求插件使用主站 CSS。
- 可访问性：iframe `title`；键盘可进入/退出；焦点不困在隐藏 iframe。

---

## 9. 安装、分发与版本

- 安装：把 `<id>/` 放进 `plugins.dir`；重启/扫描；无安装 UI/市场/自动更新。
- 版本：清单 `version`；`min_peek` 预留；升级替换 assets/清单，数据保留。
- 卸载：移除目录；data 默认保留；purge 显式删除。
- 备份：`data/storage.sqlite3`（A2）或浏览器 IndexedDB（A1 旧数据）由插件/管理员
  负责；OS 不自动导出。升级/重装保留 data。
- 分发：管理员信任来源；不做签名（当前）；未来可加 manifest 签名/哈希。
- 文档：每个插件自带 README/许可；清单 `license`。

---

## 10. 实现状态

- v2 path 托管、sandbox、storage bridge 与每插件服务端存储已实现。
- service/subdomain、安装 UI/热插拔、大附件分片与静态加密尚未实现。

---

## 11. 开放问题

1. **A2.1**：A2.1a blob 与 A2.1b 分片/续传、同源 A1 导入已做；
   静态加密待定。
2. bridge API 的大文件：已由 8 MiB 分片覆盖；KV 单条 16 MiB、请求 24 MiB 上限不变。
3. 直接 token URL 的复制风险/TTL 调整；当前 1h。
4. `origin=port` 已移除；如未来要本地开发模式，另做设计。
5. 子域模式是否作为“未改 app”的后续支持；需要 DNS/TLS/SSO。
6. service 插件的运行模型/健康检查/日志/`exec` 安全；terminal 独立评估。
7. 插件更新/签名/市场是否做；当前不做。
8. 浏览器最低版本（CSP sandbox/MessageChannel/IndexedDB/Blob）。
9. v1 数据迁移体验：同源导入已做；跨 origin 仍靠插件自己的导出/导入与 API key 重填。
10. 插件安装 UI/热插拔。

---

## 12. 测试计划（v2/A2 已实施）

- 清单：合法/非法/重复/缺 assets/entry/软链/`plugins.dir`。
- path：登录/未登录 401、路径穿越、软链、MIME、SPA fallback、no-store、CSP、XFO。
- sandbox：iframe 无 `allow-same-origin`；`document.cookie`/localStorage 抛错；
  直开 path 仍 opaque；主站 DOM 不可读。
- bridge：握手/伪造 source/跨插件/超时/大 payload/Blob/batch 回滚/配额。
- chat-demo：会话列表/读取/保存/删除/重命名/附件/导入导出/刷新/多标签/设置持久化。
- 安全：fetch OS API 被 CSP 拦；外链 network 白名单；401 页面 iframe 可见；
  token 篡改/过期；CORS/ORB。

- 存储 API：鉴权/CSRF/Origin、配额/单条/批次、batch 回滚、Blob 往返、重启持久化、
  插件隔离、坏输入；bridge 浏览器冒烟。
- 分片/导入：会话续传、偏移 409、配额预留、取消/超龄清理；A1 同源导入
  （契约 + 真浏览器，Blob 往返与旧库保留）。
- 部署：Caddy 80/443、无 8081、HTTPS 无 mixed content、LAN/WG、子路径（若支持）。
- 迁移：v1 origin 数据导出→v2 导入；卸载/重装数据保留；purge。
- 浏览器：Chrome/Firefox/Safari（能力缺失给明确错误）。

---

## 13. 参考

- app 插件标准：本文件。
- 上游 chat-demo：https://github.com/deepseek-ai/chat-demo
- CSP/MDN：sandbox、iframe、IndexedDB、MessageChannel、Blob。
