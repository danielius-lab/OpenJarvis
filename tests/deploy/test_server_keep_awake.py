"""The always-on server starts Jarvis again when he stops answering."""

import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("bash", "flock", "pkill")),
    reason="needs Linux tools",
)


@pytest.fixture
def server(tmp_path):
    """A copy whose start.sh only notes that it ran; curl answers from a file."""
    for folder in ("deploy/server", ".devcontainer", "bin"):
        (tmp_path / folder).mkdir(parents=True)
    script = tmp_path / "deploy/server/keep-awake.sh"
    script.write_text((ROOT / "deploy/server/keep-awake.sh").read_text())
    (tmp_path / ".devcontainer/start.sh").write_text(f"echo x >>'{tmp_path}/starts'\n")
    for name, body in (
        ("curl", f"test -e '{tmp_path}/healthy'"),
        ("pkill", "exit 1"),  # Never touch a real Jarvis on this computer.
    ):
        tool = tmp_path / "bin" / name
        tool.write_text(f"#!/bin/sh\n{body}\n")
        tool.chmod(0o755)
    processes = []

    def run():
        processes.append(
            subprocess.Popen(
                ["bash", str(script)],
                env={
                    **os.environ,
                    "PATH": f"{tmp_path}/bin:{os.environ['PATH']}",
                    "OPENJARVIS_HOME": str(tmp_path),
                    "JARVIS_CHECK_SECONDS": "0.05",
                },
                start_new_session=True,
            )
        )
        return tmp_path

    yield tmp_path, run
    for process in processes:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()


def _starts(path, wanted, seconds=10.0):
    deadline = time.monotonic() + seconds
    while True:
        log = path / "starts"
        count = len(log.read_text().split()) if log.exists() else 0
        if count >= wanted or time.monotonic() > deadline:
            return count
        time.sleep(0.02)


def test_starts_again_only_when_silent(server):
    path, run = server
    (path / "healthy").touch()
    run()
    assert _starts(path, 1) == 1
    assert _starts(path, 2, seconds=1) == 1
    (path / "healthy").unlink()
    assert _starts(path, 2) >= 2


def test_leaves_him_alone_during_an_update(server):
    path, run = server
    with subprocess.Popen(
        ["flock", str(path / "update.lock"), "sleep", "60"], start_new_session=True
    ) as update:
        time.sleep(0.3)
        run()
        assert _starts(path, 1, seconds=1) == 0
        os.killpg(update.pid, signal.SIGKILL)
    assert _starts(path, 1) >= 1
