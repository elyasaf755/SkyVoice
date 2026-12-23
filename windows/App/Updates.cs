using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Threading;

namespace SkyVoice;

/// <summary>
/// Looks for a newer version, and downloads and starts its installer when the user asks for it. The
/// installer closes SkyVoice, and opens the new version when it is done.
/// </summary>
sealed class Updates : INotifyPropertyChanged, IDisposable
{
    const string Latest = "https://api.github.com/repos/elyasaf755/SkyVoice/releases/latest";
    static readonly string Folder = Path.Combine(Paths.Data, "update");
    static readonly TimeSpan FirstLook = TimeSpan.FromSeconds(20), Between = TimeSpan.FromDays(1);

    public static Version Current { get; } = Assembly.GetExecutingAssembly().GetName().Version;

    enum Stage { None, Available, Downloading, Installing, Failed }

    readonly string source, project;
    readonly DispatcherTimer timer;
    CancellationTokenSource? download;
    Release? release;
    Stage stage;
    string failure = "";

    public event PropertyChangedEventHandler? PropertyChanged;

    public Updates(bool enabled, string source = Latest, string project = Release.Project)
    {
        (this.source, this.project) = (source, project);
        timer = new DispatcherTimer { Interval = FirstLook };
        timer.Tick += async (_, _) =>
        {
            timer.Interval = Between;
            await Look();
        };
        Enabled = enabled;
    }

    public bool Enabled
    {
        get => timer.IsEnabled;
        set
        {
            if (value) timer.Start();
            else timer.Stop();
        }
    }

    public bool Found => stage != Stage.None;
    public bool CanInstall => stage is Stage.Available or Stage.Failed;
    public bool Downloading => stage == Stage.Downloading;
    public double Progress { get; private set; }
    public string Name => $"SkyVoice {release?.Version}";
    public string Title => stage switch
    {
        Stage.Downloading => $"Downloading {Name}",
        Stage.Installing => $"Installing {Name}",
        Stage.Failed => $"{Name} could not be downloaded",
        _ => $"{Name} is available",
    };
    public string Details => stage switch
    {
        Stage.Downloading => $"{Progress / 100 * Megabytes:0} of {Megabytes:0} MB",
        Stage.Installing => "SkyVoice opens again by itself.",
        Stage.Failed => failure,
        _ => $"{Megabytes:0} MB download. Your settings and voices are kept.",
    };

    double Megabytes => (release?.Size ?? 0) / 1e6;

    /// <summary>Ask GitHub for the newest version. Without an answer, the next try is a day later.</summary>
    public async Task Look()
    {
        if (stage is Stage.Downloading or Stage.Installing) return;
        await Task.Run(DeleteOldInstaller);  // this can take long while a virus scanner is still reading it
        try
        {
            var answer = await Task.Run(() =>
            {
                using var response = Request(source);
                using var reader = new StreamReader(response.GetResponseStream());
                return reader.ReadToEnd();
            });
            var newest = Release.Parse(answer, project);
            if (!Enabled || newest == null || newest.Version <= new Version(Current.ToString(3))) return;
            release = newest;
            Enter(Stage.Available);
        }
        catch (Exception error) when (error is WebException or IOException)
        {
        }
    }

    public async void Install()
    {
        if (!CanInstall) return;
        using var cancel = download = new CancellationTokenSource();
        Progress = 0;
        Enter(Stage.Downloading);
        try
        {
            var progress = new Progress<double>(share =>
            {
                Progress = share;
                Notify();
            });
            var setup = await Task.Run(() => Download(release!, progress, cancel.Token));
            Enter(Stage.Installing);
            using var installer = Process.Start(new ProcessStartInfo(setup, "/update") { UseShellExecute = false });
            await Task.Run(installer.WaitForExit);
            Enter(Stage.Available);  // still here, so it was cancelled
        }
        catch (OperationCanceledException)
        {
            Enter(Stage.Available);
        }
        catch (Exception error) when (error is WebException or IOException or UnauthorizedAccessException or Win32Exception)
        {
            failure = error is WebException ? "Check your internet connection and try again." : error.Message;
            Enter(Stage.Failed);
        }
        finally
        {
            download = null;
        }
    }

    public void Cancel() => download?.Cancel();

    public void Dispose()
    {
        timer.Stop();
        Cancel();
    }

    static void DeleteOldInstaller()
    {
        try
        {
            if (Directory.Exists(Folder)) Directory.Delete(Folder, true);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
        }
    }

    static string Download(Release release, IProgress<double> progress, CancellationToken cancel)
    {
        Directory.CreateDirectory(Folder);
        var setup = Path.Combine(Folder, "SkyVoiceSetup.exe");
        using var hash = SHA256.Create();
        using (var response = Request(release.Address))
        using (var from = response.GetResponseStream())
        using (var to = File.Create(setup))
        {
            var buffer = new byte[1 << 18];
            long done = 0;
            var shown = -1;
            for (int count; (count = from.Read(buffer, 0, buffer.Length)) > 0;)
            {
                cancel.ThrowIfCancellationRequested();
                to.Write(buffer, 0, count);
                hash.TransformBlock(buffer, 0, count, null, 0);
                done += count;
                var percent = (int)(100 * done / release.Size);
                if (percent == shown) continue;
                shown = percent;
                progress.Report(percent);
            }
        }
        hash.TransformFinalBlock(Array.Empty<byte>(), 0, 0);
        if (string.Concat(hash.Hash.Select(one => one.ToString("x2"))).Equals(release.Sha256, StringComparison.OrdinalIgnoreCase)) return setup;
        File.Delete(setup);
        throw new IOException("The download was damaged and has been deleted. Please try again.");
    }

    static WebResponse Request(string address)
    {
        var request = (HttpWebRequest)WebRequest.Create(address);
        request.UserAgent = "SkyVoice";
        (request.Timeout, request.ReadWriteTimeout) = (30_000, 30_000);
        return request.GetResponse();
    }

    void Enter(Stage next)
    {
        stage = next;
        Notify();
    }

    void Notify() => PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(null));
}
