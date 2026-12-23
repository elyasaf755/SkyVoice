using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using Forms = System.Windows.Forms;

namespace SkyVoice;

partial class InstallWindow : ChromeWindow
{
    readonly Installer installer;
    readonly InstallOptions options;
    readonly bool updating;
    CancellationTokenSource? running;
    Action first = () => { }, second = () => { };

    internal InstallWindow(Payload payload, Arguments arguments)
    {
        options = InstallOptions.From(arguments);
        updating = arguments.Has("update") && Installation.Folder != null;
        installer = new Installer(payload);
        InitializeComponent();
        Hebrew.IsChecked = UsesHebrew();
        if (Installation.Folder != null)
        {
            Heading.Text = "Update SkyVoice";
            InstallButton.Content = "Update";
            ProgressTitle.Text = "Updating SkyVoice";
            Hebrew.IsChecked = Installer.HebrewWasOn;
            Autostart.IsChecked = SkyVoice.Autostart.IsOn;
            Desktop.IsChecked = File.Exists(Shortcuts.Desktop);
        }
        Folder.Text = options.Folder;
        Space.Text = $"{payload.Size / 1e9:0.0} GB, plus the downloads above";
        if (updating) Loaded += async (_, _) => await Run(installer.Install);
    }

    /// <summary>Whether Hebrew is among the languages or keyboards of this Windows user.</summary>
    static bool UsesHebrew() =>
        CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "he"
        || CultureInfo.CurrentCulture.TwoLetterISOLanguageName == "he"
        || InputLanguageManager.Current.AvailableInputLanguages?.Cast<CultureInfo>()
            .Any(language => language.TwoLetterISOLanguageName == "he") == true;

    void ChangeFolder(object sender, RoutedEventArgs e)
    {
        using var dialog = new Forms.FolderBrowserDialog { Description = "Where should the SkyVoice folder be made?" };
        if (dialog.ShowDialog() != Forms.DialogResult.OK) return;
        var chosen = dialog.SelectedPath;
        options.Folder = Path.GetFileName(chosen) == "SkyVoice" ? chosen : Path.Combine(chosen, "SkyVoice");
        Folder.Text = options.Folder;
    }

    async void Install(object sender, RoutedEventArgs e)
    {
        options.Hebrew = Hebrew.IsChecked == true;
        options.Kokoro = Kokoro.IsChecked == true;
        options.Autostart = Autostart.IsChecked == true;
        options.Desktop = Desktop.IsChecked == true;
        await Run(installer.Install);
    }

    async Task Run(Func<InstallOptions, IProgress<Step>, CancellationToken, Task> work)
    {
        Show(ProgressPage);
        running = new CancellationTokenSource();
        try
        {
            await work(options, new Progress<Step>(Progress.Show), running.Token);
            End("SkyVoice is ready", "Its icon is next to the clock. Use Skydive as usual, and its replies are spoken.",
                "Open SkyVoice", Launch, "Close", Close);
            running = null;
            if (updating) Launch();
        }
        catch (OperationCanceledException)
        {
            if (installer.FilesInstalled) DownloadsMissing("The download was cancelled.");
            else End("Installation cancelled", "Nothing was changed.", "Close", Close);
        }
        catch (DownloadException error)
        {
            DownloadsMissing(error.Message);
        }
        catch (Exception error)
        {
            End("SkyVoice could not be installed", error.Message, "Back", () => Show(OptionsPage), "Close", Close);
        }
        finally
        {
            running = null;
        }
    }

    void DownloadsMissing(string reason) => End(
        "SkyVoice is installed, but some downloads are missing",
        reason + " SkyVoice downloads what is missing when you first use it.",
        "Try again", async () => await Run(installer.Download), "Finish later", Close);

    void End(string title, string text, string firstText, Action first, string? secondText = null, Action? second = null)
    {
        (EndTitle.Text, EndText.Text, FirstButton.Content, SecondButton.Content) = (title, text, firstText, secondText);
        (this.first, this.second) = (first, second ?? Close);
        SecondButton.Visibility = secondText == null ? Visibility.Collapsed : Visibility.Visible;
        Show(EndPage);
        FirstButton.Focus();
    }

    void Show(Panel page)
    {
        foreach (var one in new Panel[] { OptionsPage, ProgressPage, EndPage })
            one.Visibility = one == page ? Visibility.Visible : Visibility.Collapsed;
    }

    void Launch()
    {
        Process.Start(Path.Combine(options.Folder, "SkyVoice.exe"));
        Close();
    }

    void First(object sender, RoutedEventArgs e) => first();
    void Second(object sender, RoutedEventArgs e) => second();
    void Cancel(object sender, RoutedEventArgs e) => running?.Cancel();

    protected override void OnClosing(CancelEventArgs e)
    {
        base.OnClosing(e);
        if (running == null) return;
        running.Cancel();
        e.Cancel = true;  // the last page says what is left
    }
}
