using System;
using System.IO;

// Shared by the .NET Framework bootstrapper and the bundled .NET launcher.
internal static class LazerLocation
{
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
                    File.Exists(Path.Combine(files.Parent.FullName, "client.realm"))) return files.Parent.FullName;
            }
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
        catch (Exception) { /* A stale pointer must not prevent manual directory selection. */ }
        return normal;
    }
}
