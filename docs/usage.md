# Set up SC Radio

[Installation and first station](../README.md) · [Report an issue](https://github.com/Fowlplaychiken/SC-Radio-Wingman/issues)

## Check the installation

Use Wingman AI with the public v3 skills API. After extracting the skill ZIP, look for `custom_skills/sc_radio/default_config.yaml`. If you see two nested `sc_radio` folders, move the inner one directly under `custom_skills`.

SC Radio uses **mpv** for playback. Choose one setup method.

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

Start personal music before adding songs to the queue. A live station may return to the current broadcast after a pause. You can’t restart a live broadcast from the beginning.

## Add a station or podcast

Open **SC Radio → Station list**. Keep presets you want and add one source per line. Choose unique names of up to 60 characters. Replace the sample addresses with a broadcaster’s direct HTTPS audio stream or a publisher’s public HTTPS podcast feed.

```text
My station = https://radio.example.org/live.mp3
My podcast = rss:https://podcast.example.org/feed.xml
```

Save and say “Play My podcast.” SC Radio looks for a recent playable audio episode, using publication dates when available. For a working station example, see the [preset sources](../NOTICE.md).

### YouTube, Twitch and PulseNet

For these sources, install [yt-dlp](https://github.com/yt-dlp/yt-dlp#installation) and a [supported JavaScript runtime](https://github.com/yt-dlp/yt-dlp/wiki/EJS). Make sure `yt-dlp` is on your system’s PATH, then restart Wingman.

- Add a public YouTube video, playlist or live link, or a Twitch channel or video, using `Name = URL` in **Station list**.
- For [PulseNet playlists](https://www.youtube.com/@PulseNetLIVE/playlists), enable **PulseNet (YouTube)** and try “Tune in to PulseNet” or “Play Crosswind.”

## Use a tablet

Follow the [Wingman Navigation display setup](https://github.com/Fowlplaychiken/SC-VerseMFD-Wingman-Module#add-a-display). Use the same assistant for SC Radio and Navigation. Turn on **Tablet controls**, allow **Wingman Controls** in VerseMFD and ask “Check tablet controls.”

On **Wingman · Stations**, tap **Prev** or **Next** to browse. Tap **Tune** within 20 seconds to switch. If your selection expires or the list changes, choose the station again. For precise volume, say “Set music volume to 15%.”

The display follows playback changes made through SC Radio. While idle, it shows the volume for the next station. Changes made in another player may not appear. If a station name is missing, try a short name that starts with a letter or digit and uses only English letters, digits, spaces, hyphens or underscores.

## Privacy

- The tablet can show station names, playback state, mute status and volume. SC Radio keeps personal track titles, file paths and stream addresses out of the tablet status. Use station names you’re comfortable displaying.
- Online playback contacts the station or media provider. With PulseNet enabled, browsing can also fetch station lists from GitHub and YouTube. Use public links and leave credentials out of the station list.
- SC Radio reads personal music tags locally. When reporting a problem, remove private names, paths and URLs from any logs you share.

## Troubleshooting

| Problem | What to try |
| --- | --- |
| Player missing | Run the Windows helper or select the full path to your installed mpv executable. |
| Download or player verification failed | Don’t run the unverified player. If the helper identifies an incomplete or modified installation, quit Wingman and move only that SC Radio player folder aside. Run setup again or select a trusted mpv installation. |
| One station is silent | Try another preset. Check the source address and whether the broadcast is live. For a podcast, check that the feed includes a public HTTPS audio file. |
| Every source is silent | Check your default audio output. Say “Unmute the music,” set a volume and try again. Stop playback before switching players. |
| Wingman picks another skill | Start the request with “Use SC Radio.” |

## Update or remove

Stop playback and quit Wingman. For an update, move the old `sc_radio` folder outside `custom_skills` before extracting the new one. Keep the old folder until you’ve checked playback. Wingman saves your station list and music selection in your profile.

To uninstall, remove SC Radio from your assistant, quit Wingman and remove its folder from `custom_skills`. Your mpv installation and Audio Library stay in place.

[License](../LICENSE) · [Source and dependency notices](../NOTICE.md)
