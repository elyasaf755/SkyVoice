using System;
using System.IO;
using System.Linq;

namespace SkyVoice;

/// <summary>The shortcuts to SkyVoice, including those that the user pinned.</summary>
static class Shortcuts
{
    const string Pinned = @"Microsoft\Internet Explorer\Quick Launch\User Pinned\";

    public static string StartMenu => Named(Environment.SpecialFolder.Programs);
    public static string Desktop => Named(Environment.SpecialFolder.DesktopDirectory);

    public static void Add(string path, string target)
    {
        var shortcut = Open(path);
        shortcut.TargetPath = target;
        shortcut.WorkingDirectory = Path.GetDirectoryName(target);
        shortcut.Description = "Speaks Skydive's replies";
        shortcut.Save();
    }

    /// <summary>The shortcuts that lead to one of these programs. Others of the same name are not listed.</summary>
    public static string[] To(Footprint programs)
    {
        var data = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
        var places = new[] { @"Microsoft\Windows\Recent", Pinned + "TaskBar", Pinned + "StartMenu" };
        return places.Select(place => Path.Combine(data, place)).Where(Directory.Exists)
            .SelectMany(folder => Directory.GetFiles(folder, "SkyVoice*.lnk"))
            .Concat(new[] { StartMenu, Desktop }.Where(File.Exists))
            .Where(path => programs.Owns(Open(path).TargetPath as string)).ToArray();
    }

    static string Named(Environment.SpecialFolder place) => Path.Combine(Environment.GetFolderPath(place), "SkyVoice.lnk");

    static dynamic Open(string path)
    {
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        return shell.CreateShortcut(path);
    }
}
