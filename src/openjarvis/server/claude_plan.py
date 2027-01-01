"""Let hard questions use the spare part of the user's own Claude plan.

This runs the official Claude Code program, which the user installed and signed
in to themselves (``.devcontainer/claude.sh login``). Jarvis never sees, asks for
or stores that sign-in. Only for the one person whose plan it is: anyone else
needs an API key.

Most of the plan belongs to the user, so Jarvis keeps count of his own questions
and stops early when the whole plan, however it was used, fills up.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, AsyncIterator, Dict, Sequence

from openjarvis.core.paths import get_config_dir
from openjarvis.core.types import Message

logger = logging.getLogger(__name__)

MODEL = "claude-sonnet-5-6"
DAILY_LIMIT = 30
# How full the plan may be, by anyone's use, before Jarvis leaves the rest alone.
WEEK_LIMIT = 0.70
SESSION_LIMIT = 0.80  # The five-hour window.

# How long he may take to begin and to finish, in seconds.
START_SECONDS = 12.0
SPOKEN_START_SECONDS = 6.0  # Silence feels much longer in a conversation.
_TOTAL_SECONDS = 90.0
_STATUS_SECONDS = 10.0
# After a failure the free brain is used for a while, so that not every hard
# question has to wait for the same problem again.
_PAUSE_SECONDS = 300.0
_SIGNED_IN_SECONDS = 600.0
_SIGNED_OUT_SECONDS = 60.0

HAND_OVER = "LOOK_UP"
HAND_OVER_RULES = (
    "You cannot use the internet, the user's computer or reminders yourself, but a "
    "helper can. When a good answer needs weather, news, prices, opening hours or "
    "other facts that may have changed, or when the user wants something done, reply "
    f"with only the word {HAND_OVER} and nothing else, and the helper takes over."
)
CUT_OFF = " Sorry, I lost my train of thought there. Please ask me again."

# Everything else stays out, above all keys: with an API key in its environment
# Claude Code would bill that key instead of using the plan.
_KEPT_ENVIRONMENT = (
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "TMPDIR",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "no_proxy",
    "SSL_CERT_FILE",
    "NODE_EXTRA_CA_CERTS",
)


class HandOver(Exception):
    """Claude says that the question needs something he cannot do here."""


def program() -> str | None:
    """Where Claude Code is installed, if it is."""
    own = Path.home() / ".local" / "bin" / "claude"
    return shutil.which("claude") or (str(own) if own.is_file() else None)


def _environment() -> Dict[str, str]:
    kept = {k: os.environ[k] for k in _KEPT_ENVIRONMENT if k in os.environ}
    return {
        **kept,
        # The same folder as in claude.sh. It survives a rebuilt codespace.
        "CLAUDE_CONFIG_DIR": str(get_config_dir() / "claude"),
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "CLAUDE_CODE_MAX_RETRIES": "1",
        "DISABLE_AUTOUPDATER": "1",
    }


def _arguments(system: str) -> list[str]:
    """One answer from Claude: no tools, no files, nothing saved."""
    return [
        "-p",
        "--model",
        MODEL,
        "--effort",
        "low",
        f"--system-prompt={system}",
        "--tools",
        "",
        "--strict-mcp-config",
        "--setting-sources",
        "",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-partial-messages",
    ]


class Usage:
    """What Jarvis used today, and how full the plan was when last heard."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self._path or get_config_dir() / "claude-usage.json"

    def _read(self) -> Dict[str, Any]:
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            return saved if isinstance(saved, dict) else {}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            # Better no Claude today than a limit that was forgotten.
            return {"day": datetime.now().date().isoformat(), "used": DAILY_LIMIT}

    def _write(self, content: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".part")
        part.write_text(json.dumps(content), encoding="utf-8")
        part.replace(self.path)

    @staticmethod
    def _used(saved: Dict[str, Any], today: str) -> int:
        return int(saved.get("used", 0)) if saved.get("day") == today else 0

    @staticmethod
    def _window(saved: Dict[str, Any], name: str) -> float | None:
        """How full a window is, or None when unknown or already reset."""
        window = saved.get(name) or {}
        if window.get("resets", 0) <= time.time():
            return None
        return float(window.get("full", 0))

    def today(self, now: datetime) -> int:
        return self._used(self._read(), now.date().isoformat())

    def week(self) -> float | None:
        return self._window(self._read(), "seven_day")

    def _limit(self, saved: Dict[str, Any], today: str) -> str:
        if saved.get("stopped_until", 0) > time.time():
            return "plan"
        if (self._window(saved, "seven_day") or 0) >= WEEK_LIMIT:
            return "week"
        if (self._window(saved, "five_hour") or 0) >= SESSION_LIMIT:
            return "session"
        return "day" if self._used(saved, today) >= DAILY_LIMIT else ""

    def limit(self, now: datetime) -> str:
        """Which limit is reached: ``day``, ``week``, ``session``, ``plan`` or none."""
        return self._limit(self._read(), now.date().isoformat())

    def take(self, now: datetime) -> bool:
        """Count one question, if there is still room for it."""
        today = now.date().isoformat()
        with self._lock:
            saved = self._read()
            if self._limit(saved, today):
                return False
            used = self._used(saved, today) + 1
            self._write({**saved, "day": today, "used": used})
            return True

    def heard(self, info: Dict[str, Any]) -> None:
        """Remember what Claude Code says about the whole plan."""
        with self._lock:
            saved = self._read()
            for name, window in (info.get("unifiedWindows") or {}).items():
                if not isinstance(window, dict):
                    continue
                full, resets = window.get("utilization"), window.get("resetsAt")
                if isinstance(full, (int, float)) and isinstance(resets, (int, float)):
                    saved[name] = {"full": full, "resets": resets}
            if info.get("status") == "rejected" or info.get("isUsingOverage"):
                # Never go on into usage that costs extra.
                resets = info.get("resetsAt")
                known = isinstance(resets, (int, float)) and resets > time.time()
                saved["stopped_until"] = resets if known else time.time() + 3600
            self._write(saved)


usage = Usage()

_signed_in: tuple[bool, float] = (False, 0.0)  # The answer, and until when.
_paused_until = 0.0


async def _stop(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        try:
            process.kill()
        except ProcessLookupError:
            pass
        await process.wait()


async def signed_in(fresh: bool = False) -> bool:
    """Ask Claude Code whether the user is signed in to it."""
    global _signed_in, _paused_until
    was, until = _signed_in
    if not fresh and time.monotonic() < until:
        return was
    found, is_in = program(), False
    if found:
        process = None
        try:
            process = await asyncio.create_subprocess_exec(
                found,
                "auth",
                "status",
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                env=_environment(),
            )
            out, _ = await asyncio.wait_for(process.communicate(), _STATUS_SECONDS)
            is_in = json.loads(out).get("loggedIn") is True
        except (OSError, ValueError, AttributeError, asyncio.TimeoutError) as exc:
            logger.warning("Could not ask Claude Code who is signed in: %s", exc)
        finally:
            if process:
                await _stop(process)
    if is_in and not was:
        _paused_until = 0.0  # Just signed in, so what went wrong before is over.
    seconds = _SIGNED_IN_SECONDS if is_in else _SIGNED_OUT_SECONDS
    _signed_in = (is_in, time.monotonic() + seconds)
    return is_in


async def ready(now: datetime) -> bool:
    """Whether a hard question may go to Claude now."""
    if time.monotonic() < _paused_until or not program() or usage.limit(now):
        return False
    return await signed_in()


async def status(now: datetime) -> Dict[str, Any]:
    """What the Settings page shows. Nothing about the account itself."""
    installed = program() is not None
    week = usage.week()
    return {
        "installed": installed,
        "signed_in": installed and await signed_in(fresh=True),
        "used_today": usage.today(now),
        "daily_limit": DAILY_LIMIT,
        "week_percent": None if week is None else round(week * 100),
        "week_limit": round(WEEK_LIMIT * 100),
        "limit": usage.limit(now),
        "paused": time.monotonic() < _paused_until,
    }


def _conversation(messages: Sequence[Message]) -> tuple[str, str]:
    """The rules, and the conversation as one text to answer."""
    # Kept short in the same way as for Groq.
    from openjarvis.server.cloud_router import _recent, _to_openai_msgs

    recent = _recent(_to_openai_msgs(messages))
    system = "\n\n".join(m["content"] for m in recent if m["role"] == "system")
    *before, last = [m for m in recent if m["role"] != "system"]
    if not before:
        return system, last["content"]
    names = {"assistant": "You"}
    lines = [f"{names.get(m['role'], 'User')}: {m['content']}" for m in before]
    return system, (
        "The conversation until now:\n\n"
        + "\n\n".join(lines)
        + f"\n\nAnswer what the user says now:\n\n{last['content']}"
    )


async def _events(process: asyncio.subprocess.Process) -> AsyncIterator[Dict[str, Any]]:
    async for line in process.stdout:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


async def _text(process: asyncio.subprocess.Process) -> AsyncIterator[str]:
    """The words of the answer as they come. Raises when there is no answer."""
    async for event in _events(process):
        kind = event.get("type")
        if kind == "stream_event":
            delta = (event.get("event") or {}).get("delta") or {}
            if delta.get("type") == "text_delta" and delta.get("text"):
                yield delta["text"]
        elif kind == "rate_limit_event":
            usage.heard(event.get("rate_limit_info") or {})
        elif kind == "result":
            if event.get("is_error"):
                # Its own words, such as "Not logged in" or "limit reached".
                raise RuntimeError(str(event.get("result") or "error")[:200])
            return
    raise RuntimeError("Claude Code stopped before the answer was finished")


async def stream(
    messages: Sequence[Message], now: datetime, start_seconds: float = START_SECONDS
) -> AsyncIterator[str]:
    """Answer with Claude, who must begin within *start_seconds*.

    Raises before the first word when he cannot, so that the free brain can
    answer instead, and :class:`HandOver` when he asks for that himself.
    """
    global _paused_until, _signed_in
    found = program()
    if not found or not usage.take(now):
        raise RuntimeError("Claude is not available")
    system, prompt = _conversation(messages)
    folder = get_config_dir() / "claude-empty"  # So that there is nothing to read.
    process, said, held = None, False, ""
    begun = time.monotonic()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        process = await asyncio.create_subprocess_exec(
            found,
            *_arguments(system),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env=_environment(),
            cwd=folder,
            limit=4 * 1024 * 1024,  # A whole answer comes as one line too.
        )
        process.stdin.write(prompt.encode())
        process.stdin.close()
        words = _text(process)
        while True:
            left = (_TOTAL_SECONDS if said else start_seconds) + begun
            try:
                word = await asyncio.wait_for(anext(words), left - time.monotonic())
            except StopAsyncIteration:
                break
            if said:
                yield word
                continue
            held += word
            start = held.strip()
            if start.startswith(HAND_OVER):
                raise HandOver
            if start and not HAND_OVER.startswith(start):
                said = True
                yield held
        if not said:
            if not held.strip():
                raise RuntimeError("Claude gave an empty answer")
            said = True
            yield held
    except HandOver:
        raise
    except Exception as exc:
        # The text of a timeout is empty, so name the kind too.
        logger.warning("Claude did not answer (%s: %s)", type(exc).__name__, exc)
        _paused_until = time.monotonic() + _PAUSE_SECONDS
        _signed_in = (False, 0.0)  # Look again: the sign-in may have ended.
        if not said:
            raise
        yield CUT_OFF
    finally:
        if process:
            await _stop(process)
