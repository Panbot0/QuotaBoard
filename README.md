# QuotaBoard

**v1.2.11 · Windows x64**。在一个窗口查看 Codex、Grok、Gemini、DeepSeek、火山引擎和阿里百炼的订阅额度或余额。关闭窗口后，程序继续在系统托盘运行。

[**直接下载 QuotaBoard.exe（Windows x64）**](https://github.com/Panbot0/QuotaBoard/releases/latest/download/QuotaBoard.exe) · [全部发行记录](https://github.com/Panbot0/QuotaBoard/releases)

将 EXE 放在单独的可写文件夹中，双击即可运行。手动升级请从托盘退出旧版，替换原 EXE，保留旁边的 `data/`。

## 界面预览

![QuotaBoard 主面板，六家提供商的额度、重置时间和余额分两行排列](docs/images/dashboard.png)

在「设置 → 启动与桌面 → 轮盘与浮窗」中切换主题。下图从左到右为**经典、云瓷、夜航仪表**，均展示悬停在火山引擎轮盘时的效果。

![三种桌面轮盘和浮窗对比，经典使用纯色双环，云瓷使用浅色圆盘，夜航仪表使用分段刻度](docs/images/widgets.png)

图中的账号、额度与余额均为示例数据。

## v1.2.11 更新内容

- 修复自动更新后从系统托盘重新打开主面板时，窗口已正常显示却弹出“主面板加载失败”的问题。

## v1.2.10 更新内容

- 修复 Windows 8.3 短路径（如带 ~1 的用户名目录）或非规范 APPDATA 路径下无法检测到 OpenBot 管理的 Antigravity CLI 的问题。
- 保留托管运行时目录内的符号链接边界校验，仅放行 APPDATA 上级路径规范化差异，同时拒绝指向外部目录的可执行文件。
- 补充短路径与越界可执行文件的单元测试，修复 GitHub Actions Windows 自动构建失败。

## v1.2.9

- 补齐英文界面的阿里百炼登录指引、套餐周期、免费额度及部分查询失败提示。
- 主面板和轮盘共用提示词典，修正桌面额度通知、趋势标签、登录续期及更新错误中的中文残留。
- 修正检查更新、刷新间隔等控件的英文无障碍标签。自定义账号名和外部服务返回的原始内容保持不变。

## v1.2.8

- Gemini 兼容独立安装的 Antigravity CLI 和 OpenBot 管理的 CLI。本机卡片可以沿用已有登录，独立卡片只使用自己的账号。
- 客户端通过 GitHub Releases 获取版本号和签名清单，更新检查不消耗 GitHub REST API 配额。安装前验证版本、来源、大小、SHA-256 和 Ed25519 签名。
- 旧版遇到限流或更新助手无法启动时，请从托盘退出后手动替换一次 EXE，保留 data 文件夹。无需自行下载 JSON、签名或兼容 ZIP。

## v1.2.4 安全更新

- 收紧 Windows 程序文件、数据目录、账号目录和更新临时目录的访问权限，减少传给外部 CLI 的环境变量。
- 用 Windows DPAPI 保护账号显示名称、额度和余额历史内容，以及看板管理的 Codex、Grok 登录会话。Gemini、百炼仍由官方 CLI 管理，使用受限账号目录。
- 密钥库无法解密时停止写入，保存时保留加密备份。旧版 Gemini 令牌文件和非空旧日志会在本地加密归档。通知不再显示账号名。
- Grok 登录与续期限制为受信任的 HTTPS 地址。自本版起，后续自动更新除大小和 SHA-256 外，还必须通过 Ed25519 签名校验。

请使用同一 Windows 用户升级，先退出旧版并妥善备份 data 文件夹，再替换程序。首次运行会迁移本地数据，旧版无法直接读取加密后的内容。请勿让新旧版共用同一份数据。DPAPI 无法防止以当前用户权限运行的恶意软件。

旧版 ZIP 对应的 `.zip.sig` 是独立的发行包签名，不是 Windows Authenticode 证书。v1.2.3 升级到此版本时仍使用原有的 SHA-256 校验。

## v1.2.3 更新内容

- 在「设置 → 启动与桌面 → 轮盘与浮窗」中切换经典、云瓷和夜航仪表。悬停时图标放大，相邻图标让位，浮窗随光标切换。DeepSeek 按量付费直接显示余额。
- 同一提供商可添加多个账号。在卡片中编辑用户名、重新登录或更换账号，拖动卡片即可同步调整轮盘顺序。
- 火山方舟的 Agent Plan 和 Coding Plan 分卡显示。百炼支持控制台登录和套餐额度查询，改进 Grok 登录取消后的重试流程。
- 优化主面板启动和首次淡入，改进任务栏最小化与恢复，以及不同缩放和刷新率下的动画。
- 本机 API 增加会话校验，自动更新会验证下载包的 SHA-256，启动失败时可回退。

## 需要安装哪些 CLI

只安装你想查看的来源。打开看板后，点击右下角的「+」，选择提供商并完成登录。用户名优先使用邮箱，也可在卡片的「编辑配置」中修改。可以为同一家提供商添加多个账号。

| 来源 | 显示内容 | 安装和登录 |
|---|---|---|
| Codex | 5 小时、7 天额度与 credits | 安装 [Codex CLI](https://developers.openai.com/codex/cli)，可用 `npm install -g @openai/codex`。在卡片上登录 ChatGPT 账号。 |
| Grok | 订阅用量、重置时间与余额 | 按 [Grok Build CLI 安装指南](https://docs.grok.com/build/agents-window/help/getting-started/install)安装 Windows 终端版，在卡片上登录 xAI 账号。 |
| Gemini | 5 小时和周额度、重置时间 | 安装 [Antigravity CLI](https://antigravity.google/docs/cli/install/) **1.5.22 或更新版本**，在卡片上登录 Google 账号。 |
| 阿里百炼 | Token Plan、Coding Plan 和免费额度 | 参考[百炼 CLI 安装指南](https://docs.bailian.console.aliyun.com/en/model-studio/cli/installation)，运行 `npm install -g bailian-cli`，在卡片上完成百炼控制台登录。 |
| DeepSeek | 账户余额 | 在添加账号浮窗填写自己的 DeepSeek API Key。 |
| 火山引擎 | 5 小时、周、月额度与余额 | 在添加账号浮窗填写自己的 AccessKey ID 和 Secret，建议使用只读账单权限。 |

Gemini 刷新时才启动 `agy usage --json`，取数完成后退出，60 秒内复用上一次成功结果。Antigravity 桌面版无需常驻。刚安装 CLI 时，重新打开终端与看板，确保它们能找到新命令。

## 火山方舟个人套餐

Agent Plan 显示 5 小时、周和月窗口的 AFP 额度。Coding Plan 显示 5 小时、周和月窗口及重置时间。两个套餐同时存在时，各自显示一张卡片，共用同一个账号配置。 [Agent Plan 接口](https://docs.volcengine.com/docs/ark/get-afp-usage-api?lang=zh) · [方舟 CLI 套餐说明](https://github.com/volcengine/ark-cli/blob/main/skills/arkcli-usage/references/arkcli-usage-plan.md)

## 查找账号名称和百炼额度

- 火山引擎 IAM 子用户使用官方 STS 和 IAM 接口，优先显示可读取的邮箱，其次显示子用户名。主账号可在控制台的「账号管理 → 基本信息」查看账号名或注册邮箱。 [火山引擎账号文档](https://docs.volcengine.com/docs/account-related/view-and-manage-account-information?lang=zh)
- DeepSeek 可在开放平台登录后的个人资料中查看已绑定的邮箱或手机号码。余额 API 只提供余额字段，卡片名称可在「编辑配置」中填写。 [DeepSeek 余额 API](https://api-docs.deepseek.com/zh-cn/api/get-user-balance/)
- 阿里百炼通过 `bl auth login --console` 完成控制台登录。Token Plan 使用官方命令 `bl usage token-plan --output json` 查询配额窗口和 `hasQuotaData`，软件显式使用 Token Plan profile；Coding Plan 和免费额度通过 `bl usage coding-plan`、`bl usage summary` 查询。阿里云登录名可在账号中心「概览」查看。 [百炼 CLI 鉴权](https://docs.bailian.console.aliyun.com/zh/model-studio/cli/installation) · [百炼 CLI 额度](https://docs.bailian.console.aliyun.com/en/model-studio/cli/usage-quota) · [阿里云账号中心](https://myaccount.console.aliyun.com/)

## 本地数据

首次启动时在本机创建 `data/`。DeepSeek 和火山引擎密钥通过 Windows DPAPI 加密，保存在 `data/secrets.bin`，只有当前 Windows 用户能解密。新建 CLI 账号的会话由各 CLI 保存在独立的本机账号目录。旧版配置和卡片顺序会自动迁移。发行包不包含账号、密钥、登录凭据、配置、历史记录或日志。

## 使用

- 托盘菜单可打开看板、刷新全部、切换开机自启和退出。
- 默认为每 5 分钟刷新一次。剩余额度低于或等于 25% 时显示黄色。
- 系统设置可调整开机自启、自动刷新间隔和桌面挂件。挂件吸附在屏幕右侧，可上下拖动。
- 拖动整张卡片或聚焦卡片后使用方向键调整排列顺序，挂件随之更新。

卡片图标取自各产品官方站点或应用资源，各品牌标识归原权利人所有。 [ChatGPT 图标](https://chatgpt.com/) · [Grok 官方素材包](https://data.x.ai/logos/SpaceXAI_Grok_Assets.zip) · [Gemini](https://gemini.google.com/) · [DeepSeek](https://www.deepseek.com/) · [火山引擎](https://www.volcengine.com/) · [百炼控制台](https://bailian.console.aliyun.com/)

## 从源码运行与打包

```powershell
python -m pip install -r requirements.txt
python main.py
```

使用 Python 3.11 打包。

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm QuotaBoard.spec
python source/scripts/pack_portable.py
```

便携 ZIP 包含 `QuotaBoard.exe`、`README.md`、`CHANGELOG.md` 和 `LICENSE`。

仓库源码按用途放在 `source/`：运行代码在 `source/app/`，测试在 `source/tests/`，打包脚本在 `source/scripts/`。根目录保留当前 `QuotaBoard.exe` 和 GitHub 构建所需文件；历史发行包放在 `release-history/`。

## 许可

[MIT License](LICENSE)

---

# English

**v1.2.11 · Windows x64.** QuotaBoard shows subscription quotas and balances for Codex, Grok, Gemini, DeepSeek, Volcengine, and Alibaba Bailian. Closing the window keeps the app in the system tray.

[Preview the dashboard and all three widget themes](#界面预览) with sample accounts and quotas.

## What's new in v1.2.11

- Fixed a false “Dashboard failed to load” alert when reopening the dashboard from the system tray after an automatic update.

## What's new in v1.2.10

Fixed detection of OpenBot-managed Antigravity CLI installations when Windows APPDATA contains an 8.3 short path or non-canonical parent path, while keeping symlink boundary checks inside the runtime directory and restoring Windows CI builds.

## v1.2.9

English mode now covers Bailian sign-in instructions, quota periods, free-tier details, desktop alerts, chart labels and update errors. Custom account names and messages from external services stay in their original language.

## v1.2.8

Gemini detects both standalone and OpenBot-managed Antigravity CLI installations. Separate profiles keep their own logins. Update checks use GitHub Releases and a signed manifest without consuming the GitHub REST API quota. If an older client is rate-limited, replace its executable manually once.

[Download QuotaBoard.exe for Windows x64](https://github.com/Panbot0/QuotaBoard/releases/latest/download/QuotaBoard.exe). Run it in a writable folder. To upgrade manually, quit the app from the tray and replace the executable, keeping the data folder. Updates now prefer the signed EXE. A compatibility ZIP is still available for older clients.

## Security changes in v1.2.4

Windows permissions now restrict access to local data. DPAPI protects account names, history payloads and app-managed Codex and Grok sessions. Gemini and Bailian still use CLI-managed files. The updater now requires Ed25519 signatures in addition to SHA-256 checks for future releases. The signature is separate from Windows Authenticode.

Exit the old app and back up the data folder securely before upgrading under the same Windows account. Older versions cannot read migrated data. DPAPI does not protect against malware running as your user.

## What's new in v1.2.3

- Choose Classic, Porcelain or Night Flight in Settings. Hover to magnify a gauge and slide between tooltips. DeepSeek shows the pay-as-you-go balance directly.
- Add multiple accounts per provider, edit names, switch accounts and drag cards to reorder the widget.
- View separate Volcengine plans, sign in to the Bailian console and retry cancelled Grok sign-ins.
- Faster dashboard startup, smoother window transitions and better display scaling. Local API calls require a session and updates verify the ZIP checksum before installation.


## Which CLIs to install

Install the tools for the providers you use. Open QuotaBoard, select the + button, choose a provider, and sign in. The card uses the email when available, and Edit configuration lets you set a name. You can add multiple accounts from the same provider.

| Provider | What you see | Setup |
|---|---|---|
| Codex | 5-hour and 7-day limits and credits | Install the [Codex CLI](https://developers.openai.com/codex/cli), for example with `npm install -g @openai/codex`. Sign in with ChatGPT from the card. |
| Grok | Subscription usage, reset time, and balance | Follow the [Grok Build CLI installation guide](https://docs.grok.com/build/agents-window/help/getting-started/install) for the Windows terminal version. Sign in with xAI from the card. |
| Gemini | 5-hour and weekly quotas and reset times | Install [Antigravity CLI](https://antigravity.google/docs/cli/install/) **1.5.22 or later**. Sign in with Google from the card. |
| Alibaba Bailian | Token Plan, Coding Plan, and free quotas | Follow the [Bailian CLI installation guide](https://docs.bailian.console.aliyun.com/en/model-studio/cli/installation). Run `npm install -g bailian-cli` and authorize the card with Bailian OAuth. |
| DeepSeek | Account balance | Enter your own DeepSeek API key in the Add account dialog. |
| Volcengine | 5-hour, weekly, and monthly quotas and balance | Enter your own AccessKey ID and secret in the Add account dialog. Use read-only billing permissions. |

Gemini runs `agy usage --json` on refresh. The process exits after the query, and QuotaBoard reuses a successful reading for 60 seconds. The Antigravity desktop app can stay closed. After installing a CLI, reopen the terminal and QuotaBoard so they can find the new command.

## Local data

The app creates `data/` locally on first launch. Windows DPAPI encrypts DeepSeek and Volcengine keys in `data/secrets.bin` for the current Windows user. Each new CLI account uses a separate local profile. Existing configuration and card order migrate automatically. The release contains no accounts, keys, sign-in credentials, settings, history, or logs.

## Use

- Open the dashboard, refresh, toggle startup, or quit from the tray menu.
- QuotaBoard refreshes every five minutes by default. Remaining quota at 25% or below is yellow.
- System settings control startup, refresh interval, and the desktop widget. It stays at the right edge and can move vertically.
- Drag the cards or focus a card and use the arrow keys to reorder them. The widget follows that order.

## Run from source and build

```powershell
python -m pip install -r requirements.txt
python main.py
```

Use Python 3.11 to build the portable ZIP.

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm QuotaBoard.spec
python source/scripts/pack_portable.py
```

The portable ZIP contains `QuotaBoard.exe`, `README.md`, `CHANGELOG.md`, and `LICENSE`.

Repository source is grouped under `source/`: runtime code is in `source/app/`, tests in `source/tests/`, and packaging scripts in `source/scripts/`. The root keeps the current `QuotaBoard.exe` and GitHub build files; historical packages are in `release-history/`.

## License

[MIT License](LICENSE)
