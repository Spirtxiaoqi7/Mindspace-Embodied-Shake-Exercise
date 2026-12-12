using System.ComponentModel;
using System.Diagnostics;
using System.Text;
using System.Text.Json;
using Microsoft.Win32.SafeHandles;

namespace Mese.Desktop;

internal sealed class Backend(Options options) : IDisposable
{
    private Process? process;
    private SafeFileHandle? job;

    internal bool Stopped => process is { HasExited: true };

    internal async Task<Uri> StartAsync(string folder, CancellationToken token)
    {
        File.Delete(options.Ready);
        Directory.CreateDirectory(options.Data);
        File.WriteAllText(options.Lifetime, Environment.ProcessId.ToString());

        var info = new ProcessStartInfo(Path.Combine(folder, "runtime", "python.exe"))
        {
            WorkingDirectory = folder,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        foreach (var argument in new[] {
            "-X", "utf8", "-B", "-m", "mese", "--port", "0", "--data", options.Data,
            "--ready", options.Ready, "--lifetime", options.Lifetime, "--parent",
            Environment.ProcessId.ToString()
        })
            info.ArgumentList.Add(argument);
        if (options.IsTest)
            info.ArgumentList.Add("--no-probe");
        info.Environment.Remove("VIRTUAL_ENV");
        info.Environment.Remove("PYTHONPATH");
        info.Environment.Remove("PYTHONHOME");
        info.Environment["PATH"] = Path.Combine(folder, "runtime", "packages", "OpenGL", "DLLS")
                                   + Path.PathSeparator + info.Environment["PATH"];

        process = Process.Start(info) ?? throw new InvalidOperationException("无法启动仿真服务。");
        try { job = ProcessLifetime.Bind(process); }
        catch (Win32Exception error) { options.WriteLog("Job binding unavailable: " + error.Message); }
        process.ErrorDataReceived += Log;
        process.OutputDataReceived += Log;
        process.BeginErrorReadLine();
        process.BeginOutputReadLine();
        var elapsed = Stopwatch.StartNew();
        while (elapsed.Elapsed < TimeSpan.FromSeconds(60))
        {
            token.ThrowIfCancellationRequested();
            if (process.HasExited)
                throw new InvalidOperationException("仿真服务启动失败，详情见 launcher.log。");
            if (File.Exists(options.Ready))
            {
                using var ready = JsonDocument.Parse(await File.ReadAllBytesAsync(options.Ready, token));
                var entry = ready.RootElement;
                if (entry.GetProperty("pid").GetInt32() != process.Id ||
                    !Uri.TryCreate(entry.GetProperty("url").GetString(), UriKind.Absolute, out var url) ||
                    url.Scheme != "http" || url.Host != "127.0.0.1" || url.AbsolutePath != "/")
                    throw new InvalidDataException("本地服务返回的启动信息不匹配。");
                return url;
            }
            await Task.Delay(70, token);
        }
        throw new TimeoutException("本地仿真服务启动超过一分钟，详情见 launcher.log。");
    }

    private void Log(object sender, DataReceivedEventArgs entry)
    {
        if (entry.Data is not null)
            options.WriteLog(entry.Data);
    }

    internal async Task StopAsync()
    {
        DeleteMarker(options.Lifetime);
        if (process is not null && !process.HasExited)
        {
            using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(12));
            try { await process.WaitForExitAsync(timeout.Token); }
            catch (OperationCanceledException)
            {
                options.WriteLog("Backend shutdown timed out");
                if (!process.HasExited)
                    process.Kill(entireProcessTree: true);
                await process.WaitForExitAsync();
            }
        }
        if (process is not null)
            options.WriteLog($"Backend stopped · exit {process.ExitCode}");
        DeleteMarker(options.Ready);
    }

    private void DeleteMarker(string path)
    {
        try { File.Delete(path); }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            options.WriteLog(ex.Message);
        }
    }

    public void Dispose()
    {
        DeleteMarker(options.Lifetime);
        job?.Dispose();
        process?.Dispose();
    }
}
