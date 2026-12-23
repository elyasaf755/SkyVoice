using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;

namespace SkyVoice;

/// <summary>
/// Tests of installing, updating and uninstalling. Files are made in a temporary folder.
/// Run: dotnet run --project windows\Tests\SetupTests.csproj
/// </summary>
static class Program
{
    static string place = "";
    static string App => Path.Combine(place, "SkyVoice");
    static string Data => Path.Combine(place, "Data");

    static int Main()
    {
        var tests = new Dictionary<string, Action>
        {
            ["a first installation"] = () =>
            {
                Install("1");
                Expect(Version() == "1" && Names(place) == "SkyVoice");
            },
            ["a first installation into an empty folder"] = () =>
            {
                Directory.CreateDirectory(App);
                Install("1");
                Expect(Version() == "1");
            },
            ["an update leaves nothing of the old version"] = () =>
            {
                Install("1");
                File.WriteAllText(Path.Combine(App, "old.txt"), "");
                Install("2");
                Expect(Version() == "2" && Names(App) == ".skyvoice-installed version.txt" && Names(place) == "SkyVoice");
            },
            ["a file in use keeps the old version, and the update can be repeated"] = () =>
            {
                Install("1");
                using (File.Open(Path.Combine(App, "version.txt"), FileMode.Open, FileAccess.Read, FileShare.Read))
                    Refused(() => Install("2"));
                Expect(Version() == "1");
                Install("2");
                Expect(Version() == "2");
            },
            ["a trailing backslash changes nothing"] = () =>
            {
                Install("1");
                Install("2", App + "\\", App);
                Expect(Version() == "2" && Names(place) == "SkyVoice");
            },
            ["moving to another folder"] = () =>
            {
                Install("1");
                var other = Path.Combine(place, "Other", "SkyVoice");
                Install("2", other, App);
                Expect(Version(other) == "2" && !Directory.Exists(App));
            },
            ["a folder inside the current one, or around it, is refused"] = () =>
            {
                Install("1");
                Refused(() => Install("2", Path.Combine(App, "SkyVoice"), App));
                Refused(() => Install("2", place, App));
                Expect(Version() == "1");
            },
            ["a folder with other files, or a file, is refused"] = () =>
            {
                Directory.CreateDirectory(App);
                var mine = Path.Combine(App, "mine.txt");
                File.WriteAllText(mine, "");
                Refused(() => Install("1"));
                Refused(() => Install("1", mine));
                Expect(File.Exists(mine));
            },
            ["other people's folders beside it are left alone"] = () =>
            {
                foreach (var name in new[] { "SkyVoice.new", "SkyVoice.old" })
                {
                    var mine = Path.Combine(place, name, "mine.txt");
                    Directory.CreateDirectory(Path.GetDirectoryName(mine));
                    File.WriteAllText(mine, "");
                    Refused(() => Install("1"));
                    Expect(File.Exists(mine));
                    Directory.Delete(Path.GetDirectoryName(mine), true);
                }
            },
            ["the data folder, a drive and a network folder are refused"] = () =>
            {
                foreach (var folder in new[] { Data, Path.Combine(Data, "SkyVoice"), place, @"C:\", @"\\server\share\SkyVoice" })
                    Refused(() => ProgramFolder.Check(folder, null, Data));
            },
            ["what an interrupted update left is cleaned up"] = () =>
            {
                Install("1");
                ProgramFolder.MakeFresh(App);
                Directory.Move(App, App + ".old");
                Install("2");
                Expect(Version() == "2" && Names(place) == "SkyVoice");
            },
            ["deleting needs the mark"] = () =>
            {
                Directory.CreateDirectory(App);
                ProgramFolder.Delete(App);
                Expect(Directory.Exists(App));
            },
            ["a deletion that fails can be repeated"] = () =>
            {
                Install("1");
                using (File.Open(Path.Combine(App, "version.txt"), FileMode.Open, FileAccess.Read, FileShare.Read))
                    Refused(() => ProgramFolder.Delete(App));
                ProgramFolder.Delete(App);
                Expect(!Directory.Exists(App));
            },
            ["a payload is unpacked with its folders"] = () =>
            {
                Packed("a/b.txt").Extract(App, _ => { }, () => { });
                Expect(File.ReadAllText(Path.Combine(App, "a", "b.txt")) == "a/b.txt");
            },
            ["a payload cannot write outside its folder"] = () =>
            {
                Refused(() => Packed("../outside.txt").Extract(App, _ => { }, () => { }));
                Expect(!File.Exists(Path.Combine(place, "outside.txt")));
            },
            ["records of our programs are found in every form"] = () =>
            {
                var own = new Footprint(new[] { @"C:\Folder\Me\My #1 App\SkyVoice.exe", LocalApp });
                foreach (var record in new[]
                {
                    @"C:\Folder\Me\My #1 App\SkyVoice.exe", @"c:\folder\me\my #1 app\skyvoice.EXE.FriendlyAppName",
                    @"C:#Folder#Me#My #1 App#SkyVoice.exe", "\"C:\\Folder\\Me\\My #1 App\\SkyVoice.exe\" --tray",
                    @"{F1B32785-6FBA-4FCF-9D55-7B8E7F157091}\Programs\SkyVoice\SkyVoice.exe",
                }) Expect(own.Owns(record));
            },
            ["records of other programs are left alone"] = () =>
            {
                var own = new Footprint(new[] { @"C:\Apps\SkyVoice\SkyVoice.exe" });
                foreach (var record in new[]
                {
                    null, "", "SkyVoice", "SkyVoice.exe", @"D:\Apps\SkyVoice\SkyVoice.exe", @"C:\Apps\SkyVoice\SkyVoice.exe2",
                    @"D:\C\Apps\SkyVoice\SkyVoice.exe", @"C:\Apps\SkyVoice", @"C:\Apps\SkyVoice\Other.exe",
                    @"{00000000-0000-0000-0000-000000000000}\SkyVoice\SkyVoice.exe",
                }) Expect(!own.Owns(record));
            },
            ["the launch cache's file names"] = () =>
            {
                Expect(Footprint.LaunchCacheName(@"\Device\HarddiskVolume3\Windows\System32\cmd.exe") == "CMD.EXE-0BD30981.pf");
                Expect(Footprint.LaunchCacheName(@"\Device\HarddiskVolume2\Windows\System32\notepad.exe") == "NOTEPAD.EXE-D8414F97.pf");
                Expect(!new Footprint(new[] { @"C:\a%b&c.exe" }).LaunchCacheNames.Any());
            },
            ["a published version"] = () =>
            {
                var release = Release.Parse(Published())!;
                Expect(release.Version == new Version(1, 2, 0) && release.Size == 5 && release.Sha256 == "ab");
            },
            ["a published version that cannot be trusted is ignored"] = () =>
            {
                foreach (var answer in new[]
                {
                    "", "[]", "{}", "null", Published().Replace("sha256:ab", "md5:ab"), Published().Replace("\"sha256:ab\"", "null"),
                    Published().Replace("v1.2.0", "new"), Published().Replace("SkyVoiceSetup.exe\",", "Other.exe\","),
                    Published().Replace("elyasaf755", "someone"), Published().Replace("https://github.com", "https://github.com.example"),
                }) Expect(Release.Parse(answer) == null);
            },
        };

        var failures = 0;
        foreach (var test in tests)
        {
            place = Path.Combine(Path.GetTempPath(), "SkyVoiceTests-" + Path.GetRandomFileName());
            Directory.CreateDirectory(place);
            try
            {
                test.Value();
            }
            catch (Exception error)
            {
                failures++;
                Console.WriteLine($"FAILED: {test.Key}\n{error}");
            }
            finally
            {
                Directory.Delete(place, true);
            }
        }
        Console.WriteLine($"{tests.Count} tests, {failures} failed");
        return failures;
    }

    static string LocalApp => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "SkyVoice", "SkyVoice.exe");

    static string Published() => """
        {"tag_name": "v1.2.0", "assets": [{"name": "notes.txt"}, {"name": "SkyVoiceSetup.exe", "size": 5, "digest": "sha256:ab",
        "browser_download_url": "https://github.com/elyasaf755/SkyVoice/releases/download/v1.2.0/SkyVoiceSetup.exe"}]}
        """;

    static void Install(string version, string? path = null, string? current = null)
    {
        var folder = ProgramFolder.Check(path ?? App, current ?? App, Data);
        var fresh = ProgramFolder.MakeFresh(folder);
        File.WriteAllText(Path.Combine(fresh, "version.txt"), version);
        ProgramFolder.Replace(folder, current ?? App);
    }

    static string Version(string? folder = null) => File.ReadAllText(Path.Combine(folder ?? App, "version.txt"));
    static string Names(string folder) => string.Join(" ", Directory.GetFileSystemEntries(folder).Select(Path.GetFileName).OrderBy(name => name));

    static Payload Packed(string name)
    {
        var stream = new MemoryStream();
        using (var archive = new ZipArchive(stream, ZipArchiveMode.Create, true))
        using (var writer = new StreamWriter(archive.CreateEntry(name).Open()))
            writer.Write(name);
        stream.Position = 0;
        return new Payload(stream);
    }

    static void Refused(Action action)
    {
        try
        {
            action();
        }
        catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException)
        {
            return;
        }
        throw new Exception("this should have been refused");
    }

    static void Expect(bool condition)
    {
        if (!condition) throw new Exception("not as expected");
    }
}
