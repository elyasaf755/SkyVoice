using System;
using System.IO;
using System.Linq;
using System.Threading;

namespace SkyVoice;

/// <summary>
/// The folder that SkyVoice is installed in. A new version is unpacked beside it and then takes its place
/// by renaming, so that a complete version is there whatever goes wrong. Only folders that carry our mark
/// are ever deleted.
/// </summary>
static class ProgramFolder
{
    const string Marker = ".skyvoice-installed";

    public static string Fresh(string folder) => folder + ".new";
    static string Old(string folder) => folder + ".old";

    public static bool IsOurs(string folder) => File.Exists(Path.Combine(folder, Marker));

    /// <summary>The folder in its plain form, or an exception that says why SkyVoice cannot go there.</summary>
    public static string Check(string path, string? current, string data)
    {
        var folder = Path.GetFullPath(path).TrimEnd('\\');
        var root = Path.GetPathRoot(folder);
        if (root.StartsWith(@"\\")) throw new IOException("SkyVoice cannot be installed in a network folder. Please choose another folder.");
        if (folder.Length <= root.TrimEnd('\\').Length) throw new IOException("Please choose a folder, not a whole drive.");
        if (File.Exists(folder)) throw new IOException($"{folder} is a file. Please choose another folder.");
        if (Overlap(folder, data)) throw new IOException($"SkyVoice keeps its settings and voices in {data}. Please choose another folder.");
        if (current != null && IsOurs(current) && !Same(folder, current) && Overlap(folder, current))
            throw new IOException($"SkyVoice is now in {current}. Please choose that folder, or one outside it.");
        if (Directory.Exists(folder) && !IsOurs(folder) && Directory.EnumerateFileSystemEntries(folder).Any())
            throw new IOException($"{folder} already contains other files. Please choose another folder.");
        foreach (var beside in new[] { Fresh(folder), Old(folder) })
            if (File.Exists(beside) || Directory.Exists(beside) && !IsOurs(beside))
                throw new IOException($"{beside} is in the way. Please choose another folder.");
        return folder;
    }

    /// <summary>An empty folder to unpack the new version in. Leftovers of an interrupted installation are removed.</summary>
    public static string MakeFresh(string folder)
    {
        var fresh = Fresh(folder);
        Delete(fresh);
        Directory.CreateDirectory(fresh);
        File.WriteAllText(Path.Combine(fresh, Marker), "");
        return fresh;
    }

    /// <summary>Put the unpacked version in place of the current one, which may be in another folder.</summary>
    public static void Replace(string folder, string? current)
    {
        var old = Old(folder);
        if (IsOurs(folder))
        {
            Delete(old);
            Move(folder, old);
        }
        else if (Directory.Exists(folder))
        {
            Directory.Delete(folder);  // empty, as was checked
        }
        try
        {
            Move(Fresh(folder), folder);
        }
        catch when (IsOurs(old) && !Directory.Exists(folder))
        {
            Directory.Move(old, folder);
            throw;
        }
        TryDelete(old);
        if (current != null && !Same(current, folder)) TryDelete(current);
    }

    /// <summary>Delete a folder of ours, the mark last, so that an attempt that fails can be repeated.</summary>
    public static void Delete(string folder)
    {
        if (!IsOurs(folder)) return;
        var marker = Path.Combine(folder, Marker);
        foreach (var file in Directory.GetFiles(folder))
            if (!Same(file, marker)) File.Delete(file);
        foreach (var part in Directory.GetDirectories(folder)) Directory.Delete(part, true);
        File.Delete(marker);
        Directory.Delete(folder);
    }

    /// <summary>Everything of an installation: its folder, and what interrupted updates left beside it.</summary>
    public static string[] All(string folder) => new[] { folder, Fresh(folder), Old(folder) }.Where(IsOurs).ToArray();

    /// <summary>What cannot be deleted now is deleted by the next update, or by uninstalling.</summary>
    public static void TryDelete(string folder)
    {
        try
        {
            Delete(folder);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
        }
    }

    /// <summary>Rename a folder, waiting a little for programs that have just ended to let go of it.</summary>
    static void Move(string from, string to)
    {
        for (var attempt = 0; ; attempt++)
        {
            try
            {
                Directory.Move(from, to);
                return;
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException)
            {
                if (attempt == 15)
                    throw new IOException($"Another program is using files in {from}. Close it and try again. Nothing was changed.", error);
                Thread.Sleep(200);
            }
        }
    }

    static bool Same(string a, string b) => string.Equals(a.TrimEnd('\\'), b.TrimEnd('\\'), StringComparison.OrdinalIgnoreCase);
    static bool Overlap(string a, string b) => Contains(a, b) || Contains(b, a);

    static bool Contains(string outer, string inner) =>
        (inner.TrimEnd('\\') + "\\").StartsWith(outer.TrimEnd('\\') + "\\", StringComparison.OrdinalIgnoreCase);
}
