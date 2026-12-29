// Jarvis clap helper for Windows: clap twice and Jarvis opens.
//
// The installer compiles this file on the user's own computer with the C#
// compiler that is part of Windows, so it must stay plain ASCII and C# 5.
// Sound is only measured for loudness. It is never saved and never sent.

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

/// <summary>Finds two claps in 16 kHz sound, 10 ms at a time.</summary>
public class ClapDetector
{
    public const int Rate = 16000;
    public const int Block = Rate / 100;

    // Times are in blocks. Measured on recorded claps, which fade in 40 to 140
    // ms; mouse clicks and keys take 10 to 30 ms, and speech goes on.
    const int LongestClap = 20;
    const int ShortestGap = 15;
    const int LongestGap = 80;
    const int Quiet = 30; // Before and after: applause and talking go on.
    const double Faded = 0.15;
    // Share of sharp sound. Claps have 0.7 or more, knocks and voices about 0.4.
    const double Sharp = 0.6;

    readonly double minLevel;
    readonly int shortestClap;
    double floor = 100; // Loudness of the room.
    double tail;        // How loud the echo of the last clap may still be.
    double before1, before2;
    int last;
    long now;
    long onset = -1;    // Start of the loud sound being heard, or -1.
    double peak, sharpSum, wholeSum;
    long first = -1, second = -1;
    double firstPeak;
    long lastSound = -1000; // Last loud moment that was not one of the claps.

    /// <param name="sensitivity">1 low, 2 normal, 3 high.</param>
    public ClapDetector(int sensitivity)
    {
        minLevel = sensitivity <= 1 ? 2000 : sensitivity == 2 ? 900 : 400;
        shortestClap = sensitivity >= 3 ? 2 : 3;
    }

    /// <summary>Feed one block; true once, when two claps were heard.</summary>
    public bool Feed(short[] samples, int offset)
    {
        // The difference between neighbours keeps the sharp part of a sound.
        double sharp = 0, whole = 0;
        for (int i = 0; i < Block; i++)
        {
            int value = samples[offset + i];
            double d = value - last;
            last = value;
            sharp += d * d;
            whole += (double)value * value;
        }
        double level = Math.Sqrt(sharp / Block);
        now++;
        tail *= 0.93;

        if (onset >= 0)
        {
            peak = Math.Max(peak, level);
            sharpSum += sharp;
            wholeSum += whole;
            if (level < peak * Faded) EndOfSound();
            else if (now - onset > LongestClap) Reject();
        }
        else
        {
            double limit = Math.Max(minLevel, floor * 6);
            // A clap comes out of nowhere; speech and music swell.
            if (level > limit && level > tail && level > 3 * before2)
            {
                onset = now;
                peak = level;
                sharpSum = sharp;
                wholeSum = whole;
            }
            else if (level > limit && level > tail) Reject();
            else floor += (level - floor) * (level > floor ? 0.01 : 0.1);
        }
        before2 = before1;
        before1 = level;

        if (onset >= 0) return false;
        if (second >= 0 && now - second > Quiet)
        {
            Forget();
            lastSound = now;
            return true;
        }
        if (first >= 0 && second < 0 && now - first > LongestGap) Reject();
        return false;
    }

    void EndOfSound()
    {
        long start = onset;
        bool clap = now - start >= shortestClap && sharpSum >= Sharp * Sharp * wholeSum;
        onset = -1;
        tail = peak * 0.4;
        if (!clap || second >= 0) Reject();
        else if (first < 0)
        {
            if (start - lastSound <= Quiet)
            {
                Reject();
                return;
            }
            first = start;
            firstPeak = peak;
        }
        // The same hands, so about as loud. Sooner than this it is an echo.
        else if (start - first >= ShortestGap && peak > firstPeak / 4 && peak < firstPeak * 4) second = start;
        else Reject();
    }

    void Reject()
    {
        onset = -1;
        lastSound = now;
        Forget();
    }

    void Forget()
    {
        first = -1;
        second = -1;
    }
}

/// <summary>The default microphone, through the sound system built into Windows.</summary>
class Microphone : IDisposable
{
    const int BufferCount = 4;
    const int BufferSamples = ClapDetector.Block * 10; // 0.1 s
    const int WaveMapper = -1;
    const int CallbackEvent = 0x00050000;
    const int HeaderDone = 1;

    [StructLayout(LayoutKind.Sequential, Pack = 2)]
    struct WaveFormat
    {
        public short Tag, Channels;
        public int SamplesPerSec, BytesPerSec;
        public short BlockAlign, BitsPerSample, Size;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct WaveHeader
    {
        public IntPtr Data;
        public int BufferLength, BytesRecorded;
        public IntPtr User;
        public int Flags, Loops;
        public IntPtr Next, Reserved;
    }

    [DllImport("winmm.dll")]
    static extern int waveInOpen(out IntPtr device, int id, ref WaveFormat format, IntPtr callback, IntPtr instance, int flags);
    [DllImport("winmm.dll")]
    static extern int waveInPrepareHeader(IntPtr device, IntPtr header, int size);
    [DllImport("winmm.dll")]
    static extern int waveInUnprepareHeader(IntPtr device, IntPtr header, int size);
    [DllImport("winmm.dll")]
    static extern int waveInAddBuffer(IntPtr device, IntPtr header, int size);
    [DllImport("winmm.dll")]
    static extern int waveInStart(IntPtr device);
    [DllImport("winmm.dll")]
    static extern int waveInReset(IntPtr device);
    [DllImport("winmm.dll")]
    static extern int waveInClose(IntPtr device);

    static readonly int HeaderSize = Marshal.SizeOf(typeof(WaveHeader));
    readonly AutoResetEvent ready = new AutoResetEvent(false);
    readonly IntPtr[] headers = new IntPtr[BufferCount];
    readonly short[] samples = new short[BufferSamples];
    IntPtr device;
    int next;
    DateTime lastSound = DateTime.UtcNow;

    public Microphone()
    {
        WaveFormat format = new WaveFormat();
        format.Tag = 1;
        format.Channels = 1;
        format.SamplesPerSec = ClapDetector.Rate;
        format.BytesPerSec = ClapDetector.Rate * 2;
        format.BlockAlign = 2;
        format.BitsPerSample = 16;
        Check(waveInOpen(out device, WaveMapper, ref format,
            ready.SafeWaitHandle.DangerousGetHandle(), IntPtr.Zero, CallbackEvent));
        try
        {
            for (int i = 0; i < BufferCount; i++)
            {
                WaveHeader header = new WaveHeader();
                header.Data = Marshal.AllocHGlobal(BufferSamples * 2);
                header.BufferLength = BufferSamples * 2;
                headers[i] = Marshal.AllocHGlobal(HeaderSize);
                Marshal.StructureToPtr(header, headers[i], false);
                Check(waveInPrepareHeader(device, headers[i], HeaderSize));
                Check(waveInAddBuffer(device, headers[i], HeaderSize));
            }
            Check(waveInStart(device));
        }
        catch
        {
            Dispose();
            throw;
        }
    }

    static void Check(int result)
    {
        if (result != 0) throw new IOException("Microphone error " + result);
    }

    /// <summary>Wait for sound, then hand over every full buffer.</summary>
    public void Read(Action<short[]> use)
    {
        ready.WaitOne(500);
        while (true)
        {
            WaveHeader header = (WaveHeader)Marshal.PtrToStructure(headers[next], typeof(WaveHeader));
            if ((header.Flags & HeaderDone) == 0) break;
            lastSound = DateTime.UtcNow;
            bool full = header.BytesRecorded == BufferSamples * 2;
            if (full) Marshal.Copy(header.Data, samples, 0, BufferSamples);
            Check(waveInAddBuffer(device, headers[next], HeaderSize));
            next = (next + 1) % BufferCount;
            if (full) use(samples);
        }
        // An unplugged microphone goes silent without an error.
        if (DateTime.UtcNow - lastSound > TimeSpan.FromSeconds(3)) throw new IOException("Microphone stopped");
    }

    public void Dispose()
    {
        if (device == IntPtr.Zero) return;
        waveInReset(device);
        foreach (IntPtr pointer in headers)
        {
            if (pointer == IntPtr.Zero) continue;
            waveInUnprepareHeader(device, pointer, HeaderSize);
            WaveHeader header = (WaveHeader)Marshal.PtrToStructure(pointer, typeof(WaveHeader));
            Marshal.FreeHGlobal(header.Data);
            Marshal.FreeHGlobal(pointer);
        }
        waveInClose(device);
        device = IntPtr.Zero;
        ready.Close();
    }
}

/// <summary>Opens, finds and closes the Jarvis window.</summary>
class JarvisWindow
{
    // In a window of its own the title is only the page's name. In a normal
    // browser window the browser's name follows, and that one is left alone:
    // closing it would close the user's other tabs too.
    const string PageTitle = "OpenJarvis";
    const string BrowserClass = "Chrome_WidgetWin_1";
    const byte KeyF24 = 0x87; // On no keyboard, so it cannot get in the way.
    const uint KeyUp = 2;
    const uint CloseMessage = 0x0010;
    const int Restore = 9;

    delegate bool WindowVisitor(IntPtr window, IntPtr extra);
    [DllImport("user32.dll")]
    static extern bool EnumWindows(WindowVisitor visitor, IntPtr extra);
    [DllImport("user32.dll")]
    static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll")]
    static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")]
    static extern bool ShowWindow(IntPtr window, int command);
    [DllImport("user32.dll")]
    static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")]
    static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern int GetWindowText(IntPtr window, StringBuilder text, int length);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern int GetClassName(IntPtr window, StringBuilder text, int length);
    [DllImport("user32.dll")]
    static extern bool PostMessage(IntPtr window, uint message, IntPtr w, IntPtr l);
    [DllImport("user32.dll")]
    static extern void keybd_event(byte key, byte scan, uint flags, UIntPtr extra);

    readonly string url;
    readonly string host;

    public JarvisWindow(string url)
    {
        this.url = url;
        host = new Uri(url).Host;
    }

    static List<IntPtr> Find(Predicate<string> title)
    {
        List<IntPtr> found = new List<IntPtr>();
        EnumWindows(delegate(IntPtr window, IntPtr extra)
        {
            if (!IsWindowVisible(window)) return true;
            StringBuilder text = new StringBuilder(256);
            GetClassName(window, text, text.Capacity);
            if (text.ToString() != BrowserClass) return true;
            text.Length = 0;
            GetWindowText(window, text, text.Capacity);
            if (title(text.ToString())) found.Add(window);
            return true;
        }, IntPtr.Zero);
        return found;
    }

    static List<IntPtr> FindJarvis()
    {
        return Find(delegate(string title) { return title == PageTitle; });
    }

    public static bool IsOpen()
    {
        return FindJarvis().Count > 0;
    }

    public static void Close()
    {
        foreach (IntPtr window in FindJarvis()) PostMessage(window, CloseMessage, IntPtr.Zero, IntPtr.Zero);
    }

    /// <summary>Close the error page that stands where Jarvis should be.</summary>
    public void CloseFailed()
    {
        string name = host;
        foreach (IntPtr window in Find(delegate(string title) { return title == name || title.StartsWith(name + "/"); }))
            PostMessage(window, CloseMessage, IntPtr.Zero, IntPtr.Zero);
    }

    static void PressF24()
    {
        keybd_event(KeyF24, 0, 0, UIntPtr.Zero);
        keybd_event(KeyF24, 0, KeyUp, UIntPtr.Zero);
    }

    /// <summary>
    /// Bring Jarvis to the front and tell the page to listen. The key press also
    /// lets the page play sound, which browsers refuse before any key or click.
    /// </summary>
    public static bool Call()
    {
        List<IntPtr> windows = FindJarvis();
        if (windows.Count == 0) return false;
        IntPtr window = windows[0];
        if (GetForegroundWindow() != window)
        {
            // Windows only lets the program with the latest key press do this.
            PressF24();
            if (IsIconic(window)) ShowWindow(window, Restore);
            SetForegroundWindow(window);
            Thread.Sleep(300);
        }
        if (GetForegroundWindow() == window) PressF24();
        return true;
    }

    public void Open()
    {
        string page = url + "/?clap=1";
        string browser = DefaultBrowser();
        if (browser != null)
        {
            try
            {
                Process.Start(browser, "--app=\"" + page + "\"");
                return;
            }
            catch (Exception) { } // Not installed after all.
        }
        Process.Start(page);
    }

    /// <summary>The page that starts a sleeping codespace, or null elsewhere.</summary>
    public string WakePage()
    {
        const string end = "-8000.app.github.dev";
        return host.EndsWith(end) ? "https://" + host.Substring(0, host.Length - end.Length) + ".github.dev" : null;
    }

    /// <summary>Jarvis needs the browser in which the user is signed in.</summary>
    static string DefaultBrowser()
    {
        object id = Registry.GetValue(
            @"HKEY_CURRENT_USER\Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice",
            "ProgId", null);
        string name = id == null ? "" : id.ToString();
        if (name.StartsWith("ChromeHTML")) return "chrome.exe";
        if (name.StartsWith("MSEdge")) return "msedge.exe";
        if (name.StartsWith("BraveHTML")) return "brave.exe";
        return null;
    }
}

class Tray : ApplicationContext
{
    const string AppName = "JarvisClap";
    const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
    static readonly string SettingsFile = Path.Combine(
        AppDomain.CurrentDomain.BaseDirectory, "settings.txt");

    readonly JarvisWindow jarvis;
    readonly NotifyIcon icon = new NotifyIcon();
    readonly SynchronizationContext screen;
    readonly MenuItem pauseItem;
    readonly MenuItem[] levelItems = new MenuItem[3];
    readonly ManualResetEvent stopping = new ManualResetEvent(false);
    readonly Thread listener;
    string[] games = { "cs2", "csgo" };
    volatile int sensitivity = 2;
    volatile bool paused;
    volatile bool gameOn;
    volatile bool micOk = true;
    volatile bool opening;

    Tray(string url)
    {
        jarvis = new JarvisWindow(url);
        LoadSettings();
        // Creating a control sets up the way back to this thread.
        using (new Control()) screen = SynchronizationContext.Current;

        pauseItem = new MenuItem("Pause (stop listening)", delegate { paused = !paused; ShowState(); });
        string[] names = { "Low (fewer mistakes)", "Normal", "High (quiet claps)" };
        for (int i = 0; i < 3; i++)
        {
            int level = i + 1;
            levelItems[i] = new MenuItem(names[i], delegate { sensitivity = level; SaveSettings(); ShowState(); });
        }
        icon.ContextMenu = new ContextMenu(new MenuItem[]
        {
            new MenuItem("Open Jarvis", delegate { Clapped(); }),
            pauseItem,
            new MenuItem("How well it hears claps", levelItems),
            new MenuItem("Games that turn me off...", delegate { EditSettings(); }),
            new MenuItem("-"),
            new MenuItem("Close until Windows starts again", delegate { Quit(); }),
            new MenuItem("Remove from this computer", delegate { Remove(); }),
        });
        icon.DoubleClick += delegate { Clapped(); };
        icon.Icon = SystemIcons.Application;
        icon.Visible = true;
        ShowState();
        Tell("Clap twice and Jarvis opens. He turns off while you play Counter-Strike.");

        listener = new Thread(Listen);
        listener.IsBackground = true;
        listener.Start();
        Thread watcher = new Thread(WatchGames);
        watcher.IsBackground = true;
        watcher.Start();
    }

    void Tell(string text)
    {
        icon.ShowBalloonTip(5000, "Jarvis", text, ToolTipIcon.None);
    }

    void OnScreen(Action action)
    {
        screen.Post(delegate { action(); }, null);
    }

    void ShowState()
    {
        icon.Text = gameOn ? "Jarvis: off while you play"
            : paused ? "Jarvis: paused"
            : !micOk ? "Jarvis: no microphone found"
            : "Jarvis: clap twice";
        pauseItem.Checked = paused;
        for (int i = 0; i < 3; i++) levelItems[i].Checked = sensitivity == i + 1;
    }

    void LoadSettings()
    {
        if (!File.Exists(SettingsFile)) return;
        foreach (string line in File.ReadAllLines(SettingsFile))
        {
            int split = line.IndexOf('=');
            if (split < 0 || line.StartsWith("#")) continue;
            string name = line.Substring(0, split).Trim();
            string value = line.Substring(split + 1).Trim();
            int level;
            if (name == "games") games = GameNames(value);
            else if (name == "sensitivity" && int.TryParse(value, out level) && level >= 1 && level <= 3)
                sensitivity = level;
        }
    }

    public static string[] GameNames(string list)
    {
        List<string> names = new List<string>();
        foreach (string part in list.Split(','))
        {
            string name = part.Trim();
            if (name.EndsWith(".exe", StringComparison.OrdinalIgnoreCase)) name = name.Substring(0, name.Length - 4);
            if (name.Length > 0) names.Add(name);
        }
        return names.ToArray();
    }

    void SaveSettings()
    {
        File.WriteAllLines(SettingsFile, new string[]
        {
            "# Jarvis stops listening and closes while one of these programs runs.",
            "# Write the names from Task Manager > Details, with commas between them.",
            "games=" + string.Join(", ", games),
            "sensitivity=" + sensitivity,
        });
    }

    void EditSettings()
    {
        SaveSettings();
        Process editor = Process.Start("notepad.exe", "\"" + SettingsFile + "\"");
        editor.EnableRaisingEvents = true;
        editor.Exited += delegate { OnScreen(delegate { LoadSettings(); ShowState(); }); };
    }

    void WatchGames()
    {
        while (!stopping.WaitOne(3000))
        {
            bool running = false;
            foreach (string game in games)
            {
                Process[] found = Process.GetProcessesByName(game);
                if (found.Length > 0) running = true;
                foreach (Process process in found) process.Dispose();
            }
            if (running == gameOn) continue;
            gameOn = running;
            if (running) JarvisWindow.Close();
            OnScreen(ShowState);
        }
    }

    void Listen()
    {
        while (!stopping.WaitOne(0))
        {
            if (paused || gameOn)
            {
                stopping.WaitOne(1000);
                continue;
            }
            try
            {
                using (Microphone microphone = new Microphone())
                {
                    SetMicrophone(true);
                    int level = sensitivity;
                    ClapDetector detector = new ClapDetector(level);
                    while (!paused && !gameOn && level == sensitivity && !stopping.WaitOne(0))
                    {
                        microphone.Read(delegate(short[] samples)
                        {
                            for (int at = 0; at < samples.Length; at += ClapDetector.Block)
                                if (detector.Feed(samples, at)) OnScreen(Clapped);
                        });
                    }
                }
            }
            catch (IOException)
            {
                // No microphone, or it was unplugged: look again in a moment.
                SetMicrophone(false);
                stopping.WaitOne(5000);
            }
        }
    }

    void SetMicrophone(bool ok)
    {
        if (micOk == ok) return;
        micOk = ok;
        OnScreen(ShowState);
    }

    void Clapped()
    {
        if (opening || gameOn) return;
        opening = true;
        Thread thread = new Thread(delegate()
        {
            try { OpenJarvis(); }
            catch (Exception error) { OnScreen(delegate { Tell("Could not open Jarvis: " + error.Message); }); }
            finally { opening = false; }
        });
        thread.IsBackground = true;
        thread.Start();
    }

    void OpenJarvis()
    {
        if (JarvisWindow.Call()) return;
        jarvis.Open();
        for (int i = 0; i < 50; i++)
        {
            Thread.Sleep(500);
            if (gameOn)
            {
                JarvisWindow.Close();
                return;
            }
            if (!JarvisWindow.IsOpen()) continue;
            Thread.Sleep(1000); // Let the page load before the key press.
            JarvisWindow.Call();
            return;
        }
        // No Jarvis after 25 seconds: his codespace is probably asleep.
        string wake = jarvis.WakePage();
        if (wake == null) return;
        jarvis.CloseFailed();
        Process.Start(wake);
        OnScreen(delegate { Tell("Jarvis was asleep. I am opening his codespace. When it is ready, clap again."); });
    }

    void Quit()
    {
        stopping.Set();
        listener.Join(2000);
        icon.Visible = false;
        ExitThread();
    }

    void Remove()
    {
        using (RegistryKey key = Registry.CurrentUser.OpenSubKey(RunKey, true))
            if (key != null) key.DeleteValue(AppName, false);
        Tell("Removed. Jarvis no longer listens for claps on this computer.");
        Quit();
    }

    [STAThread]
    static void Main(string[] args)
    {
        Uri address;
        if (args.Length != 1 || !Uri.TryCreate(args[0], UriKind.Absolute, out address)
            || (address.Scheme != "https" && address.Scheme != "http")) return;
        bool first;
        using (new Mutex(true, "Local\\" + AppName, out first))
        {
            if (!first) return;
            string url = address.GetLeftPart(UriPartial.Authority);
            using (RegistryKey key = Registry.CurrentUser.CreateSubKey(RunKey))
                key.SetValue(AppName, "\"" + Application.ExecutablePath + "\" " + url);
            Application.Run(new Tray(url));
        }
    }
}
