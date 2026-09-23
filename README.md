# TwitchArchiver

> **This project is vibecoded.**
> It was developed with the assistance of AI, with the resulting code tested and reviewed manually.

A small Python utility for archiving Twitch VODs locally using the Twitch API and `yt-dlp`.

The program keeps track of successfully archived VODs in a JSON database and avoids downloading the same VOD twice.

## Features

* Fetches all archived VODs from a Twitch channel.
* Skips the currently active livestream.
* Downloads VODs using `yt-dlp`.
* Stores videos as Matroska (`.mkv`) files without re-encoding.
* Organizes files by creator, year and month.
* Uses the Twitch VOD ID as the archive identity.
* Keeps Twitch metadata in a JSON database.
* Detects existing files that are missing from the database.
* Detects database entries whose local files are missing.
* Detects archived VODs that are no longer available through Twitch.
* Handles interrupted downloads and cleans up temporary files.
* Supports interactive retrying after failed downloads.
* Supports non-interactive error handling with `-ne` / `--no-errors`.

## Requirements

* Python 3
* A Twitch Developer application
* `requests`
* `yt-dlp`

Install the Python dependencies with:

```text
python -m pip install requests yt-dlp
```

`yt-dlp` can also be installed separately and made available through `PATH`.

## Twitch API credentials

The program requires a Twitch Client ID and Client Secret.

On first launch, if `twitch.env` does not contain the credentials, the program will ask for them and create/update the file automatically.

The file has this format:

```text
TWITCH_CLIENT_ID="your_client_id"
TWITCH_CLIENT_SECRET="your_client_secret"
```

Do not publish `twitch.env` or commit it to a public repository.

## Usage

Run:

```text
python main.py <twitch_handle>
```

For example:

```text
python main.py example
```

To automatically skip failed downloads instead of asking whether to retry:

```text
python main.py example -ne
```

`--no-errors` is equivalent:

```text
python main.py example --no-errors
```

## File layout

Downloaded videos are stored under `downloaded/`:

```text
downloaded/
└── Creator/
    └── 2026/
        └── 09/
            └── 123456789_Creator_VOD title_2026-09-23 18-37-12.mkv
```

The filename format is:

```text
<VOD ID>_<creator>_<title>_<date and time>.mkv
```

Windows-invalid filename characters are sanitized when creating the file, while the original Twitch metadata is preserved in the database.

## Database

The archive database is stored in:

```text
twitch-dl.json
```

The database contains only VODs that have been successfully associated with a local archived file.

The Twitch VOD ID is used as the unique identifier.

A database entry contains metadata such as:

* VOD ID
* stream ID
* creator
* title
* creation date
* duration
* Twitch URL
* local filename

The database is not intended to be a cache of Twitch. It represents the local archive.

### Missing local files

If a database entry exists but its local file is missing, the program reports the inconsistency.

In normal mode, it asks whether the database entry should be removed.

With `--no-errors`, the entry is removed automatically. If the VOD is still available on Twitch, it is then downloaded again during the same run.

### VODs removed from Twitch

A VOD that is no longer returned by Twitch is not automatically removed from the database.

If the local file still exists, the archive is kept.

If both the Twitch VOD and local file are unavailable, the database entry is still retained because there is no way to reconstruct the archive automatically.

## Current livestream handling

Twitch archived VODs can have the same title as the current livestream, so the title cannot be used to identify the live VOD.

The program compares the VOD's `stream_id` with the ID of the currently active stream.

If they match, the VOD is skipped.

Older VODs from previous streams with the same title are still downloaded normally.

## Download format

Videos are stored as Matroska files (`.mkv`).

`yt-dlp` is instructed to merge/remux the downloaded streams into MKV:

```text
--merge-output-format mkv
--remux-video mkv
```

No video re-encoding is performed by the archiver.

The temporary files created by `yt-dlp` are removed after successful or failed downloads.

## Error handling

By default, a failed download asks:

```text
Retry this download? [Y/N]:
```

`Y` retries the download.

`N` skips it.

With `-ne` / `--no-errors`, failed downloads are skipped automatically.

A failed or interrupted download is not added to the database.

Pressing `Ctrl+C` interrupts the current operation and terminates the `yt-dlp` process tree.

## Project structure

```text
main.py
    Command-line interface and main archive workflow.

twitch_api.py
    Twitch API authentication and VOD/stream retrieval.

archive.py
    Determines which Twitch VODs need to be downloaded.

downloader.py
    Runs yt-dlp and handles download failures and cleanup.

filename.py
    Generates and sanitizes archive paths.

database.py
    Reads, writes and manages the JSON archive database.

twitch.env
    Local Twitch API credentials.

twitch-dl.json
    Local archive database.

downloaded/
    Local VOD archive.
```

## Testing

The modules containing self-tests can be run directly:

```text
python filename.py
```

```text
python database.py
```

```text
python downloader.py
```

The main program can then be tested with:

```text
python main.py <twitch_handle>
```

The project does not use a separate test framework.

## Design

The basic workflow is:

```text
Twitch API
    ↓
VOD metadata
    ↓
Archive/database consistency checks
    ↓
Determine missing VODs
    ↓
yt-dlp
    ↓
MKV file
    ↓
Successful archive → database entry
```

The database is updated only after the final output file has been successfully created.

This prevents failed, interrupted or skipped downloads from being incorrectly marked as archived.
