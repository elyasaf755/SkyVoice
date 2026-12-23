using System;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;

namespace SkyVoice;

/// <summary>
/// Runs the Python that lies next to it, in this process. The volume mixer and the Task Manager show
/// SkyVoice's name and icon this way, not those of Python.
/// </summary>
static class Program
{
    [MTAThread]
    static int Main(string[] arguments)
    {
        var all = new[] { Assembly.GetExecutingAssembly().Location }.Concat(arguments).ToArray();
        return Py_Main(all.Length, all);
    }

    [DllImport("python3.dll", CharSet = CharSet.Unicode, CallingConvention = CallingConvention.Cdecl)]
    static extern int Py_Main(int count, string[] arguments);
}
