"""Optional loopback adapter for original instrumentals. No provider is enabled by default."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import re
import wave
from contextlib import suppress
from datetime import datetime, timezone
from uuid import uuid4

from sc_radio_library import _directory, file_id

MIB = 1024 * 1024
MAX_REPLY = 48 * MIB
BRIEFS = (
    ("calm", "Instrumental space ambient, glass bells, low pulse, 76 BPM"),
    ("cruise", "Instrumental cosmic disco, warm analog keys, syncopated bass, 110 BPM"),
    ("energy", "Instrumental electronic breakbeat, tight brass stabs, 144 BPM"),
    ("calm", "Instrumental dub, brushed percussion, tremolo guitar, 80 BPM"),
    ("cruise", "Instrumental space jazz, electric piano, light drums, 104 BPM"),
    ("energy", "Instrumental driving synth rock, bass guitar, live drums, 136 BPM"),
)


def config(library):
    path = library.root / "studio.json"
    if not path.exists():
        return None
    if path.resolve() != path or path.stat().st_size > 2048:
        raise ValueError("Invalid studio settings.")
    spec = json.loads(path.read_text(encoding="utf-8-sig"))
    limits = {"port": (1024, 65535), "daily_tracks": (1, 12),
              "cache_mib": (48, 1024), "max_cents_per_track": (0, 500)}
    if (not isinstance(spec, dict) or spec.get("originals_with_replay_rights") is not True
            or type(spec.get("automatic")) is not bool
            or set(spec) != set(limits) | {"originals_with_replay_rights", "automatic"}
            or any(type(spec[k]) is not int or not lo <= spec[k] <= hi for k, (lo, hi) in limits.items())):
        raise ValueError("Invalid studio settings.")
    return spec


def validate_wav(data):
    if len(data) > MAX_REPLY or data[:4] != b"RIFF" or int.from_bytes(data[4:8], "little") != len(data) - 8:
        raise ValueError("Invalid studio audio.")
    with wave.open(io.BytesIO(data), "rb") as wav:
        if (wav.getnchannels() not in (1, 2) or wav.getsampwidth() != 2
                or wav.getframerate() not in (22050, 24000, 32000, 44100, 48000)
                or not 10 <= wav.getnframes() / wav.getframerate() <= 240):
            raise ValueError("Unsupported studio audio.")
        remaining = wav.getnframes() * wav.getnchannels() * 2
        while remaining > 0:
            chunk = wav.readframes(16384)
            if not chunk:
                raise ValueError("Truncated studio audio.")
            remaining -= len(chunk)


async def request(spec, request_id, brief):
    # One direct loopback socket. No proxy, redirects, external hostnames, or URL/file responses.
    data = json.dumps({"request_id": request_id, "brief": brief, "seconds": 90,
                       "max_cents": spec["max_cents_per_track"], "format": "wav-pcm16"}).encode("ascii")
    port = spec["port"]
    reader, writer = await asyncio.open_connection("127.0.0.1", port, limit=8192)
    try:
        writer.write((f"POST /v1/flight-mix HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                      f"Content-Type: application/json\r\nConnection: close\r\n"
                      f"Content-Length: {len(data)}\r\n\r\n").encode("ascii") + data)
        await writer.drain()
        head = (await reader.readuntil(b"\r\n\r\n")).decode("ascii").split("\r\n")
        if not re.fullmatch(r"HTTP/1\.[01] 200(?: .*)?", head[0]):
            raise ValueError("Unexpected studio reply.")
        headers = {}
        for line in head[1:-2]:
            field, _, value = line.partition(":")
            field = field.lower()
            if field in headers or field in ("transfer-encoding", "content-encoding"):
                raise ValueError("Ambiguous studio reply.")
            headers[field] = value.strip()
        size = int(headers.get("content-length", "0"))
        if (not 44 < size <= MAX_REPLY or headers.get("content-type") != "audio/wav"
                or headers.get("x-flight-mix-id") != request_id):
            raise ValueError("Missing audio or receipt.")
        return await reader.readexactly(size)
    finally:
        writer.close()
        with suppress(ConnectionError, OSError):
            await writer.wait_closed()


class Studio:
    def __init__(self, library):
        self.library = library
        self.task = None

    def _reserve(self, spec):
        # A crash or cancelled request leaves a receipt. Never replay a possible charge.
        today = datetime.now(timezone.utc).date().isoformat()
        with self.library.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            settings = dict(db.execute("SELECT key,value FROM settings"))
            if settings.get("pending"):
                return "An earlier studio request is unresolved. Check its receipt before requesting another."
            count = int(settings.get("count", "0")) if settings.get("day") == today else 0
            if count >= spec["daily_tracks"]:
                return "Daily studio limit reached. Local playback continues."
            index = int(settings.get("brief", "0")) % len(BRIEFS)
            receipt = uuid4().hex
            db.executemany("INSERT OR REPLACE INTO settings VALUES(?,?)",
                           (("pending", receipt), ("day", today), ("count", str(count + 1)),
                            ("brief", str(index + 1)), ("status", "Waiting for original audio.")))
            return receipt, BRIEFS[index]

    def start(self, automatic=False):
        spec = config(self.library)
        if not spec:
            return "Original generation is off. See the Flight Mix guide to connect a local studio."
        if automatic and not spec["automatic"]:
            return "Automatic generation is off."
        if self.task and not self.task.done():
            return "A track is already in progress."
        reservation = self._reserve(spec)
        if isinstance(reservation, str):
            return reservation
        receipt, (mood, brief) = reservation
        self.task = asyncio.create_task(self._make(spec, receipt, mood, brief))
        return "Requested one original instrumental. Music continues locally."

    def _store(self, spec, receipt, mood, data):
        with self.library.connection() as db:
            protected = {row[0] for row in db.execute("SELECT key FROM recent ORDER BY seq DESC LIMIT 2")}
            files = []
            for key, path, _, digest, _ in list(self.library.rotation(db)):
                if not path.exists():
                    db.execute("DELETE FROM rotation WHERE receipt=?", (key,))
                elif path.resolve() == path and path.is_file():
                    files.append((key, path, path.stat().st_size, digest))
            needed = len(data) + sum(size for _, _, size, _ in files) - spec["cache_mib"] * MIB
            retire = []
            for key, path, size, digest in files:
                if needed <= 0:
                    break
                if file_id(path) not in protected and size <= MAX_REPLY:
                    with path.open("rb") as fp:
                        if hashlib.file_digest(fp, "sha256").hexdigest() != digest:
                            continue
                    retire.append((key, path))
                    needed -= size
            if needed > 0:
                raise ValueError("Rotation full.")
            target = _directory(self.library.cache, mood) / (receipt + ".wav")
            if target.exists() or target.is_symlink():
                raise ValueError("Unexpected studio path.")
            try:
                with target.open("xb") as stream:
                    stream.write(data)
                for key, path in retire:
                    path.unlink()
                    db.execute("DELETE FROM rotation WHERE receipt=?", (key,))
                digest = hashlib.sha256(data).hexdigest()
                title = f"{mood.title()} original {int(receipt[:8], 16) % 10000:04d}"
                db.execute("INSERT INTO rotation VALUES(?,?,?,?)", (receipt, mood, digest, title))
            except FileExistsError:
                raise
            except Exception:
                target.unlink(missing_ok=True)
                raise

    async def _make(self, spec, receipt, mood, brief):
        try:
            data = await asyncio.wait_for(request(spec, receipt, brief), 120)
            await asyncio.to_thread(validate_wav, data)
            self._store(spec, receipt, mood, data)
            self.library.set("status", "An original track is ready for rotation.")
            self.library.set("pending", "")
        except asyncio.CancelledError:
            raise
        except Exception:
            # Keep errors local. The receipt stays unresolved even across a restart.
            with suppress(Exception):
                self.library.set("status", "Studio unavailable or audio rejected. Check the receipt.")

    async def stop(self):
        if self.task is not None:
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task
            self.task = None

    def status(self):
        if self.task and not self.task.done():
            return "One studio request is in progress."
        if self.library.get("pending"):
            return "Studio paused. Check the request ID in your local studio before clearing it."
        if not config(self.library):
            return "Original generation is off."
        return self.library.get("status", "Studio ready.")

    def resolve(self, receipt):
        if self.task and not self.task.done():
            return "The studio request is still in progress."
        if not receipt or receipt != self.library.get("pending"):
            return "Supply the exact request ID after checking the local studio."
        self.library.set("pending", "")
        self.library.set("status", "Receipt acknowledged. No retry was sent.")
        return self.status()
