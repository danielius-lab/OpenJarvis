"""The running version and update state shown in Settings."""

from __future__ import annotations

import os
import subprocess
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.server import update_status as module


@pytest.fixture
def install(tmp_path, monkeypatch):
    """A self-updating install whose main moved on by one merge."""
    repo, home = tmp_path / "repo", tmp_path / "home"
    repo.mkdir()
    home.mkdir()

    def git(*args):
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        done = subprocess.run(
            ["git", "-C", str(repo), *identity, *args],
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.strip()

    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "Merge pull request #18 from a/b")
    old = git("rev-parse", "HEAD")
    git("commit", "-q", "--allow-empty", "-m", "Merge pull request #20 from a/c")
    new = git("rev-parse", "HEAD")
    git("update-ref", "refs/remotes/origin/main", new)
    (repo / ".git" / "FETCH_HEAD").write_text("")
    monkeypatch.setattr(module, "_REPO", repo)
    monkeypatch.setattr(module, "get_config_dir", lambda: home)
    return repo, home, old, new


def _get():
    app = FastAPI()
    app.include_router(module.update_router)
    return TestClient(app).get("/v1/update").json()


def test_newest_version(install):
    _, home, _, new = install
    (home / "built-commit").write_text(new + "\n")
    # A failure from before the last good update no longer matters.
    (home / "update.log").write_text("x: update failed, trying again\n")
    status = _get()
    assert (status["pull_request"], status["state"]) == (20, "newest")


def test_update_on_its_way_and_failed(install):
    _, home, old, _ = install
    (home / "built-commit").write_text(old + "\n")
    log = home / "update.log"
    log.write_text("x: update failed, trying again\nx: updating\n")
    status = _get()
    assert (status["pull_request"], status["state"]) == (18, "updating")
    log.write_text("x: updating\nx: update failed, trying again in 10 minutes\n")
    assert _get()["state"] == "failed"


def test_nobody_looks_for_updates(install):
    # Asking then starts the updater again.
    repo, home, _, new = install
    (home / "built-commit").write_text(new + "\n")
    os.utime(repo / ".git" / "FETCH_HEAD", (0, 0))
    script = repo / ".devcontainer" / "autoupdate.sh"
    script.parent.mkdir()
    script.write_text(f"touch '{home}/watching'\n")
    assert _get()["state"] == "stalled"
    deadline = time.monotonic() + 10
    while not (home / "watching").exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert (home / "watching").exists()


def test_install_without_own_updates(install):
    assert _get() == {"version": None}
