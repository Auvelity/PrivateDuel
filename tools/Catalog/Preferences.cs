using Realms;
using System.Diagnostics;
using System.IO.Compression;
using System.Text;
using System.Text.Json;

// Only a selected set of local preferences crosses the official / private profile boundary.
internal static class Preferences
{
    private static readonly string[] gameKeys = (
        "VolumeInactive HitsoundVolume MenuVoice MenuMusic MenuTips AudioOffset AutomaticallyAdjustBeatmapOffset " +
        "MenuCursorSize GameplayCursorSize GameplayCursorDuringTouch AutoCursorSize MouseDisableButtons MouseDisableWheel " +
        "ConfineMouseMode TouchDisableGameplayTaps ShowFpsDisplay ShowStoryboard PreferNoVideo BeatmapSkins BeatmapColours " +
        "BeatmapHitsounds CursorRotation MenuParallax MenuParallaxScale Prefer24HourTime PositionalHitsoundsLevel " +
        "DimLevel BlurLevel LightenDuringBreaks HitLighting StarFountains HUDVisibilityMode ShowHealthDisplayWhenCantFail " +
        "FadePlayfieldWhenHealthLow KeyOverlay ReplaySettingsOverlay ReplayPlaybackControlsExpanded GameplayLeaderboard " +
        "AlwaysPlayFirstComboBreak FloatingComments ScoreDisplayMode IncreaseFirstObjectVisibility GameplayDisableWinKey " +
        "Scaling ScalingBackgroundDim ScalingSizeX ScalingSizeY ScalingPositionX ScalingPositionY UIScale UIHoldActivationDelay " +
        "ComboColourNormalisationAmount AlwaysRequireHoldingForPause").Split(' ');

    private static readonly string[] frameworkKeys = (
        "WindowedSize SizeFullscreen WindowMode FrameSync MinimiseOnFocusLossInFullscreen ConfineMouseMode " +
        "VolumeUniversal VolumeMusic VolumeEffect ShowUnicode Locale CursorSensitivity MapAbsoluteInputToWindow").Split(' ');

    private static Dictionary<string,string> Read(string path, IEnumerable<string> keys)
    {
        var settings = new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
        if (!File.Exists(path)) return settings;
        var allow = keys.ToHashSet(StringComparer.OrdinalIgnoreCase);
        foreach (string line in File.ReadLines(path))
        {
            int split = line.IndexOf('=');
            if (split < 1) continue;
            string key = line[..split].Trim();
            if (!allow.Contains(key)) continue;
            string value = line[(split+1)..].Trim();
            if (value.Length is > 0 and < 128 && value.All(c => char.IsAsciiLetterOrDigit(c) || c is '.' or '-' or '_' or ',' or ' '))
                settings[key] = value;
        }
        return settings;
    }

    private static void Merge(string profile, string pending, string name, Dictionary<string,string> imported)
    {
        string path = Path.Combine(profile, name);
        var lines = new List<string>();
        if (File.Exists(path))
        {
            foreach (string line in File.ReadLines(path))
            {
                int sep = line.IndexOf('=');
                if (sep > 0 && imported.ContainsKey(line[..sep].Trim())) continue;
                lines.Add(line);
            }
        }
        lines.AddRange(imported.Select(kv => $"{kv.Key} = {kv.Value}"));
        File.WriteAllLines(Path.Combine(pending,name), lines, new UTF8Encoding(false));
    }

    public static void Prepare(string sourceFolder, string target)
    {
        string source = Path.GetFullPath(sourceFolder);
        string preview = Path.GetFullPath(target);
        string profile = Path.Combine(preview, "profile");
        string dbPath = Path.Combine(source, "client.realm");
        if (!File.Exists(dbPath) || !File.Exists(Path.Combine(source, "game.ini")))
            throw new InvalidDataException("未找到正式版 client.realm 和 game.ini，请选择 lazer 数据目录。");
        if (Path.TrimEndingDirectorySeparator(source).Equals(profile, StringComparison.OrdinalIgnoreCase) ||
            Path.TrimEndingDirectorySeparator(source).Equals(preview, StringComparison.OrdinalIgnoreCase) ||
            File.Exists(Path.Combine(profile, "client.realm")) || File.Exists(Path.Combine(profile, "game.ini")) ||
            File.Exists(Path.Combine(profile, "storage.ini")) || new DirectoryInfo(preview).LinkTarget != null ||
            new DirectoryInfo(profile).LinkTarget != null)
            throw new InvalidDataException("请使用独立的 Private Duel 资料目录。");
        foreach (var process in Process.GetProcessesByName("osu!"))
        {
            using (process)
            {
                string? exe = null;
                try { exe = process.MainModule?.FileName; } catch (Exception) { }
                if (exe == null || Path.GetDirectoryName(exe)!.Equals(Path.Combine(Directory.GetParent(preview)!.FullName, "game"), StringComparison.OrdinalIgnoreCase)
                    || Path.GetFileName(Path.GetDirectoryName(exe))!.StartsWith("duel-",StringComparison.OrdinalIgnoreCase)
                       && Directory.GetParent(Path.GetDirectoryName(exe)!)!.FullName.Equals(Directory.GetParent(preview)!.FullName, StringComparison.OrdinalIgnoreCase)
                    || Path.GetFileName(Path.GetDirectoryName(exe))!.Equals("current",StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("请退出正式版 lazer 和要更新设置的 Private Duel，再重新导入。");
            }
        }
        var game = Read(Path.Combine(source, "game.ini"), gameKeys);
        string frameworkPath = Path.Combine(source, "framework.ini");
        if (!File.Exists(frameworkPath))
            frameworkPath = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "osu", "framework.ini");
        var framework = Read(frameworkPath, frameworkKeys);
        if (game.Count == 0) throw new InvalidDataException("正式版游戏配置为空，请先在 lazer 里保存设置。");
        Guid.TryParse(Read(Path.Combine(source, "game.ini"), ["Skin"]).GetValueOrDefault("Skin"), out var skin);
        Directory.CreateDirectory(profile);
        var snapshot = Directory.CreateTempSubdirectory("duel-preferences-");
        var session = Guid.NewGuid().ToString("N");
        string staged = Path.Combine(preview, ".settings-" + session);
        string backup = Path.Combine(preview, "settings-backups", DateTime.Now.ToString("yyyyMMdd-HHmmss") + "-" + session[..6]);
        Directory.CreateDirectory(staged);
        try
        {
            string copy = Path.Combine(snapshot.FullName, "settings.realm");
            File.Copy(dbPath, copy);
            var bindings = new List<object>();
            var mania = new Dictionary<string,string>();
            bool custom = false;
            string skinName = "";
            using (var db = Realm.GetInstance(new RealmConfiguration(copy) { IsDynamic=true, IsReadOnly=true }))
            {
                foreach (dynamic entry in db.DynamicApi.All("RulesetSetting"))
                {
                    if ((string?)entry.RulesetName != "mania" || (int?)entry.Variant != 0) continue;
                    string key = entry.Key;
                    if (key is "ScrollSpeed" or "ScrollDirection" or "TimingBasedNoteColouring")
                        mania[key] = (string)entry.Value;
                }
                foreach (dynamic entry in db.DynamicApi.All("KeyBinding"))
                {
                    if ((string?)entry.RulesetName != "mania") continue;
                    int variant = (int?)entry.Variant ?? -1;
                    int action = (int)entry.Action;
                    string combination = (string)entry.KeyCombination;
                    if (variant is not (4 or 6 or 7) || action < 0 || action >= variant || combination.Length > 128) continue;
                    bindings.Add(new { variant, action, combination });
                }
                foreach (dynamic entry in db.DynamicApi.All("Skin"))
                {
                    if ((Guid)entry.ID != skin || entry.DeletePending) continue;
                    custom = true;
                    skinName = (string)entry.Name;
                    try { WriteSkin((object)entry, Path.Combine(source,"files"), Path.Combine(staged, "lazer.osk")); }
                    catch (Exception ex) when (ex is IOException or InvalidDataException or UnauthorizedAccessException)
                    {
                        File.Delete(Path.Combine(staged, "lazer.osk"));
                        Console.WriteLine("皮肤源文件不完整，本次仅导入其他偏好。");
                    }
                    break;
                }
            }
            if (bindings.Count > 128) throw new InvalidDataException("键位数量异常，已取消导入。");
            File.WriteAllText(Path.Combine(staged, "settings.json"),
                JsonSerializer.Serialize(new { version = 1, skin, skinName, custom, mania, bindings, session, backupName = Path.GetFileName(backup) }));
            Merge(profile, staged, "game.dev.ini", game);
            Merge(profile, staged, "framework.ini", framework);
            string pending = Path.Combine(preview, "pending-settings");
            if (new DirectoryInfo(pending).LinkTarget != null || new DirectoryInfo(Path.GetDirectoryName(backup)!).LinkTarget != null)
                throw new InvalidDataException("请检查测试版配置目录。");
            string[] names = ["game.dev.ini", "framework.ini"];
            Directory.CreateDirectory(backup);
            var installed = new List<string>();
            try
            {
                foreach (string name in names)
                {
                    string path = Path.Combine(profile,name);
                    if (new FileInfo(path).LinkTarget != null) throw new InvalidDataException("请检查测试版配置文件。");
                    if (File.Exists(path)) File.Copy(path, Path.Combine(backup,name));
                    File.Move(Path.Combine(staged,name),path,true);
                    installed.Add(name);
                }
                if (Directory.Exists(pending)) Directory.Move(pending, Path.Combine(backup,"pending-settings"));
                Directory.Move(staged, pending);
            }
            catch
            {
                foreach (string name in installed)
                {
                    string before = Path.Combine(backup,name);
                    if (File.Exists(before)) File.Copy(before,Path.Combine(profile,name),true);
                    else File.Delete(Path.Combine(profile,name));
                }
                if (!Directory.Exists(pending) && Directory.Exists(Path.Combine(backup,"pending-settings")))
                    Directory.Move(Path.Combine(backup,"pending-settings"), pending);
                throw;
            }
            Console.WriteLine($"已导入 {game.Count+framework.Count} 项偏好。下次进入选牌页应用皮肤、流速和 {bindings.Count} 条 mania 键位。");
        }
        finally
        {
            if (snapshot.LinkTarget == null && snapshot.Name.StartsWith("duel-preferences-",StringComparison.Ordinal)
                && snapshot.Parent?.FullName == Path.TrimEndingDirectorySeparator(Path.GetFullPath(Path.GetTempPath()))) snapshot.Delete(true);
            if (Directory.Exists(staged) && new DirectoryInfo(staged).LinkTarget == null &&
                Path.GetDirectoryName(staged)==preview && Path.GetFileName(staged)==".settings-"+session) Directory.Delete(staged,true);
        }
    }

    private static void WriteSkin(dynamic entry, string files, string dest)
    {
        using var zip = ZipFile.Open(dest, ZipArchiveMode.Create);
        long size = 0;
        int count = 0;
        foreach (dynamic usage in entry.Files)
        {
            string path = ((string)usage.Filename).Replace('\\','/');
            string hash = usage.File.Hash;
            if (path.StartsWith('/') || path.Contains(':') || path.Split('/').Any(p => p is "." or ".." or "") ||
                hash.Length != 64 || !hash.All(Uri.IsHexDigit)) throw new InvalidDataException("正式版皮肤含无效路径。");
            string file = Path.Combine(files,hash[..1],hash[..2],hash);
            size += new FileInfo(file).Length;
            if (size > 1073741824 || ++count > 10000) throw new InvalidDataException("皮肤文件过大。");
            zip.CreateEntryFromFile(file,path,CompressionLevel.NoCompression);
        }
        if (count == 0) throw new InvalidDataException("正式版皮肤文件为空。");
    }
}
