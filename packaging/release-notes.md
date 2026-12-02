1.0.1 修复 Windows 登录后不自动启动。

## 发生了什么

1.0.0 打开「开机自启」后，会在当前用户的启动文件夹写入 `QuotaBoard.vbs`：

`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\QuotaBoard.vbs`

登录时由 Windows Script Host 运行这个脚本，再去启动 `QuotaBoard.exe --background`。没有使用注册表 Run 键、计划任务或安装程序快捷方式。

这个脚本是坏的。以目录 `I:\Openbot\quota-board\QuotaBoard.exe` 为例，1.0.0 写出的第二行是：

```
s.Run """I:\Openbot\quota-board\QuotaBoard.exe"" --background, 0, False
```

VBScript 用一对双引号表示字符串。这里 `--background` 后面少了结束引号，字符串没有闭合。`wscript` 编译失败，登录时不会启动 QuotaBoard。托盘菜单只检查这个文件在不在，不检查它能不能运行，所以菜单仍会显示已勾选。

同一段生成代码在源码 `app/main.py`（1.0.1 起移到 `app/autostart.py`）里，也在已发布的 `QuotaBoard-release-1.0.0_windows_x64.zip` 的 `QuotaBoard.exe` 里。该 exe 的 PyInstaller 字节码常量包含 `WScript.Shell`、`s.Run` 和 `"" --background`，和源码一致。

## 改了什么

生成 vbs 时先给路径加引号，再把整条命令放进一个已经闭合的 VBScript 字符串，`, 0, False` 留在字符串外面。修正后的同一行是：

```
s.Run """I:\Openbot\quota-board\QuotaBoard.exe"" --background", 0, False
```

它表示的命令是 `"I:\Openbot\quota-board\QuotaBoard.exe" --background`。

版本号改为 1.0.1（程序版本、窗口标题、页面、exe 版本资源、README）。Windows 发布包仍用原来的 `QuotaBoard.spec` 打包，zip 布局与 1.0.0 相同。

## 这里还不能确认的事

没有在出问题的那台 Windows 上做过登录测试，所以上面关于脚本内容的结论来自仓库和 1.0.0 安装包，不是来自那台机器上的 `QuotaBoard.vbs` 文件本身。

下面几件事没有证据表明是这次打不开的原因，所以没有改：

- 启动项是在「登录当前用户」时运行，不是在出现登录界面之前。1.0.0 就是这样。
- `s.Run` 的窗口样式仍然是 `0`（隐藏）。这是原有写法，用来避免弹出窗口。
- vbs 仍按 UTF-8、不带 BOM 保存。路径全是英文时（例如 `I:\Openbot\quota-board`）和系统 ANSI 代码页的字节相同。路径里若有中文，wscript 可能按系统代码页解读，这一点这次没有改。
- 只替换 exe、不运行新版本，启动文件夹里已经写好的旧脚本不会自己变好。新版本要运行一次，才会按「开机自启」的配置把脚本重写掉。

## 安装 1.0.1 后请这样确认

1. 用 1.0.1 的 zip 替换原来的程序。若要保留原来的 `data\`，请仍放在 `I:\Openbot\quota-board`。`QuotaBoard.exe` 的文件属性版本应为 1.0.1，窗口标题应为「额度看板 1.0.1」。
2. 双击运行一次。若托盘里「开机自启」已经勾选，这一次会重写 vbs。也可以在程序目录执行 `QuotaBoard.exe --autostart on`。这是窗口程序，命令行可能没有输出，但会写入脚本并退出。
3. 用记事本打开 `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\QuotaBoard.vbs`。第二行应类似：

```
s.Run """I:\Openbot\quota-board\QuotaBoard.exe"" --background", 0, False
```

`--background` 和逗号之间要有一个双引号。不要改完再另存，以免编码被改掉。

4. 注销或重启。登录后不应再出现 Windows Script Host 的编译错误。任务管理器里应有 `QuotaBoard.exe`，托盘里有额度看板图标，看板窗口不应自动弹出。
5. 再双击一次 exe，不应再多出一个挂件。
6. 若要关掉自启：在托盘里取消「开机自启」，确认该 vbs 已被删除，然后再注销一次，进程不应再出现。

## English

1.0.1 fixes logon autostart. Version 1.0.0 wrote `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\QuotaBoard.vbs` with an unclosed VBScript string (`s.Run """...\QuotaBoard.exe"" --background, 0, False`), so `wscript` could not compile it and the exe never started. The tray item only checks that the file exists. The same constants are in the 1.0.0 exe. The fixed line closes the string before `, 0, False`. This was not reproduced on the machine that failed; the Startup folder, not a Run key or scheduled task, is the only autostart mechanism in the repo. Replacing the exe does not rewrite an old `.vbs` until 1.0.1 runs once. Then sign out and confirm `QuotaBoard.exe` is running, the tray icon is present, and the board window stays hidden.
