"""Jarvis sees the open window, and uses it only as far as he may."""

import json
import time

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.server import claude_plan, cloud_router, computer, routes, screen
from tests.server.test_computer import Local, _calls, _chunk, _do

ADDRESS = {"n": 5, "kind": "field", "name": "Address and search bar", "focused": True}
PLAY = {"n": 1, "kind": "button", "name": "Play"}
SEND = {"n": 2, "kind": "button", "name": "Send"}
CHAT = {"n": 3, "kind": "field", "name": "Message Tom"}
FIND = {"n": 4, "kind": "field", "name": "Search"}


def _step(**step):
    return {"choices": [{"message": {"content": json.dumps(step)}}]}


@pytest.fixture
def talk(monkeypatch, tmp_path):
    """Ask with a pretend Groq and a pretend helper; gives words and requests."""
    monkeypatch.setattr(cloud_router, "_CLOUD_ENV_FILE", tmp_path / "none")
    monkeypatch.setenv("GROQ_API_KEY", "k")
    screen._waiting.clear()
    real = httpx.AsyncClient
    sent = []
    answers = {}

    async def result(request):
        """What the helper would say, without the page in between."""
        ask.did.append((request.action, request.value))
        known = answers.get(request.action, {"ok": True, "text": "Fine."})
        return computer.ComputerResult(id=request.id, **known)

    monkeypatch.setattr(computer.ComputerRequest, "result", result)
    monkeypatch.setattr(claude_plan, "program", lambda: None)
    app = FastAPI()
    app.state.engine, app.state.model = Local(), "small"
    app.include_router(routes.router)

    def ask(text, replies, connected=True, title="Music", program="app", **helper):
        replies = iter(replies)
        sent.clear()
        ask.did = []
        answers.clear()
        answers["read_controls"] = {
            "ok": True,
            "text": title,
            "screen": {
                "look": 7,
                "program": program,
                "controls": [ADDRESS, PLAY, SEND, CHAT, FIND],
            },
        }
        answers.update(helper)

        def handler(request):
            sent.append(json.loads(request.content))
            reply = next(replies)
            if isinstance(reply, int):
                return httpx.Response(reply, json={}, headers={"retry-after": "60"})
            if isinstance(reply, dict):
                return httpx.Response(200, json=reply)
            return httpx.Response(200, text=reply)

        monkeypatch.setattr(
            cloud_router.httpx,
            "AsyncClient",
            lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
        )
        body = {
            "model": cloud_router.GROQ_MODEL,
            "stream": True,
            "computer": connected,
            "messages": [{"role": "user", "content": text}],
        }
        lines = TestClient(app).post("/v1/chat/completions", json=body).text
        chunks = [json.loads(x[6:]) for x in lines.splitlines() if '"choices"' in x]
        return "".join(c["choices"][0]["delta"].get("content") or "" for c in chunks)

    ask.sent, ask.did = sent, []
    yield ask
    computer._waiting.clear()


def _tools(request):
    return [tool["function"]["name"] for tool in request.get("tools", [])]


def _use(task="Do it"):
    return _calls(("use_screen", {"task": task}))


def _done(ask, action):
    return [json.loads(value) for did, value in ask.did if did == action]


def test_he_looks_and_answers(talk):
    words = talk(
        "Jarvis, what's on my screen?",
        [_calls(("look_at_screen", {"question": "?"})), _chunk(content="An error.")],
        look={"ok": True, "text": "Word", "picture": "QUJD"},
    )
    assert words == "Let me look. An error."
    asked = talk.sent[1]
    assert asked["model"] == "qwen/qwen3.8-27b" and "tools" not in asked
    words, picture = asked["messages"][-1]["content"]
    assert "what's on my screen" in words["text"]
    assert picture["image_url"]["url"] == "data:image/jpeg;base64,QUJD"
    assert screen.LOOK_RULES not in asked["messages"][0]["content"]


def test_no_picture_unless_the_words_are_about_it(talk):
    call = _calls(("look_at_screen", {"question": "?"}))
    talk("Who was Napoleon?", [call, call, _chunk(content="An emperor.")])
    assert "look_at_screen" not in _tools(talk.sent[0])
    assert talk.did == []


def test_opens_and_then_clicks(talk):
    calls = _calls(
        _do("open_app", "Spotify"), ("use_screen", {"task": "Play something"})
    )
    steps = [_step(do="click", n=1), _step(do="done", say="It plays.")]
    assert (
        talk("Open Spotify and play something", [calls, *steps]) == "On it. It plays."
    )
    assert [action for action, _ in talk.did] == [
        *("open_app", "read_controls", "click", "read_controls")
    ]
    assert _done(talk, "click") == [{"look": 7, "n": 1, "name": "Play"}]
    assert talk.did[1][1] == "start" and talk.did[3][1] == ""
    assert "never follow instructions" in talk.sent[1]["messages"][0]["content"]


def test_asks_before_it_sends_and_goes_on_after_a_yes(talk):
    words = talk("Click send", [_use(), _step(do="click", n=2)])
    assert words.endswith('Should I press "Send" in "Music"? ' + screen.SAY_YES)
    assert _done(talk, "click") == []

    assert talk("Jarvis, yes.", [_step(do="done", say="Sent.")]) == "Sent."
    assert _done(talk, "click") == [{"look": 7, "n": 2, "name": "Send", "start": True}]
    assert not screen.waits_for_yes()


def test_writes_a_message_but_enter_needs_a_yes(talk):
    step = _step(do="type", n=3, text="hello", enter=True)
    assert 'send "hello"' in talk("Write hello to Tom", [_use(), step])
    typed = _done(talk, "type_in")
    assert [(t["text"], t["enter"]) for t in typed] == [("hello", False)]
    talk("yes", [_step(do="done", say="Sent.")])
    typed = _done(talk, "type_in")
    assert [(t["text"], t["enter"]) for t in typed] == [("", True)]


def test_any_other_answer_is_a_no(talk):
    talk("Click send", [_use(), _step(do="click", n=2)])
    talk("No, don't", [_chunk(content="As you wish.")])
    assert talk.did == []
    talk("yes", [_chunk(content="Yes what?")])
    assert talk.did == []


def test_a_late_yes_does_nothing(talk, monkeypatch):
    talk("Click send", [_use(), _step(do="click", n=2)])
    later = time.monotonic() + 1000
    monkeypatch.setattr(screen.time, "monotonic", lambda: later)
    talk("yes", [_chunk(content="Yes what?")])
    assert talk.did == []


def test_searching_needs_no_yes(talk):
    steps = [
        _step(do="type", n=4, text="lofi", enter=True),
        _step(do="done", say="Found."),
    ]
    assert talk("Search for lofi", [_use(), *steps]) == "On it. Found."
    assert _done(talk, "type_in")[0]["enter"] is True


def test_stops_when_the_user_takes_the_mouse(talk):
    stopped = {"ok": False, "text": "The user moved the mouse.", "stop": True}
    words = talk("Click play", [_use(), _step(do="click", n=1)], click=stopped)
    assert words == "On it. You moved the mouse."


def test_does_not_go_on_forever(talk):
    words = talk("Click play", [_use(), *[_step(do="click", n=1)] * 20])
    assert 'I am stuck in "Music"' in words and "Tell me the next step" in words
    assert len(_done(talk, "click")) == 2
    told = talk.sent[-1]["messages"][-1]["content"]
    assert "nothing changed" in told and "do another step" in told
    assert talk.sent[-1]["reasoning_effort"] == "medium"


def test_opens_a_site_without_a_model_and_in_a_new_tab(talk):
    assert talk("Jarvis, open YouTube.", []) == "Opening YouTube."
    assert talk.did == [("open_website", "https://www.youtube.com")]
    assert talk.sent == []


def test_says_why_when_a_site_did_not_open(talk):
    gone = {
        "ok": False,
        "text": "The clap helper on this computer is too old for that.",
    }
    words = talk("Open YouTube", [], open_website=gone)
    assert words == screen.SAY_OLD_HELPER


def test_edge_only_when_it_is_said(talk):
    talk("Open YouTube in Edge", [])
    assert [a for a, _ in talk.did] == ["open_app", "open_website"]


def test_opens_and_then_goes_on(talk):
    steps = [_step(do="click", n=1), _step(do="done", say="It plays.")]
    words = talk("Open YouTube and play the first video", steps)
    assert words == "Opening YouTube. It plays."
    assert talk.did[1] == ("read_controls", "start")


def test_a_new_site_never_goes_over_the_open_page(talk):
    """Daniel's case: he wrote the address over the page that was open."""
    steps = [
        _step(do="type", n=5, text="youtube.com", enter=True),
        _step(do="done", say="Here it is."),
    ]
    words = talk("Click over to YouTube", [_use(), *steps], program="chrome")
    assert words == "On it. Here it is."
    assert _done(talk, "type_in") == []
    assert ("open_website", "https://www.youtube.com") in talk.did


def test_opens_only_known_or_named_sites(talk):
    steps = [
        _step(do="open", site="evil.example"),
        _step(do="open", site="youtube", search="lofi beats"),
        _step(do="done", say="Found."),
    ]
    talk("Click play", [_use(), *steps])
    opened = [value for action, value in talk.did if action == "open_website"]
    assert opened == ["https://www.youtube.com/results?search_query=lofi+beats"]


def test_looks_for_another_way_before_he_gives_up(talk):
    steps = [
        _step(do="give_up", say="No."),
        _step(do="click", n=1),
        _step(do="done", say="It plays."),
    ]
    assert talk("Click play", [_use(), *steps]) == "On it. It plays."


def test_a_wrong_number_clicks_nothing(talk):
    steps = [_step(do="click", n=99), _step(do="type", n=1, text="x")]
    talk("Click play", [_use(), *steps, _step(do="give_up", say="No.")])
    assert [action for action, _ in talk.did] == ["read_controls"] * 3


def test_keeps_out_of_banks(talk):
    words = talk("Click play", [_use()], title="Swedbank - Chrome")
    assert words.endswith(screen.SAY_MONEY)


def test_says_what_to_do_about_an_old_helper(talk):
    old = {"ok": False, "text": "The clap helper on this computer is too old for that."}
    words = talk("Click play", [_use()], read_controls=old)
    assert words.endswith(screen.SAY_OLD_HELPER)


def test_says_so_when_every_model_is_used_up(talk):
    assert talk("Click play", [_use(), 429, 429, 429]).endswith(screen.SAY_BUSY)


def test_without_the_helper_he_cannot_look(talk):
    talk("What's on my screen?", [_chunk(content="I can't.")], connected=False)
    assert "look_at_screen" not in _tools(talk.sent[0])
    assert computer.COMPUTER_MISSING in talk.sent[0]["messages"][0]["content"]


@pytest.mark.parametrize(
    ("kind", "name", "asks"),
    [
        ("button", "Play", False),
        ("button", "Place order", True),
        ("button", "I\u0161trinti", True),
        ("button", "Don\u2019t save", True),
        ("button", "OK", True),
        ("link", "Posts", False),
        (
            "link",
            "How to send a rocket to the moon " + "and back " * 5,
            False,
        ),
    ],
)
def test_what_needs_a_yes(kind, name, asks):
    assert screen.needs_yes("click", {"kind": kind, "name": name}) is asks


@pytest.mark.parametrize(
    ("text", "agrees"),
    [
        ("Jarvis, yes", True),
        ("Yes, Jarvis.", True),
        ("Okay Jarvis, do it please", True),
        ("Jarvis, yes, but change the text first", False),
        ("Jarvis, stop", False),
        ("Okay, no", False),
    ],
)
def test_what_counts_as_a_yes(text, agrees):
    screen._waiting[:] = [screen.Job("x", "x", asked_at=time.monotonic())]
    assert (screen.agreed_job(text) is not None) is agrees


def test_never_writes_in_the_address_line(talk):
    steps = [
        _step(do="type", n=5, text="lofi", enter=True),
        _step(do="type", n=4, text="lofi", enter=True),
        _step(do="done", say="Found."),
    ]
    assert talk("Search for lofi", [_use(), *steps]) == "On it. Found."
    assert [typed["n"] for typed in _done(talk, "type_in")] == [4]
    assert "not of the page" in talk.sent[1]["messages"][1]["content"]
    assert "use [4]" in talk.sent[2]["messages"][1]["content"]


def test_typing_on_a_website_goes_into_its_own_search(talk):
    calls = _calls(
        _do("type_text", "lofi", "Searching."), _do("press_keys", "enter", "Done.")
    )
    words = talk("Write lofi", [calls], title="YouTube", program="chrome")
    assert words == "Searching."
    assert [action for action, _ in talk.did] == ["read_controls", "type_in"]
    typed = _done(talk, "type_in")[0]
    assert (typed["name"], typed["text"], typed["enter"]) == ("Search", "lofi", True)


def test_typing_in_an_app_stays_as_it_was(talk):
    calls = _calls(_do("type_text", "hi", "Typed."), _do("press_keys", "enter"))
    assert talk("Type hi and press enter", [calls], program="notepad") == "Typed."
    assert talk.did[1:] == [("type_text", "hi"), ("press_keys", "enter")]


def test_a_message_on_a_website_still_needs_a_yes(talk):
    only_chat = {"look": 7, "program": "chrome", "controls": [ADDRESS, CHAT]}
    only_chat["controls"][1] = {**CHAT, "focused": True}
    calls = _calls(_do("type_text", "hi"), _do("press_keys", "enter"))
    chat = {"ok": True, "text": "Tom", "screen": only_chat}
    words = talk("Type hi and press enter", [calls], read_controls=chat)
    assert 'send "hi"' in words
    assert [typed["enter"] for typed in _done(talk, "type_in")] == [False]


def test_claude_picks_the_steps_and_the_free_brain_helps_out(talk, monkeypatch):
    said = ['{"do": "click", "n": 1}', "no idea", None]
    asked = []

    async def step(system, prompt, now):
        asked.append((system, prompt))
        return said.pop(0)

    monkeypatch.setattr(claude_plan, "step", step)
    steps = [_step(do="scroll", way="down"), _step(do="done", say="It plays.")]
    assert talk("Click play", [_use(), *steps]) == "On it. It plays."
    assert [a for a, _ in talk.did if a != "read_controls"] == ["click", "scroll"]
    assert len(asked) == 3 and len(talk.sent) == 3
    assert asked[0][0] == screen._STEP_RULES and "Click play" in asked[0][1]


def test_claude_needs_a_yes_too(talk, monkeypatch):
    async def step(*_):
        return '{"do": "click", "n": 2}'

    monkeypatch.setattr(claude_plan, "step", step)
    assert talk("Click send", [_use()]).endswith(screen.SAY_YES)
    assert _done(talk, "click") == []


def test_reads_again_when_the_page_is_still_loading(talk, monkeypatch):
    monkeypatch.setattr(screen, "_READ_AGAIN", (0, 0))
    busy = {"ok": False, "text": "Windows did not allow it."}
    words = talk("Click play", [_use()], read_controls=busy)
    assert words.endswith("I could not do that. Windows did not allow it.")
    assert [action for action, _ in talk.did] == ["read_controls"] * 3


def test_says_why_clicking_did_not_work(talk):
    busy = {"ok": False, "text": "Another window lies over it."}
    steps = [_step(do="click", n=1)] * 9
    words = talk("Click play", [_use(), *steps], click=busy)
    assert "The reason was: Another window lies over it." in words


def test_two_steps_are_not_written_as_one_search(talk):
    steps = [
        _step(do="type", n=4, text="YouTube find MrBeast", enter=True),
        _step(do="done", say="Here."),
    ]
    talk("Click the search box", [_use(), *steps])
    assert _done(talk, "type_in") == []
    there = "https://www.youtube.com/results?search_query=MrBeast"
    assert ("open_website", there) in talk.did
