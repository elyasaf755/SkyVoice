using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;

namespace SkyVoice;

/// <summary>
/// The full paths of SkyVoice's own programs and shortcuts, to tell Windows' records of them from those of
/// any other program, even one with the same name.
/// </summary>
sealed class Footprint
{
    static readonly Regex KnownFolder = new(@"\{[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\}(?=\\)", RegexOptions.IgnoreCase);
    static readonly Regex PlainName = new(@"^[\w .()-]+$");

    readonly Regex own;

    public Footprint(IEnumerable<string> paths)
    {
        Paths = paths.Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
        var forms = Paths.Concat(Paths.Select(DevicePath).OfType<string>()).Select(path => Regex.Escape(Unify(path)));
        own = new Regex($@"(?<![\w\\])({string.Join("|", forms)})(?![\w\\])", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    }

    public IReadOnlyList<string> Paths { get; }

    /// <summary>
    /// Whether a record names one of these paths. Windows also writes them with # for \, with the number of
    /// a known folder in front, or with the device instead of the drive letter.
    /// </summary>
    public bool Owns(string? text) =>
        text != null && own.IsMatch(Unify(KnownFolder.Replace(text, match => FolderOf(match.Value) ?? match.Value)));

    /// <summary>The names that Windows' launch cache gives to the files about these programs.</summary>
    public IEnumerable<string> LaunchCacheNames =>
        from path in Paths
        where path.EndsWith(".exe", StringComparison.OrdinalIgnoreCase) && PlainName.IsMatch(Path.GetFileName(path))
        let device = DevicePath(path)
        where device != null
        select LaunchCacheName(device);

    /// <summary>The program's name, at most 29 letters of it, and a number computed from its whole path.</summary>
    internal static string LaunchCacheName(string devicePath)
    {
        var path = devicePath.ToUpperInvariant();
        var number = Encoding.Unicode.GetBytes(path).Aggregate(314159u, (sum, one) => unchecked(sum * 37 + one));
        var name = path.Substring(path.LastIndexOf('\\') + 1);
        return $"{(name.Length > 29 ? name.Substring(0, 29) : name)}-{number:X8}.pf";
    }

    static string Unify(string path) => path.Replace('#', '\\');

    /// <summary>C:\x as \Device\HarddiskVolume3\x, or null if there is no such drive.</summary>
    static string? DevicePath(string path)
    {
        var device = new StringBuilder(260);
        return path.Length > 2 && path[1] == ':' && QueryDosDevice(path.Substring(0, 2), device, device.Capacity) != 0
            ? device + path.Substring(2) : null;
    }

    static string? FolderOf(string number)
    {
        if (SHGetKnownFolderPath(new Guid(number), 0, IntPtr.Zero, out var text) != 0) return null;
        var path = Marshal.PtrToStringUni(text);
        Marshal.FreeCoTaskMem(text);
        return path;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    static extern int QueryDosDevice(string drive, StringBuilder device, int size);

    [DllImport("shell32.dll")]
    static extern int SHGetKnownFolderPath([MarshalAs(UnmanagedType.LPStruct)] Guid folder, uint flags, IntPtr user, out IntPtr path);
}
