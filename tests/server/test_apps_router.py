"""Connecting apps from Settings, and using them in quick answers."""

from __future__ import annotations

import base64
import imaplib
import json
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.connectors import garmin, ical_link, live, oauth
from openjarvis.server import apps_router as module

NOW = datetime(2026, 12, 28, 9, 0, tzinfo=timezone.utc)
CLIENT = {"client_id": "abc.apps.googleusercontent.com", "client_secret": "shh"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(oauth, "_CONNECTORS_DIR", tmp_path)
    for name in ("CODESPACE_NAME", "OPENJARVIS_GOOGLE_CLIENT_ID"):
        monkeypatch.delenv(name, raising=False)
    app = FastAPI()
    app.include_router(module.apps_router)
    return TestClient(app, base_url="http://localhost:8000")


def _app(client, app_id, origin=""):
    apps = client.get("/v1/apps", params={"origin": origin}).json()["apps"]
    return next(a for a in apps if a["id"] == app_id)


def _sign_in(client, **token):
    client.post("/v1/apps/google/connect", json=CLIENT)
    url = client.get("/v1/apps/google/start").json()["url"]
    state = parse_qs(urlsplit(url).query)["state"][0]
    with respx.mock:
        respx.post("https://oauth2.googleapis.com/token").respond(
            json={"access_token": "at", "refresh_token": "rt", **token}
        )
        return client.get(
            "/v1/apps/google/callback", params={"code": "c", "state": state}
        )


def test_redirect_address_in_a_codespace(client, monkeypatch):
    """The server only sees localhost there, but Google needs the public address."""
    monkeypatch.setenv("CODESPACE_NAME", "happy-robot")
    public = "https://happy-robot-8000.app.github.dev"
    expected = f"{public}/v1/apps/google/callback"
    assert _app(client, "google", public)["redirect_uri"] == expected
    assert _app(client, "google", "https://evil.example")["redirect_uri"] == expected


def test_google_sign_in(client):
    assert not _app(client, "google")["ready"]
    assert client.get("/v1/apps/google/start").status_code == 400
    assert _sign_in(client).status_code == 200
    assert _app(client, "google")["connected"]
    saved = json.loads((oauth._CONNECTORS_DIR / "gmail.json").read_text())
    assert saved["refresh_token"] == "rt"

    client.delete("/v1/apps/google")
    google = _app(client, "google")
    assert google["ready"] and not google["connected"]
    client.delete("/v1/apps/google")
    assert not _app(client, "google")["ready"]


def test_google_callback_needs_a_started_sign_in(client):
    client.post("/v1/apps/google/connect", json=CLIENT)
    bad = client.get("/v1/apps/google/callback", params={"code": "c", "state": "x"})
    assert bad.status_code == 400
    assert not _app(client, "google")["connected"]


def test_google_sign_in_without_ticked_boxes(client):
    assert _sign_in(client, scope="openid").status_code == 400
    assert not _app(client, "google")["connected"]


def test_callback_passes_the_api_key_check():
    from openjarvis.server.auth_middleware import AuthMiddleware

    assert not AuthMiddleware._requires_auth("/v1/apps/google/callback")
    assert AuthMiddleware._requires_auth("/v1/apps/google/start")


def test_gmail_refuses_a_normal_password(client):
    reply = client.post(
        "/v1/apps/gmail/connect", json={"email": "a@b.c", "password": "hunter2"}
    )
    assert reply.status_code == 400
    assert "app password" in reply.json()["detail"]
    assert "hunter2" not in reply.text


class FakeImap:
    capabilities = ()

    def __init__(self, *args, **kwargs):
        pass

    def login(self, user, password):
        if password != "abcdefghijklmnop":
            raise imaplib.IMAP4.error("bad")
        return "OK", []

    def select(self, *args, **kwargs):
        return "OK", [b"1"]

    def response(self, name):
        return name, [b"7"]

    def uid(self, command, *args):
        if command == "SEARCH":
            return "OK", [b"1 2"]
        assert "PEEK" in args[-1]
        return "OK", [
            (
                b"1 (FLAGS (\\Seen) BODY[HEADER] {9}",
                b"From: Bob <b@x.y>\r\nSubject: Old\r\n"
                b"Date: Sun, 27 Dec 2026 08:00:00 +0000\r\n\r\n",
            ),
            b")",
            (
                b"2 (FLAGS () BODY[HEADER] {9}",
                b"From: Ann <a@x.y>\r\nSubject: =?utf-8?q?Caf=C3=A9?=\r\n"
                b"Date: Mon, 28 Dec 2026 08:00:00 +0000\r\n\r\n",
            ),
            b")",
        ]

    def close(self):
        pass

    def logout(self):
        pass


def test_gmail_app_password(client, monkeypatch):
    monkeypatch.setattr(imaplib, "IMAP4_SSL", FakeImap)
    wrong = {"email": "a@gmail.com", "password": "x" * 16}
    reply = client.post("/v1/apps/gmail/connect", json=wrong)
    assert reply.status_code == 400 and "refused" in reply.json()["detail"]

    right = {"email": "a@gmail.com", "password": "abcd efgh ijkl mnop"}
    assert client.post("/v1/apps/gmail/connect", json=right).status_code == 200
    assert _app(client, "gmail")["connected"]
    assert client.post("/v1/apps/gmail/test").json() == {"works": True}

    facts = live.live_facts(["Do I have new emails?"], NOW)
    assert "Monday 28 December, 08:00, unread, from Ann: Café" in facts
    assert facts.index("Ann") < facts.index("Bob")


@respx.mock
def test_weather_needs_only_a_city(client):
    respx.get("https://geocoding-api.open-meteo.com/v1/search").respond(
        json={
            "results": [
                {"name": "Oslo", "country": "Norway", "latitude": 1, "longitude": 2}
            ]
        }
    )
    respx.get("https://api.open-meteo.com/v1/forecast").respond(
        json={
            "current": {"temperature_2m": -3.6, "weather_code": 71},
            "daily": {
                "time": ["2026-12-28"],
                "weather_code": [3],
                "temperature_2m_max": [1.2],
                "temperature_2m_min": [-6.1],
                "precipitation_probability_max": [None],
            },
        }
    )
    reply = client.post("/v1/apps/weather/connect", json={"location": "oslo"})
    assert reply.status_code == 200
    facts = live.live_facts(["Will it snow tomorrow?"], NOW)
    assert "Now in Oslo, Norway: -4 degrees Celsius, light snow" in facts


@respx.mock
def test_weather_in_any_city(client):
    """A named city wins over the saved one, and needs nothing saved at all."""

    def find(request):
        name = request.url.params["name"]
        known = {"London": ("United Kingdom", 51.5), "Paris": ("France", 48.9)}
        if name not in known:
            return httpx.Response(200, json={})
        country, latitude = known[name]
        place = {"name": name, "country": country, "latitude": latitude}
        return httpx.Response(200, json={"results": [{**place, "longitude": 0}]})

    respx.get("https://geocoding-api.open-meteo.com/v1/search").mock(side_effect=find)
    forecast = respx.get("https://api.open-meteo.com/v1/forecast").respond(
        json={
            "current": {"temperature_2m": 8, "weather_code": 61},
            "daily": {
                "time": [],
                "weather_code": [],
                "temperature_2m_max": [],
                "temperature_2m_min": [],
                "precipitation_probability_max": [],
            },
        }
    )
    oauth.save_tokens(
        live.saved_file("weather_place"),
        {"name": "Vilnius, Lithuania", "latitude": 54.7, "longitude": 25.3},
    )
    asked = ["Tell me the weather forecast in London."]
    assert "Now in London, United Kingdom" in live.live_facts(asked, NOW)
    assert "51.5" in str(forecast.calls.last.request.url)
    asked.append("And tomorrow?")
    assert "Now in London" in live.live_facts(asked, NOW)
    asked.append("What about Paris France?")
    assert "Now in Paris" in live.live_facts(asked, NOW)
    assert "Now in Vilnius" in live.live_facts(["Will it rain today?"], NOW)
    lost = live.live_facts(["Weather in Qwertyville?"], NOW)
    assert "No place called Qwertyville was found" in lost


@respx.mock
def test_biggest_place_and_whether_it_is_sure():
    def found(*places):
        respx.get("https://geocoding-api.open-meteo.com/v1/search").respond(
            json={
                "results": [
                    {
                        "name": n,
                        "country": c,
                        "population": p,
                        "latitude": 1,
                        "longitude": 1,
                    }
                    for n, c, p in places
                ]
            }
        )

    found(("London", "Canada", 400_000), ("London", "United Kingdom", 8_900_000))
    place = live.find_place("London")
    assert (place["name"], place["sure"]) == ("London, United Kingdom", True)
    found(("Florida", "Colombia", 58_000), ("Florida", "Uruguay", 32_000))
    assert not live.find_place("Florida")["sure"]
    found(("Nida", "Lithuania", 1_500), ("Nidadavole", "India", 43_000))
    place = live.find_place("Nida")
    assert (place["name"], place["sure"]) == ("Nida, Lithuania", True)


@respx.mock
def test_second_weather_service():
    respx.get(url__startswith="https://geocoding-api.open-meteo.com/").respond(429)
    hour = {"chanceofrain": "70", "weatherDesc": [{"value": "Light rain "}]}
    respx.get("https://wttr.in/London").respond(
        json={
            "nearest_area": [
                {
                    "areaName": [{"value": "London"}],
                    "country": [{"value": "United Kingdom"}],
                }
            ],
            "current_condition": [{"temp_C": "8", "weatherDesc": [{"value": "Mist"}]}],
            "weather": [
                {
                    "date": "2026-12-28",
                    "mintempC": "4",
                    "maxtempC": "9",
                    "hourly": [hour],
                }
            ],
        }
    )
    assert live.read_weather(NOW, "London") == [
        "Now in London, United Kingdom: 8 degrees Celsius, mist",
        "Monday 28 December: light rain, 4 to 9 degrees, 70 percent chance of rain",
    ]


@pytest.mark.parametrize(
    "question, place",
    [
        ("What's the weather of Vilnius?", "Vilnius"),
        ("Weather forecast in London tomorrow", "London"),
        ("what's the weather in new york today", "new york"),
        ("London weather", "London"),
        ("How is the weather in London's center", "London"),
        ("Will it rain in Los Angeles this week?", "Los Angeles"),
        ("What's the weather like in the morning?", ""),
        ("What's the weather for tomorrow?", ""),
        ("What's the weather forecast for Monday?", ""),
        ("Jarvis, weather please", ""),
        ("Do I need an umbrella today?", ""),
        ("What is the weather forecast in fucking Florida?", "Florida"),
        ("Weather in Paris, Texas?", "Paris, Texas"),
        ("Weather in London, please", "London"),
    ],
)
def test_place_in(question, place):
    assert live.place_in([question]) == place


@respx.mock
def test_calendar_facts(client):
    _sign_in(client)
    base = "https://www.googleapis.com/calendar/v3"
    respx.get(f"{base}/users/me/calendarList").respond(
        json={"items": [{"id": "a#b@group", "selected": True}, {"id": "off"}]}
    )
    events = respx.get(url__startswith=f"{base}/calendars/a%23b%40group/events")
    events.respond(
        json={
            "items": [
                {
                    "summary": "Over",
                    "start": {"dateTime": "2026-12-28T07:00:00Z"},
                    "end": {"dateTime": "2026-12-28T08:00:00Z"},
                },
                {
                    "summary": "Dentist",
                    "start": {"dateTime": "2026-12-28T14:00:00Z"},
                    "end": {"dateTime": "2026-12-28T15:00:00Z"},
                },
                {"summary": "Party", "start": {"date": "2026-12-29"}},
            ]
        }
    )
    facts = live.live_facts(["What's on my calendar?"], NOW)
    assert "Monday 28 December, 14:00 to 15:00: Dentist" in facts
    assert "Tuesday 29 December, all day: Party" in facts
    assert "Over" not in facts
    assert live.calendar_connected()
    assert [e.title for e in live.calendar_today(NOW)] == ["Dentist"]
    (party,) = live.calendar_today(NOW + timedelta(days=1))
    assert party.title == "Party"


@respx.mock
def test_a_failing_app_is_explained(client):
    _sign_in(client)
    respx.get(url__startswith="https://www.googleapis.com/").mock(
        return_value=httpx.Response(403)
    )
    facts = live.live_facts(["any meetings today?"], NOW)
    assert "could not be read, because access was refused" in facts


@pytest.mark.parametrize(
    "questions, topics",
    [
        (["What's on my calendar today?"], ["calendar"]),
        (["Do I have any new emails?"], ["mail"]),
        (["What's on my calendar today?", "And tomorrow?"], ["calendar"]),
        (["What is the weather like"], ["weather"]),
        (["What's the weather like?"], ["weather"]),
        (["What's on my calendar today?", "Thank you!"], []),
        (["What's the weather like?", "Tell me a joke"], []),
        (["What is the capital of Spain?"], []),
        (["What is an email?"], []),
        (["Weather forecast in London"], ["weather"]),
        (["Can you write an email to my boss?"], []),
        (["What was the war in 1944?"], []),
        (["What colors are in a rainbow?"], []),
        (["Who is Edward Snowden?"], []),
        (["What was the weather on D-Day?"], []),
        (["When is the next Champions League event?"], []),
        (["What events are on in London today?"], []),
        (["Weather in London", "And who is the president?"], []),
        (["How hot is it in Dubai?"], ["weather"]),
        (["Will it rain tomorrow?"], ["weather"]),
        (["Any events today?"], ["calendar"]),
        (["What tasks do I have?"], ["tasks"]),
        ([], []),
    ],
)
def test_topics(questions, topics):
    assert live.topics_for(questions) == topics


def test_not_connected_is_said(client):
    assert live.live_facts(["Read my emails"], NOW) == ""
    assert "cannot see your Gmail" in live.missing_app(["Read my emails"])
    assert "Which city" in live.missing_app(["What's the weather like?"])
    assert not live.missing_app(["I need to finish my tasks, any tips?"])
    assert live.live_facts(["Tell me a joke"], NOW) == ""
    assert not live.can_answer(["Read my emails"])


def test_connected_app_can_answer(client):
    _sign_in(client)
    assert live.can_answer(["Read my emails"])
    assert not live.can_answer(["Tell me a joke"])


def test_quick_answers_get_the_facts(client, monkeypatch):
    """A streamed answer without tools sees the app the question is about."""
    from openjarvis.server.app import create_app

    seen = []

    class Engine:
        engine_id = "mock"
        is_cloud = False

        def health(self):
            return True

        def list_models(self):
            return ["m"]

        async def stream(self, messages, **kwargs):
            seen.append(messages[-1].text)
            yield "ok"

    monkeypatch.setattr(
        live,
        "gmail_imap",
        lambda: type("Box", (), {"is_connected": lambda self: True})(),
    )
    monkeypatch.setattr(
        live, "read_imap_mail", lambda now, question="": ["from Ann: Hello"]
    )
    server = TestClient(create_app(Engine(), "m"))
    for text in ("Any new emails?", "Tell me a joke"):
        server.post(
            "/v1/chat/completions",
            json={
                "model": "m",
                "stream": True,
                "spoken": True,
                "messages": [{"role": "user", "content": text}],
            },
        )
    assert "from Ann: Hello" in seen[0]
    assert "Ann" not in seen[1]


LINK = "https://calendar.google.com/calendar/ical/me%40x.com/private-abc/basic.ics"
ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:1
DTSTART:20261228T140000Z
DTEND:20261228T150000Z
SUMMARY:Dentist\\, with a very long
  name
LOCATION:Main Street 1
BEGIN:VALARM
DESCRIPTION:alarm
END:VALARM
END:VEVENT
BEGIN:VEVENT
UID:2
DTSTART;TZID=Europe/Oslo:20260706T090000
DTEND;TZID=Europe/Oslo:20260706T093000
RRULE:FREQ=WEEKLY;UNTIL=20270201T080000Z;BYDAY=MO,WE,TH
EXDATE;TZID=Europe/Oslo:20261230T090000
SUMMARY:Standup
END:VEVENT
BEGIN:VEVENT
UID:2
RECURRENCE-ID;TZID=Europe/Oslo:20261231T090000
DTSTART;TZID=Europe/Oslo:20261231T110000
DTEND;TZID=Europe/Oslo:20261231T113000
SUMMARY:Standup moved
END:VEVENT
BEGIN:VEVENT
UID:3
DTSTART;VALUE=DATE:20000101
DTEND;VALUE=DATE:20000102
RRULE:FREQ=YEARLY
SUMMARY:Birthday
END:VEVENT
BEGIN:VEVENT
UID:4
DTSTART:20261229T100000Z
STATUS:CANCELLED
SUMMARY:Gone
END:VEVENT
BEGIN:VEVENT
UID:5
DTSTART:nonsense
SUMMARY:Broken
END:VEVENT
BEGIN:VEVENT
UID:6
DTSTART:20200101T100000Z
DTEND:20200101T110000Z
SUMMARY:Long ago
END:VEVENT
END:VCALENDAR
""".replace("\n", "\r\n")


@respx.mock
def test_calendar_with_one_pasted_link(client):
    ical_link._kept.clear()
    respx.get(LINK).respond(text=ICS)
    reply = client.post("/v1/apps/calendar/connect", json={"link": f" {LINK} "})
    assert reply.status_code == 200
    assert _app(client, "calendar")["connected"]
    assert client.post("/v1/apps/calendar/test").json() == {"works": True}

    here = NOW.astimezone(ZoneInfo("Europe/Oslo"))
    assert live.calendar_connected()
    assert [e.title for e in live.calendar_today(here)] == [
        "Dentist, with a very long name"
    ]
    birthday = live.calendar_today(here + timedelta(days=4))
    assert [e.title for e in birthday] == ["Birthday"]
    lines = live.read_calendar_link(here)
    assert lines == [
        "Monday 28 December, 15:00 to 16:00: Dentist, with a very long name "
        "at Main Street 1",
        "Thursday 31 December, 11:00 to 11:30: Standup moved",
        "Friday 01 January, all day: Birthday",
        "Monday 04 January, 09:00 to 09:30: Standup",
    ]
    client.delete("/v1/apps/calendar")
    assert not _app(client, "calendar")["connected"]


@pytest.mark.parametrize(
    "link, hint",
    [
        ("https://evil.example/calendar/ical/a/private-b/basic.ics", "not the right"),
        ("https://calendar.google.com/calendar/embed?src=me", "different Google link"),
        (LINK.replace("private-abc", "public"), "public address"),
        ("", "not the right link"),
    ],
)
def test_wrong_calendar_links_are_explained(client, link, hint):
    reply = client.post("/v1/apps/calendar/connect", json={"link": link})
    assert reply.status_code == 400
    assert hint in reply.json()["detail"]


@respx.mock
def test_calendar_link_google_does_not_know(client):
    ical_link._kept.clear()
    respx.get(LINK).respond(404)
    reply = client.post("/v1/apps/calendar/connect", json={"link": LINK})
    assert "Copy it again" in reply.json()["detail"]
    assert "private-abc" not in reply.text


GARMIN = "https://personal.connectapi.garmin.com"
GARMIN_TOKEN = f"{GARMIN}/personalapitoken-service/personal-api/personal-api-key/token"


@pytest.fixture
def garmin_data(client):
    """Made-up answers in the shape that Garmin uses."""
    with respx.mock(assert_all_called=False) as mock:
        mock.post(GARMIN_TOKEN, headers={"Authorization": "ApiKey good"}).respond(
            text="day.token"
        )
        mock.post(GARMIN_TOKEN).respond(401)
        mock.get(f"{GARMIN}/usersummary-service/v2/dailysummaries").respond(
            json={
                "data": [
                    {
                        "calendarDate": "2026-12-27",
                        "movement": {"steps": {"value": 9000, "goal": 7000}},
                        "heartRate": {"restingValue": 50},
                    },
                    {
                        "calendarDate": "2026-12-28",
                        "movement": {"steps": {"value": 1000, "goal": 7000}},
                        "heartRate": {"restingValue": 54, "minValue": None},
                        "stress": {"avgLevel": -1},
                        "bodyBattery": {"latestValue": 61},
                        "calories": {"activeValue": 320},
                    },
                ]
            }
        )
        mock.get(f"{GARMIN}/sleep-service/sleep/dailySleepSummariesByDate").respond(
            json=[
                {
                    "calendarDate": "2026-12-28",
                    "sleepTimeSeconds": 27000,
                    "sleepStartTimestampLocal": 1798413300000,
                    "sleepEndTimestampLocal": 1798441200000,
                    "deepSleepSeconds": 3600,
                    "sleepScores": {"overall": {"value": 82}},
                }
            ]
        )
        mock.get(url__startswith=f"{GARMIN}/hrv-service/").respond(204)
        mock.get(url__startswith=f"{GARMIN}/activitylist-service/").respond(
            json=[
                {
                    "startTimeLocal": "2026-12-27 18:00:00",
                    "activityName": "Evening practice",
                    "activityType": {"typeKey": "trail_running"},
                    "distance": 5230.0,
                    "duration": 1800.0,
                }
            ]
        )
        yield mock


def test_garmin(client, garmin_data):
    bad = client.post("/v1/apps/garmin/connect", json={"token": "secretbad"})
    assert bad.status_code == 400 and "secretbad" not in bad.text
    assert not _app(client, "garmin")["connected"]

    good = client.post("/v1/apps/garmin/connect", json={"token": " good\n"})
    assert good.status_code == 200
    assert _app(client, "garmin")["connected"]
    tested = client.post("/v1/apps/garmin/test").json()
    assert tested["works"]
    assert "1000 steps" in tested["seen"] and "slept 7 h 30 min" in tested["seen"]

    facts = live.live_facts(["How did I sleep last night?"], NOW)
    assert "Monday 28 December (today): 1000 steps (goal 7000)" in facts
    assert "Average of the last 7 days: 5000 steps, resting heart rate 52" in facts
    assert "slept 7 h 30 min, 23:15 to 07:00; score 82 of 100; deep 1 h 0 min" in facts
    assert "body battery latest 61" in facts
    assert 'trail running called "Evening practice"; 5.2 km, 30 min' in facts
    assert "stress" not in facts and "calories" not in facts
    assert "active value: 320" in live.live_facts(["My calories today?"], NOW)

    facts = live.live_facts(["How was my practice yesterday?"], NOW)
    assert facts.index("Evening practice") < facts.index("slept")

    client.delete("/v1/apps/garmin")
    assert not _app(client, "garmin")["connected"]


def test_garmin_partly_failing_and_expired(client, garmin_data):
    client.post("/v1/apps/garmin/connect", json={"token": "good"})
    garmin_data.get(f"{GARMIN}/sleep-service/sleep/dailySleepSummariesByDate").respond(
        500
    )
    facts = live.live_facts(["How many steps did I do?"], NOW)
    assert "1000 steps" in facts and "The sleep could not be read" in facts

    oauth.save_tokens(live.saved_file("garmin"), {"token": "old"})
    assert "key has expired" in live.live_facts(["How many steps today?"], NOW)
    assert "key has expired" in client.post("/v1/apps/garmin/test").json()["problem"]


def test_garmin_day_token_is_renewed(client, garmin_data):
    client.post("/v1/apps/garmin/connect", json={"token": "good"})
    garmin_data.get(f"{GARMIN}/usersummary-service/v2/dailysummaries").mock(
        side_effect=[httpx.Response(401), httpx.Response(200, json={"data": []})]
    )
    facts = live.live_facts(["How many steps today?"], NOW)
    assert "Nothing from today yet" in facts


@pytest.mark.parametrize(
    "question, asks",
    [
        ("How did I sleep?", True),
        ("What's my resting heart rate?", True),
        ("How many steps have I done today?", True),
        ("Should I train today?", True),
        ("What is my body battery?", True),
        ("What was my last run?", True),
        ("How was my practice?", True),
        ("Did I work out this week?", True),
        ("How am I doing today?", True),
        ("Synchronize Garmin", True),
        ("Is Garmin connected?", True),
        ("What workouts did I do this week?", True),
        ("What are the next steps?", False),
        ("How many people use Garmin?", False),
        ("What is a normal heart rate?", False),
        ("How do I run this program?", False),
        ("Can I go to sleep now?", False),
    ],
)
def test_garmin_topic(question, asks):
    assert ("garmin" in live.topics_for([question])) is asks


def test_garmin_not_connected(client):
    assert "cannot see your Garmin" in live.missing_app(["How did I sleep?"])
    assert not live.missing_app(["What can I do to improve my sleep?"])


@respx.mock
def test_last_night_is_only_the_night_of_today(client):
    garmin.forget_token()
    respx.post(url__startswith=garmin._BASE).respond(text="token")
    nights = respx.get(url__startswith=f"{garmin._BASE}/sleep-service").respond(
        json=[{"calendarDate": "2026-12-28", "sleepTimeSeconds": 25200}]
    )
    morning = datetime(2026, 12, 28, 8, tzinfo=timezone.utc)
    assert garmin.last_night("key", morning) == 25200
    nights.respond(json=[{"calendarDate": "2026-12-27", "sleepTimeSeconds": 25200}])
    assert garmin.last_night("key", morning) is None
    garmin.forget_token()


def test_garmin_keeps_its_token_when_the_cloud_is_refused(client, garmin_data):
    """Garmin gives no new token to some cloud computers, but the old one works."""
    day = base64.urlsafe_b64encode(
        json.dumps({"exp": time.time() + 3600}).encode()
    ).decode()
    sign_in = garmin_data.post(GARMIN_TOKEN, headers={"Authorization": "ApiKey good"})
    sign_in.respond(text=f"a.{day}.c")
    client.post("/v1/apps/garmin/connect", json={"token": "good"})
    sign_in.respond(500)
    assert client.post("/v1/apps/garmin/test").json()["works"]

    garmin.forget_token()
    problem = client.post("/v1/apps/garmin/test").json()["problem"]
    assert "error 500" in problem and "not the problem" in problem
    reply = client.post("/v1/apps/garmin/connect", json={"token": "good"})
    assert "Your key is not the problem" in reply.json()["detail"]


def test_garmin_without_any_data_is_not_called_working(client, garmin_data):
    client.post("/v1/apps/garmin/connect", json={"token": "good"})
    garmin_data.get(url__startswith=f"{GARMIN}/").respond(204)
    for path in (
        "usersummary-service/v2/dailysummaries",
        "sleep-service/sleep/dailySleepSummariesByDate",
    ):
        garmin_data.get(f"{GARMIN}/{path}").respond(204)
    garmin_data.get(url__startswith=f"{GARMIN}/activitylist-service/").respond(204)
    tested = client.post("/v1/apps/garmin/test").json()
    assert not tested["works"] and "sent no data" in tested["problem"]
