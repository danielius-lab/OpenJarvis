"""Jobs that take several steps on the computer, done in the same way each time.

Jarvis only says which song or which question. The steps are fixed here, because
the free models too often stop after opening something, and because Spotify does
not tell Windows what its buttons are.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any, AsyncIterator, Dict, List
from urllib.parse import quote

from openjarvis.server.computer import ComputerRequest, ComputerResult
from openjarvis.server.screen import (
    Do,
    Job,
    ask_first,
    helper_request,
    is_address,
    is_search,
    page_box,
    use_screen,
    why_not,
)

PLAY, ASK = "play_music", "ask_chatbot"

_CHATBOTS = {
    "chatgpt": ("ChatGPT", "https://chatgpt.com/"),
    "claude": ("Claude", "https://claude.ai/new"),
    "gemini": ("Gemini", "https://gemini.google.com/app"),
    "perplexity": ("Perplexity", "https://www.perplexity.ai/"),
}

PLAY_TOOL: Dict[str, Any] = {
    "type": "function",
    "function": {
        "name": PLAY,
        "description": (
            "Open Spotify on the user's computer, find music and play it, all in one. "
            "Use only this for that."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "what": {
                    "type": "string",
                    "description": (
                        "Artist and song, or a playlist. When they name only an "
                        "artist or a mood, choose a well-known song that fits."
                    ),
                }
            },
            "required": ["what"],
        },
    },
}
ASK_TOOL: Dict[str, Any] = {
    "type": "function",
    "function": {
        "name": ASK,
        "description": (
            "Open a chatbot on the user's computer and send it a question, all in "
            "one. Only when they name that chatbot and what to ask."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "chatbot": {"type": "string", "enum": list(_CHATBOTS)},
                "question": {"type": "string"},
            },
            "required": ["chatbot", "question"],
        },
    },
}

_ABOUT_MUSIC = re.compile(
    r"\b(?:play|songs?|music|spotify|listen|album|playlist|track|put on)\b", re.I
)
_ABOUT_CHATBOT = re.compile(
    r"\b(?:chat ?g\.? ?p\.? ?t|gpt|claude|gemini|perplexity|chat ?bot)\b", re.I
)
# Spotify is somewhere else then.
_OTHER_PLAYER = re.compile(
    r"\b(?:youtube|netflix|twitch|video|movie|soundcloud)\b", re.I
)


def whole_job_tools(text: str) -> List[Dict[str, Any]]:
    """The whole jobs that *text* may ask for."""
    tools = []
    if _ABOUT_MUSIC.search(text) and not _OTHER_PLAYER.search(text):
        tools.append(PLAY_TOOL)
    if _ABOUT_CHATBOT.search(text):
        tools.append(ASK_TOOL)
    return tools


_MORE = re.compile(
    r"\b(?:ask|find|search|play|write|type|click|press|choose|select|pick|fill|send|"
    r"scroll|look for|go to|tell|put|add|create|make|log in|sign in|songs?)\b",
    re.I,
)


def wants_more(text: str) -> bool:
    """Whether *text* asks for more than opening something."""
    return bool(_MORE.search(text))


# How long a program or page may take to open on a slow computer.
_LOADING_TRIES = 6
_TRY_AGAIN_SECONDS = 1.5
# Spotify shows its window long before it takes keys.
_START_SECONDS = 6.0
_RESULTS_SECONDS = 1.5


async def whole_job(
    name: str, arguments: str, wish: str, do: Do, key: str
) -> AsyncIterator[str | ComputerRequest]:
    """Do the job called *name*; gives requests for the helper, and then words."""
    try:
        values = json.loads(arguments or "{}")
        if name == PLAY:
            parts = _play(_one_line(values["what"], 120), wish, do, key)
        else:
            chatbot = _CHATBOTS[str(values["chatbot"]).lower()]
            parts = _ask(*chatbot, _one_line(values["question"], 1500), do)
    except (ValueError, KeyError, TypeError, AttributeError):
        yield "Sorry, I did not get that. Please tell me again what you want."
        return
    async for part in parts:
        yield part


def _one_line(text: Any, longest: int) -> str:
    words = " ".join(str(text).split())[:longest]
    if not words:
        raise ValueError("nothing to do")
    return words


def _is_playing(title: str, before: str, what: str) -> bool:
    """Spotify's window is called "Artist - Song" while it plays."""
    if title.lower().startswith("advertisement"):
        return True
    if " - " not in title:
        return False
    words = [w for w in re.findall(r"\w+", what.lower()) if len(w) > 2]
    return title != before or all(w in title.lower() for w in words)


async def _play(
    what: str, wish: str, do: Do, key: str
) -> AsyncIterator[str | ComputerRequest]:
    opening = helper_request("open_app", "Spotify")
    yield opening
    opened = await do(opening)
    if not opened.ok:
        if "No app called" not in opened.text:
            yield why_not(opened)
            return
        # Without the program there is still the website, whose buttons he can read.
        page = helper_request(
            "open_website", f"https://open.spotify.com/search/{quote(what, safe='')}"
        )
        yield page
        opened = await do(page)
        if not opened.ok:
            yield why_not(opened)
            return
        task = f"On this Spotify page, play {what}: press play on the best result."
        async for part in use_screen(Job(wish=wish, task=task), do, key):
            yield part
        return
    if "already open" not in opened.text:
        await asyncio.sleep(_START_SECONDS)

    def in_spotify(seen: ComputerResult) -> bool:
        return (seen.screen or {}).get("program") == "spotify"

    for attempt in range(_LOADING_TRIES):
        reading = helper_request("read_controls", "" if attempt else "start")
        yield reading
        seen = await do(reading)
        if not seen.ok:
            yield why_not(seen)
            return
        if in_spotify(seen):
            break
        await asyncio.sleep(_TRY_AGAIN_SECONDS)
    else:
        yield "Spotify is taking too long to open. Please ask me again in a moment."
        return
    before = seen.text
    # Enter plays a song that was found. For other things some versions open the
    # page instead, and play with shift.
    for start_key in ("enter", "shift+enter"):
        for action, value in (("press_keys", "ctrl+k"), ("type_text", what)):
            step = helper_request(action, value)
            yield step
            result = await do(step)
            if not result.ok:
                yield why_not(result)
                return
            await asyncio.sleep(_RESULTS_SECONDS / 2)
        for keys in (None, start_key):
            if keys:
                pressing = helper_request("press_keys", keys)
                yield pressing
                result = await do(pressing)
                if not result.ok:
                    yield why_not(result)
                    return
                await asyncio.sleep(_RESULTS_SECONDS)
            # Also tells when the user took over or went to another window.
            reading = helper_request("read_controls")
            yield reading
            seen = await do(reading)
            if not seen.ok:
                yield why_not(seen)
                return
            if not in_spotify(seen):
                yield "Another window came in front of Spotify, so I stopped."
                return
        if _is_playing(seen.text, before, what):
            yield f"Now playing {seen.text[:120]}."
            return
        closing = helper_request("press_keys", "esc")
        yield closing
        await do(closing)
    yield f"I searched for {what} in Spotify, but it did not start to play."


_BROWSERS = ("chrome", "msedge", "firefox", "brave", "opera", "vivaldi")
_PAGE_TRIES = 3


async def write(
    typing: ComputerRequest, enter: bool, wish: str, do: Do, key: str
) -> AsyncIterator[str | ComputerRequest]:
    """Type a text, on a website in a box of the page and not in the address line.

    Ends with words only when it went wrong or when nothing is left to do.
    """
    for attempt in range(_PAGE_TRIES):
        reading = helper_request("read_controls", "" if attempt else "start")
        yield reading
        seen = await do(reading)
        if seen.stop:
            yield why_not(seen)
            return
        if not seen.ok or (seen.screen or {}).get("program") not in _BROWSERS:
            yield typing  # Not a website: where the user is writing already.
            result = await do(typing)
            if result.ok and enter:
                pressing = helper_request("press_keys", "enter")
                yield pressing
                result = await do(pressing)
            if not result.ok:
                yield why_not(result)
            return
        box = page_box(seen.screen)
        if box:
            break
        await asyncio.sleep(_TRY_AGAIN_SECONDS)
    else:
        task = f"Write {typing.value!r} in the right box of this page"
        task += " and press enter there." if enter else "."
        async for part in use_screen(Job(wish=wish, task=task), do, key):
            yield part
        return
    place = {"look": seen.screen["look"], "n": box["n"], "name": box["name"]}
    search = is_search(box["name"])
    writing = helper_request(
        "type_in", {**place, "text": typing.value, "enter": enter and search}
    )
    yield writing
    result = await do(writing)
    if not result.ok:
        yield why_not(result)
    elif enter and not search:
        # Somebody may read it, so this goes through the usual question.
        job = Job(wish=wish, task=f"Write {typing.value!r} there and send it.")
        yield ask_first(
            job,
            "type_in",
            {**place, "text": "", "enter": True},
            f'press enter to send "{typing.value[:200]}"',
            seen.text,
        )


def _place_to_write(screen: Dict[str, Any]) -> Dict[str, Any] | None:
    """The box for the message: not the address, and not a search."""
    boxes = [
        c
        for c in screen.get("controls", [])
        if c["kind"] == "field"
        and not is_address(c["name"])
        and not is_search(c["name"])
    ]
    focused = [c for c in boxes if c.get("focused")]
    return next(iter([*focused, *reversed(boxes)]), None)


# These fill in the question from their address, but leave sending it to the user.
_TAKES_QUESTION = ("https://chatgpt.com/", "https://claude.ai/new")
# The first helpers that can see stop after this many buttons, links and fields.
_MOST_CONTROLS = 90


def _is_cut_short(seen: ComputerResult) -> bool:
    controls = (seen.screen or {}).get("controls", [])
    return sum(c["kind"] != "text" for c in controls) >= _MOST_CONTROLS


async def _ask_by_address(
    called: str, address: str, question: str, do: Do
) -> AsyncIterator[str | ComputerRequest]:
    for step in (
        helper_request("open_website", f"{address}?q={quote(question, safe='')}"),
        helper_request("read_controls"),
        helper_request("press_keys", "enter"),
    ):
        yield step
        result = await do(step)
        if not result.ok:
            yield why_not(result)
            return
        if step.action == "open_website":
            await asyncio.sleep(_START_SECONDS)
        elif step.action == "read_controls" and (
            called.lower() not in result.text.lower()
        ):
            yield f"{called} is open with your question, but I could not send it."
            return
    yield f"I typed your question into {called} and pressed enter."


async def _ask(
    called: str, address: str, question: str, do: Do
) -> AsyncIterator[str | ComputerRequest]:
    opening = helper_request("open_website", address)
    yield opening
    opened = await do(opening)
    if not opened.ok:
        yield why_not(opened)
        return
    for attempt in range(_LOADING_TRIES):
        reading = helper_request("read_controls", "" if attempt else "start")
        yield reading
        seen = await do(reading)
        if not seen.ok:
            yield why_not(seen)
            return
        box = None
        # The question is only for that website, not for what was open before.
        here = called.lower() in seen.text.lower()
        if here:
            box = _place_to_write(seen.screen or {})
        if box:
            break
        if here and _is_cut_short(seen) and address in _TAKES_QUESTION:
            # A long list of old chats hides the box. This address fills it in.
            async for part in _ask_by_address(called, address, question, do):
                yield part
            return
        await asyncio.sleep(_TRY_AGAIN_SECONDS)
    else:
        yield (
            f"{called} is open, but I can't find where to write. "
            "You may have to sign in there first."
        )
        return
    writing = helper_request(
        "type_in",
        {
            "look": seen.screen["look"],
            "n": box["n"],
            "name": box["name"],
            "text": question,
            # They asked for just this question to be sent, so no second yes.
            "enter": True,
        },
    )
    yield writing
    result = await do(writing)
    if not result.ok:
        yield why_not(result)
        return
    yield f'I asked {called}: "{question[:200]}" The answer is on your screen.'
