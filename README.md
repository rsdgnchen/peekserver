# PeekServer

**自托管轻量文件服务**：一个或多个允许根目录 + 登录 + 上传/删除 + 浏览器预览/下载。
从 peek fork 而来，保留其终端风格与零第三方运行时依赖，把“临时只读预览”改成“常驻的可写文件服务”；
0.69.4 起界面改为方形平铺三栏（树 | 列表 | 预览）。

> 状态：内测期，版本 **0.84.0**；全量 **538 个用例**。
> 定位是单管理员私人文件服务：不做多用户/开放注册/WebDAV/PDF 内嵌预览，
> 也不扩成 Filebrowser/网盘替代品。

## 快速开始

**运行环境**：Python 3.8+。`run` 服务模式需要 Linux/POSIX（文件锁用 `fcntl`）；Windows
请用 WSL，或只用 `serve` 预览与 CLI 维护命令。

### 安装

**A. 单文件（推荐）**——交付物就是 `peekserver.py`：

```bash
git clone https://github.com/rsdgnchen/peekserver ~/peekserver && cd ~/peekserver
./build.sh
sudo cp peekserver.py /usr/local/bin/peekserver && sudo chmod +x /usr/local/bin/peekserver
```

也可直接取仓库里已提交的 `peekserver.py`，跳过 clone/build；或用
`PEEK_BIN=~/peekserver/peekserver.py` 指给 ds。

**B. 包安装**（需要 `pip`）：

```bash
cd ~/peekserver && pip install -e .    # 提供 peekserver 命令；python -m peekserver 等价
```

**C. pipx / uv（隔离安装，升级卸载更干净）**：

```bash
python3 tools/release.py --wheel          # 需要 pip + setuptools；生成 dist/*.whl
pipx install dist/peekserver-<版本>-py3-none-any.whl
# 或：uv tool install dist/peekserver-<版本>-py3-none-any.whl
```

每个版本用 `python3 tools/release.py` 生成 `dist/` 下的版本化单文件、`peekserver.py`
与 `SHA256SUMS`（`--wheel` 额外生成 wheel）；下载后先 `sha256sum -c SHA256SUMS`。
装了什么、怎么升级/卸载见 [安装布局与卸载](#安装布局与卸载)。

### 首次运行

首次设置管理员密码（交互输入，至少 12 位，不写进命令行历史）：

```bash
peekserver user set-password --data-dir ~/.local/share/peekserver
```

修改密码会注销该管理员的**全部已登录会话**；服务对每个连接有 60 秒读超时。

启动常驻服务；`--allow` 可重复，也可写在 `config.json` 的 `roots`：

```bash
peekserver run --allow /srv/files --allow /mnt/media --name home --port 8080
# 登录        http://127.0.0.1:8080/login
# 文件列表    http://127.0.0.1:8080/
# healthz     http://127.0.0.1:8080/healthz（回环带 version；公网/他机只回 ok）
```

局域网设备直连（HTTP 明文，仅限可信局域网/VPN）：

```bash
peekserver run --allow /srv/files --host 0.0.0.0 --port 8080
```

### 临时预览与收发箱

```bash
peekserver                 # 当前目录，上传 + 下载，默认 15 分钟（--ttl 60 改时长）
peekserver serve <目录或文件>          # 只读预览，不提供登录/写操作
peekserver serve ~/inbox --upload     # 指定目录的收发箱（默认同名 409，--overwrite 才覆盖）
```

## 能做什么

- **一个管理员、多个允许根**：登录后浏览/上传；浏览器不能传路径，所有操作限制在允许根内。
- **文件管理**：新建、重命名、复制/剪切/粘贴、删除；删除进每根 `.trash/`，可恢复/清空。
  点击预览头可改名的文件名即可重命名。即使新名不再匹配搜索词，预览仍保持打开，列表继续按原条件筛选。
  系统剪贴板里的文件/图片可用 `Ctrl+V` 或手机 `paste` 按钮粘贴上传；纯文本会自动存为
  `pasted-时间.md`。
  PC 侧栏 DIR 树显示父子引导线，右缘可拖宽并记忆；移动端保持原样。
- **预览与编辑**：列表/网格、图片、文本/Markdown、音视频；`.txt` reflow、全屏、行号、
  Markdown 任务勾选；文本预览底栏 `copy` 复制源文本（md 源码/txt 原文，不复制文件）。
  文本与 HTML/SVG 源码可编辑（2 MiB、UTF-8、原子替换、mtime 冲突）；HTML/SVG 在沙箱里渲染。
- **链接**：选文件生成 `send` 下载链接，选目录生成 `receive` 上传链接；**链接即凭据**
  （无提取码），TTL 1h/6h/24h/7d；接收方可结束，主人可 revoke/regenerate；
  **服务重启会释放全部链接**。
- **网络 USB**：`peekserver usb DIR` 把挂载点变成匿名 LAN 读写盘（独立 `:8090`，
  挂载点门控/缺盘 503，上传/粘贴/图片/硬删/容量；`--read-only` 只读）；列表 5s 自动刷新，
  预览打开时也刷新列表但不重置预览。
- **公开托管（hosting）**：登录后勾选文件/文件夹 → 发布为 `/h/<token>` 公开链接；
  **任何人拿到 URL 即可访问**，无 TTL。
- **app 插件**：static 插件由主站托管 `/apps/<id>/<launch-token>/`，不启动插件进程/端口；
  iframe sandbox + storage bridge，插件数据落自己的 `data/storage.sqlite3`；大附件自动
  分片续传，首次打开可一次性导入 v1 浏览器旧数据。
- **命令与主题**：顶栏命令行可执行 `/set`、`/unset`、`/accent`（提交时归一化为
  `peekserver ...`，原 `peekserver` 前缀继续兼容）；输入 `/` 前缀（如 `/ac`）时显示
  命令下拉（前缀匹配、Tab 补全、`set`/`unset` 填模板）；Paper（浅）/
  Tokyo Night（深）两套底色 + 五套强调色，登录/分享/hosting/插件一起跟随。

### 界面

- **满视口方形平铺**：顶栏品牌/作用域，左侧 **DIR** 树，中间文件列表，右侧预览；
  没有假窗口红黄绿点和窗口缩放。
- **预览宽度可调**：默认 `clamp(420px, 48vw, 920px)`，列表与预览之间可拖 360–960px，
  双击复位、方向键微调，宽度按浏览器记忆（`peek-pv-w2`）。
- **页头对齐**：列表、预览、工具 pane 统一 36px + 26px 两层；链接/托管/历史都在右侧
  工具 pane 内完成，不覆盖列表。`≤1000px` 自动单列全屏。
- **快速搜索**：在顶栏输入文件名或目录名后可以立即按 Enter。页面会按当前输入打开
  匹配项，没有匹配项时保持搜索框和空结果提示。输入有内容时输入框右端显示清除 ×，
  点击一键清空搜索词（保留类型/目录/勾选，焦点留在输入框）；空输入时恢复 `↵ filter`
  提示，命令/确认态不显示该按钮。
- **自动刷新**：其他设备/标签页写入后按索引修订号在 5 秒内同步；搜索框/命令输入有焦点
  不再暂停，手机切回前台立即补一次；编辑态与弹层中仍暂停。刷新期间打开或切换预览，
  页面会保留当前文件。进入编辑后，迟到的刷新结果不会覆盖草稿。手动刷新和写入后刷新
  都会补齐其他标签页已发现的变化。上传文件立即显示，后续轮询仍会检查其他文件的变化。
- **手机命令栏不缩放**：命令栏输入框在手机上固定 16px，点按不会触发 iOS 聚焦放大；
  桌面仍 13px，双指缩放保留。
- **确认在命令栏**：删除/清空/停用/重新生成/清理/托管下架/大目录打包不再弹窗；顶部命令栏
  显示 `$ trash: 移到回收站 3 项？`，按 `y` 或点 `confirm` 执行，`Esc`/`n` 取消；
  `←`/`→` 在 `cancel` 与 `confirm` 间移动焦点。同名冲突仍在弹层里四选一。
- **图标**：32 枚统一线性图标（24 viewBox / 1.7 stroke），含无盖废纸篓。
- **中文字体**：显式 CJK 系统栈（PingFang / 微软雅黑 / Noto / 思源 / 文泉驿）；项目
  不打包字体，各平台用各自的系统中文字体。
- **品牌标记**：顶栏/登录页是 16px 的叶片（TinyVectors.com，100% 强调色）；favicon
  用同一 path 放在无边框的主题 surface 圆角块上，叶片跟强调色、tile 跟深浅色，切主题或
  `peekserver accent` 后即时同步。来源/许可见[「品牌素材」](#品牌素材)。

左侧导航：**DIR** 是允许根的目录树（进入根/目录）；**SYSTEM** 下常驻
`trash`、`links`、`hosting`（有编辑归档时 `links` 下出现 `edited`）。已安装的 app 插件
按清单 `group` 出现在 `PLUGINS` 或 `SYSTEM`，点击在右侧 iframe 打开。

## 常用操作

### 上传与同名冲突

页面底部 dock 的 `upload` 上传到当前目录；默认上限 **10 GiB**（`upload.max_bytes` 可调），
多选按顺序逐个上传，任一失败即停。同名默认 **409**，可在弹层选 `rename`
（`名称 (1).ext`）/ `overwrite`（旧文件进该根回收站）/ `skip`，并可「应用到全部」；拖文件
到页面等效于选择文件。`run` 还支持拖入文件夹（保留多级结构与空目录）；多允许根时先在
DIR 根树进入具体根。

系统文件管理器里复制的文件/图片可直接在页面上 `Ctrl+V` 粘贴到当前目录；手机（无
`Ctrl+V`）或需要按钮入口时用底栏 `paste`（在 `new folder` 前）。浏览器读取剪贴板需要
**HTTPS** 且由用户点击触发（Safari 主要支持图片/PDF；普通文件仍建议 `upload`）。页面内
`copy`/`cut` 的内部剪贴板优先；需要强制粘贴系统剪贴板时用 `Ctrl+Shift+V`。

剪贴板里没有文件、只有文本时，PC `Ctrl+V` 或手机 `paste` 会直接保存为 UTF-8 的
`pasted-YYYYMMDD-HHMMSS.md`（2 MiB 上限，不自动打开预览）；同时有文件/图片与文本时
优先文件/图片。
读取失败会区分「非 HTTPS」「权限被拒」「剪贴板为空」；手机 `read()` 被拒时
会回退读取纯文本，仍按上面规则保存。

### 链接 send / receive

选文件 → 底部 `link` → `send`；选一个可写目录（或不选、停在可写目录）→ `receive`。
创建弹层里 `--ttl` 循环 1h/6h/24h/7d；send 可设 `--edit N`（0-9，仅 txt/md），receive
可设 `--size 8/16 G` 与 `--speed off/30/50/100`。**链接就是凭据**：`/s/<token>` 直接
打开，转发即授权，没有提取码/解锁页。

本机也可以直接建链接（读 `run` 的配置与数据目录，不需要登录 HTTP）：

```bash
peekserver link send --title "周末照片" --ttl 24h --edit 0 files/2026/a.zip
peekserver link receive --title "收件箱" --ttl 24h --size 8 --speed off files/inbox
```

路径写 `<根名>/<根内相对路径>`；根名是 `--allow` 的目录名或配置 `roots[].name`。
`--json` 给脚本；接收方可用 `peekserver link info <url>`、`link pull <url>`、
`link push <url> <file>`（`pull` 支持 `--resume`/`--zip`，`push` 只收文件）。

接收页红点=结束分享；主人可在 `system > links` 里 `copy`/`revoke`/`clean`，或对单条
`regenerate` 换 token（旧链接立即失效）。**服务重启会释放所有链接**，`edited` 归档保留。
receive 上传一律改名、不覆盖；累计容量 8/16 GiB、1000 文件硬顶；目标目录每次重新校验。

### 公开托管 hosting

在文件列表勾选文件/文件夹（或打开预览）→ `hosting` → 选 `--traffic off/8/16` 后
`publish`；发布为 `/h/<token>`，链接自动复制，同一路径重复发布复用同一 URL。文件按类型
内联（图片/音视频）或下载（HTML/SVG/PDF/Office/归档/ISO）；文件夹返回公开列表页。
**URL 即凭据，任何拿到链接的人都能访问**；源移动/删除后链接失效。

本机 CLI 与 Web 弹层是同一条命令（读 `run` 的配置/数据目录）：

```bash
peekserver link hosting --traffic 8 files/public/readme.pdf
peekserver link hosting files/public/notes      # 文件夹 → 公开列表页
```

公开访问：文件直接用 `/h/<token>`；文件夹列表页里的单文件是
`/h/<token>/f/<根内相对路径>`。拿到 URL 即可 `curl -fL -OJ "<url>"`，不需要登录/cookie。

管理在 `system > hosting`：traffic 可点切换；底栏 `cap off/8/16G`，dock `copy url`/
`rotate`/`reset`/`unpublish`。**总开关仍不做**。

### 网络 USB（usb）

`peekserver usb` 把一个挂载目录变成局域网可读写的匿名 USB 共享盘：挂载点出现才启用，
拔出后端口仍在但只回 503；无登录、无 token，**同网段任何人都能读写**。

```bash
# 物理盘：默认要求挂载点；显示名默认取卷标（如 Ventoy / USB）
peekserver usb /mnt/usb --size 32G --host 10.0.x.x --port 8090

# 桌面自动挂载（路径用 findmnt 确认）
peekserver usb /media/$USER/USB

# 按卷标自动找盘；或把空文件 .peekserver-usb 放到数据分区根，直接 peekserver usb
peekserver usb --label Ventoy

# 指定容量/普通目录（虚拟盘）：路径也用 ASCII，显示名默认取目录名
peekserver usb /srv/usb0 --allow-plain-dir --size 32G
```

- **命名**：命令是 `usb`；**路径/卷标用 ASCII**：`/mnt/usb`、`/media/$USER/USB`、
  `USB`/`Ventoy`、虚拟盘 `/srv/usb0`。不要把中文或空格写进 fstab/systemd/卷标；
  显示名默认取卷标，`--name "任意显示名"` 可覆盖（这里可以中文）。
- **Ventoy**：数据分区是 exFAT、label `Ventoy`；EFI 分区 label `VTOYEFI`。PeekServer
  **不 mount/format**，只服务一个已挂载点：`--label Ventoy` 或数据分区根的
  `.peekserver-usb` 会选中数据分区；EFI 分区不会在无参自动寻盘里被选中，除非显式
  `--label VTOYEFI`（不建议，32MB 且是启动数据）。
- **依赖**：真实盘挂载/格式化由系统完成（`mkfs.exfat`/`mount`/`losetup` 在
  `/sbin`/`/usr/sbin`，用户 PATH 常不含 sbin）；无头 Linux 需 automount。16G loop 测试由系统工具完成。
- **访问入口**：裸 IP（443）仍是登录页；USB 是独立 origin `http://<host>:8090/`。
  `--admin-url https://<host>/` 会在 USB 页左上角品牌菜单加一个 `login` 入口。
  手机 `paste` 按钮读取剪贴板需要安全上下文：`:8090` 明文直连时浏览器不提供
  `navigator.clipboard.read()`，请用 `upload`，或经 HTTPS 反代访问。
- **安全弹出**（默认关闭）。例如 `peekserver usb --label Ventoy --allow-eject`。
  **所有能访问本服务的人都能弹出整盘**，仅在可信局域网启用。左上角品牌菜单点击
  `eject` → `confirm eject`，看到 **safe to remove** 再拔盘。设备忙时先结束传输、
  关闭占用文件的程序，并检查其他分区（包括 EFI）。断电未确认时请在主机检查，勿直接拔盘。
  - 仅支持 Linux 直接挂载、内核标为可移除且提供 `diskseq` 的 USB 块设备。
    普通目录模式、loop 和固定磁盘不显示。缺 `udisksctl` 时按钮禁用。
  - 需要 UDisks2 和服务账户对目标盘的非交互卸载、断电权限。不要用 root 运行服务。
    授权由系统在操作时检查，拒绝卸载后本次连接禁用弹出。若已卸载但未断电，先由主机安全移除。
    服务保留监听，重新插入并由系统挂载后自动恢复。
- **存在判据**：目录存在 + 是挂载点（排除 autofs 占位）+ 磁盘可读；默认必须
  挂载点，`--allow-plain-dir` 才接受普通目录。无头 Linux 默认不自动挂载，需要先配
  udisks2+udiskie、udev 或 systemd automount。
- **能力**：上传（文件/文件夹/粘贴）、下载、预览/图片、新建、重命名、复制/剪切/粘贴、
  硬删除（无回收站）、zip；子目录可进入并上传。命令栏只保留 `rename`/`new`/`page`，
  `peekserver accent/set/unset` 与 SYSTEM（trash/links/hosting）不开放。
- **容量**：`--size 32G` 逻辑上限；缺省按设备总量（挂载点）或剩余空间（普通目录）
  减约 512 MiB/5% 推算；超限 413。只读用 `--read-only`。
- **安全**：绑定公网地址默认拒绝（`--allow-public` 才放行）；**通配地址 `0.0.0.0`/`::`
  按潜在公网处理**，同样需要 `--allow-public`（它监听所有接口，含公网网卡）。写请求
  保留 Origin/Host 校验；HTML/SVG 仍走 `/pv` sandbox；路径/软链/.peek 边界不变；
  **不要把端口转发到公网**。

systemd（USB 与登录服务分开）：

```ini
[Service]
User=pi
ExecStart=/usr/local/bin/peekserver usb /mnt/usb --size 32G --host 10.0.x.x \
  --port 8090 --admin-url https://203.0.113.10/
Restart=always
RestartSec=5
```

#### WSL2 访问（Windows 主机内网地址）

WSL2 默认 NAT：`peekserver usb` 看到的是 WSL 虚拟网卡（常见 `172.x`），不是 Windows 的
LAN IP。按需要选一种：

- **只从 Windows 主机浏览器访问**：启动时加 `--host 0.0.0.0 --allow-public`
  （通配绑定按潜在公网处理，需显式放行；仅限 WSL/容器内使用），Windows 打开
  `http://localhost:8090/`（WSL2 默认 localhost 转发；公司策略可能关闭）。
- **让同 LAN 设备用 Windows 内网 IP 访问**：
  - Windows 11 22H2+ / WSL 2.0+：`%UserProfile%\.wslconfig` 加
    `[wsl2]` + `networkingMode=mirrored`，`wsl --shutdown` 后重开；服务仍加
    `--host 0.0.0.0 --allow-public`，Windows 防火墙放行 Private。WSL 会共享主机
    网络接口（此模式下 0.0.0.0 会跟随主机接口，务必确认防火墙只放行可信网段）。
  - 其他版本：管理员 PowerShell 做端口转发（WSL IP 重启会变，需重跑）：

    ```powershell
    $wslIp = (wsl hostname -I).Trim().Split()[0]
    netsh interface portproxy add v4tov4 listenaddress=0.0.0.0 listenport=8090 `
      connectaddress=$wslIp connectport=8090
    New-NetFirewallRule -DisplayName "PeekServer USB 8090" -Direction Inbound `
      -Protocol TCP -LocalPort 8090 -Action Allow -Profile Private
    ```

    之后用 `http://<Windows LAN IP>:8090/`；`listenaddress` 可改成具体 Windows IP，
    防火墙用 `-RemoteAddress LocalSubnet` 收窄。删除：
    `netsh interface portproxy delete v4tov4 listenaddress=0.0.0.0 listenport=8090`。
- 公司电脑通常没有管理员/有终端安全策略；优先用 VPN/Tailscale 或家里已运行的
  PeekServer，不要把无鉴权服务暴露在公司 LAN。WSL 里对 `/mnt/d/图片` 开
  `--allow-plain-dir` 等于让同网段任何人可读/写/硬删该目录；测试请用专用目录并加
  `--read-only`，用完停掉。

### app 插件

插件是安装进 PeekServer 的静态 app：**没有插件进程、没有额外端口**，由主站在
`/apps/<id>/<launch-token>/` 托管，在 sandbox iframe 里运行。安装：

```text
<plugins.dir>/<id>/
  plugin.json          # 至少 api=1、id（=目录名）、title
  assets/index.html    # 入口；路径可用清单 entry/assets 覆盖
```

`plugins.dir` 默认 `<数据目录>/plugins`，可用配置或 `PEEKSERVER_PLUGINS_DIR` 覆盖。
放入后**重启服务**（没有热插拔），侧栏出现插件入口，点击在右侧打开。插件通过宿主
登录态读写自己的服务端存储 `data/storage.sqlite3`（默认 1 GiB/插件、单条 16 MiB），
拿不到允许根、主站 cookie 或其它插件的数据。大附件由 bridge 自动分片/续传（8 MiB/块）；
首次打开插件时若检测到 v1 浏览器旧数据，会询问一次是否导入服务端存储（旧库保留）。
清单字段、CSP、存储 API 与边缘情况见 [`docs/plugins.md`](docs/plugins.md)。

### 回收站

左侧 `system > trash`；勾选后 `restore` 批量恢复，`empty` 永久清空（确认层）。页脚点击
循环保留期 `off / 30 / 180 / 365 days`，点挡位立即生效；页脚标出来源
（`ui`/`config`/`default`），来自 UI 时可用 `reset` 回落到配置值。脚本用
`peekserver trash list|restore|empty`；根已移除时用 `--root-path DIR`。

### 筛选集与强调色

```bash
peekserver set gameboy = .gba .gbc .nes    # 同名覆盖即编辑
peekserver unset gameboy
peekserver sets                            # --json 给脚本
peekserver accent                          # 当前颜色 + 可选值
peekserver accent green                    # green/blue/violet/teal/rose
```

登录后也可在顶部命令行输入同样的 `peekserver set/unset/accent`：以 `peekserver ` 开头
即切命令态，`↵` 执行、Esc 恢复搜索。名称含空格时 CLI 用引号。自定义筛选集全部可删，
内置 TYPE 不可删；上限 8 组 / 每组 30 后缀 / 全库 120。强调色写入 `settings.json`，Web 命令即时生效、CLI 改完
下次刷新生效；底色按当前 accent 低彩度混色（Haze）。

### CLI 速查

| 命令 | 用途 |
|---|---|
| `peekserver` | 当前目录临时收发箱（15 分钟，可上传） |
| `peekserver serve [路径...]` | 只读预览；`--upload` 开上传、`--overwrite` 允许覆盖 |
| `peekserver run --allow DIR ...` | 常驻服务（登录/上传/文件管理） |
| `peekserver usb [DIR]` | 网络 USB：匿名 LAN 读写；挂载点门控，默认 8090 |
| `peekserver user set-password` / `user unlock` | 设置管理员密码 / 解除登录锁定 |
| `peekserver config path/init/show/validate` | 配置定位/生成/查看/校验 |
| `peekserver trash list/restore/empty` | 回收站维护（`--root`/`--root-path`/`--yes`/`--json`） |
| `peekserver set/unset/sets` | 自定义筛选集 |
| `peekserver accent [name]` | 强调色：green/blue/violet/teal/rose |
| `peekserver link send/receive/hosting` | 本机创建链接 / 发布公开托管 |
| `peekserver link info/pull/push <url>` | 接收方查看 / 下载 / 上传 |
| `peekserver status` / `close` / `sweep` | 预览状态 / 关闭 / 清扫残留 |

`--json` 在支持的子命令上给脚本输出；`--config`/`--data-dir` 可覆盖配置文件与数据目录。

### curl 与 CLI

创建结果态的 `copy curl` 复制**给对方执行**的命令；接收方分享页的 `curl` 复制给自己的
命令。地址是 `127.0.0.1` 时提示「仅本机可用」；Windows PowerShell 若 `curl` 被别名接管，
用 `curl.exe`。

- send 整包：`curl -fL -o share.zip "<url>/zip"`
- receive 上传：`curl -fL -F "file=@x.bin" "<url>/u"`
- 单文件：`curl -OJ "<url>/f/0"`（中文名回退 `download.<ext>`，要原名用 `-o "名字"`）
- hosting 文件：`curl -fL -OJ "<url>"`
- hosting 文件夹单文件：`curl -fL -OJ "<url>/f/<rel>"`
- 清单：`curl -s "<url>?format=json"`

已装 `peekserver` 时，`link info/pull/push` 支持 `--resume`、`--zip` 与 `--json`。

## 配置

配置：`~/.config/peekserver/config.json`（尊重 `XDG_CONFIG_HOME`；`--config`/
`PEEKSERVER_CONFIG` 可覆盖）；数据：`~/.local/share/peekserver/`
（`peekserver.sqlite3` / `service.lock` / `audit.log`，`PEEKSERVER_DATA_DIR` 可覆盖）。

```json
{
  "server": {"name": "", "host": "127.0.0.1", "port": 8080,
             "trusted_proxies": []},
  "roots": [{"path": "/srv/files", "name": "files", "read_only": false}],
  "auth": {"username": "admin", "session_hours": 12,
           "max_failures": 5, "lockout_steps": [900, 3600, 86400],
           "cookie_secure": "auto"},
  "upload": {"max_bytes": 10737418240},
  "trash": {"retention_days": 0},
  "hosting": {"public_base": ""},
  "plugins": {"dir": "", "quota_bytes": 1073741824}
}
```

- 优先级：命令行 > 环境变量 > 配置文件 > 默认值；`--allow` 非空时**整体替换**配置
  `roots`。配置只在启动时读取，改完需重启。
- `server.name`（或 `run --name`）是顶栏实例名；`hosting.public_base` 是复制公开链接时
  使用的绝对 origin（留空回退请求 Host，只支持 origin，不支持子路径）。
- `plugins.dir` 是 app 插件根目录（默认数据目录下的 `plugins/`；
  `PEEKSERVER_PLUGINS_DIR` 优先）。`plugins.quota_bytes` 是每插件服务端存储配额
  （默认 1 GiB、单条 16 MiB）。插件数据 `data/storage.sqlite3` 为明文 0700/0600；
  A1 的浏览器 IndexedDB 数据不自动迁移。
- Web UI 的回收站保留期、筛选集、强调色写数据目录 `settings.json`（UI > config），
  `config show` 会标出来源。

```bash
peekserver config init --allow /srv/files   # 生成模板；默认不覆盖（--force）
peekserver config path                      # 实际路径
peekserver config show                      # 生效值 + 来源（config/env/default/ui）
peekserver config validate                  # 校验类型/范围/roots；未知键只警告
```

## 部署

默认只监听 `127.0.0.1`；公网必须由反代终止 TLS。`--host 0.0.0.0` 是明文 HTTP，仅限
可信局域网/VPN，不要把登录页直接暴露到公网。

### 反代拓扑（Caddy）

PeekServer 不管理也不调用 Caddy；先按 Caddy 的位置选一种拓扑：

| 拓扑 | 应用绑定 | `server.trusted_proxies` | 适用 |
|---|---|---|---|
| A 同机 | `127.0.0.1:8080` | `["127.0.0.1/32", "::1/128"]` | Caddy 与 PeekServer 同一台机器/同一网络命名空间 |
| B 跨机/容器 | 专用私网 IP 或容器地址 | Caddy 在应用侧看到的源地址（CIDR） | Caddy 在第二台机器、宿主机或 nspawn/docker 容器 |
| C 内网 CA | 同 A 或 B | 同 A 或 B | 没有公网域名，用 Caddy `tls internal` |

#### A. Caddy 与应用同机（默认）

应用只绑 `127.0.0.1:8080`，Caddy 负责 TLS 与反代：

```caddyfile
peek.example.com {
    encode zstd gzip
    header Strict-Transport-Security "max-age=31536000; includeSubDomains"
    header -Server
    reverse_proxy 127.0.0.1:8080 {
        header_up Host {host}
    }
}
```

`server.trusted_proxies` 写 Caddy 的源地址（同机通常是 `["127.0.0.1/32", "::1/128"]`），
公网可设 `"cookie_secure": "always"`。HSTS 只在反代层配置；子路径部署暂不支持。Caddy 的
`log` 会记录完整 URI，而 `/s/`、`/h/`、`/pv/`、`/apps/` 里是 bearer token；默认不要开启
访问日志，或在日志层对 token 脱敏。应用自己的 `[http]` 日志已脱敏。

#### B. Caddy 在另一台机器或容器（跨机反代）

Caddy 连不到应用的 `127.0.0.1`。把应用绑到 Caddy 可达的**专用私网地址**，并只放行
Caddy 的源地址：

1. 应用绑定私网地址（不要用 `0.0.0.0` 裸奔）：
   `peekserver run --allow /srv/files --host 203.0.113.5 --port 8080`。
   容器里可绑容器 IP；必须绑 `0.0.0.0` 时，在宿主/防火墙只放行 Caddy。
2. 防火墙只允许 Caddy 源地址访问 8080；应用仍是明文 HTTP，公网入口只能是 Caddy 的 TLS。
3. `trusted_proxies` 写 **Caddy 在应用侧的真实源地址**，并建议显式
   `cookie_secure=always`：

```json
{
  "server": {"host": "203.0.113.5", "port": 8080,
             "trusted_proxies": ["203.0.113.12/32"]},
  "auth": {"cookie_secure": "always"},
  "hosting": {"public_base": "https://peek.example.com"}
}
```

`trusted_proxies` 不是客户端网段，也不是 Caddy 的监听地址；是应用看到的 TCP 对端。
nspawn/docker 里通常是宿主机 bridge 地址（如 `203.0.113.1/32`），不是 `127.0.0.1`。
不确定时在应用侧跑 `ss -tnp | grep :8080`，看 Caddy 连接的源地址。

4. Caddy 反代到该私网地址，并保留 Host（Origin/CSRF 与分享链接依赖它）：

```caddyfile
peek.example.com {
    encode zstd gzip
    header -Server
    reverse_proxy 203.0.113.5:8080 {
        header_up Host {host}
    }
}
```

Caddy 自动带 `X-Forwarded-For`/`X-Forwarded-Proto`；应用只采信 `trusted_proxies` 内
peer 的转发头。漏配不会报错，但会把所有客户端当成 Caddy 一个 IP（登录失败计数共享、
`cookie_secure=auto` 失效、分享/托管/二维码链接回退 `http://`）。显式
`cookie_secure=always` 与 `hosting.public_base` 可兜底；应用第一次收到不可信转发头会
打印一条 `[WARN]`，按提示把源地址加入即可。

#### C. 内网 HTTPS（Caddy 内部 CA）

没有公网域名时，让 Caddy 用本地 CA 终止 TLS（应用仍按 A/B 走 HTTP）：

```caddyfile
{
    skip_install_trust   # 根证书已装进系统信任库时加这一行
}
peek.local, localhost {
    tls internal
    encode gzip
    reverse_proxy 127.0.0.1:8080
}
```

跨机/容器时把 `reverse_proxy` 换成 B 里的私网地址。Caddy 按名字签发短期证书（默认
12 小时）并自动续签；根 CA 在 **Caddy 所在环境**的数据目录
`<XDG_DATA_HOME>/caddy/pki/authorities/local/root.crt`（发行版 systemd 常见
`/var/lib/caddy/.local/share/caddy/...`；容器里是容器内路径）。

**需要信任它的是访问本站的客户端**（手机/笔记本），不是 PeekServer 进程——应用只接收
反代转来的 HTTP，不校验 Caddy 证书，也不读取 Caddy 的 CA 文件。若要在 Caddy 主机上用
`curl` 访问 `https://peek.local`，可在那台机器执行 `caddy trust` 或把 `root.crt` 装进
系统信任库；这一步与 PeekServer 无关。

客户端安装：Linux `update-ca-certificates`、macOS `security add-trusted-cert`、
Windows `certutil`、iOS/Android 设置里安装并信任。`tls internal` 只有装过根证书的设备
才不警告；要让所有设备零警告，必须用公网域名 + 公共 CA。

### systemd

```bash
sudo useradd --system --home /var/lib/peekserver --shell /usr/sbin/nologin peekserver
```

创建配置目录与文件（应用只读；root 拥有，`peekserver` 组可读）：

```bash
sudo install -d -o root -g peekserver -m 0750 /etc/peekserver
sudoedit /etc/peekserver/config.json
sudo chown root:peekserver /etc/peekserver/config.json
sudo chmod 0640 /etc/peekserver/config.json
```

`/etc/systemd/system/peekserver.service`：

```ini
[Unit]
Description=PeekServer file service
After=network-online.target

[Service]
Type=simple
User=peekserver
WorkingDirectory=/var/lib/peekserver
Environment=PEEKSERVER_CONFIG=/etc/peekserver/config.json
Environment=PEEKSERVER_DATA_DIR=/var/lib/peekserver
ExecStart=/usr/local/bin/peekserver run --host 127.0.0.1 --port 8080
Restart=on-failure
NoNewPrivileges=true
LimitNOFILE=65536
StateDirectory=peekserver

[Install]
WantedBy=multi-user.target
```

- 允许根写在 `config.json` 的 `roots`，或在 `ExecStart` 重复 `--allow DIR`；没有配置时
  至少要有 `--allow`。`PEEKSERVER_CONFIG` 指向的文件必须存在；根必须对 `peekserver`
  用户可读写，只读根用 `read_only`。
- 不要把服务自身的数据目录/配置目录放进允许根；若确实重叠，服务会把它们隐藏并只读，
  但开启 `show_hidden` 仍会列出根内其它隐藏目录（如 `~/.ssh`）。要隔离就使用专用根。
- 首次初始化密码与启用：

  ```bash
  sudo -u peekserver /usr/local/bin/peekserver user set-password --data-dir /var/lib/peekserver
  sudo systemctl daemon-reload && sudo systemctl enable --now peekserver
  sudo journalctl -u peekserver -f
  ```

- 8080 由 systemd 托管后，`python3 tools/restart_service.py --port 8080` 会委托
  `systemctl restart`；不要再杀进程后手动另起，否则可能双实例。

### systemd（用户级）

不想建系统用户时，可以把服务跑在自己的 `systemd --user` 下；配置/数据留在 XDG 路径。

`~/.config/systemd/user/peekserver.service`：

```ini
[Unit]
Description=PeekServer (user)
After=network.target

[Service]
Type=simple
WorkingDirectory=%h
ExecStart=%h/.local/bin/peekserver run --allow %h/files --host 127.0.0.1 --port 8080
Restart=on-failure

[Install]
WantedBy=default.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now peekserver
loginctl enable-linger "$USER"   # 允许未登录时也保持运行（可选）
```

把 `%h/.local/bin/peekserver` 与 `%h/files` 换成实际路径即可；单元不设
`PEEKSERVER_*`，因此使用默认的 XDG 配置/数据目录。

**安全提示**：链接是 bearer 凭据，转发即授权；不要发到不可信渠道，用完 `revoke`。
## 安装布局与卸载

### 会写哪些路径

| 路径 | 内容 |
|---|---|
| `/usr/local/bin/peekserver`（或 pipx/uv 的隔离环境） | 程序本体 |
| `~/.config/peekserver/config.json` | 用户态配置；系统级部署在 `/etc/peekserver/config.json` |
| `~/.local/share/peekserver/` | 用户态数据目录；系统级在 `/var/lib/peekserver/`：`peekserver.sqlite3`（用户/会话/分享/托管）、`audit.log`、`roots.json`、`settings.json`、`service.lock`、`settings.lock`、`share_revisions/` |
| `<允许根>/.trash/` | 每个根自己的回收站（批次目录 + `.manifest.json`） |
| `<数据目录>/plugins/<id>/` | app 插件代码与 `data/`；`plugins.dir` 可改到别处 |
| `~/.ds/.preview.json` | `serve` 预览会话状态（600） |
| `/etc/systemd/system/peekserver.service` | 系统级 unit；用户级在 `~/.config/systemd/user/` |

用 `--config`/`--data-dir`/`PEEKSERVER_CONFIG`/`PEEKSERVER_DATA_DIR` 改过路径时，按实际
路径替换。数据目录含登录会话、分享 token、托管记录与插件数据；换机或重装前先备份。

### 升级

1. 备份数据目录（至少 `peekserver.sqlite3` 与插件的 `data/`）和 `config.json`。
2. 取新版本：仓库内 `git pull && ./build.sh`；或从 Release 下载单文件/wheel 并
   `sha256sum -c SHA256SUMS`。
3. 替换程序：单文件直接覆盖；pipx/uv 用 `pipx install --force <wheel>` 或
   `uv tool install --force <wheel>`。
4. 重启：系统级 `sudo systemctl restart peekserver`；用户级
   `systemctl --user restart peekserver`；本机验收实例用
   `python3 tools/restart_service.py --port 8080`。
5. 校验：`curl -s http://127.0.0.1:8080/healthz` 的 `version` 应为新版本。

SQLite 新增列按需增量补齐（`ALTER TABLE`），不需要手工迁移；跨大版本降级仍应先备份。

### 彻底卸载

1. 停服务并禁用自启：系统级 `sudo systemctl disable --now peekserver`；用户级
   `systemctl --user disable --now peekserver`（不加 sudo）。
2. 删除 unit 并重载：系统级删 `/etc/systemd/system/peekserver.service` 后
   `sudo systemctl daemon-reload`；用户级删
   `~/.config/systemd/user/peekserver.service` 后 `systemctl --user daemon-reload`。
3. 删除程序：`sudo rm /usr/local/bin/peekserver`；pipx/uv 用
   `pipx uninstall peekserver` / `uv tool uninstall peekserver`。
4. 删除配置与数据（**不可恢复，先备份**）：
   `rm -rf ~/.config/peekserver ~/.local/share/peekserver`；系统级
   `sudo rm -rf /etc/peekserver /var/lib/peekserver`。
5. 插件目录若由 `plugins.dir` 指到别处，单独删除；各允许根的 `.trash/` 属于用户数据，
   程序不会自动删。
6. 反代配置与证书按部署方式移除（本程序不管理 Caddy）。

## 品牌素材

顶栏/登录页/favicon 的叶片来自 [TinyVectors.com](https://www.tinyvectors.com/license/)
（用户 2026-12-14 选用，非本项目原创）。该站点许可允许个人/商用、修改与客户项目，
但**禁止未经显著修改把素材用于 logo/商标、禁止作为独立文件转售/再上传、禁止声称原创**。
本项目按用户知情决定用作品牌标识，来源与限制同时记录在模板注释中；
若项目进入商业售卖、正式商标或收费分发，需重新评估许可。

## 文档

- [`docs/plugins.md`](docs/plugins.md)：app 插件的清单、托管、存储桥与安全边界。
- [`LICENSE`](LICENSE)：MIT。

## 状态

内测期 **0.84.0**；全量 **538 个用例**。
API/CLI 与安全模型仍可能调整，尚未承诺稳定。
