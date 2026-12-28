"""Local Flight Mix catalogue. Only selected audio and the player's own station files."""

from __future__ import annotations

import hashlib
import os
import random
import re
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

from sc_radio_display import display_text

MOODS = ("calm", "cruise", "energy")
MAX_TRACK = 128 * 1024 * 1024
MAX_SAVED = 2 * 1024 * 1024 * 1024
AUDIO = {".wav", ".mp3"}


def style(genre: str) -> str:
    words = set(re.findall("[a-z]+", genre.lower()))
    if words & {"calm", "ambient", "downtempo", "chill", "lofi", "chillout", "acoustic"}:
        return "calm"
    if words & {"energy", "metal", "hardcore", "punk", "dnb", "techno", "industrial"}:
        return "energy"
    if words & {"cruise", "disco", "funk", "synthwave", "jazz", "house"}:
        return "cruise"
    return "any"


def _id(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def file_id(path):
    return _id(str(path))


def _directory(parent: Path, leaf: str) -> Path:
    target = parent / leaf
    if target.resolve().parent != parent or target.is_symlink():
        raise ValueError("Invalid Flight Mix folder.")
    target.mkdir(exist_ok=True)
    if target.resolve() != target:
        raise ValueError("Invalid Flight Mix folder.")
    return target


def _signature(path):
    if not path.is_file() or path.is_symlink() or path.resolve() != path:
        raise ValueError("Not a local track.")
    stat = path.stat()
    if not 0 < stat.st_size <= MAX_TRACK:
        raise ValueError("Unsupported file size.")
    return stat.st_size, stat.st_mtime_ns, stat.st_ino


@dataclass(frozen=True)
class Song:
    path: Path
    title: str
    mood: str
    signature: tuple
    genre: str = ""
    digest: str = ""

    @property
    def key(self):
        # No absolute filenames in the history or preference database.
        return file_id(self.path)

    def check(self):
        if _signature(self.path) != self.signature:
            raise ValueError("The song changed.")

    def identified(self):
        self.check()
        with self.path.open("rb") as src:
            checksum = hashlib.file_digest(src, "sha256").hexdigest()
        self.check()
        if self.digest and checksum != self.digest:
            raise ValueError("The saved audio changed.")
        return Song(self.path, self.title, self.mood, self.signature, self.genre, checksum)


class Library:
    def __init__(self, root, listener):
        self.root = _directory(Path(root).resolve(), "Flight Mix")
        self.music = _directory(self.root, "Music")
        for mood in MOODS:
            _directory(self.music, mood)
        self.profile = _directory(self.root, _id(listener)[:24])
        self.saved = _directory(self.profile, "Favorites")
        self.cache = _directory(self.profile, "Rotation")
        self.db_path = self.profile / "station.sqlite3"
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS recent(
                    seq INTEGER PRIMARY KEY, key TEXT, digest TEXT, title TEXT, mood TEXT,
                    genre TEXT, context TEXT);
                CREATE TABLE IF NOT EXISTS saved(
                    id INTEGER PRIMARY KEY, digest TEXT UNIQUE, title TEXT, ext TEXT,
                    mood TEXT, genre TEXT);
                CREATE TABLE IF NOT EXISTS scores(
                    context TEXT, feature TEXT, value INTEGER, PRIMARY KEY(context, feature));
                CREATE TABLE IF NOT EXISTS bookmarks(
                    id INTEGER PRIMARY KEY, station TEXT, title TEXT, UNIQUE(station, title));
                CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE IF NOT EXISTS rotation(
                    receipt TEXT PRIMARY KEY, mood TEXT, digest TEXT, title TEXT);
            """)

    @contextmanager
    def connection(self):
        if self.db_path.is_symlink() or self.db_path.resolve() != self.db_path:
            raise ValueError("Invalid local profile.")
        with closing(sqlite3.connect(self.db_path, timeout=0.35)) as db, db:
            yield db

    def get(self, key, default=""):
        with self.connection() as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return row[0] if row else default

    def set(self, key, value):
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, value))

    def rotation(self, db):
        for receipt, mood, digest, title in db.execute(
                "SELECT receipt,mood,digest,title FROM rotation ORDER BY rowid"):
            if (mood in MOODS and re.fullmatch("[a-f0-9]{32}", receipt)
                    and re.fullmatch("[a-f0-9]{64}", digest)):
                path = _directory(self.cache, mood) / (receipt + ".wav")
                yield receipt, path, mood, digest, display_text(title, 80) or ""

    def songs(self, radio):
        _, paths = radio._sources()
        by_file = dict.fromkeys(paths)
        for mood in MOODS:
            root = _directory(self.music, mood)
            for path in islice(root.iterdir(), 100):
                if path.suffix.lower() in AUDIO and not path.is_symlink() and path.resolve() == path:
                    by_file[path] = mood
        songs = []
        with self.connection() as db:
            for _, path, mood, digest, title in self.rotation(db):
                try:
                    songs.append(Song(path, title, mood, _signature(path), "", digest))
                except (ValueError, OSError, RuntimeError):
                    continue
        for track in radio._tracks(by_file):
            try:
                signature = _signature(track.path)
            except (OSError, ValueError, RuntimeError):
                continue
            title = display_text(track.title, 80) or ""
            mood = by_file[track.path] or style(track.genre)
            genre = "genre:" + _id(track.genre.casefold()) if track.genre else ""
            songs.append(Song(track.path, title, mood, signature, genre))
        return songs

    def choose(self, songs, mood, context, current=None, *, varied=False):
        """Prefer a close fit, rotate before repeating, occasionally explore."""
        if not songs:
            return None
        pool = songs if varied else (
            [s for s in songs if s.mood == mood] or [s for s in songs if s.mood == "any"] or songs)
        if current and len(pool) > 1:
            pool = [s for s in pool if s.path != current.path]
        with self.connection() as db:
            scores = dict(db.execute("SELECT feature,value FROM scores WHERE context=?", (context,)))
            recent = [row[0] for row in db.execute("SELECT key FROM recent ORDER BY seq DESC LIMIT 5")]
        fresh = [s for s in pool if s.key not in recent[:min(3, len(pool) // 2)]] or pool
        weights = []
        for song in fresh:
            score = scores.get(song.key, 0) + 0.35 * scores.get(song.genre, 0)
            weights.append(0.15 + 2 ** score * (0.3 if song.key in recent else 1.0))
        return random.choices(fresh, weights=weights, k=1)[0]

    def heard(self, song, context):
        if not song.digest:
            raise ValueError("Missing track identity.")
        with self.connection() as db:
            db.execute("INSERT INTO recent(key,digest,title,mood,genre,context) VALUES(?,?,?,?,?,?)",
                       (song.key, song.digest, song.title, song.mood, song.genre, context))
            db.execute("DELETE FROM recent WHERE seq <= (SELECT MAX(seq)-16 FROM recent)")

    def previous(self, songs, offset):
        with self.connection() as db:
            row = db.execute("SELECT key,digest,title FROM recent ORDER BY seq DESC LIMIT 1 OFFSET ?",
                             (offset,)).fetchone()
            if not row:
                return None
            key, digest, title = row
            saved = db.execute("SELECT id FROM saved WHERE digest=?", (digest,)).fetchone()
        if saved:
            return self.favorite(saved[0])
        for song in songs:
            if song.key == key:
                return Song(song.path, title, song.mood, song.signature, song.genre, digest)
        return None

    def feedback(self, delta, context):
        with self.connection() as db:
            row = db.execute("SELECT key,genre FROM recent ORDER BY seq DESC LIMIT 1").fetchone()
            if not row:
                return False
            for feature in filter(None, row):
                db.execute("""INSERT INTO scores VALUES(?,?,?) ON CONFLICT(context,feature)
                              DO UPDATE SET value=max(-3,min(3,value+excluded.value))""",
                           (context, feature, delta))
        return True

    def preferences(self, reset=False):
        with self.connection() as db:
            if reset:
                db.execute("DELETE FROM scores")
                return "Flight Mix ratings cleared. Saved songs are unchanged."
            rows = db.execute("""SELECT context, sum(value>0), sum(value<0) FROM scores
                                 WHERE feature NOT LIKE 'genre:%' GROUP BY context ORDER BY context LIMIT 16""")
            return ", ".join(f"{key}: {plus} preferred, {minus} reduced" for key, plus, minus in rows) or "No ratings yet."

    def save(self, song):
        song.check()
        if not song.digest or song.path.suffix.lower() not in AUDIO:
            raise ValueError("No confirmed local song.")
        target = self.saved / (song.digest + song.path.suffix.lower())
        if target.is_symlink() or target.resolve().parent != self.saved:
            raise ValueError("Invalid favorite.")
        if not target.exists():
            used = sum(p.stat().st_size for p in self.saved.iterdir() if p.suffix.lower() in AUDIO)
            if used + song.signature[0] > MAX_SAVED:
                return "Favorites are full (2 GiB). Move some saved audio out before saving more."
            with tempfile.NamedTemporaryFile(dir=self.saved, delete=False) as out:
                tmp = Path(out.name)
                try:
                    checksum = hashlib.sha256()
                    with song.path.open("rb") as src:
                        while part := src.read(256 * 1024):
                            checksum.update(part)
                            out.write(part)
                            if out.tell() > MAX_TRACK:
                                raise ValueError("The song changed.")
                    out.close()
                    if checksum.hexdigest() != song.digest:
                        raise ValueError("The song changed.")
                    os.replace(tmp, target)
                finally:
                    out.close()
                    tmp.unlink(missing_ok=True)
        else:
            Song(target, song.title, song.mood, _signature(target), song.genre, song.digest).identified()
        with self.connection() as db:
            db.execute("INSERT OR IGNORE INTO saved(digest,title,ext,mood,genre) VALUES(?,?,?,?,?)",
                       (song.digest, song.title, target.suffix, song.mood, song.genre))
            number = db.execute("SELECT id FROM saved WHERE digest=?", (song.digest,)).fetchone()[0]
        return f"Saved the exact song as favorite {number}."

    def favorite(self, number):
        with self.connection() as db:
            row = db.execute("SELECT digest, title, ext, mood, genre FROM saved WHERE id=?", (number,)).fetchone()
        if not row:
            return None
        digest, title, ext, mood, genre = row
        if not re.fullmatch("[0-9a-f]{64}", digest) or ext not in AUDIO:
            raise ValueError("Invalid favorite.")
        path = self.saved / (digest + ext)
        return Song(path, title, mood, _signature(path), genre, digest)

    def bookmark(self, station, title):
        with self.connection() as db:
            db.execute("INSERT OR IGNORE INTO bookmarks(station,title) VALUES(?,?)", (station, title))
        return "Bookmarked the station and broadcast title. No audio was recorded."

    def listings(self, bookmarks=False, offset=0):
        with self.connection() as db:
            if bookmarks:
                rows = db.execute("SELECT id,station,title FROM bookmarks ORDER BY id DESC LIMIT 11 OFFSET ?", (offset,))
                entries = [f"{num}. {station} — {title}" for num, station, title in rows]
            else:
                rows = db.execute("SELECT id,title FROM saved ORDER BY id DESC LIMIT 11 OFFSET ?", (offset,))
                entries = [f"{num}. {title or 'Untagged song'}" for num, title in rows]
        if not entries:
            return "No bookmarks here." if bookmarks else "No saved songs here."
        return "\n".join(entries[:10]) + (f"\nMore at offset {offset + 10}." if len(entries) > 10 else "")
