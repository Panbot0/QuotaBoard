# 更新记录

## 1.0.1

- 修复开机自启。托盘打开「开机自启」后，程序会在「启动」文件夹写入 `QuotaBoard.vbs`。1.0.0 生成的脚本少了字符串结束引号，Windows Script Host 无法运行，登录时不会启动。1.0.1 写成合法脚本，隐藏窗口执行 `QuotaBoard.exe --background`（只驻托盘，不弹出看板）。已经开着自启时，第一次运行 1.0.1 会把启动脚本重写成当前 exe。
- 便携 zip 只含 `QuotaBoard.exe`、`README.md`、`CHANGELOG.md`、`LICENSE`。源码不放进发行包。

## 1.0.0

- 首次发布。Windows x64 便携包，解压后运行 `QuotaBoard.exe`。

# Changelog

## 1.0.1

- Fix start-with-Windows. The Startup-folder script `QuotaBoard.vbs` was missing its closing quote, so Windows Script Host could not run it at logon. 1.0.1 writes a valid script that launches `QuotaBoard.exe --background` (tray only, no board window). The first launch of 1.0.1 rewrites an existing startup script to the current exe.
- The portable zip contains only `QuotaBoard.exe`, `README.md`, `CHANGELOG.md`, and `LICENSE`. Source is not in the release package.

## 1.0.0

- First release. Portable Windows x64 build; unzip and run `QuotaBoard.exe`.
