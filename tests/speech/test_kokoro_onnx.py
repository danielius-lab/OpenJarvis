"""Tests for the ONNX Kokoro backend and its blended Jarvis voice."""

import sys
import types

import pytest

from openjarvis.speech._tts_discovery import default_voice_for
from openjarvis.speech.kokoro_onnx_tts import (
    MODEL_FILE,
    VOICES_FILE,
    KokoroOnnxTTSBackend,
)

np = pytest.importorskip("numpy")


@pytest.fixture
def created(monkeypatch):
    calls = []

    class FakeSessionOptions:
        def add_session_config_entry(self, key, value):
            pass

    class FakeKokoro:
        @classmethod
        def from_session(cls, session, voices):
            return cls()

        def get_voice_style(self, name):
            return np.array([{"bm_daniel": 10.0, "bm_lewis": 20.0}.get(name, 1.0)])

        def create(self, text, *, voice, speed, lang):
            calls.append((voice[0], speed, lang))
            return np.zeros(2400), 24000

    def write(buf, audio, rate, format):
        buf.write(b"RIFF")

    monkeypatch.setitem(
        sys.modules, "kokoro_onnx", types.SimpleNamespace(Kokoro=FakeKokoro)
    )
    monkeypatch.setitem(
        sys.modules,
        "onnxruntime",
        types.SimpleNamespace(
            SessionOptions=FakeSessionOptions,
            InferenceSession=lambda model, options, providers: object(),
        ),
    )
    monkeypatch.setitem(sys.modules, "soundfile", types.SimpleNamespace(write=write))
    return calls


def test_default_voice_is_the_british_jarvis_blend(tmp_path, created):
    result = KokoroOnnxTTSBackend(model_dir=str(tmp_path)).synthesize("Hello")

    assert created == [(pytest.approx(14.0), 1.0, "en-gb")]
    assert (result.voice_id, result.audio) == ("jarvis", b"RIFF")
    assert result.duration_seconds == pytest.approx(0.1)
    assert default_voice_for("kokoro_onnx") == "jarvis"


def test_american_voice_and_speed_limit(tmp_path, created):
    KokoroOnnxTTSBackend(model_dir=str(tmp_path)).synthesize(
        "Hello", voice_id="am_michael", speed=9
    )
    assert created == [(1.0, 2.0, "en-us")]


def test_deep_voice_is_lowered_without_slowing_down(tmp_path, created):
    result = KokoroOnnxTTSBackend(model_dir=str(tmp_path)).synthesize(
        "Hello", voice_id="jarvis_deep"
    )
    assert created == [(pytest.approx(12.4), pytest.approx(1 / 0.93), "en-gb")]
    assert result.sample_rate == 22320


def test_unknown_voice_is_rejected(tmp_path, created):
    with pytest.raises(ValueError, match="Unknown voice"):
        KokoroOnnxTTSBackend(model_dir=str(tmp_path)).synthesize("Hi", voice_id="nope")


def test_health_needs_both_model_files(tmp_path, monkeypatch):
    monkeypatch.setattr("importlib.util.find_spec", lambda name: object())
    backend = KokoroOnnxTTSBackend(model_dir=str(tmp_path))
    assert backend.health() is False
    (tmp_path / MODEL_FILE).touch()
    assert backend.health() is False
    (tmp_path / VOICES_FILE).touch()
    assert backend.health() is True
