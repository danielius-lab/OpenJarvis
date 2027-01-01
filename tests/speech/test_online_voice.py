"""The user's ElevenLabs voice, and its step back to the local one."""

import json
import stat
from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import pytest

from openjarvis.speech.online_voice import DEFAULT_ONLINE_VOICE_ID, OnlineVoice
from openjarvis.speech.tts import TTSResult


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    requests = []

    def build(answer=lambda request: httpx.Response(200, content=b"mp3")):
        voice = OnlineVoice(tmp_path / "voices" / "elevenlabs.json")

        def handle(request):
            requests.append(request)
            return answer(request)

        voice._client = httpx.Client(transport=httpx.MockTransport(handle))
        return voice

    build.requests = requests
    build.path = tmp_path / "voices" / "elevenlabs.json"
    return build


def refuse(status, code):
    return lambda request: httpx.Response(
        status, json={"detail": {"status": code, "message": "secret text"}}
    )


def test_without_a_key_the_local_voice_speaks(make):
    voice = make()
    assert voice.speak("Hello") is None
    assert voice.status()["set"] is False
    assert make.requests == []


def test_saved_key_is_tried_kept_private_and_used_after_a_restart(make):
    make().save(" key-1 ")
    assert stat.S_IMODE(make.path.stat().st_mode) == 0o600

    voice = make()
    assert voice.speak("Good evening, sir.").audio == b"mp3"
    sent = make.requests[-1]
    assert sent.url.path.endswith(f"/text-to-speech/{DEFAULT_ONLINE_VOICE_ID}")
    assert sent.headers["xi-api-key"] == "key-1"
    body = json.loads(sent.content)
    assert body["model_id"] == "eleven_flash_v2_5"
    # The same steady tone is asked for in every sentence.
    assert body["voice_settings"]["stability"] >= 0.9
    assert isinstance(body["seed"], int)
    assert "key-1" not in json.dumps(voice.status())


def test_same_short_reply_is_paid_for_once(make):
    voice = make()
    voice.save("key-1")
    before = len(make.requests)
    voice.speak("Yes, sir?")
    voice.speak("Yes, sir?")
    assert len(make.requests) == before + 1


@pytest.mark.parametrize(
    ("status", "code", "words"),
    [
        (401, "invalid_api_key", "refused the key"),
        (401, "missing_permissions", "Text to Speech"),
        (401, "quota_exceeded", "used up"),
        (404, "voice_not_found", "can't find this voice"),
        (402, "paid_plan_required", "plan doesn't allow"),
    ],
)
def test_bad_key_or_voice_is_explained_and_not_saved(make, status, code, words):
    with pytest.raises(ValueError, match=words):
        make(refuse(status, code)).save("key-1")
    assert not make.path.exists()


@pytest.mark.parametrize("voice_id", ["../voices", "a b", "x"])
def test_odd_voice_id_is_never_sent(make, voice_id):
    with pytest.raises(ValueError, match="voice ID"):
        make().save("key-1", voice_id)
    assert make.requests == []


def test_used_up_credits_pause_it_instead_of_slowing_every_sentence(make):
    make().save("key-1")
    voice = make(refuse(401, "quota_exceeded"))
    before = len(make.requests)
    assert voice.speak("One.") is None
    assert voice.speak("Two.") is None
    assert len(make.requests) == before + 1
    assert "used up" in voice.status()["problem"]


def test_comes_back_after_the_pause(make, monkeypatch):
    make().save("key-1")
    answers = [
        httpx.Response(500),
        httpx.Response(500),
        httpx.Response(200, content=b"mp3"),
    ]
    voice = make(lambda request: answers.pop(0))
    assert voice.speak("One.") is None
    voice._paused_until = 0
    assert voice.speak("Two.").audio == b"mp3"
    assert voice.status()["problem"] == ""


def test_backup_does_not_cut_in_when_elevenlabs_is_busy_for_a_moment(make):
    make().save("key-1")
    answers = [httpx.Response(429), httpx.Response(200, content=b"mp3")]
    voice = make(lambda request: answers.pop(0))
    assert voice.speak("One.").audio == b"mp3"


@pytest.fixture
def client(make):
    pytest.importorskip("fastapi")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from openjarvis.server.api_routes import speech_router

    local = MagicMock(backend_id="kokoro_onnx")
    local.available_voices.return_value = ["jarvis", "bm_george"]
    local.synthesize.return_value = TTSResult(audio=b"RIFF", voice_id="jarvis")
    app = FastAPI()
    app.include_router(speech_router)
    app.state.tts_backend, app.state.tts_resolved = local, True
    app.state.config = SimpleNamespace(speech=SimpleNamespace(tts_backend="kokoro"))

    def build(voice):
        app.state.online_voice = voice
        return TestClient(app), local

    return build


def say(client, **extra):
    return client.post("/v1/speech/synthesize", json={"text": "Hello", **extra})


def test_saving_over_the_page_switches_jarvis_to_the_new_voice(make, client):
    http, local = client(make())
    assert http.get("/v1/speech/tts/health").json()["voices"][0] == "jarvis"
    assert say(http).content == b"RIFF"

    saved = http.post("/v1/speech/online-voice", json={"api_key": "key-1"})
    assert saved.json()["set"] is True
    assert http.get("/v1/speech/tts/health").json()["voices"][0] == "elevenlabs"
    reply = say(http)
    assert (reply.content, reply.headers["content-type"]) == (b"mp3", "audio/mpeg")

    # Another voice picked in Settings still wins.
    assert say(http, voice_id="bm_george").content == b"RIFF"
    assert local.synthesize.call_args.kwargs["voice_id"] == "bm_george"


def test_backup_voice_takes_over(make, client):
    make().save("key-1")
    http, local = client(make(refuse(401, "quota_exceeded")))
    assert say(http, voice_id="elevenlabs").content == b"RIFF"
    assert local.synthesize.call_args.kwargs["voice_id"] == "jarvis"


def test_refused_key_reaches_the_page_in_plain_words(make, client):
    http, _ = client(make(refuse(401, "invalid_api_key")))
    reply = http.post("/v1/speech/online-voice", json={"api_key": "bad"})
    assert reply.status_code == 400
    assert reply.json()["detail"] == "ElevenLabs refused the key."
