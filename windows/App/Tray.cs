using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using Forms = System.Windows.Forms;

namespace SkyVoice;

/// <summary>The icon in the notification area and its menu.</summary>
sealed class Tray : IDisposable
{
    static readonly Color Active = Color.FromArgb(0x2F, 0x7D, 0xF6), Idle = Color.FromArgb(0x8A, 0x8F, 0x98), News = Color.FromArgb(0xFF, 0x9F, 0x1C);

    readonly Speaker speaker;
    readonly Updates updates;
    readonly Action open, quit;
    readonly Forms.NotifyIcon icon = new();
    readonly Window owner;  // an invisible window that takes the focus, so that the menu closes when it is lost
    (Color, bool, bool)? drawn;

    public Tray(Speaker speaker, Updates updates, Action open, Action quit)
    {
        (this.speaker, this.updates, this.open, this.quit) = (speaker, updates, open, quit);
        owner = new Window
        {
            Width = 0, Height = 0, Left = -9999, Top = -9999, WindowStyle = WindowStyle.None, ShowInTaskbar = false,
            ShowActivated = false, AllowsTransparency = true, Opacity = 0, Title = "SkyVoice menu",
        };
        icon.MouseClick += (_, click) =>
        {
            if (click.Button == Forms.MouseButtons.Left) open();
            else if (click.Button == Forms.MouseButtons.Right) ShowMenu();
        };
        speaker.PropertyChanged += (_, _) => Update();
        updates.PropertyChanged += (_, _) => Update();
        Update();
        icon.Visible = true;
    }

    public void Dispose()
    {
        icon.Visible = false;
        Free(icon.Icon);
        icon.Dispose();
        owner.Close();
    }

    void ShowMenu()
    {
        var menu = CreateMenu();
        owner.Show();
        SetForegroundWindow(new WindowInteropHelper(owner).Handle);
        menu.PlacementTarget = owner;
        menu.Placement = System.Windows.Controls.Primitives.PlacementMode.MousePoint;
        menu.Closed += (_, _) => owner.Hide();
        menu.IsOpen = true;
        menu.Focus();
    }

    ContextMenu CreateMenu()
    {
        var voices = new MenuItem { Header = "Voice", Icon = "\uE720", IsEnabled = speaker.Ready };
        foreach (var voice in speaker.Voices)
            voices.Items.Add(Item(voice.Name, "", () => speaker.Voice = voice, isChecked: voice == speaker.Voice));
        var menu = new ContextMenu();
        if (updates.CanInstall)
        {
            menu.Items.Add(Item($"Update to {updates.Name}", "\uE896", () =>
            {
                open();
                updates.Install();
            }));
            menu.Items.Add(new Separator());
        }
        foreach (var item in new Control[]
        {
            Item("Open SkyVoice", "\uE8A7", open),
            new Separator(),
            Item("Stop speaking", "\uE71A", speaker.Stop, speaker.Ready, shortcut: "Ctrl+Alt+."),
            Item("Repeat last reply", "\uE8EE", speaker.Repeat, speaker.CanRepeat),
            Item("Mute", "\uE74F", () => speaker.Muted = !speaker.Muted, speaker.Ready, speaker.Muted),
            new Separator(),
            voices,
            Item("Hebrew replies", "\uE774", () => speaker.Hebrew = !speaker.Hebrew, speaker.CanChangeHebrew, speaker.Hebrew),
            new Separator(),
            Item("Quit", "\uE7E8", quit),
        }) menu.Items.Add(item);
        return menu;
    }

    static MenuItem Item(string text, string sign, Action action, bool enabled = true, bool isChecked = false, string shortcut = "")
    {
        var item = new MenuItem { Header = text, Icon = sign, IsEnabled = enabled, IsChecked = isChecked, InputGestureText = shortcut };
        item.Click += (_, _) => action();
        return item;
    }

    void Update()
    {
        icon.Text = $"SkyVoice: {(updates.CanInstall ? "Update available" : speaker.Status)}";
        var look = (speaker.Ready && !speaker.Muted ? Active : Idle, speaker.Muted, updates.CanInstall);
        if (look.Equals(drawn)) return;
        drawn = look;
        var old = icon.Icon;
        icon.Icon = Draw(look.Item1, look.Item2, look.CanInstall);
        Free(old);
    }

    /// <summary>A speech bubble with sound waves, crossed out when muted, and with a dot when there is an update.</summary>
    static Icon Draw(Color colour, bool crossed, bool dotted)
    {
        var size = Math.Max(16, Forms.SystemInformation.SmallIconSize.Width);
        using var bitmap = new Bitmap(size, size);
        using (var canvas = Graphics.FromImage(bitmap))
        {
            canvas.SmoothingMode = SmoothingMode.AntiAlias;
            canvas.ScaleTransform(size / 64f, size / 64f);
            using var bubble = new GraphicsPath { FillMode = FillMode.Winding };
            bubble.AddArc(2, 4, 32, 32, 180, 90);
            bubble.AddArc(30, 4, 32, 32, 270, 90);
            bubble.AddArc(30, 18, 32, 32, 0, 90);
            bubble.AddLine(36, 50, 15, 63);
            bubble.AddArc(2, 18, 32, 32, 90, 90);
            bubble.CloseFigure();
            using var fill = new SolidBrush(colour);
            canvas.FillPath(fill, bubble);
            using var pen = new Pen(Color.White, 6) { StartCap = LineCap.Round, EndCap = LineCap.Round };
            if (crossed) canvas.DrawLine(pen, 20, 15, 44, 39);
            else foreach (var (x, height) in new[] { (17, 4), (27, 11), (37, 7), (47, 3) }) canvas.DrawLine(pen, x, 27 - height, x, 27 + height);
            if (dotted)
            {
                canvas.CompositingMode = CompositingMode.SourceCopy;
                canvas.FillEllipse(Brushes.Transparent, 34, 34, 30, 30);
                canvas.CompositingMode = CompositingMode.SourceOver;
                using var dot = new SolidBrush(News);
                canvas.FillEllipse(dot, 38, 38, 24, 24);
            }
        }
        return System.Drawing.Icon.FromHandle(bitmap.GetHicon());
    }

    static void Free(Icon? icon)
    {
        if (icon == null) return;
        DestroyIcon(icon.Handle);  // an icon made from a handle does not free it
        icon.Dispose();
    }

    [DllImport("user32.dll")]
    static extern bool DestroyIcon(IntPtr icon);

    [DllImport("user32.dll")]
    static extern bool SetForegroundWindow(IntPtr window);
}
