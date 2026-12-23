using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading;
using Microsoft.Win32;

namespace SkyVoice;

/// <summary>What is known about the copy of SkyVoice on this PC.</summary>
static class Installation
{
    const string ProgramList = "Programs";

    public static string? Folder => Read("InstallLocation") as string;

    /// <summary>Every path from which a program of SkyVoice has run on this PC, installers included.</summary>
    public static string[] Programs => Read(ProgramList) as string[] ?? Array.Empty<string>();

    public static string[] ProgramsIn(string folder) =>
        new[] { "SkyVoice.exe", "SkyVoiceUninstall.exe", Paths.Engine }.Select(name => Path.Combine(folder, name)).ToArray();

    /// <summary>Add to the list of programs, so that uninstalling finds the records that Windows keeps about them.</summary>
    public static void Remember(params string[] programs)
    {
        using var key = Registry.CurrentUser.OpenSubKey(Paths.UninstallKey, true);
        key?.SetValue(ProgramList, Programs.Union(programs, StringComparer.OrdinalIgnoreCase).ToArray());
    }

    /// <summary>Close SkyVoice if it runs from this folder, politely at first.</summary>
    public static void Stop(string folder)
    {
        if (Running(folder).Length == 0) return;
        if (EventWaitHandle.TryOpenExisting(Paths.QuitSignal, out var quit))
            using (quit) quit.Set();
        var patience = Stopwatch.StartNew();
        while (Running(folder).Length > 0 && patience.ElapsedMilliseconds < 8000) Thread.Sleep(100);
        foreach (var process in Running(folder))
        {
            process.Kill();
            process.WaitForExit(5000);
        }
    }

    static object? Read(string name)
    {
        using var key = Registry.CurrentUser.OpenSubKey(Paths.UninstallKey);
        return key?.GetValue(name);
    }

    static Process[] Running(string folder)
    {
        var root = Path.GetFullPath(folder).TrimEnd('\\') + "\\";
        return new[] { "SkyVoice", "SkyVoiceEngine" }.SelectMany(Process.GetProcessesByName).Where(process =>
        {
            try
            {
                return process.MainModule.FileName.StartsWith(root, StringComparison.OrdinalIgnoreCase);
            }
            catch (Exception error) when (error is InvalidOperationException or System.ComponentModel.Win32Exception)
            {
                return false;  // it has just ended, or belongs to another user
            }
        }).ToArray();
    }
}
