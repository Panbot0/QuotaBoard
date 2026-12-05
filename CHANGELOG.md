# 更新记录

## 1.0.3

- Gemini 改用官方 Antigravity CLI 的 `agy usage --json` 查询 5 小时和周额度以及重置时间。查询完成即退出，60 秒内复用成功结果。
- 安装 Antigravity CLI 1.5.22 或更新版本，使用自己的 Google 账号登录。README 增补各来源的安装与登录方式。
- Windows x64 便携包只包含程序和文档，保留 1.0.2 的 Grok 登录续期和开机自启修复。

## 1.0.2

- Grok 登录过期时自动续期。访问令牌过期，或计费接口返回 401/403 时，按官方 Grok CLI 的方式向签发方续期，把轮换后的会话写回本机登录文件，然后重试。同一时刻只有一个进程能续期（`auth.json.lock`），避免把一次性的刷新凭据用掉两次、把 CLI 登录一起废掉。通常不用再登录。
- 续期失败时，卡片和设置里有「重新登录」。它会打开可见的终端并运行 `grok login`（浏览器授权），成功后自动再取额度。「重取」只重复刚才的请求，救不了已经失效的登录。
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
- If renewal cannot succeed, the card and Settings offer 「重新登录」. That opens a visible terminal running `grok login` (browser sign-in) and fetches quota again after it succeeds. 「重取」 only repeats the last request.
- A missing `grok` command is reported in Chinese instead of failing silently. The lookup checks PATH and `%USERPROFILE%\.grok\bin`, where the official installer places `grok.exe`.
- Includes the 1.0.1 start-with-Windows fix. The portable zip is still only `QuotaBoard.exe`, `README.md`, `CHANGELOG.md`, and `LICENSE`.

## 1.0.1

- Fix start-with-Windows. The Startup-folder script `QuotaBoard.vbs` was missing its closing quote, so Windows Script Host could not run it at logon. 1.0.1 writes a valid script that launches `QuotaBoard.exe --background` (tray only, no board window). The first launch of 1.0.1 rewrites an existing startup script to the current exe.
- The portable zip contains only `QuotaBoard.exe`, `README.md`, `CHANGELOG.md`, and `LICENSE`. Source is not in the release package.

## 1.0.0

- First release. Portable Windows x64 build; unzip and run `QuotaBoard.exe`.
