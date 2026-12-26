"""Keeps long unattended runs going: no idle sleep, and a time limit that also counts time asleep.

A Mac that nobody touches goes to sleep in the middle of a script. The model's connection is then dead, and the clock that
asyncio and the HTTP clients use stands still while the machine sleeps, so their own time limits do not end the wait.
"""

import asyncio
import contextlib
import logging
import os
import shutil
import subprocess
import sys
import time
from typing import AsyncIterator, Optional

logger = logging.getLogger("ProcessArchitect.LongCalls")

_CHECK_EVERY_SECONDS = 5.0


def keep_awake() -> Optional[subprocess.Popen]:
    """Stops macOS from going to sleep on its own until this process ends. Closing the lid still puts it to sleep.

    Does nothing on other systems, or when KEEP_AWAKE is set to 0, false or no."""
    if os.environ.get("KEEP_AWAKE", "").strip().lower() in ("0", "false", "no") or sys.platform != "darwin":
        return None
    tool = shutil.which("caffeinate")
    if not tool:
        return None
    try:
        return subprocess.Popen(
            [tool, "-i", "-w", str(os.getpid())],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        )
    except OSError as e:
        logger.warning("Could not keep the computer awake: %s", e)
        return None


@contextlib.asynccontextmanager
async def wall_clock_limit(seconds: float) -> AsyncIterator[None]:
    """Raises TimeoutError once `seconds` of real time have passed, including any time the computer was asleep."""
    loop = asyncio.get_running_loop()
    deadline = time.time() + seconds
    async with asyncio.timeout(seconds) as limit:
        def check() -> None:
            nonlocal timer
            if limit.expired():
                return
            if time.time() >= deadline:
                limit.reschedule(loop.time())
            else:
                timer = loop.call_later(_CHECK_EVERY_SECONDS, check)

        timer = loop.call_later(_CHECK_EVERY_SECONDS, check)
        try:
            yield
        finally:
            timer.cancel()
