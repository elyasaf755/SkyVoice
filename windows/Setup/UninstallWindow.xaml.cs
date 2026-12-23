using System;
using System.ComponentModel;
using System.Threading.Tasks;
using System.Windows;

namespace SkyVoice;

partial class UninstallWindow : ChromeWindow
{
    readonly Uninstaller uninstaller;
    bool working, recordsRemoved;

    internal UninstallWindow(Uninstaller uninstaller)
    {
        this.uninstaller = uninstaller;
        InitializeComponent();
        ModelsText.Text = $"{Uninstaller.ModelSize / 1e9:0.0} GB";
        SetupText.Text = string.Join(Environment.NewLine, uninstaller.SetupFiles);
        if (uninstaller.SetupFiles.Count > 0) return;
        SetupFile.IsChecked = false;
        SetupFile.Visibility = Visibility.Collapsed;
    }

    async void Remove(object sender, RoutedEventArgs e)
    {
        var options = new RemovalOptions
        {
            Models = Models.IsChecked == true,
            Settings = Settings.IsChecked == true,
            Records = Records.IsChecked == true,
            LaunchCache = LaunchCache.IsChecked == true,
            SetupFile = SetupFile.IsChecked == true,
        };
        OptionsPage.Visibility = Visibility.Collapsed;
        ProgressPage.Visibility = Visibility.Visible;
        working = true;
        try
        {
            var progress = new Progress<Step>(Progress.Show);
            var left = await Task.Run(() => uninstaller.Remove(options, progress));
            recordsRemoved = options.Records;
            if (left.Count > 0)
            {
                EndTitle.Text = "SkyVoice is removed, except for:";
                EndText.Text = string.Join(Environment.NewLine, left);
            }
        }
        catch (Exception error)
        {
            EndTitle.Text = "SkyVoice could not be removed completely";
            EndText.Text = error.Message;
        }
        working = false;
        ProgressPage.Visibility = Visibility.Collapsed;
        EndPage.Visibility = Visibility.Visible;
        CloseButton.Focus();
    }

    protected override void OnClosing(CancelEventArgs e)
    {
        base.OnClosing(e);
        e.Cancel = working;
        if (!working && recordsRemoved) uninstaller.RemoveRecords();  // what Windows noted about this window meanwhile
    }

    void CloseWindow(object sender, RoutedEventArgs e) => Close();
}
