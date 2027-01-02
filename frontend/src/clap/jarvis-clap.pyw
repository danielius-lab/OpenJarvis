"""Jarvis clap helper for Windows: clap twice and Jarvis opens.

It also does things on this computer when the Jarvis page asks for them.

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
        browser = jarvis_browser()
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


def jarvis_browser():
    """Path of the browser for the Jarvis window, or None to let Windows choose.

    Chrome, because the user may be signed in to other people's accounts in
    Edge. The default browser only on a computer without Chrome.
    """
    return path_of("chrome.exe") or default_browser()


def default_browser():
    """Path of the default browser if it can open a window of its own."""
    import winreg

    choice = registry_text(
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
        if choice.startswith(start):
            return path_of(program)
    return None


def registry_text(root, key, name):
    import winreg

    try:
        with winreg.OpenKey(root, key) as opened:
            return winreg.QueryValueEx(opened, name)[0]
    except OSError:
        return ""


def path_of(program):
    """Where a program such as chrome.exe is installed, or None."""
    import winreg

    key = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{program}"
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        path = registry_text(root, key, "").strip('"')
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
        self.control = True
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if saved.get("sensitivity") in (1, 2, 3):
            self.sensitivity = saved["sensitivity"]
        self.games = [str(game) for game in saved.get("games", self.games)]
        self.autostart = bool(saved.get("autostart", True))
        self.control = bool(saved.get("control", True))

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


class CannotDo(Exception):
    """Why something did not work, in words that Jarvis can say."""


class Stopped(CannotDo):
    """The user wants the mouse back: do nothing more."""


def words_of(text):
    """The words of a name in small letters, without the ones that say little."""
    words = "".join(c if c.isalnum() else " " for c in text.lower()).split()
    return [w for w in words if w not in ("the", "app", "program", "application")]


def best_match(wanted, names, guess=False):
    """The name that *wanted* means, or None; a *guess* may be spelled differently."""
    want = words_of(wanted)
    if not want:
        return None
    known = {name: words_of(name) for name in names}
    skip = {"uninstall", "remove", "readme", "manual", "help", "website"} - set(want)
    known = {name: words for name, words in known.items() if not skip & set(words)}
    joined = "".join(want)
    for fits in (
        lambda words: "".join(words) == joined,
        lambda words: set(want) <= set(words),
        lambda words: len(joined) > 3 and joined in "".join(words),
    ):
        found = [name for name, words in known.items() if fits(words)]
        if found:
            return min(found, key=len)
    if not guess:
        return None
    import difflib

    spelled = {"".join(words): name for name, words in known.items()}
    close = difflib.get_close_matches(joined, spelled, 1, 0.75)
    return spelled[close[0]] if close else None


class KeyInput(ctypes.Structure):
    _fields_ = [
        ("key", c_uint16),
        ("scan", c_uint16),
        ("flags", c_uint32),
        ("time", c_uint32),
        ("extra", ctypes.c_size_t),
    ]


class MouseInput(ctypes.Structure):
    _fields_ = [
        ("x", c_int),
        ("y", c_int),
        ("wheel", c_int),
        ("flags", c_uint32),
        ("time", c_uint32),
        ("extra", ctypes.c_size_t),
    ]


class AnyInput(ctypes.Union):
    _fields_ = [("key", KeyInput), ("mouse", MouseInput)]


class Input(ctypes.Structure):
    _fields_ = [("kind", c_uint32), ("of", AnyInput)]


KEYS = {
    **{"ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B},
    **{"windows": 0x5B, "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B},
    **{"tab": 0x09, "space": 0x20, "backspace": 0x08, "delete": 0x2E, "insert": 0x2D},
    **{
        "home": 0x24,
        "end": 0x23,
        "pageup": 0x21,
        "pagedown": 0x22,
        "printscreen": 0x2C,
    },
    **{"left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28},
    **{f"f{n}": 0x6F + n for n in range(1, 13)},
    **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
}
# Without this mark Windows takes them for the keys of the number pad.
EXTENDED_KEYS = {0x5B, 0x2E, 0x2D, 0x24, 0x23, 0x21, 0x22, 0x2C, 0x25, 0x26, 0x27, 0x28}


class Guid(ctypes.Structure):
    _fields_ = [
        ("a", c_uint32),
        ("b", c_uint16),
        ("c", c_uint16),
        ("d", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def of(cls, text):
        import uuid

        return cls.from_buffer_copy(uuid.UUID(text).bytes_le)


class Variant(ctypes.Structure):
    _fields_ = [
        ("kind", c_uint16),
        ("unused", c_uint16 * 3),
        ("value", c_void_p),
        ("more", c_void_p),
    ]


class Box(ctypes.Structure):
    _fields_ = [("left", c_int), ("top", c_int), ("right", c_int), ("bottom", c_int)]


class Point(ctypes.Structure):
    _fields_ = [("x", c_int), ("y", c_int)]


def com(thing, number, *arguments, types=None):
    """Call a Windows object's method by its *number* in the official headers."""
    methods = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(c_void_p)))[0]
    types = types or [c_void_p] * len(arguments)
    method = ctypes.WINFUNCTYPE(c_int, c_void_p, *types)(methods[number])
    result = method(thing, *arguments)
    if result < 0:
        raise OSError(f"Windows said {result & 0xFFFFFFFF:#x}")


def release(thing):
    if thing:
        methods = ctypes.cast(thing, ctypes.POINTER(ctypes.POINTER(c_void_p)))[0]
        ctypes.WINFUNCTYPE(c_uint32, c_void_p)(methods[2])(thing)


class Control:
    """A button, field or text in a window, as screen readers know it."""

    KINDS = {
        **{50000: "button", 50002: "checkbox", 50003: "dropdown", 50004: "field"},
        **{50005: "link", 50007: "item", 50011: "menu item", 50013: "option"},
        **{50015: "slider", 50019: "tab", 50020: "text", 50024: "item"},
        **{50029: "item", 50030: "document", 50031: "button"},
    }

    WRITABLE = ("field", "document", "dropdown")

    def __init__(self, kind, name, value, box, password=False, focused=False):
        self.kind, self.name, self.value, self.box = kind, name, value, box
        self.password, self.focused = password, focused

    @property
    def middle(self):
        left, top, right, bottom = self.box
        return (left + right) // 2, (top + bottom) // 2

    def shown(self, number):
        """What Jarvis gets to know about it."""
        value = "" if self.password else self.value[:100]
        told = {"n": number, "kind": self.kind, "name": self.name[:100]}
        if value and value != self.name:
            told["value"] = value
        if self.focused:
            told["focused"] = True
        return told


class ScreenReader:
    """Reads the controls of windows with UI Automation, which Windows has."""

    TYPE, NAME, BOX, ENABLED = 30003, 30005, 30001, 30010
    PASSWORD, OFF_SCREEN, VALUE, FOCUSED = 30019, 30022, 30045, 30008
    WITH_ALL_INSIDE = 7
    MOST = 3000  # A page can have endless rows.

    def __enter__(self):
        self.ole = ctypes.WinDLL("ole32")
        self.text = ctypes.WinDLL("oleaut32")
        self.text.SysFreeString.argtypes = [c_void_p]
        self.text.VariantClear.argtypes = [c_void_p]
        self.ole.CoCreateInstance.argtypes = [c_void_p, c_void_p, c_uint32] + [
            c_void_p
        ] * 2
        self.kept = []
        self.started = self.ole.CoInitializeEx(None, 0) >= 0
        try:
            self.root = c_void_p()
            result = self.ole.CoCreateInstance(
                byref(Guid.of("ff48dba4-60ef-4201-aa87-54103eef594e")),
                None,
                1,
                byref(Guid.of("30cbe57d-d9d0-452a-ab13-7ac5ac4825ee")),
                byref(self.root),
            )
            if result < 0:
                raise OSError("Windows has no UI Automation")
            self.kept.append(self.root)
            self.every = self._get(self.root, 18)
            self.wanted = self._get(self.root, 20)
            for number in (self.TYPE, self.NAME, self.BOX, self.ENABLED):
                com(self.wanted, 3, number, types=[c_int])
            for number in (self.PASSWORD, self.OFF_SCREEN, self.VALUE, self.FOCUSED):
                com(self.wanted, 3, number, types=[c_int])
        except Exception:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        for thing in reversed(self.kept):
            release(thing)
        if self.started:
            self.ole.CoUninitialize()

    def _get(self, thing, number):
        found = c_void_p()
        com(thing, number, byref(found))
        self.kept.append(found)
        return found

    @staticmethod
    def _number(thing, number):
        value = c_int()
        com(thing, number, byref(value))
        return value.value

    def _flag(self, thing, number, unknown=False):
        """A yes or no; *unknown* when the program cannot tell."""
        try:
            return bool(self._number(thing, number))
        except OSError:
            return unknown

    def _name(self, thing):
        text = c_void_p()
        com(thing, 55, byref(text))
        name = ctypes.wstring_at(text) if text else ""
        self.text.SysFreeString(text)
        return " ".join(name.split())

    def _value(self, thing):
        held = Variant()
        com(thing, 12, self.VALUE, byref(held), types=[c_int, c_void_p])
        text = ctypes.wstring_at(held.value) if held.kind == 8 and held.value else ""
        self.text.VariantClear(byref(held))
        return text

    def controls(self, window, room):
        """What a person can see and use in *window*, within *room*."""
        element, found = c_void_p(), c_void_p()
        com(self.root, 6, window, byref(element))
        try:
            com(
                element,
                8,
                self.WITH_ALL_INSIDE,
                self.every,
                self.wanted,
                byref(found),
                types=[c_int, c_void_p, c_void_p, c_void_p],
            )
        finally:
            release(element)
        if not found:
            return []
        controls = []
        try:
            for i in range(min(self._number(found, 3), self.MOST)):
                part = c_void_p()
                com(found, 4, i, byref(part), types=[c_int, c_void_p])
                try:
                    control = self._control(part, room)
                except OSError:
                    control = None  # One that is gone must not hide the others.
                finally:
                    release(part)
                if control:
                    controls.append(control)
        finally:
            release(found)
        return controls

    def _control(self, part, room):
        kind = Control.KINDS.get(self._number(part, 53))
        if not kind or self._flag(part, 70):
            return None
        if kind != "text" and not self._flag(part, 60):
            return None
        box = Box()
        com(part, 75, byref(box))
        seen = (
            max(box.left, room.left),
            max(box.top, room.top),
            min(box.right, room.right),
            min(box.bottom, room.bottom),
        )
        if seen[2] - seen[0] < 3 or seen[3] - seen[1] < 3:
            return None
        name = self._name(part)
        writable = kind in ("field", "document")
        if not name and not writable:
            return None  # Nobody could tell what it does.
        password = self._flag(part, 67, unknown=True)
        value = ""
        if not password and (writable or kind in ("dropdown", "slider")):
            value = self._value(part)
        return Control(kind, name, value, seen, password, self._flag(part, 58))


def jpeg(bitmap):
    """The bytes of a picture that Windows holds."""
    plus, ole = ctypes.WinDLL("gdiplus"), ctypes.WinDLL("ole32")
    kernel = ctypes.WinDLL("kernel32")
    plus.GdipCreateBitmapFromHBITMAP.argtypes = [c_void_p] * 3
    plus.GdipSaveImageToStream.argtypes = [c_void_p] * 4
    plus.GdipDisposeImage.argtypes = [c_void_p]
    plus.GdiplusShutdown.argtypes = [c_void_p]
    ole.GetHGlobalFromStream.argtypes = [c_void_p] * 2
    for name in ("GlobalLock", "GlobalUnlock", "GlobalSize"):
        getattr(kernel, name).argtypes = [c_void_p]
    kernel.GlobalLock.restype = c_void_p
    kernel.GlobalSize.restype = ctypes.c_size_t
    token, image, stream, memory = c_void_p(), c_void_p(), c_void_p(), c_void_p()
    plus.GdiplusStartup(byref(token), byref((c_uint32 * 6)(1)), None)
    try:
        kind = Guid.of("557cf401-1a04-11d3-9a73-0000f81ef32e")
        if plus.GdipCreateBitmapFromHBITMAP(bitmap, None, byref(image)):
            raise OSError("no picture")
        ole.CreateStreamOnHGlobal(None, 1, byref(stream))
        if plus.GdipSaveImageToStream(image, stream, byref(kind), None):
            raise OSError("no picture file")
        ole.GetHGlobalFromStream(stream, byref(memory))
        start = kernel.GlobalLock(memory)
        try:
            return ctypes.string_at(start, kernel.GlobalSize(memory))
        finally:
            kernel.GlobalUnlock(memory)
    finally:
        release(stream)
        if image:
            plus.GdipDisposeImage(image)
        plus.GdiplusShutdown(token)


def picture_of(window, box, in_front, widest=1600):
    """A JPEG of one window, or None when it stayed black."""
    user, gdi = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    user.GetDC.argtypes, user.GetDC.restype = [c_void_p], c_void_p
    user.ReleaseDC.argtypes = [c_void_p, c_void_p]
    user.PrintWindow.argtypes = [c_void_p, c_void_p, c_uint32]
    gdi.CreateCompatibleDC.argtypes = [c_void_p]
    gdi.CreateCompatibleBitmap.argtypes = [c_void_p, c_int, c_int]
    gdi.SelectObject.argtypes = [c_void_p, c_void_p]
    for name in ("CreateCompatibleDC", "CreateCompatibleBitmap", "SelectObject"):
        getattr(gdi, name).restype = c_void_p
    gdi.DeleteDC.argtypes = gdi.DeleteObject.argtypes = [c_void_p]
    gdi.SetStretchBltMode.argtypes = [c_void_p, c_int]
    gdi.GetPixel.argtypes, gdi.GetPixel.restype = [c_void_p, c_int, c_int], c_uint32
    place = [c_void_p, c_int, c_int, c_int, c_int]
    gdi.BitBlt.argtypes = [*place, c_void_p, c_int, c_int, c_uint32]
    gdi.StretchBlt.argtypes = [*place, *place, c_uint32]
    width, height = box.right - box.left, box.bottom - box.top
    small = min(1, widest / max(width, height))
    size = max(1, round(width * small)), max(1, round(height * small))
    copy = 0x00CC0020
    made = []

    def canvas(wide, high):
        paper = gdi.CreateCompatibleDC(screen)
        picture = gdi.CreateCompatibleBitmap(screen, wide, high)
        before = gdi.SelectObject(paper, picture)
        made.append((paper, picture, before))
        return paper

    screen = user.GetDC(None)
    try:
        full = canvas(width, height)
        if in_front:
            gdi.BitBlt(
                full, 0, 0, width, height, screen, box.left, box.top, copy | 0x40000000
            )
        else:
            user.PrintWindow(window, full, 2)
        spots = [(x * width // 9, y * height // 9) for x in range(9) for y in range(9)]
        if not any(gdi.GetPixel(full, *spot) for spot in spots):
            return None
        little = canvas(*size)
        gdi.SetStretchBltMode(little, 4)
        gdi.StretchBlt(little, 0, 0, *size, full, 0, 0, width, height, copy)
        # A picture can only be saved when nobody draws on it.
        gdi.SelectObject(little, made[1][2])
        return jpeg(made[1][1])
    finally:
        for paper, picture, before in made:
            gdi.SelectObject(paper, before)
            gdi.DeleteDC(paper)
            gdi.DeleteObject(picture)
        user.ReleaseDC(None, screen)


# Parts of Windows, whose names in the Start menu depend on its language.
WINDOWS_PLACES = {
    "settings": "ms-settings:",
    "windows settings": "ms-settings:",
    "bluetooth settings": "ms-settings:bluetooth",
    "sound settings": "ms-settings:sound",
    "display settings": "ms-settings:display",
    "calculator": "calc.exe",
    "notepad": "notepad.exe",
    "paint": "mspaint.exe",
    "task manager": "taskmgr.exe",
    "control panel": "control.exe",
    "file explorer": "explorer.exe",
    "files": "explorer.exe",
    "camera": "microsoft.windows.camera:",
    "microsoft store": "ms-windows-store:",
    "downloads": "shell:Downloads",
    "documents": "shell:Personal",
    "desktop": "shell:Desktop",
    "pictures": "shell:My Pictures",
    "music folder": "shell:My Music",
    "videos": "shell:My Video",
    "recycle bin": "shell:RecycleBinFolder",
}


class Computer:
    """Does on this computer what Jarvis asks for, one named thing at a time."""

    WAIT_KEY = 0x86  # F23: on no keyboard, and it does not call Jarvis like F24.
    MEDIA = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2}
    MUTE, VOLUME_DOWN, VOLUME_UP = 0xAD, 0xAE, 0xAF
    MINIMIZE, MAXIMIZE = 6, 3
    POWER_WAIT = 20
    NO_CONSOLE = 0x08000000
    # What is typed there runs as a command, and hearing is never certain.
    CONSOLES = ("cmd", "powershell", "pwsh", "windowsterminal", "conhost", "wt")
    BROWSERS = ("chrome", "msedge", "firefox", "brave", "opera", "vivaldi")
    NOT_WINDOWS = ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd")

    def __init__(self, helper):
        self.helper = helper
        self.busy = threading.Lock()
        self.store_apps = {}
        self.power_timer = None
        self.opening = None  # When something was opened, and the windows then.
        self.edge_until = 0.0  # Websites go there right after the user opened it.
        self.looks = 0
        self.seen = None  # The window last read, and its controls by number.
        self.mouse = None  # Where he left the mouse.
        self.api = api = ctypes.WinDLL("user32")
        self.kernel = ctypes.WinDLL("kernel32")
        self.visitor = ctypes.WINFUNCTYPE(c_int, c_void_p, c_ssize_t)
        api.EnumWindows.argtypes = [self.visitor, c_ssize_t]
        api.GetForegroundWindow.restype = c_void_p
        api.SendInput.argtypes = [c_uint32, c_void_p, c_int]
        api.PostMessageW.argtypes = [c_void_p, c_uint32, c_void_p, c_void_p]
        api.ShowWindowAsync.argtypes = [c_void_p, c_int]
        api.GetWindowLongW.argtypes = [c_void_p, c_int]
        api.GetWindowThreadProcessId.argtypes = [c_void_p, c_void_p]
        for name in ("GetClassNameW", "GetWindowTextW"):
            getattr(api, name).argtypes = [c_void_p, ctypes.c_wchar_p, c_int]
        for name in ("IsWindow", "IsWindowVisible", "IsIconic", "SetForegroundWindow"):
            getattr(api, name).argtypes = [c_void_p]
        api.BringWindowToTop.argtypes = [c_void_p]
        api.AttachThreadInput.argtypes = [c_uint32, c_uint32, c_int]
        api.GetWindowRect.argtypes = [c_void_p, c_void_p]
        api.GetCursorPos.argtypes = [c_void_p]
        api.WindowFromPoint.argtypes, api.WindowFromPoint.restype = [Point], c_void_p
        api.GetAncestor.argtypes = [c_void_p, c_uint32]
        api.GetAncestor.restype = c_void_p
        self.kernel.OpenProcess.argtypes = [c_uint32, c_int, c_uint32]
        self.kernel.OpenProcess.restype = c_void_p
        self.kernel.CloseHandle.argtypes = [c_void_p]
        self.kernel.QueryFullProcessImageNameW.argtypes = [
            c_void_p,
            c_uint32,
            ctypes.c_wchar_p,
            c_void_p,
        ]
        self.actions = {
            "open_app": self.open_app,
            "close_app": self.close_app,
            "open_website": self.open_website,
            "type_text": self.type_text,
            "press_keys": self.press_keys,
            "volume": self.volume,
            "media": self.media,
            "window": self.window,
            "power": self.power,
            "look": self.look,
            "read_controls": self.read_controls,
            "click": self.click,
            "type_in": self.type_in,
            "scroll": self.scroll,
        }

    def do(self, action, value):
        """Do it; gives whether it worked and what to tell Jarvis."""

        def no(text, **more):
            return {"ok": False, "text": text, **more}

        if not self.helper.settings.control:
            return no("The user turned computer control off in the clap helper.")
        if self.helper.playing:
            # Keys pressed by a program can look like cheating to a game.
            return no("Not while a game is running.", stop=True)
        work = self.actions.get(action)
        if not work:
            return no("The clap helper on this computer is too old for that.")
        with self.busy:
            try:
                self._use_real_pixels()
                result = work(value.strip())
                return {
                    "ok": True,
                    **(result if isinstance(result, dict) else {"text": result}),
                }
            except Stopped as reason:
                return no(str(reason), stop=True)
            except CannotDo as reason:
                return no(str(reason))
            except Exception as error:
                self.helper.say(f"Could not do {action}: {error!r}", important=True)
                where = traceback.extract_tb(error.__traceback__)[-1]
                reason = f"{action}, line {where.lineno}, {error!r}"
                return no(f"Windows did not allow it. Tell Claude: {reason[:200]}")

    def _use_real_pixels(self):
        """Without this, places are wrong on a screen that makes things bigger."""
        try:
            change = self.api.SetThreadDpiAwarenessContext
        except AttributeError:
            return  # An old Windows.
        change.argtypes, change.restype = [c_void_p], c_void_p
        change(c_void_p(-4))

    # Windows and keys

    def _windows(self):
        """The windows a person sees, the front one first, without Jarvis."""
        found = []
        text = ctypes.create_unicode_buffer(512)

        def visit(window, _):
            tool = self.api.GetWindowLongW(window, -20) & 0x80
            if tool or not self.api.IsWindowVisible(window) or self._cloaked(window):
                return 1
            self.api.GetClassNameW(window, text, 512)
            if text.value in self.NOT_WINDOWS:
                return 1
            self.api.GetWindowTextW(window, text, 512)
            title = text.value
            if title and title != TITLE and not title.startswith("OpenJarvis"):
                found.append((window, title))
            return 1

        self.api.EnumWindows(self.visitor(visit), 0)
        return found

    @staticmethod
    def _cloaked(window):
        """Store apps that sleep count as visible, but are not on the screen."""
        hidden = c_int()
        try:
            ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(
                c_void_p(window), 14, byref(hidden), sizeof(hidden)
            )
        except (OSError, AttributeError):
            return False
        return bool(hidden.value)

    def _program(self, window):
        """Name of the program a window belongs to."""
        number = c_uint32()
        self.api.GetWindowThreadProcessId(window, byref(number))
        process = self.kernel.OpenProcess(0x1000, 0, number)
        if not process:
            return ""
        path = ctypes.create_unicode_buffer(1024)
        self.kernel.QueryFullProcessImageNameW(
            process, 0, path, byref(c_uint32(len(path)))
        )
        self.kernel.CloseHandle(process)
        return program_name(path.value.rpartition("\\")[2])

    def _windows_of(self, name):
        """The windows of one program, by its file or the end of the title.

        Only the end: a web page about Discord is not Discord.
        """
        want = words_of(name)
        found = []
        for window, title in self._windows() if want else []:
            end = title.replace("\u2014", " - ").replace("|", " - ").split(" - ")[-1]
            program = "".join(words_of(self._program(window)))
            if program == "".join(want) or set(want) <= set(words_of(end)):
                found.append(window)
        return found

    def _bring_forward(self, window):
        if self.api.IsIconic(window):
            self.api.ShowWindowAsync(window, JarvisWindow.RESTORE)
        for attempt in range(4):
            if self.api.GetForegroundWindow() == window:
                return
            # Windows only lets the program with the latest key press do this.
            self._send([(self.WAIT_KEY, 0, 0), (self.WAIT_KEY, 0, 2)])
            if attempt < 2:
                self.api.SetForegroundWindow(window)
            else:
                self._borrow_front(window)
            time.sleep(0.2 + 0.2 * attempt)
        if self.api.GetForegroundWindow() != window:
            raise CannotDo("Windows did not let me bring that window to the front.")

    def _borrow_front(self, window):
        """Ask as if this were the program in front, which Windows listens to."""
        front = self.api.GetForegroundWindow()
        theirs = self.api.GetWindowThreadProcessId(front, None) if front else 0
        mine = self.kernel.GetCurrentThreadId()
        joined = theirs and self.api.AttachThreadInput(mine, theirs, 1)
        try:
            self.api.BringWindowToTop(window)
            self.api.SetForegroundWindow(window)
        finally:
            if joined:
                self.api.AttachThreadInput(mine, theirs, 0)

    def _target(self):
        """The window the user means: the front one, or the one behind Jarvis."""
        windows = [w for w, _ in self._windows() if not self.api.IsIconic(w)]
        if not windows:
            raise CannotDo("No other window is open.")
        return windows[0]

    def _send(self, keys):
        """Press and release keys, given as (key, character, flags)."""
        inputs = (Input * len(keys))()
        for item, (key, scan, flags) in zip(inputs, keys):
            item.kind = 1
            item.of.key = KeyInput(key=key, scan=scan, flags=flags)
        if self.api.SendInput(len(keys), inputs, sizeof(Input)) != len(keys):
            raise CannotDo("Windows did not let me press keys.")

    def _tap(self, key, times=1):
        self._send([(key, 0, 0), (key, 0, 2)] * times)

    def _wait_for_opened(self):
        """After "open Notepad and type hello" its window needs a moment."""
        if not self.opening:
            return
        since, before, is_page = self.opening
        known = {window for window, _ in before}
        self.opening = None
        while time.monotonic() - since < 8:
            # A new window, or a new page in an old one.
            opened = [
                window
                for window, _ in set(self._windows()) - before
                if window not in known
                or (is_page and self._program(window) in self.BROWSERS)
            ]
            if opened:
                time.sleep(0.7)  # Until it takes keys.
                order = [window for window, _ in self._windows() if window in opened]
                if order:
                    self._bring_forward(order[0])
                return
            time.sleep(0.2)

    def _start(self, target, program=None, is_page=False):
        self.opening = time.monotonic(), set(self._windows()), is_page
        self._tap(self.WAIT_KEY)  # So that the new window may come to the front.
        self.api.AllowSetForegroundWindow(-1)
        if program:
            subprocess.Popen([program, target])
        else:
            os.startfile(target)

    def _ready_for_keys(self):
        self._wait_for_opened()
        window = self._target()
        if self._program(window) in self.CONSOLES:
            raise CannotDo("I do not type into command windows, to be safe.")
        self._bring_forward(window)

    # Seeing and clicking

    UNSAFE = (*CONSOLES, "regedit")
    MOVED = 40  # Pixels; a touch of the table is not the user taking over.
    MOST_CONTROLS, MOST_TEXTS = 90, 40
    LEFT_DOWN, LEFT_UP, WHEEL = 2, 4, 0x0800

    def _box(self, window):
        box = Box()
        self.api.GetWindowRect(window, byref(box))
        return box

    def _title(self, window):
        return next((title for w, title in self._windows() if w == window), "")

    def _mouse_now(self):
        point = Point()
        self.api.GetCursorPos(byref(point))
        return point.x, point.y

    def _check_mouse(self, start=False):
        now = self._mouse_now()
        if start or self.mouse is None:
            self.mouse = now
        elif math.dist(now, self.mouse) > self.MOVED:
            raise Stopped("The user moved the mouse, so I stopped.")

    def _mouse_to(self, place):
        self.api.SetCursorPos(*map(int, place))
        time.sleep(0.05)
        self.mouse = self._mouse_now()

    def _mouse_does(self, *steps):
        inputs = (Input * len(steps))()
        for item, (flags, wheel) in zip(inputs, steps):
            item.kind = 0
            item.of.mouse = MouseInput(flags=flags, wheel=wheel)
        if self.api.SendInput(len(steps), inputs, sizeof(Input)) != len(steps):
            raise CannotDo("Windows did not let me use the mouse.")

    def _menus_of(self, window):
        """Open menus and lists are windows of their own, above their program."""
        found = []
        program, other = c_uint32(), c_uint32()
        self.api.GetWindowThreadProcessId(window, byref(program))

        def visit(candidate, _):
            if candidate == window:
                return 0  # What follows is behind it.
            self.api.GetWindowThreadProcessId(candidate, byref(other))
            if (
                other.value == program.value
                and self.api.IsWindowVisible(candidate)
                and not self._cloaked(candidate)
            ):
                found.append(candidate)
            return 1

        self.api.EnumWindows(self.visitor(visit), 0)
        # A second window of the same program has a title; menus do not.
        titled = {w for w, _ in self._windows()}
        jarvis = self._jarvis_windows()
        return [w for w in found if w not in titled and w not in jarvis]

    def _jarvis_windows(self):
        """His own window, and the one of this helper, are never clicked."""
        text, found = ctypes.create_unicode_buffer(512), set()

        def visit(window, _):
            self.api.GetWindowTextW(window, text, 512)
            if text.value == TITLE or text.value.startswith("OpenJarvis"):
                found.add(window)
            return 1

        self.api.EnumWindows(self.visitor(visit), 0)
        return found

    def _controls(self, window):
        """All controls, with the window each is in."""
        for wait in (1, 2, 0):
            found = []
            try:
                with ScreenReader() as reader:
                    for place in [*self._menus_of(window), window]:
                        try:
                            inside = reader.controls(place, self._box(place))
                        except OSError:
                            if place == window:
                                raise
                            continue  # A menu or hint that closed just now.
                        found += [(place, control) for control in inside]
                return found
            except OSError as error:
                # A browser that is busy with a page often does not answer.
                if not wait:
                    raise CannotDo(
                        f"The window did not tell me what is in it. {error}"
                    ) from error
                time.sleep(wait)

    def look(self, _):
        """A picture of the window the user means, without what is around it."""
        import base64

        self._wait_for_opened()
        window = self._target()
        title, box = self._title(window), self._box(window)
        picture = None
        if self.api.GetForegroundWindow() != window:
            # Often Jarvis lies over it; some programs can still be drawn.
            picture = picture_of(window, box, in_front=False)
        if not picture:
            self._bring_forward(window)
            picture = picture_of(window, self._box(window), in_front=True)
        if not picture:
            raise CannotDo("That window does not let me see it.")
        self.helper.say(f"Jarvis looked at this window: {title[:60]}")
        return {"text": title[:200], "picture": base64.b64encode(picture).decode()}

    def read_controls(self, value):
        """The buttons, fields and texts of the window the user means, by number."""
        start = value == "start"
        self._check_mouse(start)
        if start:
            self._wait_for_opened()
        else:
            time.sleep(0.7)  # What was clicked needs a moment.
        window = self._target()
        program = self._program(window)
        if program in self.UNSAFE:
            raise CannotDo("I do not use command windows, to be safe.")
        self._bring_forward(window)
        # A browser has a dozen buttons of its own before the page is there.
        enough, before = 45 if program in self.BROWSERS else 12, 0
        for wait in (0.8, 1.2, 1.5, 0):
            found = self._controls(window)
            # Browsers only start to tell when somebody asks.
            settled = 12 < len(found) == before
            if len(found) > enough or settled or not wait:
                break
            before = len(found)
            time.sleep(wait)
        self.looks += 1
        numbered, shown = {}, []
        room = {True: self.MOST_TEXTS, False: self.MOST_CONTROLS}
        last = ""
        for place, control in found:
            is_text = control.kind == "text"
            # The box to write in often comes after a hundred links.
            full = not room[is_text] and control.kind not in Control.WRITABLE
            if full or (is_text and control.name == last):
                continue
            room[is_text] = max(0, room[is_text] - 1)
            last = control.name
            numbered[len(numbered) + 1] = place, control
            shown.append(control.shown(len(numbered)))
        self.seen = self.looks, window, numbered
        screen = {"look": self.looks, "program": program, "controls": shown}
        return {"text": self._title(window)[:200], "screen": screen}

    def _find_again(self, asked):
        """The control that was shown, if it is still there and the same."""
        changed = CannotDo("The window changed, so I did not click.")
        look, window, numbered = self.seen or (0, None, {})
        place, old = numbered.get(asked["n"], (None, None))
        if asked["look"] != look or not old or asked["name"] != old.name[:100]:
            raise changed
        if not self.api.IsWindow(window) or not self.api.IsWindowVisible(window):
            raise changed
        if self._program(window) in self.UNSAFE or window in self._jarvis_windows():
            raise changed
        self._check_mouse(asked.get("start") is True)
        self._bring_forward(window)
        same = [
            control
            for now, control in self._controls(window)
            if (now, control.kind, control.name) == (place, old.kind, old.name)
        ]
        if not same:
            raise changed
        control = min(same, key=lambda c: math.dist(c.middle, old.middle))
        under = self.api.WindowFromPoint(Point(*control.middle))
        if self.api.GetAncestor(under, 2) != place:
            raise CannotDo("Another window lies over it.")
        return window, control

    def _click_on(self, control):
        self._mouse_to(control.middle)
        self._mouse_does((self.LEFT_DOWN, 0), (self.LEFT_UP, 0))

    def click(self, value):
        _, control = self._find_again(json.loads(value))
        self._click_on(control)
        return f"Clicked {control.name[:100]}."

    def type_in(self, value):
        """Write in one field, and press enter there when asked to."""
        asked = json.loads(value)
        window, field = self._find_again(asked)
        text = str(asked.get("text") or "")
        if field.password:
            raise CannotDo("I never type passwords.")
        if field.kind not in Control.WRITABLE:
            raise CannotDo("That is not a place to type in.")
        self._click_on(field)
        time.sleep(0.2)
        if self.api.GetForegroundWindow() != window:
            raise CannotDo("The window changed, so I did not type.")
        if text:
            ctrl = KEYS["ctrl"]
            short = len(field.value) <= 100 and "\n" not in field.value
            if field.kind != "document" and short:
                key, mark = KEYS["a"], 0  # Write over what is there.
            else:
                key, mark = KEYS["end"], 1  # Never lose a longer text.
            self._send([(ctrl, 0, 0), (key, 0, mark), (key, 0, mark | 2), (ctrl, 0, 2)])
            self._write(text)
        if asked.get("enter") is True:
            self._tap(KEYS["enter"])
            return "Typed it and pressed enter." if text else "Pressed enter."
        return "Typed it. It is not sent."

    def scroll(self, value):
        self._check_mouse()
        window = (self.seen or (0, None))[1]
        if not window or self._target() != window:
            raise CannotDo("The window changed, so I did not scroll.")
        self._bring_forward(window)
        box = self._box(window)
        self._mouse_to(((box.left + box.right) / 2, (box.top + box.bottom) / 2))
        self._mouse_does(*[(self.WHEEL, 120 if value == "up" else -120)] * 5)
        return f"Scrolled {value}."

    # What he can do

    def open_app(self, name):
        edge = "edge" in words_of(name)
        self.edge_until = time.monotonic() + 30 if edge else 0.0
        place = WINDOWS_PLACES.get(" ".join(words_of(name)))
        # A folder may share its name with a window: always open that.
        windows = [] if place and place.startswith("shell:") else self._windows_of(name)
        if windows:
            self._bring_forward(windows[0])
            return f"{name} was already open and is in front now."
        target, known = place, name
        if not target:
            apps = shortcuts()
            known = best_match(name, apps)
            if not known:
                if not best_match(name, self.store_apps):
                    self.store_apps = store_apps() or self.store_apps
                apps = {**apps, **self.store_apps}
                # Names are often misheard.
                known = best_match(name, apps) or best_match(name, apps, guess=True)
            if not known:
                raise CannotDo(f"No app called {name} was found on this computer.")
            target = apps[known]
        self._start(target)
        return f"{known} is opening."

    def close_app(self, name):
        windows = self._windows_of(name)
        if not windows:
            raise CannotDo(f"No open window of {name} was found.")
        for window in windows:
            self.api.PostMessageW(window, JarvisWindow.CLOSE, None, None)
        for _ in range(20):
            time.sleep(0.1)
            if not any(self.api.IsWindowVisible(window) for window in windows):
                return f"{name} is closed."
        raise CannotDo(f"{name} is still open. It may be asking whether to save.")

    def open_website(self, address):
        if "://" not in address:
            address = "https://" + address
        parts = urlsplit(address)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise CannotDo("That is not the address of a website.")
        # Chrome, whatever Windows would choose, unless the user wants Edge.
        edge = time.monotonic() < self.edge_until
        program = path_of("msedge.exe" if edge else "chrome.exe")
        self._start(address, program, is_page=True)
        return f"{parts.hostname} is opening."

    def type_text(self, text):
        if not text:
            raise CannotDo("There was nothing to type.")
        self._ready_for_keys()
        self._write(text)
        return "Typed. It is not sent: that needs the enter key."

    def _write(self, text):
        units = text.replace("\r", "").encode("utf-16-le")
        for i in range(0, len(units), 2):
            unit = int.from_bytes(units[i : i + 2], "little")
            if unit == 10:
                # In a chat a plain Enter would send half of the message.
                shift, enter = KEYS["shift"], KEYS["enter"]
                self._send([(shift, 0, 0), (enter, 0, 0), (enter, 0, 2), (shift, 0, 2)])
            else:
                self._send([(0, unit, 4), (0, unit, 4 | 2)])

    def press_keys(self, names):
        parts = names.lower().replace(" ", "").split("+")
        keys = [KEYS.get(part) for part in parts]
        if None in keys or len(keys) > 4:
            raise CannotDo(f"I do not know the keys {names}.")
        if KEYS["win"] not in keys:  # Those are for Windows, not for a window.
            self._ready_for_keys()
        mark = [(key, 0, int(key in EXTENDED_KEYS)) for key in keys]
        self._send(mark + [(key, 0, flags | 2) for key, _, flags in reversed(mark)])
        return f"Pressed {names}."

    def volume(self, value):
        if value == "mute":
            self._tap(self.MUTE)
            return "The sound was switched off, or on again if it was off."
        if value in ("up", "down"):
            self._tap(self.VOLUME_UP if value == "up" else self.VOLUME_DOWN, 5)
            return f"The volume went {value} by ten percent."
        digits = value.rstrip(" %")
        if not digits.isdecimal() or int(digits) > 100:
            raise CannotDo("The volume goes from 0 to 100.")
        # One press is two percent: go to the bottom, then up.
        self._tap(self.VOLUME_DOWN, 50)
        if int(digits) > 1:
            self._tap(self.VOLUME_UP, round(int(digits) / 2))
        return f"The volume is about {digits} percent."

    def media(self, value):
        key = self.MEDIA.get(value)
        if not key:
            raise CannotDo("I can play, pause, stop, or go to the next or last song.")
        self._tap(key)
        return f"Pressed the {value.replace('_', ' ')} key."

    def window(self, value):
        if value == "show_desktop":
            return self.press_keys("win+d")
        if value == "screenshot":
            self.press_keys("win+printscreen")
            return "The screenshot is in the Screenshots folder, inside Pictures."
        if value == "close":
            self.api.PostMessageW(self._target(), JarvisWindow.CLOSE, None, None)
            return "The window was asked to close."
        modes = {"minimize": self.MINIMIZE, "maximize": self.MAXIMIZE}
        if value not in modes:
            raise CannotDo("I can minimize, maximize or close a window.")
        self.api.ShowWindowAsync(self._target(), modes[value])
        return "Done."

    def power(self, value):
        if value == "lock":
            self.api.LockWorkStation()
            return "The computer is locked."
        if value == "cancel":
            if not self.power_timer or not self.power_timer.is_alive():
                raise CannotDo("The computer was not about to turn off.")
            self.power_timer.cancel()
            return "The computer stays on."
        ways = {
            "sleep": lambda: ctypes.WinDLL("powrprof").SetSuspendState(0, 0, 0),
            # At once, because Windows closes unsaved work after a longer wait.
            "shut_down": lambda: self._shutdown("/s"),
            "restart": lambda: self._shutdown("/r"),
        }
        if value not in ways:
            raise CannotDo("I can lock, sleep, restart or shut down.")
        if self.power_timer:
            self.power_timer.cancel()
        self.power_timer = threading.Timer(self.POWER_WAIT, ways[value])
        self.power_timer.daemon = True
        self.power_timer.start()
        name = value.replace("_", " ")
        self.helper.say(f"This computer will {name} in a moment.", important=True)
        return (
            f"The computer will {name} in {self.POWER_WAIT} seconds. The user can "
            "still say cancel."
        )

    def _shutdown(self, how):
        subprocess.Popen(["shutdown", how, "/t", "0"], creationflags=self.NO_CONSOLE)


def shortcuts():
    """The programs in the Start menu and on the desktop, by name."""
    menu = r"Microsoft\Windows\Start Menu\Programs"
    places = [
        Path(os.environ.get("PUBLIC", "")) / "Desktop",
        Path.home() / "Desktop",
        Path.home() / "OneDrive" / "Desktop",
        Path(os.environ.get("PROGRAMDATA", "")) / menu,
        Path(os.environ.get("APPDATA", "")) / menu,
    ]
    found = {}
    for place in places:
        if not place.is_absolute():
            continue
        # On the desktop there may be folders full of the user's own files.
        for path in place.glob("*" if place.name == "Desktop" else "**/*"):
            # Games of Steam are .url files.
            if path.suffix.lower() in (".lnk", ".url", ".appref-ms"):
                found[path.stem] = str(path)
    return found


def store_apps():
    """Every app Windows knows, also those from the Microsoft Store. Slow."""
    command = (
        "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
        "Get-StartApps | ForEach-Object { $_.Name + [char]9 + $_.AppID }"
    )
    try:
        answer = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            timeout=8,
            creationflags=Computer.NO_CONSOLE,
        ).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        return {}
    pairs = [line.split("\t") for line in answer.splitlines() if "\t" in line]
    return {pair[0]: r"shell:AppsFolder" + "\\" + pair[1].strip() for pair in pairs}


VERSION = 5  # The Settings page knows the newest one.
CONTROL_PORT = 47615  # The Jarvis page asks here; it knows the same number.


def version_of(source):
    """Which version a helper's text says it is; 0 for the first ones."""
    lines = source.splitlines()
    found = [line.split()[2] for line in lines if line.startswith("VERSION = ")]
    return int(found[0]) if found and found[0].isdigit() else 0


def take_update(source, url):
    """Change to the newer helper that the Jarvis page sent, if the user agrees.

    The page may only ever do the named things above. New code could do
    anything, so that always needs a yes on this computer.
    """
    if version_of(source) <= VERSION or f'\nJARVIS_URL = "{url}"' not in source:
        return {"ok": False, "text": "That is not a newer clap helper."}
    try:
        compile(source, "jarvis-clap.pyw", "exec")
    except (SyntaxError, ValueError):
        return {"ok": False, "text": "The new clap helper came broken."}
    question = (
        f"Jarvis has a new clap helper (version {version_of(source)}).\n\n"
        "Did you press Update in his Settings, and should I install it?"
    )
    if tell_user(question, 0x24 | 0x100) != 6:  # Yes or no, and no is the default.
        return {"ok": False, "text": "You said no."}
    HOME.mkdir(exist_ok=True)
    new = HOME / "jarvis-clap-new.pyw"
    new.write_text(source, encoding="utf-8", newline="\n")
    subprocess.Popen([sys.executable, str(new)])  # It ends this one.
    return {"ok": True, "text": "Updating."}


def serve_computer(computer, url, port=CONTROL_PORT):
    """Let the Jarvis page, and no other page, ask for things on this computer."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    updating = threading.Lock()

    class Door(BaseHTTPRequestHandler):
        timeout = 10

        def _allowed(self):
            # Browsers always tell the truth here, so another website cannot
            # pretend. The host stops one that points its own name at us.
            return (
                self.headers.get("Origin") == url
                and self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"
            )

        def _answer(self, status, values=None):
            body = json.dumps(values or {}).encode()
            self.send_response(status)
            if status != 403:
                self.send_header("Access-Control-Allow-Origin", url)
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):
            self._answer(200 if self._allowed() else 403)

        def do_GET(self):
            if not self._allowed():
                return self._answer(403)
            control = computer.helper.settings.control
            self._answer(200, {"ready": control, "sees": True, "version": VERSION})

        def do_POST(self):
            if not self._allowed():
                return self._answer(403)
            if self.path == "/update":
                return self._update()
            try:
                size = int(self.headers.get("Content-Length", 0))
                asked = json.loads(self.rfile.read(size) if 0 < size < 20000 else "")
                action, value = str(asked["action"]), str(asked.get("value") or "")
            except (ValueError, KeyError, TypeError, AttributeError):
                return self._answer(400)
            self._answer(200, computer.do(action, value))

        def _update(self):
            try:
                size = int(self.headers.get("Content-Length", 0))
                asked = json.loads(self.rfile.read(size) if 0 < size < 900000 else "")
                source = str(asked["source"])
            except (ValueError, KeyError, TypeError):
                return self._answer(400)
            if computer.helper.playing or not updating.acquire(blocking=False):
                return self._answer(200, {"ok": False, "text": "Not right now."})
            try:
                self._answer(200, take_update(source, url))
            finally:
                updating.release()

        def log_message(self, *_):
            pass  # There is no console to write to.

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        # On Windows this would let a second program take the same port.
        allow_reuse_address = False

    return Server(("127.0.0.1", port), Door)


def start_control(helper, url):
    """Open the door for the Jarvis page, without holding up the start."""

    def run():
        for _ in range(60):
            try:
                serve_computer(Computer(helper), url).serve_forever()
            except OSError:
                time.sleep(2)  # The helper this one replaces may still end.
        helper.say("I can't control this computer: my port is taken.", important=True)

    threading.Thread(target=run, daemon=True).start()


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
        settings.control = control.get()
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
    control = tk.BooleanVar(root, settings.control)
    tk.Checkbutton(
        root,
        text="Let Jarvis control this computer",
        variable=control,
        command=save,
        **choice,
    ).pack(fill="x")
    tk.Label(
        root,
        text=f"Version {VERSION}. You can close this window: I keep listening.\n"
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
            if only.newer_comes():
                root.destroy()
                return
            helper.say("You opened an older file. I am newer, so I stay.")
            show()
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

    NEXT = HOME / "next-version.txt"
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
        HOME.mkdir(exist_ok=True)
        self.NEXT.write_text(str(VERSION), encoding="utf-8")
        self.api.SetEvent(self.quit)
        # The first version knows no events, but ends when its window closes.
        user = ctypes.WinDLL("user32")
        user.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        user.FindWindowW.restype = c_void_p
        user.PostMessageW.argtypes = [c_void_p, c_uint32, c_void_p, c_void_p]
        window = user.FindWindowW(None, TITLE)
        if window:
            user.PostMessageW(window, JarvisWindow.CLOSE, None, None)
        claimed = self.claim(8000) or (self._end(window) and self.claim(3000))
        # Nobody may have heard it; do not obey it ourselves.
        self.api.WaitForSingleObject(self.quit, 0)
        self.NEXT.unlink(missing_ok=True)
        return claimed

    def newer_comes(self):
        """Whether the one that wants this place is not an older helper.

        Helpers before version 5 do not say who they are.
        """
        try:
            return int(self.NEXT.read_text(encoding="utf-8")) >= VERSION
        except (OSError, ValueError):
            return False

    def _end(self, window):
        """End a helper that hangs, if the *window* really is one."""
        user, kernel = ctypes.WinDLL("user32"), self.api
        number, path = c_uint32(), ctypes.create_unicode_buffer(1024)
        user.GetWindowThreadProcessId.argtypes = [c_void_p, c_void_p]
        kernel.OpenProcess.argtypes = [c_uint32, c_int, c_uint32]
        kernel.OpenProcess.restype = c_void_p
        kernel.TerminateProcess.argtypes = [c_void_p, c_uint32]
        kernel.CloseHandle.argtypes = [c_void_p]
        kernel.QueryFullProcessImageNameW.argtypes = [
            c_void_p,
            c_uint32,
            ctypes.c_wchar_p,
            c_void_p,
        ]
        user.GetWindowThreadProcessId(window, byref(number))
        process = kernel.OpenProcess(0x1001, 0, number)
        if not process:
            return False
        kernel.QueryFullProcessImageNameW(process, 0, path, byref(c_uint32(1024)))
        name = program_name(path.value.rpartition("\\")[2])
        ended = name.startswith("py") and kernel.TerminateProcess(process, 0)
        kernel.CloseHandle(process)
        return bool(ended)

    def asked_to_quit(self):
        return self.api.WaitForSingleObject(self.quit, 0) == 0


def version_in(path):
    """Which version a helper file is; 0 for the first ones."""
    try:
        return version_of(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0


def tell_user(text, buttons=0x40):
    """A message box in front of everything; gives the button pressed."""
    return ctypes.WinDLL("user32").MessageBoxW(None, text, TITLE, buttons | 0x50000)


def main():
    quiet = "--quiet" in sys.argv
    here, kept = Path(__file__).resolve(), HOME / "jarvis-clap.pyw"
    if version_in(kept) > version_in(here):
        # An old download was opened by mistake: start the newer one instead.
        subprocess.Popen([sys.executable, str(kept), *sys.argv[1:]])
        return
    same = kept.exists() and kept.read_bytes() == here.read_bytes()
    only = OnlyCopy()
    if not only.claim():
        if same:
            if not quiet:
                only.ask_to_show()
            return
        if not only.replace():
            if not quiet:
                tell_user(
                    "The old Jarvis clap helper does not close. Restart your "
                    "computer, then open this file again."
                )
            return
    HOME.mkdir(exist_ok=True)
    # Keep a copy: the downloaded file may be deleted.
    if not same:
        shutil.copyfile(here, kept)
    settings = Settings(HOME / "settings.json")
    set_autostart(settings.autostart)
    helper = Helper(settings, JarvisWindow(JARVIS_URL))
    helper.start()
    start_control(helper, JARVIS_URL)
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
