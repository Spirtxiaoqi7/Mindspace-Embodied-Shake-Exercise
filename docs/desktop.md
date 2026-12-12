# Windows 桌面版

双击 `MESE.exe` 即可启动科研工作台。程序针对 Windows x64 打包，已内置 .NET、CPython 和仿真依赖。系统需有 [Microsoft WebView2 Evergreen Runtime](https://developer.microsoft.com/microsoft-edge/webview2/#download)。首次启动会校验并展开本地运行文件，应用随后连接本机回环地址的动态端口。再次打开同一数据目录会唤醒已有窗口。

### 创建桌面启动器

点左上角的 MESE 标识，在项目介绍窗口选「创建桌面启动器」。程序会把当前版本放到当前用户的 `%LOCALAPPDATA%\Programs\Mindspace\MESE` 下，并在桌面生成「MESE 科研版」。以后双击这一个快捷方式即可同时启动后台和窗口，下载目录可以移动。升级时用新版再次创建。也可在应用关闭后运行 `.\MESE.exe --install`，只创建启动器。

启动后停在静止画面。串口仍可发现和预览信号。点击演示才会开始一轮，打开已有记录也会先暂停。点击「实时跟随」或完成一次有效标定会让当前输入驱动仿真。按空格可切换暂停与继续，焦点在表单时保留原生按键行为。

默认窗口大小为 1520 × 960，小屏幕会自动缩小。支持拖动边框、最大化和 WebView2 的常规缩放。导出标定与记录使用系统下载位置。关闭窗口时，程序先断开实时视图，再通知后台结束记录。启动失败时查看 `launcher.log` 和 `data/mese.log`。

## 本机文件

默认根目录为 `%LOCALAPPDATA%\Mindspace\MESE`。打开资源管理器可直接在地址栏粘贴该路径。

| 子目录 | 内容 |
| --- | --- |
| `data` | 记录、标定和本机服务日志。升级沿用此目录 |
| `packages/<内容摘要>` | 运行时、模型、前端资源及软件许可。按打包内容分别保存，启动时逐文件校验 |
| `webview` | 本机视图使用的 WebView2 配置与缓存 |
| `run` | 当前会话的 `ready.json` 和 `lifetime`。正常退出后清除 |

新版本使用独立运行目录。程序关闭后可以移除旧版 `packages` 子目录来回收空间。保留 `data` 以延续实验记录。

## 从源码重建

在仓库根目录执行以下命令。已验证的构建环境为 Windows x64、CPython 3.13.15、.NET SDK 8.0.428 和 Microsoft.Web.WebView2 1.0.4370.26。构建脚本依赖 Python 标准库和 pip。

```powershell
py -3.13 desktop/package.py --check
Get-FileHash -Algorithm SHA256 -LiteralPath .\dist\MESE.exe
```

只需要重打包时使用 `py -3.13 desktop/package.py`。产物为 `dist/MESE.exe`，可独立分发。构建脚本在发布成功后才替换旧文件，重打包前先关闭正在运行的同名程序。

- 首次构建从 python.org 下载嵌入式运行时，从 PyPI 下载锁定的 Windows wheel，从 NuGet 恢复桌面依赖。嵌入式运行时和 wheel 均检查 SHA-256。依赖版本分别见 [requirements.lock](../desktop/requirements.lock) 和 [packages.lock.json](../desktop/packages.lock.json)。工作缓存位于 `.work/desktop`。可用 `--fetch` 刷新 Python 下载缓存。
- `--check` 会先在含中文与空格的临时路径释放并核对完整 Python 包，把系统 Python 从搜索路径中移除，启动独立服务，检查 16 路 ADC、首页、关于页插画和 MuJoCo 相机 PNG，最后验证后台能正常退出。此检查禁用串口探测。可另加 `--payload-only` 跳过 EXE 发布。
- [package.py](../desktop/package.py) 仅收集 `mese` 包、指定文档和许可文本。用户记录、日志和工作缓存不进入交付包。内置模型、前端、运行时、依赖包各自的许可文件随程序一起释放。应用封面由启动页和关于对话框共用。
- [MESE.csproj](../desktop/MESE.csproj) 采用 [Microsoft 的单文件自包含发布方式](https://learn.microsoft.com/en-us/dotnet/core/deploying/single-file/overview)。WebView2 使用[系统共享的 Evergreen 运行时](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)。桌面程序无须预装 Python 或 .NET SDK。

## 独立验证窗口

```powershell
$qa = Join-Path $env:TEMP ("mese-" + [Guid]::NewGuid().ToString("N"))
& ".\dist\MESE.exe" --qa $qa --debug-port 9876
```

`--qa` 把运行文件、WebView2 用户目录、下载和实验数据放在指定的独立目录，后台自动使用 `--no-probe`。选择空闲的 9000–9999 端口。调试端口仅在提供 `--qa` 时可用。每次验证使用新的临时目录，避免沿用上次的启动信息。

| 文件 | 何时可用 |
| --- | --- |
| `<qa>/ready.json` | 本机服务开始监听。包含 `url`、`run` 和后台 `pid` |
| `<qa>/window.json` | 原生窗口完成首页导航。包含 `url`、窗口进程 `pid`、`hwnd`、`debugPort` 和运行包摘要 `bundle` |
| `<qa>/downloads` | 原生下载的默认输出目录。Playwright 接管下载时可用 `expect_download` 和 `save_as` 指定文件 |
| `<qa>/launcher.log` | 启动信息、错误及正常关闭时的后台退出码 |

测试端可通过 `http://127.0.0.1:9876/json/list` 读取 WebView2 的调试目标，按 `window.json` 中的 `url` 选中工作台。导航完成后仍应等待界面报告本机服务已连接，再执行模拟点击。正常关闭原生窗口会移除两个就绪文件和 `lifetime` 并结束后台。Windows 作业对象用于在启动器异常退出时回收其启动的服务。
