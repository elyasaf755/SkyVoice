using System;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;

namespace SkyVoice;

/// <summary>
/// The installer, and in an installed SkyVoice, where it has no payload, the uninstaller.
///
///   SkyVoiceSetup.exe /update   (from SkyVoice itself: update at once, then open it again)
///   SkyVoiceSetup.exe /quiet [/hebrew] [/kokoro] [/autostart] [/desktop] [/offline] [/folder=PATH]
///   SkyVoiceUninstall.exe /quiet [/keep-models] [/keep-settings] [/keep-records]
/// </summary>
public partial class App : Application
{
    Uninstaller? uninstaller;
    Mutex? only;  // held until this program ends, so that two never work on the same folder

    protected override async void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        var arguments = new Arguments(e.Args);
        using var payload = Payload.Open();
        if (payload == null && !Uninstaller.RunsFromCopy(arguments))
        {
            if (Uninstaller.IsInstalled) Uninstaller.StartCopy(e.Args);
            else Complain("This installer is damaged or incomplete. Please download it again.", arguments);
            Shutdown(Uninstaller.IsInstalled ? 0 : 1);
            return;
        }
        if (payload == null) uninstaller = new Uninstaller(arguments);
        only = new Mutex(false, @"Local\SkyVoice.Setup", out var first);
        if (!first)
        {
            Complain("SkyVoice is already being installed or removed.", arguments);
            Shutdown(1);
            return;
        }
        if (arguments.Has("quiet"))
        {
            ShutdownMode = ShutdownMode.OnExplicitShutdown;
            Shutdown(await RunQuietly(payload, arguments));
            return;
        }
        Theme.Start(ThemeChoice.System);
        MainWindow = payload != null ? new InstallWindow(payload, arguments) : new UninstallWindow(uninstaller!);
        MainWindow.ShowDialog();
    }

    protected override void OnExit(ExitEventArgs e)
    {
        base.OnExit(e);
        uninstaller?.DeleteCopy();
        only?.Dispose();
    }

    static void Complain(string message, Arguments arguments)
    {
        if (arguments.Has("quiet")) Console.Error.WriteLine(message);
        else MessageBox.Show(message, "SkyVoice", MessageBoxButton.OK, MessageBoxImage.Warning);
    }

    async Task<int> RunQuietly(Payload? payload, Arguments arguments)
    {
        try
        {
            if (payload != null)
                await new Installer(payload).Install(InstallOptions.From(arguments), new Progress<Step>(), default);
            else
                await Task.Run(() => uninstaller!.Remove(RemovalOptions.From(arguments), new Progress<Step>()));
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine(error);
            return 1;
        }
    }
}
