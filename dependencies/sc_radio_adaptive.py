"""Flight Mix reuses the skill's one player, lock, station list and volume controller."""

from __future__ import annotations

import asyncio
import sqlite3
import time
from contextlib import suppress

from sc_radio_display import display_text
from sc_radio_library import Library, MOODS
from sc_radio_studio import Studio

STATION = "Flight Mix"
ACTIONS = ("play", "mood", "auto", "describe", "status", "like", "less", "preferences",
           "reset_ratings", "save", "save_previous", "favorites", "play_saved", "bookmarks",
           "spots_on", "spots_off", "generate", "studio_status", "resolve_receipt")
# Fiction, written against public locations in the offline WikiLLM edition. No live notes or ads.
SPOTS = (
    "A word from our fictional sponsor, Area Eighteen Luggage. We lose your bags on purpose. Travel lighter.",
    "Fictional sponsor break. Lorville Air in a Can. Collect all twelve shades of dust.",
    "Our imaginary sponsor, Grim Hex Valet. We park your ship somewhere in the belt. Finding it is half the fun.",
)
CONTEXTS = {"mining": "calm", "salvage": "calm", "landing": "calm", "combat": "energy",
            "quantum": "cruise", "neutral": "cruise"}


def scene(state, situation, environment=None):
    """Only Core's classifications count. Speed, throttle, weapons mode and SCM do not."""
    if not isinstance(state, dict) or not isinstance(situation, dict):
        return None
    if (state.get("simulator") or str(environment or "").upper() == "SIMULATOR"
            or str(state.get("environment", "")).upper() == "SIMULATOR"
            or situation.get("life") or situation.get("suffocating")):
        return None
    if situation.get("situation") == "combat":
        return "combat"
    player = state.get("player")
    mode = player.get("operator_mode") if isinstance(player, dict) else None
    if mode in ("mining", "salvage"):
        return mode
    if situation.get("mode") == "ship" and situation.get("situation") in ("landing", "quantum"):
        return situation["situation"]
    return "neutral"


class Activity:
    def __init__(self):
        self.sample = (None, 0.0)
        self.suppress_spots = False
        self.stable = "neutral"
        self.candidate = None
        self.since = 0.0

    def update(self, now):
        label, stamp = self.sample
        if label is None or now - stamp >= 4.0:
            self.stable, self.candidate = "neutral", None
        elif label == self.stable:
            self.candidate = None
        elif label != self.candidate:
            self.candidate, self.since = label, stamp
        elif stamp - self.since >= (12 if self.stable == "combat" else 2):
            self.stable, self.candidate = label, None
        return self.stable

    def busy(self, now):
        return (self.stable in ("combat", "landing") or
                (now - self.sample[1] < 4 and (self.sample[0] in ("combat", "landing") or self.suppress_spots)))


async def describe(wingman, phrase):
    """An explicitly requested musical description is the only model input."""
    phrase = display_text(phrase, 96)
    if not phrase:
        return None
    try:
        model = wingman.system_one
        if not model.available:
            return None
        question = model.choice("What kind of music did the listener request?", {
            "calm": "Quiet, gentle, airy or reflective.", "cruise": "Steady groove or travel.",
            "energy": "Fast, heavy, intense or driving.", "unknown": "Ambiguous or not a music request.",
        })
        answer = await asyncio.wait_for(model.decide({"description": phrase}, {"mood": question}), 3)
        choice = answer.choice("mood", min_confidence=0.75) if answer.ok else None
        return choice if choice in MOODS else None
    except Exception:
        return None


class FlightMix:
    def __init__(self, radio):
        self.radio = radio
        self.library = self.studio = None
        self.active = False
        self.current = self.next_song = None
        self.override = self.playing_context = None
        self.activity = Activity()
        self.monitor = self.subscription = self.core_loop = self.spot = None
        self.spots = False
        self.completed = self.spot_index = 0
        self._end_counted = False
        self.last_spot = 0.0
        self.problem = ""

    @property
    def enabled(self):
        return self.radio._setting("flight_mix_enabled") is not False and hasattr(self.radio, "get_generated_files_dir")

    @property
    def speaking(self):
        try:
            return self.radio.wingman.audio.is_playing is True
        except (AttributeError, RuntimeError):
            return False

    def _open(self):
        if self.library is None:
            name = getattr(self.radio.wingman, "name", "") or "default"
            self.library = Library(self.radio.get_generated_files_dir(), name)
            self.studio = Studio(self.library)
            self.spots = self.library.get("spots") == "yes"
            pinned = self.library.get("override")
            self.override = pinned if pinned in MOODS else None

    def sync_core(self):
        """Called on Wingman's event loop. Only immutable cues cross over to playback."""
        if not self.active or self.radio.closed:
            self.detach()
            return
        if self.subscription is not None:
            return
        self.core_loop = asyncio.get_running_loop()
        activity = self.activity
        wingman = self.radio.wingman

        async def observe(state):
            label = None
            if self.activity is activity:
                self.core_loop = asyncio.get_running_loop()
            if self.active and self.activity is activity and state:
                activity.suppress_spots = True
                with suppress(Exception):
                    env = getattr(getattr(wingman, "sc_gamelog", None), "environment", None)
                    situation = wingman.sc_telemetry.situation()
                    label = scene(state, situation, env)
                    activity.suppress_spots = label is None or situation.get("situation") == "landing"
            activity.sample = (label, time.monotonic())

        with suppress(Exception):
            self.subscription = wingman.sc_telemetry.on_state(observe, interval=1.0)

    def detach(self):
        if self.subscription is not None:
            with suppress(Exception):
                self.subscription.unsubscribe()
            self.subscription = None

    def _context(self):
        activity = self.activity.update(time.monotonic())
        mood = self.override or CONTEXTS[activity]
        return mood, f"{activity}/{mood}"

    def _pick(self, *, skip=False, transition=False):
        mood, context = self._context()
        varied = skip or (not transition and not self.override and context == "neutral/cruise"
                          and self.current is not None)
        return self.library.choose(self.library.songs(self.radio), mood, context, self.current, varied=varied)

    async def _fade(self, up):
        radio = self.radio
        if radio.display_muted or not radio.player.running:
            return
        for step in range(1, 6):
            if not radio.player.running:
                break
            gain = radio.focus.level(radio._volume())
            if self.speaking:
                gain = min(gain, round(radio._volume() * 0.24))
            await radio.player.command("set_property", "volume", round(gain * (step if up else 5 - step) / 5))
            if step != 5:
                await asyncio.sleep(0.045)

    def _cancel_spot(self):
        if self.spot is not None:
            self._end_counted = True
            self.spot.cancel()
            self.spot = None

    async def _play(self, song):
        radio = self.radio
        track = await asyncio.to_thread(song.identified)
        self._cancel_spot()
        if radio.player.running and radio.display_paused is not True:
            await self._fade(False)
        radio.source = None
        radio.display_paused = None
        await radio._start_output([str(track.path)], fade_in=True)
        self._end_counted = False
        radio.source = ("flight_mix", STATION)
        radio.display_station = STATION
        radio.display_paused = False
        radio.display_volume = radio._volume()
        await self._fade(True)
        if not radio.player.running:
            raise ValueError("Playback ended before confirmation.")
        _, self.playing_context = self._context()
        self.library.heard(track, self.playing_context)
        self.current = track
        self.next_song = self._pick()
        self.problem = ""

    async def tune(self, favorite=None):
        self._open()
        song = favorite or self._pick()
        if not song:
            return "Choose MP3 or WAV tracks under SC Radio → Personal playlist, then play Flight Mix."
        radio = self.radio
        if self.active:
            if favorite:
                return await self.advance(selected=favorite)
            if radio.display_paused:
                await radio._control("resume")
            return f"Playing {STATION}."
        await radio.focus.stop()
        self.activity = Activity()
        self.completed = 0
        self.last_spot = time.monotonic()
        try:
            await self._play(song)
            self.active = True
            radio.focus.start(radio)
            self.monitor = asyncio.create_task(self._watch())
        except BaseException:
            await self.stop()
            await radio.player.stop()
            radio.source = None
            raise
        with suppress(OSError, ValueError, sqlite3.Error):
            self.studio.start(automatic=True)
        return f"Playing {STATION}."

    async def stop(self):
        self.active = False
        self._cancel_spot()
        if self.monitor is not None and self.monitor is not asyncio.current_task():
            self.monitor.cancel()
            with suppress(asyncio.CancelledError):
                await self.monitor
        self.monitor = None
        if self.studio:
            await self.studio.stop()
        subscription, self.subscription = self.subscription, None
        if subscription:
            with suppress(RuntimeError):
                if self.core_loop and self.core_loop.is_running():
                    self.core_loop.call_soon_threadsafe(subscription.unsubscribe)
                else:
                    subscription.unsubscribe()
        self.core_loop = None
        self.current = self.next_song = None
        self.activity = Activity()

    async def _fail(self):
        await self.stop()
        await self.radio.focus.stop()
        await self.radio.player.stop()
        self.radio.source = None
        self.problem = "Flight Mix stopped. Check your selected tracks and audio output."

    @property
    def between_tracks(self):
        return (self.active and not self.radio.player.running
                and (self.spot is not None or self.radio.player.ended_normally))

    def between_control(self, action):
        """There is no player to control during a break. Keep the listener's intent."""
        if not self.between_tracks:
            return None
        if action == "status":
            return "Flight Mix is paused." if self.radio.display_paused else "Flight Mix is between songs."
        if action in ("mute", "pause"):
            self._cancel_spot()
        if action in ("mute", "unmute"):
            self.radio.mute_requested = self.radio.display_muted = action == "mute"
            return "SC Radio muted." if action == "mute" else "SC Radio unmuted."
        if action in ("pause", "resume"):
            self.radio.display_paused = action == "pause"
            return "SC Radio paused." if action == "pause" else "SC Radio resumed."
        return None

    async def advance(self, previous=False, selected=None):
        self._cancel_spot()
        if previous:
            selected = self.library.previous(self.library.songs(self.radio), 1)
            if not selected:
                return "The previous local song is unavailable."
        song = selected or self._pick(skip=True)
        if not song:
            return "No local track is available."
        try:
            await self._play(song)
        except Exception:
            await self._fail()
            return self.problem
        if selected and not previous:
            return f"Playing {STATION}."
        return "Returned to the previous track." if previous else "Skipped to the next track."

    def _busy(self):
        return (self.activity.busy(time.monotonic()) or self.radio.display_muted
                or self.radio._volume() == 0 or self.radio.focus.gain < 1
                or self.radio.focus.call_active)

    def _begin_spot(self):
        loop = self.core_loop
        if (not self.spots or not loop or not loop.is_running() or self.completed < 4
                or time.monotonic() - self.last_spot < 720 or self._busy() or self.speaking):
            return False
        text = SPOTS[self.spot_index % len(SPOTS)]
        self.completed, self.last_spot = 0, time.monotonic()
        self.spot_index += 1

        async def speak():
            from api.enums import SpeechPriority
            if self.active and self.spots and not self._busy() and not self.speaking:
                return await asyncio.wait_for(self.radio.wingman.tts.speak(
                    text, interrupt=False, priority=SpeechPriority.BACKGROUND), 12)

        self.spot = asyncio.run_coroutine_threadsafe(speak(), loop)
        return True

    async def _tick(self):
        if self.radio.display_paused:
            return
        if self.spot is not None:
            if not self.spot.done() and not self._busy():
                return
            self._cancel_spot()
        elif self.radio.player.running:
            mood, context = self._context()
            if self.playing_context != context:
                song = self._pick(transition=True)
                if song and song.path != self.current.path and song.mood == mood:
                    await self._play(song)
                else:
                    self.playing_context = context
                    self.next_song = self._pick()
            return
        else:
            if not self.radio.player.ended_normally:
                await self._fail()
                return
            if not self._end_counted:
                self.completed += 1
                self._end_counted = True
                if self._begin_spot():
                    return
        next_song = self.next_song
        if next_song:
            try:
                next_song.check()
            except (ValueError, OSError):
                next_song = None
        if not next_song or self._context()[1] != self.playing_context:
            next_song = self._pick(transition=True)
        if not next_song:
            await self.radio._control("stop")
            return
        await self._play(next_song)
        with suppress(ValueError, OSError, sqlite3.Error):
            self.studio.start(automatic=True)

    async def _watch(self):
        while self.active and not self.radio.closed:
            await asyncio.sleep(0.25)
            async with self.radio.lock:
                if self.active and not self.radio.closed:
                    try:
                        await self._tick()
                    except Exception:
                        await self._fail()
                        return

    async def command(self, params):
        if not self.enabled:
            return "Enable Flight Mix in SC Radio settings."
        action = params.get("action")
        if action not in ACTIONS:
            return "Choose a Flight Mix action."
        self._open()
        if action == "play":
            return await self.tune()
        if action in ("mood", "auto"):
            mood = params.get("mood") if action == "mood" else None
            if action == "mood" and mood not in MOODS:
                return "Choose calm, cruise or energy."
            self.library.set("override", mood or "")
            self.override = mood
            self.playing_context = self.next_song = None
            return ("Flight Mix will follow the flight." if mood is None else f"Flight Mix mood set to {mood}.")
        if action == "status":
            if not self.active:
                return self.problem or "Flight Mix is off. Say play Flight Mix."
            mode = self.override or "automatic"
            return f"Flight Mix is {mode}. Mood: {self._context()[0]}. Spots are {'on' if self.spots else 'off'}."
        if action in ("like", "less"):
            if not self.active or not self.current:
                return "Tune to Flight Mix before rating a song."
            self.library.feedback(1 if action == "like" else -1, self._context()[1])
            self.next_song = self._pick()
            return "Updated your rating for this activity and mood."
        if action in ("preferences", "reset_ratings"):
            return self.library.preferences(action == "reset_ratings")
        if action in ("spots_on", "spots_off"):
            self.spots = action == "spots_on"
            self.library.set("spots", "yes" if self.spots else "no")
            if not self.spots:
                self._cancel_spot()
            return "Fictional station spots on." if self.spots else "Station spots off."
        if action in ("save", "save_previous"):
            if self.radio.player.running and not self.active:
                if self.radio.source and self.radio.source[0] in ("station", "station_mix", "online_playlist"):
                    player = self.radio.player
                    station = display_text(self.radio.source[1], 60)
                    if action == "save" and player.ipc_address and station:
                        title = player.titles.sample(player.ipc_address, player._connect)
                        if title and title != station:
                            return self.library.bookmark(station, title)
                    return "No broadcast title available to bookmark. Live radio is never recorded."
                return "Tune to Flight Mix before saving local music."
            try:
                song = self.current if action == "save" and self.current else self.library.previous(
                    self.library.songs(self.radio), int(action == "save_previous"))
                if song:
                    return await asyncio.to_thread(self.library.save, song)
            except (ValueError, OSError):
                pass
            return "The exact song is no longer available. Nothing was saved."
        if action in ("favorites", "bookmarks"):
            offset = params.get("offset", 0)
            if type(offset) is not int or not 0 <= offset <= 100000:
                return "Choose a valid list offset."
            return self.library.listings(action == "bookmarks", offset)
        if action == "play_saved":
            number = params.get("number")
            if type(number) is int and 1 <= number <= 1000000:
                song = self.library.favorite(number)
                if song:
                    return await self.tune(song)
            return "Choose a number from your Flight Mix favorites."
        if action == "generate":
            if not self.active:
                return "Tune to Flight Mix before requesting an original."
            return self.studio.start()
        if action == "resolve_receipt":
            return self.studio.resolve(params.get("receipt"))
        return self.studio.status()
