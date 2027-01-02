"""The clap helper runs on Windows; what does not need Windows is tested here."""

import importlib.machinery
import importlib.util
import json
import random
import threading
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).parents[1] / "frontend/src/clap/jarvis-clap.pyw"


@pytest.fixture(scope="module")
def clap():
    loader = importlib.machinery.SourceFileLoader("jarvis_clap", str(SCRIPT))
    spec = importlib.util.spec_from_loader("jarvis_clap", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def count(clap, sounds, seconds=3.0):
    """Claps heard in noise bursts given as (start, length, loudness)."""
    noise = random.Random(1)
    samples = [noise.randint(-20, 20) for _ in range(int(seconds * clap.RATE))]
    for start, length, loudness in sounds:
        first = int(start * clap.RATE)
        for i in range(int(length * clap.RATE)):
            fade = 0.05 ** (i / (length * clap.RATE))
            samples[first + i] += int(noise.uniform(-1, 1) * loudness * fade)
    detector = clap.ClapDetector()
    blocks = range(0, len(samples), clap.BLOCK)
    return sum(detector.feed(samples[i : i + clap.BLOCK]) for i in blocks)


CLAP = (0.1, 15000)


@pytest.mark.parametrize(
    ("sounds", "heard"),
    [
        ([(1.0, *CLAP), (1.4, *CLAP)], 1),
        ([(1.0, *CLAP)], 0),
        ([(1.0, *CLAP), (2.2, *CLAP)], 0),
        ([(0.5 + 0.3 * i, *CLAP) for i in range(6)], 0),  # Applause.
        ([(1.0, 0.01, 15000), (1.3, 0.01, 15000)], 0),  # A double click.
        ([(1.0, 0.1, 500), (1.4, 0.1, 500)], 0),  # Far too quiet.
    ],
)
def test_only_two_claps_count(clap, sounds, heard):
    assert count(clap, sounds) == heard


def test_settings_survive_a_restart_and_a_broken_file(clap, tmp_path):
    path = tmp_path / "settings.json"
    settings = clap.Settings(path)
    assert settings.games == ["cs2", "csgo"]
    settings.games = ["dota2.exe"]
    settings.sensitivity = 3
    settings.save()
    again = clap.Settings(path)
    assert (again.games, again.sensitivity) == (["dota2.exe"], 3)
    path.write_text("{broken")
    assert clap.Settings(path).sensitivity == 2


def test_program_names_match_with_or_without_exe(clap):
    assert clap.program_name(" CS2.exe ") == clap.program_name("cs2") == "cs2"


class Only:
    """Stands in for the Windows locks: another copy already runs."""

    def __init__(self):
        self.did = []

    def claim(self):
        return False

    def ask_to_show(self):
        self.did.append("show")

    def replace(self):
        self.did.append("replace")
        return False


@pytest.mark.parametrize(
    ("kept", "arguments", "did"),
    [
        ("same", [], ["show"]),
        ("same", ["--quiet"], []),
        ("older", [], ["replace"]),
    ],
)
def test_second_start(clap, tmp_path, monkeypatch, kept, arguments, did):
    text = SCRIPT.read_text() if kept == "same" else "older"
    (tmp_path / "jarvis-clap.pyw").write_text(text)
    only = Only()
    monkeypatch.setattr(clap, "HOME", tmp_path)
    monkeypatch.setattr(clap, "OnlyCopy", lambda: only)
    monkeypatch.setattr("sys.argv", ["jarvis-clap.pyw", *arguments])
    clap.main()
    assert only.did == did


class Page:
    """Stands in for the browser: stopped until his codespace was started."""

    def __init__(self, tries_needed, shows_it_is_up=True):
        self.tries_needed = tries_needed
        self.shows_it_is_up = shows_it_is_up
        self.up = False
        self.started = self.closed = 0
        self.windows = []
        self.opened = 0

    def call(self):
        return "jarvis" in self.windows

    def open(self):
        self.opened += 1
        ready = self.opened > self.tries_needed
        self.windows.append("jarvis" if ready else "stopped")

    def find(self):
        return [w for w in self.windows if w == "jarvis"]

    def find_stopped(self):
        return [w for w in self.windows if w == "stopped"]

    def close_failed(self):
        self.windows = self.find()

    def wake_page(self):
        return "https://my-space.github.dev"

    def reply(self):
        return (302, "") if self.up else (404, "")

    def start_codespace(self):
        self.started += 1
        self.up = self.shows_it_is_up

    def close_codespace(self):
        self.closed += 1


@pytest.mark.parametrize(
    ("tries_needed", "shows_it_is_up", "started", "windows"),
    [
        (0, True, 0, ["jarvis"]),
        (1, True, 1, ["jarvis"]),
        (3, True, 1, ["jarvis"]),
        (3, False, 1, ["jarvis"]),
        (10**9, True, 1, []),
    ],
)
def test_one_clap_starts_a_stopped_jarvis(
    clap, tmp_path, monkeypatch, tries_needed, shows_it_is_up, started, windows
):
    clock = [0.0]

    def wait(seconds):
        clock[0] += seconds

    monkeypatch.setattr(clap.time, "sleep", wait)
    monkeypatch.setattr(clap.time, "monotonic", lambda: clock[0])
    page = Page(tries_needed, shows_it_is_up)
    helper = clap.Helper(clap.Settings(tmp_path / "none.json"), page)
    monkeypatch.setattr(helper.clapped_again, "wait", wait)
    helper._open_jarvis()
    assert page.started == started
    assert page.windows == windows
    assert page.closed == (1 if started and windows else 0)
    # Once he is up, it opens him within seconds.
    if tries_needed == 1 and shows_it_is_up:
        assert clock[0] < 5


class Microphone:
    """Gives prepared blocks, then ends the helper."""

    def __init__(self, helper, blocks):
        self.helper, self.blocks = helper, blocks

    def read(self):
        self.helper.stopping.set()
        return self.blocks

    def close(self):
        pass


def test_the_window_can_tell_what_was_heard(clap, tmp_path, monkeypatch):
    helper = clap.Helper(clap.Settings(tmp_path / "none.json"), None)
    monkeypatch.setattr(helper, "clapped", lambda: helper.say("opened"))
    noise = random.Random(1)
    quiet = [noise.randint(-20, 20) for _ in range(clap.BLOCK)]
    burst = [
        [int(noise.uniform(-1, 1) * 15000 * 0.7**i) for _ in quiet] for i in range(10)
    ]
    blocks = [quiet] * 60 + burst + [quiet] * 30 + burst + [quiet] * 40
    helper._hear(Microphone(helper, blocks))
    said = [helper.messages.get()[0] for _ in range(helper.messages.qsize())]
    assert [text.split(".")[0] for text in said] == [
        "I heard one clap",
        "I heard two claps",
        "opened",
    ]
    assert helper.take_loudest() > 1
    assert helper.take_loudest() == 0


def test_a_clap_while_he_is_starting_is_answered(clap, tmp_path):
    helper = clap.Helper(clap.Settings(tmp_path / "none.json"), None)
    helper.opening.acquire()
    helper._open_jarvis()
    assert helper.clapped_again.is_set()
    assert helper.messages.get() == ("I am still opening Jarvis.", True)


APPS = ["Spotify", "Uninstall Spotify", "Google Chrome", "Discord", "Counter-Strike 2"]


@pytest.mark.parametrize(
    ("wanted", "found"),
    [
        ("spotify", "Spotify"),
        ("the Chrome app", "Google Chrome"),
        ("counter strike", "Counter-Strike 2"),
        ("Diskord", "Discord"),
        ("Photoshop", None),
        ("", None),
    ],
)
def test_finds_the_app_that_is_meant(clap, wanted, found):
    assert clap.best_match(wanted, APPS, guess=True) == found
    if wanted == "Diskord":
        assert clap.best_match(wanted, APPS) is None


class PretendComputer:
    def __init__(self, control=True):
        self.did = []
        self.helper = SimpleNamespace(settings=SimpleNamespace(control=control))

    def do(self, action, value):
        self.did.append((action, value))
        return {"ok": True, "text": "Fine."}


def test_only_the_jarvis_page_may_ask(clap):
    page = "https://my-space-8000.app.github.dev"
    computer = PretendComputer()
    server = clap.serve_computer(computer, page, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    here = f"127.0.0.1:{server.server_port}"

    def ask(origin=page, host=here, body='{"action": "volume", "value": "20"}'):
        door = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        headers = {"Host": host, **({"Origin": origin} if origin else {})}
        door.request("POST", "/", body, headers)
        answer = door.getresponse()
        return answer.status, json.loads(answer.read())

    try:
        assert ask(origin="https://evil.com") == (403, {})
        assert ask(origin=None) == (403, {})
        assert ask(host=f"evil.com:{server.server_port}") == (403, {})
        assert ask(body="[]") == ask(body="{") == (400, {})
        assert computer.did == []
        assert ask() == (200, {"ok": True, "text": "Fine."})
        assert computer.did == [("volume", "20")]
    finally:
        server.shutdown()
        server.server_close()


def test_sees_and_clicks_nothing_during_a_game(clap):
    computer = object.__new__(clap.Computer)
    computer.helper = SimpleNamespace(
        settings=SimpleNamespace(control=True), playing=True
    )
    for action in ("look", "read_controls", "click"):
        answer = computer.do(action, "")
        assert answer["stop"] and not answer["ok"]


def test_stops_when_the_user_moves_the_mouse(clap, monkeypatch):
    computer = object.__new__(clap.Computer)
    place = [(100, 100)]
    monkeypatch.setattr(computer, "_mouse_now", lambda: place[0])
    computer._check_mouse(start=True)
    place[0] = (110, 105)  # Somebody touched the table.
    computer._check_mouse()
    place[0] = (400, 100)
    with pytest.raises(clap.Stopped):
        computer._check_mouse()


def test_a_password_is_never_told(clap):
    box = (0, 0, 9, 9)
    shown = clap.Control("field", "Code", "1234", box, password=True).shown(1)
    assert shown == {"n": 1, "kind": "field", "name": "Code"}
    assert clap.Control("field", "City", "Rome", box).shown(2)["value"] == "Rome"


def test_jarvis_opens_in_chrome_when_it_is_there(clap, monkeypatch):
    monkeypatch.setattr(clap, "default_browser", lambda: "edge")
    monkeypatch.setattr(clap, "path_of", lambda program: program)
    assert clap.jarvis_browser() == "chrome.exe"
    monkeypatch.setattr(clap, "path_of", lambda program: None)
    assert clap.jarvis_browser() == "edge"
