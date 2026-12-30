using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

internal static class Program
{
    private const string MutexName = "Global\\RFAtlas.Launcher.SingleInstance";
    private const int AttachParentProcess = -1;
    private static readonly List<string> LogLines = new List<string>();
    private static readonly List<string> LogPaths = new List<string>();
    private static string LogPath = "";
    private static bool ConsoleMode = false;
    private static string LinuxUser = "";
    private static bool InstalledMode = false;

    [DllImport("kernel32.dll")]
    private static extern bool AttachConsole(int dwProcessId);

    [DllImport("kernel32.dll")]
    private static extern bool AllocConsole();

    private static int Main(string[] args)
    {
        try
        {
            string exeDirEarly = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location) ?? ".";
            InstalledMode = File.Exists(Path.Combine(exeDirEarly, "rfatlas_install.json"));
            InitLog();
            return Run(args ?? new string[0]);
        }
        catch (Exception ex)
        {
            if (string.IsNullOrWhiteSpace(LogPath))
            {
                InitLog();
            }
            Fail("Unhandled launcher error: " + ex.Message);
            return 1;
        }
    }

    private static int Run(string[] args)
    {
        bool smoke = HasFlag(args, "--smoke");
        bool recover = HasFlag(args, "--recover");
        bool recoverOnly = recover && HasFlag(args, "--recover-only");
        bool help = HasFlag(args, "--help") || HasFlag(args, "-h");
        bool debug = HasFlag(args, "--console") || HasFlag(args, "--debug");
        string selected = ArgValue(args, "--adapter");
        string distroOverride = ArgValue(args, "--distro");

        InitConsole(debug || smoke || help || recoverOnly);
        string exeDirEarly = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location) ?? ".";
        InstalledMode = File.Exists(Path.Combine(exeDirEarly, "rfatlas_install.json"));
        LinuxUser = InstalledMode ? "rfatlas" : "";
        InitLog();
        Log("RF Atlas launcher starting");
        Log(InstalledMode ? "environment=installed" : "environment=development");
        Log("launcher_log=" + LogPath);
        if (help)
        {
            WriteConsole("RFAtlas.exe [--smoke] [--recover] [--recover-only] [--adapter vid:pid] [--distro name] [--console]");
            return 0;
        }

        bool created;
        using (var mutex = new Mutex(true, MutexName, out created))
        {
            if (!created && !smoke && !recoverOnly)
            {
                Fail("RF Atlas is already running.");
                return 2;
            }

            string exeDir = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location) ?? ".";
            string rfatlasRootWin = FindRFAtlasRoot(exeDir);
            if (rfatlasRootWin == null)
            {
                Fail("Could not locate the RF Atlas installation from the launcher path.");
                return 3;
            }
            Log("rfatlas_root_win=" + rfatlasRootWin);
            AddDevelopmentTreeLog(rfatlasRootWin);

            var config = LoadConfig(InstalledMode
                ? FirstExisting(
                    Path.Combine(exeDir, "rfatlas_launcher.json"),
                    Path.Combine(rfatlasRootWin, "Application", "launcher", "rfatlas_launcher.json"))
                : FirstExisting(
                    Path.Combine(exeDir, "rfatlas_launcher.local.json"),
                    Path.Combine(rfatlasRootWin, "Application", "launcher", "rfatlas_launcher.local.json"),
                    Path.Combine(exeDir, "rfatlas_launcher.json"),
                    Path.Combine(rfatlasRootWin, "Application", "launcher", "rfatlas_launcher.json")));
            var table = LoadCompatibility(FirstExisting(
                Path.Combine(exeDir, "hardware_compatibility.json"),
                Path.Combine(rfatlasRootWin, "Application", "launcher", "hardware_compatibility.json")));
            if (table.Count == 0)
            {
                Fail("Hardware compatibility table is missing or empty.");
                return 4;
            }
            Log("compatibility_entries=" + table.Count);

            string wsl = FindOnPath("wsl.exe") ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "wsl.exe");
            if (!File.Exists(wsl))
            {
                Fail("WSL is not installed or wsl.exe was not found.");
                return 5;
            }

            string distro = FirstNonEmpty(distroOverride, config.WslDistro, Environment.GetEnvironmentVariable("RFATLAS_WSL_DISTRO"));
            if (string.IsNullOrWhiteSpace(distro))
            {
                Fail("No WSL distribution is configured. RF Atlas will not select a distribution automatically.");
                return 6;
            }
            if (InstalledMode && !string.Equals(distro, "RFAtlas", StringComparison.OrdinalIgnoreCase))
            {
                Fail("Installed RF Atlas must use the dedicated RFAtlas distribution.");
                return 6;
            }
            if (!InstalledMode && string.Equals(distro, "RFAtlas", StringComparison.OrdinalIgnoreCase))
            {
                Fail("Development RF Atlas must not use the installed RFAtlas distribution.");
                return 6;
            }
            Log("wsl_distro=" + distro);
            if (!string.IsNullOrWhiteSpace(LinuxUser))
            {
                Log("wsl_user=" + LinuxUser);
            }
            if (!DistroExists(wsl, distro))
            {
                Fail("Configured WSL distribution was not found: " + distro);
                return 6;
            }

            string rfatlasRootWsl = WindowsPathToWsl(wsl, distro, rfatlasRootWin);
            if (string.IsNullOrWhiteSpace(rfatlasRootWsl))
            {
                Fail("Could not convert the RF Atlas path for WSL.");
                return 7;
            }
            Log("rfatlas_root_wsl=" + rfatlasRootWsl);

            if (!CheckWslDependencies(wsl, distro, rfatlasRootWsl))
            {
                return 8;
            }

            string usbipd = FindUsbipd();
            UsbSelection usb = SelectAdapter(usbipd, table, FirstNonEmpty(selected, config.SelectedVidPid));
            if (usb.Error != null)
            {
                Fail(usb.Error);
                return 9;
            }

            if (usb.Device != null)
            {
                Log("selected_adapter=" + usb.Device.VidPid + " busid=" + usb.Device.BusId + " state=" + usb.Device.State);
                if (!EnsureUsbAttached(usbipd, usb.Device, recover, distro))
                {
                    Fail("USB attachment failed for " + usb.Device.VidPid + ". See the launcher log.");
                    return 10;
                }
                if (!EnsureHardwarePermissions(wsl, distro, rfatlasRootWsl))
                {
                    Fail("Restricted RF hardware permissions could not be installed.");
                    return 13;
                }
            }
            else
            {
                Log("compatible_adapter=none; continuing without specialised RF hardware");
            }

            string prepareMode = recover ? "recover" : (smoke ? "check" : "init");
            int prepareCode = RunWslPrepare(wsl, distro, rfatlasRootWsl, prepareMode);
            if (prepareCode != 0)
            {
                if (usb.Device == null)
                {
                    Log("WSL hardware prepare reported a problem, but no compatible adapter is selected. Connection-only startup remains allowed.");
                }
                else if (!smoke)
                {
                    Fail("WSL hardware initialization failed.");
                    return 11;
                }
            }

            if (!EnsureGuiUser(wsl, distro))
            {
                Fail("RF Atlas GUI must run as a normal Linux user.");
                return 15;
            }

            if (smoke)
            {
                if (!CheckPermissionSmoke(wsl, distro, usb.Device != null))
                {
                    Fail("Permission smoke check failed.");
                    return 14;
                }
                Log("smoke_result=ok");
                WriteConsole("RF Atlas launcher smoke test passed.");
                WriteConsole("Log: " + LogPath);
                return 0;
            }

            if (recoverOnly)
            {
                Log("recover_only=complete");
                return prepareCode == 0 || usb.Device == null ? 0 : 11;
            }

            return LaunchRFAtlas(wsl, distro, rfatlasRootWsl, exeDir);
        }
    }

    private static int LaunchRFAtlas(string wsl, string distro, string rfatlasRootWsl, string exeDir)
    {
        string app = rfatlasRootWsl.TrimEnd('/') + "/Application";
        string exePath = Path.Combine(exeDir, "RFAtlas.exe");
        string python = ResolveWslPython(wsl, distro, rfatlasRootWsl);
        var psi = new ProcessStartInfo
        {
            FileName = wsl,
            Arguments = WslUserPrefix(distro) + " --cd " + Quote(app) + " -- " + QuoteWslArg(python) + " -m rfatlas",
            UseShellExecute = false,
            CreateNoWindow = true,
            WindowStyle = ProcessWindowStyle.Hidden,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
            WorkingDirectory = Environment.SystemDirectory,
        };
        psi.EnvironmentVariables["WSL_UTF8"] = "1";
        psi.EnvironmentVariables["RFATLAS_ROOT"] = rfatlasRootWsl;
        psi.EnvironmentVariables["RFATLAS_WINDOWS_LAUNCHER"] = "1";
        psi.EnvironmentVariables["RFATLAS_LAUNCHER_EXE"] = exePath;
        psi.EnvironmentVariables["RFATLAS_DRIVER_PROFILE"] = "phase037";
        ApplyInstalledUserPaths(psi, exeDir, wsl, distro);
        string wslEnv = psi.EnvironmentVariables["WSLENV"] ?? "";
        string[] needed = { "RFATLAS_ROOT/u", "RFATLAS_WINDOWS_LAUNCHER/u", "RFATLAS_LAUNCHER_EXE/u", "RFATLAS_DRIVER_PROFILE/u", "RFATLAS_USER_DATA/u", "RFATLAS_SETTINGS/u", "RFATLAS_LOG_DIR/u" };
        foreach (string item in needed)
        {
            if (wslEnv.IndexOf(item, StringComparison.OrdinalIgnoreCase) < 0)
            {
                wslEnv = string.IsNullOrWhiteSpace(wslEnv) ? item : wslEnv + ":" + item;
            }
        }
        psi.EnvironmentVariables["WSLENV"] = wslEnv;
        Log("launch=" + psi.FileName + " " + psi.Arguments);
        using (var proc = new Process())
        {
            proc.StartInfo = psi;
            var stdout = new StringBuilder();
            var stderr = new StringBuilder();
            proc.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e)
            {
                if (e.Data != null)
                {
                    stdout.AppendLine(e.Data);
                }
            };
            proc.ErrorDataReceived += delegate(object sender, DataReceivedEventArgs e)
            {
                if (e.Data != null)
                {
                    stderr.AppendLine(e.Data);
                }
            };
            if (!proc.Start())
            {
                Fail("Failed to start RF Atlas in WSL.");
                return 12;
            }
            proc.BeginOutputReadLine();
            proc.BeginErrorReadLine();
            proc.WaitForExit();
            string outText = stdout.ToString().Trim();
            string errText = stderr.ToString().Trim();
            if (!string.IsNullOrWhiteSpace(outText))
            {
                Log("rfatlas_stdout=" + outText);
            }
            if (!string.IsNullOrWhiteSpace(errText))
            {
                Log("rfatlas_stderr=" + errText);
            }
            Log("rfatlas_exit=" + proc.ExitCode);
            return proc.ExitCode;
        }
    }

    private static string ResolveWslPython(string wsl, string distro, string rfatlasRootWsl)
    {
        string local = rfatlasRootWsl.TrimEnd('/') + "/Application/.venv/bin/python";
        string managed = "/opt/rfatlas/venv/bin/python";
        var result = RunWslCapture(wsl, WslUserPrefix(distro) + " -- bash -lc " + Quote("if [ -x " + QuoteSh(local) + " ]; then echo " + QuoteSh(local) + "; elif [ -x " + QuoteSh(managed) + " ]; then echo " + QuoteSh(managed) + "; fi"));
        string python = (result.Output ?? "").Trim();
        return string.IsNullOrWhiteSpace(python) ? local : python;
    }

    private static void ApplyInstalledUserPaths(ProcessStartInfo psi, string exeDir, string wsl, string distro)
    {
        string marker = Path.Combine(exeDir, "rfatlas_install.json");
        if (!File.Exists(marker))
        {
            return;
        }
        string documents = Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
        string localApp = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "RF Atlas", "installed");
        string userDataWin = Path.Combine(documents, "RF Atlas");
        string legacyUserDataWin = Path.Combine(documents, "WRDT");
        if (!Directory.Exists(userDataWin) && Directory.Exists(legacyUserDataWin))
        {
            userDataWin = legacyUserDataWin;
        }
        string settingsWin = Path.Combine(localApp, "settings");
        string logsWin = Path.Combine(localApp, "logs");
        Directory.CreateDirectory(userDataWin);
        foreach (string name in new[] { "FloorPlans", "Surveys", "Sessions", "ConnectionDiagnostics", "Exports", "Reports" })
        {
            Directory.CreateDirectory(Path.Combine(userDataWin, name));
        }
        Directory.CreateDirectory(settingsWin);
        Directory.CreateDirectory(logsWin);
        psi.EnvironmentVariables["RFATLAS_USER_DATA"] = WindowsPathToWsl(wsl, distro, userDataWin);
        psi.EnvironmentVariables["RFATLAS_SETTINGS"] = WindowsPathToWsl(wsl, distro, settingsWin);
        psi.EnvironmentVariables["RFATLAS_LOG_DIR"] = WindowsPathToWsl(wsl, distro, logsWin);
    }

    private static bool CheckWslDependencies(string wsl, string distro, string rfatlasRootWsl)
    {
        string python = ResolveWslPython(wsl, distro, rfatlasRootWsl);
        string module = rfatlasRootWsl.TrimEnd('/') + "/Builds/Phase037/8852cu.ko";
        string script = rfatlasRootWsl.TrimEnd('/') + "/Application/launcher/wsl_prepare.sh";
        string cmd = "test -x " + QuoteSh(python) + " && test -f " + QuoteSh(module) + " && test -f " + QuoteSh(script) + " && test -x /usr/sbin/iw && command -v iw >/dev/null && command -v lsusb >/dev/null && command -v ip >/dev/null && echo deps_ok";
        var result = RunWslCapture(wsl, WslUserPrefix(distro) + " -- bash -lc " + Quote(cmd));
        Log(result.Output.Trim());
        if (result.ExitCode != 0 || result.Output.IndexOf("deps_ok", StringComparison.Ordinal) < 0)
        {
            Fail("Required WSL dependencies are missing. Need the application Python environment, Phase037 module, launcher helper and iw.");
            return false;
        }
        return true;
    }

    private static bool EnsureHardwarePermissions(string wsl, string distro, string rfatlasRootWsl)
    {
        var userResult = RunWslCapture(wsl, WslUserPrefix(distro) + " -- whoami");
        string user = (userResult.Output ?? "").Trim();
        if (string.IsNullOrWhiteSpace(user) || user == "root")
        {
            Log("hardware_permissions=missing_normal_user");
            return false;
        }
        string helper = "/usr/local/lib/rfatlas/rfatlas-hw-helper";
        string ping = "sudo -n " + QuoteSh(helper) + " ping";
        if (TrustedInstallValid(wsl, distro))
        {
            var ready = RunWslCapture(wsl, WslUserPrefix(distro) + " -- bash -lc " + Quote(ping));
            if (ready.ExitCode == 0 && (ready.Output ?? "").IndexOf("ok", StringComparison.Ordinal) >= 0)
            {
                Log("hardware_permissions=ready user=" + user);
                return true;
            }
        }
        if (!InstalledMode && LegacyTrustedInstallValid(wsl, distro))
        {
            Log("hardware_permissions=legacy_wrdt_present; installing RF Atlas helper beside it");
        }
        string userInstaller = rfatlasRootWsl.TrimEnd('/') + "/Application/launcher/install_hw_permissions.sh";
        string installer = userInstaller;
        string install = "bash " + QuoteSh(installer) + " " + QuoteSh(user) + " " + QuoteSh(rfatlasRootWsl);
        var installed = RunWslCapture(wsl, "-d " + QuoteDistro(distro) + " -u root -- bash -lc " + Quote(install));
        Log((installed.Output ?? "").Trim());
        if (!string.IsNullOrWhiteSpace(installed.Error))
        {
            Log(installed.Error.Trim());
        }
        var verify = RunWslCapture(wsl, WslUserPrefix(distro) + " -- bash -lc " + Quote(ping));
        bool ok = verify.ExitCode == 0 && (verify.Output ?? "").IndexOf("ok", StringComparison.Ordinal) >= 0;
        if (!ok && !InstalledMode && LegacyTrustedInstallValid(wsl, distro))
        {
            string legacyHelper = "/usr/local/lib/wrdt/wrdt-hw-helper";
            var legacyPing = RunWslCapture(wsl, WslUserPrefix(distro) + " -- bash -lc " + Quote("sudo -n " + QuoteSh(legacyHelper) + " ping"));
            if (legacyPing.ExitCode == 0 && (legacyPing.Output ?? "").IndexOf("ok", StringComparison.Ordinal) >= 0)
            {
                Log("hardware_permissions=legacy_wrdt_fallback user=" + user);
                return true;
            }
        }
        Log(ok ? "hardware_permissions=installed user=" + user : "hardware_permissions=failed");
        return ok;
    }

    private static bool TrustedInstallValid(string wsl, string distro)
    {
        string cmd =
            "test -f /usr/local/lib/rfatlas/rfatlas-hw-helper && " +
            "test ! -L /usr/local/lib/rfatlas/rfatlas-hw-helper && " +
            "test -x /usr/local/lib/rfatlas/rfatlas-hw-helper && " +
            "test \"$(stat -c '%u:%g' /usr/local/lib/rfatlas/rfatlas-hw-helper)\" = 0:0 && " +
            "test -f /usr/local/lib/rfatlas/modules/Phase037/8852cu.ko && " +
            "test ! -L /usr/local/lib/rfatlas/modules/Phase037/8852cu.ko && " +
            "test \"$(stat -c '%u:%g' /usr/local/lib/rfatlas/modules/Phase037/8852cu.ko)\" = 0:0 && " +
            "test -x /usr/local/lib/rfatlas/install_hw_permissions.sh && " +
            "test \"$(sha256sum /usr/local/lib/rfatlas/rfatlas-hw-helper | awk '{print $1}')\" = 3fb2fccb1f47c77301eceac98307a68244a4b873ee7185c79ab94b0b32fe6569 && " +
            "test \"$(sha256sum /usr/local/lib/rfatlas/modules/Phase037/8852cu.ko | awk '{print $1}')\" = 2dd60525d4d31256d1e07d497c497e5d240585c6a54f673b21349d2e9a2dcf78 && " +
            "echo trusted_ok";
        var result = RunWslCapture(wsl, WslUserPrefix(distro) + " -- bash -lc " + Quote(cmd));
        return result.ExitCode == 0 && (result.Output ?? "").IndexOf("trusted_ok", StringComparison.Ordinal) >= 0;
    }

    private static bool LegacyTrustedInstallValid(string wsl, string distro)
    {
        if (InstalledMode)
        {
            return false;
        }
        string cmd =
            "test -f /usr/local/lib/wrdt/wrdt-hw-helper && " +
            "test ! -L /usr/local/lib/wrdt/wrdt-hw-helper && " +
            "test -x /usr/local/lib/wrdt/wrdt-hw-helper && " +
            "test \"$(stat -c '%u:%g' /usr/local/lib/wrdt/wrdt-hw-helper)\" = 0:0 && " +
            "test \"$(sha256sum /usr/local/lib/wrdt/wrdt-hw-helper | awk '{print $1}')\" = 7139190fc9442c428ba9b916b4f748799e8382b4d2c71d7eb59a98cd795c7065 && " +
            "test -f /usr/local/lib/wrdt/modules/Phase037/8852cu.ko && " +
            "test ! -L /usr/local/lib/wrdt/modules/Phase037/8852cu.ko && " +
            "test \"$(stat -c '%u:%g' /usr/local/lib/wrdt/modules/Phase037/8852cu.ko)\" = 0:0 && " +
            "test \"$(sha256sum /usr/local/lib/wrdt/modules/Phase037/8852cu.ko | awk '{print $1}')\" = 2dd60525d4d31256d1e07d497c497e5d240585c6a54f673b21349d2e9a2dcf78 && " +
            "echo legacy_trusted_ok";
        var result = RunWslCapture(wsl, WslUserPrefix(distro) + " -- bash -lc " + Quote(cmd));
        return result.ExitCode == 0 && (result.Output ?? "").IndexOf("legacy_trusted_ok", StringComparison.Ordinal) >= 0;
    }

    private static string ResolveHelperPath(string wsl, string distro)
    {
        if (TrustedInstallValid(wsl, distro))
        {
            return "/usr/local/lib/rfatlas/rfatlas-hw-helper";
        }
        if (!InstalledMode && LegacyTrustedInstallValid(wsl, distro))
        {
            return "/usr/local/lib/wrdt/wrdt-hw-helper";
        }
        return "/usr/local/lib/rfatlas/rfatlas-hw-helper";
    }

    private static bool EnsureGuiUser(string wsl, string distro)
    {
        var userResult = RunWslCapture(wsl, WslUserPrefix(distro) + " -- id -u");
        string uid = (userResult.Output ?? "").Trim();
        Log("gui_user_uid=" + uid);
        if (uid == "0" || string.IsNullOrWhiteSpace(uid))
        {
            Log("gui_user=root_or_missing");
            return false;
        }
        if (InstalledMode)
        {
            var nameResult = RunWslCapture(wsl, WslUserPrefix(distro) + " -- whoami");
            string name = (nameResult.Output ?? "").Trim();
            Log("gui_user_name=" + name);
            if (!string.Equals(name, "rfatlas", StringComparison.Ordinal))
            {
                Log("gui_user=installed_user_mismatch");
                return false;
            }
        }
        return true;
    }

    private static bool CheckPermissionSmoke(string wsl, string distro, bool hardwareSelected)
    {
        var userResult = RunWslCapture(wsl, WslUserPrefix(distro) + " -- id -u");
        string uid = (userResult.Output ?? "").Trim();
        Log("gui_user_uid=" + uid);
        if (uid == "0")
        {
            Log("permission_smoke=gui_must_not_run_as_root");
            return false;
        }
        var unrestricted = RunWslCapture(wsl, WslUserPrefix(distro) + " -- bash -lc " + Quote("sudo -n true"));
        if (unrestricted.ExitCode == 0)
        {
            Log("permission_smoke=unrestricted_sudo_present");
            return false;
        }
        Log("permission_smoke=unrestricted_sudo_denied");
        if (!hardwareSelected)
        {
            Log("permission_smoke=connection_only");
            return true;
        }
        string helper = ResolveHelperPath(wsl, distro);
        var ping = RunWslCapture(wsl, WslUserPrefix(distro) + " -- bash -lc " + Quote("sudo -n " + QuoteSh(helper) + " ping"));
        if (ping.ExitCode != 0 || (ping.Output ?? "").IndexOf("ok", StringComparison.Ordinal) < 0)
        {
            Log("permission_smoke=helper_ping_failed");
            return false;
        }
        Log("permission_smoke=helper_ok");
        return true;
    }

    private static int RunWslPrepare(string wsl, string distro, string rfatlasRootWsl, string mode)
    {
        string script = rfatlasRootWsl.TrimEnd('/') + "/Application/launcher/wsl_prepare.sh";
        string table = rfatlasRootWsl.TrimEnd('/') + "/Application/launcher/hardware_compatibility.json";
        string inner = "RFATLAS_ROOT=" + QuoteSh(rfatlasRootWsl) + " RFATLAS_COMPAT_TABLE=" + QuoteSh(table) + " RFATLAS_DRIVER_PROFILE=phase037 bash " + QuoteSh(script) + " " + mode;
        var result = RunWslCapture(wsl, WslUserPrefix(distro) + " -- bash -lc " + Quote(inner));
        Log(result.Output.Trim());
        if (!string.IsNullOrWhiteSpace(result.Error))
        {
            Log(result.Error.Trim());
        }
        return result.ExitCode;
    }

    private static UsbSelection SelectAdapter(string usbipd, List<AdapterInfo> table, string selectedVidPid)
    {
        var selection = new UsbSelection();
        if (string.IsNullOrWhiteSpace(usbipd) || !File.Exists(usbipd))
        {
            Log("usbipd=missing; RF USB attach skipped");
            return selection;
        }
        var listed = ListUsbipd(usbipd);
        var compatible = listed.Where(d => table.Any(a => a.VidPid == d.VidPid)).ToList();
        Log("usbipd_devices=" + listed.Count + " compatible=" + compatible.Count);
        foreach (var device in listed)
        {
            bool known = table.Any(a => a.VidPid == device.VidPid);
            Log("usb " + device.BusId + " " + device.VidPid + " " + device.State + (known ? " compatible" : " unsupported"));
        }

        if (!string.IsNullOrWhiteSpace(selectedVidPid))
        {
            string want = NormalizeVidPid(selectedVidPid);
            var match = compatible.Where(d => d.VidPid == want).ToList();
            if (match.Count == 0)
            {
                selection.Error = "Selected adapter " + want + " is not connected or is not in the compatibility table.";
                return selection;
            }
            if (match.Count > 1)
            {
                selection.Error = "Selected adapter " + want + " matches more than one USB device. Disconnect extras or attach manually.";
                return selection;
            }
            selection.Device = match[0];
            return selection;
        }

        if (compatible.Count == 0)
        {
            return selection;
        }
        if (compatible.Count > 1)
        {
            selection.Error = "More than one compatible adapter is connected. Start RF Atlas with --adapter vid:pid to select one.";
            return selection;
        }
        selection.Device = compatible[0];
        return selection;
    }

    private static bool EnsureUsbAttached(string usbipd, UsbDevice device, bool recover, string distro)
    {
        if (recover && string.Equals(device.State, "Attached", StringComparison.OrdinalIgnoreCase))
        {
            Log("recover_usb=detach " + device.BusId);
            var detach = RunUsbipdElevatedIfNeeded(usbipd, "detach --busid " + device.BusId);
            if (detach.ExitCode != 0)
            {
                Log(detach.Output + detach.Error);
            }
            device.State = "Shared";
        }

        if (!string.Equals(device.State, "Attached", StringComparison.OrdinalIgnoreCase)
            && !string.Equals(device.State, "Shared", StringComparison.OrdinalIgnoreCase))
        {
            Log("usb_bind=" + device.BusId);
            var bind = RunUsbipdElevatedIfNeeded(usbipd, "bind --busid " + device.BusId);
            if (bind.ExitCode != 0)
            {
                Log(bind.Output + bind.Error);
                return false;
            }
        }

        if (!string.Equals(device.State, "Attached", StringComparison.OrdinalIgnoreCase) || recover)
        {
            Log("usb_attach=" + device.BusId + " distro=" + distro);
            var attach = RunUsbipdElevatedIfNeeded(usbipd, "attach --wsl " + distro + " --busid " + device.BusId);
            if (attach.ExitCode != 0)
            {
                Log(attach.Output + attach.Error);
                return false;
            }
        }
        else
        {
            Log("usb_attach=already_attached distro_target=" + distro);
        }
        return true;
    }

    private static List<UsbDevice> ListUsbipd(string usbipd)
    {
        var result = RunCapture(usbipd, "list");
        var devices = new List<UsbDevice>();
        var rx = new Regex(@"^\s*(\d+-\d+)\s+([0-9a-fA-F]{4}:[0-9a-fA-F]{4})\s+(.+?)\s{2,}(\S.*?)\s*$");
        foreach (string raw in (result.Output ?? "").Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries))
        {
            var m = rx.Match(raw);
            if (!m.Success)
            {
                continue;
            }
            devices.Add(new UsbDevice
            {
                BusId = m.Groups[1].Value,
                VidPid = NormalizeVidPid(m.Groups[2].Value),
                Name = m.Groups[3].Value.Trim(),
                State = m.Groups[4].Value.Trim(),
            });
        }
        return devices;
    }

    private static List<AdapterInfo> LoadCompatibility(string path)
    {
        var list = new List<AdapterInfo>();
        if (!File.Exists(path))
        {
            return list;
        }
        var serializer = new JavaScriptSerializer();
        var root = serializer.Deserialize<Dictionary<string, object>>(File.ReadAllText(path));
        var adapters = root != null && root.ContainsKey("adapters") ? root["adapters"] as System.Collections.ArrayList : null;
        if (adapters == null)
        {
            return list;
        }
        foreach (var item in adapters)
        {
            var row = item as Dictionary<string, object>;
            if (row == null)
            {
                continue;
            }
            list.Add(new AdapterInfo
            {
                VidPid = NormalizeVidPid(Convert.ToString(row["vid"]) + ":" + Convert.ToString(row["pid"])),
                Name = Convert.ToString(row["name"]),
                Status = Convert.ToString(row["status"]),
            });
        }
        return list;
    }

    private static LauncherConfig LoadConfig(string path)
    {
        var config = new LauncherConfig();
        if (!File.Exists(path))
        {
            return config;
        }
        var serializer = new JavaScriptSerializer();
        var root = serializer.Deserialize<Dictionary<string, object>>(File.ReadAllText(path));
        if (root == null)
        {
            return config;
        }
        if (root.ContainsKey("wsl_distro"))
        {
            config.WslDistro = Convert.ToString(root["wsl_distro"]);
        }
        if (root.ContainsKey("selected_vid_pid"))
        {
            config.SelectedVidPid = Convert.ToString(root["selected_vid_pid"]);
        }
        return config;
    }

    private static string FirstExisting(params string[] paths)
    {
        foreach (string path in paths)
        {
            if (!string.IsNullOrWhiteSpace(path) && File.Exists(path))
            {
                return path;
            }
        }
        return paths.Length > 0 ? paths[0] : "";
    }

    private static string FindRFAtlasRoot(string start)
    {
        var dir = new DirectoryInfo(start);
        while (dir != null)
        {
            string app = Path.Combine(dir.FullName, "Application", "rfatlas", "__main__.py");
            string module = Path.Combine(dir.FullName, "Builds", "Phase037", "8852cu.ko");
            if (File.Exists(app) && File.Exists(module))
            {
                return dir.FullName;
            }
            dir = dir.Parent;
        }
        return null;
    }

    private static bool DistroExists(string wsl, string distro)
    {
        var result = RunWslCapture(wsl, "-l -q");
        string text = (result.Output ?? "").Replace("\0", "");
        return text.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries)
            .Select(s => s.Trim().TrimStart('*').Trim())
            .Any(s => string.Equals(s, distro, StringComparison.OrdinalIgnoreCase));
    }

    private static string WindowsPathToWsl(string wsl, string distro, string windowsPath)
    {
        string normalized = windowsPath.Replace('/', '\\');
        string[] prefixes = { @"\\wsl.localhost\", @"\\wsl$\" };
        foreach (string prefix in prefixes)
        {
            if (normalized.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
            {
                string rest = normalized.Substring(prefix.Length);
                int slash = rest.IndexOf('\\');
                if (slash >= 0)
                {
                    return "/" + rest.Substring(slash + 1).Replace('\\', '/');
                }
            }
        }
        var result = RunWslCapture(wsl, WslUserPrefix(distro) + " -- wslpath -a -u " + Quote(windowsPath));
        return (result.Output ?? "").Trim();
    }

    private static string FindUsbipd()
    {
        string pf = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
        string candidate = Path.Combine(pf, "usbipd-win", "usbipd.exe");
        if (File.Exists(candidate))
        {
            return candidate;
        }
        string fromPath = FindOnPath("usbipd.exe");
        if (!string.IsNullOrEmpty(fromPath) && fromPath.EndsWith("usbipd.exe", StringComparison.OrdinalIgnoreCase))
        {
            return fromPath;
        }
        return null;
    }

    private static string FindOnPath(string name)
    {
        string path = Environment.GetEnvironmentVariable("PATH") ?? "";
        foreach (string dir in path.Split(Path.PathSeparator))
        {
            try
            {
                string candidate = Path.Combine(dir.Trim('"'), name);
                if (File.Exists(candidate))
                {
                    return candidate;
                }
            }
            catch
            {
            }
        }
        return null;
    }

    private static CaptureResult RunUsbipd(string usbipd, string args)
    {
        return RunCapture(usbipd, args);
    }

    private static CaptureResult RunUsbipdElevatedIfNeeded(string usbipd, string args)
    {
        var first = RunCapture(usbipd, args);
        if (first.ExitCode == 0)
        {
            return first;
        }
        if (IsAdministrator())
        {
            return first;
        }
        Log("usbipd command requires elevation; existing usbipd-win will be reused");
        return RunElevated(usbipd, args);
    }

    private static CaptureResult RunElevated(string file, string args)
    {
        var psi = new ProcessStartInfo
        {
            FileName = file,
            Arguments = args,
            WorkingDirectory = Path.GetDirectoryName(file) ?? "",
            UseShellExecute = true,
            Verb = "runas",
            WindowStyle = ProcessWindowStyle.Hidden,
        };
        try
        {
            using (var proc = Process.Start(psi))
            {
                if (proc == null)
                {
                    return new CaptureResult { ExitCode = 1, Error = "Elevation was cancelled." };
                }
                proc.WaitForExit();
                return new CaptureResult { ExitCode = proc.ExitCode };
            }
        }
        catch (Exception ex)
        {
            return new CaptureResult { ExitCode = 1, Error = ex.Message };
        }
    }

    private static bool IsAdministrator()
    {
        using (var identity = WindowsIdentity.GetCurrent())
        {
            return new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator);
        }
    }

    private static CaptureResult RunWslCapture(string wsl, string args)
    {
        return RunCapture(wsl, args, Encoding.UTF8, true);
    }

    private static CaptureResult RunCapture(string file, string args)
    {
        return RunCapture(file, args, Encoding.UTF8, false);
    }

    private static CaptureResult RunCapture(string file, string args, Encoding encoding, bool wslUtf8)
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
            StandardOutputEncoding = encoding,
            StandardErrorEncoding = encoding,
        };
        if (wslUtf8)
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
            string output = proc.StandardOutput.ReadToEnd();
            string error = proc.StandardError.ReadToEnd();
            proc.WaitForExit();
            if (LooksUtf16(output))
            {
                output = output.Replace("\0", "");
            }
            return new CaptureResult { ExitCode = proc.ExitCode, Output = output ?? "", Error = error ?? "" };
        }
    }

    private static bool LooksUtf16(string text)
    {
        return !string.IsNullOrEmpty(text) && text.IndexOf('\0') >= 0;
    }

    private static string WslUserPrefix(string distro)
    {
        string args = "-d " + QuoteDistro(distro);
        if (!string.IsNullOrWhiteSpace(LinuxUser))
        {
            args += " -u " + LinuxUser;
        }
        return args;
    }

    private static void InitLog()
    {
        string localApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string mode = InstalledMode ? "installed" : "development";
        AddLogPath(Path.Combine(localApp, "RF Atlas", mode, "launcher.log"));
        AddLogPath(Path.Combine(localApp, "RFAtlas", mode, "launcher.log"));
        LogPath = LogPaths.Count > 0 ? LogPaths[0] : "";
    }

    private static void AddDevelopmentTreeLog(string rfatlasRootWin)
    {
        if (InstalledMode || string.IsNullOrWhiteSpace(rfatlasRootWin))
        {
            return;
        }
        AddLogPath(Path.Combine(rfatlasRootWin, "Logs", "launcher.log"));
        Log("development_tree_log=" + Path.Combine(rfatlasRootWin, "Logs", "launcher.log"));
    }

    private static void AddLogPath(string path)
    {
        if (string.IsNullOrWhiteSpace(path))
        {
            return;
        }
        try
        {
            string directory = Path.GetDirectoryName(path);
            if (!string.IsNullOrWhiteSpace(directory))
            {
                Directory.CreateDirectory(directory);
            }
            bool added = false;
            if (!LogPaths.Contains(path))
            {
                LogPaths.Add(path);
                added = true;
            }
            if (string.IsNullOrWhiteSpace(LogPath))
            {
                LogPath = path;
            }
            if (added && LogLines.Count > 0)
            {
                foreach (string line in LogLines)
                {
                    File.AppendAllText(path, line + Environment.NewLine);
                }
            }
        }
        catch
        {
        }
    }

    private static void Log(string message)
    {
        string line = DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " " + message;
        LogLines.Add(line);
        if (LogPaths.Count == 0 && !string.IsNullOrWhiteSpace(LogPath))
        {
            LogPaths.Add(LogPath);
        }
        foreach (string path in LogPaths)
        {
            try
            {
                File.AppendAllText(path, line + Environment.NewLine);
            }
            catch
            {
            }
        }
        WriteConsole(message);
    }

    private static void Fail(string message)
    {
        if (LogPaths.Count == 0)
        {
            InitLog();
        }
        Log("ERROR: " + message);
        if (ConsoleMode)
        {
            try
            {
                Console.Error.WriteLine(message);
            }
            catch
            {
            }
        }
        else
        {
            try
            {
                MessageBox.Show(message, "RF Atlas", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            catch
            {
            }
        }
    }

    private static void InitConsole(bool enable)
    {
        ConsoleMode = enable;
        try
        {
            if (!AttachConsole(AttachParentProcess) && enable)
            {
                AllocConsole();
            }
            Console.SetOut(new StreamWriter(Console.OpenStandardOutput()) { AutoFlush = true });
            Console.SetError(new StreamWriter(Console.OpenStandardError()) { AutoFlush = true });
        }
        catch
        {
        }
    }

    private static void WriteConsole(string message)
    {
        if (!ConsoleMode)
        {
            return;
        }
        try
        {
            Console.WriteLine(message);
        }
        catch
        {
        }
    }

    private static bool HasFlag(string[] args, string flag)
    {
        return args.Any(a => string.Equals(a, flag, StringComparison.OrdinalIgnoreCase));
    }

    private static string ArgValue(string[] args, string name)
    {
        for (int i = 0; i < args.Length - 1; i++)
        {
            if (string.Equals(args[i], name, StringComparison.OrdinalIgnoreCase))
            {
                return args[i + 1];
            }
        }
        return "";
    }

    private static string FirstNonEmpty(params string[] values)
    {
        foreach (string value in values)
        {
            if (!string.IsNullOrWhiteSpace(value))
            {
                return value.Trim();
            }
        }
        return "";
    }

    private static string NormalizeVidPid(string value)
    {
        return (value ?? "").Trim().ToLowerInvariant();
    }

    private static string Quote(string value)
    {
        return "\"" + (value ?? "").Replace("\"", "\\\"") + "\"";
    }

    private static string QuoteWslArg(string value)
    {
        string text = value ?? "";
        if (text.IndexOfAny(new[] { ' ', '\t', '"' }) >= 0)
        {
            return Quote(text);
        }
        return text;
    }

    private static string QuoteDistro(string value)
    {
        string text = value ?? "";
        if (text.IndexOf(' ') >= 0)
        {
            return Quote(text);
        }
        return text;
    }

    private static string QuoteSh(string value)
    {
        return "'" + (value ?? "").Replace("'", "'\\''") + "'";
    }

    private sealed class AdapterInfo
    {
        public string VidPid;
        public string Name;
        public string Status;
    }

    private sealed class UsbDevice
    {
        public string BusId;
        public string VidPid;
        public string Name;
        public string State;
    }

    private sealed class UsbSelection
    {
        public UsbDevice Device;
        public string Error;
    }

    private sealed class LauncherConfig
    {
        public string WslDistro = "";
        public string SelectedVidPid = "";
    }

    private sealed class CaptureResult
    {
        public int ExitCode;
        public string Output = "";
        public string Error = "";
    }
}
