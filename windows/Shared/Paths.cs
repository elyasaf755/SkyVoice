using System;
using System.IO;

namespace SkyVoice;

/// <summary>Where an installed SkyVoice keeps its files, and what Windows knows it by.</summary>
static class Paths
{
    public const string UninstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\SkyVoice";
    public const string QuitSignal = @"Local\SkyVoice.Quit";
    public const string Engine = @"engine\SkyVoiceEngine.exe";

    /// <summary>
    /// How to start the engine: without the Python packages that the user may have installed (-s), and
    /// without writing compiled files into the program's folder (-B).
    /// </summary>
    public const string EngineArguments = "-s -B -m skyvoice";

    static readonly string Local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);

    /// <summary>Everything SkyVoice writes: models, settings, log and temporary files.</summary>
    public static string Data { get; } = Path.Combine(Local, "SkyVoice");

    public static string DefaultInstall { get; } = Path.Combine(Local, "Programs", "SkyVoice");
}
