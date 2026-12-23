using System.Windows;
using System.Windows.Controls;

namespace SkyVoice;

/// <summary>
/// Pointing at an item of a list or menu selects it, and WPF scrolls it into view completely. An item cut
/// off at the edge would so slip away from under the mouse. Here only the keyboard scrolls to an item.
/// </summary>
static class SteadyLists
{
    public static void Start()
    {
        foreach (var type in new[] { typeof(ComboBoxItem), typeof(MenuItem) })
            EventManager.RegisterClassHandler(type, FrameworkElement.RequestBringIntoViewEvent,
                new RequestBringIntoViewEventHandler((item, e) => e.Handled = ((UIElement)item).IsMouseOver));
    }
}
