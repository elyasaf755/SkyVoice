using System;
using System.Diagnostics;
using System.Windows.Controls;
using System.Windows.Threading;

namespace SkyVoice;

/// <summary>Shows a step with its bar and percentage, or with a running clock if it cannot be measured.</summary>
partial class StepView : UserControl
{
    readonly DispatcherTimer timer = new() { Interval = TimeSpan.FromSeconds(1) };
    readonly Stopwatch clock = new();

    public StepView()
    {
        InitializeComponent();
        timer.Tick += (_, _) => ShowTime();
    }

    internal void Show(Step step)
    {
        if (Text.Text != step.Text) clock.Restart();
        (Text.Text, Details.Text, Bar.Value) = (step.Text, step.Details, 100 * step.Share);
        timer.IsEnabled = step.Timed;
        if (step.Timed) ShowTime();
        else Amount.Text = $"{(int)(100 * step.Share)}%";
    }

    void ShowTime() => Amount.Text = clock.Elapsed.ToString(@"m\:ss");
}
