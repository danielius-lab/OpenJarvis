"""Tests for speech API endpoints."""

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

fastapi = pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from openjarvis.speech._stubs import TranscriptionResult  # noqa: E402


@pytest.fixture
def mock_speech_backend():
    backend = MagicMock()
    backend.backend_id = "mock"
    backend.health.return_value = True
    backend.transcribe.return_value = TranscriptionResult(
        text="Hello world",
        language="en",
        confidence=0.95,
        duration_seconds=1.5,
        segments=[],
    )
    return backend


@pytest.fixture
def app_with_speech(mock_speech_backend):
    from fastapi import FastAPI

    from openjarvis.server.api_routes import speech_router

    app = FastAPI()
    app.state.speech_backend = mock_speech_backend
    app.include_router(speech_router)
    return app


@pytest.fixture
def client(app_with_speech):
    return TestClient(app_with_speech)


def test_transcribe_endpoint(client, mock_speech_backend):
    response = client.post(
        "/v1/speech/transcribe",
        files={"file": ("test.wav", b"fake audio data", "audio/wav")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["text"] == "Hello world"
    assert data["language"] == "en"
    assert data["confidence"] == 0.95
    assert data["duration_seconds"] == 1.5


def test_transcribe_endpoint_offloads_backend_work(client, mock_speech_backend):
    expected = TranscriptionResult(
        text="Offloaded",
        language="en",
        confidence=0.9,
        duration_seconds=1.0,
        segments=[],
    )

    with patch(
        "openjarvis.server.api_routes.asyncio.to_thread",
        new_callable=AsyncMock,
    ) as mock_to_thread:
        mock_to_thread.return_value = expected
        response = client.post(
            "/v1/speech/transcribe",
            files={"file": ("test.wav", b"fake audio data", "audio/wav")},
        )

    assert response.status_code == 200
    mock_to_thread.assert_awaited_once()
    args, kwargs = mock_to_thread.await_args
    assert args == (mock_speech_backend.transcribe, b"fake audio data")
    assert kwargs == {"format": "wav", "language": None}
    assert response.json()["text"] == "Offloaded"


def test_transcribe_endpoint_forwards_hotwords(client, mock_speech_backend):
    """The optional wake-word hint reaches the backend."""
    mock_speech_backend.supports_hotwords = True
    response = client.post(
        "/v1/speech/transcribe",
        files={"file": ("u.wav", b"fake audio data", "audio/wav")},
        data={"hotwords": "  Jarvis "},
    )
    assert response.status_code == 200
    kwargs = mock_speech_backend.transcribe.call_args.kwargs
    assert kwargs["hotwords"] == "Jarvis"


def test_transcribe_endpoint_ignores_hotwords_for_legacy_backend(
    client, app_with_speech
):
    class LegacyBackend:
        def transcribe(self, audio, *, format, language):
            assert audio == b"recording"
            assert format == "wav"
            assert language == "en"
            return TranscriptionResult(text="Still works")

    app_with_speech.state.speech_backend = LegacyBackend()
    response = client.post(
        "/v1/speech/transcribe",
        files={"file": ("test.wav", b"recording", "audio/wav")},
        data={"hotwords": "Jarvis", "language": "en"},
    )
    assert response.status_code == 200
    assert response.json()["text"] == "Still works"


def test_transcribe_endpoint_surfaces_backend_error(client, mock_speech_backend):
    mock_speech_backend.transcribe.side_effect = RuntimeError("missing cublas64_12.dll")

    response = client.post(
        "/v1/speech/transcribe",
        files={"file": ("test.wav", b"fake audio data", "audio/wav")},
    )

    assert response.status_code == 500
    assert "missing cublas64_12.dll" in response.json()["detail"]


def test_transcribe_no_file(client):
    response = client.post("/v1/speech/transcribe")
    assert response.status_code == 400 or response.status_code == 422


def test_health_endpoint(client):
    response = client.get("/v1/speech/health")
    assert response.status_code == 200
    data = response.json()
    assert data["available"] is True
    assert data["backend"] == "mock"


def test_health_endpoint_includes_unavailable_reason(client, mock_speech_backend):
    mock_speech_backend.health.return_value = False
    mock_speech_backend.last_error.return_value = (
        "Install with: uv sync --extra desktop"
    )

    response = client.get("/v1/speech/health")

    assert response.status_code == 200
    data = response.json()
    assert data["available"] is False
    assert data["reason"] == "Install with: uv sync --extra desktop"


def test_health_no_backend():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from openjarvis.server.api_routes import speech_router

    app = FastAPI()
    app.state.speech_backend = None
    app.include_router(speech_router)
    client = TestClient(app)

    response = client.get("/v1/speech/health")
    assert response.status_code == 200
    data = response.json()
    assert data["available"] is False


# ---------------------------------------------------------------------------
# Text-to-speech
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_tts_backend():
    from openjarvis.speech.tts import TTSResult

    backend = MagicMock()
    backend.backend_id = "mock_tts"
    backend.health.return_value = True
    backend.synthesize.return_value = TTSResult(
        audio=b"RIFFfake-wav-bytes",
        format="wav",
        duration_seconds=1.25,
        voice_id="mock-voice",
        sample_rate=22050,
    )
    return backend


def _tts_app(backend, *, config=None):
    from fastapi import FastAPI

    from openjarvis.server.api_routes import speech_router

    app = FastAPI()
    app.include_router(speech_router)
    # Pre-resolve so the route does not go through backend discovery.
    app.state.tts_backend = backend
    app.state.tts_resolved = True
    app.state.config = config
    return TestClient(app)


def _unresolved_tts_app():
    from fastapi import FastAPI

    from openjarvis.server.api_routes import speech_router

    app = FastAPI()
    app.include_router(speech_router)
    app.state.config = SimpleNamespace(
        speech=SimpleNamespace(
            tts_backend="kokoro", voice_id="bm_george", voice_speed=1.0
        )
    )
    return app


def test_synthesize_returns_wav(mock_tts_backend):
    client = _tts_app(mock_tts_backend)

    response = client.post("/v1/speech/synthesize", json={"text": "Hallo Welt"})

    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["x-sample-rate"] == "22050"
    assert response.headers["x-voice-id"] == "mock-voice"
    assert response.content == b"RIFFfake-wav-bytes"
    assert mock_tts_backend.synthesize.call_args.kwargs["output_format"] == "wav"


def test_synthesize_honours_request_overrides(mock_tts_backend):
    client = _tts_app(mock_tts_backend)

    client.post(
        "/v1/speech/synthesize",
        json={"text": "Hallo", "voice_id": "de_DE-thorsten-medium", "speed": 1.5},
    )

    kwargs = mock_tts_backend.synthesize.call_args.kwargs
    assert kwargs["voice_id"] == "de_DE-thorsten-medium"
    assert kwargs["speed"] == 1.5


def test_synthesize_rejects_empty_text(mock_tts_backend):
    client = _tts_app(mock_tts_backend)

    response = client.post("/v1/speech/synthesize", json={"text": "   "})

    assert response.status_code == 400
    mock_tts_backend.synthesize.assert_not_called()


def test_synthesize_rejects_oversized_text(mock_tts_backend):
    from openjarvis.server.api_routes import _MAX_TTS_CHARS

    client = _tts_app(mock_tts_backend)

    response = client.post(
        "/v1/speech/synthesize", json={"text": "a" * (_MAX_TTS_CHARS + 1)}
    )

    assert response.status_code == 413
    mock_tts_backend.synthesize.assert_not_called()


def test_synthesize_without_backend_returns_501():
    client = _tts_app(None)

    response = client.post("/v1/speech/synthesize", json={"text": "Hallo"})

    assert response.status_code == 501


def test_synthesize_surfaces_backend_failure(mock_tts_backend):
    mock_tts_backend.synthesize.side_effect = RuntimeError("voice model missing")
    client = _tts_app(mock_tts_backend)

    response = client.post("/v1/speech/synthesize", json={"text": "Hallo"})

    assert response.status_code == 500
    assert response.json()["detail"] == "Speech synthesis failed"


def test_synthesize_offloads_backend_work(mock_tts_backend):
    from openjarvis.speech.tts import TTSResult

    client = _tts_app(mock_tts_backend)
    expected = TTSResult(audio=b"RIFFoffloaded", format="wav", sample_rate=22050)

    with patch(
        "openjarvis.server.api_routes.asyncio.to_thread",
        new_callable=AsyncMock,
        return_value=expected,
    ) as to_thread:
        response = client.post("/v1/speech/synthesize", json={"text": "Hallo"})

    assert response.content == b"RIFFoffloaded"
    to_thread.assert_awaited_once()


def test_tts_health_reports_backend(mock_tts_backend):
    client = _tts_app(mock_tts_backend)

    data = client.get("/v1/speech/tts/health").json()

    assert data["available"] is True
    assert data["backend"] == "mock_tts"


def test_tts_health_without_backend():
    client = _tts_app(None)

    data = client.get("/v1/speech/tts/health").json()

    assert data["available"] is False
    assert "reason" in data


def test_tts_health_retries_after_unavailable(mock_tts_backend):
    app = _unresolved_tts_app()
    client = TestClient(app)

    with patch(
        "openjarvis.speech._tts_discovery.get_tts_backend",
        side_effect=[None, mock_tts_backend],
    ) as discover:
        assert client.get("/v1/speech/tts/health").json()["available"] is False
        assert client.get("/v1/speech/tts/health").json()["available"] is True
        assert client.get("/v1/speech/tts/health").json()["available"] is True

    assert discover.call_count == 2


@pytest.mark.asyncio
async def test_concurrent_tts_health_requests_share_resolution(mock_tts_backend):
    app = _unresolved_tts_app()

    def discover(_preferred):
        time.sleep(0.05)
        return mock_tts_backend

    with patch(
        "openjarvis.speech._tts_discovery.get_tts_backend", side_effect=discover
    ) as mock_discover:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            responses = await asyncio.gather(
                *(client.get("/v1/speech/tts/health") for _ in range(3))
            )

    assert all(response.json()["available"] is True for response in responses)
    mock_discover.assert_called_once_with("kokoro")


@pytest.mark.asyncio
async def test_concurrent_unavailable_probes_share_attempt_then_retry(mock_tts_backend):
    app = _unresolved_tts_app()
    attempts = 0

    def discover(_preferred):
        nonlocal attempts
        attempts += 1
        time.sleep(0.05)
        return None if attempts == 1 else mock_tts_backend

    with patch(
        "openjarvis.speech._tts_discovery.get_tts_backend", side_effect=discover
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            responses = await asyncio.gather(
                *(client.get("/v1/speech/tts/health") for _ in range(3))
            )
            assert all(response.json()["available"] is False for response in responses)
            assert attempts == 1
            assert (await client.get("/v1/speech/tts/health")).json()["available"]

    assert attempts == 2


def test_invalid_synthesis_does_not_load_tts_backend():
    client = TestClient(_unresolved_tts_app())

    with patch("openjarvis.speech._tts_discovery.get_tts_backend") as discover:
        response = client.post("/v1/speech/synthesize", json={"text": "  "})

    assert response.status_code == 400
    discover.assert_not_called()


def test_voice_id_not_reused_across_backends(mock_tts_backend):
    """A configured voice belongs to its backend; a fallback uses its own."""
    from types import SimpleNamespace

    config = SimpleNamespace(
        speech=SimpleNamespace(
            tts_backend="kokoro", voice_id="bm_george", voice_speed=1.0
        )
    )
    client = _tts_app(mock_tts_backend, config=config)

    client.post("/v1/speech/synthesize", json={"text": "Hallo"})

    # Backend is mock_tts, not the configured kokoro, so bm_george must not leak.
    assert mock_tts_backend.synthesize.call_args.kwargs["voice_id"] != "bm_george"


def _groq(monkeypatch, handler):
    import httpx

    from openjarvis.server import cloud_router

    real = httpx.AsyncClient
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr(
        cloud_router.httpx,
        "AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
    )


def _transcribe(client, **data):
    response = client.post(
        "/v1/speech/transcribe",
        files={"file": ("recording.webm", b"sound", "audio/webm")},
        data={"language": "en", "hotwords": "Hey Jarvis.", **data},
    )
    assert response.status_code == 200
    return response.json()["text"]


def test_online_hearing_uses_groq_and_skips_noise(
    client, mock_speech_backend, monkeypatch
):
    import httpx

    sent = []

    def handler(request):
        sent.append(request.read())
        segments = [
            {"text": " Hello Jarvis.", "no_speech_prob": 0.01},
            {"text": " Thank you.", "no_speech_prob": 0.9},
        ]
        return httpx.Response(200, json={"text": "x", "segments": segments})

    _groq(monkeypatch, handler)
    assert _transcribe(client, online="true") == "Hello Jarvis."
    for part in (b"whisper-large-v3", b"recording.webm", b"sound", b"Hey Jarvis."):
        assert part in sent[0]
    mock_speech_backend.transcribe.assert_not_called()


def test_recording_stays_local_unless_asked(client, monkeypatch):
    def handler(request):
        raise AssertionError("must not leave this machine")

    _groq(monkeypatch, handler)
    assert _transcribe(client) == "Hello world"


def test_local_hearing_takes_over_when_groq_fails(client, monkeypatch):
    import httpx

    _groq(monkeypatch, lambda request: httpx.Response(429))
    assert _transcribe(client, online="true") == "Hello world"


@pytest.mark.parametrize("too_slow", [False, True])
def test_second_groq_model_hears_when_the_first_cannot(
    client, mock_speech_backend, monkeypatch, too_slow
):
    import httpx

    def handler(request):
        if b"whisper-large-v3-turbo" in request.read():
            return httpx.Response(200, json={"text": "I was building an app"})
        if too_slow:
            raise httpx.ReadTimeout("slow")
        return httpx.Response(429)

    _groq(monkeypatch, handler)
    assert _transcribe(client, online="true") == "I was building an app"
    mock_speech_backend.transcribe.assert_not_called()


def test_groq_alone_is_enough_to_hear(app_with_speech, monkeypatch):
    import httpx

    app_with_speech.state.speech_backend = None
    client = TestClient(app_with_speech)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert client.get("/v1/speech/health").json()["available"] is False

    _groq(monkeypatch, lambda request: httpx.Response(200, json={"text": "Hello"}))
    assert client.get("/v1/speech/health").json()["available"] is True
    assert _transcribe(client, online="true") == "Hello"
    # Without permission to go online there is nothing left to hear with.
    files = {"file": ("a.webm", b"sound", "audio/webm")}
    assert client.post("/v1/speech/transcribe", files=files).status_code == 501


def test_hearing_that_failed_at_startup_comes_back(app_with_speech, monkeypatch):
    from openjarvis.server import api_routes
    from openjarvis.speech import _discovery

    backend = app_with_speech.state.speech_backend
    app_with_speech.state.speech_backend = None
    app_with_speech.state.config = object()
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    answers = [None, backend]
    calls = []

    def discover(config, problems):
        calls.append(config)
        found = answers.pop(0)
        if found is None:
            problems.append("faster-whisper: file is missing")
        return found

    monkeypatch.setattr(_discovery, "get_speech_backend", discover)
    client = TestClient(app_with_speech)
    for _ in range(2):  # The second probe comes too soon to try again.
        health = client.get("/v1/speech/health").json()
        assert health == {
            "available": False,
            "reason": "faster-whisper: file is missing",
        }
    assert len(calls) == 1
    files = {"file": ("a.webm", b"sound", "audio/webm")}
    failed = client.post("/v1/speech/transcribe", files=files)
    assert "file is missing" in failed.json()["detail"]

    monkeypatch.setattr(api_routes, "_SPEECH_RETRY_SECONDS", 0.0)
    app_with_speech.state.speech_retry_at = 0.0
    assert client.get("/v1/speech/health").json()["available"] is True
    assert _transcribe(client) == "Hello world"
