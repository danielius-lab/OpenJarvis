"""One sentence, one whole job: find and play a song, ask a chatbot."""

import asyncio

import pytest

from openjarvis.server import screen, whole_jobs
from tests.server.test_computer import _calls, _do
from tests.server.test_screen import _step, talk  # noqa: F401

ADDRESS = {"n": 1, "kind": "field", "name": "Address and search bar"}
BOX = {"n": 2, "kind": "field", "name": "Ask anything"}
OLD = "The clap helper on this computer is too old for that."


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    real = asyncio.sleep
    monkeypatch.setattr(whole_jobs.asyncio, "sleep", lambda _: real(0))


def _job(name, wish="x", found=True, titles=(), controls=(), program="spotify", **told):
    """Do a whole job with a pretend helper; gives words and requests."""
    did, words = [], []
    titles = iter(titles)
    title = [""]

    async def do(request):
        did.append((request.action, request.value))
        if request.action == "open_app" and not found:
            return screen.ComputerResult(id="1", ok=False, text="No app called Spotify")
        if request.action != "read_controls":
            return screen.ComputerResult(id="1", ok=True, text="It was already open")
        title[0] = next(titles, title[0])
        if title[0] == OLD:
            return screen.ComputerResult(id="1", ok=False, text=OLD)
        seen = {"look": 3, "program": program, "controls": list(controls)}
        return screen.ComputerResult(id="1", ok=True, text=title[0], screen=seen)

    async def run():
        arguments = whole_jobs.json.dumps(told)
        async for part in whole_jobs.whole_job(name, arguments, wish, do, "k"):
            if isinstance(part, str):
                words.append(part)

    asyncio.run(run())
    return "".join(words), did


SONG = "Kanye West Stronger"


def test_finds_a_song_and_plays_it():
    titles = ["Spotify Premium", "Spotify Premium", "Kanye West - Stronger"]
    words, did = _job("play_music", what=SONG, titles=titles)
    assert words == "Now playing Kanye West - Stronger."
    assert [step for step in did if step[0] != "read_controls"] == [
        ("open_app", "Spotify"),
        ("press_keys", "ctrl+k"),
        ("type_text", SONG),
        ("press_keys", "enter"),
    ]


def test_tries_another_way_and_never_claims_what_is_not_true():
    words, did = _job("play_music", what=SONG, titles=["Spotify Free"])
    assert ("press_keys", "shift+enter") in did
    assert words.endswith("it did not start to play.")


def test_does_not_type_into_another_window():
    words, did = _job("play_music", what=SONG, titles=["Notes"], program="notepad")
    assert "type_text" not in [action for action, _ in did]
    assert "too long" in words


def test_asks_chatgpt_without_a_second_yes():
    titles = ["News - Chrome", "ChatGPT - Chrome"]
    words, did = _job(
        "ask_chatbot",
        chatbot="chatgpt",
        question="Why is the sky blue?",
        titles=titles,
        controls=[ADDRESS, BOX],
    )
    assert did[0] == ("open_website", "https://chatgpt.com/")
    assert len(did) == 4  # It waited until the right page was there.
    written = whole_jobs.json.loads(did[-1][1])
    assert written["n"] == 2 and written["enter"] is True
    assert written["text"] == "Why is the sky blue?"
    assert words.startswith("I asked ChatGPT")


def test_a_long_list_of_old_chats_does_not_stop_him():
    links = [{"n": n, "kind": "link", "name": f"Chat {n}"} for n in range(95)]
    words, did = _job(
        "ask_chatbot",
        chatbot="chatgpt",
        question="Cats & dogs?",
        titles=["ChatGPT"],
        controls=links,
    )
    assert ("open_website", "https://chatgpt.com/?q=Cats%20%26%20dogs%3F") in did
    assert did[-1] == ("press_keys", "enter")
    assert "pressed enter" in words


def test_says_when_there_is_nowhere_to_write():
    words, _ = _job(
        *("ask_chatbot",),
        chatbot="claude",
        question="Hi",
        titles=["Claude"],
        controls=[ADDRESS],
    )
    assert "sign in" in words


@pytest.mark.parametrize(
    ("name", "told"),
    [
        ("play_music", {"what": SONG}),
        ("ask_chatbot", {"chatbot": "claude", "question": "Hi"}),
    ],
)
def test_an_old_helper_is_named_as_the_reason(name, told):
    assert _job(name, titles=[OLD], **told)[0] == screen.SAY_OLD_HELPER


def test_goes_on_when_the_model_only_opened_something(talk):  # noqa: F811
    opened = _calls(_do("open_website", "https://shop.com", "Opening it."))
    replies = [opened, _step(do="done", say="I found red shoes.")]
    words = talk("Open shop.com and find red shoes", replies)
    assert words == "Opening it. I found red shoes."
    assert [action for action, _ in talk.did] == ["open_website", "read_controls"]


def test_only_opening_stays_quick(talk):  # noqa: F811
    talk("Open Spotify", [_calls(_do("open_app", "Spotify", "Of course."))])
    assert [action for action, _ in talk.did] == ["open_app"]


def test_a_whole_job_through_the_chat(talk):  # noqa: F811
    call = _calls(("play_music", {"what": SONG}))
    old = {"ok": False, "text": OLD}
    words = talk("Open to me a Kanye West song", [call], read_controls=old)
    assert words == f"On it. {screen.SAY_OLD_HELPER}"
    assert talk.did[0] == ("open_app", "Spotify")


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("Open Spotify and play Kanye West", ["play_music"]),
        ("Play a video on YouTube", []),
        ("Google Chat GPT and ask him why cats purr", ["ask_chatbot"]),
        ("What's the weather?", []),
    ],
)
def test_offers_only_what_fits(text, names):
    tools = whole_jobs.whole_job_tools(text)
    assert [tool["function"]["name"] for tool in tools] == names
