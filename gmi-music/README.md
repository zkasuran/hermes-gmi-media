# gmi-music

Songs from lyrics and a style prompt with the MiniMax music models on GMI Cloud. Requires Hermes 0.21.6 or later and Python 3.11 or later.
Install with `hermes plugins install gmi-music` once listed in the catalog.

## Tools

| Tool | What it does |
|---|---|
| `gmicloud_music_compose` | Makes a song from `lyrics` (1 to 3500 characters, `[Verse]` and `[Chorus]` tags welcome) and an optional `style` (up to 2000 characters). Optional `title`, `model` and `format` (`mp3` or `wav`). Returns the saved file and a `media_tag` line to put in the reply. |
| `gmicloud_music_status` | Waits for a song that compose reported as `pending` and saves it. Costs nothing extra. |
| `gmicloud_music_models` | Lists the active music models with their live price and options. Free. |

The default model is `minimax-music-3.0`, then `minimax-music-2.5`. The tools appear once `GMI_API_KEY` is set.

## Setup

Set `GMI_API_KEY` through Hermes setup for the active profile. Get a key at <https://console.gmicloud.ai>.
Example: "Write a short acoustic song about a morning walk and make it with gmicloud_music_compose."

## Cost and data disclosure

Every song spends the user's GMI credits with no Hermes approval prompt. At the time of writing both models list `$0.15 per song (up to 5 minutes)`. The price comes live from GMI and is returned with each result.
Lyrics and style text go to console.gmicloud.ai. The song is downloaded over HTTPS from the URL GMI returns and written to `$HERMES_HOME/cache/generated/audio/`. There is no telemetry and there are no background processes. No user files are read.

## Behaviour worth knowing

- GMI accepts a music job only after it has run, so the submit call takes 30 to 60 seconds. The plugin allows it up to 120 seconds.
- If that call times out the plugin looks at the account's recent jobs once. A job with the same model and payload is collected and not submitted again. If none is found the error says so and nothing is retried.
- A song that is not ready after 180 seconds comes back as `pending` with a `request_id`. It is already billed. Call `gmicloud_music_status` and never compose the same song again.
- Music models can show no warm worker and still accept jobs, so the plugin does not require one.

## Limits

- Verified live: `minimax-music-3.0`, `mp3`, one 47 second song in 65 seconds end to end. `minimax-music-2.5`, `wav` and `pcm` are covered by offline tests against the real schemas, not by a live run.
- No editing, extending, stems or voice cloning. Lyrics are required by these models.
- No Hermes Desktop card: the result is a file and a `MEDIA:` line.
- Song quality and content rules are GMI's and MiniMax's. A refused job comes back as an error.
