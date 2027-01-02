"""Tests for telling words for Jarvis from other voices."""

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.server import addressed, cloud_router


@pytest.fixture
def ask(monkeypatch, tmp_path):
    """Ask about some words while Groq gives the prepared *answers*."""
    monkeypatch.setattr(cloud_router, "_CLOUD_ENV_FILE", tmp_path / "none")
    monkeypatch.setattr(cloud_router, "_groq_resting", {})
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    app = FastAPI()
    app.include_router(addressed.addressed_router)
    client = TestClient(app)
    sent = []

    def run(*answers):
        left = list(answers)

        async def post(self, url, *, json, **_):
            sent.append(json)
            answer = left.pop(0)
            if isinstance(answer, Exception):
                raise answer
            request = httpx.Request("POST", url)
            if isinstance(answer, int):
                return httpx.Response(answer, request=request)
            body = {"choices": [{"message": {"content": answer}}]}
            return httpx.Response(200, json=body, request=request)

        monkeypatch.setattr(httpx.AsyncClient, "post", post)
        before = [{"role": "assistant", "content": "It is sunny, sir."}]
        response = client.post(
            "/v1/speech/for-jarvis", json={"text": "And tomorrow?", "before": before}
        )
        return response.json()["meant"]

    run.sent = sent
    return run


@pytest.mark.parametrize("answer,meant", [("yes", True), ("No.", False)])
def test_says_whether_the_words_are_for_him(ask, answer, meant):
    assert ask(answer) is meant
    asked = ask.sent[0]["messages"][1]["content"]
    assert asked == "Jarvis: It is sunny, sir.\n\nNewest words: And tomorrow?"


def test_asks_another_model_and_leaves_a_used_up_one_alone(ask):
    assert ask(429, "no") is False
    assert cloud_router._rest_left(addressed._MODELS[0]) > 0
    assert ask("yes") is True
    assert ask.sent[-1]["model"] == addressed._MODELS[1]


@pytest.mark.parametrize("answers", [(500, 500), ("maybe", "")])
def test_does_not_guess(ask, answers):
    assert ask(*answers) is None


def test_waits_for_nobody(ask):
    assert ask(httpx.ReadTimeout("slow"), httpx.ReadTimeout("slow")) is None


def test_needs_a_key(ask, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY")
    assert ask() is None
