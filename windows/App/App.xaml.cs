using System;
using System.Linq;
using System.Threading;
using System.Windows;

namespace SkyVoice;

public partial class App : Application
{
    const string ShowSignal = @"Local\SkyVoice.Show";

    Mutex? instance;
    Speaker? speaker;
    Updates? updates;
    Tray? tray;
    MainWindow? window;

    protected override void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        var show = new EventWaitHandle(false, EventResetMode.AutoReset, ShowSignal);
        instance = new Mutex(true, @"Local\SkyVoice.Window", out var first);
        if (!first)
        {
            show.Set();
            Shutdown();
            return;
        }
        var preferences = Preferences.Load();
        Theme.Start(preferences.Theme);
        SteadyLists.Start();
        speaker = new Speaker(Dispatcher);
        updates = new Updates(preferences.LookForUpdates);
        window = new MainWindow(speaker, updates, preferences);
        window.QuitWanted += Shutdown;
        tray = new Tray(speaker, updates, window.Reveal, Shutdown);

        OnSignal(show, window.Reveal);
        OnSignal(new EventWaitHandle(false, EventResetMode.AutoReset, Paths.QuitSignal), Shutdown);
        speaker.Start();
        if (!e.Args.Contains("--tray")) window.Reveal();
    }

    protected override void OnExit(ExitEventArgs e)
    {
        tray?.Dispose();
        updates?.Dispose();
        speaker?.Dispose();
        base.OnExit(e);
    }

    void OnSignal(WaitHandle signal, Action action) => ThreadPool.RegisterWaitForSingleObject(
        signal, (_, _) => Dispatcher.BeginInvoke(action), null, Timeout.Infinite, false);
}
