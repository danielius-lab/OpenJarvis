"""Tests for the memory palace: what is read, what is kept, and what is shown."""

import json
import time
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.core.config import StorageConfig
from openjarvis.memory import palace as module
from openjarvis.memory.palace import (
    MemoryPalace,
    Said,
    build_memory_palace,
    pick_facts,
    user_name,
    worth_reading,
)
from openjarvis.memory.store import Fact, LocalFactStore
from openjarvis.server import cloud_router, routes
from openjarvis.server.palace_routes import palace_router


def wait_until(predicate, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline and not predicate():
        time.sleep(0.01)
    assert predicate()


def fact(text, label="", topic="Goals", start=1, **extra):
    row = {"text": text, "label": label, "topic": topic, "from": start, **extra}
    return {"replaces": None, **row}


class Model:
    """Answers with the given rows, one after the other."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []

    def __call__(self, system, text):
        self.asked.append(text)
        answer = self.answers.pop(0) if self.answers else {"new": []}
        if isinstance(answer, Exception):
            raise answer
        return json.dumps(answer)


@pytest.fixture
def make(tmp_path):
    made = []

    def build(model, quiet_seconds=0.0):
        store = LocalFactStore(tmp_path / "facts.jsonl")
        palace = MemoryPalace(store, model, quiet_seconds=quiet_seconds)
        palace.start()
        made.append(palace)
        return palace

    yield build
    for palace in made:
        palace.stop()


def texts(palace):
    return [f.text for f in palace.list_facts()]


def test_keeps_the_fact_with_the_users_own_words(make):
    palace = make(
        Model({"new": [fact("Wants to sleep before midnight", "Sleep", "habits")]})
    )
    palace.submit("I want to sleep before midnight.", "Very wise, sir.")
    wait_until(palace.list_facts)
    kept = palace.list_facts()[0]
    assert (kept.label, kept.topic) == ("Sleep", "Habits")
    assert kept.quote == "I want to sleep before midnight."
    assert LocalFactStore(palace._store.path).list() == [kept]


def test_reads_a_whole_conversation_in_one_request(make):
    model = Model(
        {"new": [fact("Name is Daniel", start=1), fact("Has a dog", start=2)]}
    )
    palace = make(model, quiet_seconds=60)
    palace.submit("I am Daniel")
    palace.submit("I have a dog")
    wait_until(lambda: len(palace._waiting) == 2)
    assert model.asked == []
    palace.hurry()
    wait_until(lambda: palace.pending == 0)
    assert len(model.asked) == 1
    assert [f.quote for f in palace.list_facts()] == ["I am Daniel", "I have a dog"]


def test_new_facts_replace_old_ones_and_see_them(make):
    model = Model(
        {"new": [fact("Lives in Vilnius")]},
        {"new": [fact("Lives in Kaunas", replaces=1)]},
    )
    palace = make(model)
    palace.submit("I live in Vilnius")
    wait_until(palace.list_facts)
    palace.submit("I moved to Kaunas")
    wait_until(lambda: texts(palace) == ["Lives in Kaunas"])
    assert "1. Lives in Vilnius" in model.asked[1]


@pytest.mark.parametrize(
    "said, left", [("Forget that I like pizza", []), ("I like tea", ["Likes pizza"])]
)
def test_forgets_only_when_asked_to(make, said, left):
    palace = make(Model({"new": [fact("Likes pizza")]}, {"new": [], "forget": [1]}))
    palace.submit("I like pizza")
    wait_until(palace.list_facts)
    palace.submit(said)
    wait_until(lambda: len(palace._ask.asked) == 2 and palace.pending == 0)
    assert texts(palace) == left


def test_tasks_and_plans_are_kept_apart_and_ticked_off(make):
    rows = [
        fact("Get a driving licence", kind="plan", year=2027),
        fact("Call the dentist", kind="task", year="soon"),
        fact("Has a dog", kind="pet", year=2027),
    ]
    model = Model({"new": rows}, {"new": [], "done": [1, 3, 9]})
    palace = make(model)
    palace.submit("In 2027 I want a driving licence")
    wait_until(palace.list_facts)
    kept = palace.list_facts()
    assert [(f.kind, f.year) for f in kept] == [
        ("plan", 2027),
        ("task", 0),
        ("memory", 0),
    ]
    palace.submit("I got my driving licence")
    wait_until(lambda: palace.list_facts()[0].done)
    assert "1. Plan for 2027: Get a driving licence" in model.asked[1]
    assert "2. Task: Call the dentist" in model.asked[1]
    assert [f.done for f in palace.list_facts()] == [True, False, False]


def test_memories_from_before_the_groups_find_their_place():
    assert Fact(text="Learn to drive", topic="Goals").group == "plan"
    assert Fact(text="Has a dog", topic="People").group == "memory"
    assert Fact(text="Has a goal", topic="Goals", kind="memory").group == "memory"


def test_asking_for_the_plans_finds_them_in_a_full_memory():
    many = [Fact(text=f"Fact number {i} about nothing") for i in range(200)]
    plan = Fact(text="Run a marathon", kind="plan", year=2027)
    for question in ("What are my goals?", "What do I want in 2027?"):
        assert plan in pick_facts([plan, *many], question, max_words=30)


def test_nothing_is_lost_when_groq_is_busy_or_he_is_turned_off(make):
    palace = make(Model(httpx.ConnectError("busy")))
    palace.submit("I am Daniel")
    wait_until(lambda: palace.problem)
    assert palace.pending == 1
    palace.stop()

    again = make(Model({"new": [fact("Name is Daniel")]}))
    wait_until(again.list_facts)
    assert again.pending == 0


def test_a_message_that_never_works_is_skipped(make, monkeypatch):
    monkeypatch.setattr(module, "_RETRY_SECONDS", 0.0)
    good = {"new": [fact("Has a dog")]}
    palace = make(Model(*[ValueError("no JSON")] * 3, good), quiet_seconds=60)
    palace.submit("I am strange")
    palace.submit("I have a dog")
    wait_until(lambda: len(palace._waiting) == 2)
    for _ in range(3):
        before = len(palace._ask.asked)
        palace.hurry()
        wait_until(lambda b=before: len(palace._ask.asked) > b)
        wait_until(lambda: not palace._hurry.is_set())
    palace.hurry()
    wait_until(lambda: texts(palace) == ["Has a dog"])


@pytest.mark.parametrize(
    "secret",
    [
        "My password is hunter2",
        "My card is 4111 1111 1111 1111",
        "My key is gsk_abcdefghijklmnopqrstuvwx123456",
    ],
)
def test_secrets_are_never_sent_or_saved(make, secret):
    model = Model()
    palace = make(model)
    palace.submit(secret)
    palace.submit("I like tea")
    wait_until(lambda: model.asked and palace.pending == 0)
    assert secret not in "".join(model.asked)


def test_strange_answers_are_survived(make):
    rows = [None, 5, {"text": ""}, fact("Good", start=99, replaces="x"), fact("Two")]
    palace = make(Model({"new": rows, "forget": "all"}))
    palace.submit("I am here, forget it")
    wait_until(lambda: palace.list_facts())
    assert texts(palace) == ["Good", "Two"]


def test_an_answer_goes_with_the_question_jarvis_asked(make):
    model = Model({"new": [fact("Name is Daniel")]})
    palace = make(model)
    palace.submit("Hello there", "Good evening. What may I call you?")
    palace.submit("Daniel.", "A pleasure.")
    wait_until(palace.list_facts)
    assert 'Jarvis asked "What may I call you?") Daniel.' in model.asked[0]
    assert "Hello there" not in model.asked[0]


@pytest.mark.parametrize(
    "said, asked, worth",
    [
        ("What is the weather in London?", "", False),
        ("What is the weather in London?", "Anything else?", False),
        ("Yes, football", "Do you play a sport?", True),
        ("I'm nineteen", "", True),
        ("I\u2019m nineteen", "", True),
        ("Aš gyvenu Vilniuje", "", True),
    ],
)
def test_only_messages_about_the_user_cost_a_request(said, asked, worth):
    assert worth_reading(Said(said, asked)) is worth


def test_a_full_memory_gives_what_the_question_needs():
    many = [Fact(text=f"Fact number {i} about nothing") for i in range(200)]
    facts = [Fact(text="Name is Daniel"), Fact(text="Has a dog called Rex"), *many]
    chosen = pick_facts(facts, "What does my dog eat?", max_words=50)
    assert [f.text for f in chosen[:2]] == ["Name is Daniel", "Has a dog called Rex"]
    assert sum(len(f.text.split()) for f in chosen) <= 50
    assert pick_facts(facts[:3], "anything") == facts[:3]
    assert user_name(facts) == "Daniel"


def test_off_by_default_and_on_in_the_config(tmp_path):
    memory = StorageConfig(facts_path=str(tmp_path / "facts.jsonl"))
    config = SimpleNamespace(memory=memory)
    assert build_memory_palace(config, None, "m", event_bus=None) is None
    memory.enabled = True
    assert isinstance(
        build_memory_palace(config, None, "m", event_bus=None), MemoryPalace
    )


def test_groq_is_asked_for_json_and_the_next_model_helps(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    used = []

    def post(url, *, json, **_):
        used.append(json["model"])
        request = httpx.Request("POST", url)
        if len(used) == 1:
            return httpx.Response(429, request=request)
        body = {"choices": [{"message": {"content": '{"new": []}'}}]}
        assert json["response_format"] == {"type": "json_object"}
        return httpx.Response(200, json=body, request=request)

    monkeypatch.setattr(module.httpx, "post", post)
    assert module.ask_groq("system", "text") == '{"new": []}'
    assert len(set(used)) == 2
    assert cloud_router.GROQ_MODEL.removeprefix("groq/") not in used


# -- the page and the answers -----------------------------------------------


@pytest.fixture
def app(make):
    app = FastAPI()
    app.state.memory_service = make(Model(), quiet_seconds=60)
    app.include_router(palace_router)
    return app


def test_page_shows_forgets_and_restores(app):
    client = TestClient(app)
    url = "/v1/memory/palace"
    copy = {"memories": [{"text": "Name is Daniel", "topic": "About me", "id": "x"}]}
    assert client.post(url, json=copy).json() == {"added": 1}
    assert client.post(url, json=copy).json() == {"added": 0}
    shown = client.get(url).json()
    assert shown["name"] == "Daniel"
    assert shown["memories"][0]["label"] == "Name is Daniel"
    memory_id = shown["memories"][0]["id"]
    change = {"kind": "task", "year": 2027, "done": True}
    assert client.patch(f"{url}/{memory_id}", json=change).status_code == 200
    assert client.patch(f"{url}/nobody", json=change).status_code == 404
    assert client.patch(f"{url}/{memory_id}", json={"kind": "x"}).status_code == 422
    assert client.patch(f"{url}/{memory_id}", json={"done": False}).status_code == 200
    row = client.get(url).json()["memories"][0]
    assert (row["kind"], row["year"], row["done"]) == ("task", 2027, False)
    assert client.delete(f"{url}/{memory_id}").status_code == 200
    assert client.delete(f"{url}/{memory_id}").status_code == 404
    assert client.get(url).json()["memories"] == []
    app.state.memory_service = None
    assert client.get(url).status_code == 503


def test_jarvis_answers_with_what_he_remembers(app, monkeypatch):
    seen = []

    class Engine:
        engine_id = "ollama"

        def list_models(self):
            return ["m"]

        async def stream(self, messages, **_):
            seen.extend(messages)
            yield "Good evening, Daniel."

    from openjarvis.core.config import JarvisConfig

    app.state.engine = Engine()
    app.state.model = "m"
    app.state.config = JarvisConfig()
    app.include_router(routes.router)
    palace = app.state.memory_service
    palace.restore([Fact(text="Name is Daniel", topic="About me")])
    palace.restore([Fact(text="Learn to drive", kind="plan", year=2027)])
    body = {
        "model": "m",
        "stream": True,
        "messages": [{"role": "user", "content": "I wonder who I am"}],
    }
    answer = TestClient(app).post("/v1/chat/completions", json=body).text
    assert "Daniel" in answer
    assert [m.role.value for m in seen].count("system") == 1
    assert "- Name is Daniel" in seen[0].text
    assert "- Plan for 2027: Learn to drive" in seen[0].text
    assert "You have a long-term memory" in seen[0].text
    wait_until(lambda: [s.text for s in palace._waiting] == ["I wonder who I am"])
