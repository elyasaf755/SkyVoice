using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Security;
using System.Text;
using System.Text.RegularExpressions;
using Microsoft.Win32;

namespace SkyVoice;

/// <summary>
/// The records that Windows itself keeps about programs. Only those that name the full path of one of
/// SkyVoice's own programs or shortcuts are removed.
/// </summary>
static class Traces
{
    const string Explorer = @"Software\Microsoft\Windows\CurrentVersion\Explorer\";
    const string Compatibility = @"Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\";
    const string CompatibilityAssistant = Compatibility + @"Compatibility Assistant\Store";

    static readonly Regex BackedUpApp = new(@"""(?:appId|tileId)"":""([^""]*)""");

    /// <summary>Keys whose values are each about one program, named after it.</summary>
    static readonly string[] ByValue =
    {
        @"Software\Classes\Local Settings\Software\Microsoft\Windows\Shell\MuiCache",
        CompatibilityAssistant,
        Compatibility + "Layers",
        Explorer + @"FeatureUsage\AppBadgeUpdated",
        Explorer + @"FeatureUsage\AppLaunch",
        Explorer + @"FeatureUsage\AppSwitched",
        Explorer + @"FeatureUsage\ShowJumpView",
        Explorer + @"FeatureUsage\TrayButtonClicked",
        @"Software\Microsoft\Windows\CurrentVersion\Search\JumplistData",
        @"Software\Microsoft\DirectX\UserGpuPreferences",
        @"Software\Microsoft\Windows\CurrentVersion\UFH\SHC",
    };

    /// <summary>Keys with a subkey for each program, which has its path in its name or in one of its values.</summary>
    static readonly string[] BySubkey =
    {
        @"Control Panel\NotifyIconSettings",
        @"Software\Microsoft\Internet Explorer\LowRegistry\Audio\PolicyConfig\PropertyStore",
        @"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings",
    };

    const string Consents = @"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore";
    const string Tiles = @"Software\Microsoft\Windows\CurrentVersion\CloudStore\Store";
    const string TileProperties = @"Software\Microsoft\Windows\CurrentVersion\Start\TileProperties";
    const string AppBackup = @"Software\Microsoft\Windows\CurrentVersion\AppListBackup";
    const string UserAssist = Explorer + "UserAssist";
    const string LaunchedPrograms = UserAssist + @"\{CEBFF5CD-ACE2-4F4F-9178-9926F41749EA}\Count";
    const string Tracing = @"SOFTWARE\Microsoft\Tracing";
    const string StartupApproved = Explorer + @"StartupApproved\Run";
    const string StartupNotes = @"Software\Microsoft\Windows\CurrentVersion\RunNotification";

    public static void Remove(Footprint programs, string[] shortcuts)
    {
        var own = new Footprint(programs.Paths.Concat(shortcuts));
        foreach (var path in ByValue) RemoveValues(own, path, name => name);
        foreach (var path in BySubkey) RemoveSubkeys(own, path);
        foreach (var consent in Subkeys(Consents)) RemoveSubkeys(own, $@"{Consents}\{consent}\NonPackaged");
        foreach (var list in Subkeys(UserAssist)) RemoveValues(own, $@"{UserAssist}\{list}\Count", Rot13);
        if (!Autostart.IsOn)
        {
            using var approved = Open(StartupApproved);
            approved?.DeleteValue("SkyVoice", false);
            using var notes = Open(StartupNotes);
            notes?.DeleteValue("StartupTNotiSkyVoice", false);
        }
        RemoveStartMenuTiles(programs);
        foreach (var path in programs.Paths) RemoveTileProperties("W~" + path);
        RemoveBackupNotes(own);
        RemoveReports(own);
        foreach (var log in UsageLogs()) Attempt(() => File.Delete(log));
    }

    /// <summary>
    /// Have the files in Windows' launch cache deleted, and the keys that Windows makes when SkyVoice looks for
    /// updates. It asks for administrator rights for this. Returns null if they are not given. Windows writes the
    /// files ten seconds after a program has started, so the command first waits for the one about this program.
    /// </summary>
    public static Process? StartLaunchCacheRemoval(Footprint programs)
    {
        var files = string.Join(" ", programs.LaunchCacheNames.Select(name => $@"""%SystemRoot%\Prefetch\{name}"""));
        var keys = string.Concat(new[] { "RASAPI32", "RASMANCS" }.Select(part => $@" & reg delete ""HKLM\{Tracing}\SkyVoice_{part}"" /f"));
        try
        {
            return Process.Start(new ProcessStartInfo(Uninstaller.CommandLine, $"/d /c ping -n 15 127.0.0.1 >nul & del /f /q {files}{keys}")
            {
                Verb = "runas",
                WindowStyle = ProcessWindowStyle.Hidden,
                WorkingDirectory = Environment.SystemDirectory,
            });
        }
        catch (System.ComponentModel.Win32Exception)
        {
            return null;
        }
    }

    /// <summary>
    /// Commands that remove what Windows and .NET write about these programs after the last of them has ended.
    /// </summary>
    public static string LateRemoval(Footprint programs)
    {
        static string List(IEnumerable<string> names) => string.Join(" ", names.Select(name => $"\"{name}\""));
        return $"ping -n 6 127.0.0.1 >nul & del /f /q {List(UsageLogs())}"
            + $" & for %p in ({List(programs.Paths)}) do reg delete \"HKCU\\{CompatibilityAssistant}\" /v %p /f"
            + $" & for %p in ({List(programs.Paths.Select(Rot13))}) do reg delete \"HKCU\\{LaunchedPrograms}\" /v %p /f";
    }

    /// <summary>
    /// The logs that .NET writes about these programs, some of them after they have ended. They hold no path,
    /// and programs of the same name share one, so .NET just makes it again if another program needs it.
    /// </summary>
    public static IEnumerable<string> UsageLogs()
    {
        var folder = Path.Combine(Local, @"Microsoft\CLR_v4.0\UsageLogs");
        return new[] { "SkyVoice", "SkyVoiceEngine", "SkyVoiceSetup", "SkyVoiceUninstall" }.Select(name => Path.Combine(folder, name + ".exe.log"));
    }

    static string Local => Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);

    /// <summary>Crash reports and memory dumps, whose names show only the program's name. Its path is inside.</summary>
    static void RemoveReports(Footprint own)
    {
        foreach (var name in own.Paths.Select(Path.GetFileName).Distinct(StringComparer.OrdinalIgnoreCase))
        {
            foreach (var dump in Entries(Path.Combine(Local, "CrashDumps"), name + ".*.dmp"))
                Attempt(() => { if (Mentions(dump, own)) File.Delete(dump); });
            foreach (var kind in new[] { "ReportArchive", "ReportQueue" })
            foreach (var report in Entries(Path.Combine(Local, @"Microsoft\Windows\WER", kind), $"*_{name}_*"))
                Attempt(() => { if (Mentions(Path.Combine(report, "Report.wer"), own)) Directory.Delete(report, true); });
        }
    }

    /// <summary>Whether a file has one of our paths in it, written with two bytes per letter as Windows does.</summary>
    internal static bool Mentions(string file, Footprint own)
    {
        const int overlap = 2048;
        using var stream = File.OpenRead(file);
        var buffer = new byte[1 << 20];
        for (int kept = 0, count; (count = stream.Read(buffer, kept, buffer.Length - kept)) > 0;)
        {
            var length = kept + count;
            if (own.Owns(Encoding.Unicode.GetString(buffer, 0, length))) return true;
            kept = Math.Min(overlap, length) & ~1;
            Buffer.BlockCopy(buffer, (length & ~1) - kept, buffer, 0, kept + (length & 1));
            kept += length & 1;
        }
        return false;
    }

    /// <summary>Here each part of a program's path is a key inside the last. Those left empty go as well.</summary>
    static void RemoveTileProperties(string path)
    {
        using var all = Open(TileProperties);
        using (var tile = all?.OpenSubKey(path))
            if (tile == null) return;
        Attempt(() => all!.DeleteSubKeyTree(path));
        while ((path = Path.GetDirectoryName(path) ?? "") != "")
        {
            using (var parent = all!.OpenSubKey(path))
                if (parent == null || parent.SubKeyCount + parent.ValueCount > 0) return;
            Attempt(() => all.DeleteSubKey(path));
        }
    }

    /// <summary>
    /// Windows Backup's notes on apps that came and went: a subkey for each, with a text of the same name.
    /// One that also covers other apps is left alone.
    /// </summary>
    static void RemoveBackupNotes(Footprint own)
    {
        using var key = Open(AppBackup);
        foreach (var name in key?.GetSubKeyNames() ?? Array.Empty<string>())
        {
            string? note;
            using (var entry = key!.OpenSubKey(name)) note = (entry?.GetValue(name) as string)?.Replace(@"\\", @"\");
            if (note == null || BackedUpApp.Matches(note).Count != 1) continue;
            var app = BackedUpApp.Match(note).Groups[1].Value;
            if (own.Owns(app) || app == "SkyVoice" && OnlyWeAreCalledSkyVoice) Attempt(() => key.DeleteSubKeyTree(name, false));
        }
    }

    /// <summary>
    /// Some records name a program after its uninstall key, "SkyVoice". Ours is gone by now, and there can be no
    /// other for this user, so such a record is ours unless a program of that name is installed for all users.
    /// </summary>
    static bool OnlyWeAreCalledSkyVoice => new[] { RegistryView.Registry64, RegistryView.Registry32 }.All(view =>
    {
        using var machine = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, view);
        using var key = machine.OpenSubKey(Paths.UninstallKey);
        return key == null;
    });

    static IEnumerable<string> Entries(string folder, string pattern) =>
        Directory.Exists(folder) ? Directory.GetFileSystemEntries(folder, pattern) : Enumerable.Empty<string>();

    static void RemoveValues(Footprint own, string path, Func<string, string> decode)
    {
        using var key = Open(path);
        if (key == null) return;
        foreach (var name in key.GetValueNames())
            if (own.Owns(decode(name)) || key.GetValue(name) is string[] paths && paths.Any(own.Owns)) key.DeleteValue(name, false);
    }

    /// <summary>
    /// The Start menu's records, which are named after the program's path without its separators, so
    /// they are compared by the letters and digits alone.
    /// </summary>
    static void RemoveStartMenuTiles(Footprint programs)
    {
        static string Plain(string text) => new(text.ToLowerInvariant().Where(char.IsLetterOrDigit).ToArray());

        var ours = programs.Paths.Select(path => Plain("w" + path)).ToList();
        if (OnlyWeAreCalledSkyVoice) ours.Add("skyvoice");
        foreach (var account in Subkeys(Tiles))
        foreach (var copy in Subkeys($@"{Tiles}\{account}"))
        foreach (var list in Subkeys($@"{Tiles}\{account}\{copy}").Where(name => name.EndsWith("$appleveltilelist") || name.EndsWith("$appmetadatalist")))
        {
            using var key = Open($@"{Tiles}\{account}\{copy}\{list}");
            foreach (var name in key?.GetSubKeyNames() ?? Array.Empty<string>())
                if (ours.Contains(Plain(name.Substring(name.LastIndexOf('$') + 1)))) Attempt(() => key!.DeleteSubKeyTree(name, false));
        }
    }

    static void RemoveSubkeys(Footprint own, string path)
    {
        using var key = Open(path);
        if (key == null) return;
        foreach (var name in key.GetSubKeyNames())
        {
            bool ours;
            using (var entry = key.OpenSubKey(name))
                ours = own.Owns(name) || entry != null && entry.GetValueNames().Any(value => own.Owns(entry.GetValue(value) as string));
            if (ours) Attempt(() => key.DeleteSubKeyTree(name, false));
        }
    }

    static RegistryKey? Open(string path)
    {
        try
        {
            return Registry.CurrentUser.OpenSubKey(path, true);
        }
        catch (SecurityException)
        {
            return null;
        }
    }

    static string[] Subkeys(string path)
    {
        using var key = Registry.CurrentUser.OpenSubKey(path);
        return key?.GetSubKeyNames() ?? Array.Empty<string>();
    }

    /// <summary>Explorer keeps its launch counts under names in this simple cipher.</summary>
    static string Rot13(string text) => new(text.Select(letter =>
        letter is >= 'a' and <= 'z' ? (char)((letter - 'a' + 13) % 26 + 'a')
        : letter is >= 'A' and <= 'Z' ? (char)((letter - 'A' + 13) % 26 + 'A')
        : letter).ToArray());

    static void Attempt(Action delete)
    {
        try
        {
            delete();
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or SecurityException)
        {
            // In use or protected: the others are still removed.
        }
    }
}
