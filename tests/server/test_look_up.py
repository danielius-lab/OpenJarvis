"""The online brain looks things up by itself when it needs to."""

import json

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.connectors import live
from openjarvis.server import cloud_router, look_up, routes


class Local:
    engine_id = "ollama"
    asked = None

    def list_models(self):
        return ["small"]

    async def stream(self, messages, **kwargs):
        self.asked = messages
        yield "local answer"


def _chunk(**delta):
    return "data: " + json.dumps({"choices": [{"delta": delta}]}) + "\n\n"


def _calls(name, **arguments):
    """A tool call in two pieces, the way it is streamed."""
    text = json.dumps(arguments)
    first = {"index": 0, "id": "c1", "function": {"name": name, "arguments": text[:5]}}
    rest = {"index": 0, "function": {"arguments": text[5:]}}
    return _chunk(tool_calls=[first]) + _chunk(tool_calls=[rest])


@pytest.fixture
def groq(monkeypatch, tmp_path):
    """Ask Jarvis with a pretend Groq that gives the answers in *replies*."""
    monkeypatch.setattr(cloud_router, "_CLOUD_ENV_FILE", tmp_path / "none")
    monkeypatch.setenv("GROQ_API_KEY", "k")
    real = httpx.AsyncClient
    sent, engine = [], Local()

    def ask(replies, text="Who won the match?", spoken=True):
        replies = iter(replies)

        def handler(request):
            sent.append(json.loads(request.content))
            reply = next(replies)
            if isinstance(reply, int):
                return httpx.Response(reply, json={})
            return httpx.Response(200, text=reply)

        monkeypatch.setattr(
            cloud_router.httpx,
            "AsyncClient",
            lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
        )
        app = FastAPI()
        app.state.engine, app.state.model = engine, "small"
        app.include_router(routes.router)
        body = {
            "model": cloud_router.GROQ_MODEL,
            "stream": True,
            "spoken": spoken,
            "messages": [{"role": "user", "content": text}],
        }
        lines = TestClient(app).post("/v1/chat/completions", json=body).text
        chunks = [json.loads(x[6:]) for x in lines.splitlines() if x[:7] == "data: {"]
        return "".join(c["choices"][0]["delta"].get("content") or "" for c in chunks)

    ask.sent, ask.engine = sent, engine
    return ask


def test_plain_question_is_one_request(groq):
    assert groq([_chunk(content="Madrid.")]) == "Madrid."
    assert len(groq.sent) == 1 and groq.sent[0]["tools"]


def test_searches_and_answers(groq, monkeypatch):
    def search(query, engine=None):
        import time

        time.sleep(0.2)
        return f"result for {query}"

    monkeypatch.setattr(look_up, "_search", search)
    answer = groq([_calls("search_web", query="match"), _chunk(content="Real won.")])
    assert answer == "Let me check. Real won."
    *_, call, result = groq.sent[1]["messages"]
    assert call["tool_calls"][0]["function"]["arguments"] == '{"query": "match"}'
    assert result["tool_call_id"] == "c1"
    assert "result for match" in result["content"]


def test_weather_tool(groq, monkeypatch):
    monkeypatch.setattr(live, "read_weather", lambda now, city="": [f"sun in {city}"])
    answer = groq(
        [_calls("get_weather", city="Rome"), _chunk(content="Sunny.")], spoken=False
    )
    assert answer == "Sunny."
    assert "sun in Rome" in groq.sent[1]["messages"][-1]["content"]


def test_failed_search_still_gets_an_answer(groq, monkeypatch):
    def broken(query, engine=None):
        raise RuntimeError

    monkeypatch.setattr(look_up, "_search", broken)
    answer = groq([_calls("search_web", query="x"), _chunk(content="I think so.")])
    assert answer.endswith("I think so.")
    assert "did not work" in groq.sent[1]["messages"][-1]["content"]


def test_garbled_tool_call_goes_to_the_next_model_then_without_tools(groq):
    bad = "data: " + json.dumps({"error": {"code": "tool_use_failed"}}) + "\n\n"
    for first in (400, bad):
        assert groq([first, _chunk(content="Hello.")]) == "Hello."
        assert groq.sent[-1]["model"] == "openai/gpt-oss-20b"
        assert groq([first, first, 429, _chunk(content="Hi.")]) == "Hi."
        assert "tools" not in groq.sent[-1]
        assert look_up.LOOK_UP_RULES not in json.dumps(groq.sent[-1]["messages"])


@pytest.mark.parametrize("problem", [429, 503, ""])
def test_another_model_answers_when_the_first_cannot(groq, problem):
    assert groq([problem, problem, _chunk(content="Yes.")]) == "Yes."
    assert [r["model"] for r in groq.sent] == [
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
        "qwen/qwen3.8-27b",
    ]


def test_a_refused_key_is_not_tried_again(groq):
    assert groq([401]) == "local answer"


def test_after_two_look_ups_the_answer_is_asked_as_plain_text(groq, monkeypatch):
    monkeypatch.setattr(look_up, "_search", lambda query, engine=None: "Real won 2-1")
    look = _calls("search_web", query="x")
    assert groq([look, look, _chunk(content="Real.")]).endswith("Real.")
    asked = groq.sent[-1]["messages"]
    assert [m["role"] for m in asked] == ["system", "user"]
    assert "Real won 2-1" in asked[-1]["content"]


def test_he_never_stays_silent(groq, monkeypatch):
    async def nothing(self, messages, **kwargs):
        return
        yield

    async def broken(self, messages, **kwargs):
        raise RuntimeError
        yield

    for local in (nothing, broken):
        monkeypatch.setattr(Local, "stream", local)
        assert groq([401]) == routes._NO_ANSWER


def test_long_conversation_is_shortened():
    system = {"role": "system", "content": "s"}
    old = [{"role": "user", "content": "x" * 1000} for _ in range(20)]
    last = {"role": "user", "content": "y" * 9000}
    assert cloud_router._recent([system, *old, last]) == [system, last]
    assert len(cloud_router._recent([system, *old])) == 7


def test_second_search_engine_joins_when_the_first_is_stuck(groq, monkeypatch):
    import time

    def search(query, engine=None):
        if engine is None:
            time.sleep(0.5)
            raise RuntimeError
        return f"found by {engine}"

    monkeypatch.setattr(look_up, "_SECOND_ENGINE_SECONDS", 0.05)
    monkeypatch.setattr(look_up, "_search", search)
    groq([_calls("search_web", query="x"), _chunk(content="Ok.")])
    assert "found by duckduckgo" in groq.sent[-1]["messages"][-1]["content"]


@pytest.mark.parametrize("sure", [True, False])
def test_weather_needs_no_second_request_when_the_place_is_clear(
    groq, monkeypatch, sure
):
    place = {"name": "London", "latitude": 1, "longitude": 1, "sure": sure}
    monkeypatch.setattr(live, "find_place", lambda name: place)
    monkeypatch.setattr(live, "_open_meteo", lambda place: ["Now in London: rain"])
    groq([_chunk(content="Rain.")], text="What is the weather in London?")
    request = groq.sent[0]
    assert ("Now in London" in request["messages"][-1]["content"]) is sure
    assert request["tools"]


def test_local_brain_gets_the_weather_too(groq, monkeypatch):
    place = {"name": "Florida", "latitude": 1, "longitude": 1, "sure": False}
    monkeypatch.setattr(live, "find_place", lambda name: place)
    monkeypatch.setattr(live, "_open_meteo", lambda place: ["Now in Florida: sun"])
    assert groq([401], text="Weather in Florida?") == "local answer"
    assert "Now in Florida" in groq.engine.asked[-1].content


def test_local_brain_gets_what_was_found(groq, monkeypatch):
    monkeypatch.setattr(look_up, "_search", lambda query, engine=None: "Real won 2-1")
    answer = groq([_calls("search_web", query="x"), 429])
    assert answer.endswith("local answer")
    assert "Real won 2-1" in groq.engine.asked[-1].content


def test_no_searching_once_private_apps_were_read(groq, monkeypatch):
    monkeypatch.setattr(live, "live_facts", lambda *a: "Gmail inbox: secret")
    monkeypatch.setattr(live, "missing_app", lambda *a: "")
    groq([_chunk(content="One email.")], text="Do I have new emails?")
    assert "tools" not in groq.sent[0]


def test_search_result_is_short(monkeypatch):
    from openjarvis.core.types import ToolResult
    from openjarvis.tools.web_search import WebSearchTool

    page = "### T\nSource: https://x.y\nSummary: " + "word " * 900
    monkeypatch.setattr(
        WebSearchTool,
        "execute",
        lambda self, **kw: ToolResult(
            tool_name="web_search", content="\n\n---\n\n".join([page] * 5), success=True
        ),
    )
    text = look_up._search("x")
    assert len(text) <= 3000 and "https" not in text
