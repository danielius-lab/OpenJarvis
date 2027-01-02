"""Let Jarvis do things on the user's own computer.

He runs far away from it, so the open page passes every request on to the clap
helper there and brings back how it went.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from typing import Any, Dict, Optional
from urllib.parse import unquote_plus

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from openjarvis.server.sites import meant_by_search, site_called, sites_in, visit_for

logger = logging.getLogger(__name__)

computer_router = APIRouter(prefix="/v1/computer", tags=["computer"])

TOOL_NAME = "control_computer"
# Store apps, and the buttons of a large web page, take a slow computer a while.
_SECONDS = 30.0

COMPUTER_RULES = (
    "You can also control the user's Windows computer with control_computer. Use it "
    "whenever they ask for something to be done there, and never claim to have done "
    "it without calling it. For several steps, make all the calls at once, in order. "
    "Only do what they asked for. Google means the browser Google Chrome. Use "
    "Microsoft Edge only when they say Edge: open that app first, then the website. "
    "To search on a website, open the address of its results, such as "
    "youtube.com/results?search_query=cats, instead of typing."
)
COMPUTER_MISSING = (
    "You cannot reach the user's computer now. If they want something done on it, "
    "say so: they need the clap helper from Settings running on their Windows "
    "computer, and must allow this page to connect to it when the browser asks."
)
OFFLINE_REPLY = (
    "Sorry, I can't control your computer just now, because my online brain did not "
    "answer. Please try again in a minute."
)

COMPUTER_TOOL: Dict[str, Any] = {
    "type": "function",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Do one thing on the user's Windows computer. What value means: "
            "open_app and close_app: the app's full name as in the Start menu, or a "
            "folder such as Downloads. open_website: its address; to search a site, "
            "the address of its results. type_text: the text, typed in the window "
            "they use. press_keys: such as ctrl+s, enter or alt+tab. volume: 0 to "
            "100, up, down or mute. media: play_pause, next, previous or stop. "
            "window: minimize, maximize, close, show_desktop or screenshot. power: "
            "lock, sleep, restart, shut_down or cancel."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": [
                        "open_app",
                        "close_app",
                        "open_website",
                        "type_text",
                        "press_keys",
                        "volume",
                        "media",
                        "window",
                        "power",
                    ],
                },
                "value": {"type": "string"},
                "say": {
                    "type": "string",
                    "description": "What you tell the user when it worked. Short.",
                },
            },
            "required": ["action", "value", "say"],
        },
    },
}

_COMMAND = re.compile(
    r"\W*(?:(?:hey|ok|okay|so|and|now|then|please|just|jarvis|can you|could you|"
    r"would you|will you|i want you to)\W+)*"
    r"(?:open|launch|start|run|close|quit|exit|switch to|minimi[sz]e|maximi[sz]e|"
    r"type|press|play|pause|resume|skip|next (?:song|track)|mute|unmute|"
    r"turn (?:it |the |my |up|down|off)|set the volume|volume|lock|restart|reboot|"
    r"shut ?down|cancel|google|go to|put on|ask (?:chat|gpt|claude|gemini|perplexity)|"
    r"click|double.?click|scroll|"
    r"take a screenshot|show (?:me )?(?:the |my )?desktop)\b"
    # "Jarvis, open Spotify" is often heard as "Jarvis opened Spotify".
    r"|\W*(?:hey\W+)?jarvis\W+(?:open|launch|start|close|play|pause|mute|turn)"
    r"e?[sd]\b",
    re.I,
)


def is_command(text: str) -> bool:
    """Whether *text* sounds like something to do on the computer."""
    return bool(_COMMAND.match(text) or visit_for(text))


_GOOGLE = {"google", "google browser", "the google", "chrome", "browser"}
_GOOGLE_SEARCH = re.compile(
    r"(?:https?://)?(?:www\.)?google\.[a-z.]{2,6}/search\?(?:.*&)?q=([^&]+)", re.I
)
_GOOGLE_HOME = re.compile(
    r"(?:https?://)?(?:www\.)?google\.[a-z.]{2,6}/?(?:webhp)?/?", re.I
)


def in_the_right_browser(calls: list, asked: str) -> list:
    """The tool *calls* with the browser the user means.

    "Google" alone is Google Chrome, never the browser that Windows prefers.
    """
    edge = bool(re.search(r"\bedge\b", asked, re.I))
    wants_app = bool(re.search(r"\bapp\b", asked, re.I))
    named = [] if wants_app else sites_in(asked)
    opens_page = any('"open_website"' in call["arguments"] for call in calls)
    fixed = []
    opened_edge = False
    for call in calls:
        try:
            values = json.loads(call["arguments"]) if call["name"] == TOOL_NAME else {}
            action, value = values.get("action"), str(values.get("value") or "")
        except (ValueError, AttributeError):
            action, value = None, ""
        site = site_called(value) if action in ("open_app", "open_website") else None
        if site and site.name != "Google" and not wants_app:
            # A website is not an app, and its name is not an address.
            action, value = "open_website", site.home
        elif action == "open_app" and not opens_page and len(named) == 1:
            if site or value.strip().lower() in _GOOGLE | {_CHROME.lower()}:
                # Only the browser would leave him typing over another page.
                action, value = "open_website", named[0].home
        elif action == "open_website":
            search = _GOOGLE_SEARCH.match(value.strip())
            meant = meant_by_search(unquote_plus(search[1])) if search else None
            value = meant or value
        if action in ("open_app", "open_website"):
            values = {**values, "action": action, "value": value}
            call = {**call, "arguments": json.dumps(values)}
        home = action == "open_website" and bool(_GOOGLE_HOME.fullmatch(value.strip()))
        if action == "open_app" and "edge" in value.lower():
            opened_edge = True
        elif action == "open_app" and value.strip().lower() in _GOOGLE and not edge:
            call = {**call, "arguments": json.dumps({**values, "value": _CHROME})}
        elif home and len(calls) == 1 and not edge:
            values = {**values, "action": "open_app", "value": _CHROME}
            call = {**call, "arguments": json.dumps(values)}
        elif action == "open_website" and edge and not opened_edge:
            first = {"action": "open_app", "value": "Microsoft Edge"}
            fixed.append(
                {**call, "id": f"{call['id']}_edge", "arguments": json.dumps(first)}
            )
            opened_edge = True
        fixed.append(call)
    return fixed


_CHROME = "Google Chrome"


class ComputerRequest:
    """One thing to do; stands between the words of an answer until it is sent."""

    def __init__(self, arguments: str) -> None:
        """Raises when the model gave no usable *arguments*."""
        values = json.loads(arguments or "{}")
        self.id = uuid.uuid4().hex
        self.action = str(values["action"])
        self.value = str(values.get("value") or "")
        self.say = str(values.get("say") or "").strip()
        self.outcome: asyncio.Future[ComputerResult] = (
            asyncio.get_running_loop().create_future()
        )

    @property
    def is_enter(self) -> bool:
        """Whether this only presses the enter key."""
        keys = self.value.strip().lower()
        return self.action == "press_keys" and keys in ("enter", "return")

    def event(self) -> str:
        """The request as the page receives it."""
        _waiting[self.id] = self
        data = {"id": self.id, "action": self.action, "value": self.value}
        return f"event: computer\ndata: {json.dumps(data)}\n\n"

    async def result(self) -> ComputerResult:
        """How it went. Never raises."""
        try:
            return await asyncio.wait_for(self.outcome, _SECONDS)
        except asyncio.TimeoutError:
            logger.warning("The computer did not answer to %s", self.action)
            return ComputerResult(id=self.id, ok=False, text="It did not answer.")
        finally:
            _waiting.pop(self.id, None)


class ComputerResult(BaseModel):
    id: str
    ok: bool
    text: str = Field(default="", max_length=500)
    # Only for what it was asked to look at; neither is kept.
    picture: str = Field(default="", max_length=6_000_000)
    screen: Optional[Dict[str, Any]] = None
    # True when the user took over, so that nothing more may be done.
    stop: bool = False


_waiting: Dict[str, ComputerRequest] = {}


@computer_router.post("/result")
async def computer_result(result: ComputerResult) -> Dict[str, bool]:
    """The page tells how a request went."""
    request = _waiting.pop(result.id, None)
    if request is None or request.outcome.done():
        raise HTTPException(status_code=404, detail="Nobody waits for this")
    request.outcome.set_result(result)
    return {"ok": True}
