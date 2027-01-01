"""The user's own ElevenLabs voice, spoken in front of the local one.

The local voice stays the backup: whenever ElevenLabs refuses or is slow,
:meth:`OnlineVoice.speak` returns ``None`` and the caller uses the local voice.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, Optional

import httpx

from openjarvis.core.paths import get_config_dir
from openjarvis.security.file_utils import secure_write_json
from openjarvis.speech.elevenlabs_tts import ElevenLabsError, ElevenLabsTTSBackend
from openjarvis.speech.tts import TTSResult

logger = logging.getLogger(__name__)

# The name under which the voice appears in the list of voices.
ONLINE_VOICE = "elevenlabs"

# Designed by the user on ElevenLabs. Another one can be set in Settings.
DEFAULT_ONLINE_VOICE_ID = "R0pyEeYAUmUCykqmWP8F"

# The quickest model, and at half the credits for each letter.
_MODEL = "eleven_flash_v2_5"

# Every sentence is made on its own, so without these each one gets a mood of
# its own. High stability and a fixed seed keep one even tone throughout.
_STEADY = {"stability": 0.95, "similarity_boost": 0.75, "style": 0.0}
_SEED = 7

# Waiting longer than this is worse than hearing the backup voice.
_TIMEOUT = httpx.Timeout(6.0, connect=3.0)

# How long to leave ElevenLabs alone after it refused, or was out of reach.
_REFUSED_PAUSE_S = 600.0
_TROUBLE_PAUSE_S = 30.0

# Short fixed replies, such as the greeting, are paid for only once.
_CACHE_SIZE = 32
_CACHE_MAX_CHARS = 200

_VOICE_ID = re.compile(r"^[A-Za-z0-9]{10,40}$")


def explain(exc: Exception) -> str:
    """Say in plain words why ElevenLabs did not speak."""
    status = getattr(exc, "status_code", 0)
    reason = getattr(exc, "reason", "")
    if "quota" in reason:
        return "This month's ElevenLabs credits are used up."
    if "permission" in reason:
        return "The key may not use Text to Speech. Turn that on for the key."
    if status == 401:
        return "ElevenLabs refused the key."
    if status == 404 or "voice_not_found" in reason:
        return "ElevenLabs can't find this voice in the account the key is from."
    if status in (400, 402, 403):
        return "Your ElevenLabs plan doesn't allow this voice here."
    if status == 429:
        return "ElevenLabs is busy right now."
    return "ElevenLabs could not be reached."


class OnlineVoice:
    """Settings, cache and backoff for the user's ElevenLabs voice."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self._path = path or get_config_dir() / "voices" / "elevenlabs.json"
        self._client = httpx.Client(timeout=_TIMEOUT)
        self._lock = threading.Lock()
        self._cache: OrderedDict[tuple, TTSResult] = OrderedDict()
        self._paused_until = 0.0
        self._problem = ""
        self._key, self._voice_id = self._load()

    def _load(self) -> tuple[str, str]:
        saved: Dict[str, Any] = {}
        try:
            saved = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            logger.warning("Could not read the ElevenLabs settings")
        return (
            saved.get("api_key") or os.environ.get("ELEVENLABS_API_KEY", ""),
            saved.get("voice_id") or DEFAULT_ONLINE_VOICE_ID,
        )

    @property
    def is_set(self) -> bool:
        """Whether a key is known."""
        return bool(self._key)

    def status(self) -> Dict[str, Any]:
        """Describe the voice for the Settings page, never including the key."""
        return {
            "set": self.is_set,
            "voice_id": self._voice_id,
            "problem": self._problem,
        }

    def _request(self, key: str, voice_id: str, text: str, speed: float) -> TTSResult:
        backend = ElevenLabsTTSBackend(
            api_key=key,
            model=_MODEL,
            post=self._client.post,
            voice_settings=_STEADY,
            seed=_SEED,
        )

        def ask() -> TTSResult:
            return backend.synthesize(
                text, voice_id=voice_id, speed=speed, output_format="mp3"
            )

        try:
            return ask()
        except ElevenLabsError as exc:
            # One more try when it is only busy, so that the backup voice doesn't
            # cut in halfway through a reply.
            if exc.status_code != 429 and exc.status_code < 500:
                raise
            time.sleep(0.3)
            return ask()

    def save(self, api_key: str, voice_id: str = "") -> None:
        """Try the key and the voice for real, then keep them.

        Raises ``ValueError`` with a plain explanation when they don't work.
        """
        api_key = api_key.strip() or self._key
        voice_id = voice_id.strip() or self._voice_id
        if not api_key:
            raise ValueError("Paste your ElevenLabs key first.")
        if not _VOICE_ID.match(voice_id):
            raise ValueError("That does not look like an ElevenLabs voice ID.")
        try:
            self._request(api_key, voice_id, "Hello.", 1.0)
        except ElevenLabsError as exc:
            raise ValueError(explain(exc)) from None
        except ValueError:
            raise ValueError("That does not look like an ElevenLabs key.") from None
        secure_write_json(self._path, {"api_key": api_key, "voice_id": voice_id})
        with self._lock:
            self._key, self._voice_id = api_key, voice_id
            self._cache.clear()
            self._paused_until, self._problem = 0.0, ""

    def speak(self, text: str, speed: float = 1.0) -> Optional[TTSResult]:
        """Return the spoken text, or ``None`` when the backup should speak."""
        with self._lock:
            key, voice_id = self._key, self._voice_id
            if not key:
                return None
            cached = self._cache.get((voice_id, text, speed))
            if cached is not None:
                self._cache.move_to_end((voice_id, text, speed))
                return cached
            if time.monotonic() < self._paused_until:
                return None
        try:
            result = self._request(key, voice_id, text, speed)
        except Exception as exc:
            status = getattr(exc, "status_code", 0)
            refused = 400 <= status < 500 and status != 429
            logger.warning("ElevenLabs did not speak: %s", exc)
            with self._lock:
                if (key, voice_id) == (self._key, self._voice_id):
                    self._problem = explain(exc)
                    self._paused_until = time.monotonic() + (
                        _REFUSED_PAUSE_S if refused else _TROUBLE_PAUSE_S
                    )
            return None
        with self._lock:
            if (key, voice_id) == (self._key, self._voice_id):
                self._problem = ""
                if len(text) <= _CACHE_MAX_CHARS:
                    self._cache[(voice_id, text, speed)] = result
                    if len(self._cache) > _CACHE_SIZE:
                        self._cache.popitem(last=False)
        return result


__all__ = ["DEFAULT_ONLINE_VOICE_ID", "ONLINE_VOICE", "OnlineVoice", "explain"]
