# 更新记录

## 1.2.11

- 修复自动更新后从系统托盘重新打开主面板时，窗口已正常显示却弹出“主面板加载失败”的问题。

## 1.2.10

- 修复 Windows 8.3 短路径（如带 ~1 的用户名目录）或非规范 APPDATA 路径下无法检测到 OpenBot 管理的 Antigravity CLI 的问题。
- 保留托管运行时目录内的符号链接边界校验，仅放行 APPDATA 上级路径规范化差异，同时拒绝指向外部目录的可执行文件。
- 补充短路径与越界可执行文件的单元测试，修复 GitHub Actions Windows 自动构建失败。

## 1.2.9

- 补齐英文界面的阿里百炼登录指引、套餐周期、免费额度及部分查询失败提示。
- 主面板和轮盘共用提示词典，修正桌面额度通知、趋势标签、登录续期及更新错误中的中文残留。
- 修正检查更新、刷新间隔等控件的英文无障碍标签。自定义账号名和外部服务返回的原始内容保持不变。

## 1.2.8

- 修复升级后找不到 OpenBot 管理的 Antigravity CLI 的问题。优先使用独立安装的 CLI，本机卡片和独立登录的 Gemini 卡片分别读取各自的额度。
- 更新检查改用 GitHub Releases 的版本跳转和签名清单，不再调用 GitHub REST API。下载和安装前校验版本、来源、大小、SHA-256 和 Ed25519 签名。
- 旧版若已被限流，可退出托盘后手动替换一次 QuotaBoard.exe，保留 data 文件夹。

## 1.2.7

- 修复 Windows 更新助手提前退出、下载完成后无法安装的问题。
- 下载、验证、安装时持续显示同一个等待圆环，平滑更新进度。
- 合并短时间内的重复检查，复用同一版本的安装包信息，被限流后按服务端提示等待。
- 旧版若提示更新助手未就绪，请从托盘退出并手动替换一次 EXE，保留 data 文件夹。

## 1.2.6

- 修复 Windows 开机静默启动时任务栏残留无响应图标的问题。后台启动仅运行托盘、额度刷新和已启用的桌面轮盘，首次从托盘打开看板时才创建主窗口。
- 正常双击启动、最小化和关闭到托盘的操作保持不变。

## 1.2.5

- Windows x64 用户可直接下载并运行 [QuotaBoard.exe](https://github.com/Panbot0/QuotaBoard/releases/download/v1.2.5/QuotaBoard.exe)，无需解压或安装 Python。
- 内置更新优先识别 QuotaBoard.exe，兼容带版本号的 EXE 和旧格式 ZIP。安装前校验文件大小、SHA-256 和 Ed25519 签名，EXE 签名同时绑定版本号。
- 此次保留 ZIP 供 v1.2.4 等旧客户端自动升级。手动安装只需 EXE，无需下载 .sig 文件。

## 1.2.4

- 收紧 Windows 程序文件、数据目录、账号目录和更新临时目录的访问权限，减少传给外部 CLI 的环境变量。
- 用 Windows DPAPI 保护账号显示名称、额度和余额历史内容，以及看板管理的 Codex、Grok 登录会话。Gemini、百炼仍由官方 CLI 管理，使用受限账号目录。
- 密钥库无法解密时停止写入，保存时保留加密备份。旧版 Gemini 令牌文件和非空旧日志会在本地加密归档。通知不再显示账号名。
- Grok 登录与续期限制为受信任的 HTTPS 地址。自本版起，后续自动更新除大小和 SHA-256 外，还必须通过 Ed25519 签名校验。

请使用同一 Windows 用户升级，先退出旧版并妥善备份 data 文件夹，再解压新版。首次运行会迁移本地数据，旧版无法直接读取加密后的内容。请勿让新旧版共用同一份数据。DPAPI 无法防止以当前用户权限运行的恶意软件。

## 1.2.3

- 在「设置 → 启动与桌面 → 轮盘与浮窗」中切换经典、云瓷和夜航仪表。悬停时图标放大，相邻图标让位，浮窗随光标切换。DeepSeek 按量付费直接显示余额。
- 同一提供商可添加多个账号。在卡片中编辑用户名、重新登录或更换账号，拖动卡片即可同步调整轮盘顺序。
- 火山方舟的 Agent Plan 和 Coding Plan 分卡显示。百炼支持控制台登录和套餐额度查询，改进 Grok 登录取消后的重试流程。
- 优化主面板启动和首次淡入，改进任务栏最小化与恢复，以及不同缩放和刷新率下的动画。
- 本机 API 增加会话校验，自动更新会验证下载包的 SHA-256，启动失败时可回退。

## 1.1.3

- 火山方舟分别查询个人版 Agent Plan 和 Coding Plan。两者同时存在时分别显示卡片，套餐标签保持单行。
- Agent Plan 仅显示 5 小时、周和月额度，不显示消费情况。
- Codex 卡片和挂件使用 ChatGPT 官方图标。

## 1.1.2

- 网页授权统一为「重新登录 / 更换账号」。
- 百炼显示官方 CLI 返回的 Token Plan、Coding Plan 和免费额度。火山引擎 IAM 子用户优先显示可读取的邮箱。
- 火山引擎、DeepSeek 和百炼的账号配置增加官方查找入口。

## 1.1.1

- 卡片优先显示邮箱或可用用户名，支持在「编辑配置」中自定义名称、重新登录或更换账号。
- 卡片增加六家提供商图标，支持拖动整张卡片。窗口宽度变化时按可用空间切换列数，长文本完整换行显示。

## 1.1.0

- 六家提供商支持多个独立账号，点击右下角加号添加，旧版卡片和顺序自动迁移。
- 系统设置包含开机自启、挂件和刷新间隔。卡片支持拖动预览、落位动画和方向键排序。

## 1.0.3

- Gemini 改用官方 Antigravity CLI 的 `agy usage --json` 查询 5 小时和周额度以及重置时间。查询完成即退出，60 秒内复用成功结果。
- 安装 Antigravity CLI 1.5.22 或更新版本，使用自己的 Google 账号登录。README 增补各来源的安装与登录方式。
- Windows x64 便携包只包含程序和文档，保留 1.0.2 的 Grok 登录续期和开机自启修复。

## 1.0.2

- Grok 登录过期时自动续期。访问令牌过期，或计费接口返回 401/403 时，按官方 Grok CLI 的方式向签发方续期，把轮换后的会话写回本机登录文件，然后重试。同一时刻只有一个进程能续期（`auth.json.lock`），避免把一次性的刷新凭据用掉两次、把 CLI 登录一起废掉。通常不用再登录。
- 续期失败时，卡片和设置里有「重新登录」。它会打开可见的终端并运行 `grok login`（浏览器授权），成功后自动再取额度。「刷新」只重复刚才的请求，救不了已经失效的登录。
- 找不到 `grok` 命令时会说明原因，而不是悄悄失败。除了 PATH，还会查找用户目录下的 `.grok\bin`（官方安装位置；桌面程序有时继承不到安装后才加上的 PATH）。
- 包含 1.0.1 的开机自启修复。便携 zip 仍然只有 `QuotaBoard.exe`、`README.md`、`CHANGELOG.md`、`LICENSE`。

## 1.0.1

- 修复开机自启。托盘打开「开机自启」后，程序会在「启动」文件夹写入 `QuotaBoard.vbs`。1.0.0 生成的脚本少了字符串结束引号，Windows Script Host 无法运行，登录时不会启动。1.0.1 写成合法脚本，隐藏窗口执行 `QuotaBoard.exe --background`（只驻托盘，不弹出看板）。已经开着自启时，第一次运行 1.0.1 会把启动脚本重写成当前 exe。
- 便携 zip 只含 `QuotaBoard.exe`、`README.md`、`CHANGELOG.md`、`LICENSE`。源码不放进发行包。

## 1.0.0

- 首次发布。Windows x64 便携包，解压后运行 `QuotaBoard.exe`。

# Changelog

## 1.0.3

- Query Gemini 5-hour and weekly quotas and reset times through the official `agy usage --json` command. The CLI exits after fetch, and results are reused for 60 seconds.
- Install Antigravity CLI 1.5.22 or newer and sign in with your own Google account. The README now explains setup for each provider.
- The Windows x64 portable package contains the app and documentation. Grok session renewal and the Windows startup fix remain available.

## 1.0.2

- Renew an expired Grok sign-in automatically. When the access token is expired, or the billing call returns 401/403, QuotaBoard refreshes it the way the official Grok CLI does, writes the rotated session back, and retries. A lock file keeps two processes from spending the same one-time refresh credential. A new sign-in is usually unnecessary.
- If renewal cannot succeed, the card and Settings offer 「重新登录」. That opens a visible terminal running `grok login` (browser sign-in) and fetches quota again after it succeeds. 「刷新」 only repeats the last request.
- A missing `grok` command is reported in Chinese instead of failing silently. The lookup checks PATH and `%USERPROFILE%\.grok\bin`, where the official installer places `grok.exe`.
- Includes the 1.0.1 start-with-Windows fix. The portable zip is still only `QuotaBoard.exe`, `README.md`, `CHANGELOG.md`, and `LICENSE`.

## 1.0.1

- Fix start-with-Windows. The Startup-folder script `QuotaBoard.vbs` was missing its closing quote, so Windows Script Host could not run it at logon. 1.0.1 writes a valid script that launches `QuotaBoard.exe --background` (tray only, no board window). The first launch of 1.0.1 rewrites an existing startup script to the current exe.
- The portable zip contains only `QuotaBoard.exe`, `README.md`, `CHANGELOG.md`, and `LICENSE`. Source is not in the release package.

## 1.0.0

- First release. Portable Windows x64 build; unzip and run `QuotaBoard.exe`.
