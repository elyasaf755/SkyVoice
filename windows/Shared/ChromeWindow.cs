using System;
using System.Windows;
using System.Windows.Input;

namespace SkyVoice;

/// <summary>A window with SkyVoice's own title bar. Its look is in Controls.xaml.</summary>
public class ChromeWindow : Window
{
    public ChromeWindow()
    {
        SetResourceReference(StyleProperty, typeof(ChromeWindow));
        CommandBindings.Add(new CommandBinding(SystemCommands.CloseWindowCommand, (_, _) => SystemCommands.CloseWindow(this)));
        CommandBindings.Add(new CommandBinding(SystemCommands.MinimizeWindowCommand, (_, _) => SystemCommands.MinimizeWindow(this)));
    }

    protected override void OnSourceInitialized(EventArgs e)
    {
        base.OnSourceInitialized(e);
        Theme.Frame(this);
    }
}
