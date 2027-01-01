"""Reminders are handed to the phone service at once, because Jarvis is mostly off."""

import json
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.connectors import live
from openjarvis.server import cloud_router, reminders, routes

NOW = datetime(2027, 1, 1, 6, 0, tzinfo=timezone(timedelta(hours=2)))


@pytest.fixture
def phone(monkeypatch, tmp_path):
    """A pretend ntfy.sh; ``phone.up`` tells whether it answers."""

    class Phone:
        up = True
        kept = {}
        shown = []

    service = Phone()
    service.kept, service.shown = {}, []
    now = [NOW.timestamp()]

    def handler(request):
        if not service.up:
            return httpx.Response(429)
        if request.method == "DELETE":
            service.kept.pop(request.url.path.split("/")[2], None)
        else:
            body = json.loads(request.content)
            if "delay" in body:
                service.kept[body["sequence_id"]] = body
            else:
                service.shown.append(body)
        return httpx.Response(200, json={})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(reminders.httpx, "post", client.post)
    monkeypatch.setattr(reminders.httpx, "delete", client.delete)
    monkeypatch.setattr(reminders.time, "time", lambda: now[0])
    monkeypatch.setattr(reminders.reminders, "_path", tmp_path / "reminders.json")
    service.pass_time = lambda seconds: now.__setitem__(0, now[0] + seconds)
    return service


def _set(text, at):
    return reminders.use_tool("set_reminder", json.dumps({"text": text, "at": at}), NOW)


def test_hands_over_at_the_right_time(phone):
    assert reminders.reminders.connect()
    told = _set("Call mum", "2027-01-01T18:00")
    assert told == (True, "I'll remind you today at 6 PM: Call mum.")
    (kept,) = phone.kept.values()
    assert kept["title"] == "Call mum"
    assert int(kept["delay"]) == int(NOW.timestamp()) + 12 * 3600
    assert kept["topic"] == phone.shown[0]["topic"] == reminders.reminders.code


def test_nothing_leaves_before_the_phone_is_connected(phone):
    assert _set("Call mum", "2027-01-01T18:00")[0] is False
    assert not phone.kept and not phone.shown
    assert "Settings" in reminders.reminder_rules(NOW)


@pytest.mark.parametrize("at", ["2027-01-01T05:00", "six", ""])
def test_refuses_a_time_that_makes_no_sense(phone, at):
    reminders.reminders.connect()
    assert _set("Run", at)[0] is False
    assert reminders.reminders.upcoming() == []


def test_a_far_reminder_waits_until_the_service_can_keep_it(phone):
    reminders.reminders.connect()
    worked, text = _set("Exam", "2027-01-08T09:30")
    assert worked and "on Friday 8 January at 9:30 AM" in text
    assert "Turn me on" in text and not phone.kept
    phone.pass_time(5 * 86400)
    reminders.reminders.hand_over()
    assert len(phone.kept) == 1


def test_tells_the_truth_and_tries_again_when_the_service_is_down(phone):
    reminders.reminders.connect()
    phone.up = False
    worked, text = _set("Run", "2027-01-01T18:00")
    assert not worked and "did not answer" in text
    phone.up = True
    reminders.reminders.hand_over()
    reminders.reminders.hand_over()
    (reminder,) = reminders.reminders.upcoming()
    assert list(phone.kept) == [reminder.id] and reminder.sent


def test_cancelling_takes_it_back_also_later(phone):
    reminders.reminders.connect()
    _set("Run", "2027-01-01T18:00")
    phone.up = False
    wanted = json.dumps({"id": reminders.reminders.upcoming()[0].id})
    assert reminders.use_tool("cancel_reminder", wanted, NOW)[0] is False
    assert reminders.reminders.upcoming() == [] and phone.kept
    phone.up = True
    reminders.reminders.hand_over()
    assert not phone.kept


def test_the_page(phone):
    app = FastAPI()
    app.include_router(reminders.reminders_router)
    page = TestClient(app)
    at = time.time() + 3600
    assert page.post("/v1/reminders", json={"text": "Run", "at": at}).status_code == 409
    assert page.post("/v1/reminders/connect").json() == {"on": True}
    new = page.post("/v1/reminders", json={"text": "Run", "at": at}).json()
    assert new["sent"] and page.get("/v1/reminders").json()["reminders"][0]["at"] == at
    assert page.delete(f"/v1/reminders/{new['id']}").json() == {"gone": True}
    assert page.delete(f"/v1/reminders/{new['id']}").status_code == 404
    page.post("/v1/reminders", json={"text": "Run", "at": at})
    code = reminders.reminders.code
    assert page.delete("/v1/reminders").json() == {"on": False}
    assert not phone.kept and reminders.reminders.code != code


@pytest.mark.parametrize(
    ("text", "yes"),
    [
        ("Jarvis, remind me to check my email at 5", True),
        ("What are my reminders?", True),
        ("Today I have practice at 6 and a meeting at 8", True),
        ("Do I have a meeting at 5?", False),
        ("Any new reminder emails?", False),
        ("I have a dog", False),
    ],
)
def test_recognises_reminders(text, yes):
    assert reminders.is_reminder(text) is yes


@pytest.fixture
def talk(monkeypatch, tmp_path, phone):
    """Ask with a pretend Groq that gives *replies*; returns his words."""
    monkeypatch.setattr(cloud_router, "_CLOUD_ENV_FILE", tmp_path / "none")
    monkeypatch.setenv("GROQ_API_KEY", "k")
    monkeypatch.setattr(routes, "_local_now", lambda config: NOW)
    real = httpx.AsyncClient

    class Local:
        engine_id = "ollama"

        def list_models(self):
            return ["small"]

        async def stream(self, messages, **kwargs):
            yield "I will remind you!"

    def ask(text, *replies):
        replies = iter(replies)
        ask.sent = []

        def handler(request):
            ask.sent.append(json.loads(request.content))
            reply = next(replies)
            if isinstance(reply, int):
                return httpx.Response(reply, json={})
            line = json.dumps({"choices": [{"delta": reply}]})
            return httpx.Response(200, text=f"data: {line}\n\n")

        monkeypatch.setattr(
            cloud_router.httpx,
            "AsyncClient",
            lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
        )
        app = FastAPI()
        app.state.engine, app.state.model = Local(), "small"
        app.include_router(routes.router)
        body = {
            "model": cloud_router.GROQ_MODEL,
            "stream": True,
            "spoken": True,
            "messages": [{"role": "user", "content": text}],
        }
        answer = TestClient(app).post("/v1/chat/completions", json=body).text
        chunks = [json.loads(x[6:]) for x in answer.splitlines() if '"choices"' in x]
        return "".join(c["choices"][0]["delta"].get("content") or "" for c in chunks)

    return ask


def _calls(*wanted):
    return {
        "tool_calls": [
            {
                "index": i,
                "id": f"c{i}",
                "function": {"name": "set_reminder", "arguments": json.dumps(w)},
            }
            for i, w in enumerate(wanted)
        ]
    }


def test_sets_all_tasks_of_the_day_with_one_question(talk, phone):
    reminders.reminders.connect()
    words = talk(
        "Today I have practice at 6 PM, and remind me to email Tom at 8 PM",
        _calls(
            {"text": "Practice", "at": "2027-01-01T17:30"},
            {"text": "Email Tom", "at": "2027-01-01T20:00"},
        ),
    )
    assert words == (
        "I'll remind you today at 5:30 PM: Practice. "
        "I'll remind you today at 8 PM: Email Tom."
    )
    assert len(talk.sent) == 1 and len(phone.kept) == 2
    assert "Friday 2027-01-01 06:00" in talk.sent[0]["messages"][0]["content"]


def test_the_small_brain_does_not_promise_a_reminder(talk, phone):
    reminders.reminders.connect()
    assert talk("Remind me to run at 6", 401) == reminders.OFFLINE_REPLY


def test_a_reminder_that_was_set_is_told_when_the_brain_stops(talk, phone):
    reminders.reminders.connect()
    past = _calls(
        {"text": "Run", "at": "2027-01-01T18:00"},
        {"text": "Late", "at": "2026-01-01T18:00"},
    )
    words = talk("Remind me to run at 6", past, 401)
    assert words.startswith("I'll remind you today at 6 PM: Run. No reminder was set")


def test_asking_for_tasks_reaches_his_own_memory(talk, phone, monkeypatch):
    monkeypatch.setattr(live, "can_answer", lambda questions: False)
    assert talk("What tasks do I have?", {"content": "Two."}) == "Two."
