"""Hard questions use the user's Claude plan, within limits."""

import asyncio
import json
import sys
import time
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.server import claude_plan, cloud_router, routes
from openjarvis.server.apps_router import apps_router
from openjarvis.server.think import needs_internet

NOW = datetime(2027, 1, 1, 12)
HARD = "Explain why the sky is blue"

# Plays the Claude Code program: notes how it was started, then plays a script.
FAKE = """#!{python}
import json, os, sys, time
here = {here!r}
if sys.argv[1:] == ["auth", "status"]:
    who = here + "/signed-in"
    is_in = os.path.exists(who)
    email = open(who).read() if is_in else None
    print(json.dumps({{"loggedIn": is_in, "email": email}}))
    sys.exit()
if sys.argv[1:] == ["auth", "logout"]:
    os.remove(here + "/signed-in")
    sys.exit()
with open(here + "/calls", "a") as f:
    call = {{"args": sys.argv[1:], "env": dict(os.environ), "text": sys.stdin.read()}}
    f.write(json.dumps(call) + "\\n")
for line in open(here + "/script"):
    if line.startswith("sleep"):
        time.sleep(float(line.split()[1]))
    else:
        print(line, end="", flush=True)
"""


def _word(text):
    delta = {"type": "text_delta", "text": text}
    return {"type": "stream_event", "event": {"delta": delta}}


DONE = {"type": "result", "subtype": "success", "is_error": False}


def _plan(week=0.1, session=0.1, **more):
    resets = time.time() + 3600
    windows = {
        "seven_day": {"utilization": week, "resetsAt": resets},
        "five_hour": {"utilization": session, "resetsAt": resets},
    }
    info = {"status": "allowed", "unifiedWindows": windows, **more}
    return {"type": "rate_limit_event", "rate_limit_info": info}


@pytest.fixture
def claude(monkeypatch, tmp_path):
    """Ask Jarvis with a pretend Claude Code and a pretend Groq."""
    binary = tmp_path / "claude-program"
    binary.write_text(FAKE.format(python=sys.executable, here=str(tmp_path)))
    binary.chmod(0o755)
    (tmp_path / "signed-in").touch()
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-be-used")
    monkeypatch.setenv("GROQ_API_KEY", "k")
    monkeypatch.setattr(claude_plan, "program", lambda: str(binary))
    monkeypatch.setattr(claude_plan, "_signed_in", (False, 0.0))
    monkeypatch.setattr(claude_plan, "_paused_until", 0.0)

    async def groq(*args, **kwargs):
        yield "groq answer"

    monkeypatch.setattr(cloud_router, "stream_cloud", groq)

    class Engine:
        engine_id = "ollama"

        def list_models(self):
            return ["small"]

    app = FastAPI()
    app.state.engine, app.state.model = Engine(), "small"
    app.include_router(routes.router)
    app.include_router(apps_router)
    client = TestClient(app)

    class Ask:
        folder = tmp_path
        web = client

        def __call__(self, *script, text=HARD, spoken=False, before=()):
            lines = [x if isinstance(x, str) else json.dumps(x) for x in script]
            (tmp_path / "script").write_text("\n".join(lines) + "\n")
            body = {
                "model": cloud_router.GROQ_MODEL,
                "stream": True,
                "spoken": spoken,
                "messages": [*before, {"role": "user", "content": text}],
            }
            sent = client.post("/v1/chat/completions", json=body).text
            chunks = [
                json.loads(x[6:]) for x in sent.splitlines() if x[:7] == "data: {"
            ]
            self.engine = chunks[-1].get("telemetry", {}).get("engine")
            parts = [c["choices"][0]["delta"].get("content") or "" for c in chunks]
            return "".join(parts)

        @property
        def calls(self):
            file = tmp_path / "calls"
            lines = file.read_text().splitlines() if file.exists() else []
            return [json.loads(x) for x in lines]

        def status(self):
            return client.get("/v1/apps/claude").json()

    return Ask()


def test_hard_question_goes_to_claude(claude):
    answer = claude(_word("Blue light "), _plan(0.25), _word("scatters."), DONE)
    assert answer == "Blue light scatters." and claude.engine == "claude"
    (call,) = claude.calls
    assert call["text"] == HARD
    assert call["args"][call["args"].index("--tools") + 1] == ""
    assert "ANTHROPIC_API_KEY" not in call["env"] and "GROQ_API_KEY" not in call["env"]
    status = claude.status()
    assert status["signed_in"] and status["used_today"] == 1
    assert status["week_percent"] == 25 and status["limit"] == ""


def test_easy_and_fresh_questions_stay_with_groq(claude):
    for text in ("Who wrote Hamlet?", "Should I take an umbrella tomorrow?"):
        assert claude(_word("no"), DONE, text=text) == "groq answer"
    assert claude.calls == []
    assert needs_internet("What is the latest news?") and not needs_internet(HARD)


def test_earlier_conversation_is_sent(claude):
    before = [
        {"role": "user", "content": "I like tea"},
        {"role": "assistant", "content": "Noted"},
    ]
    claude(_word("Yes."), DONE, before=before)
    text = claude.calls[0]["text"]
    assert "User: I like tea\n\nYou: Noted" in text and text.endswith(HARD)


@pytest.mark.parametrize("pieces", [["LOOK_UP"], ["LOOK", "_UP"], [" LOOK_", "UP\n"]])
def test_claude_hands_over_what_he_cannot_do(claude, pieces):
    assert claude(*map(_word, pieces), DONE) == "groq answer"
    assert not claude.status()["paused"]


def test_short_answer_is_not_taken_for_a_hand_over(claude):
    assert claude(_word("L"), DONE) == "L"


@pytest.mark.parametrize(
    "script",
    [
        [{**DONE, "is_error": True, "result": "Not logged in"}],
        [DONE],
        ["not json"],
    ],
)
def test_groq_answers_when_claude_cannot(claude, script):
    assert claude(*script) == "groq answer" and claude.engine != "claude"
    # And the next question does not wait for the same problem.
    assert claude(*script) == "groq answer" and len(claude.calls) == 1


def test_groq_answers_when_claude_is_slow(claude, monkeypatch):
    monkeypatch.setattr(claude_plan, "SPOKEN_START_SECONDS", 0.5)
    monkeypatch.setattr(routes, "_SILENT_THINK_SECONDS", 0.1)
    started = time.monotonic()
    answer = claude("sleep 20", _word("late"), DONE, spoken=True)
    assert answer == "Let me think. groq answer"
    assert time.monotonic() - started < 10


def test_says_so_when_claude_breaks_off(claude):
    assert claude(_word("It is")) == "It is" + claude_plan.CUT_OFF


def test_not_signed_in_or_not_installed(claude, monkeypatch):
    (claude.folder / "signed-in").unlink()
    assert claude(_word("no"), DONE) == "groq answer" and claude.calls == []
    assert claude.status()["installed"] and not claude.status()["signed_in"]
    # Settings looks afresh, and from then on he uses it.
    (claude.folder / "signed-in").touch()
    assert claude.status()["signed_in"]
    assert claude(_word("yes"), DONE) == "yes"
    monkeypatch.setattr(claude_plan, "program", lambda: None)
    assert claude(_word("no"), DONE) == "groq answer"
    assert not claude.status()["installed"]


def test_daily_limit(claude, monkeypatch):
    monkeypatch.setattr(claude_plan, "DAILY_LIMIT", 2)
    answers = [claude(_word("yes"), DONE) for _ in range(3)]
    assert answers == ["yes", "yes", "groq answer"]
    assert claude.status()["limit"] == "day"


@pytest.mark.parametrize(
    "plan, limit",
    [
        (_plan(week=0.7), "week"),
        (_plan(session=0.8), "session"),
        (_plan(status="rejected"), "plan"),
        (_plan(isUsingOverage=True), "plan"),
    ],
)
def test_leaves_the_rest_of_the_plan_to_the_user(claude, plan, limit):
    assert claude(plan, _word("yes"), DONE) == "yes"
    assert claude(_word("no"), DONE) == "groq answer"
    assert claude.status()["limit"] == limit


def test_limits_end(tmp_path):
    usage = claude_plan.Usage(tmp_path / "usage.json")
    for _ in range(claude_plan.DAILY_LIMIT):
        assert usage.take(NOW)
    assert not usage.take(NOW) and usage.take(NOW + timedelta(days=1))
    past = {"utilization": 0.9, "resetsAt": time.time() - 1}
    usage.heard({"unifiedWindows": {"seven_day": past}})
    assert usage.week() is None and usage.limit(NOW + timedelta(days=1)) == ""
    usage.heard({"unifiedWindows": {"seven_day": None}})  # Sometimes missing.


def test_damaged_count_means_no_claude(tmp_path):
    (tmp_path / "usage.json").write_text("{")
    assert not claude_plan.Usage(tmp_path / "usage.json").take(datetime.now())


def _step(ask, *script):
    """One step on the screen, asked of the pretend Claude Code."""
    lines = [x if isinstance(x, str) else json.dumps(x) for x in script]
    (ask.folder / "script").write_text("\n".join(lines) + "\n")
    return asyncio.run(claude_plan.step("the rules", "the window", datetime.now()))


def test_a_step_on_the_screen(claude):
    assert _step(claude, _plan(), _word('{"do": '), _word('"back"}'), DONE)
    (call,) = claude.calls
    assert call["text"] == "the window" and "--system-prompt=the rules" in call["args"]
    assert "ANTHROPIC_API_KEY" not in call["env"]
    now = datetime.now()
    assert claude_plan.usage.today(now, "steps") == 1
    assert claude_plan.usage.today(now) == 0


def test_steps_have_their_own_daily_limit(claude, monkeypatch):
    monkeypatch.setattr(claude_plan, "DAILY_STEPS", 2)
    answers = [_step(claude, _word("x"), DONE) for _ in range(3)]
    assert answers == ["x", "x", None]
    assert not claude_plan.usage.limit(datetime.now())


def test_a_new_day_starts_both_counts_again(tmp_path):
    usage = claude_plan.Usage(tmp_path / "usage.json")
    usage.take(NOW)
    usage.take(NOW, "steps")
    later = NOW + timedelta(days=1)
    usage.take(later)
    assert (usage.today(later), usage.today(later, "steps")) == (1, 0)


def test_no_steps_when_the_week_is_full(claude):
    assert _step(claude, _plan(week=0.71), _word("x"), DONE) == "x"
    assert _step(claude, _word("x"), DONE) is None


def test_a_slow_step_goes_to_the_free_brain(claude, monkeypatch):
    monkeypatch.setattr(claude_plan, "_STEP_SECONDS", 0.3)
    assert _step(claude, "sleep 5", _word("x"), DONE) is None
    assert _step(claude, _word("x"), DONE) is None  # Not waited for again.
    assert len(claude.calls) == 1


def test_shows_the_account_and_signs_out(claude):
    (claude.folder / "signed-in").write_text("friend@example.com")
    assert claude.web.get("/v1/apps/claude").json()["account"] == "friend@example.com"
    assert claude.web.delete("/v1/apps/claude").json() == {"signed_in": False}
    status = claude.web.get("/v1/apps/claude").json()
    assert not status["signed_in"] and status["account"] == ""


def test_another_account_has_its_own_week(claude):
    who = claude.folder / "signed-in"
    who.write_text("friend@example.com")
    claude.web.get("/v1/apps/claude")
    _step(claude, _plan(week=0.9), _word("x"), DONE)
    assert claude.web.get("/v1/apps/claude").json()["limit"] == "week"
    who.write_text("me@example.com")
    status = claude.web.get("/v1/apps/claude").json()
    assert (status["limit"], status["week_percent"]) == ("", None)
    assert status["steps_today"] == 1
