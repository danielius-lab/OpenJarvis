"""Tests for the online Groq model and its local fallback."""

import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.core.types import Message, Role
from openjarvis.server import cloud_router, routes

GROQ = cloud_router.GROQ_MODEL


class LocalEngine:
    engine_id = "ollama"

    def __init__(self):
        self.models_used = []

    def list_models(self):
        return ["qwen3.5:2b"]

    async def stream(self, messages, *, model, **kwargs):
        self.models_used.append(model)
        yield "local answer"


@pytest.fixture
def engine():
    return LocalEngine()


@pytest.fixture
def client(engine, monkeypatch, tmp_path):
    monkeypatch.setattr(cloud_router, "_CLOUD_ENV_FILE", tmp_path / "none")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    app = FastAPI()
    app.state.engine = engine
    app.state.model = "qwen3.5:2b"
    app.include_router(routes.router)
    return TestClient(app)


def ask(client, **extra):
    body = {
        "model": GROQ,
        "stream": True,
        "max_tokens": 4096,
        "messages": [{"role": "user", "content": "Hi"}],
        **extra,
    }
    text = client.post("/v1/chat/completions", json=body).text
    chunks = [json.loads(x[6:]) for x in text.splitlines() if x.startswith("data: {")]
    answer = "".join(c["choices"][0]["delta"].get("content") or "" for c in chunks)
    return answer, chunks[-1]["telemetry"]["engine"]


def test_model_is_offered_first_only_with_a_key(client, monkeypatch):
    def ids():
        return [m["id"] for m in client.get("/v1/models").json()["data"]]

    assert ids() == [GROQ, "qwen3.5:2b"]
    monkeypatch.delenv("GROQ_API_KEY")
    assert ids() == ["qwen3.5:2b"]


@pytest.mark.parametrize("spoken,limit", [(True, 512), (False, 2048)])
def test_answers_online_within_the_token_limit(
    client, engine, monkeypatch, spoken, limit
):
    seen = []

    async def online(model, messages, temperature, max_tokens, **_):
        seen.append((model, max_tokens))
        yield "online "
        yield "answer"

    monkeypatch.setattr(cloud_router, "stream_cloud", online)
    assert ask(client, spoken=spoken) == ("online answer", "cloud")
    assert seen == [(GROQ, limit)]
    assert engine.models_used == []


@pytest.mark.parametrize("failure", ["error", "empty", "slow"])
def test_local_model_answers_when_groq_does_not(client, engine, monkeypatch, failure):
    async def online(*args, **_):
        if failure == "error":
            raise httpx.ConnectError("limit reached")
        if failure == "slow":
            import asyncio

            await asyncio.sleep(5)
        for token in [] if failure == "empty" else ["late"]:
            yield token

    monkeypatch.setattr(routes, "_ONLINE_START_SECONDS", 0.05)
    monkeypatch.setattr(cloud_router, "stream_cloud", online)
    assert ask(client) == ("local answer", "ollama")
    assert engine.models_used == ["qwen3.5:2b"]


@pytest.mark.asyncio
async def test_request_sent_to_groq(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    sent = []

    def handler(request):
        sent.append(request)
        return httpx.Response(
            200, text='data: {"choices":[{"delta":{"content":"Yes."}}]}\n\n'
        )

    real = httpx.AsyncClient
    monkeypatch.setattr(
        cloud_router.httpx,
        "AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
    )
    messages = [Message(role=Role.USER, content="Hi")]
    tokens = [t async for t in cloud_router.stream_cloud(GROQ, messages)]

    assert tokens == ["Yes."]
    assert str(sent[0].url) == "https://api.groq.com/openai/v1/chat/completions"
    assert sent[0].headers["authorization"] == "Bearer test-key"
    body = json.loads(sent[0].content)
    assert (body["model"], body["reasoning_effort"]) == ("openai/gpt-oss-120b", "low")


@pytest.mark.parametrize("spoken", [True, False])
@pytest.mark.parametrize(
    "line",
    [
        "Wake up, daddy's home!",
        "wake up daddys home",
        "Hey Jarvis, wake up, that is home.",
        "Wake up. Daddy\u2019s home",
    ],
)
def test_movie_line_is_answered_without_any_model(
    client, engine, monkeypatch, line, spoken
):
    async def online(*args, **_):
        raise AssertionError("no model should be asked")
        yield

    monkeypatch.setattr(cloud_router, "stream_cloud", online)
    messages = [{"role": "user", "content": line}]
    assert ask(client, messages=messages, spoken=spoken)[0].startswith("Welcome home")
    assert engine.models_used == []


@pytest.mark.parametrize(
    "line",
    ["When is daddy's home game?", "How do I wake up my kids when we are at home?"],
)
def test_other_messages_about_home_reach_the_model(client, engine, line):
    messages = [{"role": "user", "content": line}]
    ask(client, model="qwen3.5:2b", messages=messages)
    assert engine.models_used == ["qwen3.5:2b"]
