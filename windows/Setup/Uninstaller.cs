using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using Microsoft.CSharp.RuntimeBinder;
using Microsoft.Win32;

namespace SkyVoice;

sealed class RemovalOptions
{
    public bool Models = true, Settings = true, Records = true, LaunchCache = true, SetupFile = true;

    /// <summary>Without a window, nothing can ask for administrator rights, and the downloaded installer stays.</summary>
    public static RemovalOptions From(Arguments arguments) => new()
    {
        Models = !arguments.Has("keep-models"),
        Settings = !arguments.Has("keep-settings"),
        Records = !arguments.Has("keep-records"),
        LaunchCache = false,
        SetupFile = false,
    };
}

sealed class Uninstaller
{
    const string SetupTitle = "SkyVoice Setup";  // as in SkyVoiceSetup.csproj
    static readonly string[] ModelFolders = { "models", "huggingface", "cache", "skyvoice-temp" };
    static readonly string[] SettingsFiles = { "settings.json", "settings.part", "window.json", "skyvoice.log", "skyvoice.log.1" };

    /// <summary>Named in full, so that no other cmd.exe can be started in its place.</summary>
    public static readonly string CommandLine = Path.Combine(Environment.SystemDirectory, "cmd.exe");

    static readonly string Self = Assembly.GetExecutingAssembly().Location;

    readonly Footprint programs;
    readonly string[] shortcuts;
    bool recordsRemoved;

    /// <summary>Windows itself records some seconds later that a program was removed.</summary>
    static readonly TimeSpan WindowsNotesRemoval = TimeSpan.FromSeconds(10);

    public Uninstaller(Arguments arguments)
    {
        Folder = arguments.Value("from")!;
        var known = Installation.Programs;
        SetupFiles = known.Where(IsSetupFile).ToArray();
        programs = new Footprint(known.Concat(Installation.ProgramsIn(Folder)).Append(Self));
        shortcuts = Shortcuts.To(programs);
    }

    public string Folder { get; }

    /// <summary>The installers that were downloaded and are still there.</summary>
    public IReadOnlyList<string> SetupFiles { get; }

    public static long ModelSize => ModelFolders.Select(name => new DirectoryInfo(Path.Combine(Paths.Data, name)))
        .Where(one => one.Exists).SelectMany(one => one.EnumerateFiles("*", SearchOption.AllDirectories)).Sum(file => file.Length);

    public static bool IsInstalled => ProgramFolder.IsOurs(Path.GetDirectoryName(Self));
    public static bool RunsFromCopy(Arguments arguments) => arguments.Value("from") != null;

    /// <summary>
    /// A program cannot delete itself, so the work is done by a copy in the temporary folder. It gets a new
    /// folder, in which no other program can have left a library for it to load.
    /// </summary>
    public static void StartCopy(string[] arguments)
    {
        var folder = Path.Combine(Path.GetTempPath(), "SkyVoice-" + Path.GetRandomFileName());
        Directory.CreateDirectory(folder);
        var copy = Path.Combine(folder, "SkyVoiceUninstall.exe");
        File.Copy(Self, copy);
        Installation.Remember(copy);
        var from = Path.GetDirectoryName(Self);
        using var _ = Process.Start(new ProcessStartInfo(copy, string.Join(" ", arguments.Append($"\"/from={from}\"")))
        {
            UseShellExecute = false,
            WorkingDirectory = Environment.SystemDirectory,
        });
    }

    /// <summary>Remove SkyVoice. Returns what could not be removed.</summary>
    public IReadOnlyList<string> Remove(RemovalOptions options, IProgress<Step> progress)
    {
        var left = new List<string>();
        progress.Report(new Step("Closing SkyVoice", 0));
        Installation.Stop(Folder);
        progress.Report(new Step("Deleting the program", 0.1));
        foreach (var part in ProgramFolder.All(Folder)) Delete(part, left);

        if (programs.Owns(Autostart.Command)) Autostart.TurnOff();
        Registry.CurrentUser.DeleteSubKeyTree(Paths.UninstallKey, false);
        foreach (var shortcut in shortcuts) Delete(shortcut, left);
        if (options.SetupFile)
            foreach (var file in SetupFiles) Delete(file, left);

        progress.Report(new Step("Deleting voices and settings", 0.3));
        RemoveData(options, left);
        progress.Report(new Step("Removing Windows' records", 0.4));
        using var cleaner = options.LaunchCache ? Traces.StartLaunchCacheRemoval(programs) : null;
        if (options.LaunchCache && cleaner == null) left.Add("Windows' launch cache (permission was declined)");
        if (options.Records)
        {
            Wait(WindowsNotesRemoval, progress);
            RemoveRecords();
        }
        recordsRemoved = options.Records;
        if (cleaner?.HasExited == false) progress.Report(new Step("Clearing Windows' launch cache", 0.95, timed: true));
        cleaner?.WaitForExit();
        return left;
    }

    static void Wait(TimeSpan time, IProgress<Step> progress)
    {
        for (var clock = Stopwatch.StartNew(); clock.Elapsed < time; Thread.Sleep(100))
            progress.Report(new Step("Removing Windows' records", 0.4 + 0.5 * clock.Elapsed.TotalSeconds / time.TotalSeconds,
                "Windows notes the removal some seconds later, and that note goes too"));
    }

    public void RemoveRecords() => Traces.Remove(programs, shortcuts);

    /// <summary>Whether this file, which was an installer of SkyVoice when it ran, still is one.</summary>
    bool IsSetupFile(string path) =>
        File.Exists(path) && FileVersionInfo.GetVersionInfo(path).FileDescription == SetupTitle
        && !Installation.ProgramsIn(Folder).Append(Self).Contains(path, StringComparer.OrdinalIgnoreCase);

    /// <summary>Only what SkyVoice writes is deleted by name, so nothing else in the folder can be lost.</summary>
    static void RemoveData(RemovalOptions options, List<string> left)
    {
        if (!Directory.Exists(Paths.Data)) return;
        var names = new List<string> { "update" };
        if (options.Models) names.AddRange(ModelFolders);
        if (options.Settings) names.AddRange(SettingsFiles);
        foreach (var name in names) Delete(Path.Combine(Paths.Data, name), left);
        if (!Directory.EnumerateFileSystemEntries(Paths.Data).Any()) Delete(Paths.Data, left);
        else if (options.Models && options.Settings) left.Add(Paths.Data);
    }

    /// <summary>Delete a file or folder, waiting a little for programs that have just ended to let go of it.</summary>
    static void Delete(string path, List<string> left)
    {
        for (var attempt = 0; ; attempt++)
        {
            try
            {
                if (ProgramFolder.IsOurs(path)) ProgramFolder.Delete(path);
                else if (Directory.Exists(path)) Directory.Delete(path, true);
                else File.Delete(path);
                return;
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException)
            {
                if (attempt == 20)
                {
                    left.Add(path);
                    return;
                }
                Thread.Sleep(200);
            }
        }
    }

    /// <summary>
    /// Have a hidden command delete this copy and its folder, if that is empty, once it has ended, and then
    /// the last records of SkyVoice. It gives up after a minute.
    /// </summary>
    public void DeleteCopy()
    {
        var delete = $"for /l %i in (1,1,60) do if exist \"{Self}\" (ping -n 2 127.0.0.1 >nul & del /f /q \"{Self}\" 2>nul) & rd \"{Path.GetDirectoryName(Self)}\"";
        if (recordsRemoved) delete = $"({delete}) & {Traces.LateRemoval(programs)}";
        StartFromExplorer(CommandLine, $"/d /c \"{delete}\"");
    }

    /// <summary>
    /// Start a hidden program as Explorer would. Windows writes a record of an uninstaller when all that it
    /// started has ended, so the program that removes this record must not be one of those.
    /// </summary>
    static void StartFromExplorer(string program, string arguments)
    {
        const int desktop = 8, returnObject = 1, hidden = 0;
        try
        {
            dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("Shell.Application"));
            var window = 0;
            shell.Windows().FindWindowSW(0, null, desktop, ref window, returnObject)
                .Document.Application.ShellExecute(program, arguments, Environment.SystemDirectory, "open", hidden);
        }
        catch (Exception error) when (error is COMException or RuntimeBinderException)
        {
            using var _ = Process.Start(new ProcessStartInfo(program, arguments)  // Explorer is not running
            {
                UseShellExecute = false,
                CreateNoWindow = true,
                WorkingDirectory = Environment.SystemDirectory,
            });
        }
    }
}
