using System;
using System.Collections;
using System.Collections.Generic;
using System.ComponentModel;
using System.Linq;
using System.Windows.Threading;

namespace SkyVoice;

sealed class VoiceChoice
{
    public VoiceChoice(string id, string name, string about) => (Id, Name, About) = (id, name, about);

    public string Id { get; }
    public string Name { get; }
    public string About { get; }
    public override string ToString() => Name;
}

/// <summary>What the engine is doing, for the window and the tray menu to show and change.</summary>
sealed class Speaker : INotifyPropertyChanged, IDisposable
{
    readonly Dispatcher dispatcher;
    readonly DispatcherTimer volumeTimer;
    EngineProcess? engine;
    string voice = "", hebrew = "off", failure = "", download = "", problem = "";
    double volume = 1;
    bool ready, muted, wholePhrases;

    public event PropertyChangedEventHandler? PropertyChanged;

    public Speaker(Dispatcher dispatcher)
    {
        this.dispatcher = dispatcher;
        volumeTimer = new DispatcherTimer(TimeSpan.FromMilliseconds(200), DispatcherPriority.Background,
            (_, _) => SendVolume(), dispatcher);
        volumeTimer.Stop();
    }

    public IReadOnlyList<VoiceChoice> Voices { get; private set; } = Array.Empty<VoiceChoice>();
    public bool Ready => ready;
    public bool Failed => failure != "";
    public bool Busy => !Failed && (!ready || HebrewLoading || download != "");
    public bool CanRepeat { get; private set; }
    public bool HebrewLoading => hebrew == "loading";
    public bool CanChangeHebrew => ready && !HebrewLoading;
    public double Progress { get; private set; }
    public bool ProgressUnknown { get; private set; } = true;

    public VoiceChoice? Voice
    {
        get => Voices.FirstOrDefault(choice => choice.Id == voice);
        set
        {
            if (value == null || value.Id == voice) return;
            voice = value.Id;
            Change("voice", voice);
            Preview();
        }
    }

    public double Volume
    {
        get => volume * 100;
        set
        {
            volume = value / 100;
            Notify();
            volumeTimer.Stop();
            volumeTimer.Start();
        }
    }

    public bool Muted
    {
        get => muted;
        set => Change("muted", muted = value);
    }

    public bool Hebrew
    {
        get => hebrew is "on" or "loading";
        set => Change("hebrew", value);
    }

    public bool HebrewOn => hebrew == "on";

    public bool WholePhrases
    {
        get => wholePhrases;
        set => Change("wholePhrases", wholePhrases = value);
    }

    public string Status =>
        Failed ? "SkyVoice could not start"
        : !ready ? "Getting ready..."
        : muted ? "Muted"
        : HebrewLoading ? "Preparing Hebrew..."
        : download != "" ? "Downloading a voice..."
        : "Ready";

    public string Details =>
        Failed ? failure
        : download != "" ? download
        : problem != "" ? problem
        : !ready ? "The voice is being loaded."
        : muted ? "Skydive's replies are not spoken."
        : HebrewLoading ? "Replies are spoken again in a moment."
        : $"Skydive's replies are spoken by {Voice?.Name}.";

    public string HebrewDetails => hebrew switch
    {
        "loading" => "Preparing...",
        "on" => "SkyVoice notices by itself which sentences are Hebrew.",
        "failed" => "This did not work. Check your internet connection and free disk space, then try again.",
        _ => "Downloads 1.7 GB the first time it is turned on.",
    };

    public void Start()
    {
        engine?.Dispose();
        ready = false;
        failure = download = problem = "";
        try
        {
            engine = new EngineProcess();
        }
        catch (Exception error) when (error is System.IO.IOException or Win32Exception)
        {
            engine = null;
            Fail(error.Message);
            return;
        }
        engine.Received += message => dispatcher.BeginInvoke(() => Receive(message));
        engine.Ended += () => dispatcher.BeginInvoke(() => Fail("The speech engine stopped. Try again, or restart Windows if that does not help."));
        engine.Listen();
        Notify();
    }

    public void Stop() => engine?.Send(new { @do = "stop" });
    public void Repeat() => engine?.Send(new { @do = "repeat" });

    public void Preview()
    {
        problem = "";
        engine?.Send(new { @do = "preview" });
        Notify();
    }

    public void Dispose()
    {
        if (volumeTimer.IsEnabled) SendVolume();
        engine?.Dispose();
    }

    void SendVolume()
    {
        volumeTimer.Stop();
        Change("volume", volume);
    }

    void Change(string name, object value)
    {
        problem = "";
        engine?.Send(new { set = new Dictionary<string, object> { [name] = value } });
        Notify();
    }

    void Fail(string message)
    {
        if (!Failed) failure = message;
        ready = false;
        Notify();
    }

    void Receive(Dictionary<string, object> message)
    {
        switch (message["event"])
        {
            case "state":
                ready = (bool)message["ready"];
                muted = (bool)message["muted"];
                hebrew = (string)message["hebrew"];
                wholePhrases = (bool)message["wholePhrases"];
                voice = (string)message["voice"];
                CanRepeat = (bool)message["canRepeat"];
                if (!volumeTimer.IsEnabled) volume = Convert.ToDouble(message["volume"]);
                if (Voices.Count == 0) Voices = ((IEnumerable)message["voices"]).Cast<Dictionary<string, object>>().Select(Describe).ToList();
                if (ready && !HebrewLoading) download = "";
                break;
            case "progress":
                double done = Convert.ToDouble(message["done"]), total = Convert.ToDouble(message["total"]);
                ProgressUnknown = total <= 0 || done >= total;
                Progress = ProgressUnknown ? 0 : 100 * done / total;
                var failed = done == 0 && total == 0;
                problem = failed ? $"SkyVoice could not download {message["title"]}. Check your internet connection and free disk space." : "";
                download = failed || ready && !HebrewLoading && done >= total ? ""
                    : ProgressUnknown ? $"Preparing {message["title"]}..."
                    : $"Downloading {message["title"]}: {done / 1e6:N0} of {total / 1e6:N0} MB";
                break;
            case "noSound":
                problem = "Windows could not play the sound. Check that your speakers are connected, then try again.";
                break;
            case "failed":
                Fail((string)message["message"]);
                return;
        }
        Notify();
    }

    static VoiceChoice Describe(Dictionary<string, object> voice)
    {
        var parts = ((string)voice["label"]).TrimEnd(')').Split(new[] { " (" }, 2, StringSplitOptions.None);
        var about = parts[1];
        return new((string)voice["id"], parts[0], char.ToUpperInvariant(about[0]) + about.Substring(1));
    }

    void Notify() => PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(null));
}
