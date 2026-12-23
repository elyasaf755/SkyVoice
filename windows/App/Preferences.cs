using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Web.Script.Serialization;

namespace SkyVoice;

/// <summary>Choices about the window. Those about speaking belong to the engine.</summary>
class Preferences
{
    static readonly string File = Path.Combine(Paths.Data, "window.json");

    public ThemeChoice Theme { get; set; } = ThemeChoice.System;
    public bool CloseToTray { get; set; } = true;
    public bool LookForUpdates { get; set; } = true;

    public static Preferences Load()
    {
        try
        {
            return new JavaScriptSerializer().Deserialize<Preferences>(System.IO.File.ReadAllText(File)) ?? new();
        }
        catch (Exception error) when (error is IOException or ArgumentException or InvalidOperationException
                                          or UnauthorizedAccessException)
        {
            return new();
        }
    }

    /// <summary>Keep the choices for the next start. If they cannot be written, they hold until SkyVoice closes.</summary>
    public void Save()
    {
        var text = new JavaScriptSerializer().Serialize(new Dictionary<string, object>
        {
            [nameof(Theme)] = Theme.ToString(),
            [nameof(CloseToTray)] = CloseToTray,
            [nameof(LookForUpdates)] = LookForUpdates,
        });
        try
        {
            Directory.CreateDirectory(Paths.Data);
            System.IO.File.WriteAllText(File, text);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
        }
    }

    public static bool StartWithWindows
    {
        get => Autostart.IsOn;
        set
        {
            if (value) Autostart.TurnOn(Assembly.GetExecutingAssembly().Location);
            else Autostart.TurnOff();
        }
    }
}
