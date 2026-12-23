using Realms;
using System.IO.Compression;
using System.Text.Json;
using System.Text.RegularExpressions;

if (args is ["--settings", var preferenceRoot, var preview])
{
    try
    {
        Console.OutputEncoding = System.Text.Encoding.UTF8;
        Preferences.Prepare(preferenceRoot, preview);
        return 0;
    }
    catch (Exception error)
    {
        Console.Error.WriteLine(error is InvalidDataException or FileNotFoundException
            ? error.Message : $"导入设置失败（{error.GetType().Name}），请先退出两个客户端并检查目录。");
        return 1;
    }
}

bool indexing = args.Length == 5 && args[4] == "--index";
if (args.Length != 2 && args.Length != 4 && !indexing)
{
    Console.Error.WriteLine("Catalog <closed lazer client.realm> <new output.jsonl> [<difficulty ids> <private staging directory> | <difficulty ids> <index.zip> --index]");
    return 2;
}

// Even read-only Realm can create lock files. Work on a disposable copy, never the live database.
var scratch = Directory.CreateTempSubdirectory("duel-catalog-");
string snapshot = Path.Combine(scratch.FullName, "maps.realm");
try
{
    File.Copy(args[0], snapshot);
    using var db = Realm.GetInstance(new RealmConfiguration(snapshot) { IsReadOnly = true, IsDynamic = true });
    var seen = new HashSet<int>();
    var wanted = args.Length >= 4 ? File.ReadLines(args[2]).Select(int.Parse).ToHashSet() : null;
    var exported = new HashSet<int>();
    using var index = indexing ? ZipFile.Open(args[3], ZipArchiveMode.Create) : null;
    if (wanted != null && index == null) Directory.CreateDirectory(args[3]);
    using var file = new FileStream(args[1], FileMode.CreateNew, FileAccess.Write);
    using var output = new StreamWriter(file);
    foreach (dynamic map in db.DynamicApi.All("Beatmap"))
    {
        int id = (int)map.OnlineID;
        if (wanted != null && !wanted.Contains(id)) continue;
        if (id <= 0 || map.BeatmapSet == null || map.BeatmapSet.DeletePending || map.Ruleset == null)
            continue;
        int set = (int)map.BeatmapSet.OnlineID;
        int mode = (int)map.Ruleset.OnlineID;
        string checksum = map.MD5Hash;
        if (set <= 0 || mode is < 0 or > 3 || !Regex.IsMatch(checksum, "^[0-9a-fA-F]{32}$") || !seen.Add(id))
            continue;
        dynamic meta = map.Metadata;
        if (wanted != null && exported.Add(set))
        {
            // Only local game data used by the selected charts, no user database or scores.
            string staging = Path.Combine(args[3], $"{set}.osz");
            var selected = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (dynamic chart in map.BeatmapSet.Beatmaps)
                if (wanted.Contains((int)chart.OnlineID)) selected.Add((string)chart.Hash);
            if (index != null || !File.Exists(staging))
            {
                using var zip = index == null ? ZipFile.Open(staging, ZipArchiveMode.Create) : null;
                var sources = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
                foreach (dynamic usage in map.BeatmapSet.Files)
                {
                    string path = ((string)usage.Filename).Replace('\\','/');
                    string hash = usage.File.Hash;
                    if (!Regex.IsMatch(hash, "^[0-9a-fA-F]{64}$") || path.StartsWith('/') || path.Contains(':') || path.Split('/').Any(x => x is "." or ".." or "")) continue;
                    if (Path.GetExtension(path).ToLowerInvariant() is not (".osu" or ".mp3" or ".ogg" or ".jpg" or ".png" or ".jpeg" or ".wav" or ".flac")) continue;
                    if (path.EndsWith(".osu", StringComparison.OrdinalIgnoreCase) && !selected.Contains(hash)) continue;
                    string source = Path.Combine(Path.GetDirectoryName(args[0])!, "files", hash[..1], hash[..2], hash);
                    if (index != null)
                        sources.TryAdd(path, hash);
                    else if (File.Exists(source))
                        zip!.CreateEntryFromFile(source, path, CompressionLevel.NoCompression);
                }
                if (index != null)
                {
                    // An index contains relative names and hashes, never song data or login details.
                    using var manifest = index.CreateEntry($"{set}.json", CompressionLevel.Fastest).Open();
                    JsonSerializer.Serialize(manifest, sources);
                }
            }
        }
        dynamic diff = map.Difficulty;
        // Realm retains some unranked statuses that aren't in lazer's online.db.
        int localStatus = 0;
        if (mode == 3)
        {
            try { localStatus = (int)map.Status; }
            catch (Microsoft.CSharp.RuntimeBinder.RuntimeBinderException) { }
        }
        var entry = new
        {
            id, set, mode, checksum, localStatus,
            hash = (string)map.Hash,
            stars = (double)map.StarRating,
            version = (string)map.DifficultyName,
            length = (double)map.Length,
            bpm = (double)map.BPM,
            played = indexing && map.LastPlayed != null,
            artistUnicode = (string?)meta.ArtistUnicode,
            artist = (string)meta.Artist, title = (string)meta.Title, author = (string)meta.Author.Username,
            cs = (double)diff.CircleSize, od = (double)diff.OverallDifficulty,
            ar = (double)diff.ApproachRate, hp = (double)diff.DrainRate
        };
        output.WriteLine(JsonSerializer.Serialize(entry));
    }
    Console.WriteLine($"Exported {seen.Count} difficulty records to {args[1]}.");
}
finally
{
    if (scratch.Parent?.FullName == Path.TrimEndingDirectorySeparator(Path.GetFullPath(Path.GetTempPath()))
        && scratch.Name.StartsWith("duel-catalog-", StringComparison.Ordinal) && scratch.LinkTarget == null)
        scratch.Delete(recursive: true);
}
return 0;
