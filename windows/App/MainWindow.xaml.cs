using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Windows;
using System.Windows.Controls;

namespace SkyVoice;

partial class MainWindow : ChromeWindow
{
    readonly Speaker speaker;
    readonly Updates updates;
    readonly Preferences preferences;

    public event Action? QuitWanted;

    internal MainWindow(Speaker speaker, Updates updates, Preferences preferences)
    {
        (this.speaker, this.updates, this.preferences) = (speaker, updates, preferences);
        InitializeComponent();
        MaxHeight = SystemParameters.WorkArea.Height;
        DataContext = speaker;
        UpdateNotice.DataContext = updates;
        CloseToTray.IsChecked = preferences.CloseToTray;
        LookForUpdates.IsChecked = preferences.LookForUpdates;
        ThemeBox.SelectedIndex = (int)preferences.Theme;
        About.Text = $"SkyVoice {Updates.Current.ToString(3)}. "
                     + "Speech is made on this PC. Not affiliated with OpenAI.";
    }

    public void Reveal()
    {
        Autostart.IsChecked = Preferences.StartWithWindows;
        Show();
        WindowState = WindowState.Normal;
        Activate();
    }

    /// <summary>Minimizing leaves only the icon next to the clock, and nothing on the taskbar.</summary>
    protected override void OnStateChanged(EventArgs e)
    {
        base.OnStateChanged(e);
        if (WindowState == WindowState.Minimized) Hide();
    }

    protected override void OnClosing(CancelEventArgs e)
    {
        base.OnClosing(e);
        if (Application.Current == null || Application.Current.Dispatcher.HasShutdownStarted) return;
        e.Cancel = true;
        if (preferences.CloseToTray) Hide();
        else QuitWanted?.Invoke();
    }

    void TryAgain(object sender, RoutedEventArgs e) => speaker.Start();
    void StopSpeaking(object sender, RoutedEventArgs e) => speaker.Stop();
    void RepeatReply(object sender, RoutedEventArgs e) => speaker.Repeat();
    void Listen(object sender, RoutedEventArgs e) => speaker.Preview();
    void InstallUpdate(object sender, RoutedEventArgs e) => updates.Install();
    void CancelUpdate(object sender, RoutedEventArgs e) => updates.Cancel();
    void ShowNews(object sender, RoutedEventArgs e) => Process.Start(Release.Project + "releases");
    void AutostartChanged(object sender, RoutedEventArgs e) => Preferences.StartWithWindows = Autostart.IsChecked == true;

    void CloseToTrayChanged(object sender, RoutedEventArgs e)
    {
        preferences.CloseToTray = CloseToTray.IsChecked == true;
        preferences.Save();
    }

    void LookForUpdatesChanged(object sender, RoutedEventArgs e)
    {
        updates.Enabled = preferences.LookForUpdates = LookForUpdates.IsChecked == true;
        preferences.Save();
    }

    void ThemeChanged(object sender, SelectionChangedEventArgs e)
    {
        var choice = (ThemeChoice)ThemeBox.SelectedIndex;
        if (choice == preferences.Theme) return;
        Theme.Choice = preferences.Theme = choice;
        preferences.Save();
    }
}
