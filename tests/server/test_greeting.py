"""The first clap of the day gets a spoken summary, whatever is connected."""

from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.connectors import garmin, live
from openjarvis.connectors.ical_link import Event
from openjarvis.memory.store import Fact
from openjarvis.server import greeting
from openjarvis.server.reminders import Reminder

ZONE = timezone(timedelta(hours=2))
NOW = datetime(2027, 1, 1, 8, 0, tzinfo=ZONE)


def _at(hour, minute=0):
    return NOW.replace(hour=hour, minute=minute)


def _fact(text, kind="memory", **more):
    return Fact(text=text, source="t", created_at=1.0, kind=kind, **more)


@pytest.fixture
def day(monkeypatch, tmp_path):
    """Nothing connected; tests fill in what they need."""

    class Day:
        events = None
        night = None
        reminders = []

    def read(value):
        if isinstance(value, Exception):
            raise value
        return value

    it = Day()
    monkeypatch.setattr(greeting, "get_config_dir", lambda: tmp_path)
    monkeypatch.setattr(live, "garmin_key", lambda: "k" if it.night else "")
    monkeypatch.setattr(garmin, "last_night", lambda key, now: read(it.night))
    monkeypatch.setattr(live, "calendar_connected", lambda: it.events is not None)
    monkeypatch.setattr(live, "calendar_today", lambda now: read(it.events))
    monkeypatch.setattr(greeting.reminders, "upcoming", lambda: it.reminders)
    return it


def test_everything_connected(day):
    day.night = 7 * 3600 + 12 * 60
    day.events = [
        Event("New Year", "", date(2027, 1, 1), date(2027, 1, 2)),
        Event("Practice", "Gym", _at(17), _at(18, 30)),
    ]
    day.reminders = [
        Reminder("a", "Call mum", _at(18).timestamp()),
        Reminder("b", "practice", _at(16, 30).timestamp()),
        Reminder("c", "Later", (_at(9) + timedelta(days=1)).timestamp()),
    ]
    facts = [
        _fact("Name is Daniel"),
        _fact("Buy shoes.", "task"),
        _fact("Call mum", "task"),
        _fact("Old thing", "task", done=True),
        _fact("Something for later", "task", year=2028),
        # Plans are private: the user does not want them said out loud.
        _fact("Get a driving licence", "plan", year=2027),
    ]
    assert greeting.compose(facts, NOW) == (
        "Good morning, Daniel. You slept 7 hours and 12 minutes. "
        "On your calendar today: New Year, and Practice at 5 PM. "
        "Two tasks are on your list: Call mum at 6 PM, and Buy shoes. "
        "What shall we do first?"
    )


def test_nothing_connected(day):
    assert greeting.compose([], _at(20)) == "Good evening, sir. What shall we do first?"


def test_a_part_that_fails_is_named_and_the_rest_is_said(day):
    day.night = garmin.GarminKeyError()
    day.events = httpx.ConnectError("private address")
    text = greeting.compose([_fact("Buy shoes", "task")], NOW)
    assert "the Garmin key has expired" in text
    assert "could not read your calendar" in text and "private" not in text
    assert "Nothing is on your calendar" not in text
    assert "One task is on your list: Buy shoes." in text


def test_a_long_day_stays_short(day):
    day.events = [Event(f"Class {n}", "", _at(n), _at(n + 1)) for n in range(8, 13)]
    text = greeting.compose([], NOW)
    assert "Class 8 right now, Class 9 at 9 AM, Class 10 at 10 AM, and 2 more." in text


def test_a_short_night_and_a_free_day(day):
    day.night, day.events = 5 * 3600, []
    text = greeting.compose([], _at(13))
    assert "You slept 5 hours. That is a short night" in text
    assert "Nothing is on your calendar for the rest of today." in text


def test_once_a_day(day, monkeypatch):
    now = [_at(8)]
    monkeypatch.setattr(greeting, "_now", lambda request: now[0])
    app = FastAPI()
    app.include_router(greeting.greeting_router)
    client = TestClient(app)

    def text():
        return client.get("/v1/greeting").json()["text"]

    # Looking is not saying: the page may have been closed before he spoke.
    assert text() and text()
    client.post("/v1/greeting/said")
    assert text() == ""
    now[0] = _at(2) + timedelta(days=1)  # Still up.
    assert text() == ""
    now[0] = _at(7) + timedelta(days=1)
    assert text().startswith("Good morning")
