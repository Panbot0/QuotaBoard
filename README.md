# QuotaBoard

版本 1.0.2。Windows 本地额度看板，一个窗口看完六家的订阅余量和余额。托盘常驻，关掉窗口缩到托盘。

解压 [QuotaBoard-release-1.0.2_windows_x64.zip](https://github.com/Panbot0/QuotaBoard/releases/latest) 后双击 `QuotaBoard.exe`。不需要安装 Python。

## 各家怎么才能显示

| 来源 | 看什么 | 要先准备 |
|---|---|---|
| Codex | 5 小时、7 天、credits | 本机已登录 Codex |
| Grok | 本周已用 | 本机已登录 Grok。令牌过期会自动续期，续不上时在卡片上重新登录 |
| Gemini | 5 小时、周额度 | 反重力（Antigravity）正在运行，否则不显示 |
| DeepSeek | 账户余额 | 在设置里填写 API Key |
| 火山引擎 | 5 小时 / 本周 / 本月、余额 | 在设置里填写只读 AccessKey |
| 阿里百炼 | 本月套餐、免费额度 | 安装并登录百炼 CLI |

百炼 CLI：`npm install -g bailian-cli`，然后在设置里登录，或在终端执行 `bl auth login`。没安装或没登录时，卡片会直接说明。

## 密钥

设置里保存的 DeepSeek 和火山密钥，用 Windows DPAPI 加密存在 exe 旁边的 `data/secrets.bin`，只有当前 Windows 用户能解开。换电脑、换 Windows 账号都解不开。界面只显示掩码。

Codex、Grok、百炼的登录态留在各自的 CLI 里，本程序不复制。

## 使用

- 托盘菜单：打开看板、立即刷新、开机自启、退出。开机自启只驻托盘，不弹出窗口。
- 剩余 25% 及以下是黄色，更高是绿色。
- 桌面挂件吸附在屏幕最右侧，只能上下拖动。在设置里打开。
- 看板上的卡片可以拖动排序。拖动还不太跟手，松手后顺序会生效。桌面轮盘的上下顺序跟看板卡片一致。
- 默认每 5 分钟刷新一次。首次运行会自己建空的 `data/`。

## 从源码运行

```bash
pip install -r requirements.txt
python main.py
```

重新打包（Python 3.11，与 1.0.0 的 exe 一致）：`python -m PyInstaller QuotaBoard.spec`，产物在 `dist/QuotaBoard.exe`。再执行 `python scripts/pack_portable.py`，得到 `QuotaBoard-release-1.0.2_windows_x64.zip`。zip 里只有 `QuotaBoard.exe`、`README.md`、`CHANGELOG.md`、`LICENSE`，没有源码。

## 许可

[MIT License](LICENSE)

---

# English

Version 1.0.2. A local Windows quota board: one window for six subscriptions and balances. It stays in the tray; closing the window hides it there.

Unzip [QuotaBoard-release-1.0.2_windows_x64.zip](https://github.com/Panbot0/QuotaBoard/releases/latest) and run `QuotaBoard.exe`. Python is not required.

## What each provider needs

| Source | What you see | Before it shows |
|---|---|---|
| Codex | 5-hour, 7-day, credits | Codex is signed in on this PC |
| Grok | Usage this week | Grok is signed in on this PC. An expired token renews on its own; if that fails, sign in again from the card |
| Gemini | 5-hour and weekly quota | Antigravity must be running, or nothing is shown |
| DeepSeek | Account balance | Enter an API key in Settings |
| Volcengine | 5-hour / week / month, balance | Enter a read-only AccessKey in Settings |
| Alibaba Bailian | This month's plan and free quota | Install the Bailian CLI and sign in |

Bailian CLI: `npm install -g bailian-cli`, then sign in from Settings or run `bl auth login`. If it is missing or signed out, the card says so.

## Keys

DeepSeek and Volcengine keys are saved with Windows DPAPI in `data/secrets.bin` next to the exe. Only the current Windows user can decrypt them. Another PC or another Windows account cannot. The window shows a mask, not the key.

Codex, Grok, and Bailian keep their own sign-in. This app does not copy those credentials.

## Use

- Tray menu: open the board, refresh, start with Windows, quit. Startup stays in the tray and does not open the window.
- Remaining quota at 25% or below is yellow. Above that it is green.
- The desktop widget sticks to the right edge of the screen and can only be dragged up or down. Turn it on in Settings.
- Cards on the board can be dragged to reorder. The drag is a bit sluggish, and the order applies when you release. The desktop wheels follow that same top-to-bottom order.
- Refresh is every 5 minutes. The first run creates an empty `data/` folder.

## Run from source

```bash
pip install -r requirements.txt
python main.py
```

Rebuild with Python 3.11, the same runtime as the 1.0.0 exe: `python -m PyInstaller QuotaBoard.spec`. The exe is `dist/QuotaBoard.exe`. Then run `python scripts/pack_portable.py` to make `QuotaBoard-release-1.0.2_windows_x64.zip`. The zip contains only `QuotaBoard.exe`, `README.md`, `CHANGELOG.md`, and `LICENSE`.

## License

[MIT License](LICENSE)
