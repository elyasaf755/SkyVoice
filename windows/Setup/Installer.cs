using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using Microsoft.Win32;

namespace SkyVoice;

sealed class InstallOptions
{
    public string Folder = Installation.Folder ?? Paths.DefaultInstall;
    public bool Hebrew, Kokoro, Autostart, Desktop;
    public bool Download = true;

    /// <summary>Whether anything has to be downloaded: English is part of the installer.</summary>
    public bool Downloads => Download && (Hebrew || Kokoro);

    /// <summary>The choices on the command line, on top of those of an earlier installation.</summary>
    public static InstallOptions From(Arguments arguments) => new()
    {
        Folder = arguments.Value("folder") ?? Installation.Folder ?? Paths.DefaultInstall,
        Hebrew = arguments.Has("hebrew") || Installer.HebrewWasOn,
        Kokoro = arguments.Has("kokoro"),
        Autostart = arguments.Has("autostart") || SkyVoice.Autostart.IsOn,
        Desktop = arguments.Has("desktop") || File.Exists(Shortcuts.Desktop),
        Download = !arguments.Has("offline"),
    };
}

/// <summary>What the installer or uninstaller is doing, and how much of it is done, from 0 to 1.</summary>
sealed class Step
{
    public Step(string text, double share, string details = "", bool timed = false) =>
        (Text, Share, Details, Timed) = (text, share, details, timed);

    public string Text { get; }
    public double Share { get; }
    public string Details { get; }

    /// <summary>Whether this cannot be measured, so that the time it has taken is shown instead.</summary>
    public bool Timed { get; }

    public static string Amount(double done, double total) => $"{done / 1e6:N0} of {total / 1e6:N0} MB";
}

/// <summary>The app is installed, but the chosen extras could not be downloaded.</summary>
sealed class DownloadException : Exception
{
    public DownloadException(string message) : base(message) { }
}

sealed class Installer
{
    readonly Payload payload;

    public Installer(Payload payload) => this.payload = payload;

    public bool FilesInstalled { get; private set; }

    /// <summary>Whether an earlier installation was set to speak Hebrew.</summary>
    public static bool HebrewWasOn => ReadSettings().TryGetValue("hebrew", out var on) && on is true;

    static string SettingsFile => Path.Combine(Paths.Data, "settings.json");

    public async Task Install(InstallOptions options, IProgress<Step> progress, CancellationToken cancel)
    {
        await Task.Run(() =>
        {
            var stage = options.Downloads ? "Step 1 of 2: " : "";
            progress.Report(new Step(stage + "Preparing", 0));
            options.Folder = ProgramFolder.Check(options.Folder, Installation.Folder, Paths.Data);
            CheckSpace(options);
            CopyFiles(options.Folder, stage, progress, cancel);
            Register(options);
            SaveChoices(options);
            FilesInstalled = true;
        });
        if (options.Downloads) await Download(options, progress, cancel);
    }

    /// <summary>Get what was chosen now, so that SkyVoice is ready at once and works without the internet.</summary>
    public Task Download(InstallOptions options, IProgress<Step> progress, CancellationToken cancel) => Task.Run(() =>
    {
        var features = new List<string>();
        if (options.Hebrew) features.Add("hebrew");
        if (options.Kokoro) features.Add("kokoro");
        var titles = new Dictionary<string, string>
        {
            ["hebrew"] = "Hebrew", ["kokoro"] = "the extra voices",
        };
        var engine = Path.Combine(options.Folder, Paths.Engine);
        var start = new ProcessStartInfo(engine, Paths.EngineArguments + " --download " + string.Join(" ", features))
        {
            WorkingDirectory = Path.GetDirectoryName(engine),
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            StandardOutputEncoding = Encoding.UTF8,
        };
        start.EnvironmentVariables["SKYVOICE_DATA"] = Paths.Data;
        using var process = StartEngine(start);
        using var stop = cancel.Register(() => Kill(process));
        var json = new JavaScriptSerializer();
        const string stage = "Step 2 of 2: ";
        var failure = "The download stopped early.";
        progress.Report(new Step(stage + "Checking what is needed", 0, timed: true));
        while (process.StandardOutput.ReadLine() is { } line)
        {
            var message = json.Deserialize<Dictionary<string, object>>(line);
            switch (message["event"])
            {
                case "progress":
                    double done = Convert.ToDouble(message["done"]), total = Convert.ToDouble(message["total"]);
                    progress.Report(new Step($"{stage}Downloading {titles[(string)message["feature"]]}", done / total, Step.Amount(done, total)));
                    break;
                case "preparing":
                    progress.Report(new Step($"{stage}Preparing {titles[(string)message["feature"]]}", 1,
                        "The first time, this can take a minute or two", timed: true));
                    break;
                case "failed":
                    failure = (string)message["message"];
                    break;
                case "done":
                    failure = "";
                    break;
            }
        }
        process.WaitForExit();
        cancel.ThrowIfCancellationRequested();
        if (failure != "") throw new DownloadException(failure);
    });

    /// <summary>Make sure that the program and the chosen downloads fit, on each drive that they go to.</summary>
    void CheckSpace(InstallOptions options)
    {
        var needs = new[] { (Folder: options.Folder, Size: payload.Size * 1.1), (Folder: Paths.Data, Size: DownloadSize(options)) };
        foreach (var part in needs.GroupBy(need => Path.GetPathRoot(need.Folder), StringComparer.OrdinalIgnoreCase))
        {
            double needed = part.Sum(need => need.Size), free = new DriveInfo(part.Key).AvailableFreeSpace;
            if (free < needed)
                throw new IOException($"There is not enough free space on {part.Key}: this needs {needed / 1e9:0.0} GB, and {free / 1e9:0.0} GB are free.");
        }
    }

    /// <summary>The most that the chosen downloads take up at a time, apart from those that are there already.</summary>
    static double DownloadSize(InstallOptions options)
    {
        if (!options.Download) return 0;
        var parts = new[]
        {
            (Wanted: options.Hebrew, File: @"models\bluev3\frontend", Size: 3.6e9),  // twice its size while it is prepared
            (Wanted: options.Kokoro, File: @"models\kokoro-v1.0.onnx", Size: 0.4e9),
        };
        return parts.Where(part => part.Wanted && !Exists(Path.Combine(Paths.Data, part.File))).Sum(part => part.Size);

        static bool Exists(string path) => File.Exists(path) || Directory.Exists(path);
    }

    void CopyFiles(string folder, string stage, IProgress<Step> progress, CancellationToken cancel)
    {
        var fresh = ProgramFolder.MakeFresh(folder);
        double size = payload.Size;
        var last = -1;
        try
        {
            payload.Extract(fresh, done =>
            {
                var percent = (int)(100 * done / size);
                if (percent == last) return;
                last = percent;
                progress.Report(new Step(stage + "Copying files", done / size, Step.Amount(done, size)));
            }, cancel.ThrowIfCancellationRequested);
            progress.Report(new Step(stage + "Putting the new version in place", 1, timed: true));
            Installation.Stop(folder);
            if (Installation.Folder is { } current) Installation.Stop(current);
            ProgramFolder.Replace(folder, Installation.Folder);
        }
        catch
        {
            ProgramFolder.TryDelete(fresh);
            throw;
        }
    }

    void Register(InstallOptions options)
    {
        var app = Path.Combine(options.Folder, "SkyVoice.exe");
        var uninstall = Path.Combine(options.Folder, "SkyVoiceUninstall.exe");
        var self = Assembly.GetExecutingAssembly();
        using (var key = Registry.CurrentUser.CreateSubKey(Paths.UninstallKey))
        {
            key.SetValue("DisplayName", "SkyVoice");
            key.SetValue("DisplayIcon", app);
            key.SetValue("DisplayVersion", self.GetName().Version.ToString(3));
            key.SetValue("Publisher", "elyasaf755");
            key.SetValue("InstallLocation", options.Folder);
            key.SetValue("UninstallString", $"\"{uninstall}\"");
            key.SetValue("QuietUninstallString", $"\"{uninstall}\" /quiet");
            key.SetValue("EstimatedSize", (int)(payload.Size / 1024), RegistryValueKind.DWord);
            key.SetValue("NoModify", 1, RegistryValueKind.DWord);
            key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
        }
        Installation.Remember(Installation.ProgramsIn(options.Folder).Append(self.Location).ToArray());
        if (options.Autostart) Autostart.TurnOn(app);
        else Autostart.TurnOff();
        Shortcuts.Add(Shortcuts.StartMenu, app);
        if (options.Desktop) Shortcuts.Add(Shortcuts.Desktop, app);
        else if (Shortcuts.To(new Footprint(Installation.Programs)).Contains(Shortcuts.Desktop)) File.Delete(Shortcuts.Desktop);
    }

    /// <summary>Turn Hebrew on or off, keeping the other settings of an earlier installation.</summary>
    static void SaveChoices(InstallOptions options)
    {
        var settings = ReadSettings();
        settings["hebrew"] = options.Hebrew;
        Directory.CreateDirectory(Paths.Data);
        File.WriteAllText(SettingsFile, new JavaScriptSerializer().Serialize(settings));
    }

    /// <summary>The settings of an earlier installation. Missing or unreadable ones count as empty.</summary>
    static Dictionary<string, object> ReadSettings()
    {
        try
        {
            if (File.Exists(SettingsFile))
                return new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(File.ReadAllText(SettingsFile)) ?? new();
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or IOException
                                          or UnauthorizedAccessException)
        {
            // Unreadable settings are replaced.
        }
        return new();
    }

    static Process StartEngine(ProcessStartInfo start)
    {
        try
        {
            return Process.Start(start);
        }
        catch (System.ComponentModel.Win32Exception error)
        {
            throw new DownloadException($"The speech engine could not start: {error.Message}");
        }
    }

    static void Kill(Process process)
    {
        try
        {
            process.Kill();
        }
        catch (InvalidOperationException)
        {
            // It has already ended.
        }
    }
}
