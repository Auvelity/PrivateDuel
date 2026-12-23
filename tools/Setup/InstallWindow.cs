using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using Forms = System.Windows.Forms;

internal sealed class InstallWindow : Window
{
    private readonly Grid view;
    private readonly TextBox destination, source;
    private readonly TextBlock status, heading, hint, sourceHint;
    private readonly Button install;
    private readonly CheckBox import, desktop;
    private readonly ProgressBar bar;
    private readonly Brush neutral, error = Brushes.LightPink;
    private bool changing, busy, done, manualSource;
    private bool? preferImport;

    internal InstallWindow()
    {
        Title = "Private Duel  ·  安装";
        Background = new SolidColorBrush(Color.FromRgb(33, 23, 47));
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        var area = SystemParameters.WorkArea;
        MinWidth = Math.Min(506, area.Width - 20);
        Width = Math.Min(654, area.Width - 20);
        MinHeight = Math.Min(370, area.Height - 20);
        MaxHeight = Math.Max(MinHeight, area.Height - 18);
        SizeToContent = SizeToContent.Height;
        using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("InstallWindow.xaml"))
            Content = view = (Grid)XamlReader.Load(stream);
        var latin = TitleFont();
        Find<TextBlock>("Brand").FontFamily = Find<TextBlock>("Edition").FontFamily = latin;
        destination = Find<TextBox>("Destination");
        source = Find<TextBox>("LazerSource");
        heading = Find<TextBlock>("Heading");
        status = Find<TextBlock>("Status");
        hint = Find<TextBlock>("ImportHint");
        sourceHint = Find<TextBlock>("SourceHint");
        neutral = status.Foreground;
        import = Find<CheckBox>("Import");
        desktop = Find<CheckBox>("Desktop");
        bar = Find<ProgressBar>("Progress");
        install = Find<Button>("Install");
        destination.Text = Program.DefaultDestination();
        DetectSource();
        destination.TextChanged += delegate
        {
            if (changing) return;
            preferImport = null;
            UpdateOptions();
        };
        source.TextChanged += delegate
        {
            if (changing) return;
            manualSource = true;
            UpdateOptions();
        };
        destination.LostKeyboardFocus += delegate { if (!manualSource && !busy && !done) DetectSource(); };
        Find<Button>("BrowseTarget").Click += delegate { Browse(false); };
        Find<Button>("BrowseSource").Click += delegate { Browse(true); };
        Find<Button>("Detect").Click += delegate { DetectSource(); };
        import.Click += delegate { preferImport = import.IsChecked; };
        install.Click += delegate { StartInstallation(); };
        Closing += delegate(object sender, System.ComponentModel.CancelEventArgs e) { if (busy) e.Cancel = true; };
    }

    private T Find<T>(string name) where T : FrameworkElement { return (T)view.FindName(name); }

    private static FontFamily TitleFont()
    {
        // Use the same family as lazer when installed or present in the local source tree.
        // No proprietary font files are embedded or installed into Windows.
        try
        {
            string home = Program.DevelopmentHome();
            if (home != null)
            {
                string dir = Path.Combine(home, "osu-web", "resources", "fonts", "torus");
                if (File.Exists(Path.Combine(dir, "Torus-SemiBold.otf")))
                    return new FontFamily(new Uri(dir + "\\"), "./#Torus, Torus, Inter, Segoe UI");
            }
        }
        catch (Exception) { }
        return new FontFamily("Torus, Inter, Segoe UI");
    }

    private void DetectSource()
    {
        string path;
        try { path = Program.LocalFolder(destination.Text, false); }
        catch (Exception) { path = Program.DefaultDestination(); }
        string found = LazerLocation.Find(Path.Combine(path, "preview"));
        manualSource = false;
        changing = true;
        source.Text = File.Exists(Path.Combine(found, "client.realm")) ? found : "";
        changing = false;
        UpdateOptions();
    }

    private bool UpdateOptions()
    {
        if (busy || done) return false;
        sourceHint.Visibility = String.IsNullOrWhiteSpace(source.Text) ? Visibility.Visible : Visibility.Collapsed;
        try
        {
            string root = Program.LocalFolder(destination.Text, false);
            string from = Program.LocalFolder(source.Text, true);
            bool update = Program.Installed(root);
            Program.CheckFolders(root, from);
            bool existing = File.Exists(Path.Combine(root, "preview", "profile", "game.dev.ini"));
            import.IsEnabled = LazerLocation.HasSettings(from);
            import.IsChecked = import.IsEnabled && (preferImport ?? !existing);
            hint.Text = import.IsEnabled ? "包括流速、方向、音量、全局偏移和显示偏好。不会复制登录信息。" :
                "需要含 client.realm 和 game.ini 的数据目录。只有 stable 曲库也可以安装。";
            heading.Text = update ? "保留已有牌库和配置。重新导入设置前会自动备份。" : "请先退出正式版 lazer。安装完成后，可从开始菜单启动游戏。";
            install.Content = update ? "更新客户端" : "一键安装";
            install.IsEnabled = true;
            status.Foreground = neutral;
            status.Text = destination.Text.Trim().Trim('"').Length <= 3 ? "将安装到 " + root :
                "自动建立本机曲库索引。\n缺少运行资源时会下载约 113 MiB。";
            return true;
        }
        catch (Exception ex)
        {
            status.Foreground = error;
            status.Text = ex is IOException ? ex.Message : "请检查路径和文件夹访问权限。";
            install.IsEnabled = false;
            return false;
        }
    }

    private sealed class DialogOwner : Forms.IWin32Window
    {
        public IntPtr Handle { get; private set; }
        public DialogOwner(Window window) { Handle = new WindowInteropHelper(window).Handle; }
    }

    private void Browse(bool original)
    {
        using (var dialog = new Forms.FolderBrowserDialog())
        {
            dialog.Description = original ? "选择包含 client.realm 的正式版 lazer 数据文件夹" : "选择安装位置。选择已有文件的目录时，将使用 PrivateDuel 子目录。";
            dialog.ShowNewFolderButton = !original;
            try
            {
                string start = Program.LocalFolder(original ? source.Text : destination.Text, original);
                while (!String.IsNullOrEmpty(start) && !Directory.Exists(start)) start = Path.GetDirectoryName(start);
                if (!String.IsNullOrEmpty(start)) dialog.SelectedPath = start;
            }
            catch (Exception) { }
            try
            {
                if (dialog.ShowDialog(new DialogOwner(this)) != Forms.DialogResult.OK) return;
                string folder = Path.GetFullPath(dialog.SelectedPath);
                if (original)
                {
                    source.Text = Program.LocalFolder(folder, true);
                    manualSource = true;
                }
                else
                {
                    var chosen = new DirectoryInfo(folder);
                    if (chosen.Parent == null || (!Program.Installed(folder) &&
                        !chosen.Name.Equals("PrivateDuel", StringComparison.OrdinalIgnoreCase) &&
                        Directory.EnumerateFileSystemEntries(folder).Any()))
                        folder = Path.Combine(folder, "PrivateDuel");
                    destination.Text = folder;
                    if (!manualSource) DetectSource();
                }
                UpdateOptions();
            }
            catch (Exception ex) { MessageBox.Show(this, ex.Message, "Private Duel", MessageBoxButton.OK, MessageBoxImage.Warning); }
        }
    }

    private async void StartInstallation()
    {
        if (busy) return;
        if (done) { Close(); return; }
        if (!UpdateOptions()) return;
        string root = Program.LocalFolder(destination.Text, false);
        string from = Program.LocalFolder(source.Text, true);
        bool copy = import.IsChecked == true, shortcut = desktop.IsChecked == true;
        busy = changing = true;
        destination.Text = root;
        source.Text = from;
        changing = false;
        Find<StackPanel>("Options").IsEnabled = install.IsEnabled = false;
        install.Content = "正在准备 …";
        status.Foreground = neutral;
        try
        {
            string warning = await Task.Run(() => Program.Install(root, from, copy, shortcut, delegate(int p, string line)
            {
                Dispatcher.Invoke(new Action(delegate
                {
                    bar.Value = p;
                    status.Text = line;
                    install.Content = "安装中  " + p + "%";
                }));
            }));
            bar.Value = 100;
            done = true;
            install.Content = "完成";
            heading.Text = "安装完成。请从开始菜单或安装目录打开 Private Duel。";
            status.Foreground = warning.Length > 0 ? error : Brushes.LightSkyBlue;
            status.Text = warning.Length > 0 ? warning : copy ? "已保存设置。首次进入选牌页时，自动应用键位、流速和皮肤。" : "已准备好客户端，保留当前独立设置。";
        }
        catch (Exception ex)
        {
            status.Foreground = error;
            status.Text = "安装未完成。解决问题后可以重试。";
            MessageBox.Show(this, ex.Message, "Private Duel", MessageBoxButton.OK, MessageBoxImage.Warning);
            Find<StackPanel>("Options").IsEnabled = true;
            install.Content = "重试";
        }
        finally { busy = false; install.IsEnabled = true; }
    }
}
