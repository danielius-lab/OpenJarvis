"""What Jarvis says by himself on the first clap of the day.

Put together here and not by a language model: it is there at once, costs
nothing, and cannot invent an appointment.
"""

from __future__ import annotations

import json
import logging
import time
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, List, Optional, Sequence

from fastapi import APIRouter, Request

from openjarvis.connectors import garmin, live
from openjarvis.core.paths import get_config_dir
from openjarvis.memory.palace import user_name
from openjarvis.memory.store import Fact
from openjarvis.server.reminders import Reminder, reminders, spoken_clock

logger = logging.getLogger(__name__)

greeting_router = APIRouter(prefix="/v1/greeting", tags=["greeting"])

# Somebody who is still up at two has not started a new day.
_DAY_STARTS = timedelta(hours=4)
_TIMEOUT = 8.0
_SHORT_NIGHT_SECONDS = 6 * 3600
# More than this is too much to listen to.
_MAX_NAMED = 3
_NUMBERS = ("no", "one", "two", "three", "four", "five", "six", "seven", "eight")


def _path() -> Path:
    return get_config_dir() / "greeted.json"


def _day(now: datetime) -> str:
    return (now - _DAY_STARTS).date().isoformat()


def is_due(now: datetime) -> bool:
    """Whether he has not greeted the user yet today."""
    try:
        greeted = json.loads(_path().read_text(encoding="utf-8"))["day"]
    except (OSError, ValueError, KeyError, TypeError):
        return True
    return greeted != _day(now)


def mark_greeted(now: datetime) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"day": _day(now)}), encoding="utf-8")


# -- the sentences ----------------------------------------------------------


def _clean(text: str) -> str:
    """Something short to say, that does not end its sentence too early."""
    return " ".join(text.split())[:80].strip(" .,;:!?")


def _listed(items: Sequence[str]) -> str:
    """A, B and C; after three only how many more there are."""
    named = list(items[:_MAX_NAMED])
    if len(items) > _MAX_NAMED:
        named.append(f"{len(items) - _MAX_NAMED} more")
    if len(named) == 1:
        return named[0]
    return f"{', '.join(named[:-1])}, and {named[-1]}"


def _hello(now: datetime, name: str) -> str:
    part = "evening"
    if 4 <= now.hour < 12:
        part = "morning"
    elif 12 <= now.hour < 18:
        part = "afternoon"
    return f"Good {part}, {name or 'sir'}."


def _sleep(seconds: float) -> str:
    hours, minutes = divmod(round(seconds / 60), 60)
    parts = [
        f"{count} {word}{'' if count == 1 else 's'}"
        for count, word in ((hours, "hour"), (minutes, "minute"))
        if count
    ]
    text = f"You slept {' and '.join(parts)}."
    if seconds < _SHORT_NIGHT_SECONDS:
        text += " That is a short night, so take it easy today."
    return text


def _calendar(events: Sequence[Any], now: datetime) -> str:
    if not events:
        rest = "today" if now.hour < 12 else "for the rest of today"
        return f"Nothing is on your calendar {rest}."
    items = []
    for event in events:
        title = _clean(event.title)
        if not isinstance(event.start, datetime):
            items.append(title)
        elif event.start > now:
            items.append(f"{title} at {spoken_clock(event.start)}")
        else:
            items.append(f"{title} right now")
    return f"On your calendar today: {_listed(items)}."


def _tasks(
    facts: Sequence[Fact],
    due: Sequence[Reminder],
    events: Sequence[Any],
    now: datetime,
) -> str:
    """Open tasks, first those with a reminder today. A reminder is one too."""
    taken = {_clean(event.title).lower() for event in events}
    items = {}
    for reminder in due:
        text = _clean(reminder.text)
        if text.lower() not in taken:
            at = datetime.fromtimestamp(reminder.at, now.tzinfo)
            items.setdefault(text.lower(), f"{text} at {spoken_clock(at)}")
    for fact in facts:
        if fact.group == "task" and not fact.done and fact.year <= now.year:
            text = _clean(fact.text)
            if text.lower() not in taken:
                items.setdefault(text.lower(), text)
    if not items:
        return ""
    count = len(items)
    number = _NUMBERS[count] if count < len(_NUMBERS) else str(count)
    what = "task is" if count == 1 else "tasks are"
    return (
        f"{number.capitalize()} {what} on your list: {_listed(list(items.values()))}."
    )


def _plan(facts: Sequence[Fact], now: datetime) -> str:
    """One plan, every day the next one."""
    plans = [
        fact
        for fact in facts
        if fact.group == "plan" and not fact.done and fact.year in (0, now.year)
    ]
    if not plans:
        return ""
    plan = plans[now.toordinal() % len(plans)]
    which = f"your plan for {plan.year}" if plan.year else "one of your plans"
    return f"And keep {which} in mind: {_clean(plan.text)}."


def compose(facts: Sequence[Fact], now: datetime) -> str:
    """The whole greeting; what is not connected is simply left out."""
    pool = ThreadPoolExecutor(2)
    try:
        night: Optional[Future] = None
        if key := live.garmin_key():
            night = pool.submit(garmin.last_night, key, now)
        calendar: Optional[Future] = None
        if live.calendar_connected():
            calendar = pool.submit(live.calendar_today, now)
        give_up = time.monotonic() + _TIMEOUT

        parts: List[str] = [_hello(now, user_name(facts))]

        def result(future: Future, name: str) -> Any:
            try:
                return future.result(timeout=max(0.0, give_up - time.monotonic()))
            except Exception as exc:  # noqa: BLE001 — greet without this part
                logger.warning("Greeting without %s: %s", name, type(exc).__name__)
                parts.append(f"I could not read {name}, because {live.explain(exc)}.")
                return None

        # None also while the watch has not sent the night yet.
        if night and (seconds := result(night, "your Garmin watch")):
            parts.append(_sleep(seconds))
        events: Sequence[Any] = []
        if calendar:
            found = result(calendar, "your calendar")
            if found is not None:
                events = found
                parts.append(_calendar(events, now))
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    today = [
        r
        for r in reminders.upcoming()
        if datetime.fromtimestamp(r.at, now.tzinfo).date() == now.date()
    ]
    parts += [_tasks(facts, today, events, now), _plan(facts, now)]
    parts.append("What shall we do first?")
    return " ".join(part for part in parts if part)


# -- the page ---------------------------------------------------------------


def _now(request: Request) -> datetime:
    from openjarvis.server.routes import _local_now

    return _local_now(getattr(request.app.state, "config", None))


@greeting_router.get("")
def show(request: Request) -> dict[str, str]:
    """What to say on a clap, or an empty text when he already greeted today."""
    now = _now(request)
    if not is_due(now):
        return {"text": ""}
    memory = getattr(request.app.state, "memory_service", None)
    facts = memory.list_facts() if memory is not None else []
    return {"text": compose([f for f in facts if f.trusted_for_recall], now)}


@greeting_router.post("/said")
def said(request: Request) -> dict[str, str]:
    """He really said it, so not again until tomorrow."""
    mark_greeted(_now(request))
    return {"status": "ok"}
