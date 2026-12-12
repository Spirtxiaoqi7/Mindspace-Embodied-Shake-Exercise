using System.Security.Cryptography;

namespace Mese.Desktop;

// Keep the program in a versioned per-user directory. The working directory
// never hosts data or calibrations. Moving the original download is harmless.
internal static class Shortcut
{
    internal const string Title = "MESE 科研版";
    internal static string Install(Options settings)
    {
        string source = Environment.ProcessPath ?? throw new IOException("找不到当前启动器。");
        string desktop = settings.IsTest ? Path.Combine(settings.Root, "Desktop")
            : Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        string parent = settings.IsTest ? settings.Root
            : Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        if (string.IsNullOrWhiteSpace(desktop) || string.IsNullOrWhiteSpace(parent))
            throw new IOException("无法定位当前用户的桌面或应用目录。");
        Directory.CreateDirectory(desktop);
        string root = Path.Combine(parent, "Programs", "Mindspace", "MESE");
        string linkPath = Path.Combine(desktop, Title + ".lnk");
        Type shellType = Type.GetTypeFromProgID("WScript.Shell", true)!;
        dynamic shell = Activator.CreateInstance(shellType)!;
        dynamic link = shell.CreateShortcut(linkPath);
        if (File.Exists(linkPath) && !((string)link.TargetPath).StartsWith(
            root + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
            throw new IOException("桌面已有同名的其他快捷方式，未覆盖。");

        string hash = Digest(source);
        string version = typeof(Shortcut).Assembly.GetName().Version!.ToString(3);
        string folder = Path.Combine(root, $"v{version}-{hash[..8]}");
        Directory.CreateDirectory(folder);
        string target = Path.Combine(folder, "MESE.exe");
        if (!File.Exists(target))
        {
            string temp = Path.Combine(folder, Path.GetRandomFileName());
            try
            {
                File.Copy(source, temp);
                if (Digest(temp) != hash) throw new IOException("复制后校验失败。");
                File.Move(temp, target);
            }
            finally { File.Delete(temp); }
        }
        else if (Digest(target) != hash)
            throw new IOException("已安装文件与当前版本不符。");
        link.TargetPath = target;
        link.WorkingDirectory = folder;
        link.Arguments = "";
        link.IconLocation = target + ",0";
        link.Description = "启动 MESE 科研版 · 本机仿真服务与桌面实验台";
        link.WindowStyle = 1;
        link.Save();
        if (!File.Exists(linkPath)) throw new IOException("未能创建桌面快捷方式。");
        return linkPath;
    }

    private static string Digest(string path)
    {
        using var stream = File.OpenRead(path);
        return Convert.ToHexString(SHA256.HashData(stream)).ToLowerInvariant();
    }
}
