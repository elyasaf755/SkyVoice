using Microsoft.Win32;

namespace SkyVoice;

/// <summary>Whether Windows starts SkyVoice, without its window, when the user signs in.</summary>
static class Autostart
{
    const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";

    public static bool IsOn => Command != null;

    public static string? Command
    {
        get
        {
            using var run = Registry.CurrentUser.OpenSubKey(RunKey);
            return run?.GetValue("SkyVoice") as string;
        }
    }

    public static void TurnOn(string app)
    {
        using var run = Registry.CurrentUser.CreateSubKey(RunKey);
        run.SetValue("SkyVoice", $"\"{app}\" --tray");
    }

    public static void TurnOff()
    {
        using var run = Registry.CurrentUser.OpenSubKey(RunKey, true);
        run?.DeleteValue("SkyVoice", false);
    }
}
