using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Windows.Forms;
using Microsoft.Win32;

internal static class Setup
{
    private const string Version = "0.6.2";
    private const string UninstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\Zeno";
    private static readonly string Root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "Zeno");
    private static readonly string Shortcut = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Zeno.lnk");

    [STAThread]
    private static int Main(string[] args)
    {
        bool verify = args.Length == 1 && args[0] == "--verify";
        try
        {
            if (verify)
            {
                string scratch = Path.Combine(Path.GetTempPath(), "zeno-setup-test-" + Guid.NewGuid().ToString("N"));
                try { Extract(scratch); } finally { if (Directory.Exists(scratch)) Directory.Delete(scratch, true); }
                return 0;
            }
            if (args.Length == 1 && args[0] == "--uninstall")
                return Uninstall();
            if (MessageBox.Show("Install Zeno " + Version + " for your Windows account?", "Zeno Setup",
                                MessageBoxButtons.OKCancel, MessageBoxIcon.Information) != DialogResult.OK)
                return 0;
            string versions = Path.Combine(Root, "versions");
            Directory.CreateDirectory(versions);
            if ((File.GetAttributes(versions) & FileAttributes.ReparsePoint) != 0)
                throw new IOException("The installation folder points outside Zeno.");
            string destination = Path.Combine(versions, Version);
            string pending = Path.Combine(versions, ".install-" + Guid.NewGuid().ToString("N"));
            string backup = Path.Combine(versions, ".old-" + Guid.NewGuid().ToString("N"));
            try
            {
                Extract(pending);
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
            AddShortcut(exe);
            using (RegistryKey key = Registry.CurrentUser.CreateSubKey(UninstallKey))
            {
                key.SetValue("DisplayName", "Zeno");
                key.SetValue("DisplayVersion", Version);
                key.SetValue("Publisher", "Zeno");
                key.SetValue("InstallLocation", Root);
                key.SetValue("DisplayIcon", exe);
                key.SetValue("UninstallString", "\"" + maintenance + "\" --uninstall");
            }
            if (MessageBox.Show("Zeno was added to the Start menu. Open it now?", "Zeno Setup",
                                MessageBoxButtons.YesNo, MessageBoxIcon.Information) == DialogResult.Yes)
                Process.Start(exe);
            return 0;
        }
        catch (Exception error)
        {
            if (!verify) MessageBox.Show(error.Message, "Zeno Setup", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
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

    private static void Extract(string destination)
    {
        Directory.CreateDirectory(destination);
        string prefix = Path.GetFullPath(destination) + Path.DirectorySeparatorChar;
        using (Stream payload = Resource("Zeno-Windows-x64.zip"))
        using (ZipArchive archive = new ZipArchive(payload, ZipArchiveMode.Read))
        {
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
            }
        }
        if (!File.Exists(Path.Combine(destination, "Zeno.exe")) ||
            !Directory.Exists(Path.Combine(destination, "_internal")))
            throw new IOException("The archive does not contain a complete Zeno installation.");
    }

    private static void AddShortcut(string exe)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(Shortcut));
        Type shellType = Type.GetTypeFromProgID("WScript.Shell");
        dynamic shell = Activator.CreateInstance(shellType);
        dynamic shortcut = shell.CreateShortcut(Shortcut);
        shortcut.TargetPath = exe;
        shortcut.WorkingDirectory = Path.GetDirectoryName(exe);
        shortcut.Save();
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
        if (File.Exists(Shortcut)) File.Delete(Shortcut);
        Registry.CurrentUser.DeleteSubKeyTree(UninstallKey, false);
        MessageBox.Show("Zeno’s installed programs were removed. Your workspace data was kept.", "Zeno Setup");
        return 0;
    }
}
