// Offline replay reader. No Player, screen, physical input, recording or submission.
using System.IO.Compression;
using System.Diagnostics;
using System.Security.Cryptography;
using System.Text.Json;
using osu.Framework.Allocation;
using osu.Framework.Graphics;
using osu.Framework.Graphics.Containers;
using osu.Framework.Platform;
using osu.Framework.Logging;
using osu.Framework.Timing;
using osu.Game;
using osu.Game.Beatmaps;
using osu.Game.Configuration;
using osu.Game.Rulesets;
using osu.Game.Rulesets.Mania;
using osu.Game.Rulesets.Objects;
using osu.Game.Rulesets.Scoring;
using osu.Game.Rulesets.UI;
using osu.Game.Scoring;
using osu.Game.Scoring.Legacy;
using osu.Game.Screens.Play;
using osu.Game.Skinning;

if (args.Length < 2) throw new ArgumentException("ReplayIndex <preview directory> <challenge.json> [map ID]");
string root = Path.GetFullPath(args[0]);
string output = Path.Combine(root, "replay-scores-v2");
Directory.CreateDirectory(output);
var deck = JsonDocument.Parse(File.ReadAllBytes(args[1])).RootElement;
string filePointer = Path.Combine(root, "files-location.txt");
var files = File.Exists(filePointer) ? File.ReadAllText(filePointer).Trim() : "";
var maps = new Dictionary<int, JsonElement>();
string? songs = null;
string stableIndex = Path.Combine(root, "stable-index.json");
if (File.Exists(stableIndex))
{
    var doc = JsonDocument.Parse(File.ReadAllBytes(stableIndex)).RootElement;
    songs = doc.GetProperty("songs").GetString();
    foreach (var m in doc.GetProperty("maps").EnumerateArray())
        maps[m.GetProperty("id").GetInt32()] = m;
}
var archive = Path.Combine(root, File.Exists(Path.Combine(root, "mania.zip")) ? "mania.zip" : "library.zip");
if (File.Exists(archive) && Directory.Exists(files))
{
    using var zip = ZipFile.OpenRead(archive);
    using var index = zip.GetEntry("maps.json")!.Open();
    foreach (var m in JsonDocument.Parse(index).RootElement.EnumerateArray())
        if (m.GetProperty("status").GetInt32() is 1 or 4) maps[m.GetProperty("id").GetInt32()] = m;
}
var queue = new Queue<Job>();
foreach (var card in deck.GetProperty("cards").EnumerateArray().Take(50))
{
    int id = card.GetProperty("score").GetProperty("beatmap_id").GetInt32();
    if (args.Length > 2 && id != int.Parse(args[2])) continue;
    if (!maps.TryGetValue(id, out var row) || row.GetProperty("status").GetInt32() is not (1 or 4) ||
        row.GetProperty("status").GetInt32() != card.GetProperty("status").GetInt32()) continue;
    int keys = row.TryGetProperty("keys", out var keyCount) ? keyCount.GetInt32() : 4;
    string mod = card.TryGetProperty("mod", out var modKey) ? modKey.GetString()! : "NM";
    if (keys != (card.TryGetProperty("keys", out var supplied) ? supplied.GetInt32() : 4) || keys is < 1 or > 10 ||
        mod is not ("NM" or "MR" or "HD" or "DT" or "HT")) continue;
    string hash = row.GetProperty("hash").GetString()!;
    string mapPath;
    bool stable = row.TryGetProperty("stableFile", out var stableFile);
    if (stable)
    {
        var name = stableFile.GetString();
        if (songs == null || !Path.IsPathFullyQualified(songs) || string.IsNullOrEmpty(name) ||
            name.Split('/') is not { Length: 2 } parts || parts.Any(p => p is "." or ".." or "" || p.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0)
            || !name.EndsWith(".osu", StringComparison.OrdinalIgnoreCase)) continue;
        mapPath = Path.Combine(songs, name);
    }
    else
    {
        if (hash.Length != 64 || !hash.All(Uri.IsHexDigit)) continue;
        mapPath = Path.Combine(files, hash[..1], hash[..2], hash);
    }
    string checksum = card.GetProperty("checksum").GetString()!;
    if (!File.Exists(mapPath) || row.GetProperty("checksum").GetString() != checksum) continue;
    byte[] replay = card.GetProperty("replay").GetBytesFromBase64();
    string digest = Convert.ToHexString(SHA256.HashData(replay)).ToLowerInvariant();
    if (digest != card.GetProperty("sha256").GetString() || replay.Length is < 48 or > 4194304 || replay[0] != 3) continue;
    string path = Path.Combine(output, digest+".json");
    int official = card.GetProperty("score").GetProperty("total_score").GetInt32();
    if (File.Exists(path))
    {
        try
        {
            using var stored = JsonDocument.Parse(File.ReadAllBytes(path));
            var rootElement = stored.RootElement;
            if (rootElement.GetProperty("version").GetInt32() == 2 && rootElement.GetProperty("id").GetInt32() == id &&
                (rootElement.TryGetProperty("keys",out var k) ? k.GetInt32() : 4) == keys &&
                (rootElement.TryGetProperty("mod",out var m) ? m.GetString() : "NM") == mod &&
                rootElement.GetProperty("checksum").GetString() == checksum && rootElement.GetProperty("official").GetInt32() == official &&
                rootElement.GetProperty("digest").GetString() == digest && rootElement.GetProperty("samples").GetArrayLength() > 1)
                continue;
        }
        catch (Exception e) when (e is JsonException or KeyNotFoundException or InvalidOperationException) { }
    }
    using var source = File.OpenRead(mapPath);
    if (stable ? !Convert.ToHexString(MD5.HashData(source)).Equals(checksum, StringComparison.OrdinalIgnoreCase)
               : !Convert.ToHexString(SHA256.HashData(source)).Equals(hash, StringComparison.OrdinalIgnoreCase)) continue;
    queue.Enqueue(new Job(id, checksum, mapPath, replay, path, official, keys, mod));
}
if (queue.Count == 0) return 0;
if (OperatingSystem.IsWindows())
{
    using var worker = Process.GetCurrentProcess();
    worker.PriorityClass = ProcessPriorityClass.Idle;
    long affinity = worker.ProcessorAffinity.ToInt64();
    worker.ProcessorAffinity = (nint)(affinity & -affinity);
}
Logger.Level = LogLevel.Error;
Environment.SetEnvironmentVariable("DUEL_PREVIEW", Path.Combine(root, "reader"));
Environment.SetEnvironmentVariable("REALM_DISABLE_ANALYTICS", "1");
using var host = new HeadlessGameHost("private-duel-replay-reader");
var reader = new ReplayReader(queue);
host.Run(reader);
return reader.Failed > 0 || queue.Count > 0 ? 1 : 0;

record Job(int Id, string Checksum, string Map, byte[] Replay, string Output, int Official, int Keys, string Mod);

sealed class Decoder(WorkingBeatmap map, string checksum) : LegacyScoreDecoder
{
    protected override Ruleset GetRuleset(int rulesetId) => rulesetId == 3 ? new ManiaRuleset() : throw new InvalidDataException();
    protected override WorkingBeatmap GetBeatmap(string md5Hash) =>
        checksum.Equals(md5Hash, StringComparison.OrdinalIgnoreCase) ? map : throw new InvalidDataException();
}

sealed partial class ReplayReader(Queue<Job> jobs) : OsuGameBase
{
    public int Failed { get; private set; }
    private ReplayAnalysis? current;
    private bool initialised;
    private DateTime started;
    protected override void Update()
    {
        base.Update();
        if (!initialised)
        {
            Audio.Volume.Value = 0;
            Audio.VolumeSample.Value = 0;
            Audio.VolumeTrack.Value = 0;
            LocalConfig.SetValue(OsuSetting.HitsoundVolume, 0d);
            Logger.Level = LogLevel.Error;
            initialised = true;
            return;
        }
        // The native frame-stability container spends at most 10 ms per update
        // advancing a replay. Give the machine time to idle between those passes.
        Thread.Sleep(4);
        if (current != null)
        {
            if (!current.Done && DateTime.UtcNow - started < TimeSpan.FromSeconds(240)) return;
            if (current.Done) current.Save();
            else
            {
                Console.WriteLine($"FAILED {current.Item.Id} incomplete replay, {current.Rows.Count} points");
                Failed++;
            }
            current.Expire();
            current = null;
            return;
        }
        if (!jobs.TryDequeue(out var job))
        {
            Exit();
            return;
        }
        try
        {
            started = DateTime.UtcNow;
            Console.WriteLine($"READING {job.Id}");
            current = new ReplayAnalysis(job);
            Add(current);
        }
        catch (Exception e)
        {
            Failed++;
            current = null;
            Console.WriteLine($"FAILED {job.Id} {e}");
        }
    }
}

sealed partial class ReplayAnalysis : Container
{
    public readonly Job Item;
    public readonly List<int[]> Rows = [];
    private readonly ManualClock source = new ManualClock { CurrentTime = -2000, IsRunning = true, Rate = 1 };
    private readonly double end;
    private bool started;
    public bool Done => processor.HasCompleted.Value && Rows.Count > 1;
    [Cached] private readonly DrawableRuleset drawable;
    [Cached] private readonly ScoreProcessor processor;
    [Cached] private readonly HealthProcessor health;
    [Cached] private readonly GameplayState state;
    private readonly Score score;

    public ReplayAnalysis(Job job)
    {
        Item = job;
        RelativeSizeAxes = Axes.Both;
        Clock = new FramedClock(source);
        var map = new FlatWorkingBeatmap(job.Map, job.Id);
        map.BeatmapInfo.MD5Hash = job.Checksum;
        score = new Decoder(map, job.Checksum).Parse(new MemoryStream(job.Replay, false));
        var ruleset = new ManiaRuleset();
        var mods = score.ScoreInfo.Mods;
        string[] active = mods.Where(m => m.Acronym != "CL").Select(m => m.Acronym).ToArray();
        if (score.Replay.Frames.Count < 2 || (job.Mod == "NM" ? active.Length != 0 : active.Length != 1 || active[0] != job.Mod)
            || map.BeatmapInfo.Difficulty.CircleSize != job.Keys)
            throw new InvalidDataException("The replay's mods or key count differ from the verified score.");
        var playable = map.GetPlayableBeatmap(ruleset.RulesetInfo, mods);
        end = playable.HitObjects.Max(h => h.GetEndTime()) + 2000;
        processor = ruleset.CreateScoreProcessor();
        processor.Mods.Value = mods;
        processor.ApplyBeatmap(playable);
        health = ruleset.CreateHealthProcessor(playable.HitObjects[0].StartTime);
        health.ApplyBeatmap(playable);
        state = new GameplayState(playable, ruleset, mods, score, processor, health);
        drawable = ruleset.CreateDrawableRulesetWith(playable, mods);
        drawable.Audio.Volume.Value = 0;
        drawable.FrameStableComponents.Children = new Drawable[] { processor, health };
        drawable.NewResult += r =>
        {
            if (!drawable.HasReplayLoaded.Value) throw new InvalidOperationException("Missing replay.");
            health.ApplyResult(r);
            processor.ApplyResult(r);
            state.ApplyResult(r);
            int t = (int)Math.Ceiling(drawable.FrameStableClock.CurrentTime);
            int[] sample = [t, checked((int)processor.TotalScore.Value), processor.Combo.Value, (int)Math.Round(processor.Accuracy.Value * 1_000_000)];
            if (Rows.Count > 0 && Rows[^1][0] == t) Rows[^1] = sample;
            else Rows.Add(sample);
        };
        Child = new RulesetSkinProvidingContainer(ruleset, playable, null) { Child = drawable };
    }

    protected override void LoadComplete()
    {
        base.LoadComplete();
        drawable.SetReplayScore(score);
        if (!drawable.HasReplayLoaded.Value) throw new InvalidDataException("Lazer did not attach the replay.");
    }

    protected override void Update()
    {
        base.Update();
        if (started) source.CurrentTime = end;
        started = true;
    }

    public void Save()
    {
        var last = Rows[^1];
        var final = new ScoreInfo();
        processor.PopulateScore(final);
        if (Rows.Zip(Rows.Skip(1)).Any(pair => pair.First[0] >= pair.Second[0]) ||
            final.TotalScore != last[1] || last[1] is <= 0 or > 1000000 || final.MaxCombo < Rows.Max(s => s[2]))
            throw new InvalidDataException("Inconsistent replay score.");
        var payload = new
        {
            version = 2, id = Item.Id, checksum = Item.Checksum, official = Item.Official, keys = Item.Keys, mod = Item.Mod,
            digest = Path.GetFileNameWithoutExtension(Item.Output),
            rank = final.Rank.ToString(), accuracy = final.Accuracy, maxCombo = final.MaxCombo,
            statistics = final.Statistics, maximumStatistics = final.MaximumStatistics, samples = Rows
        };
        var pending = Item.Output + ".pending";
        File.WriteAllBytes(pending, JsonSerializer.SerializeToUtf8Bytes(payload));
        File.Move(pending, Item.Output, true);
        Console.WriteLine($"SAVED {Item.Id} count={Rows.Count} t={last[0]} final={last[1]} official={Item.Official} combo={processor.HighestCombo.Value} acc={last[3]}");
    }
}
