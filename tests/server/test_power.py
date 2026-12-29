"""Jarvis turns his codespace off when nobody uses him."""

from __future__ import annotations

import fcntl
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.server import power as module


@pytest.fixture
def jarvis(tmp_path, monkeypatch):
    """A codespace with a clock to turn and a GitHub that keeps the requests."""
    state = SimpleNamespace(now=1000.0, asked=[], accepts={"own"}, home=tmp_path)
    monkeypatch.setenv("CODESPACE_NAME", "my-space")
    monkeypatch.setenv("GITHUB_TOKEN", "own")
    monkeypatch.delenv("JARVIS_POWER_KEY", raising=False)
    monkeypatch.setattr(module, "get_config_dir", lambda: tmp_path)
    monkeypatch.setattr(module.time, "monotonic", lambda: state.now)

    def post(url, headers, timeout):
        key = headers["Authorization"].removeprefix("Bearer ")
        state.asked.append((url, key))
        return httpx.Response(200 if key in state.accepts else 403)

    monkeypatch.setattr(module.httpx, "post", post)
    state.power = module.Power()
    monkeypatch.setattr(module, "power", state.power)

    app = FastAPI()
    app.include_router(module.power_router)
    app.add_middleware(module.UseMiddleware)

    @app.post("/v1/chat/completions")
    @app.post("/v1/speech/transcribe")
    @app.get("/")
    @app.get("/health")
    def answer():
        return {"answering": state.power.answering}

    state.client = TestClient(app)
    return state


def test_turns_off_only_after_the_quiet_time(jarvis):
    jarvis.now += module.QUIET_SECONDS - 1
    jarvis.power.check()
    assert jarvis.asked == []
    jarvis.now += 1
    jarvis.power.check()
    url = "https://api.github.com/user/codespaces/my-space/stop"
    assert jarvis.asked == [(url, "own")]
    jarvis.power.check()  # Not again right away.
    assert len(jarvis.asked) == 1


@pytest.mark.parametrize(
    ("method", "path", "headers", "counts"),
    [
        ("POST", "/v1/chat/completions", {}, True),
        ("GET", "/", {"Sec-Fetch-Mode": "navigate"}, True),
        ("GET", "/", {"Sec-Fetch-Mode": "cors"}, False),
        ("GET", "/health", {}, False),
        ("POST", "/v1/speech/transcribe", {}, False),
    ],
)
def test_what_counts_as_use(jarvis, method, path, headers, counts):
    jarvis.now += module.QUIET_SECONDS
    answer = jarvis.client.request(method, path, headers=headers)
    assert answer.json() == {"answering": int(counts)}
    assert jarvis.power.quiet() is not counts


def test_stays_on_during_a_long_answer_and_an_update(jarvis):
    jarvis.now += module.QUIET_SECONDS
    jarvis.power.answering = 1
    jarvis.power.check()
    jarvis.power.answering = 0
    with open(jarvis.home / "update.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        jarvis.power.check()
        assert jarvis.asked == []
    jarvis.power.check()
    assert len(jarvis.asked) == 1


def test_button_uses_the_key_first_and_says_when_refused(jarvis, monkeypatch):
    assert jarvis.client.post("/v1/power/off").json() == {"stopping": True}
    jarvis.accepts = set()
    assert jarvis.client.post("/v1/power/off").status_code == 502
    assert jarvis.client.get("/v1/power").json()["allowed"] is False
    monkeypatch.setenv("JARVIS_POWER_KEY", "mine")
    jarvis.accepts = {"mine"}
    jarvis.asked.clear()
    assert jarvis.client.post("/v1/power/off").status_code == 200
    assert [key for _, key in jarvis.asked] == ["mine"]


def test_nothing_outside_a_codespace(jarvis, monkeypatch):
    monkeypatch.delenv("CODESPACE_NAME")
    assert jarvis.client.get("/v1/power").json()["available"] is False
    assert jarvis.client.post("/v1/power/off").status_code == 404
