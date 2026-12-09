# TwitchArchiver

> **This project is vibecoded.**
> It was developed with AI assistance, with the resulting code tested and reviewed manually.

A Python CLI utility for archiving Twitch VODs (plus optional thumbnails and chat replays) locally using the Twitch Helix API, `yt-dlp`, and a JSON index database.

## Features

* Archives VODs for one or multiple Twitch channels (`handles` or `--channels-file`).
* Skips the currently active livestream (matched by `stream_id`, not title).
* Downloads VODs via `yt-dlp` and remuxes to Matroska (`.mkv`) without re-encoding.
* Organizes files by creator, year, and month under `downloaded/`.
* Optional `--thumbnails` (`.jpg`) and `--chat` (`.chat.json`) sidecars, including automatic backfill for already-archived VODs still available on Twitch.
* Tracks completed archives in `downloaded/twitch-dl.json` (schema v3, with automatic migration from v1 and v2).
* Reconciles Twitch state, database entries, and local files safely (never deletes local media when Twitch removes a VOD).
* Supports `--dry-run`, `--limit`, `--since`, `--rate-limit`, `--quiet`, `--log-file`, and non-interactive `-ne` / `--no-errors` mode (non-destructive).
* Handles `Ctrl+C` interruption, terminates the `yt-dlp` process tree (POSIX and Windows), and cleans up temporary `.part` / `.ytdl` files.

## Requirements

* Python 3.10+
* `ffmpeg` / `ffprobe` (recommended for remuxing, thumbnail conversion, and output validation)
* A Twitch Developer application (Client ID + Client Secret)
* Python dependencies:

```bash
python -m pip install -r requirements.txt
```

## Twitch API credentials

On first launch, if `twitch.env` does not contain credentials, the program prompts for them and writes `twitch.env`:

```dotenv
TWITCH_CLIENT_ID="your_client_id"
TWITCH_CLIENT_SECRET="your_client_secret"
```

Never commit `twitch.env` to a public repository (it is listed in `.gitignore`).

## Usage

Single channel:

```bash
python main.py examplestreamer
```

Multiple channels or from a file (see [channels.example.txt](channels.example.txt)):

```bash
python main.py streamer1 streamer2 -ne --thumbnails --chat
python main.py -c channels.txt -ne --thumbnails --chat
```

Useful options:

| Flag | Description |
|---|---|
| `-c`, `--channels-file PATH` | Read Twitch usernames from a file (one per line, `#` comments ignored) |
| `-ne`, `--no-errors` | Non-interactive mode: retries transient download errors with backoff, skips permanent failures, and never deletes files or DB entries |
| `--dry-run` | Simulate Twitch sync and reconciliation without downloading or modifying `twitch-dl.json` |
| `--limit N` | Consider at most the `N` newest VODs per channel |
| `--since YYYY-MM-DD` | Consider only VODs created on or after `YYYY-MM-DD` |
| `--rate-limit RATE` | Pass `--limit-rate` to `yt-dlp` (e.g., `5M`) |
| `--thumbnails` | Download VOD thumbnails as `.jpg` sidecars (and backfill missing ones) |
| `--chat` | Archive VOD chat replay as `.chat.json` sidecars (and backfill missing ones) |
| `-q`, `--quiet` | Suppress non-error stdout output |
| `--log-file PATH` | Append timestamped run output to a log file |

## File layout

```text
downloaded/
├── twitch-dl.json
└── Creator/
    └── 2026/
        └── 09/
            ├── 123456789_Creator_VOD title_2026-09-23 18-37-12.mkv
            ├── 123456789_Creator_VOD title_2026-09-23 18-37-12.jpg        # with --thumbnails
            └── 123456789_Creator_VOD title_2026-09-23 18-37-12.chat.json  # with --chat
```

Windows-invalid filename characters are sanitized when creating files, while original metadata is preserved in `downloaded/twitch-dl.json`.

## Database (`downloaded/twitch-dl.json`)

The database indexes successfully archived VODs keyed by Twitch VOD ID (string). Current schema version is `3`, with automatic migration from `1` and `2` and POSIX `fcntl.flock` locking for concurrent safety.

Each record stores:

* `id`, `stream_id`, `creator`, `title`, `created_at`, `duration`, `url`, `filename`
* `file_size` (`int | null`)
* `thumbnail_file` (`string | null`)
* `chat_file` (`string | null`)

## Project structure

```text
main.py               CLI, reconciliation, backfill, and orchestration
twitch_api.py         Twitch OAuth and Helix API client with retries
archive.py            Download candidate selection
downloader.py         yt-dlp wrapper, output validation, and cleanup
chat.py               Twitch GQL VOD chat downloader (.chat.json)
filename.py           Path resolution, sanitization, and containment checks
database.py           JSON database load/migrate/lock/save (schema v3)
tests/                Unit and regression test suite
requirements.txt      Python dependencies
channels.example.txt  Example channel list for --channels-file
ROADMAP.md            Project roadmap and completed milestones
AI-DOCUMENTATION.md   Detailed architecture and invariants
```

## Testing

Run the full test suite:

```bash
python -m unittest discover -s tests -v
```

Module self-tests can also be run directly:

```bash
python filename.py
python database.py
python downloader.py
```

## License

Licensed under the [GNU General Public License v3.0](LICENSE).
