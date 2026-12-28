# SC Radio for Wingman

Ask the [Wingman AI](https://www.wingman-ai.com/) voice assistant to play **Star Citizen Radio**, **The Base** or **HCN Radio**. Add your own stations, podcasts or music. SC Radio has its own volume, so you can turn down the music without changing Wingman’s voice.

**[Download SC Radio](downloads/sc_radio-0.3.1.zip)** · [SHA-256 checksum](downloads/sc_radio-0.3.1.zip.sha256) · [Setup and troubleshooting](docs/usage.md)

![SC Radio station dial](assets/sc-radio.svg)

## Start listening

1. Quit Wingman. Extract the `sc_radio` folder into Wingman’s `custom_skills` folder. On Windows, open `%APPDATA%\ShipBit\WingmanAI\custom_skills`.
2. Reopen Wingman, enable **SC Radio** on your assistant and leave **mpv executable** blank. The Windows x64 package includes the adapter for Windows audio. Existing mpv installations still take priority.
3. Say **“List my radio stations.”** Pick one and ask Wingman to tune in.

**Using VerseMFD?** Start with the [all-in-one setup ZIP](https://github.com/Fowlplaychiken/SC-VerseMFD-Wingman-Module#add-a-display). It already includes SC Radio. Enable **Tablet controls** in Wingman Navigation on the same assistant.

## Try saying

- “List my radio stations.”
- “Tune in to The Base.”
- “Set music volume to 15%.”
- “Stop the music.”

For personal music, add MP3 or WAV files to Wingman’s **Audio Library**. Select them in **SC Radio → Personal playlist**, then say **“Shuffle my music.”**

## Flight Mix

Say **“Play Flight Mix”** to turn your selected music into a station. It follows Wingman’s activity signals when available. Try **“Keep it calm”**, **“Save the previous song”** or **“Follow my flight.”**

Local playback works without a music account. Bring your own tracks. [Sort them by mood, replay favorites or turn on fictional sponsor breaks](docs/usage.md#flight-mix).

## Optional tablet controls

Enable [Wingman Navigation](https://github.com/Fowlplaychiken/SC-VerseMFD-Wingman-Module) for the same assistant and turn on **Tablet controls**. In [VerseMFD](https://mfd.verseguide.com/), add **Wingman · Radio console**. Browse your own stations with **Prev** and **Next**, then tap **Tune**. Long song titles scroll when a station supplies them.

[Display options and Discord audio](docs/usage.md#use-a-tablet) · [Add stations](docs/usage.md)
