using System;
using System.Linq;

namespace SkyVoice;

/// <summary>Command line switches such as /quiet and /folder=PATH.</summary>
sealed class Arguments
{
    readonly string[] all;

    public Arguments(string[] all) => this.all = all;

    public bool Has(string name) => all.Contains("/" + name, StringComparer.OrdinalIgnoreCase);

    public string? Value(string name)
    {
        var start = $"/{name}=";
        return all.FirstOrDefault(one => one.StartsWith(start, StringComparison.OrdinalIgnoreCase))?.Substring(start.Length);
    }
}
