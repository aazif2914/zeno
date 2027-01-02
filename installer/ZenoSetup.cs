using System;
using System.Diagnostics;
using System.Drawing;
using System.Threading;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Windows.Forms;
using Microsoft.Win32;

internal static class Setup
{
    private const string Version = "1.1.3";
    private const string UninstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\Zeno";
    private static readonly string Root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "Zeno");
    private static readonly string Shortcut = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Zeno.lnk");
    private static readonly string DesktopLink = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Zeno.lnk");

    [STAThread]
    private static int Main(string[] args)
    {
        bool verify = args.Length == 1 && args[0] == "--verify";
        try
        {
            if (verify)
            {
                string scratch = Path.Combine(Path.GetTempPath(), "zeno-setup-test-" + Guid.NewGuid().ToString("N"));
                try
                {
                    string pending = Path.Combine(scratch, "pending");
                    string target = Path.Combine(scratch, "versions", Version);
                    Directory.CreateDirectory(target);
                    File.WriteAllText(Path.Combine(target, "previous"), "test");
                    Extract(pending);
                    InstallVersion(pending, target, Path.Combine(scratch, "backup"));
                    if (!File.Exists(Path.Combine(target, "Zeno.exe")) || File.Exists(Path.Combine(target, "previous"))) return 1;
                    using (Stream maintenance = Resource("ZenoMaintenance.exe"))
                        if (maintenance.ReadByte() != 'M' || maintenance.ReadByte() != 'Z') return 1;
                }
                finally { if (Directory.Exists(scratch)) Directory.Delete(scratch, true); }
                return 0;
            }
            if (args.Length == 1 && args[0] == "--uninstall")
                return Uninstall();
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (SetupWindow wizard = new SetupWindow())
            {
                Application.Run(wizard);
                return wizard.ExitCode;
            }
        }
        catch (Exception error)
        {
            if (!verify) MessageBox.Show(error.Message, "Zeno Setup", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    private static string Install(bool desktop, Action<int> progress)
    {
            string versions = Path.Combine(Root, "versions");
            Directory.CreateDirectory(versions);
            if ((File.GetAttributes(versions) & FileAttributes.ReparsePoint) != 0)
                throw new IOException("The installation folder points outside Zeno.");
            string destination = Path.Combine(versions, Version);
            string pending = Path.Combine(versions, ".install-" + Guid.NewGuid().ToString("N"));
            string backup = Path.Combine(versions, ".old-" + Guid.NewGuid().ToString("N"));
            try
            {
                Extract(pending, progress);
                InstallVersion(pending, destination, backup);
            }
            finally
            {
                if (Directory.Exists(pending)) Directory.Delete(pending, true);
            }
            File.WriteAllText(Path.Combine(Root, "install.marker"), "Zeno");
            string maintenance = Path.Combine(Root, "ZenoMaintenance.exe");
            using (Stream data = Resource("ZenoMaintenance.exe"))
            using (FileStream file = File.Create(maintenance))
                data.CopyTo(file);
            string exe = Path.Combine(destination, "Zeno.exe");
            AddShortcut(Shortcut, exe);
            if (desktop) AddShortcut(DesktopLink, exe);
            else RemoveShortcut(DesktopLink);
            using (RegistryKey key = Registry.CurrentUser.CreateSubKey(UninstallKey))
            {
                key.SetValue("DisplayName", "Zeno");
                key.SetValue("DisplayVersion", Version);
                key.SetValue("Publisher", "Zeno");
                key.SetValue("InstallLocation", Root);
                key.SetValue("DisplayIcon", exe);
                key.SetValue("UninstallString", "\"" + maintenance + "\" --uninstall");
            }
            return exe;
    }

    internal static void InstallVersion(string pending, string destination, string backup)
    {
        bool hasBackup = Directory.Exists(destination);
        if (hasBackup)
        {
            try { Directory.Move(destination, backup); }
            catch (IOException error) { throw new IOException("Close Zeno before updating or reinstalling this version.", error); }
        }
        try
        {
            Directory.Move(pending, destination);
        }
        catch
        {
            if (hasBackup)
            {
                try { Directory.Move(backup, destination); }
                catch (Exception error)
                {
                    throw new IOException("Zeno could not restore the previous installation. Its files are still at " + backup, error);
                }
            }
            throw;
        }
        if (hasBackup)
        {
            try { Directory.Delete(backup, true); } catch { }
        }
    }

    private static Stream Resource(string name)
    {
        Stream resource = Assembly.GetExecutingAssembly().GetManifestResourceStream(name);
        if (resource == null) throw new IOException("Missing installer file: " + name);
        return resource;
    }

    private static void Extract(string destination, Action<int> progress = null)
    {
        Directory.CreateDirectory(destination);
        string prefix = Path.GetFullPath(destination) + Path.DirectorySeparatorChar;
        using (Stream payload = Resource("Zeno-Windows-x64.zip"))
        using (ZipArchive archive = new ZipArchive(payload, ZipArchiveMode.Read))
        {
            long total = 0, done = 0;
            int last = -1;
            foreach (ZipArchiveEntry item in archive.Entries) total += item.Length;
            foreach (ZipArchiveEntry entry in archive.Entries)
            {
                string fullName = entry.FullName.Replace('\\', '/');
                if (entry.Name.Length == 0 || fullName.EndsWith("/", StringComparison.Ordinal)) continue;
                if (!fullName.StartsWith("Zeno/", StringComparison.Ordinal))
                    throw new IOException("Unexpected installer archive layout.");
                string relative = fullName.Substring(5);
                if (relative.Contains(":")) throw new IOException("Unsafe archive entry.");
                string path = Path.GetFullPath(Path.Combine(destination, relative));
                if (!path.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                    throw new IOException("Archive entry leaves the installer folder.");
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                using (Stream input = entry.Open())
                using (FileStream output = new FileStream(path, FileMode.CreateNew))
                    input.CopyTo(output);
                done += entry.Length;
                int percent = (int)(done * 96 / Math.Max(1L, total));
                if (progress != null && percent != last) progress(last = percent);
            }
        }
        if (!File.Exists(Path.Combine(destination, "Zeno.exe")) ||
            !Directory.Exists(Path.Combine(destination, "_internal")))
            throw new IOException("The archive does not contain a complete Zeno installation.");
    }

    private static bool OwnShortcut(string path)
    {
        if (!File.Exists(path)) return false;
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        string target = shell.CreateShortcut(path).TargetPath;
        return !String.IsNullOrEmpty(target) &&
            Path.GetFullPath(target).StartsWith(Path.Combine(Root, "versions") + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase) &&
            String.Equals(Path.GetFileName(target), "Zeno.exe", StringComparison.OrdinalIgnoreCase);
    }

    private static void RemoveShortcut(string path)
    {
        if (OwnShortcut(path)) File.Delete(path);
    }

    private static void AddShortcut(string path, string exe)
    {
        if (File.Exists(path) && !OwnShortcut(path))
            throw new IOException("Another shortcut is already named Zeno. Rename it and retry: " + path);
        Directory.CreateDirectory(Path.GetDirectoryName(path));
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        dynamic shortcut = shell.CreateShortcut(path);
        shortcut.TargetPath = exe;
        shortcut.WorkingDirectory = Path.GetDirectoryName(exe);
        shortcut.Save();
    }

    private sealed class SetupWindow : Form
    {
        private readonly Label title = new Label(), status = new Label();
        private readonly Button next = new Button(), cancel = new Button();
        private readonly CheckBox desktop = new CheckBox(), launch = new CheckBox();
        private readonly ProgressBar bar = new ProgressBar();
        private bool busy;
        private string installed;
        internal int ExitCode;

        internal SetupWindow()
        {
            SuspendLayout();
            AutoScaleDimensions = new SizeF(96, 96);
            AutoScaleMode = AutoScaleMode.Dpi;
            Text = "Zeno Setup";
            FormBorderStyle = FormBorderStyle.FixedSingle;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            Font = new Font("Segoe UI", 10);
            ClientSize = new Size(534, 374);
            BackColor = Color.FromArgb(12, 17, 23);
            ForeColor = Color.WhiteSmoke;
            Color accent = Color.FromArgb(87, 238, 181);
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            bool update = File.Exists(Path.Combine(Root, "install.marker"));
            Controls.Add(new PictureBox { Image = Icon.ToBitmap(), SizeMode = PictureBoxSizeMode.Zoom,
                Bounds = new Rectangle(30, 26, 32, 32) });
            Controls.Add(new Label { Text = "Z E N O     /     WINDOWS   x64     " + Version, ForeColor = accent,
                Font = new Font("Segoe UI", 9, FontStyle.Bold), Bounds = new Rectangle(74, 33, 420, 24) });
            title.Text = update ? "Update Zeno" : "Install Zeno";
            title.Font = new Font("Segoe UI", 21, FontStyle.Bold);
            title.SetBounds(26, 71, 480, 46);
            status.Text = "Setup installs Zeno for your Windows account and keeps your existing memory, voice settings and API keys.";
            status.ForeColor = Color.FromArgb(192, 206, 216);
            status.SetBounds(30, 125, 474, 53);
            Controls.Add(new Label { Text = Root, AutoEllipsis = true, BackColor = Color.FromArgb(24, 33, 43),
                TextAlign = ContentAlignment.MiddleLeft, Padding = new Padding(10, 0, 6, 0), Bounds = new Rectangle(30, 182, 474, 39) });
            desktop.Text = "Create a desktop shortcut";
            desktop.Checked = !update || OwnShortcut(DesktopLink);
            desktop.SetBounds(31, 231, 350, 26);
            launch.Text = "Open Zeno when I finish";
            launch.Checked = true;
            launch.SetBounds(31, 260, 350, 26);
            bar.SetBounds(30, 239, 474, 12);
            bar.Visible = false;
            cancel.Text = "Cancel";
            cancel.FlatStyle = FlatStyle.Flat;
            cancel.FlatAppearance.BorderColor = Color.FromArgb(64, 82, 96);
            cancel.SetBounds(232, 306, 116, 40);
            cancel.Click += delegate { Close(); };
            next.Text = update ? "Update" : "Install";
            next.Font = new Font("Segoe UI", 10, FontStyle.Bold);
            next.FlatStyle = FlatStyle.Flat;
            next.FlatAppearance.BorderSize = 0;
            next.BackColor = accent;
            next.ForeColor = BackColor;
            next.SetBounds(360, 306, 144, 40);
            next.Click += ContinueSetup;
            Controls.AddRange(new Control[] { title, status, bar, desktop, launch, cancel, next });
            AcceptButton = next;
            CancelButton = cancel;
            FormClosing += delegate(object sender, FormClosingEventArgs e) { if (busy) e.Cancel = true; };
            ResumeLayout(true);
        }

        private void ContinueSetup(object sender, EventArgs args)
        {
            if (busy) return;
            if (installed != null)
            {
                if (launch.Checked)
                {
                    try { Process.Start(new ProcessStartInfo(installed) { WorkingDirectory = Path.GetDirectoryName(installed) }); }
                    catch (Exception ex) { MessageBox.Show(this, ex.Message, "Could not open Zeno"); return; }
                }
                Close();
                return;
            }
            bool createLink = desktop.Checked;
            busy = true;
            next.Enabled = cancel.Enabled = desktop.Visible = launch.Visible = false;
            bar.Visible = true;
            bar.Value = 0;
            title.Text = "Installing Zeno";
            status.Text = "Unpacking the app and preparing your shortcuts.";
            next.Text = "0%";
            Thread worker = new Thread(new ThreadStart(delegate
            {
                try
                {
                    string path = Install(createLink, delegate(int value)
                    {
                        BeginInvoke(new Action(delegate { bar.Value = value; next.Text = value + "%"; }));
                    });
                    BeginInvoke(new Action(delegate { Complete(path, null); }));
                }
                catch (Exception ex)
                {
                    BeginInvoke(new Action(delegate { Complete(null, ex); }));
                }
            }));
            worker.SetApartmentState(ApartmentState.STA);
            worker.Start();
        }

        private void Complete(string path, Exception error)
        {
            busy = false;
            installed = path;
            ExitCode = error == null ? 0 : 1;
            next.Enabled = launch.Visible = true;
            desktop.Visible = cancel.Visible = cancel.Enabled = error != null;
            bar.Visible = error == null;
            bar.Value = error == null ? 100 : 0;
            title.Text = error == null ? "Zeno is ready" : "Setup paused";
            status.Text = error == null ? "Find Zeno in the Start menu or open it now." : "Resolve the issue below, then try again.";
            next.Text = error == null ? "Finish" : "Retry";
            if (error != null) MessageBox.Show(this, error.Message, "Setup could not finish", MessageBoxButtons.OK, MessageBoxIcon.Error);
            next.Focus();
        }
    }

    private static int Uninstall()
    {
        if (MessageBox.Show("Remove Zeno’s installed programs and Start menu shortcut? Your workspace data will be kept.",
                            "Uninstall Zeno", MessageBoxButtons.OKCancel, MessageBoxIcon.Question) != DialogResult.OK)
            return 0;
        string expected = Path.GetFullPath(Path.Combine(Root, "versions"));
        if (!File.Exists(Path.Combine(Root, "install.marker"))) throw new IOException("Zeno installation marker not found.");
        if (Directory.Exists(expected))
        {
            if ((File.GetAttributes(expected) & FileAttributes.ReparsePoint) != 0)
                throw new IOException("The installation folder points outside Zeno.");
            foreach (string folder in Directory.GetDirectories(expected))
            {
                string full = Path.GetFullPath(folder);
                if (!full.StartsWith(expected + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)
                    || (File.GetAttributes(full) & FileAttributes.ReparsePoint) != 0)
                    throw new IOException("Unexpected installation path.");
                if (File.Exists(Path.Combine(full, "Zeno.exe"))) Directory.Delete(full, true);
            }
        }
        RemoveShortcut(Shortcut);
        RemoveShortcut(DesktopLink);
        Registry.CurrentUser.DeleteSubKeyTree(UninstallKey, false);
        MessageBox.Show("Zeno’s installed programs were removed. Your workspace data was kept.", "Zeno Setup");
        return 0;
    }
}
