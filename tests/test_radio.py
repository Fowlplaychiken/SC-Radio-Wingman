import asyncio
import importlib.util
import json
import os
import subprocess
import struct
import sys
import threading
import wave
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT


def test_panel_reader_lifecycle_and_overlap(radio):
    pilot = SimpleNamespace(name="test-profile")
    first = radio.ScRadio({"audio_config": None}, None, pilot)
    second = radio.ScRadio({"audio_config": None}, None, pilot)

    async def run():
        try:
            assert await radio.sc_panel_link_v1.sample(pilot, "radio") is None
            await second.unload()
            result = await radio.sc_panel_link_v1.sample(pilot, "radio")
            assert json.loads(result)["state"] == "idle"
            assert first.portal._thread is None
            await first.unload()
            assert await radio.sc_panel_link_v1.sample(pilot, "radio") is None
            assert await first._panel_reading() is None
        finally:
            await first.unload()
            await second.unload()

    asyncio.run(run())


def test_direct_tablet_call_registers_for_channel_cleanup(radio):
    pilot = SimpleNamespace(name="tablet")
    config = {"stations": "Test = https://example.com/stream", "audio_config": None}

    async def run():
        current = radio.ScRadio(config, None, pilot)
        try:
            assert current.is_prepared is False
            await current.execute_tool("sc_radio_list", {"kind": "stations"}, None)
            worker = current.portal._thread
            assert worker.is_alive()
            # WingmanSkillManager.unload_skills skips unprepared skills.
            if current.is_prepared:
                await current.unload()
            assert current.closed and not worker.is_alive()
            replacement = radio.ScRadio(config, None, pilot)
            try:
                state = await radio.sc_panel_link_v1.sample(pilot, "radio")
                assert json.loads(state)["state"] == "idle"
            finally:
                await replacement.unload()
        finally:
            await current.unload()

    asyncio.run(run())


def test_failed_preparation_never_starts_the_radio_worker(radio):
    async def denied():
        return False, "private validation detail"

    async def run():
        skill = radio.ScRadio({}, None, None)
        skill.ensure_activated = denied
        try:
            result = await skill.execute_tool("sc_radio_list", {"kind": "stations"}, None)
            assert result == ("SC Radio is unavailable.", "")
            assert skill.portal._thread is None
        finally:
            await skill.unload()

    asyncio.run(run())


def test_display_status_is_read_only_and_does_not_wait_for_playback(radio):
    skill = radio.ScRadio({"stations": "The Base = https://example.com/live", "audio_config": None}, None, None)

    async def run():
        try:
            async def start(*args, **kwargs):
                skill.player.process = SimpleNamespace(returncode=None)

            async def command(*args):
                return None

            skill.player.start = start
            skill.player.command = command
            await skill._play("station", "The Base")
            await skill._control("pause")
            await skill._control("mute")
            # A held playback lock must not delay display requests.
            async with skill.lock:
                body = await asyncio.wait_for(
                    skill.execute_tool("sc_radio_control", {"action": "status", "status_format": "display"}, None),
                    timeout=1,
                )
            assert json.loads(body[0]) == {
                "v": 1, "state": "paused", "volume": 50, "muted": True, "station": "The Base",
            }
            skill.display_paused = None
            assert json.loads(skill._display_status())["state"] == "unknown"
            skill.source = ("song", "private filename")
            skill.display_paused = False
            skill.display_station = None
            assert json.loads(skill._display_status())["station"] is None
            skill.player.process = None
            assert json.loads(skill._display_status()) == {
                "v": 1, "state": "idle", "volume": 50, "muted": None, "station": None,
            }
        finally:
            await skill.unload()

    asyncio.run(run())


@pytest.fixture
def radio(monkeypatch, tmp_path):
    # Stock ModuleManager loads main.py by filename with a top-level module name.
    file_service = ModuleType("services.file")
    file_service.get_audio_library_dir = lambda: str(tmp_path)
    skill_module = ModuleType("skills.skill_base")

    class Skill:
        def __init__(self, config, settings, wingman):
            self.config = config
            self.wingman = wingman
            self.unloaded = False
            self.is_prepared = False

        async def ensure_activated(self):
            self.is_prepared = True
            return True, ""

        def retrieve_custom_property_value(self, name, errors):
            return self.config.get(name)

        async def unload(self):
            self.unloaded = True

    skill_module.Skill = Skill
    monkeypatch.setitem(sys.modules, file_service.__name__, file_service)
    monkeypatch.setitem(sys.modules, skill_module.__name__, skill_module)
    monkeypatch.syspath_prepend(str(SKILL_DIR / "dependencies"))
    spec = importlib.util.spec_from_file_location("sc_radio", SKILL_DIR / "main.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_station_config_and_validation(radio):
    config = yaml.safe_load((SKILL_DIR / "default_config.yaml").read_text(encoding="utf-8"))
    assert config["module"] == "skills.sc_radio.main"
    assert config["name"] == radio.ScRadio.__name__
    assert config["api_version"] == 3
    stations = next(
        item["value"] for item in config["custom_properties"] if item["id"] == "stations"
    )
    audio_config = next(
        item["value"] for item in config["custom_properties"] if item["id"] == "audio_config"
    )
    assert audio_config["volume"] == 0.5
    assert radio.stations_from(stations) == {
        "The Base": "https://listen.thebase.sc",
        "HCN Radio": "https://hcnradio.ddns.me/stream/1/",
        "Star Citizen Radio": "https://streaming.live365.com/a31263",
    }
    assert radio.stations_from("Friend = https://example.com/listen?codec=mp3") == {
        "Friend": "https://example.com/listen?codec=mp3"
    }
    assert radio.stations_from(
        "Podcast = rss:https://feeds.example.org/show.xml\n"
        "Video = https://youtu.be/example\nTwitch = https://www.twitch.tv/example"
    ) == {
        "Podcast": "rss:https://feeds.example.org/show.xml",
        "Video": "resolver:https://youtu.be/example",
        "Twitch": "resolver:https://www.twitch.tv/example",
    }
    assert radio.stations_from("Other = https://notyoutube.com/@person/live") == {
        "Other": "https://notyoutube.com/@person/live",
    }
    defaulted = radio.ScRadio({"audio_config": None}, None, None)
    assert defaulted._volume() == 50
    saved_muted = radio.ScRadio({"audio_config": SimpleNamespace(volume=0)}, None, None)
    assert saved_muted._volume() == 0
    for invalid in (
        "Bad = file:///etc/passwd",
        "Bad = http://example.com",
        "Bad = https://user:pass@example.com",
        "Bad = https://example.com:abcd",
        "A = https://example.com\na = https://example.net",
        "Bad RSS = rss:http://feeds.example.org/feed.xml",
    ):
        with pytest.raises(ValueError):
            radio.stations_from(invalid)


def test_pulsenet_is_opt_in_and_uses_existing_player(radio, monkeypatch, tmp_path):
    live = "https://www.youtube.com/channel/UCIMaIJsfJEMi5yJIe5nAb0g/live"
    playlist = "https://www.youtube.com/playlist?list=PLExample"
    next_playlist = "https://www.youtube.com/playlist?list=PLOtherExample"
    config = {"stations": "The Base = https://listen.thebase.sc", "audio_config": None}
    skill = radio.ScRadio(config, None, None)
    starts = []
    resolver = tmp_path / "yt-dlp.exe"

    async def catalogue():
        return {"PulseNet": live, "CrossWind": playlist, "NovaBeat": next_playlist}

    async def start(_executable, sources, volume, **options):
        starts.append((sources, volume, options))

    monkeypatch.setattr(skill.pulsenet, "stations", catalogue)
    monkeypatch.setattr(skill.player, "start", start)
    monkeypatch.setattr(radio.shutil, "which", lambda _name: None)

    async def run():
        assert "PulseNet" not in await skill._list("stations")
        config["pulsenet_enabled"] = True
        assert await skill._list("stations") == "Stations: The Base, PulseNet, CrossWind, NovaBeat."
        assert "Install yt-dlp" in await skill._play("station", "PulseNet")
        assert not starts
        monkeypatch.setattr(radio.shutil, "which", lambda _name: str(resolver))
        assert await skill._play("station", "pulsenet") == "Playing PulseNet."
        assert await skill._play("station", "CrossWind") == "Playing CrossWind."
        assert skill.source == ("online_playlist", "CrossWind")
        assert "choose available" in await skill._play(
            "station_mix", station_names=["PulseNet", "Crosswind"],
        )
        assert await skill._play("station_mix", station_names=["NovaBeat", "crosswind"]) == (
            "Playing PulseNet mix: NovaBeat, CrossWind."
        )
        assert await skill._play("station", "The Base") == "Playing The Base."
        assert starts == [
            ([live], 50, {"shuffle": False, "youtube_resolver": str(resolver)}),
            ([playlist], 50, {"shuffle": False, "youtube_resolver": str(resolver)}),
            ([next_playlist, playlist], 50, {"shuffle": False, "youtube_resolver": str(resolver)}),
            (["https://listen.thebase.sc"], 50, {"shuffle": False}),
        ]

    asyncio.run(run())


def test_user_rss_and_video_sources_dispatch_without_pulsenet(radio, monkeypatch, tmp_path):
    config = {"stations": (
        "Podcast = rss:https://feeds.example.org/feed.xml\n"
        "Video = https://www.youtube.com/watch?v=example"
    ), "audio_config": None, "pulsenet_enabled": False}
    skill = radio.ScRadio(config, None, None)
    starts = []
    resolver = tmp_path / "yt-dlp.exe"

    def enclosure(url):
        assert url == "https://feeds.example.org/feed.xml"
        return "https://cdn.example.org/newest.mp3"

    async def start(_executable, sources, volume, **options):
        starts.append((sources, options))

    monkeypatch.setattr(radio, "latest_audio_enclosure", enclosure)
    monkeypatch.setattr(skill.player, "start", start)
    monkeypatch.setattr(radio.shutil, "which", lambda _name: str(resolver))

    async def run():
        assert await skill._play("station", "Podcast") == "Playing Podcast."
        assert await skill._play("station", "Video") == "Playing Video."
        assert starts == [
            (["https://cdn.example.org/newest.mp3"], {"shuffle": False}),
            (["https://www.youtube.com/watch?v=example"], {
                "shuffle": False, "youtube_resolver": str(resolver),
            }),
        ]

    asyncio.run(run())


def test_rss_parser_selects_latest_audio_enclosure_and_rejects_unsafe(radio, monkeypatch):
    import sc_radio_sources as sources

    feed = b"""<rss><channel>
      <item><pubDate>Thu, 05 Nov 2026 10:00:00 GMT</pubDate>
        <enclosure url="https://cdn.example.org/old.mp3" type="audio/mpeg"/></item>
      <item><pubDate>Thu, 05 Nov 2026 12:00:00 GMT</pubDate>
        <enclosure url="https://127.0.0.1/private.mp3" type="audio/mpeg"/>
        <enclosure url="https://cdn.example.org/new.mp3" type="audio/mpeg"/></item>
    </channel></rss>"""
    monkeypatch.setattr(sources, "_read_feed", lambda _url: feed)
    monkeypatch.setattr(sources, "_public_https_url", lambda url: "127.0.0.1" not in url)
    assert sources.latest_audio_enclosure("https://feeds.example.org/show.xml") == (
        "https://cdn.example.org/new.mp3"
    )
    monkeypatch.setattr(sources, "_read_feed", lambda _url: b"<rss><channel/></rss>")
    with pytest.raises(ValueError, match="No valid"):
        sources.latest_audio_enclosure("https://feeds.example.org/show.xml")


def test_pulsenet_catalog_refresh_and_outage(radio, monkeypatch):
    import sc_radio_pulsenet as catalog

    placeholder = "UUIMaIJsfJEMi5yJIe5nAb0g"
    source = f"""window.STATIONS = [
        {{label: 'Placeholder', playlistId: '{placeholder}'}},
        {{label: 'CrossWind', playlistId: 'PLdistinct123', live: false}},
        {{label: 'Duplicate', playlistId: 'PLdistinct123'}},
        {{label: 'crosswind', playlistId: 'PLdifferent456'}},
    ];"""
    live = {"PulseNet": catalog.PULSENET_LIVE_URL}
    expected = live | {"CrossWind": "https://www.youtube.com/playlist?list=PLdistinct123"}
    assert catalog.parse_catalog(source) == expected
    with pytest.raises(ValueError):
        catalog.parse_catalog(source + "fetch('https://example.com');")

    responses = iter((expected, OSError("offline"), live))

    def fetch():
        result = next(responses)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(catalog, "_fetch_catalog", fetch)
    monkeypatch.setattr(catalog, "_fetch_channel_catalog", lambda: {})
    monkeypatch.setattr(catalog, "_REFRESH_SECONDS", 0)
    monkeypatch.setattr(catalog, "_RETRY_SECONDS", 0)

    async def run():
        stations = catalog.PulseNetCatalog()
        assert await stations.stations() == expected
        assert await stations.stations() == expected
        assert await stations.stations() == live

    asyncio.run(run())


def test_pulsenet_discovers_a_new_official_playlist(radio):
    import sc_radio_pulsenet as catalog

    def card(playlist, title):
        return {"lockupViewModel": {
            "contentType": "LOCKUP_CONTENT_TYPE_PLAYLIST",
            "contentId": playlist,
            "metadata": {"lockupMetadataViewModel": {"title": {"content": title}}},
        }}

    data = {
        "metadata": {"channelMetadataRenderer": {"externalId": catalog._CHANNEL_ID}},
        "contents": {"twoColumnBrowseResultsRenderer": {"tabs": [{"tabRenderer": {
            "selected": True,
            "title": "Playlists",
            "content": {"items": [
                card("PLBreaker123", "Breaker Station"),
                card("PLCrosswind123", "Crosswind - Heritage"),
                card("PLNotStation123", "Behind the scenes"),
            ]},
        }}]}},
    }
    assert catalog.parse_channel_catalog("var ytInitialData = " + json.dumps(data)) == {
        "Breaker Station": "https://www.youtube.com/playlist?list=PLBreaker123",
        "Crosswind": "https://www.youtube.com/playlist?list=PLCrosswind123",
    }
    data["metadata"]["channelMetadataRenderer"]["externalId"] = "different-channel"
    with pytest.raises(ValueError, match="channel identity"):
        catalog.parse_channel_catalog("var ytInitialData = " + json.dumps(data))


def test_large_station_catalogue_lists_in_pages(radio):
    configured = "\n".join(f"Station {index:03} = https://example.com/{index}" for index in range(101))
    assert len(radio.stations_from(configured)) == 101
    skill = radio.ScRadio({"stations": configured, "audio_config": None}, None, None)
    try:
        result, _ = asyncio.run(skill.execute_tool("sc_radio_list", {"kind": "stations"}, None))
        assert "Station 031" in result and "Station 032" not in result
        assert "Next station offset: 32" in result
        result, _ = asyncio.run(skill.execute_tool("sc_radio_list", {"kind": "stations", "station_offset": 96}, None))
        assert "Station 100" in result and "Next station offset" not in result
    finally:
        asyncio.run(skill.unload())


def test_station_directory_preserves_playable_names_and_configured_precedence(radio, monkeypatch):
    label = 'Straße, "Orbit"'
    config = {"stations": f"{label} = https://example.org/private-stream", "audio_config": None}
    skill = radio.ScRadio(config, None, None)
    starts = []

    async def catalogue():
        assert config["pulsenet_enabled"]
        return {
            'STRASSE, "ORBIT"': "https://example.org/shadow",
            "PulseNet": "https://example.org/live",
            "Jazz, 雨": "https://example.org/playlist",
        }

    async def start(_executable, sources, volume, **options):
        starts.append(sources)

    monkeypatch.setattr(skill.pulsenet, "stations", catalogue)
    monkeypatch.setattr(skill.player, "start", start)
    tools = dict(skill.get_tools())
    schema = tools["sc_radio_list"]["function"]["parameters"]
    assert schema["properties"]["station_format"]["enum"] == ["json"]
    assert "station_format" not in schema["required"]
    assert all("station_format" not in spec["function"]["parameters"]["properties"]
               for name, spec in tools.items() if name != "sc_radio_list")
    args = {"kind": "stations", "station_format": "json"}
    try:
        result, speech = asyncio.run(skill.execute_tool("sc_radio_list", args, None))
        assert not speech
        assert json.loads(result) == {"v": 1, "offset": 0, "total": 1, "names": [label], "next_offset": None}
        config["pulsenet_enabled"] = True
        result, _ = asyncio.run(skill.execute_tool("sc_radio_list", args, None))
        page = json.loads(result)
        assert page == {
            "v": 1, "offset": 0, "total": 3, "names": [label, "PulseNet", "Jazz, 雨"], "next_offset": None,
        }
        assert asyncio.run(skill.execute_tool("sc_radio_list", {"kind": "stations"}, None)) == (
            f"Stations: {label}, PulseNet, Jazz, 雨.", "",
        )
        assert not starts
        play = {"kind": "station", "name": page["names"][0]}
        assert asyncio.run(skill.execute_tool("sc_radio_play", play, None)) == (f"Playing {label}.", "")
        assert starts == [["https://example.org/private-stream"]]
    finally:
        asyncio.run(skill.unload())


def test_station_directory_pages_only_display_names_and_rejects_invalid_requests(radio, monkeypatch):
    config = {"stations": "", "audio_config": SimpleNamespace(files=[])}
    skill = radio.ScRadio(config, None, None)
    monkeypatch.setattr(radio, "get_audio_library_dir", lambda: pytest.fail("Unexpected music lookup"))

    def call(**args):
        result, speech = asyncio.run(skill.execute_tool("sc_radio_list", args, None))
        assert not speech
        return result

    request = {"kind": "stations", "station_format": "json"}
    try:
        assert json.loads(call(**request)) == {"v": 1, "offset": 0, "total": 0, "names": [], "next_offset": None}
        assert call(**request, station_offset=1) == "No more stations."
        assert call(kind="stations") == "Stations: none."
        result, _ = asyncio.run(skill.execute_tool(
            "sc_radio_play", {"kind": "station", "name": "Missing"}, None,
        ))
        assert result.startswith("Source not found.")
        names = [f"Mix {i}" for i in range(64)]
        labels = ["Bad\u202ename", "https://example.org/hidden", *names]
        config["stations"] = "\n".join(f"{name} = https://example.org/{i}" for i, name in enumerate(labels))
        first = json.loads(call(**request))
        assert first == {"v": 1, "offset": 0, "total": 64, "names": names[:32], "next_offset": 32}
        assert json.loads(call(**request, station_offset=first["next_offset"])) == {
            "v": 1, "offset": 32, "total": 64, "names": names[32:], "next_offset": None,
        }
        assert call(**request, station_offset=64) == "No more stations."
        for invalid in (-1, True, 1.5, "1", None):
            assert call(**request, station_offset=invalid) == "Choose a nonnegative station offset."
        for args in ({"station_format": "json"}, {"kind": "songs", "station_format": "json"},
                     {"kind": "stations", "station_format": "xml"}, {"kind": "stations", "station_format": None}):
            assert "only when listing stations" in call(**args)
        assert "only when listing stations" in asyncio.run(skill.execute_tool(
            "sc_radio_play", {"kind": "station", "name": "Mix 1", "station_format": "json"}, None,
        ))[0]
    finally:
        asyncio.run(skill.unload())


def test_windows_player_fallback_is_lazy_and_scoped_to_missing_mpv(radio, monkeypatch):
    calls = []

    class Windows:
        running = False

        async def start(self, sources, volume, shuffle):
            self.running = True
            calls.append(("start", sources, volume, shuffle))

        async def command(self, *args):
            calls.append(args)

        def close(self):
            self.running = False
            calls.append(("close",))

    def missing(setting):
        if setting:
            raise radio.PlaybackError("Unverified player")
        raise radio.PlayerMissing("No player")

    monkeypatch.setattr(radio, "WindowsAudio", Windows)
    monkeypatch.setattr(radio, "player_executable", missing)

    async def exercise():
        player = radio.Player()
        assert player.windows is None and not player.running
        with pytest.raises(radio.PlaybackError, match="Unverified"):
            await player.start("invalid", ["a"], 7)
        with pytest.raises(radio.PlaybackError, match="needs mpv"):
            await player.start("", ["a"], 7, youtube_resolver="resolver")
        assert not calls
        await player.start("", ["chosen"], 7, shuffle=True)
        assert player.running and player.process is None
        await player.command("set_property", "mute", True)
        await player.stop()
        await player.stop()
        assert not player.running
        assert calls == [("start", ["chosen"], 7, True), ("set_property", "mute", True), ("close",)]

    asyncio.run(exercise())


def test_windows_audio_never_interprets_a_station_as_a_file_or_command(radio, tmp_path):
    from sc_radio_windows import _uri

    selected = tmp_path / "selected track.wav"
    selected.touch()
    assert _uri(str(selected)) == selected.as_uri()
    assert _uri("https://radio.example.org/music") == "https://radio.example.org/music"
    for value in ("http://radio.example.org/music", "file:///audio.wav", "relative.mp3", "app:open",
                  "https://invalid@example.org/", "https://127.0.0.1/a", str(tmp_path / "other.wav")):
        with pytest.raises(ValueError):
            _uri(value)


def test_windows_audio_error_does_not_pass_private_details_to_wingman(radio, monkeypatch):
    async def fail(*args):
        raise OSError("private file or station")

    def missing(_):
        raise radio.PlayerMissing("missing")

    monkeypatch.setattr(radio, "player_executable", missing)
    monkeypatch.setattr(radio.WindowsAudio, "start", fail)
    player = radio.Player()
    with pytest.raises(radio.PlaybackError, match="Windows could not play") as result:
        asyncio.run(player.start("", ["chosen"], 15))
    assert not player.running and "private" not in str(result.value)


@pytest.mark.skipif(os.name != "nt", reason="Windows player discovery")
def test_windows_player_prefers_existing_and_checks_managed_hash(radio, tmp_path, monkeypatch):
    for name in ("ProgramFiles", "LOCALAPPDATA", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path / name))
    managed = tmp_path / "LOCALAPPDATA" / "SC Radio/mpv-0.42.0-x64/mpv.exe"
    managed.parent.mkdir(parents=True)
    managed.write_bytes(b"not the pinned player")
    with pytest.raises(radio.PlaybackError, match="failed verification"):
        radio.player_executable("")

    existing = tmp_path / "ProgramFiles" / "mpv/mpv.exe"
    existing.parent.mkdir(parents=True)
    existing.touch()
    assert radio.player_executable("") == existing
    assert radio.player_executable(f'"{existing}"') == existing


def test_library_files_stay_inside_selection_and_library(radio, tmp_path):
    directory = tmp_path / "music"
    directory.mkdir()
    song = directory / "song.wav"
    song.touch()
    config = SimpleNamespace(
        files=[
            SimpleNamespace(path="music", name="song.wav"),
            SimpleNamespace(path=str(directory), name="song.wav"),
            SimpleNamespace(path="music", name="../song.wav"),
            SimpleNamespace(path="../music", name="song.wav"),
            SimpleNamespace(path="music", name="not-present.mp3"),
        ]
    )
    assert radio.library_tracks(tmp_path, config) == [song]


def test_skill_controls_one_owned_session_and_unloads(radio, tmp_path):
    class Player:
        running = False

        def __init__(self):
            self.starts, self.commands = [], []
            self.stops = 0
            self.loop_ids = []

        def record_loop(self):
            self.loop_ids.append(id(asyncio.get_running_loop()))

        async def start(self, executable, sources, volume, *, shuffle=False):
            self.record_loop()
            if self.running:
                await self.stop()
            self.starts.append((executable, sources, volume))
            self.shuffle = shuffle
            if sources[0] == "https://offline.example/":
                raise radio.PlaybackError("Audio could not start.")
            self.running = True

        async def stop(self):
            self.record_loop()
            self.running = False
            self.stops += 1

        async def command(self, *args):
            self.record_loop()
            self.commands.append(args)
            if args == ("get_property", "playlist-pos"):
                return int(("playlist-next", "weak") in self.commands)
            if args == ("get_property", "playlist-count"):
                return 2
            if args == ("get_property", "playlist"):
                return [{"filename": str(first)}, {"filename": str(second)}]

    first, second = tmp_path / "one.wav", tmp_path / "two.mp3"
    first.touch()
    second.touch()
    skill = radio.ScRadio(
        {
            "stations": "The Base = https://listen.thebase.sc\nOffline = https://offline.example/",
            "player_path": "owner path",
            "audio_config": SimpleNamespace(
                volume=0.25,
                files=[SimpleNamespace(path="", name=track.name) for track in (first, second)],
            ),
        },
        None,
        None,
    )
    skill.player = Player()

    def call(tool, **args):
        result, speech = asyncio.run(
            skill.execute_tool(f"sc_radio_{tool}", args, None)
        )
        assert not speech
        return result

    assert "one.wav" in call("list")
    assert "not found" in call("play", kind="station", name="https://example.net/")
    assert "Playing The Base" in call("play", kind="station", name="the base")
    assert skill.player.starts[-1][1:] == (["https://listen.thebase.sc"], 25)
    assert "playing: the base" in call("control", action="status").lower()
    assert "paused" in call("control", action="pause")
    assert "resumed" in call("control", action="resume")
    assert "15%" in call("volume", percent=15)
    assert "integer" in call("volume", percent=True)
    assert "Personal playlist" in call("play", kind="playlist")
    assert skill.player.starts[-1][1:] == ([str(first), str(second)], 15)
    assert skill.player.stops == 1
    assert "Skipped" in call("control", action="skip")
    assert skill.player.commands[-1] == ("playlist-next", "weak")
    assert "previous" in call("control", action="previous")
    assert skill.player.commands[-1] == ("playlist-prev", "weak")
    assert "playlist" in call("control", action="repeat_all")
    assert skill.player.commands[-1] == ("set", "loop-playlist", "inf")
    assert "current song" in call("control", action="repeat_one")
    assert skill.player.commands[-2:] == [("set", "loop-file", "inf"), ("set", "loop-playlist", "no")]
    assert "Repeat is off" in call("control", action="repeat_off")
    assert "Restarted" in call("control", action="restart")
    assert skill.player.commands[-1] == ("seek", 0, "absolute")
    assert "muted" in call("control", action="mute")
    assert skill.player.commands[-1] == ("set_property", "mute", True)
    assert "unmuted" in call("control", action="unmute")
    assert skill.player.commands[-1] == ("set_property", "mute", False)
    assert "25%" in call("volume", change=10)
    assert "one relative change" in call("volume", percent=20, change=10)
    assert "Shuffled personal playlist" in call("play", kind="playlist", shuffle=True)
    assert skill.player.shuffle is True
    assert skill.player.starts[-1][1:] == ([str(first), str(second)], 25)
    assert "only" in call("play", kind="station", name="The Base", shuffle=True).lower()
    assert "Playing two.mp3" in call("play", kind="song", name="two")
    assert skill.player.shuffle is False
    assert "Queued one.wav next" in call("queue", action="next", name="one")
    assert skill.player.commands[-1] == ("loadfile", str(first), "insert-next")
    assert "Music queue: one.wav, two.mp3" in call("queue", action="show")
    assert "could not start" in call("play", kind="station", name="Offline")
    assert "idle" in call("control", action="status")
    assert "Playing The Base" in call("play", kind="station", name="The Base")
    owner_loop_ids = set(skill.player.loop_ids)
    assert len(owner_loop_ids) == 1
    asyncio.run(skill.unload())
    assert skill.unloaded and not skill.player.running
    assert not any(
        thread.name == "sc-radio-owner" and thread.is_alive()
        for thread in threading.enumerate()
    )
    assert "disabled" in call("play", kind="station", name="The Base")


def tagged_wav(path, *, title, artist, album, number, genre="Space Folk"):
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        output.writeframes(b"\0" * 160)
    raw = path.read_bytes()

    def chunk(kind, data):
        return kind + struct.pack("<I", len(data)) + data + b"\0" * (len(data) % 2)

    tags = (b"INAM", title), (b"IART", artist), (b"IPRD", album), (b"ITRK", str(number)), (b"IGNR", genre)
    info = chunk(b"LIST", b"INFO" + b"".join(
        chunk(key, value.encode("utf-8") + b"\0") for key, value in tags
    ))
    path.write_bytes(raw[:4] + struct.pack("<I", len(raw) + len(info) - 8) + raw[8:] + info)


def test_tagged_album_artist_and_duplicate_titles(radio, tmp_path):
    first, second, other = (tmp_path / name for name in ("a.wav", "b.wav", "c.wav"))
    tagged_wav(first, title="Far Horizon", artist="The Crew", album="Homebound", number=2)
    tagged_wav(second, title="First Watch", artist="The Crew", album="Homebound", number=1)
    tagged_wav(other, title="Far Horizon", artist="Another Artist", album="Homebound", number=1)
    skill = radio.ScRadio({
        "stations": "The Base = https://listen.thebase.sc",
        "player_path": "owner path",
        "audio_config": SimpleNamespace(
            volume=0.25,
            files=[SimpleNamespace(path="", name=p.name) for p in (first, other, second)],
        ),
    }, None, None)
    starts = []

    async def start(executable, sources, volume, *, shuffle=False):
        starts.append((sources, shuffle))

    async def stop():
        pass

    skill.player = SimpleNamespace(start=start, stop=stop)
    def call(tool, **args):
        return asyncio.run(skill.execute_tool(f"sc_radio_{tool}", args, None))[0]

    try:
        assert "The Crew" in call("list", kind="artists")
        assert "Homebound" in call("list", kind="albums")
        assert "Space Folk" in call("list", kind="genres")
        assert "Far Horizon — The Crew (Homebound)" in call("list", kind="songs")
        assert "Several songs" in call("play", kind="song", name="Far Horizon")
        assert "Several artists" in call("play", kind="album", name="Homebound")
        assert not starts
        assert "Far Horizon" in call("play", kind="song", name="far horizon", artist="The Crew")
        assert starts[-1] == ([str(first)], False)
        assert "Homebound" in call("play", kind="album", name="homebound", artist="The Crew")
        assert starts[-1] == ([str(second), str(first)], False)
        assert "Shuffled The Crew" in call("play", kind="artist", name="the crew", shuffle=True)
        assert starts[-1] == ([str(first), str(second)], True)
        assert "Space Folk" in call("play", kind="genre", name="Space Folk")
        assert starts[-1] == ([str(first), str(other), str(second)], False)
    finally:
        asyncio.run(skill.unload())


def test_player_only_runs_selected_executable_and_kills_failed_start(radio, tmp_path, monkeypatch):
    executable = tmp_path / ("mpv.exe" if sys.platform == "win32" else "mpv")
    executable.touch()
    spawned = []

    class Process:
        returncode = None
        pid = 1234

        def kill(self):
            self.returncode = -1

        async def wait(self):
            return self.returncode

    async def spawn(*args, **kwargs):
        process = Process()
        spawned.append((args, kwargs, process))
        return process

    async def failed_start(_address):
        raise radio.PlaybackError("No audio opened.")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(radio, "_windows_job_for_pid", lambda _pid: None)
    player = radio.Player()
    monkeypatch.setattr(player, "_wait_for_audio", failed_start)

    async def run():
        with pytest.raises(radio.PlaybackError, match="absolute path"):
            await player.start("mpv", ["https://example.com"], 25)
        assert not spawned
        with pytest.raises(radio.PlaybackError, match="could not start"):
            await player.start(str(executable), ["https://example.com"], 25)
        args, kwargs, process = spawned[0]
        assert args[0] == str(executable) and args[-2:] == ("--", "https://example.com")
        assert "--ytdl=no" in args and "--tls-verify=yes" in args and "shell" not in kwargs
        assert "--shuffle" not in args
        assert process.returncode == -1 and not player.running
        with pytest.raises(radio.PlaybackError, match="could not start"):
            await player.start(str(executable), ["one.wav", "two.wav"], 25, shuffle=True)
        shuffled_args = spawned[1][0]
        assert "--shuffle" in shuffled_args[:-3]
        assert shuffled_args[-3:] == ("--", "one.wav", "two.wav")
        with pytest.raises(radio.PlaybackError, match="Online audio could not start"):
            await player.start(str(executable), ["https://www.youtube.com/"], 25, youtube_resolver="yt-dlp")
        youtube_args, _, youtube_process = spawned[2]
        assert "--ytdl=yes" in youtube_args and "--ytdl=no" not in youtube_args
        assert "--no-video" in youtube_args and "--force-window=no" in youtube_args
        assert "--script-opt=ytdl_hook-ytdl_path=yt-dlp" in youtube_args
        assert youtube_process.returncode == -1 and not player.running

    asyncio.run(run())


def test_windows_job_binding_failure_kills_and_reaps_child(radio, monkeypatch):
    monkeypatch.setattr(radio.os, "name", "nt")
    monkeypatch.setattr(radio.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(radio, "player_executable", lambda _configured: "mpv.exe")
    spawned = []

    class Process:
        returncode = None
        pid = 1234

        def kill(self):
            self.returncode = -1

        async def wait(self):
            return self.returncode

    async def spawn(*_args, **_kwargs):
        process = Process()
        spawned.append(process)
        return process

    def fail_binding(_pid):
        raise OSError("job assignment denied")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(radio, "_windows_job_for_pid", fail_binding)
    player = radio.Player()

    async def run():
        with pytest.raises(radio.PlaybackError, match="could not start"):
            await player.start("", ["https://example.com"], 50)
        assert spawned[0].returncode == -1
        assert player.process is None and player.job_handle is None

    asyncio.run(run())


@pytest.mark.skipif(os.name != "nt", reason="Windows Job Object lifecycle")
def test_windows_job_handle_close_terminates_benign_child(radio):
    async def run():
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            "import time; time.sleep(30)",
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        job = radio._windows_job_for_pid(process.pid)
        radio._close_windows_handle(job)
        await asyncio.wait_for(process.wait(), timeout=5)
        assert process.returncode is not None

    asyncio.run(run())


def test_player_correlates_ipc_response_and_reports_disconnect(radio):
    class Writer:
        message = None

        def write(self, message):
            self.message = message

        async def drain(self):
            pass

    async def run():
        player = radio.Player()
        player.process = SimpleNamespace(returncode=None)
        player.writer = Writer()
        player.reader = asyncio.StreamReader()
        player.reader.feed_data(
            b'{"event":"start-file"}\n'
            b'{"request_id":0,"error":"success"}\n'
            b'{"request_id":1,"error":"success","data":{"samplerate":44100}}\n'
        )
        assert await player.command("get_property", "audio-params") == {"samplerate": 44100}
        assert player.writer.message == (
            b'{"command": ["get_property", "audio-params"], "request_id": 1}\n'
        )
        player.reader.feed_eof()
        with pytest.raises(radio.PlaybackError, match="did not respond"):
            await player.command("get_property", "pause")

    asyncio.run(run())


def test_only_explicit_safe_tags_reach_displays(radio):
    from sc_radio_display import display_text, song_label

    assert song_label({"ARTIST": "Pilots", "TiTle": "Low Orbit"}) == "Pilots — Low Orbit"
    assert song_label({"icy-title": "New Track", "TITLE": "Station"}) == "New Track"
    assert song_label({"StreamTitle": "夜航"}) == "夜航"
    assert display_text("Lunar FM 98.3 & Co.") == "Lunar FM 98.3 & Co."
    assert song_label({"title": "a" * 200}) is None  # A long hex identifier.
    assert len(song_label({"title": "Low Orbit " * 20})) == 96
    for tags in ({"filename": "private"}, {"media-title": "private"}, {"title": "x.mp3"},
                 {"title": "bad\nname"}, {"title": "https://stream.invalid/?id=42"},
                 {"title": "C:\\Music\\song.wav"}, {"title": "Someone@example.com"},
                 {"title": "bad\u202evalue"}, {"title": "{plugins.name}"}, {"title": "a" * 520}):
        assert song_label(tags) is None


def test_private_tracks_need_consent_and_do_not_enter_model_answers(radio):
    config = {"stations": "", "tablet_music_titles": False}
    skill = radio.ScRadio(config, None, None)
    calls = []
    skill.player = SimpleNamespace(running=True, ipc_address="owned", _connect=None,
                                   titles=SimpleNamespace(sample=lambda *args: calls.append(1) or "A Song"))
    skill.source = ("song", "private filename")
    skill.display_paused = False
    assert "song" not in json.loads(skill._display_status(panel=True)) and not calls
    config["tablet_music_titles"] = True
    assert json.loads(skill._display_status(panel=True))["song"] == "A Song"
    assert "song" not in json.loads(skill._display_status())
    config["tablet_music_titles"] = False
    skill.source = ("station", "Lunar FM")
    assert json.loads(skill._display_status(panel=True))["song"] == "A Song"
    skill.player.running = False
    assert "song" not in json.loads(skill._display_status(panel=True))
    assert calls == [1, 1]


def test_player_tags_follow_track_and_subscription_ends_on_stop(radio):
    class Writer:
        def __init__(self):
            self.commands = []
            self.closed = False

        def write(self, data):
            self.commands.append(json.loads(data)["command"])

        async def drain(self):
            pass

        def close(self):
            self.closed = True

    async def run():
        reader, writer = asyncio.StreamReader(), Writer()
        player = radio.Player()

        async def connect(address):
            assert address == "owned"
            return reader, writer

        def sample():
            return player.titles.sample("owned", connect)

        async def send(message, expected):
            reader.feed_data(json.dumps(message).encode() + b"\n")
            async with asyncio.timeout(1):
                while sample() != expected:
                    await asyncio.sleep(0.005)

        assert sample() is None
        event = {"event": "property-change", "id": 1, "name": "metadata"}
        await send({**event, "data": {"icy-title": "First"}}, "First")
        await send({**event, "data": {"icy-title": "Second"}}, "Second")
        await send({"event": "end-file"}, None)
        await send({**event, "data": {"title": "Third"}}, "Third")
        assert writer.commands == [["observe_property", 1, "metadata"]]
        await player.stop()
        assert writer.closed and player.titles._task is None and player.titles.title is None

    asyncio.run(run())


def test_focus_releases_to_the_new_manual_level_even_after_silence(radio):
    focus = radio.RadioFocus()
    assert focus.level(80) == 80
    focus.step(0.25, 5, 0.22)
    assert focus.level(80) == 20
    focus.step(1.0, 5.5, 0.5)
    assert focus.level(40) == 10
    focus.step(0.0, 5.6, 0.1)
    assert focus.level(40) == 0
    focus.step(1.0, 6, 0.4)
    assert focus.level(40) == 0
    focus.step(1.0, 6.3, 0.1)
    assert 0 < focus.level(40) < 40
    focus.step(1.0, 7.3, 1.0)
    assert focus.level(40) == 40


def test_ducking_only_changes_the_owned_player_and_stops(radio):
    async def run():
        changes = []
        mode = ["lower"]
        skill = radio.ScRadio({"stations": "", "audio_config": None}, None, None)

        async def command(*args):
            assert args[:2] == ("set_property", "volume")
            changes.append(args[-1])

        skill.volume = skill.display_volume = 80
        skill.player = SimpleNamespace(running=True, command=command)
        assert skill.focus._task is None
        skill.focus.start(skill, lambda key: key == mode[0])
        try:
            async with asyncio.timeout(4):
                while not changes or changes[-1] != 20:
                    await asyncio.sleep(.01)
                async with skill.lock:
                    assert await skill._execute("sc_radio_volume", {"percent": 40}) == "SC Radio volume set to 40%."
                    assert changes[-1] == 10
                mode[0] = "silence"
                while changes[-1] != 0:
                    await asyncio.sleep(.01)
                mode[0] = ""
                while changes[-1] != 40:
                    await asyncio.sleep(.01)
                assert skill.display_volume == 40 and max(changes[changes.index(0):]) == 40
        finally:
            await skill.focus.stop()
        assert skill.focus._task is None and skill.focus.gain == 1.0

    asyncio.run(run())
