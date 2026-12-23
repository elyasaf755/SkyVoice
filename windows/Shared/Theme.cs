using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Interop;
using System.Windows.Media;
using Microsoft.Win32;

namespace SkyVoice;

enum ThemeChoice { System, Light, Dark }

/// <summary>Light and dark colours for every window, changed while they are open.</summary>
static class Theme
{
    const string PersonalizeKey = @"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize";
    const int ImmersiveDarkMode = 20, CornerPreference = 33, RoundCorners = 2;

    static readonly Dictionary<string, (string Light, string Dark)> Colours = new()
    {
        ["Window"] = ("#F5F6F8", "#1C1D21"),
        ["Card"] = ("#FFFFFF", "#26282D"),
        ["Hover"] = ("#EEF0F4", "#32353B"),
        ["Pressed"] = ("#E3E6EC", "#3B3E46"),
        ["Line"] = ("#E1E4EA", "#373A41"),
        ["Outline"] = ("#868C98", "#8B919D"),
        ["Text"] = ("#1B1D22", "#F2F3F5"),
        ["TextSoft"] = ("#5C626E", "#A9AFBA"),
        ["Accent"] = ("#2468E0", "#6BA3FF"),
        ["AccentHover"] = ("#1C59C6", "#85B4FF"),
        ["AccentSoft"] = ("#E5EEFE", "#27364F"),
        ["OnAccent"] = ("#FFFFFF", "#0E1A2E"),
    };

    static ThemeChoice choice;

    public static ThemeChoice Choice
    {
        get => choice;
        set
        {
            choice = value;
            Apply();
        }
    }

    public static bool IsDark => choice switch
    {
        ThemeChoice.Light => false,
        ThemeChoice.Dark => true,
        _ => UsesDark("AppsUseLightTheme"),
    };

    public static void Start(ThemeChoice wanted)
    {
        Choice = wanted;
        SystemEvents.UserPreferenceChanged += (_, _) => Application.Current?.Dispatcher.BeginInvoke(new Action(Apply));
    }

    /// <summary>Match the frame that Windows draws around a window to the theme.</summary>
    public static void Frame(Window window)
    {
        var handle = new WindowInteropHelper(window).Handle;
        if (handle == IntPtr.Zero) return;
        int dark = IsDark ? 1 : 0, corners = RoundCorners;
        DwmSetWindowAttribute(handle, ImmersiveDarkMode, ref dark, sizeof(int));
        DwmSetWindowAttribute(handle, CornerPreference, ref corners, sizeof(int));
    }

    static bool UsesDark(string setting)
    {
        using var key = Registry.CurrentUser.OpenSubKey(PersonalizeKey);
        return key?.GetValue(setting) is 0;
    }

    static void Apply()
    {
        var resources = Application.Current.Resources;
        foreach (var colour in Colours)
        {
            var value = SystemParameters.HighContrast
                ? HighContrast(colour.Key)
                : (Color)ColorConverter.ConvertFromString(IsDark ? colour.Value.Dark : colour.Value.Light);
            var brush = new SolidColorBrush(value);
            brush.Freeze();
            resources[colour.Key] = brush;
        }
        foreach (Window window in Application.Current.Windows) Frame(window);
    }

    static Color HighContrast(string name) => name switch
    {
        "Window" or "Card" => SystemColors.WindowColor,
        "Accent" or "AccentHover" => SystemColors.HighlightColor,
        "OnAccent" => SystemColors.HighlightTextColor,
        "Hover" or "Pressed" or "AccentSoft" => SystemColors.ControlColor,
        _ => SystemColors.WindowTextColor,
    };

    [DllImport("dwmapi.dll")]
    static extern int DwmSetWindowAttribute(IntPtr window, int attribute, ref int value, int size);
}
