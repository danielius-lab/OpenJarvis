"""Reminders on the user's phone, and from there on their watch.

Jarvis is off most of the day, so he cannot send a reminder when it is due. He
hands it over right away to ntfy.sh, a free service that keeps it until then and
shows it through its phone app. A Garmin watch shows what the phone shows.
"""

from __future__ import annotations

import json
import logging
import re
import secrets
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Sequence

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from openjarvis.core.paths import get_config_dir

logger = logging.getLogger(__name__)

reminders_router = APIRouter(prefix="/v1/reminders", tags=["reminders"])

SERVICE = "https://ntfy.sh"
# ntfy.sh keeps a message for at most three days; stay a little below that.
_KEEPS_SECONDS = 3 * 86400 - 600
_SOONEST_SECONDS = 15
_CHECK_SECONDS = 60
_TIMEOUT = 5.0
_MAX_REMINDERS = 100
# Easy to type on a phone: nothing that looks like something else.
_LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"

SET, CANCEL = "set_reminder", "cancel_reminder"

REMINDER_TOOLS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": SET,
            "description": "Put one reminder on the user's phone and watch.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "What to do, in a few words: Call mum.",
                    },
                    "at": {
                        "type": "string",
                        "description": "The user's local time: 2027-01-31T18:00",
                    },
                },
                "required": ["text", "at"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": CANCEL,
            "description": (
                "Cancel one reminder, also when the user has done the task already. "
                "To move one, cancel it and set a new one."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "From the list."}
                },
                "required": ["id"],
            },
        },
    },
]

REMINDER_RULES = (
    "You can put reminders on the user's phone and watch with set_reminder; they "
    "also arrive while you are off. Use it when they ask to be reminded, and when "
    "they tell you a task of theirs with a time. Remind them at that time, or 30 "
    "minutes before something that starts then, such as a practice. When a task has "
    "no time, ask when to remind them. For several, make all the calls at once. "
    "Never say that a reminder is set or cancelled without calling the tool."
)
_NOT_CONNECTED = (
    "You cannot remind the user of anything yet. When they want that, say that they "
    "first have to connect their phone in Settings, under Reminders."
)
OFFLINE_REPLY = (
    "Sorry, I can't change your reminders just now, because my online brain did not "
    "answer. Please try again in a minute."
)

_ABOUT_REMINDERS = re.compile(
    r"\bremind (?:me|us)\b|\breminders?\b(?! e-?mails?\b)", re.I
)
_TASK_WITH_TIME = re.compile(
    r"\b(?:i have|i've got|i need|i must|i should|i'm going|i am going)\b"
    r".*\b(?:at|by|before)\s+(?:\d|noon|midnight)",
    re.I | re.S,
)
_QUESTION = re.compile(
    r"\W*(?:(?:hey|ok|so|and|jarvis)\W+)*(?:what|when|where|which|who|why|how|do|did"
    r"|does|is|are|am|will|can|could|should|have)\b",
    re.I,
)


def is_reminder(text: str) -> bool:
    """Whether *text* is about reminders, or a task that should get one."""
    text = text.replace("\u2019", "'")
    if _ABOUT_REMINDERS.search(text):
        return True
    return bool(_TASK_WITH_TIME.search(text)) and not _QUESTION.match(text)


def spoken_clock(at: datetime) -> str:
    """The time of day, as people say it: 5 PM or 5:30 PM."""
    clock = f"{at.hour % 12 or 12}{f':{at.minute:02d}' if at.minute else ''}"
    return clock + (" AM" if at.hour < 12 else " PM")


def spoken_time(at: datetime, now: datetime) -> str:
    """When that is, as people say it."""
    clock = spoken_clock(at)
    days = (at.date() - now.date()).days
    if days in (0, 1):
        return f"{'tomorrow' if days else 'today'} at {clock}"
    return f"on {at.strftime('%A')} {at.day} {at.strftime('%B')} at {clock}"


@dataclass(slots=True)
class Reminder:
    id: str
    text: str
    at: float
    sent: bool = False  # ntfy.sh has it and will show it.
    cancelled: bool = False  # Still to be taken back from ntfy.sh.


class Reminders:
    """The reminders that are still to come, kept in a file."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self._lock = threading.RLock()

    @property
    def path(self) -> Path:
        return self._path or get_config_dir() / "reminders.json"

    def _load(self) -> tuple[Dict[str, Any], List[Reminder]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data, [Reminder(**row) for row in data.pop("reminders")]
        except FileNotFoundError:
            pass
        except (ValueError, KeyError, TypeError):
            logger.warning("Could not read the reminders", exc_info=True)
        return {"code": "", "on": False}, []

    def _save(self, data: Dict[str, Any], rows: Sequence[Reminder]) -> None:
        part = self.path.with_suffix(".part")
        part.parent.mkdir(parents=True, exist_ok=True)
        part.touch(mode=0o600)
        content = {**data, "reminders": [asdict(row) for row in rows]}
        part.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
        part.replace(self.path)

    @property
    def on(self) -> bool:
        """Whether the user connected their phone."""
        return bool(self._load()[0]["on"])

    @property
    def code(self) -> str:
        """The name to follow in the phone app. Whoever knows it can read along."""
        with self._lock:
            data, rows = self._load()
            if not data["code"]:
                parts = (
                    "".join(secrets.choice(_LETTERS) for _ in "1234") for _ in "123"
                )
                data["code"] = "-".join(["jarvis", *parts])
                self._save(data, rows)
            return data["code"]

    def upcoming(self) -> List[Reminder]:
        """What is still to come, soonest first."""
        rows = [r for r in self._load()[1] if not r.cancelled and r.at > time.time()]
        return sorted(rows, key=lambda r: r.at)

    # -- ntfy.sh ------------------------------------------------------------

    def _post(self, **message: Any) -> bool:
        try:
            answer = httpx.post(
                SERVICE, json={"topic": self.code, **message}, timeout=_TIMEOUT
            )
            answer.raise_for_status()
        except httpx.HTTPError as exc:
            logger.warning("ntfy.sh did not take a reminder (%s)", type(exc).__name__)
            return False
        return True

    def _take_back(self, reminder: Reminder) -> bool:
        try:
            answer = httpx.delete(
                f"{SERVICE}/{self.code}/{reminder.id}", timeout=_TIMEOUT
            )
            answer.raise_for_status()
        except httpx.HTTPError as exc:
            logger.warning("ntfy.sh kept a reminder (%s)", type(exc).__name__)
            return False
        return True

    def hand_over(self) -> None:
        """Bring ntfy.sh up to date; what fails is tried again later."""
        with self._lock:
            data, rows = self._load()
            now = time.time()
            keep = []
            changed = False
            for row in rows:
                if row.at <= now or (
                    row.cancelled and (not row.sent or self._take_back(row))
                ):
                    changed = True
                    continue
                left = row.at - now
                if not row.sent and not row.cancelled and left < _KEEPS_SECONDS:
                    row.sent = self._post(
                        title=row.text,
                        message="Reminder from Jarvis",
                        # Below ntfy's own minimum of 10 seconds it refuses.
                        delay=str(int(max(row.at, now + 12))),
                        sequence_id=row.id,
                    )
                    changed = changed or row.sent
                keep.append(row)
            if changed:
                self._save(data, keep)

    # -- changes ------------------------------------------------------------

    def connect(self) -> bool:
        """Send a first message to the phone; whether ntfy.sh took it."""
        with self._lock:
            sent = self._post(
                title="Jarvis is connected",
                message="Your reminders will arrive like this.",
            )
            if sent:
                data, rows = self._load()
                self._save({**data, "on": True}, rows)
            return sent

    def disconnect(self) -> bool:
        """Take everything back and forget the code; False if that did not work."""
        with self._lock:
            data, rows = self._load()
            for row in rows:
                row.cancelled = True
            self._save(data, rows)
            self.hand_over()
            if self._load()[1]:
                return False
            self.path.unlink(missing_ok=True)
            return True

    def add(self, text: str, at: float) -> Reminder:
        """Raises ValueError with the reason when it is not possible."""
        text = " ".join(text.split())[:100]
        if not text:
            raise ValueError("The reminder has no text.")
        if at - time.time() < _SOONEST_SECONDS:
            raise ValueError("That time has already passed.")
        with self._lock:
            data, rows = self._load()
            if not data["on"]:
                raise ValueError("The phone is not connected yet.")
            for row in rows:
                same = row.text.lower() == text.lower() and row.at == at
                if same and not row.cancelled:
                    return row
            if len(rows) >= _MAX_REMINDERS:
                raise ValueError("There are too many reminders already.")
            new = Reminder(id=secrets.token_hex(4), text=text, at=at)
            self._save(data, [*rows, new])
            self.hand_over()
            return next((r for r in self._load()[1] if r.id == new.id), new)

    def cancel(self, reminder_id: str) -> Reminder | None:
        """The cancelled reminder; still ``sent`` if ntfy.sh could not be reached."""
        with self._lock:
            data, rows = self._load()
            found = next((r for r in rows if r.id == reminder_id), None)
            if found is None:
                return None
            found.cancelled = True
            self._save(data, rows)
            self.hand_over()
            if all(row.id != reminder_id for row in self._load()[1]):
                found.sent = False
            return found


reminders = Reminders()


def reminder_rules(now: datetime) -> str:
    """What the online model has to know about reminders."""
    if not reminders.on:
        return _NOT_CONNECTED
    lines = [
        f"- id {r.id}: {r.text}, "
        f"{spoken_time(datetime.fromtimestamp(r.at, now.tzinfo), now)}"
        for r in reminders.upcoming()[:20]
    ]
    listed = "\n".join(lines) or "none"
    # Some spoken questions leave the clock out, but "at six" needs it.
    clock = now.strftime("%A %Y-%m-%d %H:%M")
    return f"{REMINDER_RULES} It is now {clock}. Reminders set so far:\n{listed}"


def use_tool(name: str, arguments: str, now: datetime) -> tuple[bool, str]:
    """Do what the model asked for: whether it worked, and what to tell the user."""
    try:
        values = json.loads(arguments or "{}")
        if name == CANCEL:
            gone = reminders.cancel(str(values["id"]))
            if gone is None:
                return False, "There is no reminder with that id."
            if gone.sent:
                return False, (
                    f"The phone service did not answer, so the reminder {gone.text} "
                    "may still arrive. You keep trying."
                )
            return True, f"Reminder cancelled: {gone.text}."
        at = datetime.fromisoformat(str(values["at"]))
        if at.tzinfo is None:
            at = at.replace(tzinfo=now.tzinfo)
        at = at.astimezone(now.tzinfo)
        new = reminders.add(str(values["text"]), at.timestamp())
    except ValueError as exc:
        return False, f"No reminder was set: {exc}"
    except (KeyError, TypeError):
        return False, "No reminder was set: say what to do and when."
    when = spoken_time(at, now)
    if new.sent:
        return True, f"I'll remind you {when}: {new.text}."
    if at - now > timedelta(seconds=_KEEPS_SECONDS):
        return True, (
            f"I'll remind you {when}: {new.text}. Turn me on at least once in the "
            "three days before, because I can only send it to your phone then."
        )
    return False, (
        f"The reminder {new.text}, {when}, is saved, but the phone service did not "
        "answer. You keep trying while you are on. It will not arrive if that fails."
    )


def start_handing_over() -> None:
    """Keep ntfy.sh up to date while Jarvis is on."""

    def watch() -> None:
        while True:
            try:
                reminders.hand_over()
            except Exception:
                logger.exception("Could not hand over the reminders")
            time.sleep(_CHECK_SECONDS)

    threading.Thread(target=watch, name="jarvis-reminders", daemon=True).start()


# -- the page ---------------------------------------------------------------


class NewReminder(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    at: float = Field(gt=0, lt=1e11, allow_inf_nan=False)


@reminders_router.get("")
def show() -> Dict[str, Any]:
    """Whether the phone is connected, its code, and what is still to come."""
    return {
        "on": reminders.on,
        "code": reminders.code,
        "reminders": [
            {"id": r.id, "text": r.text, "at": r.at, "sent": r.sent}
            for r in reminders.upcoming()
        ],
    }


@reminders_router.post("")
def add(wanted: NewReminder) -> Dict[str, Any]:
    """Set a reminder by hand."""
    try:
        new = reminders.add(wanted.text, wanted.at)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"id": new.id, "sent": new.sent}


@reminders_router.post("/connect")
def connect() -> Dict[str, bool]:
    """Send a test message and turn reminders on."""
    if not reminders.connect():
        raise HTTPException(status_code=502, detail="ntfy.sh did not answer")
    return {"on": True}


@reminders_router.delete("")
def disconnect() -> Dict[str, bool]:
    """Turn reminders off and cancel all of them."""
    if not reminders.disconnect():
        raise HTTPException(status_code=502, detail="ntfy.sh did not answer")
    return {"on": False}


@reminders_router.delete("/{reminder_id}")
def cancel(reminder_id: str) -> Dict[str, bool]:
    gone = reminders.cancel(reminder_id)
    if gone is None:
        raise HTTPException(status_code=404, detail="There is no such reminder")
    return {"gone": not gone.sent}
