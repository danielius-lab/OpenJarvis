"""Kokoro TTS through ONNX Runtime — natural local voices without PyTorch.

Requires ``pip install 'openjarvis[voice-onnx]'`` and two model files in
``<OPENJARVIS_HOME>/voices/kokoro-onnx``, which this backend never downloads
by itself; ``.devcontainer/voice.sh`` fetches them.
"""

from __future__ import annotations

import importlib.util
import io
import threading
from pathlib import Path
from typing import Any, Dict, List

from openjarvis.core.paths import get_config_dir
from openjarvis.core.registry import TTSRegistry
from openjarvis.speech.tts import TTSBackend, TTSResult

MODEL_FILE = "kokoro-v1.0.onnx"
VOICES_FILE = "voices-v1.0.bin"

_DEFAULT_VOICE_ID = "jarvis"

# Voices of our own, mixed from Kokoro's. "jarvis" joins a crisp British voice
# to a deeper one for a calm, butler-like delivery.
_BLENDS: Dict[str, Dict[str, float]] = {
    "jarvis": {"bm_daniel": 0.6, "bm_lewis": 0.4},
    "jarvis_calm": {"bm_george": 0.6, "bm_lewis": 0.4},
    "jarvis_deep": {"bm_george": 0.4, "bm_lewis": 0.6},
    "jarvis_elegant": {"bm_fable": 0.5, "bm_george": 0.5},
}

# Below 1 is deeper. The audio is played back slower to lower it, and spoken
# faster to make up for that, so the pace stays the same.
_DEPTH: Dict[str, float] = {"jarvis_deep": 0.93, "jarvis_elegant": 0.97}


@TTSRegistry.register("kokoro_onnx")
class KokoroOnnxTTSBackend(TTSBackend):
    """Kokoro voices on ONNX Runtime, including the blended Jarvis voice."""

    backend_id = "kokoro_onnx"

    def __init__(self, *, model_dir: str = "") -> None:
        self._dir = (
            Path(model_dir) if model_dir else get_config_dir() / "voices/kokoro-onnx"
        )
        self._model: Any | None = None
        self._lock = threading.Lock()

    def _ensure_model(self) -> Any:
        if self._model is None:
            import onnxruntime as ort
            from kokoro_onnx import Kokoro

            # Idle threads must not spin: the voice usually shares the CPU with
            # a language model that is still writing the rest of the reply.
            options = ort.SessionOptions()
            options.add_session_config_entry("session.intra_op.allow_spinning", "0")
            session = ort.InferenceSession(
                str(self._dir / MODEL_FILE),
                options,
                providers=["CPUExecutionProvider"],
            )
            self._model = Kokoro.from_session(session, str(self._dir / VOICES_FILE))
        return self._model

    def synthesize(
        self,
        text: str,
        *,
        voice_id: str = _DEFAULT_VOICE_ID,
        speed: float = 1.0,
        output_format: str = "wav",
    ) -> TTSResult:
        """Synthesize English text with a Kokoro voice or one of our blends."""
        import soundfile as sf

        voice_id = voice_id or _DEFAULT_VOICE_ID
        if voice_id not in self.available_voices():
            raise ValueError(f"Unknown voice: {voice_id}")
        depth = _DEPTH.get(voice_id, 1.0)
        with self._lock:
            model = self._ensure_model()
            parts = _BLENDS.get(voice_id, {voice_id: 1.0})
            style = sum(
                model.get_voice_style(name) * weight for name, weight in parts.items()
            )
            audio, sample_rate = model.create(
                text,
                voice=style,
                speed=min(max(speed / depth, 0.5), 2.0),
                lang="en-us" if voice_id.startswith("a") else "en-gb",
            )
        sample_rate = round(sample_rate * depth)

        buf = io.BytesIO()
        sf.write(buf, audio, sample_rate, format=output_format.upper())
        return TTSResult(
            audio=buf.getvalue(),
            format=output_format,
            voice_id=voice_id,
            sample_rate=sample_rate,
            duration_seconds=len(audio) / sample_rate,
            metadata={"backend": self.backend_id},
        )

    def available_voices(self) -> List[str]:
        """Return the blended voices, then a selection of Kokoro's own."""
        return [
            *_BLENDS,
            "bm_daniel",
            "bm_george",
            "bm_lewis",
            "bm_fable",
            "bf_emma",
            "am_michael",
            "af_heart",
        ]

    def health(self) -> bool:
        """Check that the packages and both model files are present."""
        return all(
            importlib.util.find_spec(pkg) for pkg in ("kokoro_onnx", "soundfile")
        ) and all((self._dir / name).is_file() for name in (MODEL_FILE, VOICES_FILE))


__all__ = ["KokoroOnnxTTSBackend"]
