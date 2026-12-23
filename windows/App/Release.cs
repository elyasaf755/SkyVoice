using System;
using System.Collections.Generic;
using System.Linq;
using System.Web.Script.Serialization;

namespace SkyVoice;

/// <summary>A published version of SkyVoice, as GitHub describes it.</summary>
sealed class Release
{
    public const string Project = "https://github.com/elyasaf755/SkyVoice/";
    const string SetupName = "SkyVoiceSetup.exe", Digest = "sha256:";

    Release(Version version, string address, long size, string sha256) =>
        (Version, Address, Size, Sha256) = (version, address, size, sha256);

    public Version Version { get; }
    public string Address { get; }
    public long Size { get; }
    public string Sha256 { get; }

    /// <summary>
    /// Read GitHub's answer. Returns null if it has no installer that can be checked after downloading, or
    /// one from anywhere but this project.
    /// </summary>
    public static Release? Parse(string json, string project = Project)
    {
        try
        {
            var answer = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(json);
            if (!Version.TryParse(((string)answer["tag_name"]).TrimStart('v'), out var version)) return null;
            var setup = ((System.Collections.IEnumerable)answer["assets"]).Cast<Dictionary<string, object>>()
                .FirstOrDefault(file => (string)file["name"] == SetupName);
            if (setup == null || setup["digest"] is not string digest || !digest.StartsWith(Digest)) return null;
            var address = (string)setup["browser_download_url"];
            return address.StartsWith(project + "releases/download/", StringComparison.Ordinal)
                ? new Release(version, address, Convert.ToInt64(setup["size"]), digest.Substring(Digest.Length)) : null;
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or InvalidCastException
                                          or KeyNotFoundException or NullReferenceException or FormatException)
        {
            return null;
        }
    }
}
