"""Optional per-player audio attenuation. No microphone, game, system mixer or account access."""

import asyncio
import ctypes
import os
from contextlib import suppress


# A local, session-scoped, one-way request. No user, voice or channel data.
EVENTS = (("silence", 0.0), ("lower", 0.25))


def _event_open():
    if os.name != "nt":
        return lambda _: False
    from ctypes import wintypes as w
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    get = kernel.OpenEventW
    get.argtypes = (w.DWORD, w.BOOL, w.LPCWSTR)
    get.restype = w.HANDLE
    wait = kernel.WaitForSingleObject
    wait.argtypes = (w.HANDLE, w.DWORD)
    wait.restype = w.DWORD
    close = kernel.CloseHandle
    close.argtypes = (w.HANDLE,)
    close.restype = w.BOOL

    def active(mode):
        # Do not retain a handle. A disconnected companion must release its request.
        handle = get(0x00100000, False, "Local\\VerseMFD.RadioFocus.v1." + mode)
        if not handle:
            return False
        try:
            return wait(handle, 0) == 0
        finally:
            close(handle)

    return active


class RadioFocus:
    """Compute fades from the current user setting, never from yesterday's volume."""

    def __init__(self):
        self.gain = 1.0
        self.call_active = False
        self._task = None
        self._until = 0.0
        self._held = 1.0

    def level(self, volume):
        return round(max(0, min(100, volume)) * self.gain)

    def step(self, requested, now, elapsed):
        if requested < 1:
            self._held, self._until = requested, now + 0.65
        target = self._held if now < self._until else 1.0
        if target < self.gain:
            self.gain = max(target, self.gain - elapsed / 0.22)
        else:
            self.gain = min(target, self.gain + elapsed / 0.8)

    def start(self, radio, active=None):
        if active is None:
            if os.name != "nt":
                active = lambda _: False
            else:
                active = _event_open()
        self._task = asyncio.create_task(self._run(radio, active))

    async def _run(self, radio, active):
        loop = asyncio.get_running_loop()
        last = loop.time()
        retry = False
        mix = getattr(radio, "mix", None)
        while not radio.closed and (radio.player.running or (mix and mix.active)):
            await asyncio.sleep(0.08 if self.gain < 1 else 0.12)
            async with radio.lock:
                if radio.closed:
                    break
                now = loop.time()
                volume = radio._volume()
                before = self.level(volume)
                requested = next((gain for key, gain in EVENTS if active(key)), 1.0)
                self.call_active = requested < 1
                if mix and mix.active:
                    if radio._setting("discord_ducking") is not True:
                        requested = 1.0
                    if mix.speaking:
                        requested = min(requested, 0.24)
                self.step(requested, now, min(now - last, 0.16))
                last = now
                after = self.level(volume)
                if not radio.player.running:
                    retry = True
                    continue
                if before == after and not retry:
                    continue
                try:
                    await radio.player.command("set_property", "volume", after)
                    retry = False
                except (OSError, RuntimeError, TimeoutError):
                    # Absolute levels are idempotent. Re-evaluate the user's setting
                    # before the next update instead of replaying an old command.
                    retry = True
            if retry:
                await asyncio.sleep(1)
        self.gain = 1.0

    async def stop(self):
        if self._task is not None:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
        self._task = None
        self.gain = self._held = 1.0
        self.call_active = False
        self._until = 0.0
