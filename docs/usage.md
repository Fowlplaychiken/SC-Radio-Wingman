# Set up SC Radio

[Installation and first station](../README.md) · [Report an issue](https://github.com/Fowlplaychiken/SC-Radio-Wingman/issues)

## Check the installation

Use Wingman AI with the public v3 skills API. After extracting the skill ZIP, look for `custom_skills/sc_radio/default_config.yaml`. If you see two nested `sc_radio` folders, move the inner one directly under `custom_skills`.

**Windows x64 with Wingman AI 3.3.4** can play direct HTTPS audio, podcast audio and your selected WAV or MP3 files without a separate player. Leave **mpv executable** blank. If Wingman finds mpv, it keeps using it. Otherwise it loads the included Windows media adapter only when playback starts. Windows must have media features enabled. Playback depends on the stream format and available codecs.

For broadcast song titles, other Python versions or a stream that Windows cannot decode, choose an [mpv](https://mpv.io/installation/) setup method.

- **Windows x64 helper.** In the skill folder, right-click `setup-player.ps1` and choose **Run with PowerShell**. On Windows 11, you may need **Show more options**. The helper looks for an existing player. If needed, it downloads mpv and checks the archive and executable against [the bundled checksums](../player-windows.json). Leave **mpv executable** blank after a successful setup.
- **Your own player.** [Install mpv](https://mpv.io/installation/) for your system. If Wingman can’t find it, set **SC Radio → mpv executable** to the full path of `mpv.exe` on Windows or `mpv` elsewhere.

Reopen Wingman and add **SC Radio** to your assistant. Try “Tune in to HCN Radio.” You don’t need a personal playlist for the three presets.

## Play your music

In Wingman’s **Audio Library**, add MP3 or WAV files. In **SC Radio → Personal playlist**, select up to 100 tracks. Ask for a song, artist, album or genre. You can use a filename if a track has no tags. If two songs have the same title, add the artist or album.

| To do this | Try saying |
| --- | --- |
| See your selection | “List my albums.” |
| Start a mix | “Shuffle my music.” |
| Queue a song | “Play [song title] next.” |
| Check the queue | “What’s in my queue?” |
| Move through tracks | “Next track.” or “Previous track.” |
| Replay a track | “Restart this song.” or “Repeat this song.” |
| Adjust playback | “Pause the music.” or “Resume the music.” |
| Set an exact level | “Set music volume to 25%.” |
| Silence the player | “Mute the music.” or “Stop the music.” |

Mute carries over when you tune another station, switch to Flight Mix or change the volume. Say **“Unmute the music”** to hear the latest level. During a Flight Mix break you can pause and resume before the next track.

Start personal music before adding songs to the queue. A live station may return to the current broadcast after a pause. You can’t restart a live broadcast from the beginning.

## Flight Mix

1. Add MP3 or WAV files to Wingman’s **Audio Library** and choose them in **SC Radio → Personal playlist**. Start with several tracks. The download contains no music.
2. Say **“Play Flight Mix”**. On a paired VerseMFD Radio console, use **Prev** or **Next** to find **Flight Mix**, then tap **Tune**.
3. Try **“Set Flight Mix to calm”**, **“Play something energetic”** or **“Follow my flight.”** Changing the mood alone never starts the player.

| If you want to… | Say… |
| --- | --- |
| Hold one mood until changed | “Set Flight Mix to calm, cruise or energy” (choose one) |
| Return to automatic choices | “Follow my flight” |
| Influence a future pick | “More like this” or “Less like this” |
| Check or clear ratings | “Show Flight Mix preferences” or “Reset Flight Mix ratings” |
| Keep a copy | “Save this song” or “Save the previous song” |
| Hear it again | “List my favorites”, then “Play favorite one” |
| Get past a track or a break | “Skip” |
| Hear occasional fictional ads | “Turn station spots on” or “Turn station spots off” |

**Automatic moods.** With live Wingman telemetry, the station favors calmer music for mining, salvage and landing, a steady groove for quantum travel and higher energy for combat. It waits for a stable change and eases out of combat. A lost feed returns to a general mix. The station never reads game memory, controls the game or starts on its own. Manual moods work without telemetry.

**Organize music.** The station reads genre tags. For exact control, after the first tune, put your own tracks directly in the `Music/calm`, `Music/cruise` and `Music/energy` folders under Wingman’s generated files for `ScRadio/Flight Mix`. On Windows, paste `%APPDATA%\ShipBit\WingmanAI\generated_files\ScRadio\Flight Mix` into File Explorer. Use up to 100 files per folder, at most 128 MiB each. Missing styles fall back to available music. Rename any custom broadcast called “Flight Mix” to see the built-in station on the tablet.

**What stays local.** The station keeps recent track IDs, ratings by activity and mood, bookmarks and favorites per assistant. Skip leaves ratings alone. Favorites hold up to 2 GiB of exact audio outside the rotation cache. Save only music you can copy. Changes to the source before saving may make it unavailable. On live radio, “Save this song” bookmarks the station and broadcast title if available. It never records the stream. Ask for “my radio bookmarks” to see them.

**Voice and calls.** Music dips while Wingman speaks. Discord ducking remains optional. Fictional breaks are off by default. When enabled they use Wingman’s configured voice, which may use a paid speech service. They wait for at least four complete songs and 12 minutes, and defer to detected calls, speech and busy flight phases. They never turn on Radio Chatter.

**Optional models.** Named moods need no model call from the station. With **Interpret music descriptions** on, a short musical description can go to Wingman’s decision model. It can decline a poor match. [Original generation](studio.md) is a separate, advanced option, off by default.

## Add a station or podcast

Open **SC Radio → Station list**. Keep presets you want and add one source per line. Choose unique names of up to 60 characters. Replace the sample addresses with a broadcaster’s direct HTTPS audio stream or a publisher’s public HTTPS podcast feed.

```text
My station = https://radio.example.org/live.mp3
My podcast = rss:https://podcast.example.org/feed.xml
```

Save and say “Play My podcast.” SC Radio looks for a recent playable audio episode, using publication dates when available. For a working station example, see the [preset sources](../NOTICE.md).

### YouTube, Twitch and PulseNet

For these optional sources, use mpv with [yt-dlp](https://github.com/yt-dlp/yt-dlp#installation) and a [supported JavaScript runtime](https://github.com/yt-dlp/yt-dlp/wiki/EJS). Make sure `yt-dlp` is on your system’s PATH, then restart Wingman.

- Add a public YouTube video, playlist or live link, or a Twitch channel or video, using `Name = URL` in **Station list**.
- For [PulseNet playlists](https://www.youtube.com/@PulseNetLIVE/playlists), enable **PulseNet (YouTube)** and try “Tune in to PulseNet” or “Play Crosswind.”

## Use a tablet

Switching Wingman channels closes the player, even if you started it from a tablet. When upgrading from an earlier version, quit Wingman completely once before installing to clear any paused player left by the previous version.

The [VerseMFD setup ZIP](https://github.com/Fowlplaychiken/SC-VerseMFD-Wingman-Module#add-a-display) includes SC Radio and the Wingman Navigation skill. Keep a single copy of each. If a panel says **Open Wingman** while the app is open, enable **Wingman Navigation & Tablet Controls** and **SC Radio** on the same assistant. Turn on **Tablet controls**, allow **Wingman Controls** in VerseMFD and ask “Check tablet controls.”

On **Radio console**, tap **Prev** or **Next** to browse the stations in your list. Audio continues until you choose **Tune** within 20 seconds. On older displays the same controls are on **Stations**. **Back** and **Skip** change tracks in a collection. **List** plays your personal playlist.

The meter shows your chosen volume. Say “Set music volume to 15%” for an exact setting. With mpv and **Wingman Controls 0.1.4** or later, long song titles scroll while playing. Windows audio shows the station name. If a name is hidden, use a short, unique label without a filename, link or address.

### Make room for voice chat on Windows

Enable **Let the Discord voice panel lower music** in SC Radio if you use the separate Voice Comms companion. Choose **Lower** for a quarter of the chosen level or **Silence** for zero. **Off** leaves your music alone. The companion must be running and have a signal. Its audio mode includes Discord notifications. Speaker detection requires Discord voice access.

SC Radio fades back after a short pause. If you adjust the volume during a call, it returns to the new level. This leaves the game, other players, assistant voice and your mute setting alone.

## Privacy

- Paired displays can show broadcast station and song labels, playback state, mute status and volume. Personal song and artist tags require **Show personal song titles on paired displays**. Missing tags stay blank. SC Radio never uses a filename or address as the display title.
- The optional voice feature reads a local lower-or-silence signal. It receives no participant names, channel data or audio.
- Online playback contacts the station or media provider. With PulseNet enabled, browsing can also fetch station lists from GitHub and YouTube. Use public links and leave credentials out of the station list.
- SC Radio reads personal music tags locally. When reporting a problem, remove private names, paths and URLs from any logs you share.

## Troubleshooting

| Problem | What to try |
| --- | --- |
| Player missing | Extract the entire skill, including `dependencies`. If Windows audio is unavailable, use the mpv helper or select your own executable. |
| Download or player verification failed | Don’t run the unverified player. If the helper identifies an incomplete or modified installation, quit Wingman and move only that SC Radio player folder aside. Run setup again or select a trusted mpv installation. |
| One station is silent | Try another preset. Check the source address and whether the broadcast is live. For a podcast, check that the feed includes a public HTTPS audio file. |
| Every source is silent | Check your default audio output. Say “Unmute the music,” set a volume and try again. Stop playback before switching players. |
| Wingman picks another skill | Start the request with “Use SC Radio.” |

## Update or remove

Stop playback and quit Wingman. For an update, move the old `sc_radio` folder outside `custom_skills` before extracting the new one. Keep the old folder until you’ve checked playback. Wingman saves your station list and music selection in your profile.

To uninstall, remove SC Radio from your assistant, quit Wingman and remove its folder from `custom_skills`. Your mpv installation, Audio Library and Flight Mix files stay in place. Back up any favorites before removing the separate Flight Mix folder.

[License](../LICENSE) · [Source and dependency notices](../NOTICE.md)
