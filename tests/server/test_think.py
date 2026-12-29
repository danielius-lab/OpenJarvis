"""Hard questions get more thought, simple ones stay as quick as before."""

import asyncio

import pytest

from openjarvis.server import cloud_router, routes
from openjarvis.server.look_up import LOOK_UP_RULES
from openjarvis.server.think import needs_thought
from tests.server.test_look_up import _chunk, groq  # noqa: F401


@pytest.mark.parametrize(
    "question",
    [
        "Why is the sky blue?",
        "How can I sleep better?",
        "Should I buy a used car or a new one?",
        "What is 18 percent of 2450?",
        "What's 3847 times 293?",
        "Make me a training plan for the week",
        "Compare iPhone and Samsung for me",
        "A train leaves at 3 at 80 km/h, another at 4 at 120. When do they meet?",
    ],
)
def test_hard_questions_need_thought(question):
    assert needs_thought(question)


@pytest.mark.parametrize(
    "question",
    [
        "Hi",
        "How are you?",
        "How do you do?",
        "What is the weather in London?",
        "What time is it?",
        "How old is Ronaldo?",
        "What's the capital of France?",
        "Tell me a joke",
        "Who won the match on 28 December 2026?",
    ],
)
def test_simple_questions_do_not(question):
    assert not needs_thought(question)


def test_hard_question_goes_to_the_thinkers(groq):  # noqa: F811
    thoughts = _chunk(reasoning="Hmm.")
    answer = groq([429, thoughts + _chunk(content="Buy used.")], text="Should I wait?")
    assert answer == "Buy used."
    assert [(r["model"], r["reasoning_effort"]) for r in groq.sent] == [
        ("qwen/qwen3.8-27b", "medium"),
        ("openai/gpt-oss-120b", "medium"),
    ]
    assert groq.sent[0]["max_tokens"] == 2560
    system = groq.sent[0]["messages"][0]["content"]
    assert routes._SPOKEN_LENGTH_FULL in system
    assert routes._SMART_RULES in system and LOOK_UP_RULES in system


def test_only_thoughts_and_no_answer_goes_to_the_next_model(groq):  # noqa: F811
    replies = [_chunk(reasoning="Hmm."), _chunk(content="Yes.")]
    assert groq(replies, text="Should I wait?") == "Yes."


def test_simple_question_stays_quick(groq):  # noqa: F811
    groq([_chunk(content="Paris.")], text="What's the capital of France?")
    sent = groq.sent[0]
    assert (sent["model"], sent["reasoning_effort"]) == ("openai/gpt-oss-120b", "low")
    assert sent["max_tokens"] == 512
    assert routes._SPOKEN_LENGTH in sent["messages"][0]["content"]


@pytest.mark.parametrize("spoken", [True, False])
def test_he_says_that_he_is_thinking(groq, monkeypatch, spoken):  # noqa: F811
    async def slow(*args, **kwargs):
        await asyncio.sleep(0.2)
        yield "Buy used."

    monkeypatch.setattr(routes, "_SILENT_THINK_SECONDS", 0.05)
    monkeypatch.setattr(cloud_router, "stream_cloud", slow)
    answer = groq([], text="Should I buy a new car?", spoken=spoken)
    assert answer == ("Let me think. " if spoken else "") + "Buy used."
