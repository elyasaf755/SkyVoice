using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Web.Script.Serialization;

namespace SkyVoice;

/// <summary>The hidden process that does the speaking (skyvoice/engine.py), reached over its standard streams.</summary>
sealed class EngineProcess : IDisposable
{
    readonly JavaScriptSerializer json = new();
    readonly Process process;
    readonly StreamWriter input;

    public event Action<Dictionary<string, object>>? Received;
    public event Action? Ended;

    public EngineProcess()
    {
        var (file, arguments, folder) = Find();
        var start = new ProcessStartInfo(file, arguments + " --engine")
        {
            WorkingDirectory = folder,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            StandardOutputEncoding = Encoding.UTF8,
        };
        process = new Process { StartInfo = start, EnableRaisingEvents = true };
        process.OutputDataReceived += (_, line) => Read(line.Data);
        process.Exited += (_, _) => Ended?.Invoke();
        process.Start();
        input = new StreamWriter(process.StandardInput.BaseStream, new UTF8Encoding(false)) { AutoFlush = true };
    }

    public void Listen() => process.BeginOutputReadLine();

    public void Send(object command)
    {
        try
        {
            input.WriteLine(json.Serialize(command));
        }
        catch (Exception error) when (error is IOException or ObjectDisposedException)
        {
            // It has just ended, which is reported by Ended.
        }
    }

    public void Dispose()
    {
        Ended = null;
        try
        {
            input.Close();  // the engine quits when its input ends
            if (!process.WaitForExit(4000)) process.Kill();
        }
        catch (Exception error) when (error is IOException or InvalidOperationException)
        {
        }
        process.Dispose();
    }

    void Read(string? line)
    {
        if (string.IsNullOrEmpty(line)) return;
        try
        {
            Received?.Invoke(json.Deserialize<Dictionary<string, object>>(line!));
        }
        catch (ArgumentException)
        {
            // Not one of our messages.
        }
    }

    /// <summary>The engine that was installed with this program, or else the source code it was built from.</summary>
    static (string File, string Arguments, string Folder) Find()
    {
        var folder = AppDomain.CurrentDomain.BaseDirectory;
        var installed = Path.Combine(folder, Paths.Engine);
        if (File.Exists(installed))
        {
            Environment.SetEnvironmentVariable("SKYVOICE_DATA", Paths.Data);
            return (installed, Paths.EngineArguments, Path.GetDirectoryName(installed)!);
        }
        for (var parent = new DirectoryInfo(folder); parent != null; parent = parent.Parent)
        {
            var python = Path.Combine(parent.FullName, ".venv", "Scripts", "pythonw.exe");
            if (File.Exists(python) && Directory.Exists(Path.Combine(parent.FullName, "skyvoice")))
                return (python, "-m skyvoice", parent.FullName);
        }
        throw new FileNotFoundException("The speech engine is missing. Please install SkyVoice again.");
    }
}
