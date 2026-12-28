"""Fast control and storage tests. The native Windows and recording checks are separate."""

import asyncio
import io
import json
import sys
import wave
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from test_radio import radio  # noqa: F401


class Player:
    def __init__(self):
        self.running = self.ended_normally = self.muted = self.paused = False
        self.ipc_address = None
        self.starts = []
        self.fail = False

    async def start(self, executable, sources, volume, **kwargs):
        self.starts.append((sources[0], volume))
        self.ended_normally = self.muted = self.paused = False
        if self.fail:
            self.running = False
            raise ValueError("private path must not escape")
        self.running = True
        self.volume = volume

    async def command(self, action, prop, *args):
        if action == "get_property":
            return self.paused
        if prop == "volume":
            self.volume = args[0]
        elif prop == "mute":
            self.muted = args[0]
        elif prop == "pause":
            self.paused = args[0]

    async def stop(self):
        self.running = False


class State:
    def __init__(self):
        self.event = {}
        self.callbacks = []

    def situation(self):
        return self.event

    def on_state(self, callback, interval):
        assert interval >= 1
        self.callbacks.append(callback)
        return SimpleNamespace(unsubscribe=lambda: self.callbacks.remove(callback))


def instance(radio, root, name="pilot", **settings):
    host = SimpleNamespace(name=name, sc_telemetry=State(), audio=SimpleNamespace(is_playing=False))
    skill = radio.ScRadio({"audio_config": None, "stations": "Clouds = https://example.org/sky",
                           **settings}, None, host)
    skill.get_generated_files_dir = lambda: str(root)
    skill.player = Player()
    skill.mix._open()
    return skill


def fill(skill):
    for mood in ("calm", "cruise", "energy"):
        path = skill.mix.library.music / mood / (mood + ".wav")
        path.write_bytes(mood.encode() * 100)


async def call(skill, tool, **params):
    return (await skill.execute_tool("sc_radio_" + tool, params, None))[0]


async def command(skill, action, **kwargs):
    return await call(skill, "mix", action=action, **kwargs)


async def tick(skill):
    async def run():
        async with skill.lock:
            await skill.mix._tick()
    await skill.portal.call(run)


def test_station_paging_existing_name_and_no_surprise_start(radio, tmp_path):
    async def run():
        s = instance(radio, tmp_path)
        try:
            page = json.loads(await call(s, "list", kind="stations", station_format="json"))
            assert page["names"] == ["Clouds", "Flight Mix"]
            assert "Personal playlist" in await call(s, "play", kind="station", name="Flight Mix")
            assert "calm" in await command(s, "mood", mood="calm")
            assert not s.player.starts and not s.wingman.sc_telemetry.callbacks
            s.config["stations"] = "FLIGHT mix = https://example.org/local"
            assert (await call(s, "list", kind="stations")).casefold().count("flight mix") == 1
            assert await call(s, "play", kind="station", name="Flight Mix") == "Playing FLIGHT mix."
            assert s.player.starts == [("https://example.org/local", 50)]
            s.config.update(stations="", flight_mix_enabled=False)
            assert "Flight Mix" not in await call(s, "list", kind="stations")
            assert "Enable" in await command(s, "play")
        finally:
            await s.unload()
    asyncio.run(run())


def test_hysteresis_expiry_precedence_and_privacy(radio):
    from sc_radio_adaptive import Activity, scene
    state = {"player": {"operator_mode": "mining", "speed": 2500}}
    event = {"mode": "ship", "situation": "combat"}
    assert scene(state, event) == "combat"
    assert scene(state, event, "SIMULATOR") is None
    assert not scene(state, dict(event, life="dead"))
    assert scene(state, dict(event, situation=None)) == "mining"
    assert scene({"player": {"operator_mode": "scm", "speed": 900}}, {"mode": "ship"}) == "neutral"
    assert scene({}, {"mode": "ship", "situation": "quantum"}) == "quantum"
    activity = Activity()
    for second, label, expected in [(1, "combat", "neutral"), (1.9, "mining", "neutral"),
                                     (2, "combat", "neutral"), (4, "combat", "combat"),
                                     (5, "salvage", "combat"), (16, "salvage", "combat"),
                                     (17, "salvage", "salvage")]:
        activity.sample = (label, second)
        assert activity.update(second) == expected
    assert activity.update(21) == "neutral"
    activity.sample = (None, 22)
    assert activity.update(22) == "neutral"


def test_tablet_and_auto_switch_pause_mute_stop(radio, tmp_path):
    async def run():
        s = instance(radio, tmp_path)
        fill(s)
        feed = s.wingman.sc_telemetry
        try:
            assert await call(s, "play", kind="station", name="Flight Mix") == "Playing Flight Mix."
            assert len(feed.callbacks) == 1 and s.mix.current.mood == "cruise"
            assert (await s._panel_reading()).find("Flight Mix") > 0
            assert "song" not in json.loads(await s._panel_reading())
            await call(s, "control", action="mute")
            await call(s, "control", action="pause")
            await command(s, "mood", mood="calm")
            await tick(s)
            assert s.player.paused and len(s.player.starts) == 1
            await call(s, "volume", percent=29)
            await call(s, "control", action="resume")
            await tick(s)
            assert s.player.muted and s.player.volume == 29 and s.mix.current.mood == "calm"
            assert all(v == 0 for _, v in s.player.starts)
            feed.event = {"situation": "combat"}
            await feed.callbacks[0]({"player": {"operator_mode": "mining"}})
            await tick(s)
            s.mix.activity.since -= 3
            await tick(s)
            assert s.mix.current.mood == "calm"
            await command(s, "auto")
            await tick(s)
            assert s.mix.current.mood == "energy" and s.player.muted
            await feed.callbacks[0](None)
            await tick(s)
            assert s.mix.activity.stable == "neutral" and s.mix.current.mood == "cruise"
            assert s.mix.next_song.mood != "cruise"
            s.player.running, s.player.ended_normally = False, True
            await tick(s)
            assert s.mix.current.mood != "cruise" and s.player.muted and s.player.volume == 29
            assert await call(s, "control", action="skip") == "Skipped to the next track."
            assert await call(s, "control", action="previous") == "Returned to the previous track."
            assert "No ratings" in await command(s, "preferences")
            assert "Flight Mix" in await call(s, "queue", action="show")
            assert "Playing Clouds." == await call(s, "play", name="Clouds", kind="station")
            await asyncio.sleep(0)
            assert not feed.callbacks and s.mix.monitor is None and not s.mix.active
        finally:
            await s.unload()
        assert s.portal._thread is None or not s.portal._thread.is_alive()
    asyncio.run(run())


def test_muted_retune_starts_silent_and_restores_current_level(radio, tmp_path):
    async def run():
        s = instance(radio, tmp_path)
        fill(s)
        try:
            await command(s, "play")
            await call(s, "control", action="mute")
            await call(s, "volume", percent=27)
            await call(s, "play", kind="station", name="Clouds")
            assert s.player.starts[-1] == ("https://example.org/sky", 0)
            assert s.player.muted and s.player.volume == 27
            assert json.loads(await s._panel_reading())["muted"] is True
            await call(s, "volume", percent=36)
            await command(s, "play")
            assert s.player.muted and s.player.volume == 36
            await call(s, "control", action="unmute")
            assert not s.player.muted and s.player.volume == 36
        finally:
            await s.unload()
    asyncio.run(run())


def test_failed_retune_cannot_drop_mute_or_leave_a_hidden_player(radio, tmp_path):
    async def run():
        s = instance(radio, tmp_path)
        try:
            await call(s, "play", kind="station", name="Clouds")
            await call(s, "control", action="mute")
            send = s.player.command

            async def unavailable(*args):
                raise radio.PlaybackError("Player unavailable.")

            s.player.command = unavailable
            assert "unavailable" in await call(s, "play", kind="station", name="Clouds")
            assert not s.player.running and not s.source and s.player.starts[-1][1] == 0
            s.player.command = send
            await call(s, "play", kind="station", name="Clouds")
            assert s.player.muted and s.player.starts[-1][1] == 0
        finally:
            await s.unload()
    asyncio.run(run())


def test_between_songs_pause_resume_and_mute_use_same_station(radio, tmp_path):
    async def run():
        s = instance(radio, tmp_path)
        fill(s)
        try:
            await command(s, "play")

            async def gap():
                async with s.lock:
                    s.player.running, s.player.ended_normally = False, True
                    s.mix.spot = asyncio.get_running_loop().create_future()
                    assert "paused" in await s._control("pause")
                    await s.mix._tick()
                    assert not s.player.running
                    assert json.loads(s._display_status())["state"] == "paused"
                    assert "muted" in await s._control("mute")
                    assert "unmuted" in await s._control("unmute")
                    assert "resumed" in await s._control("resume")
                    await s.mix._tick()
                    assert s.mix.completed == 0
                    assert s.player.running and not s.player.muted

            await s.portal.call(gap)
        finally:
            await s.unload()
    asyncio.run(run())


def test_confirmed_recall_changed_source_and_listeners(radio, tmp_path):
    async def run():
        s = instance(radio, tmp_path)
        fill(s)
        try:
            await command(s, "play")
            heard = s.mix.current.path.read_bytes()
            await command(s, "like")
            assert "neutral/cruise" in await command(s, "preferences")
            await call(s, "control", action="skip")
            assert "favorite 1" in await command(s, "save_previous")
            path = s.mix.current.path
            path.write_bytes(b"replacement")
            assert "Nothing was saved" in await command(s, "save")
            assert str(tmp_path) not in await command(s, "favorites")
            assert "cleared" in await command(s, "reset_ratings")
        finally:
            await s.unload()
        other = instance(radio, tmp_path, "another-profile")
        try:
            assert "No saved" in await command(other, "favorites")
            assert "No ratings" in await command(other, "preferences")
        finally:
            await other.unload()
        s = instance(radio, tmp_path)
        try:
            for file in s.mix.library.music.glob("*/*.wav"):
                file.unlink()
            assert await command(s, "play_saved", number=1) == "Playing Flight Mix."
            assert Path(s.player.starts[0][0]).read_bytes() == heard
            await call(s, "control", action="stop")
            saved = s.mix.library.favorite(1)
            saved.path.write_bytes(b"corrupt")
            assert "Playing" not in await command(s, "play_saved", number=1)
            assert not s.player.running
        finally:
            await s.unload()
    asyncio.run(run())


def test_natural_end_and_failed_source_not_counted(radio, tmp_path):
    async def run():
        s = instance(radio, tmp_path)
        fill(s)
        try:
            await command(s, "play")
            before = s.mix.current
            s.player.running, s.player.ended_normally = False, True
            await tick(s)
            assert s.mix.current.path != before.path
            assert s.mix.library.previous(s.mix.library.songs(s), 1).digest == before.digest
            s.player.fail = True
            assert "stopped" in await call(s, "control", action="skip")
            assert not s.mix.active and not s.player.running
            with s.mix.library.connection() as db:
                assert db.execute("SELECT COUNT(*) FROM recent").fetchone()[0] == 2
        finally:
            await s.unload()
    asyncio.run(run())


def test_stream_saves_only_a_bookmark(radio, tmp_path):
    async def run():
        s = instance(radio, tmp_path)
        try:
            await call(s, "play", kind="station", name="Clouds")
            assert "never recorded" in await command(s, "save")
            s.player.ipc_address, s.player._connect = "test", None
            s.player.titles = SimpleNamespace(sample=lambda *_: "In the wind")
            assert "Bookmarked" in await command(s, "save")
            assert "In the wind" in await command(s, "bookmarks")
            assert not list(s.mix.library.saved.iterdir())
        finally:
            await s.unload()
    asyncio.run(run())


def test_opt_in_model_only_gets_musical_phrase(radio, tmp_path):
    async def run():
        s = instance(radio, tmp_path)
        seen = []
        async def decide(state, questions):
            seen.append((state, list(questions)))
            return SimpleNamespace(ok=True, choice=lambda *_, **kw: "calm" if kw["min_confidence"] >= .7 else None)
        s.wingman.system_one = SimpleNamespace(available=True, choice=lambda *a: a, decide=decide)
        try:
            await command(s, "describe", description="soft and spacey")
            assert not seen
            s.config["flight_mix_decisions"] = True
            assert "calm" in await command(s, "describe", description="soft and spacey")
            assert seen == [({"description": "soft and spacey"}, ["mood"])]
            assert not s.player.running
            assert "Nothing changed" in await command(s, "describe", description="https://example.com")
            s.wingman.system_one.available = False
            assert "Nothing changed" in await command(s, "describe", description="loud")
            assert len(seen) == 1
        finally:
            await s.unload()
    asyncio.run(run())


def test_optional_fiction_defers_to_speech_traffic_and_stops(radio, tmp_path, monkeypatch):
    async def run():
        enums = ModuleType("api.enums")
        enums.SpeechPriority = SimpleNamespace(BACKGROUND="background")
        monkeypatch.setitem(sys.modules, "api.enums", enums)
        s = instance(radio, tmp_path)
        fill(s)
        said = []
        async def speak(text, **kwargs):
            said.append((text, kwargs))
            await asyncio.sleep(30)
        s.wingman.tts = SimpleNamespace(speak=speak)
        try:
            await command(s, "play")
            s.mix.completed, s.mix.last_spot = 4, -1000
            assert not s.mix._begin_spot()
            await command(s, "spots_on")
            s.wingman.audio.is_playing = True
            assert not s.mix._begin_spot()
            s.wingman.audio.is_playing = False
            s.focus.call_active = True
            assert not s.mix._begin_spot()
            s.focus.call_active = False
            s.player.running, s.player.ended_normally = False, True
            await tick(s)
            await asyncio.sleep(.02)
            assert len(said) == 1 and "fictional" in said[0][0].lower()
            assert said[0][1] == {"priority": "background", "interrupt": False}
            pending = s.mix.spot
            await call(s, "control", action="skip")
            assert pending.cancelled() and s.player.running
            assert "favorite" in await command(s, "save_previous")
        finally:
            await s.unload()
    asyncio.run(run())


def wave_bytes():
    # A silent decoder boundary fixture. No performance or listening claim.
    stream = io.BytesIO()
    with wave.open(stream, "wb") as output:
        output.setparams((1, 2, 24000, 0, "NONE", ""))
        output.writeframes(bytes(480000))
    return stream.getvalue()


def set_studio(lib, port=3456):
    (lib.root / "studio.json").write_text(json.dumps(dict(
        port=port, automatic=False, daily_tracks=1, cache_mib=48, max_cents_per_track=0,
        originals_with_replay_rights=True)), encoding="utf-8")


def test_rotation_respects_recent_and_modified_files(radio, tmp_path):
    from sc_radio_library import Library, file_id
    from sc_radio_studio import Studio
    library = Library(tmp_path, "pilot")
    studio = Studio(library)
    # A small internal budget makes the third file require an eviction.
    spec = {"cache_mib": 1}
    data = wave_bytes()
    def store(index):
        receipt = f"{index:032x}"
        studio._store(spec, receipt, "calm", data)
        return library.cache / "calm" / (receipt + ".wav")
    first, second = store(1), store(2)
    with library.connection() as db:
        db.execute("INSERT INTO recent(key) VALUES(?)", (file_id(first),))
    third = store(3)
    assert first.is_file() and not second.exists() and third.is_file()
    third.write_bytes(data[:-1] + b"x")
    with pytest.raises(ValueError, match="Rotation full"):
        store(4)
    assert first.read_bytes() == data and third.read_bytes().endswith(b"x")
    with library.connection() as db:
        assert [item[1] for item in library.rotation(db)] == [first, third]


def test_feedback_bias_is_scoped_and_does_not_force_repeats(radio, tmp_path, monkeypatch):
    import sc_radio_library as module
    library = module.Library(tmp_path, "pilot")
    songs = []
    for index in range(5):
        path = library.music / "calm" / f"{index}.wav"
        path.write_bytes(bytes([index]) * 250)
        songs.append(module.Song(path, str(index), "calm", module._signature(path)).identified())
    context = "mining/calm"
    library.heard(songs[0], context)
    library.feedback(1, context)
    captured = {}
    def observe(pool, weights, k):
        captured.clear()
        captured.update(zip(pool, weights))
        return [pool[0]]
    monkeypatch.setattr(module.random, "choices", observe)
    library.choose(songs, "calm", context)
    assert songs[0] not in captured
    for song in songs[1:]:
        library.heard(song, context)
    library.choose(songs, "calm", context, songs[4])
    assert songs[4] not in captured and captured[songs[0]] > captured[songs[1]]
    library.choose(songs, "calm", "landing/calm", songs[4])
    assert captured[songs[0]] == captured[songs[1]]


def test_local_studio_request_and_response(radio, tmp_path):
    from sc_radio_studio import Studio
    async def run():
        s = instance(radio, tmp_path)
        studio = Studio(s.mix.library)
        assert "off" in studio.start()
        requests = []
        async def service(reader, writer):
            header = await reader.readuntil(b"\r\n\r\n")
            assert header.startswith(b"POST /v1/flight-mix HTTP/1.1")
            size = int(header.split(b"Content-Length: ")[1].split(b"\r\n")[0])
            data = json.loads(await reader.readexactly(size))
            requests.append(data)
            body = wave_bytes()
            writer.write(("HTTP/1.1 200 OK\r\nContent-Type: audio/wav\r\n"
                          f"Content-Length: {len(body)}\r\nX-Flight-Mix-Id: {data['request_id']}\r\n\r\n").encode()+body)
            await writer.drain()
            writer.close()
        async with await asyncio.start_server(service, "127.0.0.1", 0) as server:
            set_studio(studio.library, server.sockets[0].getsockname()[1])
            assert "Requested" in studio.start()
            assert "in progress" in studio.start()
            await studio.task
            assert "ready" in studio.status()
            assert "limit" in studio.start()
        assert len(requests) == 1
        assert set(requests[0]) == {"request_id", "brief", "seconds", "max_cents", "format"}
        assert requests[0]["max_cents"] == 0
        assert len(list(studio.library.cache.glob("*/*.wav"))) == 1
        await s.unload()
    asyncio.run(run())


@pytest.mark.parametrize("cancel", [True, False])
def test_no_late_takeover_and_no_uncertain_retry(radio, tmp_path, monkeypatch, cancel):
    import sc_radio_studio as module
    async def run():
        s = instance(radio, tmp_path)
        fill(s)
        set_studio(s.mix.library)
        async def stalled(*_):
            if cancel:
                await asyncio.sleep(60)
            return b"not audio"
        monkeypatch.setattr(module, "request", stalled)
        try:
            await command(s, "play")
            assert "Requested" in await command(s, "generate")
            await asyncio.sleep(.04)
            await call(s, "control", action="stop")
            assert not s.mix.active and not s.player.running
            studio = module.Studio(s.mix.library)
            assert "unresolved" in studio.start()
            assert "exact" in studio.resolve("incorrect")
            assert "acknowledged" in studio.resolve(studio.library.get("pending"))
            assert "limit" in studio.start()
            assert not list(studio.library.cache.glob("*/*.wav"))
        finally:
            await s.unload()
    asyncio.run(run())
