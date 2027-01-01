"""Turn Jarvis off when nobody uses him, so his free hours last.

Only in a GitHub codespace: a running one uses up hours, also while nobody
talks to Jarvis. GitHub does not count talking to him as use of the codespace,
so its own timer says little about whether he is needed.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any, Dict

import httpx
from fastapi import APIRouter, HTTPException

from openjarvis.core.paths import get_config_dir

logger = logging.getLogger(__name__)

power_router = APIRouter(prefix="/v1/power", tags=["power"])

QUIET_SECONDS = 10 * 60
_CHECK_SECONDS = 30
# Asking him something or changing his settings. Not here: the open page asking
# how he is, and speech, which a microphone in a noisy room sends all day.
_USE_PATHS = (
    "/v1/chat",
    "/v1/apps",
    "/v1/connectors",
    "/v1/reminders",
    "/api/research",
)


class Power:
    """Knows when Jarvis was last used and can stop his codespace."""

    def __init__(self) -> None:
        self.last_use = time.monotonic()
        self.answering = 0
        # Whether GitHub accepted the last request to stop; None: never asked.
        self.allowed: bool | None = None

    @property
    def codespace(self) -> str:
        return os.environ.get("CODESPACE_NAME", "")

    def used(self) -> None:
        self.last_use = time.monotonic()

    def quiet(self) -> bool:
        return not self.answering and time.monotonic() - self.last_use >= QUIET_SECONDS

    def turn_off(self) -> bool:
        """Ask GitHub to stop this codespace; whether it agreed."""
        # The codespace's own token may not be allowed to do this. The other
        # one is made by the user and can only start and stop codespaces.
        for name in ("JARVIS_POWER_KEY", "GITHUB_TOKEN"):
            key = os.environ.get(name)
            if not key:
                continue
            try:
                answer = httpx.post(
                    f"https://api.github.com/user/codespaces/{self.codespace}/stop",
                    headers={
                        "Authorization": f"Bearer {key}",
                        "Accept": "application/vnd.github+json",
                    },
                    timeout=20,
                )
            except httpx.HTTPError as exc:
                logger.warning("Could not ask GitHub to stop Jarvis: %s", exc)
                return False
            if answer.is_success:
                self.allowed = True
                return True
            logger.warning("GitHub refused %s: %s", name, answer.status_code)
        self.allowed = False
        return False

    def check(self) -> None:
        """Turn off after a quiet time, but never in the middle of an update."""
        if not self.quiet() or _updating():
            return
        logger.info("Nobody needs Jarvis; turning him off")
        self.turn_off()
        self.used()  # If he is still here, do not ask again right away.


power = Power()


def _updating() -> bool:
    """Whether ``.devcontainer/update.sh`` holds its lock."""
    import fcntl  # Not on Windows, where there are no codespaces either.

    try:
        with open(get_config_dir() / "update.lock") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return False


class UseMiddleware:
    """Notes when Jarvis is used, until the end of a long answer."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        path, method = scope.get("path", ""), scope.get("method")
        opened = method == "GET" and path == "/" and not _is_page_check(scope)
        asked = path.startswith(_USE_PATHS) and method not in ("GET", "OPTIONS")
        if scope["type"] != "http" or not (opened or asked):
            await self.app(scope, receive, send)
            return
        power.used()
        power.answering += 1
        try:
            await self.app(scope, receive, send)
        finally:
            power.answering -= 1
            power.used()


def _is_page_check(scope: Any) -> bool:
    """An open page looks every 30 seconds if there is a newer one."""
    headers = dict(scope.get("headers", []))
    return headers.get(b"sec-fetch-mode", b"navigate") != b"navigate"


def start_watching() -> None:
    """Begin turning Jarvis off when quiet; does nothing outside a codespace."""
    if not power.codespace:
        return

    def watch() -> None:
        while True:
            time.sleep(_CHECK_SECONDS)
            try:
                power.check()
            except Exception:
                logger.exception("Could not check whether Jarvis is needed")

    threading.Thread(target=watch, name="jarvis-power", daemon=True).start()


@power_router.get("")
def power_status() -> Dict[str, Any]:
    """Whether Jarvis can turn off, and after how many quiet minutes."""
    return {
        "available": bool(power.codespace),
        "minutes": QUIET_SECONDS // 60,
        "allowed": power.allowed,
    }


@power_router.post("/off")
def power_off() -> Dict[str, bool]:
    """Turn Jarvis off now."""
    if not power.codespace:
        raise HTTPException(status_code=404, detail="Only in a codespace")
    if not power.turn_off():
        raise HTTPException(status_code=502, detail="GitHub did not allow it")
    return {"stopping": True}
