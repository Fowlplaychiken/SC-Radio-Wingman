"""Optional Windows media playback on the existing skill loop. No downloader or child process."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import timedelta
import os
from pathlib import Path
import random
from threading import Event
from urllib.parse import urlsplit

from sc_radio_sources import validate_feed_url

# Only reserve the package's search path while Wingman loads its dependencies.
# The native extension, COM apartment and media objects wait for first use.
if os.name == "nt":
    try:
        import winrt  # noqa: F401
    except ImportError:
        pass  # Source checkout or another architecture. mpv still works.


def _uri(value: str) -> str:
    if urlsplit(value).scheme.lower() == "https":
        if not validate_feed_url(value):
            raise ValueError("Expected direct public HTTPS audio")
        return value
    path = Path(value)
    if (not path.is_absolute() or not path.drive or path.drive.startswith("\\\\")
            or path.suffix.lower() not in {".wav", ".mp3"}
            or not path.is_file()):
        raise ValueError("Expected a selected local audio file")
    return path.as_uri()


class WindowsAudio:
    """Own one playlist and all its sources on the Wingman radio worker."""

    def __init__(self):
        self.player = self.playlist = self.runtime = None
        self.paths = []
        self.sources = []
        self.ended = Event()
        self.failed = Event()
        self.handlers = []

    @property
    def running(self):
        return self.player is not None and not (self.ended.is_set() or self.failed.is_set())

    def _append(self, path, index):
        from winrt.windows.foundation import Uri
        from winrt.windows.media.core import MediaSource
        from winrt.windows.media.playback import MediaPlaybackItem

        source = MediaSource.create_from_uri(Uri(_uri(path)))
        try:
            item = MediaPlaybackItem(source)
            if index == len(self.paths):
                self.playlist.items.append(item)
            else:
                self.playlist.items.insert_at(index, item)
        except Exception:
            source.close()
            raise
        self.sources.insert(index, source)
        self.paths.insert(index, path)

    async def start(self, sources, volume, shuffle=False):
        from winrt import runtime
        from winrt.windows.media.playback import MediaPlaybackList, MediaPlaybackState, MediaPlayer

        runtime.init_apartment(runtime.ApartmentType.MULTI_THREADED)
        self.runtime = runtime
        try:
            player = self.player = MediaPlayer()
            player.auto_play = False
            player.command_manager.is_enabled = False
            player.volume = volume / 100.0
            self.playlist = MediaPlaybackList()
            # Never share names, URLs or platform error strings with the model.
            loop = asyncio.get_running_loop()

            def finish(event):
                event.set()
                # WinRT invokes callbacks off-thread. Release COM where it was initialized.
                with suppress(RuntimeError):
                    loop.call_soon_threadsafe(self.close)

            self.handlers.append((player.remove_media_ended, player.add_media_ended(lambda *_: finish(self.ended))))
            self.handlers.append((player.remove_media_failed, player.add_media_failed(lambda *_: finish(self.failed))))
            paths = list(sources)
            if shuffle:
                random.shuffle(paths)
            for path in paths:
                self._append(path, len(self.paths))
            player.source = self.playlist
            player.play()
            async with asyncio.timeout(10):
                while self.running:
                    session = player.playback_session
                    if session.playback_state == MediaPlaybackState.PLAYING:
                        item = self.playlist.current_item
                        # Live radio may never expose a seek position.
                        if item is not None and len(item.video_tracks):
                            raise RuntimeError("Expected an audio source")
                        if (item is not None and 0 <= item.audio_tracks.selected_index < len(item.audio_tracks)
                                and (session.position > timedelta(0) or session.natural_duration == timedelta(0))):
                            return
                    await asyncio.sleep(0.05)
            raise RuntimeError("Audio unavailable")
        except BaseException:
            self.close()
            raise

    async def _until(self, condition):
        # Windows queues transport changes. Don't confirm the tap until the new
        # state is observable, and never resend if the result is uncertain.
        async with asyncio.timeout(2):
            while self.running:
                if condition():
                    return
                await asyncio.sleep(0.025)
        raise RuntimeError("Audio is stopped")

    async def command(self, *args):
        if not self.running:
            raise RuntimeError("Audio is stopped")
        p, queue = self.player, self.playlist
        if args == ("get_property", "pause"):
            from winrt.windows.media.playback import MediaPlaybackState
            return p.playback_session.playback_state == MediaPlaybackState.PAUSED
        if args == ("get_property", "playlist"):
            return [{"filename": path} for path in self.paths]
        if args == ("get_property", "path"):
            return self.paths[queue.current_item_index]
        if args == ("get_property", "playlist-pos"):
            return queue.current_item_index
        if args == ("get_property", "playlist-count"):
            return len(self.paths)
        if args[0] == "loadfile" and args[2] in {"insert-next", "append"}:
            position = queue.current_item_index + 1 if args[2] == "insert-next" else len(self.paths)
            self._append(args[1], position)
        elif args in (("playlist-next", "weak"), ("playlist-prev", "weak")):
            forward = args[0] == "playlist-next"
            target = queue.current_item_index + (1 if forward else -1)
            if not 0 <= target < len(self.paths):
                raise ValueError("No adjacent track")
            queue.move_to(target)
            await self._until(lambda: queue.current_item_index == target)
        elif args == ("seek", 0, "absolute"):
            p.playback_session.position = timedelta(0)
        elif args[:2] == ("set_property", "volume"):
            p.volume = args[2] / 100.0
        elif args[:2] == ("set_property", "mute"):
            p.is_muted = args[2]
        elif args[:2] == ("set_property", "pause"):
            from winrt.windows.media.playback import MediaPlaybackState
            if args[2]:
                p.pause()
                expected = MediaPlaybackState.PAUSED
            else:
                p.play()
                expected = MediaPlaybackState.PLAYING
            await self._until(lambda: p.playback_session.playback_state == expected)
        elif args[:2] == ("set", "loop-file"):
            p.is_looping_enabled = args[2] == "inf"
        elif args[:2] == ("set", "loop-playlist"):
            queue.auto_repeat_enabled = args[2] == "inf"
        else:
            raise ValueError("Unsupported audio request")

    def close(self):
        player, self.player = self.player, None
        for remove, token in self.handlers:
            with suppress(OSError, RuntimeError):
                remove(token)
        self.handlers.clear()
        if player is not None:
            with suppress(OSError, RuntimeError):
                player.pause()
            with suppress(OSError, RuntimeError):
                player.source = None
            with suppress(OSError, RuntimeError):
                player.close()
        self.playlist = None
        for source in self.sources:
            with suppress(OSError, RuntimeError):
                source.close()
        self.sources.clear()
        self.paths.clear()
        if self.runtime is not None:
            self.runtime.uninit_apartment()
            self.runtime = None
