using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net.Http;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Threading;
using System.Threading.Tasks;

namespace AstroHybrid.App.Avalonia.Services;

public sealed record UpdateAsset(string Name, string Url, long Size, string? Sha256);

public sealed record UpdateInfo(string Version, string Notes, UpdateAsset Asset);

public sealed record UpdateProgressSnapshot(double Fraction, string Message, bool IsError, bool Indeterminate);

/// <summary>
/// Mirrors AstroHybrid.App/Services/UpdateService.cs: read the repository's
/// releases, take the newest non-prerelease that carries a launcher package,
/// download it, verify the digest when GitHub publishes one, back up the current
/// binary and replace it.
///
/// The Windows launcher accepts any AstroHybrid .zip. On Linux the package must
/// also name Linux (or AstroDeck-runtime), because applying a Windows build here
/// would replace a working launcher with an executable that cannot run.
/// </summary>
public sealed class UpdateService
{
    private const string DefaultReleasesApi = "https://api.github.com/repos/touyoo0/Astro-Deck/releases";
    private static string ReleasesApi =>
        Environment.GetEnvironmentVariable("ASTRO_DECK_RELEASES_API") is { Length: > 0 } custom
            ? custom
            : DefaultReleasesApi;
    private const long MaxAssetBytes = 2L * 1024 * 1024 * 1024;

    /// <summary>Version compiled into this launcher; compared with the release tag.</summary>
    public static string LauncherVersion => typeof(UpdateService).Assembly.GetName().Version!.ToString(3);

    private static readonly HttpClient Http = CreateClient();

    internal static bool IsManagedByRecompLauncher() =>
        string.Equals(Environment.GetEnvironmentVariable("RECOMPLAUNCHER"), "1", StringComparison.Ordinal);

    private static HttpClient CreateClient()
    {
        // Linux release archives are 100+ MB; a 30-second total timeout aborts downloads on typical connections.
        // API metadata checks apply their own 30-second cancellation token.
        var client = new HttpClient { Timeout = TimeSpan.FromMinutes(10) };
        client.DefaultRequestHeaders.UserAgent.ParseAdd("AstroHybrid-Linux");
        client.DefaultRequestHeaders.Accept.ParseAdd("application/vnd.github+json");
        return client;
    }

    private sealed class Release
    {
        [JsonPropertyName("tag_name")] public string TagName { get; set; } = "";
        [JsonPropertyName("prerelease")] public bool Prerelease { get; set; }
        [JsonPropertyName("body")] public string? Body { get; set; }
        [JsonPropertyName("assets")] public List<Asset> Assets { get; set; } = new();
    }

    private sealed class Asset
    {
        [JsonPropertyName("name")] public string Name { get; set; } = "";
        [JsonPropertyName("browser_download_url")] public string Url { get; set; } = "";
        [JsonPropertyName("size")] public long Size { get; set; }
        [JsonPropertyName("digest")] public string? Digest { get; set; }
    }

    /// <summary>Newest applicable release, or null when this launcher is current.</summary>
    public async Task<UpdateInfo?> CheckAsync()
    {
        if (IsManagedByRecompLauncher())
        {
            return null;
        }

        using var cts = new CancellationTokenSource(TimeSpan.FromSeconds(30));
        var releases = await Http.GetFromJsonAsync<List<Release>>(ReleasesApi, cts.Token);
        if (releases is null)
        {
            return null;
        }

        foreach (var release in releases)
        {
            if (release.Prerelease)
            {
                continue;
            }

            var asset = FindLinuxAsset(release);
            if (asset is null)
            {
                continue;
            }

            var version = release.TagName.TrimStart('v', 'V');
            if (!IsNewer(version, LauncherVersion))
            {
                return null;
            }

            var sha = asset.Digest is { Length: > 7 } digest && digest.StartsWith("sha256:", StringComparison.OrdinalIgnoreCase)
                ? digest[7..]
                : null;

            return new UpdateInfo(
                release.TagName,
                release.Body ?? "",
                new UpdateAsset(asset.Name, asset.Url, asset.Size, sha));
        }

        return null;
    }

    /// <summary>
    /// The Windows launcher accepts "astrohybrid*.zip". Linux also requires the
    /// package name to say Linux, in .tar.gz or .zip form.
    /// </summary>
    private static Asset? FindLinuxAsset(Release release)
    {
        foreach (var asset in release.Assets)
        {
            var name = asset.Name.ToLowerInvariant();
            bool isAstroDeck = name.StartsWith("astrodeck-runtime-", StringComparison.Ordinal) &&
                               name.EndsWith(".tar.gz", StringComparison.Ordinal);
            bool isAstroHybridLinux = name.Contains("astrohybrid") && name.Contains("linux") &&
                                      (name.EndsWith(".zip", StringComparison.Ordinal) ||
                                       name.EndsWith(".tar.gz", StringComparison.Ordinal) ||
                                       name.EndsWith(".tgz", StringComparison.Ordinal));
            if (!isAstroDeck && !isAstroHybridLinux)
            {
                continue;
            }

            if (asset.Size > 0 && asset.Size < MaxAssetBytes)
            {
                return asset;
            }
        }

        return null;
    }

    /// <summary>
    /// Parse build/update.progress written atomically by update.sh:
    ///   "&lt;fraction 0..1 or -1&gt; &lt;message&gt;" or "error &lt;message&gt;".
    /// </summary>
    public static UpdateProgressSnapshot? ReadUpdateProgress(string rootDirectory)
    {
        var path = Path.Combine(rootDirectory, "build", "update.progress");
        if (!File.Exists(path))
        {
            return null;
        }
        try
        {
            var line = File.ReadAllText(path).Trim();
            if (line.Length == 0)
            {
                return null;
            }
            var space = line.IndexOf(' ');
            var token = space > 0 ? line[..space] : line;
            var msg = space > 0 ? line[(space + 1)..].Trim() : "";
            if (string.Equals(token, "error", StringComparison.OrdinalIgnoreCase))
            {
                return new UpdateProgressSnapshot(0, msg.Length > 0 ? msg : "Update failed", true, false);
            }
            if (double.TryParse(token, System.Globalization.NumberStyles.Float,
                    System.Globalization.CultureInfo.InvariantCulture, out var frac))
            {
                bool indeterminate = frac < 0;
                double clamped = indeterminate ? 0 : Math.Clamp(frac, 0, 1);
                return new UpdateProgressSnapshot(clamped, msg, false, indeterminate);
            }
            return new UpdateProgressSnapshot(0, line, false, true);
        }
        catch
        {
            return null;
        }
    }

    /// <summary>
    /// Run update.sh in rootDirectory while polling build/update.progress in real time.
    /// </summary>
    public static async Task<(bool Success, string Message)> RunUpdateScriptAsync(
        string rootDirectory,
        Action<UpdateProgressSnapshot>? onProgress = null,
        CancellationToken ct = default)
    {
        var script = Path.Combine(rootDirectory, "update.sh");
        if (!File.Exists(script))
        {
            return (false, "update.sh not found in installation directory");
        }

        var psi = new ProcessStartInfo("bash")
        {
            WorkingDirectory = rootDirectory,
            UseShellExecute = false,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            CreateNoWindow = true,
        };
        psi.ArgumentList.Add(script);
        using var proc = Process.Start(psi);
        if (proc is null)
        {
            return (false, "Could not launch update.sh");
        }

        var stderrTask = proc.StandardError.ReadToEndAsync(ct);
        var stdoutTask = proc.StandardOutput.ReadToEndAsync(ct);

        while (!proc.HasExited)
        {
            if (ReadUpdateProgress(rootDirectory) is { } snap)
            {
                onProgress?.Invoke(snap);
            }
            try { await Task.Delay(150, ct); } catch (OperationCanceledException) { break; }
        }

        await proc.WaitForExitAsync(ct);
        var stderr = (await stderrTask).Trim();
        _ = await stdoutTask;
        var finalSnap = ReadUpdateProgress(rootDirectory);
        if (finalSnap is not null)
        {
            onProgress?.Invoke(finalSnap);
        }
        if (proc.ExitCode == 0 && finalSnap is not { IsError: true })
        {
            return (true, finalSnap?.Message ?? "Update installed — restart Astro-Deck");
        }
        var errMsg = finalSnap is { IsError: true } ? finalSnap.Message :
                     stderr.Length > 0 ? stderr : $"update.sh exited with code {proc.ExitCode}";
        return (false, errMsg);
    }

    internal static bool IsNewer(string candidate, string current)
    {
        static int[] Parts(string value) => value
            .Split('-', '+')[0]
            .Split('.')
            .Select(part => int.TryParse(part, out var number) ? number : 0)
            .ToArray();

        var left = Parts(candidate);
        var right = Parts(current);
        for (var index = 0; index < Math.Max(left.Length, right.Length); index++)
        {
            var a = index < left.Length ? left[index] : 0;
            var b = index < right.Length ? right[index] : 0;
            if (a != b)
            {
                return a > b;
            }
        }

        return false;
    }

    public async Task<bool> DownloadAndApplyAsync(UpdateInfo info, Action<double, string>? progress = null)
    {
        string? temporary = null;
        try
        {
            if (info.Asset.Size <= 0 || info.Asset.Size >= MaxAssetBytes)
                throw new InvalidDataException("Invalid update package size");

            // Use a private directory for each attempt, including concurrent launcher instances.
            temporary = Directory.CreateTempSubdirectory("astrohybrid-update-").FullName;
            var package = Path.Combine(temporary, "package");
            progress?.Invoke(0, "Starting download…");
            using (var response = await Http.GetAsync(info.Asset.Url, HttpCompletionOption.ResponseHeadersRead))
            {
                response.EnsureSuccessStatusCode();
                var total = response.Content.Headers.ContentLength ?? info.Asset.Size;
                if (total != info.Asset.Size)
                    throw new InvalidDataException("Update package size does not match release metadata");
                await using var source = await response.Content.ReadAsStreamAsync();
                await using var target = File.Create(package);

                var buffer = new byte[81920];
                long read = 0;
                int count;
                while ((count = await source.ReadAsync(buffer)) > 0)
                {
                    read += count;
                    if (read > total)
                        throw new InvalidDataException("Update package exceeded its advertised size");
                    await target.WriteAsync(buffer.AsMemory(0, count));
                    if (total > 0)
                    {
                        progress?.Invoke((double)read / total, $"Downloading… {read * 100 / total}%");
                    }
                }
                if (read != total)
                    throw new InvalidDataException("Incomplete update package");
            }

            if (info.Asset.Sha256 is { } expected)
            {
                progress?.Invoke(1, "Verifying…");
                await using var stream = File.OpenRead(package);
                var actual = Convert.ToHexString(await SHA256.HashDataAsync(stream));
                if (!actual.Equals(expected, StringComparison.OrdinalIgnoreCase))
                {
                    progress?.Invoke(0, "Download failed: checksum mismatch");
                    File.Delete(package);
                    return false;
                }
            }

            var extracted = Path.Combine(temporary, "extract");
            if (Directory.Exists(extracted))
            {
                Directory.Delete(extracted, true);
            }

            Directory.CreateDirectory(extracted);
            progress?.Invoke(1, "Extracting…");
            if (info.Asset.Name.EndsWith(".zip", StringComparison.OrdinalIgnoreCase))
            {
                ZipFile.ExtractToDirectory(package, extracted);
            }
            else
            {
                var tar = Process.Start(new ProcessStartInfo("tar")
                {
                    ArgumentList = { "-xzf", package, "-C", extracted },
                    UseShellExecute = false,
                    CreateNoWindow = true,
                });
                if (tar is null)
                {
                    progress?.Invoke(0, "Extracting failed: tar is missing");
                    return false;
                }

                await tar.WaitForExitAsync();
                if (tar.ExitCode != 0)
                {
                    progress?.Invoke(0, "Extracting failed");
                    return false;
                }
            }

            var launcher = Directory.GetFiles(extracted, "AstroHybrid", SearchOption.AllDirectories)
                .FirstOrDefault();
            if (launcher is null)
            {
                progress?.Invoke(0, "The package has no AstroHybrid executable");
                return false;
            }

            var current = Environment.ProcessPath;
            if (string.IsNullOrEmpty(current))
            {
                progress?.Invoke(0, "Cannot locate the running launcher");
                return false;
            }

            progress?.Invoke(1, "Installing…");
            var packageRoot = Path.GetDirectoryName(launcher);
            var installDir = Path.GetDirectoryName(current);
            if (!string.IsNullOrEmpty(packageRoot) && !string.IsNullOrEmpty(installDir))
            {
                ApplyPackageFiles(packageRoot, installDir, current);
            }
            ReplaceLauncher(launcher, current);

            progress?.Invoke(1, "Launcher update installed. Restart the launcher.");

            return true;
        }
        catch (Exception exception)
        {
            progress?.Invoke(0, $"Update failed: {exception.Message}");
            return false;
        }
        finally
        {
            if (temporary is not null)
            {
                try { Directory.Delete(temporary, true); }
                catch { /* Cleanup is best effort. */ }
            }
        }
    }

    internal static void ReplaceLauncher(string launcher, string current)
    {
        // Linux rejects opening an executing ELF for writing (ETXTBSY).
        // Stage both files beside the current binary, then rename on the same filesystem.
        // The running process keeps its old inode until it exits.
        var suffix = "." + Guid.NewGuid().ToString("N") + ".tmp";
        var staged = current + suffix;
        var backupStaged = current + ".bak" + suffix;
        try
        {
            File.Copy(launcher, staged);
            File.Copy(current, backupStaged);
            if (!OperatingSystem.IsWindows())
            {
                var mode = File.GetUnixFileMode(current);
                File.SetUnixFileMode(staged, mode);
                File.SetUnixFileMode(backupStaged, mode);
            }

            File.Move(backupStaged, current + ".bak", overwrite: true);
            File.Move(staged, current, overwrite: true);
        }
        finally
        {
            // Never overwrite the executing inode, even on an error.
            try { File.Delete(staged); } catch { }
            try { File.Delete(backupStaged); } catch { }
        }
    }

    internal static void ApplyPackageFiles(string packageRoot, string installDir, string currentLauncherPath)
    {
        var normalizedCurrent = Path.GetFullPath(currentLauncherPath);
        foreach (var sourceFile in Directory.EnumerateFiles(packageRoot, "*", SearchOption.AllDirectories))
        {
            var relative = Path.GetRelativePath(packageRoot, sourceFile);
            var destFile = Path.GetFullPath(Path.Combine(installDir, relative));
            if (string.Equals(destFile, normalizedCurrent, StringComparison.Ordinal))
            {
                continue;
            }

            var destDir = Path.GetDirectoryName(destFile);
            if (!string.IsNullOrEmpty(destDir))
            {
                Directory.CreateDirectory(destDir);
            }

            var staged = destFile + "." + Guid.NewGuid().ToString("N") + ".tmp";
            try
            {
                File.Copy(sourceFile, staged, overwrite: true);
                if (!OperatingSystem.IsWindows())
                {
                    File.SetUnixFileMode(staged, File.GetUnixFileMode(sourceFile));
                }
                File.Move(staged, destFile, overwrite: true);
            }
            finally
            {
                try { File.Delete(staged); } catch { }
            }
        }
    }
}
