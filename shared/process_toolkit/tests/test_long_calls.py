import asyncio
import subprocess
import time

import pytest

from process_toolkit import long_calls


def _run_limited(seconds, work):
    async def go():
        async with long_calls.wall_clock_limit(seconds):
            await asyncio.sleep(work)
            return "done"

    return asyncio.run(go())


def test_limit_lets_a_quick_call_finish_and_ends_a_slow_one():
    assert _run_limited(5, 0) == "done"
    with pytest.raises(TimeoutError):
        _run_limited(0.05, 5)


def test_limit_counts_the_time_the_computer_was_asleep(monkeypatch):
    monkeypatch.setattr(long_calls, "_CHECK_EVERY_SECONDS", 0.05)
    real, begun = time.time, time.monotonic()
    monkeypatch.setattr(long_calls.time, "time", lambda: real() + (3600 if time.monotonic() - begun > 0.1 else 0))
    with pytest.raises(TimeoutError):
        _run_limited(420, 10)
    assert time.monotonic() - begun < 5


@pytest.mark.parametrize("platform, setting, started", [("darwin", "", True), ("darwin", "0", False), ("linux", "", False)])
def test_keep_awake_only_on_a_mac_and_only_if_wanted(monkeypatch, platform, setting, started):
    calls = []
    monkeypatch.setattr(long_calls.sys, "platform", platform)
    monkeypatch.setattr(long_calls.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kwargs: calls.append(cmd))
    monkeypatch.setenv("KEEP_AWAKE", setting)
    long_calls.keep_awake()
    assert bool(calls) is started and all(c[1:3] == ["-i", "-w"] for c in calls)
