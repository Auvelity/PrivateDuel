// Windows bootstrapper. The private app runtime is extracted before any .NET 10 tools run.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Windows;

[assembly: System.Runtime.Versioning.TargetFramework(".NETFramework,Version=v4.8")]

internal static class Program
{
    private const string marker = ".private-duel-install";
    private const string signature = "PrivateDuel-Installer-1";
    internal static readonly string LocationFile = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "PrivateDuel", "install-path.txt");

    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Length != 0)
        {
            // CI can inspect a new scratch copy. Never run a client, create shortcuts or change a profile here.
            if (args.Length != 2 || args[0] != "--extract-check" || Directory.Exists(args[1]) || File.Exists(args[1])) return 2;
            try { Extract(Path.GetFullPath(args[1]), delegate(int percent, string message) { }); return 0; }
            catch (Exception) { return 1; }
        }
        return new Application().Run(new InstallWindow());
    }

    internal static string DefaultDestination()
    {
        string normal = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "PrivateDuel");
        try
        {
            if (File.Exists(LocationFile))
            {
                string previous = File.ReadAllText(LocationFile).Trim();
                if (Path.IsPathRooted(previous) && Installed(previous)) return previous;
            }
            if (Installed(normal) || new DriveInfo(Path.GetPathRoot(normal)).AvailableFreeSpace >= 3L * 1024 * 1024 * 1024)
                return normal;
            var alternative = DriveInfo.GetDrives().Where(d => d.DriveType == DriveType.Fixed && d.IsReady &&
                d.AvailableFreeSpace >= 3L * 1024 * 1024 * 1024).OrderByDescending(d => d.AvailableFreeSpace).FirstOrDefault();
            if (alternative != null) return Path.Combine(alternative.RootDirectory.FullName, "Games", "PrivateDuel");
        }
        catch (Exception) { }
        return normal;
    }

    internal static bool Installed(string root)
    {
        string path = Path.Combine(root, marker);
        return File.Exists(path) && new FileInfo(path).Length < 100 && File.ReadAllText(path) == signature;
    }

    internal static string LocalFolder(string value, bool source)
    {
        value = Environment.ExpandEnvironmentVariables(value.Trim().Trim('"')).Replace('/', '\\');
        if (source && value.Length == 0) return "";
        if (value.Length < 3 || !Char.IsLetter(value[0]) || value[1] != ':' || value[2] != '\\' ||
            value.Substring(3).IndexOfAny(new[] { '"', ':', '*', '?', '|', '<', '>' }) >= 0)
            throw new IOException(source ? "请输入完整的 lazer 数据目录，或清空此栏。" : "请输入带盘符的完整安装路径。");
        string path = Path.GetFullPath(value);
        string drive = Path.GetPathRoot(path);
        if (path.TrimEnd('\\').Length == 2)
        {
            if (!source) return Path.Combine(drive, "PrivateDuel");
            throw new IOException("请选择含 client.realm 的数据目录。");
        }
        path = path.TrimEnd('\\');
        if (source && (Path.GetFileName(path).Equals("client.realm", StringComparison.OrdinalIgnoreCase) ||
                       Path.GetFileName(path).Equals("game.ini", StringComparison.OrdinalIgnoreCase)))
            path = Path.GetDirectoryName(path);
        if (source && !File.Exists(Path.Combine(path, "client.realm")))
            throw new IOException("此处没有 client.realm，请选择正式版数据目录，或清空此栏。");
        if (!source && path.Length > 130) throw new IOException("安装路径过长，请选择较短的本地路径。");
        if (!source && !Directory.Exists(drive)) throw new IOException("找不到该磁盘，请检查安装路径。");
        if (!source && File.Exists(path)) throw new IOException("安装位置需要是文件夹。");
        return path;
    }

    internal static void CheckFolders(string root, string source)
    {
        if (source.Length > 0 && (root + "\\").StartsWith(source.TrimEnd('\\') + "\\", StringComparison.OrdinalIgnoreCase))
            throw new IOException("请在正式版数据目录之外安装。");
        if (Directory.Exists(root) && !Installed(root) && Directory.EnumerateFileSystemEntries(root).Any())
            throw new IOException("此文件夹已有其他文件。请指定空文件夹或添加一个新子目录。");
    }

    private static void NoLinks(string path)
    {
        if ((Directory.Exists(path) || File.Exists(path)) && (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
            throw new IOException("安装位置包含目录链接，请换一个普通文件夹。");
    }

    private static string Under(string root, string relative)
    {
        if (Path.IsPathRooted(relative) || relative.Contains(':') || relative.Split('/', '\\').Any(
            p => p == "." || p == ".." || p.Length == 0 || p != p.TrimEnd(' ', '.'))) throw new InvalidDataException();
        string path = Path.GetFullPath(Path.Combine(root, relative));
        if (!path.StartsWith(root + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException();
        return path;
    }

    private static void Extract(string root, Action<int, string> progress)
    {
        root = Path.GetFullPath(root).TrimEnd('\\');
        if (root.Length < 4 || root.StartsWith(@"\\") || root.Length > 130) throw new IOException("请选择本地磁盘上较短的安装路径。");
        for (var d = new DirectoryInfo(root); d != null; d = d.Parent) NoLinks(d.FullName);
        bool existing = Installed(root);
        if (!existing && Directory.Exists(root) && Directory.EnumerateFileSystemEntries(root).Any())
            throw new IOException("所选目录已有其他文件。请选择空目录，保留原来的安装和资料。");
        if (existing)
        {
            NoLinks(Path.Combine(root, "preview"));
            NoLinks(Path.Combine(root, "packages"));
            NoLinks(Path.Combine(root, "preview", "profile"));
        }
        Directory.CreateDirectory(root);
        if (!existing)
            using (var file = new StreamWriter(new FileStream(Path.Combine(root, marker), FileMode.CreateNew, FileAccess.Write)))
                file.Write(signature);
        string stage = Under(root, ".setup-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(stage);
        bool keepBackup = false;
        try
        {
            progress(2, "校验客户端安装包 …");
            using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("PrivateDuel.zip"))
            {
                using (var hash = SHA256.Create())
                    if (BitConverter.ToString(hash.ComputeHash(stream)).Replace("-", "").ToLowerInvariant() != BuildInfo.Hash)
                        throw new InvalidDataException("安装包校验失败，请重新获取完整文件。");
                stream.Position = 0;
                using (var zip = new ZipArchive(stream, ZipArchiveMode.Read))
                {
                    var files = new List<string>();
                    int last = 0;
                    foreach (var entry in zip.Entries)
                    {
                        if (!entry.FullName.StartsWith("PrivateDuel/", StringComparison.Ordinal)) throw new InvalidDataException();
                        string rel = entry.FullName.Substring("PrivateDuel/".Length);
                        if (rel.StartsWith("preview/", StringComparison.OrdinalIgnoreCase) || rel.StartsWith("packages/", StringComparison.OrdinalIgnoreCase))
                            throw new InvalidDataException();
                        string target = Under(root, rel);
                        for (var d = new DirectoryInfo(Path.GetDirectoryName(target)); d != null && d.FullName.Length > root.Length; d = d.Parent)
                            NoLinks(d.FullName);
                        NoLinks(target);
                        string tmp = Under(stage, "new/" + rel);
                        Directory.CreateDirectory(Path.GetDirectoryName(tmp));
                        entry.ExtractToFile(tmp);
                        files.Add(rel);
                        int percent = 5 + files.Count * 47 / zip.Entries.Count;
                        if (percent != last) progress(last = percent, "解压客户端和运行环境 …");
                    }
                    progress(54, "正在安装客户端 …");
                    var changed = new Stack<string>();
                    try
                    {
                        foreach (string rel in files)
                        {
                            string target = Under(root, rel);
                            string tmp = Under(stage, "new/" + rel);
                            Directory.CreateDirectory(Path.GetDirectoryName(target));
                            if (File.Exists(target))
                            {
                                string backup = Under(stage, "old/" + rel);
                                Directory.CreateDirectory(Path.GetDirectoryName(backup));
                                File.Replace(tmp, target, backup);
                            }
                            else File.Move(tmp, target);
                            changed.Push(rel);
                        }
                    }
                    catch
                    {
                        keepBackup = true;
                        while (changed.Count > 0)
                        {
                            string rel = changed.Pop();
                            string target = Under(root, rel);
                            string backup = Under(stage, "old/" + rel);
                            if (File.Exists(backup)) File.Replace(backup, target, null);
                            else File.Delete(target);
                        }
                        keepBackup = false;
                        throw;
                    }
                }
            }
        }
        finally
        {
            var owner = new DirectoryInfo(stage);
            if (!keepBackup && owner.Exists && owner.Parent.FullName.Equals(root, StringComparison.OrdinalIgnoreCase) &&
                owner.Name.StartsWith(".setup-") && (owner.Attributes & FileAttributes.ReparsePoint) == 0)
                owner.Delete(true);
        }
    }

    private static string Prepare(string root, string source, bool import, Action<int, string> progress)
    {
        var info = new ProcessStartInfo(Path.Combine(root, "runtime", "dotnet.exe"))
        {
            Arguments = "\"launcher\\LanGuest.dll\" --prepare-only" + (import ? " --import-settings" : "") +
                (source.Length == 0 ? "" : " --lazer-dir \"" + source.TrimEnd('\\') + "\""),
            WorkingDirectory = root, CreateNoWindow = true, WindowStyle = ProcessWindowStyle.Hidden,
            UseShellExecute = false, RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
        };
        info.EnvironmentVariables["DOTNET_ROOT"] = info.EnvironmentVariables["DOTNET_ROOT_X64"] = Path.Combine(root, "runtime");
        info.EnvironmentVariables["PYTHONUTF8"] = "1";
        info.EnvironmentVariables.Remove("PRIVATE_DUEL_INSTALL_CACHE");
        string home = DevelopmentHome();
        if (home != null && Directory.Exists(Path.Combine(home, "nuget")))
            info.EnvironmentVariables["PRIVATE_DUEL_INSTALL_CACHE"] = Path.Combine(home, "nuget");
        string warning = "";
        using (Process helper = Process.Start(info))
        {
            helper.StandardInput.Close();
            var error = helper.StandardError.ReadToEndAsync();
            string line;
            int percent = 60;
            while ((line = helper.StandardOutput.ReadLine()) != null)
            {
                if (String.IsNullOrWhiteSpace(line)) continue;
                if (line.StartsWith("Exported ")) continue;
                if (line.Contains("NuGet")) { progress(62, "正在从 NuGet 还原并校验资源依赖（约 113 MiB）…"); continue; }
                if (line.StartsWith("资源下载")) percent = Math.Min(71, Math.Max(percent, 62) + 1);
                if (line.Contains("检查 stable")) percent = 72;
                if (line.Contains("正在建立")) percent = 82;
                if (line.Contains("复制正式版")) percent = 91;
                if (line.Contains("曲库待准备") || line.Contains("皮肤源文件") || line.Contains("暂时无法读取 lazer")) warning = line;
                progress(percent, line);
            }
            helper.WaitForExit();
            if (helper.ExitCode != 0)
            {
                string message = error.Result.Trim();
                if (percent < 72) message = "未能还原运行依赖，请检查 NuGet 连接后重试。\r\n" + message;
                throw new IOException(message.Length == 0 ? "准备失败，请关闭正式版 lazer 后重试。" : message);
            }
        }
        return warning;
    }

    // Optional local development resources. No source machine paths are compiled into setup.
    internal static string DevelopmentHome()
    {
        try
        {
            var here = new FileInfo(Assembly.GetExecutingAssembly().Location).Directory;
            var pointer = new FileInfo(Path.Combine(here.FullName, "work.txt"));
            if (here.Name == ".local" && here.Parent != null && File.Exists(Path.Combine(here.Parent.FullName, "duel.py")) &&
                pointer.Exists && pointer.Length < 1024)
            {
                string path = File.ReadAllText(pointer.FullName).Trim();
                if (path.Length >= 3 && Char.IsLetter(path[0]) && path[1] == ':' && path[2] == '\\' &&
                    new DriveInfo(path.Substring(0, 3)).DriveType == DriveType.Fixed && Directory.Exists(path)) return path;
            }
        }
        catch (Exception) { }
        return null;
    }

    private static void Shortcut(string path, string root, string command)
    {
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        dynamic link = shell.CreateShortcut(path);
        string target = Path.Combine(root, command);
        if (File.Exists(path) && !String.Equals((string)link.TargetPath, target, StringComparison.OrdinalIgnoreCase))
        {
            var alternate = Path.Combine(Path.GetDirectoryName(path), Path.GetFileNameWithoutExtension(path) + " (安装版).lnk");
            link = shell.CreateShortcut(alternate);
            if (File.Exists(alternate) && !String.Equals((string)link.TargetPath, target, StringComparison.OrdinalIgnoreCase))
                throw new IOException("快捷方式已存在。");
        }
        link.TargetPath = target;
        link.WorkingDirectory = root;
        link.IconLocation = Path.Combine(root, "game", "osu!.exe") + ",0";
        link.Save();
    }

    internal static string Install(string root, string source, bool import, bool desktop, Action<int, string> progress)
    {
        root = LocalFolder(root, false);
        source = LocalFolder(source, true);
        CheckFolders(root, source);
        if (import && !LazerLocation.HasSettings(source)) throw new IOException("请选择包含 game.ini 和 client.realm 的正式版数据目录。");
        foreach (var proc in Process.GetProcessesByName("osu!"))
        using (proc)
        {
            string exe;
            try { exe = proc.MainModule.FileName; } catch { continue; }
            if (exe.StartsWith(root + "\\", StringComparison.OrdinalIgnoreCase) ||
                (source.Length > 0 && Path.GetFileName(Path.GetDirectoryName(exe)).Equals("current", StringComparison.OrdinalIgnoreCase)))
                throw new IOException("请先退出正式版 lazer 和正在更新的 Private Duel。");
        }
        Extract(root, progress);
        string warning = Prepare(root, source, import, progress);
        progress(97, "创建当前用户的开始菜单快捷方式 …");
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(LocationFile));
            File.WriteAllText(LocationFile, root);
            string group = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Private Duel");
            Directory.CreateDirectory(group);
            Shortcut(Path.Combine(group, "Private Duel.lnk"), root, "Private Duel.cmd");
            Shortcut(Path.Combine(group, "重新导入 lazer 设置.lnk"), root, "Import lazer settings.cmd");
            if (desktop) Shortcut(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
                "Private Duel.lnk"), root, "Private Duel.cmd");
        }
        catch (Exception) { warning = "未能创建全部快捷方式，可从安装目录打开 Private Duel.cmd。"; }
        return warning;
    }
}
