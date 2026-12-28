# Connect an optional music generator

[Flight Mix](usage.md#flight-mix) plays your own library without a generator. This option is for people who already run a compatible music service on the same PC. **SC Radio includes the client only.** A music service may charge for requests. Leave this off unless you know its costs and have permission to save and replay its output.

## Start with one request

1. Add at least one song and play Flight Mix once. Open `%APPDATA%\ShipBit\WingmanAI\generated_files\ScRadio\Flight Mix` in File Explorer on Windows.
2. Start your trusted local service. Confirm that it implements the contract below, enforces the price ceiling and logs request IDs.
3. Save the following as `studio.json` in the Flight Mix folder. Replace the port with your service’s port. Keep provider keys in the service.
4. While Flight Mix is playing, ask **“Generate one original for Flight Mix.”** Ask **“Check my studio status”** for the result. The song joins the rotation when ready.

```json
{
  "port": 8765,
  "daily_tracks": 2,
  "cache_mib": 256,
  "max_cents_per_track": 0,
  "automatic": false,
  "originals_with_replay_rights": true
}
```

The example allows only free generation. Set the rights flag to true only after checking the terms. Set `automatic` to true for background requests when you tune in or a song finishes. To disable generation, stop the station and remove `studio.json`. A request already sent may still finish at the service.

Each assistant has its own limit of 1–12 requests per UTC day and a 48–1024 MiB rotating cache. The settings file applies to all assistants. The maximum cost is 0–500 cents per track. The service must enforce this before incurring a charge. Favorites live outside the rotation.

## Service contract

Listen on IPv4 loopback, port 1024–65535. Accept an HTTP POST to `/v1/flight-mix` with `Content-Type: application/json`. An example request follows.

```json
{
  "request_id": "962a234cff9e4b84870499da4df18f6e",
  "brief": "Instrumental space ambient, glass bells, low pulse, 76 BPM",
  "seconds": 90,
  "max_cents": 0,
  "format": "wav-pcm16"
}
```

Deduplicate on the 32-character request ID. The client cycles through original instrumental briefs for the three moods. It sends no telemetry, song files, chat, voice recordings or player identity. Activity and taste determine which tracks play locally.

Within 120 seconds return HTTP/1.1 200 with `Content-Type: audio/wav`, an exact `Content-Length` and `X-Flight-Mix-Id` matching the request ID. Send a complete RIFF WAV body up to 48 MiB, 16-bit PCM, one or two channels, 10–240 seconds at 22,050, 24,000, 32,000, 44,100 or 48,000 Hz. Redirects, chunked or compressed responses, file paths and URLs are unsupported.

## After an interrupted or rejected request

Generation pauses if the outcome is unknown, even across restarts. Check your service’s log and billing record. Once you know the outcome, give Wingman the exact request ID and ask it to acknowledge that studio receipt. This clears the hold without retrying or refunding the request. Failed attempts still count toward the daily limit. Local music continues to work.
