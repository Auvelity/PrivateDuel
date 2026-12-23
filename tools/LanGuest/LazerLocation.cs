using System;
using System.IO;

// Shared by the .NET Framework bootstrapper and the bundled .NET launcher.
internal static class LazerLocation
{
    internal static bool HasLibrary(string path)
    {
        return !String.IsNullOrEmpty(path) && File.Exists(Path.Combine(path, "client.realm")) &&
            File.Exists(Path.Combine(path, "online.db")) && Directory.Exists(Path.Combine(path, "files"));
    }

    internal static string Relocated(string normal)
    {
        try
        {
            string config = Path.Combine(normal, "storage.ini");
            if (File.Exists(config))
            {
                foreach (string line in File.ReadLines(config))
                {
                    int i = line.IndexOf('=');
                    if (i < 1 || !line.Substring(0, i).Trim().Equals("FullPath", StringComparison.OrdinalIgnoreCase)) continue;
                    string path = line.Substring(i + 1).Trim().Trim('"');
                    if (Path.IsPathRooted(path) && File.Exists(Path.Combine(path, "client.realm"))) return Path.GetFullPath(path);
                }
            }
        }
        catch (Exception) { }
        return normal;
    }

    internal static bool HasSettings(string path)
    {
        return !String.IsNullOrEmpty(path) && File.Exists(Path.Combine(path, "client.realm")) && File.Exists(Path.Combine(path, "game.ini"));
    }

    internal static string Find(string preview)
    {
        string normal = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "osu");
        try
        {
            string saved = Path.Combine(preview, "files-location.txt");
            if (File.Exists(saved))
            {
                var files = new DirectoryInfo(File.ReadAllText(saved).Trim());
                if (files.Name.Equals("files", StringComparison.OrdinalIgnoreCase) && files.Parent != null &&
                    HasLibrary(files.Parent.FullName)) return files.Parent.FullName;
            }
        }
        catch (Exception) { /* A stale pointer must not prevent manual directory selection. */ }
#if NET10_0_OR_GREATER
        if (OperatingSystem.IsLinux())
        {
            string home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            string flatpak = Path.Combine(home, ".var", "app", "sh.ppy.osu");
            string xdg = Environment.GetEnvironmentVariable("XDG_DATA_HOME") ?? "";
            string data = Path.IsPathFullyQualified(xdg) ? xdg : Path.Combine(home, ".local", "share");
            foreach (string candidate in new[] {
                Path.Combine(data, "osu"), Path.Combine(home, ".local", "share", "osu"),
                normal, Path.Combine(home, ".config", "osu"),
                Path.Combine(flatpak, "data", "osu"), Path.Combine(flatpak, "config", "osu"),
                Path.Combine(flatpak, ".local", "share", "osu"), Path.Combine(home, ".osu") })
            {
                string path = Relocated(candidate);
                if (HasLibrary(path)) return path;
                if (HasLibrary(candidate)) return candidate;
            }
            return Path.Combine(data, "osu");
        }
#endif
        return Relocated(normal);
    }
}
