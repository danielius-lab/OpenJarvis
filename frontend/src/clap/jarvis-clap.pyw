"""Jarvis clap helper for Windows: clap twice and Jarvis opens.

One file without extra packages, run by Python from the Microsoft Store. It
must stay a script: Smart App Control blocks unsigned programs, but not scripts
run by a signed one. Sound is only measured for loudness, never saved or sent.
"""

import ctypes
import json
import math
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from array import array
from ctypes import byref, c_int, c_ssize_t, c_uint16, c_uint32, c_void_p, sizeof
from operator import mul, sub
from pathlib import Path
from urllib.parse import urlsplit

JARVIS_URL = "__JARVIS_URL__"  # Filled in by the Settings page.
HOME = Path.home() / "JarvisClap"
TITLE = "Jarvis clap"
AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "JarvisClap"

RATE = 16000
BLOCK = RATE // 100  # 10 ms


class ClapDetector:
    """Finds two claps in 16 kHz sound, 10 ms at a time."""

    # Times are in blocks. Measured on recorded claps, which fade in 40 to 140
    # ms; mouse clicks and keys take 10 to 30 ms, and speech goes on.
    LONGEST_CLAP = 20
    SHORTEST_GAP = 15
    LONGEST_GAP = 80
    QUIET = 30  # Before and after: applause and talking go on.
    FADED = 0.15
    # Share of sharp sound. Claps have 0.7 or more, knocks and voices about 0.4.
    SHARP = 0.6

    def __init__(self, sensitivity=2):
        """Sensitivity is 1 (low), 2 (normal) or 3 (high)."""
        self.min_level = {1: 2000, 2: 900, 3: 400}[sensitivity]
        self.shortest_clap = 2 if sensitivity == 3 else 3
        self.level = 0.0  # Loudness of the latest block.
        self.floor = 100.0  # Loudness of the room.
        self.tail = 0.0  # How loud the echo of the last clap may still be.
        self.before = (0.0, 0.0)
        self.last = 0
        self.now = 0
        self.onset = None  # Start of the loud sound being heard.
        self.peak = self.sharp = self.whole = 0.0
        self.first = self.second = None
        self.first_peak = 0.0
        self.last_sound = -1000  # Last loud moment that was not a clap.

    def feed(self, block):
        """Take one block; True once, when two claps were heard."""
        # The difference between neighbours keeps the sharp part of a sound.
        steps = list(map(sub, block, [self.last, *block[:-1]]))
        self.last = block[-1]
        sharp = sum(map(mul, steps, steps))
        level = self.level = math.sqrt(sharp / BLOCK)
        self.now += 1
        self.tail *= 0.93

        if self.onset is not None:
            self.peak = max(self.peak, level)
            self.sharp += sharp
            self.whole += sum(map(mul, block, block))
            if level < self.peak * self.FADED:
                self._end_of_sound()
            elif self.now - self.onset > self.LONGEST_CLAP:
                self._reject()
        else:
            loud = level > max(self.min_level, self.floor * 6, self.tail)
            # A clap comes out of nowhere; speech and music swell.
            if loud and level > 3 * self.before[1]:
                self.onset = self.now
                self.peak = level
                self.sharp = sharp
                self.whole = sum(map(mul, block, block))
            elif loud:
                self._reject()
            else:
                pace = 0.01 if level > self.floor else 0.1
                self.floor += (level - self.floor) * pace
        self.before = (level, self.before[0])

        if self.onset is not None:
            return False
        if self.second is not None:
            if self.now - self.second > self.QUIET:
                self._reject()
                return True
        elif self.first is not None and self.now - self.first > self.LONGEST_GAP:
            self._reject()
        return False

    def _end_of_sound(self):
        start, self.onset = self.onset, None
        self.tail = self.peak * 0.4
        long_enough = self.now - start >= self.shortest_clap
        clap = long_enough and self.sharp >= self.SHARP**2 * self.whole
        if not clap or self.second is not None:
            self._reject()
        elif self.first is None:
            if start - self.last_sound > self.QUIET:
                self.first, self.first_peak = start, self.peak
            else:
                self._reject()
        # The same hands, so about as loud. Sooner than this it is an echo.
        elif (
            start - self.first >= self.SHORTEST_GAP
            and self.first_peak / 4 < self.peak < self.first_peak * 4
        ):
            self.second = start
        else:
            self._reject()

    def _reject(self):
        self.onset = self.first = self.second = None
        self.last_sound = self.now


class WaveFormat(ctypes.Structure):
    _pack_ = 2
    _layout_ = "ms"
    _fields_ = [
        ("tag", c_uint16),
        ("channels", c_uint16),
        ("samples_per_second", c_uint32),
        ("bytes_per_second", c_uint32),
        ("block_align", c_uint16),
        ("bits_per_sample", c_uint16),
        ("extra", c_uint16),
    ]


class WaveHeader(ctypes.Structure):
    _fields_ = [
        ("data", c_void_p),
        ("length", c_uint32),
        ("recorded", c_uint32),
        ("user", c_void_p),
        ("flags", c_uint32),
        ("loops", c_uint32),
        ("next", c_void_p),
        ("reserved", c_void_p),
    ]


class Microphone:
    """The default microphone, through the sound system built into Windows."""

    BUFFERS = 10  # A slow computer may be a second late.
    SAMPLES = BLOCK * 10  # 0.1 s
    DONE = 1

    def __init__(self):
        self.api = ctypes.WinDLL("winmm")
        self.api.waveInOpen.argtypes = [
            c_void_p,
            c_uint32,
            c_void_p,
            c_void_p,
            c_void_p,
            c_uint32,
        ]
        for name in ("PrepareHeader", "UnprepareHeader", "AddBuffer"):
            getattr(self.api, "waveIn" + name).argtypes = [c_void_p, c_void_p, c_uint32]
        for name in ("Start", "Reset", "Close"):
            getattr(self.api, "waveIn" + name).argtypes = [c_void_p]
        form = WaveFormat(1, 1, RATE, RATE * 2, 2, 16, 0)
        self.device = c_void_p()
        default = 0xFFFFFFFF
        self._check(
            self.api.waveInOpen(byref(self.device), default, byref(form), None, None, 0)
        )
        self.next = 0
        self.last_sound = time.monotonic()
        self.sounds = [(ctypes.c_int16 * self.SAMPLES)() for _ in range(self.BUFFERS)]
        self.headers = [
            WaveHeader(data=ctypes.addressof(sound), length=sizeof(sound))
            for sound in self.sounds
        ]
        try:
            for header in self.headers:
                self._header_call("PrepareHeader", header)
                self._header_call("AddBuffer", header)
            self._check(self.api.waveInStart(self.device))
        except OSError:
            self.close()
            raise

    @staticmethod
    def _check(result):
        if result:
            raise OSError(f"Microphone error {result}")

    def _header_call(self, name, header):
        call = getattr(self.api, "waveIn" + name)
        self._check(call(self.device, byref(header), sizeof(WaveHeader)))

    def read(self):
        """Wait a moment, then give the 10 ms blocks heard since last time."""
        time.sleep(0.1)
        blocks = []
        while self.headers[self.next].flags & self.DONE:
            header, sound = self.headers[self.next], self.sounds[self.next]
            self.last_sound = time.monotonic()
            if header.recorded == sizeof(sound):
                samples = array("h", bytes(sound)).tolist()
                blocks += [
                    samples[i : i + BLOCK] for i in range(0, self.SAMPLES, BLOCK)
                ]
            self._header_call("AddBuffer", header)
            self.next = (self.next + 1) % self.BUFFERS
        # An unplugged microphone goes silent without an error.
        if time.monotonic() - self.last_sound > 3:
            raise OSError("Microphone stopped")
        return blocks

    def close(self):
        self.api.waveInReset(self.device)
        for header in self.headers:
            self.api.waveInUnprepareHeader(
                self.device, byref(header), sizeof(WaveHeader)
            )
        self.api.waveInClose(self.device)


class ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("size", c_uint32),
        ("usage", c_uint32),
        ("id", c_uint32),
        ("heap", c_void_p),
        ("module", c_uint32),
        ("threads", c_uint32),
        ("parent", c_uint32),
        ("priority", c_int),
        ("flags", c_uint32),
        ("name", ctypes.c_wchar * 260),
    ]


def running_programs():
    """Names of the programs that run now, in small letters, without .exe."""
    api = ctypes.WinDLL("kernel32")
    api.CreateToolhelp32Snapshot.argtypes = [c_uint32, c_uint32]
    api.CreateToolhelp32Snapshot.restype = c_void_p
    api.Process32FirstW.argtypes = api.Process32NextW.argtypes = [c_void_p, c_void_p]
    api.CloseHandle.argtypes = [c_void_p]
    processes = 2
    snapshot = api.CreateToolhelp32Snapshot(processes, 0)
    entry = ProcessEntry(size=sizeof(ProcessEntry))
    names = set()
    more = api.Process32FirstW(snapshot, byref(entry))
    while more:
        names.add(program_name(entry.name))
        more = api.Process32NextW(snapshot, byref(entry))
    api.CloseHandle(snapshot)
    return names


def program_name(text):
    return text.strip().lower().removesuffix(".exe")


class JarvisWindow:
    """Opens, finds and closes the Jarvis window."""

    # In a window of its own the title is only the page's name. In a normal
    # browser window the browser's name follows, and that one is left alone:
    # closing it would close the user's other tabs too.
    PAGE_TITLE = "OpenJarvis"
    # What GitHub shows at the address of a stopped codespace.
    STOPPED_TITLE = "Page not found \u00b7 GitHub"
    BROWSER_CLASS = "Chrome_WidgetWin_1"
    KEY_F24 = 0x87  # On no keyboard, so it cannot get in the way.
    KEY_UP = 2
    CLOSE = 0x0010
    RESTORE = 9

    def __init__(self, url):
        self.url = url
        self.host = urlsplit(url).hostname or ""
        self.others = set()  # Browser windows from before the codespace's.
        self.api = ctypes.WinDLL("user32")
        self.visitor = ctypes.WINFUNCTYPE(c_int, c_void_p, c_ssize_t)
        self.api.EnumWindows.argtypes = [self.visitor, c_ssize_t]
        self.api.GetForegroundWindow.restype = c_void_p
        self.api.PostMessageW.argtypes = [c_void_p, c_uint32, c_void_p, c_void_p]
        self.api.ShowWindowAsync.argtypes = [c_void_p, c_int]
        self.api.keybd_event.argtypes = [
            ctypes.c_ubyte,
            ctypes.c_ubyte,
            c_uint32,
            c_void_p,
        ]
        for name in ("GetClassNameW", "GetWindowTextW"):
            getattr(self.api, name).argtypes = [c_void_p, ctypes.c_wchar_p, c_int]
        for name in ("IsWindowVisible", "IsIconic", "SetForegroundWindow"):
            getattr(self.api, name).argtypes = [c_void_p]

    def _find(self, wanted):
        found = []

        def visit(window, _):
            text = ctypes.create_unicode_buffer(256)
            self.api.GetClassNameW(window, text, 256)
            if text.value == self.BROWSER_CLASS and self.api.IsWindowVisible(window):
                self.api.GetWindowTextW(window, text, 256)
                if wanted(text.value):
                    found.append(window)
            return 1

        self.api.EnumWindows(self.visitor(visit), 0)
        return found

    def find(self):
        return self._find(lambda title: title == self.PAGE_TITLE)

    def close(self):
        for window in self.find():
            self.api.PostMessageW(window, self.CLOSE, None, None)

    def find_stopped(self):
        return self._find(lambda title: title == self.STOPPED_TITLE)

    def close_failed(self):
        """Close the error pages that stand where Jarvis should be."""
        unreachable = self._find(
            lambda title: title == self.host or title.startswith(self.host + "/")
        )
        for window in self.find_stopped() + unreachable:
            self.api.PostMessageW(window, self.CLOSE, None, None)

    def _press_f24(self):
        self.api.keybd_event(self.KEY_F24, 0, 0, None)
        self.api.keybd_event(self.KEY_F24, 0, self.KEY_UP, None)

    def call(self):
        """Bring Jarvis to the front and tell the page to listen.

        The key press also lets the page play sound, which browsers refuse
        before any key or click.
        """
        windows = self.find()
        if not windows:
            return False
        window = windows[0]
        if self.api.GetForegroundWindow() != window:
            # Windows only lets the program with the latest key press do this.
            self._press_f24()
            if self.api.IsIconic(window):
                self.api.ShowWindowAsync(window, self.RESTORE)
            self.api.SetForegroundWindow(window)
            time.sleep(0.3)
        if self.api.GetForegroundWindow() == window:
            self._press_f24()
        return True

    def open(self):
        self._open_page(self.url + "/?clap=1")

    @staticmethod
    def _open_page(page):
        browser = default_browser()
        if browser:
            subprocess.Popen([browser, f"--app={page}"])
        else:
            os.startfile(page)

    def wake_page(self):
        """The page that starts a sleeping codespace, or None elsewhere."""
        end = "-8000.app.github.dev"
        if not self.host.endswith(end):
            return None
        return f"https://{self.host.removesuffix(end)}.github.dev"

    def start_codespace(self):
        """Open the page that starts the codespace, in a window of its own."""
        self.others = set(self._find(lambda title: True))
        self._open_page(self.wake_page())

    def close_codespace(self):
        """Close that window again: its editor is heavy for a slow computer."""
        for window in self._find(
            lambda title: "Codespaces" in title or "Visual Studio Code" in title
        ):
            if window not in self.others:
                self.api.PostMessageW(window, self.CLOSE, None, None)

    def reply(self):
        """What his address answers without signing in, or None.

        Only good for noticing a change: it differs once he is running.
        """

        class Stay(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *_):
                return None

        try:
            opener = urllib.request.build_opener(Stay)
            with opener.open(self.url, timeout=5) as answer:
                return answer.status, ""
        except urllib.error.HTTPError as error:
            return error.code, (error.headers.get("Location") or "").split("?")[0]
        except OSError:
            return None


def default_browser():
    """Path of the default browser if it can open a window of its own.

    Jarvis needs the browser in which the user is signed in.
    """
    import winreg

    def read(root, key, name):
        try:
            with winreg.OpenKey(root, key) as opened:
                return winreg.QueryValueEx(opened, name)[0]
        except OSError:
            return ""

    choice = read(
        winreg.HKEY_CURRENT_USER,
        r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations"
        r"\https\UserChoice",
        "ProgId",
    )
    programs = {
        "ChromeHTML": "chrome.exe",
        "MSEdge": "msedge.exe",
        "BraveHTML": "brave.exe",
    }
    for start, program in programs.items():
        if not choice.startswith(start):
            continue
        key = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{program}"
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            path = read(root, key, "").strip('"')
            if path and os.path.exists(path):
                return path
    return None


def set_autostart(on):
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY) as key:
        if on:
            python = Path(sys.executable).with_name("pythonw.exe")
            if not python.exists():
                python = Path(sys.executable)
            command = f'"{python}" "{HOME / "jarvis-clap.pyw"}" --quiet'
            winreg.SetValueEx(key, AUTOSTART_NAME, 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(key, AUTOSTART_NAME)
            except FileNotFoundError:
                pass


class Settings:
    """Choices kept between starts."""

    def __init__(self, path):
        self.path = path
        self.sensitivity = 2
        self.games = ["cs2", "csgo"]
        self.autostart = True
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if saved.get("sensitivity") in (1, 2, 3):
            self.sensitivity = saved["sensitivity"]
        self.games = [str(game) for game in saved.get("games", self.games)]
        self.autostart = bool(saved.get("autostart", True))

    def save(self):
        values = {k: v for k, v in vars(self).items() if k != "path"}
        self.path.write_text(json.dumps(values, indent=2), encoding="utf-8")


class Helper:
    """Listens, watches for games and opens Jarvis; the window shows it."""

    # Starting a stopped codespace takes from half a minute to a few minutes.
    WAKE_SECONDS = 360
    LOOK_EVERY = 2
    TRY_AGAIN = 6
    TRY_ANYWAY = 20  # In case a look from outside does not show that he is up.

    def __init__(self, settings, jarvis):
        self.settings = settings
        self.jarvis = jarvis
        self.paused = False
        self.playing = False
        self.microphone_ok = True
        self.silent = False
        self.loudest = 0.0  # Since the window last asked.
        self.needed = 1.0  # As loud as a clap has to be.
        self.stopping = threading.Event()
        self.opening = threading.Lock()
        self.clapped_again = threading.Event()
        self.messages = queue.Queue()  # Text, and whether to show it anywhere.

    def say(self, text, important=False):
        self.messages.put((text, important))

    def take_loudest(self):
        """How loud it was since the last call, where 1 can be a clap."""
        loudest, self.loudest = self.loudest, 0.0
        return loudest / self.needed

    def start(self):
        for work in (self._listen, self._watch_games):
            threading.Thread(target=work, daemon=True).start()

    @property
    def status(self):
        if self.playing:
            return "Off while you play."
        if self.paused:
            return "Paused."
        if not self.microphone_ok:
            return "I can't find a microphone."
        if self.silent:
            return "My microphone hears nothing at all."
        return "Listening. Clap twice."

    def _watch_games(self):
        while not self.stopping.wait(3):
            names = {program_name(game) for game in self.settings.games} - {""}
            playing = bool(names and names & running_programs())
            if playing and not self.playing:
                self.playing = True
                self.jarvis.close()
            self.playing = playing

    def _listen(self):
        while not self.stopping.is_set():
            if self.paused or self.playing:
                self.stopping.wait(0.5)
                continue
            try:
                microphone = Microphone()
            except OSError:
                self.microphone_ok = False
                self.stopping.wait(5)
                continue
            self.microphone_ok = True
            try:
                self._hear(microphone)
            except OSError:
                self.stopping.wait(1)  # Unplugged: look again in a moment.
            except Exception as error:  # Never go deaf without a word.
                self.say(f"Listening went wrong: {error!r}", important=True)
                self.stopping.wait(1)
            finally:
                microphone.close()

    def _hear(self, microphone):
        level = self.settings.sensitivity
        detector = ClapDetector(level)
        self.needed = detector.min_level
        last_sound = time.monotonic()
        while not (self.paused or self.playing or self.stopping.is_set()):
            if level != self.settings.sensitivity:
                return
            for block in microphone.read():
                waiting = detector.first is not None
                if detector.feed(block):
                    self.say("I heard two claps. Opening Jarvis...")
                    self.clapped()
                elif detector.first is not None and not waiting:
                    self.say("I heard one clap. Clap two times, quickly.")
                self.loudest = max(self.loudest, detector.level)
                # A real room always has some noise; a blocked one has none.
                if detector.level > 0:
                    last_sound = time.monotonic()
            self.silent = time.monotonic() - last_sound > 5

    def clapped(self):
        threading.Thread(target=self._open_jarvis, daemon=True).start()

    def _open_jarvis(self):
        if self.playing:
            return
        if not self.opening.acquire(blocking=False):
            self.clapped_again.set()
            self.say("I am still opening Jarvis.", important=True)
            return
        try:
            if self.jarvis.call():
                self.say("Jarvis was already open. I called him.")
            else:
                self._open_new()
        except Exception as error:  # Shown to the user: there is no console.
            self.say(f"Could not open Jarvis: {error}", important=True)
        finally:
            self.opening.release()

    def _open_new(self):
        if self._try_open(40):
            return
        page = self.jarvis.wake_page()
        if not page or self.playing or self.stopping.is_set():
            return
        # His codespace is stopped. Opening its page starts it.
        asleep = self.jarvis.reply()
        self.jarvis.start_codespace()
        self.say(
            "Jarvis was off. I am starting him, this can take a minute.",
            important=True,
        )
        self.clapped_again.clear()
        started = time.monotonic()
        next_try, latest_try = started, started + self.TRY_ANYWAY
        while time.monotonic() - started < self.WAKE_SECONDS:
            again = self.clapped_again.wait(self.LOOK_EVERY)  # A clap tries at once.
            self.clapped_again.clear()
            if self.stopping.is_set() or self.playing:
                return
            now = time.monotonic()
            up = now >= next_try and self.jarvis.reply() not in (None, asleep)
            if not (up or again or now >= latest_try):
                continue
            if self.jarvis.call() or self._try_open(12):
                self.jarvis.close_codespace()
                self.say("Jarvis is awake.")
                return
            # Not yet: do not make windows flash all the time.
            next_try = time.monotonic() + self.TRY_AGAIN
            latest_try = time.monotonic() + self.TRY_ANYWAY
        self.say("Jarvis did not start. Look at his GitHub page.", important=True)

    def _try_open(self, seconds):
        """Open Jarvis and call him; False if he does not answer in time."""
        self.jarvis.close_failed()
        self.jarvis.open()
        for _ in range(seconds * 2):
            time.sleep(0.5)
            if self.playing:
                self.jarvis.close()
                return True
            if self.jarvis.find():
                time.sleep(1)  # Let the page load before the key press.
                self.jarvis.call()
                self.say("Jarvis is open.")
                return True
            if self.jarvis.find_stopped():
                break
        self.jarvis.close_failed()
        return False


class IconData(ctypes.Structure):
    _fields_ = [
        ("size", c_uint32),
        ("window", c_void_p),
        ("id", c_uint32),
        ("parts", c_uint32),
        ("message", c_uint32),
        ("icon", c_void_p),
        ("tip", ctypes.c_wchar * 128),
        ("state", c_uint32),
        ("state_mask", c_uint32),
        ("info", ctypes.c_wchar * 256),
        ("version", c_uint32),
        ("info_title", ctypes.c_wchar * 64),
        ("info_flags", c_uint32),
        ("guid", ctypes.c_ubyte * 16),
        ("balloon", c_void_p),
    ]


class WindowClass(ctypes.Structure):
    _fields_ = [
        ("style", c_uint32),
        ("procedure", c_void_p),
        ("class_extra", c_int),
        ("window_extra", c_int),
        ("instance", c_void_p),
        ("icon", c_void_p),
        ("cursor", c_void_p),
        ("background", c_void_p),
        ("menu", ctypes.c_wchar_p),
        ("name", ctypes.c_wchar_p),
    ]


def icon_pixels(size=32):
    """A cyan ring around a dot, as blue, green, red and opacity bytes."""
    pixels = bytearray()
    for y in range(size):
        for x in range(size):
            far = math.hypot(x - (size - 1) / 2, y - (size - 1) / 2) / size
            painted = far < 0.18 or 0.34 < far < 0.48
            pixels += b"\xee\xd3\x22\xff" if painted else b"\0\0\0\0"
    return bytes(pixels)


class TrayIcon:
    """The icon next to the clock. A click calls `clicked`, on another thread."""

    MESSAGE = 0x8001
    CLICKS = (0x0202, 0x0205)  # Left and right button released.
    ADD, CHANGE, DELETE = 0, 1, 2
    BALLOON = 0x10

    def __init__(self, clicked):
        self.clicked = clicked
        self.visible = False
        self.data = None

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def remove(self):
        if self.visible:
            self.visible = False
            self.shell.Shell_NotifyIconW(self.DELETE, byref(self.data))

    def tell(self, text):
        """Show a short message beside the clock."""
        if not self.visible:
            return
        self.data.parts |= self.BALLOON
        self.data.info_title, self.data.info = "Jarvis", text[:250]
        self.shell.Shell_NotifyIconW(self.CHANGE, byref(self.data))
        self.data.parts &= ~self.BALLOON

    def _run(self):
        try:
            self._create()
        except (OSError, AttributeError):
            return  # The window then stays on the taskbar instead.
        message = (ctypes.c_ubyte * 64)()  # Room for a MSG.
        while self.user.GetMessageW(message, None, 0, 0) > 0:
            self.user.DispatchMessageW(message)

    def _create(self):
        self.user = user = ctypes.WinDLL("user32")
        self.shell = ctypes.WinDLL("shell32")
        procedure = ctypes.WINFUNCTYPE(
            c_ssize_t, c_void_p, c_uint32, ctypes.c_size_t, c_ssize_t
        )
        user.DefWindowProcW.argtypes = [
            c_void_p,
            c_uint32,
            ctypes.c_size_t,
            c_ssize_t,
        ]
        user.DefWindowProcW.restype = c_ssize_t
        user.RegisterClassW.argtypes = [c_void_p]
        user.CreateWindowExW.argtypes = [
            c_uint32,
            ctypes.c_wchar_p,
            ctypes.c_wchar_p,
            c_uint32,
            *[c_int] * 4,
            *[c_void_p] * 4,
        ]
        user.CreateWindowExW.restype = c_void_p
        user.CreateIcon.argtypes = [
            c_void_p,
            c_int,
            c_int,
            ctypes.c_ubyte,
            ctypes.c_ubyte,
            ctypes.c_char_p,
            ctypes.c_char_p,
        ]
        user.CreateIcon.restype = c_void_p
        user.GetMessageW.argtypes = [c_void_p, c_void_p, c_uint32, c_uint32]
        user.DispatchMessageW.argtypes = [c_void_p]
        self.shell.Shell_NotifyIconW.argtypes = [c_uint32, c_void_p]
        # Sent when the taskbar starts, also after a crash of Explorer.
        taskbar_started = user.RegisterWindowMessageW("TaskbarCreated")

        def handle(window, message, w, l_param):
            if message == self.MESSAGE and l_param in self.CLICKS:
                self.clicked()
            elif message == taskbar_started:
                self._add()
            return user.DefWindowProcW(window, message, w, l_param)

        self.procedure = procedure(handle)  # Windows calls it: keep it alive.
        name = "JarvisClapIcon"
        window_class = WindowClass(
            procedure=ctypes.cast(self.procedure, c_void_p), name=name
        )
        user.RegisterClassW(byref(window_class))
        window = user.CreateWindowExW(
            0, name, name, 0, 0, 0, 0, 0, None, None, None, None
        )
        if not window:
            raise OSError("No window for the icon")
        size = 32
        self.data = IconData(
            size=sizeof(IconData),
            window=window,
            id=1,
            parts=1 | 2 | 4,  # Message, icon and tip.
            message=self.MESSAGE,
            icon=user.CreateIcon(
                None, size, size, 1, 32, bytes(size * size // 8), icon_pixels(size)
            ),
            tip="Jarvis: clap twice",
        )
        self._add()

    def _add(self):
        added = self.shell.Shell_NotifyIconW(self.ADD, byref(self.data))
        self.visible = bool(added)


def show_window(helper, quiet, only):
    """The small window with the switches. It hides; "Turn off" ends the helper."""
    import tkinter as tk

    back, text, faint, accent = "#0b1220", "#e2e8f0", "#94a3b8", "#22d3ee"
    root = tk.Tk()
    root.withdraw()  # Until it is known whether anyone wants to see it.
    root.title(TITLE)
    root.configure(bg=back, padx=20, pady=16)
    root.resizable(False, False)
    settings = helper.settings
    style = {"bg": back, "fg": text, "anchor": "w", "font": ("Segoe UI", 10)}
    choice = {
        **style,
        "highlightthickness": 0,
        "selectcolor": back,
        "activebackground": back,
        "activeforeground": text,
    }

    status = tk.Label(root, **{**style, "fg": accent, "font": ("Segoe UI", 14)})
    status.pack(fill="x")
    news = tk.Label(root, wraplength=300, justify="left", **{**style, "fg": faint})
    news.pack(fill="x", pady=(2, 8))
    # How loud it is now. A clap has to reach past the white line.
    width, line = 300, 200
    meter = tk.Canvas(root, width=width, height=10, bg="#1e293b", highlightthickness=0)
    bar = meter.create_rectangle(0, 0, 0, 10, fill=accent, width=0)
    meter.create_line(line, 0, line, 10, fill=text, width=2)
    meter.pack(anchor="w")
    tk.Label(
        root,
        text="A clap has to pass the white line.",
        **{**style, "fg": faint, "font": ("Segoe UI", 9)},
    ).pack(fill="x", pady=(2, 12))

    def pause():
        helper.paused = not helper.paused
        refresh()

    buttons = tk.Frame(root, bg=back)
    buttons.pack(fill="x", pady=(0, 12))
    button = {"font": ("Segoe UI", 10), "relief": "flat", "padx": 12, "pady": 4}
    button["highlightthickness"] = 0
    tk.Button(
        buttons, text="Open Jarvis", bg=accent, command=helper.clapped, **button
    ).pack(side="left")
    pause_button = tk.Button(buttons, command=pause, bg="#1e293b", fg=text, **button)
    pause_button.pack(side="left", padx=8)
    tk.Button(
        buttons, text="Turn off", command=root.destroy, bg="#1e293b", fg=text, **button
    ).pack(side="left")

    def save():
        settings.sensitivity = level.get()
        settings.games = [g.strip() for g in games.get().split(",") if g.strip()]
        settings.autostart = autostart.get()
        settings.save()

    def switch_autostart():
        save()
        set_autostart(settings.autostart)

    tk.Label(root, text="How well I hear claps", **style).pack(fill="x")
    level = tk.IntVar(root, settings.sensitivity)
    levels = ("Low (fewer mistakes)", "Normal", "High (quiet claps)")
    for value, name in enumerate(levels, start=1):
        tk.Radiobutton(
            root, text=name, value=value, variable=level, command=save, **choice
        ).pack(fill="x")
    tk.Label(root, text="Turn off while these run", **style).pack(
        fill="x", pady=(12, 2)
    )
    games = tk.StringVar(root, ", ".join(settings.games))
    tk.Entry(
        root,
        textvariable=games,
        bg="#1e293b",
        fg=text,
        insertbackground=text,
        relief="flat",
        highlightthickness=0,
        font=("Segoe UI", 10),
    ).pack(fill="x", ipady=4)
    games.trace_add("write", lambda *_: save())
    autostart = tk.BooleanVar(root, settings.autostart)
    tk.Checkbutton(
        root,
        text="Start with Windows",
        variable=autostart,
        command=switch_autostart,
        **choice,
    ).pack(fill="x", pady=(10, 0))
    tk.Label(
        root,
        text="You can close this window: I keep listening.\n"
        "To see it again, click my blue icon next to the clock.\n"
        "It can hide behind the small arrow there.",
        justify="left",
        **{**style, "fg": faint, "font": ("Segoe UI", 9)},
    ).pack(fill="x", pady=(10, 0))

    def refresh():
        status["text"] = helper.status
        pause_button["text"] = "Listen again" if helper.paused else "Pause"

    clicked = threading.Event()
    icon = TrayIcon(clicked.set)
    icon.start()

    def show():
        root.deiconify()
        root.lift()
        root.focus_force()

    def hide():
        # Without an icon the taskbar is the only way back.
        if icon.visible:
            root.withdraw()
        else:
            root.iconify()

    root.protocol("WM_DELETE_WINDOW", hide)

    def update():
        refresh()
        if only.asked_to_quit():
            root.destroy()
            return
        if clicked.is_set() or only.asked_to_show():
            clicked.clear()
            show()
        hidden = root.state() != "normal"
        while not helper.messages.empty():
            news["text"], important = helper.messages.get()
            if important and hidden:
                icon.tell(news["text"])
        # Square root: quiet sounds should still move the bar.
        reach = min(width, line * math.sqrt(helper.take_loudest()))
        meter.coords(bar, 0, 0, reach, 10)
        root.after(300 if hidden else 100, update)

    update()
    if not quiet:
        show()
    root.mainloop()
    icon.remove()
    helper.stopping.set()


class OnlyCopy:
    """Makes sure one helper listens, and lets a second start talk to it."""

    FREE = (0, 0x80)  # 0x80: the last one ended without letting go.

    def __init__(self):
        self.api = api = ctypes.WinDLL("kernel32")
        api.CreateMutexW.argtypes = [c_void_p, c_int, ctypes.c_wchar_p]
        api.CreateEventW.argtypes = [c_void_p, c_int, c_int, ctypes.c_wchar_p]
        api.CreateMutexW.restype = api.CreateEventW.restype = c_void_p
        api.WaitForSingleObject.argtypes = [c_void_p, c_uint32]
        api.SetEvent.argtypes = [c_void_p]
        self.lock = api.CreateMutexW(None, 0, "Local\\JarvisClap")
        self.show = api.CreateEventW(None, 0, 0, "Local\\JarvisClapShow")
        self.quit = api.CreateEventW(None, 0, 0, "Local\\JarvisClapQuit")

    def claim(self, wait=0):
        return self.api.WaitForSingleObject(self.lock, wait) in self.FREE

    def ask_to_show(self):
        self.api.SetEvent(self.show)

    def asked_to_show(self):
        return self.api.WaitForSingleObject(self.show, 0) == 0

    def replace(self):
        """End the running helper, which is another version, and take over."""
        self.api.SetEvent(self.quit)
        # The first version knows no events, but ends when its window closes.
        user = ctypes.WinDLL("user32")
        user.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        user.FindWindowW.restype = c_void_p
        user.PostMessageW.argtypes = [c_void_p, c_uint32, c_void_p, c_void_p]
        window = user.FindWindowW(None, TITLE)
        if window:
            user.PostMessageW(window, JarvisWindow.CLOSE, None, None)
        claimed = self.claim(8000)
        # Nobody may have heard it; do not obey it ourselves.
        self.api.WaitForSingleObject(self.quit, 0)
        return claimed

    def asked_to_quit(self):
        return self.api.WaitForSingleObject(self.quit, 0) == 0


def main():
    quiet = "--quiet" in sys.argv
    here, kept = Path(__file__).resolve(), HOME / "jarvis-clap.pyw"
    same = kept.exists() and kept.read_bytes() == here.read_bytes()
    only = OnlyCopy()
    if not only.claim():
        if same:
            if not quiet:
                only.ask_to_show()
            return
        if not only.replace():
            return
    HOME.mkdir(exist_ok=True)
    # Keep a copy: the downloaded file may be deleted.
    if not same:
        shutil.copyfile(here, kept)
    settings = Settings(HOME / "settings.json")
    set_autostart(settings.autostart)
    helper = Helper(settings, JarvisWindow(JARVIS_URL))
    helper.start()
    show_window(helper, quiet, only)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        # Without a console an error would go unseen.
        ctypes.WinDLL("user32").MessageBoxW(
            None,
            "Something went wrong. Send Claude a picture of this window.\n\n"
            + traceback.format_exc()[-1500:],
            TITLE,
            0x10,
        )
