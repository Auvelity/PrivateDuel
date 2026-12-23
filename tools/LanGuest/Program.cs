// Portable launcher. Index stable songs and a temporary copy of the guest's local lazer catalog.
using System.Diagnostics;
using System.IO.Compression;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.Data.Sqlite;

Console.OutputEncoding = Encoding.UTF8;
var root = Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, ".."));
var profile = Path.Combine(root, "preview");
var game = Path.Combine(root, "game");
bool linux = OperatingSystem.IsLinux();
var dotnet = Path.Combine(root, "runtime", linux ? "dotnet" : "dotnet.exe");
var python = linux ? Environment.GetEnvironmentVariable("PRIVATE_DUEL_PYTHON") ?? "/usr/bin/python3"
                   : Path.Combine(root, "python", "python.exe");
var catalog = Path.Combine(root, "catalog", "Catalog.dll");
var index = Path.Combine(profile, "mania.zip");
var location = Path.Combine(profile, "files-location.txt");
var setupCache = args.Contains("--prepare-only") ? Environment.GetEnvironmentVariable("PRIVATE_DUEL_INSTALL_CACHE") : null;
Environment.SetEnvironmentVariable("PRIVATE_DUEL_INSTALL_CACHE", null);
Environment.SetEnvironmentVariable("REALM_DISABLE_ANALYTICS", "1");
Environment.SetEnvironmentVariable("DOTNET_ROOT", Path.GetDirectoryName(dotnet));
Environment.SetEnvironmentVariable("OSU_PUBLIC_TOKEN", null);
foreach (string name in Environment.GetEnvironmentVariables().Keys)
    if (name.StartsWith("DUEL_", StringComparison.OrdinalIgnoreCase)) Environment.SetEnvironmentVariable(name, null);
try
{
    Directory.CreateDirectory(profile);
    bool prepare = args.Contains("--prepare-only");
    bool settingsOnly = args.Contains("--settings-only");
    bool import = settingsOnly || args.Contains("--import-settings");
    int folderIndex = Array.IndexOf(args, "--lazer-dir");
    if (folderIndex >= 0 && (folderIndex + 1 >= args.Length || args[folderIndex + 1].StartsWith("--")))
        throw new InvalidDataException("--lazer-dir 后需填写正式版 lazer 数据目录。");
    string source = folderIndex < 0 ? LazerLocation.Find(profile)
        : Path.TrimEndingDirectorySeparator(Path.GetFullPath(args[folderIndex + 1]));
    if (folderIndex >= 0 && File.Exists(source) && Path.GetFileName(source) == "client.realm")
        source = Path.GetDirectoryName(source)!;
    if (args.Contains("--check"))
    {
        Console.WriteLine($"lazer 数据目录  {source}");
        Console.WriteLine($"曲库  {(LazerLocation.HasLibrary(source) ? "已找到" : "未找到，可用 --lazer-dir 指定")}");
        Console.WriteLine($"已建索引  {File.Exists(index)}");
        Console.WriteLine($"Python  {python}");
        return 0;
    }
    if (linux && folderIndex >= 0 && !LazerLocation.HasLibrary(source) && !settingsOnly)
        throw new InvalidDataException("指定的 lazer 数据目录需要有 client.realm、online.db 和 files。");
    if (import && !LazerLocation.HasSettings(source))
        throw new InvalidDataException("未找到正式版配置。请选择含 client.realm 和 game.ini 的 lazer 数据文件夹。");
    if (settingsOnly)
    {
        await RunCatalog("--settings", source, profile);
        return 0;
    }
    if (prepare)
    {
        Console.WriteLine("正在核对运行依赖 …");
        await ResolveDependency();
        Console.WriteLine("正在检查 stable 和 lazer 曲库 …");
    }
    bool haveStable = await ReadStable();
    string db = Path.Combine(source, "client.realm");
    bool haveLazer = LazerLocation.HasLibrary(source);
    bool changed = folderIndex >= 0 && File.Exists(location) &&
        !File.ReadAllText(location).Trim().Equals(Path.Combine(source, "files"), linux ? StringComparison.Ordinal : StringComparison.OrdinalIgnoreCase);
    if ((haveLazer || !haveStable || args.Contains("--reindex")) &&
        (!File.Exists(index) || !File.Exists(location) || args.Contains("--reindex") || changed))
    {
        Console.WriteLine("首次准备时请先关闭正式版 lazer。只读取本机谱面，设置和账号保持独立。");
        if (!prepare && (args.Contains("--reindex") || !haveLazer) && (!linux || folderIndex < 0 && !Console.IsInputRedirected))
        {
            Console.WriteLine($"默认位置   {db}");
            Console.WriteLine(haveStable && !haveLazer
                ? "可输入自己的 lazer 数据文件夹或 client.realm 的完整路径。直接回车只使用 stable 曲库。"
                : "输入自己的 lazer 数据文件夹或 client.realm 的完整路径，直接回车使用默认位置。");
            string path = (Console.ReadLine() ?? "").Trim().Trim('"', '\'');
            if (linux && path.StartsWith("~/", StringComparison.Ordinal))
                path = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), path[2..]);
            if (path.Length > 0) db = Path.GetFullPath(Directory.Exists(path) ? Path.Combine(path, "client.realm") : path);
            source = Path.GetDirectoryName(db)!;
        }
        try { if (File.Exists(db) || !haveStable && !prepare) await Index(db, haveStable); }
        catch (Exception) when (haveStable && (!linux || folderIndex < 0)) { Console.WriteLine("暂时无法读取 lazer，本次仍可使用 stable 曲库。"); }
        catch (InvalidDataException e) when (prepare && !linux) { Console.WriteLine($"曲库待准备。{e.Message}"); }
    }

    if (import)
    {
        Console.WriteLine("正在复制正式版的本地设置和当前皮肤 …");
        await RunCatalog("--settings", source, profile);
    }
    if (prepare)
    {
        if (!File.Exists(index) && !haveStable)
        {
            if (linux) throw new InvalidDataException("未检测到可用曲库，请用 ./PrivateDuel.sh --lazer-dir 路径 指定。");
            Console.WriteLine("曲库待准备。请先安装 mania 谱面，随后使用 Reindex.cmd。");
        }
        return 0;
    }
    await ResolveDependency();
    Environment.SetEnvironmentVariable("DUEL_PREVIEW", profile);
    Environment.SetEnvironmentVariable("DUEL_GUEST", "1");
    Environment.SetEnvironmentVariable("DUEL_GHOST_TOOL", Path.Combine(root, "duel_worker.py"));
    Environment.SetEnvironmentVariable("DUEL_GHOST_PYTHON", python);
    Console.WriteLine("正在启动 Private Duel。进入「真人匹配」，直接创建房间或粘贴朋友的房间码加入。");
    var client = new ProcessStartInfo(linux ? dotnet : Path.Combine(game, "osu!.exe")) { WorkingDirectory = game, UseShellExecute = false };
    if (linux) client.ArgumentList.Add(Path.Combine(game, "osu!.dll"));
    client.ArgumentList.Add("--debug-client-id=4");
    using var started = Process.Start(client) ?? throw new InvalidOperationException("启动客户端失败。");
    if (linux)
    {
        await started.WaitForExitAsync();
        if (started.ExitCode != 0)
            Console.Error.WriteLine($"客户端退出码 {started.ExitCode}，日志目录 {Path.Combine(profile, "profile", "logs")}");
        return started.ExitCode;
    }
    if (started.WaitForExit(10000) && started.ExitCode != 0)
        throw new InvalidOperationException($"客户端在启动时退出 (0x{started.ExitCode:X8})。请核查 {Path.Combine(profile, "profile", "logs")} 中最新的 runtime.log。如没有新日志，请检查 Windows 应用程序事件记录。");
    return 0;
}
catch (Exception e)
{
    Console.Error.WriteLine(e.Message);
    return 1;
}

async Task<bool> ReadStable()
{
    try
    {
        var info = new ProcessStartInfo(python) { WorkingDirectory = root, UseShellExecute = false };
        foreach (string arg in new[] { "-X", "utf8", Path.Combine(root, "tools", "stable_library.py"), profile })
            info.ArgumentList.Add(arg);
        if (args.Contains("--reindex")) info.ArgumentList.Add("--reindex");
        using var worker = Process.Start(info)!;
        await worker.WaitForExitAsync();
        if (worker.ExitCode == 0) return true;
        string cached = Path.Combine(profile, "stable-index.json");
        if (!File.Exists(cached)) return false;
        using var data = JsonDocument.Parse(File.ReadAllBytes(cached));
        return data.RootElement.GetProperty("maps").GetArrayLength() > 0 &&
               Directory.Exists(data.RootElement.GetProperty("songs").GetString());
    }
    catch (Exception) { return false; }
}

async Task Index(string db, bool haveStable)
{
    string data = Path.GetDirectoryName(db)!;
    var online = Path.Combine(data, "online.db");
    if (!File.Exists(db) || !File.Exists(online) || !Directory.Exists(Path.Combine(data, "files")))
        throw new InvalidDataException("所选数据目录需要有 client.realm、online.db 和 files 文件夹。");
    var scratch = Directory.CreateTempSubdirectory("duel-guest-index-");
    string temporary = Path.Combine(profile, $"index-{Guid.NewGuid():N}.zip");
    try
    {
        var all = Path.Combine(scratch.FullName, "all.jsonl");
        var chosen = Path.Combine(scratch.FullName, "chosen.jsonl");
        var ids = Path.Combine(scratch.FullName, "ids.txt");
        await RunCatalog(db, all);
        using var connection = new SqliteConnection(new SqliteConnectionStringBuilder
            { DataSource = online, Mode = SqliteOpenMode.ReadOnly, Pooling = false }.ToString());
        connection.Open();
        using var cmd = connection.CreateCommand();
        cmd.CommandText = @"SELECT b.approved, s.submit_date, s.approved_date
            FROM osu_beatmaps b LEFT JOIN osu_beatmapsets s ON s.beatmapset_id=b.beatmapset_id
            WHERE b.beatmap_id=$id AND b.beatmapset_id=$set AND lower(b.checksum) = lower($hash)";
        cmd.Parameters.Add("$id", SqliteType.Integer);
        cmd.Parameters.Add("$set", SqliteType.Integer);
        cmd.Parameters.Add("$hash", SqliteType.Text);
        cmd.Prepare();
        var rows = new Dictionary<int, JsonObject>();
        foreach (string line in File.ReadLines(all))
        {
            var row = JsonNode.Parse(line)!.AsObject();
            var cs = row["cs"]!.GetValue<double>();
            if (row["mode"]!.GetValue<int>() != 3 || cs is < 1 or > 10 || (int)cs != cs) continue;
            row["keys"] = (int)cs;
            int id = row["id"]!.GetValue<int>();
            cmd.Parameters["$id"].Value = id;
            cmd.Parameters["$set"].Value = row["set"]!.GetValue<int>();
            cmd.Parameters["$hash"].Value = row["checksum"]!.GetValue<string>();
            using var read = cmd.ExecuteReader();
            row["status"] = read.Read() ? read.GetInt32(0) : (row["localStatus"]?.GetValue<int>() == -2 ? -2 : 0);
            if (read.HasRows)
            {
                if (!read.IsDBNull(1)) row["submitted"] = read.GetString(1);
                if (!read.IsDBNull(2)) row["rankedDate"] = read.GetString(2);
            }
            rows[id] = row;
        }
        var playable = rows.Values.Where(r => r["keys"]!.GetValue<int>() is 4 or 6 or 7 &&
                                             r["status"]!.GetValue<int>() is 1 or 4 or -2 or 0).ToList();
        if (!haveStable &&
            !playable.GroupBy(r => r["keys"]!.GetValue<int>()).Any(group => group.Count() >= 5))
            throw new InvalidDataException("请先在正式版安装 4K、6K 或 7K 原生 mania 谱面。同一键数至少需 5 张，真人匹配需 10 张。");
        Console.WriteLine($"已找到 {playable.Count} 张 4K、6K、7K 难度（含待分类谱面），正在建立本机索引 …");
        File.WriteAllLines(ids, rows.Keys.Select(i => i.ToString()));
        await RunCatalog(db, chosen, ids, temporary, "--index");
        var added = File.ReadLines(chosen).Select(line => JsonNode.Parse(line)!["id"]!.GetValue<int>()).ToHashSet();
        using (var archive = ZipFile.Open(temporary, ZipArchiveMode.Update))
        using (var output = archive.CreateEntry("maps.json", CompressionLevel.Fastest).Open())
            JsonSerializer.Serialize(output, rows.Where(p => added.Contains(p.Key)).Select(p => p.Value).ToArray());
        File.Move(temporary, index, true);
        File.WriteAllText(location, Path.Combine(data, "files"));
    }
    finally
    {
        if (File.Exists(temporary)) File.Delete(temporary);
        if (scratch.Parent?.FullName == Path.TrimEndingDirectorySeparator(Path.GetFullPath(Path.GetTempPath())) &&
            scratch.Name.StartsWith("duel-guest-index-", StringComparison.Ordinal) && scratch.LinkTarget == null)
            scratch.Delete(true);
    }
}

async Task RunCatalog(params string[] files)
{
    var info = new ProcessStartInfo(dotnet) { UseShellExecute = false, WorkingDirectory = Path.GetDirectoryName(catalog)! };
    info.ArgumentList.Add(catalog);
    foreach (string value in files) info.ArgumentList.Add(value);
    using var worker = Process.Start(info)!;
    await worker.WaitForExitAsync();
    if (worker.ExitCode != 0) throw new InvalidDataException(files[0] == "--settings"
        ? "设置导入未完成，请退出两个客户端并检查正式版数据目录后重试。"
        : "建立索引失败，请先关闭正式版 lazer 并检查数据目录。");
}

async Task ResolveDependency()
{
    // Resolve the same pinned managed dependency as osu.Game.csproj, independently of osu!.exe's version.
    const string package = "ppy.osu.game.resources";
    const string version = "2026.1219.0";
    const string assembly = "osu.Game.Resources.dll";
    const string expected = "754dadf8bca748879a0e6e670070e77e60f42bddf397f7e6191bb7c35bd8389e";
    const string archiveHash = "b2af2c75f30dfc31cf7f966e2ff177e312209789e5b502c75bb14b4a0a757592";

    static bool IsExpected(string location, string hash)
    {
        if (!File.Exists(location)) return false;
        using var stream = File.OpenRead(location);
        return Convert.ToHexStringLower(SHA256.HashData(stream)) == hash;
    }

    string old = Path.Combine(game, assembly);
    if (IsExpected(old, expected)) return;
    string local = Path.Combine(root, "packages");
    string reference = Path.Combine(package, version, "lib", "net8.0", assembly);
    // A local developer may already have restored this exact package. Copy only the pinned dependency
    // and never retain a probing path to the source workspace in a standalone installation.
    if (setupCache != null && Path.IsPathFullyQualified(setupCache) && !IsExpected(Path.Combine(local, reference), expected))
    {
        string cached = Path.Combine(setupCache, reference);
        if (IsExpected(cached, expected))
        {
            string dest = Path.Combine(local, reference);
            Directory.CreateDirectory(Path.GetDirectoryName(dest)!);
            File.Copy(cached, dest + ".pending", true);
            if (!IsExpected(dest + ".pending", expected)) throw new InvalidDataException("本机缓存依赖校验失败。");
            File.Move(dest + ".pending", dest, true);
            Console.WriteLine("已从本机开发缓存还原并校验资源依赖。");
        }
    }
    string? selected = new[]
    {
        local,
        Environment.GetEnvironmentVariable("NUGET_PACKAGES"),
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".nuget", "packages")
    }.FirstOrDefault(dir => !string.IsNullOrEmpty(dir) && Path.IsPathFullyQualified(dir) &&
                            IsExpected(Path.Combine(dir, reference), expected));

    // Existing development workspaces can point the .NET host at their already-restored package.
    string config = Path.Combine(game, "osu!.runtimeconfig.dev.json");
    if (selected == null && File.Exists(config))
    {
        try
        {
            var paths = JsonNode.Parse(File.ReadAllText(config))?["runtimeOptions"]?["additionalProbingPaths"]?.AsArray();
            selected = paths?.Select(v => v!.GetValue<string>()).FirstOrDefault(path =>
                Path.IsPathFullyQualified(path) && IsExpected(Path.Combine(path, reference), expected));
        }
        catch (JsonException) { }
    }
    if (selected == null)
    {
        Directory.CreateDirectory(local);
        string name = $"{package}.{version}.nupkg";
        string source = Path.Combine(local, name);
        if (!IsExpected(source, archiveHash))
        {
            Console.WriteLine($"需要 ppy.osu.Game.Resources {version}。首次启动从 NuGet 还原依赖，约 113 MiB，无需选择旧版 osu!.exe。");
            Console.WriteLine($"如果网络受限，也可将对应的官方 NuGet 包放到 {source} 后重开。");
            using var http = new HttpClient { Timeout = TimeSpan.FromMinutes(8) };
            string pending = source + ".pending";
            using (var download = await http.GetAsync($"https://api.nuget.org/v3-flatcontainer/{package}/{version}/{name}", HttpCompletionOption.ResponseHeadersRead))
            {
                download.EnsureSuccessStatusCode();
                if (download.Content.Headers.ContentLength > 128000000) throw new InvalidDataException("依赖大小异常。");
                using var timeout = new CancellationTokenSource(TimeSpan.FromMinutes(8));
                await using var destination = new FileStream(pending, FileMode.Create, FileAccess.Write, FileShare.None);
                await using var stream = await download.Content.ReadAsStreamAsync(timeout.Token);
                var buffer = new byte[81920];
                int last = -1;
                while (true)
                {
                    int read = await stream.ReadAsync(buffer, timeout.Token);
                    if (read == 0) break;
                    if (destination.Position + read > 128000000) throw new InvalidDataException("依赖大小异常。");
                    await destination.WriteAsync(buffer.AsMemory(0, read), timeout.Token);
                    int mib = (int)(destination.Position / 1048576);
                    if (mib / 4 != last)
                    {
                        last = mib / 4;
                        Console.WriteLine($"资源下载   {mib} / 约 113 MiB");
                    }
                }
            }
            if (!IsExpected(pending, archiveHash)) throw new InvalidDataException("NuGet 依赖校验失败，请检查网络后重开。");
            File.Move(pending, source, true);
        }
        using var nuget = ZipFile.OpenRead(source);
        string dll = Path.Combine(local, reference);
        Directory.CreateDirectory(Path.GetDirectoryName(dll)!);
        var entry = nuget.GetEntry("lib/net8.0/" + assembly) ?? throw new InvalidDataException("依赖包内容不完整。");
        entry.ExtractToFile(dll + ".pending", true);
        if (!IsExpected(dll + ".pending", expected)) throw new InvalidDataException("依赖版本不符。");
        File.Move(dll + ".pending", dll, true);
        selected = local;
    }
    foreach (string exe in new[] { "osu!", "ReplayIndex" })
    {
        var runtime = Path.Combine(game, exe + ".runtimeconfig.dev.json");
        string json = JsonSerializer.Serialize(new { runtimeOptions = new { additionalProbingPaths = new[] { selected } } });
        File.WriteAllText(runtime + ".pending", json);
        File.Move(runtime + ".pending", runtime, true);
    }
    if (File.Exists(old))
    {
        Console.WriteLine("已停用旧启动器缓存的版本不匹配的资源库。正式安装目录保持原样。");
        File.Move(old, old + $".{Guid.NewGuid():N}.backup");
    }
}
