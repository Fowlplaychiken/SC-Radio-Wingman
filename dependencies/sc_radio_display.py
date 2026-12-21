"""Display-only song tags from the current mpv process, never file or stream names."""

from __future__ import annotations

import asyncio
import json
import re
import unicodedata
from contextlib import suppress


_UNSAFE = re.compile(
    r"[<>{}@=\\/]|://|www\.|(?:^|\s)\S+\.[a-z][a-z0-9-]+(?:\b|$)|\b[0-9a-f]{32,}\b|"
    r"\b(?:authorization|bearer|password|secret|token)\s*[: ]", re.I
)


def display_text(text, limit=96):
    if type(text) is not str or not 1 <= len(text) <= 512 or not text.isprintable():
        return None
    text = " ".join(unicodedata.normalize("NFC", text).split())
    if not any(c.isalnum() for c in text) or _UNSAFE.search(unicodedata.normalize("NFKC", text)):
        return None
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def song_label(tags):
    """Only accept explicit stream title or title/artist tags, never media-title.

    The latter can fall back to a private filename when a track has no tags.
    """
    if type(tags) is not dict or len(tags) > 512:
        return None
    fields = {key.casefold(): value for key, value in tags.items() if type(key) is str}
    for key in ("icy-title", "streamtitle", "stream-title"):
        if key in fields:
            return display_text(fields[key])
    title = display_text(fields.get("title"))
    artist = display_text(fields.get("artist"))
    if not title or not artist or artist.casefold() in title.casefold():
        return title
    return display_text(artist + " — " + title)


class TitleFeed:
    """One lazy, independent, read-only mpv subscription while screens are sampling."""

    def __init__(self):
        self.title = None
        self._task = None
        self._until = self._retry_after = 0.0

    def sample(self, address, connect):
        if not address:
            return None
        now = asyncio.get_running_loop().time()
        self._until = now + 12
        if self._task is None or self._task.done():
            if now < self._retry_after:
                return None
            self.title = None
            self._task = asyncio.create_task(self._observe(address, connect))
        return self.title

    async def _observe(self, address, connect):
        writer = None
        loop = asyncio.get_running_loop()
        try:
            async with asyncio.timeout(1.5):
                reader, writer = await connect(address)
                writer.write(b'{"command":["observe_property",1,"metadata"],"request_id":1}\n')
                await writer.drain()
            while (remaining := self._until - loop.time()) > 0:
                try:
                    raw = await asyncio.wait_for(reader.readline(), remaining)
                except TimeoutError:
                    continue
                if not raw or len(raw) > 65536:
                    break
                event = json.loads(raw)
                if type(event) is not dict or event.get("event") == "shutdown":
                    break
                if event.get("request_id") == 1 and event.get("error") != "success":
                    break
                if event.get("event") in ("start-file", "end-file"):
                    self.title = None
                if (event.get("event") == "property-change" and event.get("id") == 1
                        and event.get("name") == "metadata"):
                    self.title = song_label(event.get("data"))
        except (OSError, ValueError, TimeoutError, RecursionError, RuntimeError):
            pass  # A missing or malformed optional tag must never interrupt playback.
        finally:
            self.title = None
            self._retry_after = loop.time() + 5
            if writer is not None:
                writer.close()

    async def close(self):
        if self._task is not None:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
        self.title = self._task = None
        self._until = self._retry_after = 0.0
