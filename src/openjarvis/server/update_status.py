"""Which version of Jarvis runs, and whether a newer one is on its way.

Only for installs that update themselves (``.devcontainer/autoupdate.sh``).
"""

from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter

from openjarvis.core.paths import get_config_dir

update_router = APIRouter(prefix="/v1/update", tags=["update"])

_REPO = Path(__file__).resolve().parents[3]
# The updater looks every minute, but not while it is installing something.
_STALLED_SECONDS = 15 * 60


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(_REPO), *args], capture_output=True, text=True, timeout=10
    )


def _watch_again() -> None:
    """Start looking for updates; ends by itself if something already does."""
    script = _REPO / ".devcontainer" / "autoupdate.sh"
    if not script.is_file():
        return
    with open(get_config_dir() / "update.log", "ab") as log:
        subprocess.Popen(
            ["bash", str(script)],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )


def _state(built: str) -> str:
    try:
        checked = (_REPO / ".git" / "FETCH_HEAD").stat().st_mtime
    except OSError:
        checked = 0.0
    try:
        log = (get_config_dir() / "update.log").read_text(errors="replace")
    except OSError:
        log = ""
    # 0: main is part of the running version; 1: it is not; else git failed.
    missing = _git("merge-base", "--is-ancestor", "origin/main", built).returncode
    if missing == 1 and "update failed" in log.rstrip().rpartition("\n")[2]:
        return "failed"
    if time.time() - checked > _STALLED_SECONDS:
        _watch_again()
        return "stalled"
    return {0: "newest", 1: "updating"}.get(missing, "unknown")


@update_router.get("")
def update_status() -> Dict[str, Any]:
    """Report the running version; ``version`` is null when not self-updating."""
    try:
        built = (get_config_dir() / "built-commit").read_text().strip()
        shown = _git("log", "-1", "--format=%h%n%cI%n%s", built, "--")
        if not built or shown.returncode != 0:
            return {"version": None}
        commit, date, subject = shown.stdout.rstrip("\n").split("\n", 2)
        merged = re.match(r"Merge pull request #(\d+)", subject)
        return {
            "version": commit,
            "date": date,
            "pull_request": int(merged.group(1)) if merged else None,
            "state": _state(built),
        }
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {"version": None}
