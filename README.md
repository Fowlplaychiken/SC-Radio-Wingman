# SC Radio for Wingman

Ask the [Wingman AI](https://www.wingman-ai.com/) voice assistant to play **Star Citizen Radio**, **The Base** or **HCN Radio**. Add your own stations, podcasts or music. SC Radio has its own volume, so you can turn down the music without changing Wingman’s voice.

**[Download SC Radio](downloads/sc_radio-0.2.10.zip)** · [SHA-256 checksum](downloads/sc_radio-0.2.10.zip.sha256) · [Setup and troubleshooting](docs/usage.md)

![SC Radio station dial](assets/sc-radio.svg)

## Start listening

1. Quit Wingman. Extract the `sc_radio` folder into Wingman’s `custom_skills` folder. On Windows, open `%APPDATA%\ShipBit\WingmanAI\custom_skills`.
2. SC Radio uses [mpv](https://mpv.io/installation/) for playback. On Windows x64, right-click `sc_radio\setup-player.ps1` and choose **Run with PowerShell**. If you already have mpv, you can select it under **mpv executable** instead.
3. Reopen Wingman, enable **SC Radio** for your assistant and say **“Tune in to Star Citizen Radio.”**

## Try saying

- “List my radio stations.”
- “Tune in to The Base.”
- “Set music volume to 15%.”
- “Stop the music.”

For personal music, add MP3 or WAV files to Wingman’s **Audio Library**. Select them in **SC Radio → Personal playlist**, then say **“Shuffle my music.”**

## Optional tablet controls

Enable [Wingman Navigation](https://github.com/Fowlplaychiken/SC-VerseMFD-Wingman-Module) for the same assistant and turn on **Tablet controls**. In [VerseMFD](https://mfd.verseguide.com/), add **Wingman · Radio console**. Browse your own stations with **Prev** and **Next**, then tap **Tune**. Long song titles scroll when a station supplies them.

[Display options and Discord audio](docs/usage.md#use-a-tablet) · [Add stations](docs/usage.md)
