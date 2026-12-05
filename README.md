# QuotaBoard

**v1.0.3 · Windows x64**。在一个窗口查看 Codex、Grok、Gemini、DeepSeek、火山引擎和阿里百炼的订阅额度或余额。关闭窗口后，程序继续在系统托盘运行。

下载并解压 [QuotaBoard-release-1.0.3_windows_x64.zip](https://github.com/Panbot0/QuotaBoard/releases/download/v1.0.3/QuotaBoard-release-1.0.3_windows_x64.zip)，双击 `QuotaBoard.exe`。运行便携版无需安装 Python。

## 需要安装哪些 CLI

只安装你想查看的来源。用自己的账号完成登录，再打开看板或点击「立即刷新」。

| 来源 | 显示内容 | 安装和登录 |
|---|---|---|
| Codex | 5 小时、7 天额度与 credits | 安装 [Codex CLI](https://developers.openai.com/codex/cli)，可用 `npm install -g @openai/codex`。运行 `codex login`，选择 ChatGPT 账号登录。 |
| Grok | 订阅用量、重置时间与余额 | 按 [Grok Build CLI 安装指南](https://docs.grok.com/build/agents-window/help/getting-started/install)安装 Windows 终端版，运行 `grok` 并登录。以后可在看板中重新登录。 |
| Gemini | 5 小时和周额度、重置时间 | 安装 [Antigravity CLI](https://antigravity.google/docs/cli/install/) **1.5.22 或更新版本**，运行 `agy` 并用 Google 账号登录。可运行 `agy usage --json` 验证查询。 |
| 阿里百炼 | 本月套餐、免费额度 | 参考[百炼 CLI 安装指南](https://docs.bailian.console.aliyun.com/en/model-studio/cli/installation)，运行 `npm install -g bailian-cli`，再运行 `bl auth login --console`。也可在看板设置中登录。 |
| DeepSeek | 账户余额 | 在看板设置中填写自己的 DeepSeek API Key。 |
| 火山引擎 | 5 小时、周、月额度与余额 | 在看板设置中填写自己的 AccessKey ID 和 Secret，建议使用只读账单权限。 |

Gemini 刷新时才启动 `agy usage --json`，取数完成后退出，60 秒内复用上一次成功结果。Antigravity 桌面版无需常驻。刚安装 CLI 时，重新打开终端与看板，确保它们能找到新命令。

## 本地数据

便携包包含程序和说明文件。首次启动时在本机创建 `data/`。DeepSeek 和火山引擎密钥通过 Windows DPAPI 加密，保存在 `data/secrets.bin`，只有当前 Windows 用户能解密。CLI 登录在本机完成，发行包不包含账号、密钥、登录凭据、配置、历史记录或日志。

## 使用

- 托盘菜单可打开看板、立即刷新、切换开机自启和退出。
- 默认为每 5 分钟刷新一次。剩余额度低于或等于 25% 时显示黄色。
- 设置中可启用桌面挂件。挂件吸附在屏幕右侧，可上下拖动。
- 拖动看板卡片可调整排列顺序，挂件随之更新。

## 从源码运行与打包

```powershell
python -m pip install -r requirements.txt
python main.py
```

使用 Python 3.11 打包。

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm QuotaBoard.spec
python scripts/pack_portable.py
```

便携 ZIP 包含 `QuotaBoard.exe`、`README.md`、`CHANGELOG.md` 和 `LICENSE`。

## 许可

[MIT License](LICENSE)

---

# English

**v1.0.3 · Windows x64.** QuotaBoard shows subscription quotas and balances for Codex, Grok, Gemini, DeepSeek, Volcengine, and Alibaba Bailian. Closing the window keeps the app in the system tray.

Download and extract [QuotaBoard-release-1.0.3_windows_x64.zip](https://github.com/Panbot0/QuotaBoard/releases/download/v1.0.3/QuotaBoard-release-1.0.3_windows_x64.zip), then run `QuotaBoard.exe`. The portable build runs without Python.

## Which CLIs to install

Install the tools for the providers you use. Sign in with your own accounts, then open QuotaBoard or select Refresh.

| Provider | What you see | Setup |
|---|---|---|
| Codex | 5-hour and 7-day limits and credits | Install the [Codex CLI](https://developers.openai.com/codex/cli), for example with `npm install -g @openai/codex`. Run `codex login` and sign in with ChatGPT. |
| Grok | Subscription usage, reset time, and balance | Follow the [Grok Build CLI installation guide](https://docs.grok.com/build/agents-window/help/getting-started/install) for the Windows terminal version, run `grok`, and sign in. You can sign in again from QuotaBoard. |
| Gemini | 5-hour and weekly quotas and reset times | Install [Antigravity CLI](https://antigravity.google/docs/cli/install/) **1.5.22 or later**, run `agy`, and sign in with Google. Use `agy usage --json` to check that the query works. |
| Alibaba Bailian | Monthly plan and free quotas | Follow the [Bailian CLI installation guide](https://docs.bailian.console.aliyun.com/en/model-studio/cli/installation). Run `npm install -g bailian-cli`, then `bl auth login --console`. Settings also offers console sign-in. |
| DeepSeek | Account balance | Enter your own DeepSeek API key in Settings. |
| Volcengine | 5-hour, weekly, and monthly quotas and balance | Enter your own AccessKey ID and secret in Settings. Use read-only billing permissions. |

Gemini runs `agy usage --json` on refresh. The process exits after the query, and QuotaBoard reuses a successful reading for 60 seconds. The Antigravity desktop app can stay closed. After installing a CLI, reopen the terminal and QuotaBoard so they can find the new command.

## Local data

The portable build contains the app and documentation. It creates `data/` locally on first launch. Windows DPAPI encrypts DeepSeek and Volcengine keys in `data/secrets.bin` for the current Windows user. CLI sign-ins happen locally. The release contains no accounts, keys, sign-in credentials, settings, history, or logs.

## Use

- Open the dashboard, refresh, toggle startup, or quit from the tray menu.
- QuotaBoard refreshes every five minutes by default. Remaining quota at 25% or below is yellow.
- Enable the desktop widget in Settings. It stays at the right edge and can move vertically.
- Drag the cards to reorder them. The widget follows that order.

## Run from source and build

```powershell
python -m pip install -r requirements.txt
python main.py
```

Use Python 3.11 to build the portable ZIP.

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm QuotaBoard.spec
python scripts/pack_portable.py
```

The portable ZIP contains `QuotaBoard.exe`, `README.md`, `CHANGELOG.md`, and `LICENSE`.

## License

[MIT License](LICENSE)
