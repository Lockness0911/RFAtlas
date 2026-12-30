using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

internal static class Program
{
    private const string DistroName = "RFAtlas";
    private const string LinuxUser = "rfatlas";
    private const string ProductName = "RF Atlas";
    private const string ProductTitle = "RF Atlas — Wireless & RF Diagnostics";
    private const string ProductVersion = "0.45.4";
    private static readonly string[] UserDataDirs = {
        "FloorPlans", "Surveys", "Sessions", "ConnectionDiagnostics", "Exports", "Reports"
    };

    [STAThread]
    private static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        string mode = "ui";
        bool keepUserData = true;
        foreach (string raw in args ?? new string[0])
        {
            string arg = (raw ?? "").Trim().ToLowerInvariant();
            if (arg == "/uninstall" || arg == "--uninstall") mode = "uninstall";
            else if (arg == "/repair" || arg == "--repair") mode = "repair";
            else if (arg == "/install" || arg == "--install") mode = "install";
            else if (arg == "/resume" || arg == "--resume") mode = "resume";
            else if (arg == "/verify" || arg == "--verify") mode = "verify";
            else if (arg == "/quiet" || arg == "--quiet") { /* UI still used unless combined later */ }
            else if (arg == "/removeuserdata") keepUserData = false;
        }
        if (!IsAdministrator())
        {
            MessageBox.Show("RF Atlas Setup requires administrator permission.", ProductName, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
        var form = new SetupForm(mode, keepUserData);
        Application.Run(form);
        return form.ExitCode;
    }

    internal static Icon LoadBrandIcon()
    {
        try
        {
            using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("RFAtlas.SetupIcon"))
            {
                if (stream != null)
                {
                    using (var memory = new MemoryStream())
                    {
                        stream.CopyTo(memory);
                        memory.Position = 0;
                        return new Icon(memory);
                    }
                }
            }
        }
        catch
        {
        }
        try
        {
            string exe = Assembly.GetExecutingAssembly().Location;
            if (!string.IsNullOrWhiteSpace(exe) && File.Exists(exe) && !exe.StartsWith(@"\\", StringComparison.Ordinal))
            {
                return Icon.ExtractAssociatedIcon(exe);
            }
            string local = Path.Combine(Path.GetTempPath(), "RFAtlas-Setup-icon.exe");
            if (!string.IsNullOrWhiteSpace(exe) && File.Exists(exe))
            {
                File.Copy(exe, local, true);
                return Icon.ExtractAssociatedIcon(local);
            }
        }
        catch
        {
        }
        return null;
    }

    internal static Image LoadBrandLogo()
    {
        try
        {
            using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("RFAtlas.SetupLogo"))
            {
                if (stream != null)
                {
                    using (var memory = new MemoryStream())
                    {
                        stream.CopyTo(memory);
                        memory.Position = 0;
                        using (Image loaded = Image.FromStream(memory))
                        {
                            return new Bitmap(loaded);
                        }
                    }
                }
            }
        }
        catch
        {
        }
        return null;
    }

    private static bool IsAdministrator()
    {
        using (WindowsIdentity identity = WindowsIdentity.GetCurrent())
        {
            return new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator);
        }
    }
}

internal sealed class SetupForm : Form
{
    private readonly TextBox _log;
    private readonly Button _install;
    private readonly Button _repair;
    private readonly Button _uninstall;
    private readonly CheckBox _keepData;
    private readonly Label _stage;
    private readonly ProgressBar _progress;
    private readonly string _requestedMode;
    private bool _busy;
    public int ExitCode = 0;

    public SetupForm(string requestedMode, bool keepUserData)
    {
        _requestedMode = requestedMode;
        Text = "RF Atlas Setup";
        Width = 720;
        Height = 600;
        StartPosition = FormStartPosition.CenterScreen;
        Font = new Font("Segoe UI", 9F);
        ShowIcon = true;
        ShowInTaskbar = true;
        Icon brandIcon = Program.LoadBrandIcon();
        if (brandIcon != null)
        {
            Icon = brandIcon;
        }

        var brand = new PictureBox
        {
            Left = 16,
            Top = 16,
            Width = 48,
            Height = 48,
            SizeMode = PictureBoxSizeMode.Zoom
        };
        Image brandLogo = Program.LoadBrandLogo();
        if (brandLogo != null)
        {
            brand.Image = brandLogo;
        }
        else
        {
            brand.Visible = false;
        }
        var title = new Label { Left = 76, Top = 16, Width = 610, Height = 24, Text = "RF Atlas — Wireless & RF Diagnostics" };
        var info = new Label
        {
            Left = 76,
            Top = 40,
            Width = 610,
            Height = 48,
            Text = "Installs RF Atlas from this single setup file, including the dedicated WSL distribution, usbipd, the validated Phase037 driver and empty user-data folders. Internet access is required to provision Linux packages. Existing WSL distributions are not modified."
        };
        _keepData = new CheckBox
        {
            Left = 16,
            Top = 96,
            Width = 500,
            Text = "Keep Documents\\RF Atlas user data and settings on uninstall",
            Checked = keepUserData
        };
        _install = new Button { Left = 16, Top = 128, Width = 120, Height = 32, Text = "Install" };
        _repair = new Button { Left = 148, Top = 128, Width = 120, Height = 32, Text = "Repair" };
        _uninstall = new Button { Left = 280, Top = 128, Width = 120, Height = 32, Text = "Uninstall" };
        _stage = new Label { Left = 16, Top = 168, Width = 670, Height = 20, Text = "Ready." };
        _progress = new ProgressBar { Left = 16, Top = 192, Width = 670, Height = 18, Minimum = 0, Maximum = 100 };
        _log = new TextBox
        {
            Left = 16,
            Top = 220,
            Width = 670,
            Height = 320,
            Multiline = true,
            ScrollBars = ScrollBars.Vertical,
            ReadOnly = true
        };
        Controls.Add(brand);
        _install.Click += delegate { RunAction("install"); };
        _repair.Click += delegate { RunAction("repair"); };
        _uninstall.Click += delegate { RunAction("uninstall"); };
        Controls.Add(title);
        Controls.Add(info);
        Controls.Add(_keepData);
        Controls.Add(_install);
        Controls.Add(_repair);
        Controls.Add(_uninstall);
        Controls.Add(_stage);
        Controls.Add(_progress);
        Controls.Add(_log);
        Shown += delegate
        {
            if (_requestedMode == "install" || _requestedMode == "repair" || _requestedMode == "uninstall" || _requestedMode == "resume" || _requestedMode == "verify")
            {
                RunAction(_requestedMode);
            }
        };
    }

    private void RunAction(string mode)
    {
        if (_busy)
        {
            return;
        }
        _busy = true;
        _install.Enabled = false;
        _repair.Enabled = false;
        _uninstall.Enabled = false;
        SetProgress("Starting " + mode + ".", 1);
        bool keepUserData = _keepData.Checked;
        ThreadPool.QueueUserWorkItem(delegate
        {
            int exitCode = 0;
            string finishMessage = mode + " completed.";
            MessageBoxIcon icon = MessageBoxIcon.Information;
            bool showDialog = false;
            try
            {
                var engine = new SetupEngine(AppendLog, SetProgress);
                if (mode == "uninstall")
                {
                    engine.Uninstall(keepUserData);
                }
                else if (mode == "verify")
                {
                    engine.VerifyBundle();
                }
                else if (mode == "resume")
                {
                    engine.InstallOrRepair(false, true);
                }
                else
                {
                    engine.InstallOrRepair(mode == "repair", false);
                }
                AppendLog(mode + " completed.");
                SetProgress(mode + " completed.", 100);
            }
            catch (RebootRequiredException ex)
            {
                AppendLog(ex.Message);
                finishMessage = ex.Message;
                exitCode = 3010;
                showDialog = true;
            }
            catch (Exception ex)
            {
                AppendLog("ERROR: " + ex.Message);
                finishMessage = ex.Message;
                icon = MessageBoxIcon.Error;
                exitCode = 1;
                showDialog = true;
                SetProgress("Failed.", _progress.Value);
            }
            ExitCode = exitCode;
            BeginInvoke(new Action(delegate
            {
                _busy = false;
                _install.Enabled = true;
                _repair.Enabled = true;
                _uninstall.Enabled = true;
                if (showDialog)
                {
                    MessageBox.Show(finishMessage, "RF Atlas Setup", MessageBoxButtons.OK, icon);
                }
            }));
        });
    }

    private void SetProgress(string stage, int value)
    {
        if (InvokeRequired)
        {
            BeginInvoke(new Action<string, int>(SetProgress), stage, value);
            return;
        }
        _stage.Text = stage;
        if (value < 0) value = 0;
        if (value > 100) value = 100;
        _progress.Value = value;
    }

    private void AppendLog(string message)
    {
        if (InvokeRequired)
        {
            BeginInvoke(new Action<string>(AppendLog), message);
            return;
        }
        string clean = SetupEngine.SanitizeLogLine(message);
        if (string.IsNullOrWhiteSpace(clean))
        {
            return;
        }
        _log.AppendText(DateTime.Now.ToString("HH:mm:ss") + " " + clean + Environment.NewLine);
        try
        {
            string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), "RF Atlas");
            Directory.CreateDirectory(dir);
            File.AppendAllText(Path.Combine(dir, "setup.log"), DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " " + clean + Environment.NewLine, Encoding.UTF8);
        }
        catch
        {
        }
    }
}

internal sealed class RebootRequiredException : Exception
{
    public RebootRequiredException(string message) : base(message) { }
}

internal sealed class InstallState
{
    public string Step = "none";
    public string Mode = "install";
    public bool RebootPending = false;
    public string LastError = "";
    public string SetupPath = "";
}

internal sealed class SetupEngine
{
    private readonly Action<string> _log;
    private readonly Action<string, int> _progress;
    private readonly string _setupDir;
    private readonly string _installDir;
    private readonly string _programData;
    private readonly string _resumeDir;
    private readonly string _exePath;
    private string _bundleDir;
    private string _extractDir;
    private string _payloadZip;
    private InstallState _state;
    private const string OverlayMagic = "RFATLAS1";
    private const int OverlayTrailerSize = 48;
    private const string UsbipdSha256 = "1c984914aec944de19b64eff232421439629699f8138e3ddc29301175bc6d938";

    public SetupEngine(Action<string> log, Action<string, int> progress)
    {
        _log = log;
        _progress = progress ?? delegate { };
        _exePath = Assembly.GetExecutingAssembly().Location;
        _setupDir = Path.GetDirectoryName(_exePath) ?? ".";
        _installDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "RF Atlas");
        _programData = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), "RF Atlas");
        _resumeDir = Path.Combine(_programData, "resume");
        _bundleDir = _setupDir;
        _payloadZip = Path.Combine(_setupDir, "payload.zip");
        _state = new InstallState();
    }

    public void InstallOrRepair(bool repair, bool resume)
    {
        Directory.CreateDirectory(_programData);
        _state = LoadState();
        if (resume)
        {
            _log("Resuming installation from step " + _state.Step + ".");
            _state.Mode = "resume";
        }
        else
        {
            _log(repair ? "Starting repair." : "Starting install.");
            _state.Mode = repair ? "repair" : "install";
        }
        _state.SetupPath = Assembly.GetExecutingAssembly().Location;
        _state.LastError = "";
        SaveState();
        try
        {
            PrepareResumeCache();
            Report("Verifying the embedded installer payload.", 4);
            ExtractEmbeddedBundle();
            Report("Checking installer payload.", 5);
            EnsurePayload();
            Report("Checking Windows Subsystem for Linux.", 10);
            EnsureWsl();
            Report("Checking usbipd-win.", 15);
            EnsureUsbipd();
            if (repair || resume || StepRank(_state.Step) < StepRank("payload") || !Directory.Exists(_installDir))
            {
                Report("Extracting application files.", 25);
                ExtractPayload();
                WriteInstallMarker();
                SaveStep("payload");
            }
            else
            {
                _log("Skipping payload extract; previous step " + _state.Step + " is already recorded.");
            }
            Report("Preparing user-data folders.", 35);
            CreateUserData();
            SaveStep("userdata");
            Report("Preparing the dedicated RFAtlas distribution.", 45);
            EnsureDistro();
            SaveStep("distro");
            if (repair || resume || StepRank(_state.Step) < StepRank("complete"))
            {
                Report("Provisioning packages, iw and the trusted driver.", 60);
                ProvisionDistro();
                VerifyDefaultUser();
                SaveStep("provision");
            }
            Report("Creating shortcuts.", 90);
            CreateShortcuts();
            WriteUninstallRegistry();
            SaveStep("complete");
            Report("Installation complete.", 100);
            ClearResumeRegistration();
            _log("Application files: " + _installDir);
            _log("User data: " + UserDataRoot());
        }
        catch (RebootRequiredException)
        {
            _state.RebootPending = true;
            SaveState();
            RegisterResume();
            throw;
        }
        catch (Exception ex)
        {
            _state.LastError = ex.Message;
            _state.RebootPending = false;
            SaveState();
            throw;
        }
        finally
        {
            CleanupExtract();
        }
    }

    public void VerifyBundle()
    {
        Directory.CreateDirectory(_programData);
        try
        {
            Report("Verifying the embedded installer payload.", 10);
            ExtractEmbeddedBundle();
            EnsurePayload();
            Report("Embedded payload verification complete.", 100);
            _log("RFAtlas-Setup.exe contains a complete verified payload.");
        }
        finally
        {
            CleanupExtract();
        }
    }

    public void Uninstall(bool keepUserData)
    {
        _log("Starting uninstall.");
        UnregisterDistro();
        RemoveShortcuts();
        ClearResumeRegistration();
        if (Directory.Exists(_installDir))
        {
            Directory.Delete(_installDir, true);
        }
        string wslDir = Path.Combine(_programData, "wsl");
        if (Directory.Exists(wslDir))
        {
            Directory.Delete(wslDir, true);
        }
        string resumeDir = _resumeDir;
        if (Directory.Exists(resumeDir))
        {
            Directory.Delete(resumeDir, true);
        }
        string stateFile = StatePath();
        if (File.Exists(stateFile))
        {
            File.Delete(stateFile);
        }
        try
        {
            Registry.LocalMachine.DeleteSubKeyTree(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\RF Atlas", false);
        }
        catch
        {
        }
        if (!keepUserData)
        {
            DeleteRfAtlasOwnedDirectory(UserDataRoot(), UserDataRoot());
            DeleteRfAtlasOwnedDirectory(InstalledLocalAppRoot(), InstalledLocalAppRoot());
            DeleteRfAtlasOwnedDirectory(InstalledLocalAppFallbackRoot(), InstalledLocalAppFallbackRoot());
            _log("User data, installed settings and installed logs removed.");
        }
        else
        {
            _log("User data preserved at " + UserDataRoot());
            _log("Installed settings preserved at " + InstalledLocalAppRoot());
        }
        DeleteRfAtlasOwnedDirectory(Path.Combine(_programData, "cache"), _programData);
        DeleteRfAtlasOwnedDirectory(Path.Combine(_programData, "setup-extract"), _programData);
        DeleteRfAtlasOwnedFile(Path.Combine(_programData, "setup.log"), _programData);
        if (Directory.Exists(_programData) && Directory.GetFileSystemEntries(_programData).Length == 0)
        {
            Directory.Delete(_programData, false);
        }
    }

    private string InstalledLocalAppRoot()
    {
        return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "RF Atlas", "installed");
    }

    private string InstalledLocalAppFallbackRoot()
    {
        return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "RFAtlas", "installed");
    }

    private static bool IsRfAtlasOwnedPath(string path, string requiredRoot)
    {
        string full = Path.GetFullPath(path);
        string root = Path.GetFullPath(requiredRoot);
        if (string.Equals(full, root, StringComparison.OrdinalIgnoreCase))
        {
            return true;
        }
        if (!root.EndsWith(Path.DirectorySeparatorChar.ToString()))
        {
            root += Path.DirectorySeparatorChar;
        }
        return full.StartsWith(root, StringComparison.OrdinalIgnoreCase);
    }

    private static void DeleteRfAtlasOwnedDirectory(string path, string requiredRoot)
    {
        if (!IsRfAtlasOwnedPath(path, requiredRoot))
        {
            throw new InvalidOperationException("Refusing to remove a path outside RF Atlas ownership: " + path);
        }
        if (Directory.Exists(path))
        {
            Directory.Delete(path, true);
        }
    }

    private static void DeleteRfAtlasOwnedFile(string path, string requiredRoot)
    {
        if (!IsRfAtlasOwnedPath(path, requiredRoot))
        {
            throw new InvalidOperationException("Refusing to remove a path outside RF Atlas ownership: " + path);
        }
        if (File.Exists(path))
        {
            File.Delete(path);
        }
    }

    private void PrepareResumeCache()
    {
        Directory.CreateDirectory(_resumeDir);
        CopyIfPresent(_exePath, Path.Combine(_resumeDir, "RFAtlas-Setup.exe"));
        CopyIfPresent(Path.Combine(_programData, "cache", "ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz"), Path.Combine(_resumeDir, "ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz"));
        CopyIfPresent(Path.Combine(_programData, "cache", "usbipd-win_5.3.0_x64.msi"), Path.Combine(_resumeDir, "usbipd-win_5.3.0_x64.msi"));
    }

    private static void CopyIfPresent(string src, string dest)
    {
        if (File.Exists(src) && !string.Equals(Path.GetFullPath(src), Path.GetFullPath(dest), StringComparison.OrdinalIgnoreCase))
        {
            Directory.CreateDirectory(Path.GetDirectoryName(dest) ?? ".");
            File.Copy(src, dest, true);
        }
    }

    private void ExtractEmbeddedBundle()
    {
        string setup = FindSetupWithOverlay();
        byte[] bundle = ReadOverlay(setup);
        string extractRoot = Path.Combine(_programData, "setup-extract");
        Directory.CreateDirectory(extractRoot);
        _extractDir = Path.Combine(extractRoot, Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(_extractDir);
        string zipPath = Path.Combine(_extractDir, "bundle.zip");
        File.WriteAllBytes(zipPath, bundle);
        ExtractZipSafe(zipPath, _extractDir);
        File.Delete(zipPath);
        VerifyBundleManifest(_extractDir);
        _bundleDir = _extractDir;
        CacheExtractedPrereqs();
        _log("Embedded payload extracted and verified.");
    }

    private string FindSetupWithOverlay()
    {
        string[] candidates = {
            _exePath,
            Path.Combine(_resumeDir, "RFAtlas-Setup.exe"),
            Path.Combine(_installDir, "RFAtlas-Setup.exe")
        };
        foreach (string candidate in candidates)
        {
            if (File.Exists(candidate) && HasOverlay(candidate))
            {
                return candidate;
            }
        }
        throw new InvalidOperationException("RFAtlas-Setup.exe does not contain a complete embedded payload.");
    }

    private static bool HasOverlay(string path)
    {
        using (var stream = File.OpenRead(path))
        {
            if (stream.Length < OverlayTrailerSize)
            {
                return false;
            }
            stream.Seek(-8, SeekOrigin.End);
            byte[] magic = new byte[8];
            if (stream.Read(magic, 0, 8) != 8)
            {
                return false;
            }
            return Encoding.ASCII.GetString(magic) == OverlayMagic;
        }
    }

    private static byte[] ReadOverlay(string path)
    {
        using (var stream = File.OpenRead(path))
        {
            if (stream.Length < OverlayTrailerSize)
            {
                throw new InvalidOperationException("RFAtlas-Setup.exe payload overlay is missing.");
            }
            stream.Seek(-OverlayTrailerSize, SeekOrigin.End);
            byte[] trailer = new byte[OverlayTrailerSize];
            if (stream.Read(trailer, 0, OverlayTrailerSize) != OverlayTrailerSize)
            {
                throw new InvalidOperationException("RFAtlas-Setup.exe payload overlay could not be read.");
            }
            if (Encoding.ASCII.GetString(trailer, 40, 8) != OverlayMagic)
            {
                throw new InvalidOperationException("RFAtlas-Setup.exe payload overlay magic is invalid.");
            }
            ulong length = BitConverter.ToUInt64(trailer, 0);
            if (length == 0 || length > (ulong)(stream.Length - OverlayTrailerSize))
            {
                throw new InvalidOperationException("RFAtlas-Setup.exe payload overlay length is invalid.");
            }
            stream.Seek(-OverlayTrailerSize - (long)length, SeekOrigin.End);
            byte[] bundle = new byte[length];
            int read = 0;
            while (read < bundle.Length)
            {
                int n = stream.Read(bundle, read, bundle.Length - read);
                if (n <= 0)
                {
                    throw new InvalidOperationException("RFAtlas-Setup.exe payload overlay is truncated.");
                }
                read += n;
            }
            using (var sha = SHA256.Create())
            {
                byte[] actual = sha.ComputeHash(bundle);
                for (int i = 0; i < 32; i++)
                {
                    if (actual[i] != trailer[8 + i])
                    {
                        throw new InvalidOperationException("RFAtlas-Setup.exe payload overlay hash mismatch.");
                    }
                }
            }
            return bundle;
        }
    }

    private void ExtractZipSafe(string zipPath, string destination)
    {
        string destRoot = Path.GetFullPath(destination);
        if (!destRoot.EndsWith(Path.DirectorySeparatorChar.ToString()))
        {
            destRoot += Path.DirectorySeparatorChar;
        }
        using (ZipArchive zip = ZipFile.OpenRead(zipPath))
        {
            foreach (ZipArchiveEntry entry in zip.Entries)
            {
                string relative = entry.FullName.Replace('/', Path.DirectorySeparatorChar);
                if (string.IsNullOrWhiteSpace(relative) || relative.EndsWith(Path.DirectorySeparatorChar.ToString()))
                {
                    continue;
                }
                if (relative.IndexOf("..", StringComparison.Ordinal) >= 0 || Path.IsPathRooted(relative))
                {
                    throw new InvalidOperationException("Installer payload contains an unsafe path: " + entry.FullName);
                }
                string dest = Path.GetFullPath(Path.Combine(destination, relative));
                if (!dest.StartsWith(destRoot, StringComparison.OrdinalIgnoreCase))
                {
                    throw new InvalidOperationException("Installer payload escaped the extraction directory: " + entry.FullName);
                }
                string destDir = Path.GetDirectoryName(dest);
                if (!string.IsNullOrEmpty(destDir))
                {
                    Directory.CreateDirectory(destDir);
                }
                entry.ExtractToFile(dest, true);
            }
        }
    }

    private void VerifyBundleManifest(string bundleDir)
    {
        string manifest = Path.Combine(bundleDir, "BUNDLE_MANIFEST.txt");
        if (!File.Exists(manifest))
        {
            throw new InvalidOperationException("BUNDLE_MANIFEST.txt was not found in the embedded payload.");
        }
        foreach (string raw in File.ReadAllLines(manifest))
        {
            string line = (raw ?? "").Trim();
            if (line.Length == 0 || line.StartsWith("#", StringComparison.Ordinal))
            {
                continue;
            }
            string[] parts = line.Split(new[] { ' ', '\t' }, StringSplitOptions.RemoveEmptyEntries);
            if (parts.Length < 2)
            {
                throw new InvalidOperationException("BUNDLE_MANIFEST.txt contains an invalid entry.");
            }
            string filePath = Path.Combine(bundleDir, parts[0]);
            if (!File.Exists(filePath))
            {
                throw new InvalidOperationException("Embedded payload is missing " + parts[0] + ".");
            }
            string actual = Sha256File(filePath);
            if (!string.Equals(actual, parts[1], StringComparison.OrdinalIgnoreCase))
            {
                throw new InvalidOperationException("Embedded payload hash mismatch for " + parts[0] + ".");
            }
        }
        string usbipd = Path.Combine(bundleDir, "usbipd-win_5.3.0_x64.msi");
        if (!File.Exists(usbipd) || !string.Equals(Sha256File(usbipd), UsbipdSha256, StringComparison.OrdinalIgnoreCase))
        {
            throw new InvalidOperationException("Embedded usbipd MSI hash mismatch.");
        }
    }

    private void CacheExtractedPrereqs()
    {
        string cache = Path.Combine(_programData, "cache");
        Directory.CreateDirectory(cache);
        CopyIfPresent(Path.Combine(_bundleDir, "ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz"), Path.Combine(cache, "ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz"));
        CopyIfPresent(Path.Combine(_bundleDir, "usbipd-win_5.3.0_x64.msi"), Path.Combine(cache, "usbipd-win_5.3.0_x64.msi"));
    }

    private void CleanupExtract()
    {
        if (string.IsNullOrEmpty(_extractDir))
        {
            return;
        }
        try
        {
            DeleteRfAtlasOwnedDirectory(_extractDir, Path.Combine(_programData, "setup-extract"));
            string extractRoot = Path.Combine(_programData, "setup-extract");
            if (Directory.Exists(extractRoot) && Directory.GetFileSystemEntries(extractRoot).Length == 0)
            {
                Directory.Delete(extractRoot, false);
            }
        }
        catch
        {
        }
        _extractDir = null;
        _bundleDir = _setupDir;
    }

    private static string Sha256File(string path)
    {
        using (var stream = File.OpenRead(path))
        using (var sha = SHA256.Create())
        {
            return BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
        }
    }

    private void EnsurePayload()
    {
        string[] candidates = {
            Path.Combine(_bundleDir, "payload.zip"),
            Path.Combine(_resumeDir, "payload.zip"),
            Path.Combine(_installDir, "payload.zip")
        };
        foreach (string candidate in candidates)
        {
            if (File.Exists(candidate))
            {
                VerifyPayloadHash(candidate);
                _payloadZip = candidate;
                return;
            }
        }
        throw new InvalidOperationException("The embedded RF Atlas payload could not be verified.");
    }

    private static void VerifyPayloadHash(string payloadZip)
    {
        string hashFile = Path.Combine(Path.GetDirectoryName(payloadZip) ?? ".", "payload.sha256");
        if (!File.Exists(hashFile))
        {
            throw new InvalidOperationException("payload.sha256 was not found beside payload.zip.");
        }
        string expected = File.ReadAllText(hashFile).Trim().Split(new[] { ' ', '\t', '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries)[0];
        string actual;
        using (var stream = File.OpenRead(payloadZip))
        using (var sha = System.Security.Cryptography.SHA256.Create())
        {
            actual = BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
        }
        if (!string.Equals(actual, expected, StringComparison.OrdinalIgnoreCase))
        {
            throw new InvalidOperationException("payload.zip hash does not match payload.sha256.");
        }
    }

    private void EnsureWsl()
    {
        string wsl = WslPath();
        var status = RunCapture(wsl, "--status");
        _log("wsl_status_exit=" + status.ExitCode);
        if (status.ExitCode == 0 && File.Exists(wsl))
        {
            EnsureWslg();
            return;
        }
        _log("WSL is missing or not ready. Enabling Windows Subsystem for Linux.");
        var dismWsl = RunCapture(Path.Combine(Environment.SystemDirectory, "dism.exe"),
            "/online /enable-feature /featurename:Microsoft-Windows-Subsystem-Linux /all /norestart");
        var dismVm = RunCapture(Path.Combine(Environment.SystemDirectory, "dism.exe"),
            "/online /enable-feature /featurename:VirtualMachinePlatform /all /norestart");
        _log("dism_wsl_exit=" + dismWsl.ExitCode);
        _log("dism_vm_exit=" + dismVm.ExitCode);
        RunCapture(wsl, "--install --no-distribution");
        throw new RebootRequiredException("Windows Subsystem for Linux was enabled. Reboot, then RF Atlas Setup will resume from the saved installation state. You can also run RFAtlas-Setup.exe /resume.");
    }

    private void EnsureWslg()
    {
        string wslg = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "WSL", "wslg.exe");
        string systemWslg = Path.Combine(Environment.SystemDirectory, "wslg.exe");
        if (File.Exists(wslg) || File.Exists(systemWslg) || Directory.Exists(@"\\wsl$\WSLg") || Directory.Exists("/mnt/wslg"))
        {
            _log("wslg=present_or_not_required_yet");
            return;
        }
        _log("WSLg was not detected as a separate binary. Modern WSL includes WSLg; setup will continue and the application launch will report GUI failures if WSLg is unavailable.");
    }

    private void EnsureUsbipd()
    {
        string existing = FindUsbipd();
        if (!string.IsNullOrEmpty(existing))
        {
            _log("usbipd=present " + existing + "; existing installation will be reused");
            return;
        }
        string msi = Path.Combine(_bundleDir, "usbipd-win_5.3.0_x64.msi");
        if (!File.Exists(msi))
        {
            msi = Path.Combine(_resumeDir, "usbipd-win_5.3.0_x64.msi");
        }
        if (!File.Exists(msi))
        {
            msi = Path.Combine(_programData, "cache", "usbipd-win_5.3.0_x64.msi");
        }
        if (!File.Exists(msi))
        {
            Directory.CreateDirectory(Path.Combine(_programData, "cache"));
            msi = Path.Combine(_programData, "cache", "usbipd-win_5.3.0_x64.msi");
            _log("Downloading usbipd-win 5.3.0 x64.");
            Download("https://github.com/dorssel/usbipd-win/releases/download/v5.3.0/usbipd-win_5.3.0_x64.msi", msi);
        }
        _log("Installing usbipd-win.");
        var result = RunCapture(Path.Combine(Environment.SystemDirectory, "msiexec.exe"),
            "/i \"" + msi + "\" /qn /norestart");
        if (result.ExitCode != 0 && result.ExitCode != 3010)
        {
            throw new InvalidOperationException("usbipd-win installation failed with exit code " + result.ExitCode + ".");
        }
        if (result.ExitCode == 3010)
        {
            throw new RebootRequiredException("usbipd-win requested a reboot. Reboot, then RF Atlas Setup will resume from the saved installation state. You can also run RFAtlas-Setup.exe /resume.");
        }
        if (string.IsNullOrEmpty(FindUsbipd()))
        {
            throw new InvalidOperationException("usbipd-win was installed but usbipd.exe was not found.");
        }
    }

    private void ExtractPayload()
    {
        Directory.CreateDirectory(_installDir);
        _log("Extracting application payload.");
        using (ZipArchive zip = ZipFile.OpenRead(_payloadZip))
        {
            foreach (ZipArchiveEntry entry in zip.Entries)
            {
                string relative = entry.FullName.Replace('/', Path.DirectorySeparatorChar);
                if (relative.StartsWith("payload" + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                {
                    relative = relative.Substring(("payload" + Path.DirectorySeparatorChar).Length);
                }
                if (string.IsNullOrWhiteSpace(relative) || relative.EndsWith(Path.DirectorySeparatorChar.ToString()))
                {
                    continue;
                }
                if (relative.IndexOf("..", StringComparison.Ordinal) >= 0 || Path.IsPathRooted(relative))
                {
                    throw new InvalidOperationException("Installer payload contains an unsafe path: " + entry.FullName);
                }
                string dest = Path.GetFullPath(Path.Combine(_installDir, relative));
                string installRoot = Path.GetFullPath(_installDir);
                if (!installRoot.EndsWith(Path.DirectorySeparatorChar.ToString()))
                {
                    installRoot += Path.DirectorySeparatorChar;
                }
                if (!dest.StartsWith(installRoot, StringComparison.OrdinalIgnoreCase))
                {
                    throw new InvalidOperationException("Installer payload escaped the install directory: " + entry.FullName);
                }
                string destDir = Path.GetDirectoryName(dest);
                if (!string.IsNullOrEmpty(destDir))
                {
                    Directory.CreateDirectory(destDir);
                }
                entry.ExtractToFile(dest, true);
            }
        }
        string setupCopy = Path.Combine(_installDir, "RFAtlas-Setup.exe");
        File.Copy(_exePath, setupCopy, true);
        string iconSrc = Path.Combine(_installDir, "Application", "branding", "rfatlas.ico");
        if (File.Exists(iconSrc))
        {
            File.Copy(iconSrc, Path.Combine(_installDir, "rfatlas.ico"), true);
        }
    }

    private void WriteInstallMarker()
    {
        string json = "{\r\n  \"product\": \"RF Atlas\",\r\n  \"wsl_distro\": \"RFAtlas\",\r\n  \"user_data\": \"Documents\\\\RF Atlas\"\r\n}\r\n";
        File.WriteAllText(Path.Combine(_installDir, "rfatlas_install.json"), json, Encoding.UTF8);
        string launcher = "{\r\n  \"wsl_distro\": \"RFAtlas\",\r\n  \"selected_vid_pid\": \"\",\r\n  \"driver_profile\": \"phase037\"\r\n}\r\n";
        File.WriteAllText(Path.Combine(_installDir, "rfatlas_launcher.json"), launcher, Encoding.UTF8);
        string localLauncher = Path.Combine(_installDir, "rfatlas_launcher.local.json");
        if (File.Exists(localLauncher))
        {
            File.Delete(localLauncher);
        }
        string compatSrc = Path.Combine(_installDir, "Application", "launcher", "hardware_compatibility.json");
        if (File.Exists(compatSrc))
        {
            File.Copy(compatSrc, Path.Combine(_installDir, "hardware_compatibility.json"), true);
        }
        string exeSrc = Path.Combine(_installDir, "Application", "launcher", "RFAtlas.exe");
        if (File.Exists(exeSrc))
        {
            File.Copy(exeSrc, Path.Combine(_installDir, "RFAtlas.exe"), true);
        }
    }

    private void CreateUserData()
    {
        string root = UserDataRoot();
        bool existed = Directory.Exists(root);
        bool hadContent = existed && Directory.GetFileSystemEntries(root).Length > 0;
        Directory.CreateDirectory(root);
        foreach (string name in new[] { "FloorPlans", "Surveys", "Sessions", "ConnectionDiagnostics", "Exports", "Reports" })
        {
            Directory.CreateDirectory(Path.Combine(root, name));
        }
        string local = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "RF Atlas", "installed");
        Directory.CreateDirectory(Path.Combine(local, "settings"));
        Directory.CreateDirectory(Path.Combine(local, "logs"));
        if (hadContent)
        {
            _log("Preserved existing Documents\\RF Atlas user data.");
        }
        else
        {
            _log("Created empty user-data directories under the Documents known folder.");
        }
    }

    private void EnsureDistro()
    {
        if (DistroExists())
        {
            EnsureOwnedDistro();
            _log("Managed distribution RFAtlas already exists.");
            return;
        }
        string rootfs = FindRootfs();
        string wslDir = Path.Combine(_programData, "wsl");
        Directory.CreateDirectory(wslDir);
        _log("Importing dedicated WSL distribution RFAtlas. Existing distributions are left unchanged.");
        var imported = RunCapture(WslPath(), "--import RFAtlas \"" + wslDir + "\" \"" + rootfs + "\" --version 2");
        if (imported.ExitCode != 0)
        {
            throw new InvalidOperationException("Failed to import the RF Atlas WSL distribution. " + imported.Error + imported.Output);
        }
        RunCapture(WslPath(), "--terminate RFAtlas");
    }

    private string FindRootfs()
    {
        string[] candidates = {
            Path.Combine(_bundleDir, "ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz"),
            Path.Combine(_resumeDir, "ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz"),
            Path.Combine(_programData, "cache", "ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz")
        };
        foreach (string candidate in candidates)
        {
            if (File.Exists(candidate))
            {
                return candidate;
            }
        }
        Directory.CreateDirectory(Path.Combine(_programData, "cache"));
        string downloaded = Path.Combine(_programData, "cache", "ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz");
        _log("Downloading Ubuntu 24.04 WSL root filesystem.");
        Download("https://cloud-images.ubuntu.com/wsl/releases/24.04/current/ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz", downloaded);
        return downloaded;
    }

    private void ProvisionDistro()
    {
        string wslRoot = WindowsPathToWsl(_installDir);
        string script = wslRoot.TrimEnd('/') + "/Application/installer/provision_wsl.sh";
        _log("Provisioning Linux user, WSL configuration, Python dependencies, trusted driver and hardware helper.");
        var result = RunWslRoot("RFAtlas", "bash \"" + script + "\" \"" + wslRoot + "\" rfatlas");
        if (result.ExitCode != 0 || result.Output.IndexOf("provision_ok=1", StringComparison.Ordinal) < 0)
        {
            throw new InvalidOperationException("WSL provisioning failed. The RFAtlas distribution was left in place so setup can be retried or repaired. Existing unrelated distributions and Documents\\RF Atlas user data were not modified.");
        }
        if (result.Output.IndexOf("kernel_compatible=0", StringComparison.Ordinal) >= 0)
        {
            _log("Kernel is incompatible with the packaged Phase037 module. RF Atlas will start in connection-only mode.");
        }
        RunCapture(WslPath(), "--terminate RFAtlas");
    }

    private void VerifyDefaultUser()
    {
        var uid = RunCapture(WslPath(), "-d RFAtlas -- id -u");
        string uidText = (uid.Output ?? "").Replace("\0", "").Trim();
        _log("default_uid=" + uidText);
        if (uid.ExitCode != 0 || uidText == "0" || string.IsNullOrWhiteSpace(uidText))
        {
            throw new InvalidOperationException("The RFAtlas distribution default user is missing or is root. Repair setup before launching the GUI.");
        }
        var name = RunCapture(WslPath(), "-d RFAtlas -- whoami");
        string userName = (name.Output ?? "").Replace("\0", "").Trim();
        _log("default_user=" + userName);
        if (!string.Equals(userName, "rfatlas", StringComparison.Ordinal))
        {
            throw new InvalidOperationException("The RFAtlas distribution default user is not rfatlas.");
        }
        var rfatlasUid = RunWslRoot("RFAtlas", "id -u rfatlas");
        string rfatlasUidText = (rfatlasUid.Output ?? "").Replace("\0", "").Trim();
        if (rfatlasUid.ExitCode != 0 || rfatlasUidText == "0" || string.IsNullOrWhiteSpace(rfatlasUidText))
        {
            throw new InvalidOperationException("Linux user rfatlas was not created as a normal account.");
        }
    }

    private void CreateShortcuts()
    {
        string exe = Path.Combine(_installDir, "RFAtlas.exe");
        string setup = Path.Combine(_installDir, "RFAtlas-Setup.exe");
        string desktop = Environment.GetFolderPath(Environment.SpecialFolder.CommonDesktopDirectory);
        string start = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonStartMenu), "Programs", "RF Atlas");
        Directory.CreateDirectory(start);
        CreateShortcut(Path.Combine(desktop, "RF Atlas.lnk"), exe, _installDir, "RF Atlas");
        CreateShortcut(Path.Combine(start, "RF Atlas.lnk"), exe, _installDir, "RF Atlas");
        CreateShortcut(Path.Combine(start, "Repair RF Atlas.lnk"), setup, _installDir, "Repair RF Atlas", "/repair");
        CreateShortcut(Path.Combine(start, "Uninstall RF Atlas.lnk"), setup, _installDir, "Uninstall RF Atlas", "/uninstall");
        _log("Desktop and Start menu shortcuts created.");
    }

    private void RemoveShortcuts()
    {
        string desktop = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonDesktopDirectory), "RF Atlas.lnk");
        string start = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonStartMenu), "Programs", "RF Atlas");
        if (File.Exists(desktop)) File.Delete(desktop);
        if (Directory.Exists(start)) Directory.Delete(start, true);
    }

    private void WriteUninstallRegistry()
    {
        using (RegistryKey key = Registry.LocalMachine.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\RF Atlas"))
        {
            if (key == null) return;
            key.SetValue("DisplayName", "RF Atlas — Wireless & RF Diagnostics");
            key.SetValue("Publisher", "RF Atlas");
            key.SetValue("DisplayVersion", "0.45.4");
            key.SetValue("InstallLocation", _installDir);
            key.SetValue("DisplayIcon", Path.Combine(_installDir, "RFAtlas.exe"));
            key.SetValue("UninstallString", "\"" + Path.Combine(_installDir, "RFAtlas-Setup.exe") + "\" /uninstall");
            key.SetValue("ModifyPath", "\"" + Path.Combine(_installDir, "RFAtlas-Setup.exe") + "\" /repair");
            key.SetValue("NoModify", 0, RegistryValueKind.DWord);
            key.SetValue("NoRepair", 0, RegistryValueKind.DWord);
        }
    }

    private void UnregisterDistro()
    {
        if (!DistroExists())
        {
            return;
        }
        EnsureOwnedDistro();
        _log("Unregistering dedicated WSL distribution RFAtlas.");
        RunCapture(WslPath(), "--unregister RFAtlas");
    }

    private void EnsureOwnedDistro()
    {
        string wslDir = NormalizeWindowsPath(Path.Combine(_programData, "wsl"));
        if (!Directory.Exists(wslDir))
        {
            throw new InvalidOperationException("A WSL distribution named RFAtlas exists, but it is not the managed RF Atlas installation.");
        }
        string[] disks = Directory.GetFiles(wslDir, "*.vhdx", SearchOption.AllDirectories);
        if (disks.Length == 0)
        {
            throw new InvalidOperationException("The managed RFAtlas distribution disk was not found under ProgramData.");
        }
        string registered = RegisteredDistroBasePath();
        if (string.IsNullOrWhiteSpace(registered) ||
            !string.Equals(NormalizeWindowsPath(registered), wslDir, StringComparison.OrdinalIgnoreCase))
        {
            throw new InvalidOperationException("A WSL distribution named RFAtlas exists, but its registered path is not the managed RF Atlas installation.");
        }
    }

    private static string RegisteredDistroBasePath()
    {
        using (RegistryKey root = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Lxss"))
        {
            if (root == null)
            {
                return null;
            }
            foreach (string name in root.GetSubKeyNames())
            {
                using (RegistryKey key = root.OpenSubKey(name))
                {
                    if (key == null)
                    {
                        continue;
                    }
                    object distro = key.GetValue("DistributionName");
                    if (distro != null && string.Equals(Convert.ToString(distro), "RFAtlas", StringComparison.OrdinalIgnoreCase))
                    {
                        return Convert.ToString(key.GetValue("BasePath"));
                    }
                }
            }
        }
        return null;
    }

    private static string NormalizeWindowsPath(string path)
    {
        string text = (path ?? "").Trim();
        if (text.StartsWith(@"\\?\", StringComparison.Ordinal))
        {
            text = text.Substring(4);
        }
        if (string.IsNullOrWhiteSpace(text))
        {
            return "";
        }
        return Path.GetFullPath(text).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
    }

    private bool DistroExists()
    {
        var result = RunCapture(WslPath(), "-l -q");
        string text = (result.Output ?? "").Replace("\0", "");
        foreach (string raw in text.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries))
        {
            if (string.Equals(raw.Trim().TrimStart('*').Trim(), "RFAtlas", StringComparison.OrdinalIgnoreCase))
            {
                return true;
            }
        }
        return false;
    }

    private string UserDataRoot()
    {
        return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "RF Atlas");
    }

    private static string WslPath()
    {
        string system = Path.Combine(Environment.SystemDirectory, "wsl.exe");
        return File.Exists(system) ? system : "wsl.exe";
    }

    private static string FindUsbipd()
    {
        string pf = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "usbipd-win", "usbipd.exe");
        return File.Exists(pf) ? pf : null;
    }

    private string WindowsPathToWsl(string windowsPath)
    {
        var result = RunCapture(WslPath(), "-d RFAtlas -- wslpath -a -u \"" + windowsPath + "\"");
        string converted = (result.Output ?? "").Replace("\0", "").Trim();
        if (result.ExitCode != 0 || string.IsNullOrWhiteSpace(converted))
        {
            throw new InvalidOperationException("Could not translate the install path for WSL.");
        }
        return converted;
    }

    private CaptureResult RunWslRoot(string distro, string args)
    {
        if (!string.Equals(distro, "RFAtlas", StringComparison.OrdinalIgnoreCase))
        {
            throw new InvalidOperationException("Setup refused to run a command in a distribution other than RF Atlas.");
        }
        return RunCapture(WslPath(), "-d " + distro + " -u root -- " + args);
    }

    private void CreateShortcut(string linkPath, string target, string workDir, string description, string arguments = "")
    {
        string script =
            "$s = New-Object -ComObject WScript.Shell; " +
            "$l = $s.CreateShortcut('" + linkPath.Replace("'", "''") + "'); " +
            "$l.TargetPath = '" + target.Replace("'", "''") + "'; " +
            "$l.WorkingDirectory = '" + workDir.Replace("'", "''") + "'; " +
            "$l.Description = '" + description.Replace("'", "''") + "'; " +
            "$l.Arguments = '" + arguments.Replace("'", "''") + "'; " +
            "$l.IconLocation = '" + target.Replace("'", "''") + ",0'; " +
            "$l.Save()";
        var result = RunCapture(
            Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe"),
            "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -Command \"" + script.Replace("\"", "\\\"") + "\"");
        if (result.ExitCode != 0)
        {
            throw new InvalidOperationException("Failed to create shortcut " + linkPath);
        }
    }

    private static void Download(string url, string dest)
    {
        using (var client = new System.Net.WebClient())
        {
            client.DownloadFile(url, dest);
        }
    }

    private string StatePath()
    {
        return Path.Combine(_programData, "install_state.json");
    }

    private static int StepRank(string step)
    {
        if (step == "payload") return 1;
        if (step == "userdata") return 2;
        if (step == "distro") return 3;
        if (step == "provision") return 4;
        if (step == "complete") return 5;
        return 0;
    }

    private void SaveStep(string step)
    {
        _state.Step = step;
        _state.RebootPending = false;
        _state.LastError = "";
        SaveState();
        _log("install_state=" + step);
        if (step == "payload") Report("Application files extracted.", 30);
        else if (step == "userdata") Report("User-data folders ready.", 40);
        else if (step == "distro") Report("RFAtlas distribution ready.", 50);
        else if (step == "provision") Report("Provisioning complete.", 85);
        else if (step == "complete") Report("Installation complete.", 100);
    }

    private void Report(string stage, int value)
    {
        _progress(stage, value);
        _log(stage);
    }

    internal static string SanitizeLogLine(string message)
    {
        if (string.IsNullOrEmpty(message))
        {
            return "";
        }
        string text = message.Replace("\0", "");
        int cr = text.LastIndexOf('\r');
        if (cr >= 0)
        {
            text = text.Substring(cr + 1);
        }
        text = Regex.Replace(text, @"\x1B\[[0-9;?]*[A-Za-z]", "");
        text = Regex.Replace(text, @"[\u2500-\u257F\u2580-\u259F]+", "");
        text = text.Replace("\uFFFD", "");
        text = text.TrimEnd();
        if (IsIgnorableWslWarning(text))
        {
            return "";
        }
        return text;
    }

    internal static bool IsIgnorableWslWarning(string text)
    {
        if (string.IsNullOrWhiteSpace(text))
        {
            return false;
        }
        string lower = text.ToLowerInvariant();
        if (lower.IndexOf("wsl1 is not supported", StringComparison.Ordinal) >= 0)
        {
            return true;
        }
        if (lower.IndexOf("optional component to use wsl1", StringComparison.Ordinal) >= 0)
        {
            return true;
        }
        if (lower.IndexOf("unc path", StringComparison.Ordinal) >= 0 && lower.IndexOf("wsl", StringComparison.Ordinal) >= 0)
        {
            return true;
        }
        if (lower.IndexOf("failed to translate", StringComparison.Ordinal) >= 0 && lower.IndexOf("unc", StringComparison.Ordinal) >= 0)
        {
            return true;
        }
        return false;
    }

    private void SaveState()
    {
        Directory.CreateDirectory(_programData);
        string json =
            "{\r\n" +
            "  \"step\": \"" + EscapeJson(_state.Step) + "\",\r\n" +
            "  \"mode\": \"" + EscapeJson(_state.Mode) + "\",\r\n" +
            "  \"reboot_pending\": " + (_state.RebootPending ? "true" : "false") + ",\r\n" +
            "  \"last_error\": \"" + EscapeJson(_state.LastError) + "\",\r\n" +
            "  \"setup_path\": \"" + EscapeJson(_state.SetupPath) + "\"\r\n" +
            "}\r\n";
        File.WriteAllText(StatePath(), json, Encoding.UTF8);
    }

    private InstallState LoadState()
    {
        var state = new InstallState();
        string path = StatePath();
        if (!File.Exists(path))
        {
            return state;
        }
        string text = File.ReadAllText(path);
        state.Step = ReadJsonString(text, "step", "none");
        state.Mode = ReadJsonString(text, "mode", "install");
        state.LastError = ReadJsonString(text, "last_error", "");
        state.SetupPath = ReadJsonString(text, "setup_path", "");
        state.RebootPending = text.IndexOf("\"reboot_pending\": true", StringComparison.OrdinalIgnoreCase) >= 0;
        return state;
    }

    private static string ReadJsonString(string text, string key, string fallback)
    {
        string token = "\"" + key + "\": \"";
        int start = text.IndexOf(token, StringComparison.OrdinalIgnoreCase);
        if (start < 0)
        {
            return fallback;
        }
        start += token.Length;
        var builder = new StringBuilder();
        for (int i = start; i < text.Length; i++)
        {
            char ch = text[i];
            if (ch == '\\' && i + 1 < text.Length)
            {
                builder.Append(text[i + 1]);
                i++;
                continue;
            }
            if (ch == '"')
            {
                break;
            }
            builder.Append(ch);
        }
        return builder.ToString();
    }

    private static string EscapeJson(string value)
    {
        return (value ?? "").Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\r", " ").Replace("\n", " ");
    }

    private void RegisterResume()
    {
        string setup = Path.Combine(_resumeDir, "RFAtlas-Setup.exe");
        if (!File.Exists(setup))
        {
            setup = Assembly.GetExecutingAssembly().Location;
        }
        using (RegistryKey key = Registry.LocalMachine.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\RunOnce"))
        {
            if (key == null)
            {
                return;
            }
            key.SetValue("RF AtlasSetupResume", "\"" + setup + "\" /resume");
        }
        _log("Registered reboot continuation: RFAtlas-Setup.exe /resume");
    }

    private void ClearResumeRegistration()
    {
        try
        {
            using (RegistryKey key = Registry.LocalMachine.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\RunOnce", true))
            {
                if (key != null)
                {
                    key.DeleteValue("RF AtlasSetupResume", false);
                }
            }
        }
        catch
        {
        }
    }

    private CaptureResult RunCapture(string file, string args)
    {
        var psi = new ProcessStartInfo
        {
            FileName = file,
            Arguments = args,
            UseShellExecute = false,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            CreateNoWindow = true,
            WindowStyle = ProcessWindowStyle.Hidden,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        if (file.EndsWith("wsl.exe", StringComparison.OrdinalIgnoreCase) || file.EndsWith("\\wsl.exe", StringComparison.OrdinalIgnoreCase) || string.Equals(Path.GetFileName(file), "wsl.exe", StringComparison.OrdinalIgnoreCase))
        {
            psi.EnvironmentVariables["WSL_UTF8"] = "1";
            psi.WorkingDirectory = Environment.SystemDirectory;
        }
        using (var proc = Process.Start(psi))
        {
            if (proc == null)
            {
                return new CaptureResult { ExitCode = 1, Error = "Failed to start " + file };
            }
            var output = new StringBuilder();
            var error = new StringBuilder();
            var outputDone = new ManualResetEvent(false);
            var errorDone = new ManualResetEvent(false);
            proc.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e)
            {
                if (e.Data == null)
                {
                    outputDone.Set();
                    return;
                }
                string line = SanitizeLogLine(e.Data);
                output.AppendLine(line);
                if (!string.IsNullOrWhiteSpace(line))
                {
                    _log(line);
                    if (line.StartsWith("provision_state=", StringComparison.Ordinal))
                    {
                        Report("Provisioning: " + line.Substring("provision_state=".Length), 70);
                    }
                }
            };
            proc.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e)
            {
                if (e.Data == null)
                {
                    errorDone.Set();
                    return;
                }
                string line = SanitizeLogLine(e.Data);
                error.AppendLine(line);
                if (!string.IsNullOrWhiteSpace(line))
                {
                    _log(line);
                }
            };
            proc.BeginOutputReadLine();
            proc.BeginErrorReadLine();
            proc.WaitForExit();
            outputDone.WaitOne(5000);
            errorDone.WaitOne(5000);
            return new CaptureResult { ExitCode = proc.ExitCode, Output = output.ToString(), Error = error.ToString() };
        }
    }

    private sealed class CaptureResult
    {
        public int ExitCode;
        public string Output = "";
        public string Error = "";
    }
}
