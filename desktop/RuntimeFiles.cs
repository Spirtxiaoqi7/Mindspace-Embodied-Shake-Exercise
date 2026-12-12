using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text.Json;

namespace Mese.Desktop;

internal static class RuntimeFiles
{
    internal static Stream Resource(string name) =>
        Assembly.GetExecutingAssembly().GetManifestResourceStream("MESE." + name)
            ?? throw new InvalidDataException("应用缺少内置文件。");

    private static bool Matches(string path, long length, string digest)
    {
        if (!File.Exists(path) || new FileInfo(path).Length != length)
            return false;
        using var installed = File.OpenRead(path);
        string actual = Convert.ToHexString(SHA256.HashData(installed));
        return digest.Equals(actual, StringComparison.OrdinalIgnoreCase);
    }

    // Install into a version-specific staging directory. A complete directory
    // appears atomically. An interrupted launch can reuse the verified files.
    internal static string Install(Options settings, IProgress<double> progress, CancellationToken token)
    {
        using var payload = Resource("Payload");
        string key = Convert.ToHexString(SHA256.HashData(payload)).ToLowerInvariant();
        payload.Position = 0;
        var folder = Path.GetFullPath(Path.Combine(settings.Root, "packages", key[..20]));
        using var zip = new ZipArchive(payload, ZipArchiveMode.Read);
        using var checks = zip.GetEntry("checksums.json")?.Open()
            ?? throw new InvalidDataException("内置文件校验表不存在。");
        var expected = JsonSerializer.Deserialize<Dictionary<string, string>>(checks)
            ?? throw new InvalidDataException("内置文件校验表无法读取。");

        bool fresh = !Directory.Exists(folder);
        string destination = fresh ? folder + ".installing" : folder;
        int completed = 0;
        var limits = new ParallelOptions
        {
            CancellationToken = token,
            MaxDegreeOfParallelism = Math.Min(6, Environment.ProcessorCount)
        };
        // A ZipArchive has a shared seek position. Each reader needs its own
        // stream into the same immutable manifest resource.
        Parallel.ForEach(expected, limits,
            () => new ZipArchive(Resource("Payload"), ZipArchiveMode.Read),
            (file, _, reader) =>
            {
                var (name, sha) = file;
                string path = Path.GetFullPath(Path.Combine(destination, name));
                if (!path.StartsWith(destination + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("安装文件路径有误。");
                ZipArchiveEntry entry = reader.GetEntry(name)
                    ?? throw new InvalidDataException("内置文件不完整。");
                if (!Matches(path, entry.Length, sha))
                    WriteEntry(entry, path, sha, fresh);
                var count = Interlocked.Increment(ref completed);
                if (count % 12 == 0)
                    progress.Report((double)count / expected.Count);
                return reader;
            }, reader => reader.Dispose());
        token.ThrowIfCancellationRequested();
        if (fresh)
            Directory.Move(destination, folder);
        progress.Report(1);
        return folder;
    }

    private static void WriteEntry(ZipArchiveEntry entry, string path, string expected, bool fresh)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        string target = fresh ? path : path + ".tmp";
        using var checksum = SHA256.Create();
        using (var input = entry.Open())
        using (var file = File.Create(target))
        using (var output = new CryptoStream(file, checksum, CryptoStreamMode.Write))
            input.CopyTo(output);
        if (!expected.Equals(Convert.ToHexString(checksum.Hash!), StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("内置文件校验失败，请重新下载 MESE。");
        if (!fresh)
            File.Move(target, path, true);
    }
}
