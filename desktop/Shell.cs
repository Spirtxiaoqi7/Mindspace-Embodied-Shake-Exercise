using System.Diagnostics;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Mese.Desktop;

internal sealed class Shell : Form
{
    private readonly Options options;
    private readonly Backend backend;
    private readonly Splash splash = new();
    private readonly WebView2 view = new() { Dock = DockStyle.Fill };
    private readonly CancellationTokenSource stop = new();
    private readonly System.Windows.Forms.Timer monitor = new() { Interval = 300 };
    private readonly EventWaitHandle wake;
    private Task? startup;
    private bool serving, closing, canClose;
    private string TestWindow => Path.Combine(options.Root, "window.json");

    internal Shell(Options options, EventWaitHandle wake)
    {
        this.options = options;
        this.wake = wake;
        backend = new Backend(options);
        Text = "MESE Research  ·  具身实验台";
        using var icon = RuntimeFiles.Resource("AppIcon");
        using var original = new Icon(icon);
        Icon = (Icon)original.Clone();
        BackColor = splash.BackColor;
        view.DefaultBackgroundColor = BackColor;
        AutoScaleMode = AutoScaleMode.Dpi;
        var area = Screen.FromPoint(Cursor.Position).WorkingArea;
        int w = Math.Min(1520, Math.Max(480, area.Width - 48));
        int h = Math.Min(960, Math.Max(360, area.Height - 44));
        StartPosition = FormStartPosition.Manual;
        Bounds = new Rectangle(area.X + (area.Width - w) / 2, area.Y + (area.Height - h) / 2, w, h);
        MinimumSize = new Size(Math.Min(800, w), Math.Min(520, h));
        Controls.Add(view);
        Controls.Add(splash);
        splash.BringToFront();
        Shown += (_, _) => startup = BootAsync();
        FormClosing += OnClose;
        monitor.Tick += CheckStatus;
        monitor.Start();
    }

    private void CheckStatus(object? sender, EventArgs e)
    {
        if (closing)
            return;
        if (wake.WaitOne(0))
        {
            if (WindowState == FormWindowState.Minimized)
                WindowState = FormWindowState.Normal;
            Activate();
        }
        if (serving && backend.Stopped)
        {
            serving = false;
            ShowProblem("本机仿真服务已结束，详情见 launcher.log。");
        }
    }

    private async Task BootAsync()
    {
        var token = stop.Token;
        try
        {
            if (options.IsTest)
                File.Delete(TestWindow);
            File.Delete(options.Ready);
            splash.UpdateStage(.04, "核对本机运行文件");
            var progress = new Progress<double>(p =>
            {
                if (!closing && p < 1)
                    splash.UpdateStage(.04 + .57 * p, "载入模型与运行文件");
            });
            string folder = await Task.Run(() => RuntimeFiles.Install(options, progress, token), token);
            token.ThrowIfCancellationRequested();
            splash.UpdateStage(.67, "启动本机仿真与传感器服务");
            var url = await backend.StartAsync(folder, token);
            token.ThrowIfCancellationRequested();
            splash.UpdateStage(.84, "连接桌面实验台");
            await StartViewAsync(url, token);
            token.ThrowIfCancellationRequested();
            splash.UpdateStage(1, "工作台已就绪");
            await Task.Delay(150, token);
            splash.Visible = false;
            view.BringToFront();
            view.Focus();
            serving = true;
            if (options.IsTest)
            {
                var info = new { url = url.AbsoluteUri, pid = Environment.ProcessId,
                    hwnd = Handle.ToInt64(), debugPort = options.DebugPort, bundle = Path.GetFileName(folder) };
                File.WriteAllText(TestWindow + ".tmp", JsonSerializer.Serialize(info));
                File.Move(TestWindow + ".tmp", TestWindow, true);
            }
        }
        catch (OperationCanceledException) when (closing) { }
        catch (Exception ex)
        {
            options.WriteLog(ex.ToString());
            if (!closing)
            {
                BeginInvoke(() => ShowProblem(ex.Message, ex is WebView2RuntimeNotFoundException));
            }
        }
    }

    private async Task StartViewAsync(Uri url, CancellationToken token)
    {
        // A self-contained .NET launcher extracts WebView2Loader.dll with its
        // native runtime. Point the SDK at the actual extraction directory.
        var directories = (AppContext.GetData("NATIVE_DLL_SEARCH_DIRECTORIES") as string ?? "")
            .Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries);
        foreach (var directory in directories)
        {
            if (File.Exists(Path.Combine(directory, "WebView2Loader.dll")))
            {
                CoreWebView2Environment.SetLoaderDllFolderPath(directory);
                break;
            }
        }
        var config = new CoreWebView2EnvironmentOptions();
        if (options.DebugPort is int port)
            config.AdditionalBrowserArguments =
                $"--remote-debugging-address=127.0.0.1 --remote-debugging-port={port}";
        var env = await CoreWebView2Environment.CreateAsync(null, options.WebProfile, config);
        token.ThrowIfCancellationRequested();
        await view.EnsureCoreWebView2Async(env);
        token.ThrowIfCancellationRequested();
        var core = view.CoreWebView2;
        core.Settings.AreDevToolsEnabled = options.IsTest;
        core.Settings.IsStatusBarEnabled = false;
        core.Settings.IsZoomControlEnabled = true;
        core.Settings.AreBrowserAcceleratorKeysEnabled = true;
        core.Settings.IsSwipeNavigationEnabled = false;
        core.Settings.IsPinchZoomEnabled = true;
        core.Settings.AreHostObjectsAllowed = false;
        // The native side accepts a single fixed operation from the local UI.
        // No filesystem paths or command lines are supplied by the page.
        core.WebMessageReceived += (_, e) =>
        {
            if (e.Source != url.AbsoluteUri || e.WebMessageAsJson != "\"installShortcut\"")
                return;
            try
            {
                Shortcut.Install(options);
                core.PostWebMessageAsString("desktop-ready");
            }
            catch (Exception ex)
            {
                options.WriteLog(ex.ToString());
                core.PostWebMessageAsString("desktop-error");
            }
        };

        core.NavigationStarting += (_, e) =>
        {
            if (!Uri.TryCreate(e.Uri, UriKind.Absolute, out var target) || target.Authority != url.Authority
                || target.Scheme != url.Scheme)
            {
                e.Cancel = true;
                if (e.IsUserInitiated)
                    OpenExternal(e.Uri);
            }
        };
        core.NewWindowRequested += (_, e) =>
        {
            e.Handled = true;
            if (e.IsUserInitiated)
                OpenExternal(e.Uri);
        };
        if (options.IsTest)
        {
            string downloads = Path.Combine(options.Root, "downloads");
            Directory.CreateDirectory(downloads);
            core.Profile.DefaultDownloadFolderPath = downloads;
            core.DownloadStarting += (_, e) =>
            {
                e.ResultFilePath = Path.Combine(downloads, Path.GetFileName(e.ResultFilePath));
                e.Handled = true;
            };
        }

        var firstLoad = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        void Loaded(object? sender, CoreWebView2NavigationCompletedEventArgs e)
        {
            if (e.IsSuccess && e.HttpStatusCode is >= 200 and < 400)
                firstLoad.TrySetResult();
            else
                firstLoad.TrySetException(new IOException($"界面载入失败 · HTTP {e.HttpStatusCode} · {e.WebErrorStatus}"));
        }
        core.NavigationCompleted += Loaded;
        try
        {
            core.Navigate(url.AbsoluteUri);
            await firstLoad.Task.WaitAsync(TimeSpan.FromSeconds(45), token);
        }
        finally { core.NavigationCompleted -= Loaded; }
    }

    private void OpenExternal(string url)
    {
        if (options.IsTest || !Uri.TryCreate(url, UriKind.Absolute, out var target) ||
            target.Scheme is not ("https" or "http"))
            return;
        try { Process.Start(new ProcessStartInfo(target.AbsoluteUri) { UseShellExecute = true }); }
        catch (System.ComponentModel.Win32Exception error) { options.WriteLog(error.Message); }
    }

    private void ShowProblem(string message, bool needsRuntime = false)
    {
        if (closing)
            return;
        Environment.ExitCode = 1;
        if (!options.IsTest)
        {
            if (needsRuntime)
            {
                if (MessageBox.Show(this, "此电脑缺少 Microsoft Edge WebView2 Evergreen Runtime。打开微软下载页？",
                    Text, MessageBoxButtons.YesNo, MessageBoxIcon.Information) == DialogResult.Yes)
                    OpenExternal("https://developer.microsoft.com/microsoft-edge/webview2/#download");
            }
            else
                MessageBox.Show(this, message + Environment.NewLine + options.Log, Text,
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
        Close();
    }

    private async void OnClose(object? sender, FormClosingEventArgs e)
    {
        if (canClose)
            return;
        e.Cancel = true;
        if (closing)
            return;
        closing = true;
        monitor.Stop();
        stop.Cancel();
        splash.Visible = true;
        splash.BringToFront();
        splash.UpdateStage(1, "正在结束采集与本机仿真");
        await Task.Yield();
        try
        {
            if (startup is not null)
                await startup;
            // Close the live telemetry socket before aiohttp waits for all
            // active clients. The owner form remains responsive meanwhile.
            view.Dispose();
            await backend.StopAsync();
            if (options.IsTest)
                File.Delete(TestWindow);
        }
        catch (Exception error) { options.WriteLog(error.ToString()); }
        finally
        {
            backend.Dispose();
            canClose = true;
            Close();
        }
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            monitor.Dispose();
            stop.Dispose();
            backend.Dispose();
        }
        base.Dispose(disposing);
    }
}
