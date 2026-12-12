using System.Security.Cryptography;
using System.Text;

namespace Mese.Desktop;

internal sealed record Options(string Root, bool IsTest, int? DebugPort)
{
    internal string Data => Path.Combine(Root, "data");
    internal string WebProfile => Path.Combine(Root, "webview");
    internal string Session => IsTest ? Root : Path.Combine(Root, "run");
    internal string Ready => Path.Combine(Session, "ready.json");
    internal string Lifetime => Path.Combine(Session, "lifetime");
    internal string Log => Path.Combine(Root, "launcher.log");

    internal static Options Read(string[] args)
    {
        string? qa = null;
        int? port = null;
        for (int i = 0; i < args.Length; i += 2)
        {
            if (i + 1 >= args.Length)
                throw new ArgumentException("参数缺少对应值。");
            string value = args[i + 1];
            switch (args[i])
            {
                case "--qa" when !string.IsNullOrWhiteSpace(value):
                    qa = Path.TrimEndingDirectorySeparator(Path.GetFullPath(value));
                    break;
                case "--debug-port" when int.TryParse(value, out var p) && p is >= 9000 and <= 9999:
                    port = p;
                    break;
                default:
                    throw new ArgumentException("测试启动参数为 --qa <目录> --debug-port 9xxx。");
            }
        }
        if (qa is null && port.HasValue)
            throw new ArgumentException("调试端口仅用于独立的 --qa 目录。");
        string root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                   "Mindspace", "MESE");
        if (string.Equals(root, qa, StringComparison.OrdinalIgnoreCase))
            throw new ArgumentException("请为测试选择独立的数据目录。");
        return new Options(qa ?? root, qa is not null, port);
    }

    internal void WriteLog(string line)
    {
        lock (this)
        {
            try
            {
                File.AppendAllText(Log, $"{DateTimeOffset.Now:O}  {line}{Environment.NewLine}");
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException)
            {
                System.Diagnostics.Debug.WriteLine(e);
            }
        }
    }
}

internal static class Program
{
    [STAThread]
    private static void Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        Options? settings = null;
        try
        {
            bool installOnly = args is ["--install"];
            settings = Options.Read(installOnly ? Array.Empty<string>() : args);
            Directory.CreateDirectory(settings.Session);
            if (installOnly)
            {
                Shortcut.Install(settings);
                settings.WriteLog("Desktop shortcut installed");
                return;
            }
            string id = Convert.ToHexString(SHA256.HashData(
                Encoding.UTF8.GetBytes(settings.Root.ToUpperInvariant())))[..24];
            using var wake = new EventWaitHandle(false, EventResetMode.AutoReset,
                @"Local\MESE-" + id, out var primary);
            if (!primary)
            {
                wake.Set();
                return;
            }
            using var app = new Shell(settings, wake);
            Application.Run(app);
        }
        catch (Exception ex)
        {
            Environment.ExitCode = 1;
            settings?.WriteLog(ex.ToString());
            if (settings?.IsTest != true)
                MessageBox.Show(ex.Message, "MESE Research", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}
