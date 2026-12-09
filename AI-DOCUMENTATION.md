# TwitchArchiver — Technical Documentation

> **Project status:** This project is vibecoded. It was developed with AI assistance; the resulting code has been tested and reviewed manually.
>
> **Purpose:** Technical handoff for another AI or developer who needs to understand, maintain, improve, or modify the project.

---

## 1. Project overview

TwitchArchiver is a Python command-line application that archives a Twitch channel's past broadcasts (VODs) locally.

Typical invocation:

```bash
python main.py <twitch_handle>
```

The application authenticates with Twitch, retrieves the channel's archived VODs, reconciles Twitch's list with the local database and filesystem, downloads missing VODs through `yt-dlp`, remuxes them into Matroska (`.mkv`) without re-encoding, and records successful downloads in a JSON database.

The database is an index of successfully archived files. It is not a cache of every VOD Twitch has ever returned.

## 2. Project structure

```text
TwitchArchiver/
├── main.py
├── twitch_api.py
├── filename.py
├── downloader.py
├── archive.py
├── database.py
├── twitch.env
└── downloaded/
    ├── twitch-dl.json
    └── <creator>/<year>/<month>/<video-file>.mkv
```

| File | Responsibility |
|---|---|
| `main.py` | CLI arguments, orchestration, reconciliation, prompts, summary and top-level error handling |
| `twitch_api.py` | Twitch credentials, OAuth and Helix API requests |
| `filename.py` | Filename sanitization and archive path construction |
| `archive.py` | Identifies VODs not already represented in the database |
| `downloader.py` | Runs `yt-dlp`, handles interruption and cleans temporary files |
| `database.py` | Loads, migrates, queries and saves the JSON database |
| `twitch.env` | Twitch application credentials |
| `downloaded/` | Archive root and database location |

`sync.py` and `download.py` were superseded by the current module layout.

## 3. Dependencies and runtime

Dependencies:

- Python
- `requests`
- `yt-dlp`

The downloader is intended to invoke `yt-dlp` as a Python module (`python -m yt_dlp`), rather than relying on a separately installed `yt-dlp.exe`.

Install dependencies in the Python environment used to run the application:

```bash
python -m pip install requests yt-dlp
```

**Implementation note:** Prefer `sys.executable` when constructing the downloader command. This guarantees that `yt-dlp` is invoked with the same Python interpreter running the application. `shutil.which("python")` can select a different installation.

## 4. Command-line interface

```bash
python main.py <twitch_handle>
python main.py <twitch_handle> -ne
python main.py <twitch_handle> --no-errors
```

`-ne` / `--no-errors` disables interactive recovery prompts and applies automatic policies:

- Failed downloads are skipped instead of prompting for a retry.
- An untracked file at the expected output path is deleted and downloaded again.
- A database entry whose file is missing is removed automatically; if Twitch still lists the VOD, it can be downloaded during the same run.

The option is intended for unattended runs. Errors should still be reported.

## 5. Twitch API integration

### Authentication

The application uses Twitch's OAuth client-credentials flow. The credentials file is `twitch.env`, located next to the Python source file:

```dotenv
TWITCH_CLIENT_ID="your-client-id"
TWITCH_CLIENT_SECRET="your-client-secret"
```

If either credential is missing, the application prompts for it and saves it.

Never commit real credentials or include them in a handoff archive. Replace them with placeholders before sharing.

### Helix endpoints

- `POST https://id.twitch.tv/oauth2/token` — obtain an application access token.
- `GET https://api.twitch.tv/helix/users?login=<login>` — resolve a channel.
- `GET https://api.twitch.tv/helix/videos?user_id=<id>&type=archive&first=100` — retrieve archived VODs.
- `GET https://api.twitch.tv/helix/streams?user_id=<id>` — determine whether the channel is live.

The VOD endpoint is paginated. The API client follows the pagination cursor until no further cursor is returned.

API failures raise `TwitchAPIError`. Do not silently treat an API failure as an empty VOD list: an outage must not look like a channel with no archived videos.

## 6. Current livestream detection

The current live stream is not an archived VOD and must not be downloaded as part of the archive run.

The application obtains the active stream from the streams endpoint and compares its stream ID with the `stream_id` associated with VOD metadata. The comparison is ID-based, not title- or timestamp-based.

If a candidate corresponds to the active stream, it is skipped and is not added to the database. Older archived VODs remain eligible.

## 7. Archive paths and filenames

Archive root:

```text
downloaded/
```

Directory layout:

```text
downloaded/<creator>/<year>/<month>/<filename>.mkv
```

Filename format:

```text
<video ID>_<creator>_<video title>_<YYYY-MM-DD HH-MM-SS>.mkv
```

Example:

```text
downloaded/ExampleStreamer/2026/09/123456789_ExampleStreamer_Minecraft Episode 42_2026-09-23 18-37-12.mkv
```

The title in a filename may differ from the original Twitch title because filesystem-invalid characters are replaced. The database preserves the original metadata.

`filename.py` is responsible for replacing Windows-invalid characters, normalizing whitespace, removing trailing spaces and periods, handling empty components, avoiding Windows reserved device names (`CON`, `NUL`, `COM1`, `LPT1`, etc.), parsing Twitch's ISO-8601 `created_at` timestamp, and constructing the creator/year/month path.

The Twitch VOD ID is included in the filename and is the stable identity used by the database.

### Path handling

The implementation has used paths relative to the process working directory, such as `downloaded/Creator/2026/09/video.mkv`. This works when launched from the project directory but can fail when launched elsewhere.

A robust improvement is to derive the project directory from `Path(__file__).resolve().parent`, then derive the archive root and database path from it. Preserve compatibility with existing database paths or provide a migration strategy.

## 8. Database contract

Database location:

```text
downloaded/twitch-dl.json
```

Current schema version: `2`.

Example:

```json
{
  "version": 2,
  "videos": {
    "123456789": {
      "id": "123456789",
      "stream_id": "987654321",
      "creator": "ExampleStreamer",
      "title": "Minecraft: Episode 42 / Test",
      "created_at": "2026-09-23T18:37:12Z",
      "duration": "3h12m42s",
      "url": "https://www.twitch.tv/videos/123456789",
      "filename": "downloaded/ExampleStreamer/2026/09/video.mkv"
    }
  }
}
```

### Fields

| Field | Meaning |
|---|---|
| `version` | Database schema version |
| `videos` | Object keyed by Twitch VOD ID |
| `id` | Twitch VOD ID; stable identity |
| `stream_id` | Associated Twitch stream ID, when available |
| `creator` | Creator/channel name |
| `title` | Original Twitch VOD title |
| `created_at` | Original Twitch creation timestamp |
| `duration` | Twitch-reported duration |
| `url` | Twitch VOD URL |
| `filename` | Path to the local archived file |

Treat IDs as strings, not numbers.

### Database invariants

- An entry represents a successfully archived VOD.
- An entry is added only after the downloader succeeds and the expected output file is verified.
- Failed, interrupted and skipped-current-live VODs are not added.
- Original metadata is retained even when filename text is sanitized.
- The DB is not a complete history of Twitch VODs.
- An entry may remain after Twitch stops returning that VOD.
- Consumers should verify that the file named by `filename` exists.

### Database API

The `VideoDatabase` class exposes:

- `has_video(video_id)` — checks whether an ID exists.
- `get_video(video_id)` — returns the record or `None`.
- `get_videos()` — returns the videos dictionary.
- `add_video(...)` — inserts or replaces a record.
- `remove_video(video_id)` — removes a record.
- `save()` — writes the database.

The database loads JSON on initialization and validates its top-level structure and schema version.

### Version 1 migration

Version 1 is migrated to version 2. Only entries marked as downloaded and containing a filename are retained. The migrated database is then saved.

Unknown schema versions should raise an error rather than being silently interpreted as the current format.

### Atomic save

Saving uses a temporary sibling file followed by `os.replace()`:

1. Write JSON to a temporary file.
2. Close the temporary file.
3. Replace the previous database file.

This reduces the chance of leaving partially written JSON after interruption. It does not make the media download and database update a single atomic transaction.

## 9. Reconciliation logic

The application reconciles three sources of state:

1. VODs currently returned by Twitch.
2. Entries in `twitch-dl.json`.
3. Files present on disk.

The VOD ID is the identity key.

### A. DB entry exists and file exists

- Report it as already archived.
- Do not download it again.
- Keep the database entry.

### B. DB entry exists but file is missing; Twitch still returns the VOD

Normal mode:

- Report the missing file.
- Ask whether to remove the DB entry.
- If retained, skip the VOD.
- If removed, the VOD becomes eligible for download in the same run.

`-ne` mode:

- Remove the stale DB entry automatically.
- Download the VOD during the same run if Twitch still returns it.

### C. No DB entry and no expected file; Twitch returns the VOD

- Add it to the download candidates.
- Download unless it is the current live stream.
- Add it to the DB only after successful download and file verification.

### D. No DB entry, but the expected file exists; Twitch returns the VOD

Normal mode:

- Ask whether to include the existing file in the DB.
- If accepted, add metadata and save without downloading.
- If declined, leave the file untouched and skip it.

`-ne` mode:

- Delete the untracked file.
- Download again.
- Add it to the DB after successful verification.

This is intentionally conservative: unattended mode does not automatically trust an untracked file as a valid completed archive.

### E. DB entry and file exist, but Twitch no longer returns the VOD

- Report that Twitch no longer returns the VOD.
- Keep the local file and DB entry.
- Do not delete local media because of Twitch-side removal.

### F. DB entry exists, file is missing, and Twitch no longer returns the VOD

- Report that the VOD is unavailable from Twitch and its local file is missing.
- Preserve the DB entry under the current behavior.
- Do not attempt a download because Twitch did not return the VOD.

### Reconciliation table

| DB entry | Local file | Returned by Twitch | Behavior |
|---|---|---|---|
| Yes | Yes | Yes | Keep; already archived |
| Yes | No | Yes | Ask to remove, or remove with `-ne`; redownload if removed |
| No | No | Yes | Download candidate |
| No | Yes | Yes | Ask to import; with `-ne`, delete and redownload |
| Yes | Yes | No | Keep both; report unavailable on Twitch |
| Yes | No | No | Keep DB entry; report unavailable and missing |

Do not delete archived media merely because Twitch no longer lists a VOD.

## 10. Download lifecycle

The downloader invokes `yt-dlp` as a subprocess. Its command requests MKV output and avoids overwriting an existing output file. Important options:

```text
--merge-output-format mkv
--remux-video mkv
--no-overwrites
```

Remuxing changes the container to Matroska without re-encoding compatible audio/video streams. This preserves quality and is generally much faster than transcoding.

### Successful download

A successful process exit is not sufficient by itself. The application also verifies that the expected output file exists. Only then does it:

1. Add the VOD metadata and filename to the database.
2. Save the database.

If the expected file is absent, report failure and leave the DB unchanged.

### Retry behavior

In normal mode, a failed download prompts the user to retry or skip. With `-ne`, the failed download is skipped without prompting. Failed or skipped downloads must never be added to the database.

## 11. Interruption and temporary-file cleanup

The downloader handles Ctrl+C while `yt-dlp` is running.

Intended cleanup sequence:

1. Detect `KeyboardInterrupt`.
2. Terminate the downloader process and its child processes.
3. On Windows, use `taskkill /PID <pid> /T /F` to terminate the process tree.
4. Use a direct process kill as a fallback.
5. Remove associated `.part` and `.ytdl` temporary files.
6. Raise `DownloadInterrupted` so the main application can stop cleanly.

Cleanup retries deletion because Windows may briefly retain file handles after process termination.

Download resume is not intended. Interrupted partial downloads are cleaned up rather than resumed.

## 12. Error handling

The main application distinguishes:

- `TwitchAPIError` — authentication or Twitch API request failure.
- `DownloaderError` — downloader setup or download failure.
- `DownloadInterrupted` — user interrupted a download.
- `KeyboardInterrupt` — user interrupted the application outside the downloader.
- Other unexpected exceptions — reported by the top-level handler.

Avoid swallowing broad exceptions deep inside modules. Unexpected errors should remain visible during development.

An API failure must not be interpreted as an empty VOD list. A downloader failure must not create a DB record.

## 13. Testing

Module self-tests are guarded by:

```python
if __name__ == "__main__":
    ...
```

This prevents tests from running merely because another module imports the file.

The database self-test covers insertion, lookup, saving, reloading and removal, including the version 2 data shape. The downloader includes fake/failing test helpers for testing orchestration without repeatedly downloading real VODs.

### Recommended regression tests

- A new VOD downloads and is added to the DB.
- An already archived VOD is not downloaded again.
- A DB entry with a missing file can be removed and redownloaded.
- A DB entry with a missing file can be retained and skipped.
- An existing untracked file can be imported in normal mode.
- An existing untracked file is deleted and redownloaded in `-ne` mode.
- A failed download is not added to the DB.
- The current live stream is skipped and not added.
- A VOD no longer returned by Twitch is not deleted locally.
- Ctrl+C terminates the process tree and cleans temporary files.
- Version 1 migration retains only completed downloads.
- A Twitch API failure does not trigger destructive reconciliation.

## 14. Design decisions and invariants

Preserve these decisions unless there is a clear reason to change them:

1. **VOD ID is the identity.** Titles and filenames can change or be sanitized.
2. **The DB tracks completed local archives.** It is not a mirror of Twitch's entire VOD list.
3. **Twitch removal does not delete local media.**
4. **MKV is the target container.** Remux; do not re-encode by default.
5. **No resume behavior.** Interrupted temporary downloads are cleaned up.
6. **The current live stream is skipped.** Older archived VODs remain eligible.
7. **DB updates happen after verified download success.**
8. **`-ne` is for unattended execution** and applies the automatic policies described above.
9. **Credentials are stored outside source code.**
10. **Module self-tests must not execute on import.**

## 15. Known implementation considerations

These are areas to inspect before making changes; they are not necessarily current bugs.

### Working-directory-independent paths

Relative paths depend on the process working directory. Consider deriving all paths from the directory containing `main.py`.

### Python interpreter selection

If the downloader uses `shutil.which("python")`, it may invoke a different interpreter. Prefer `sys.executable`.

### Database and filesystem are separate resources

The JSON save is atomic, but a video download and DB update are not one transaction. A crash after the media file is written but before the DB is saved can leave an untracked file. Reconciliation is designed to detect this on a later run.

### Validate stored paths

The DB contains filesystem paths. If the application ever accepts a database from an untrusted source, validate paths before deleting or opening files. Ensure a stored path cannot escape the configured archive root.

### Validate output files

Checking file existence does not prove that a media file is complete or playable. A future improvement could validate file size or inspect the container with `ffprobe`, without changing the default no-re-encode behavior.

### Schema validation

The DB validates its top-level structure and version. Future versions could validate individual record fields and provide clearer recovery messages for malformed entries.

### Retry policy

Normal mode currently uses user-driven retry. An unattended retry policy could distinguish transient network failures from permanent errors, but should use bounded retries and never record failed downloads.

### API pagination and rate limits

Preserve cursor-based pagination. Any retry or rate-limit handling should respect Twitch response headers and must not treat partial API results as a complete archive.

### yt-dlp compatibility

`yt-dlp` changes over time. Keep invocation isolated in `downloader.py` and test command-line options when upgrading.

## 16. External integrations

Other applications, such as a read-only web panel, can use the archive directory and JSON database.

Recommended behavior:

- Read `downloaded/twitch-dl.json`.
- Use VOD ID as the stable record key.
- Read title, creator, timestamp, duration and Twitch URL from the DB.
- Resolve `filename` relative to the project directory unless path handling has been changed.
- Verify the media file exists before displaying it as available.
- Do not assume every Twitch VOD is represented in the DB.
- Do not remove local files just because Twitch no longer lists a VOD.
- Treat the archive as read-only unless the integration explicitly owns a safe write workflow.

The database is an index of archived media, not a second downloader or a store for incomplete VOD records.

## 17. Guidelines for future AI agents

1. Read all active Python modules before changing architecture.
2. Treat this document as intended behavior, then verify details against the actual source.
3. Preserve reconciliation rules and database invariants.
4. Do not silently change the JSON schema. Add a version and migration if needed.
5. Prefer complete, testable changes over broad rewrites.
6. Keep Twitch API, path, database and subprocess logic separated by module responsibility.
7. Never add a DB entry before a download is verified.
8. Never delete archived media just because Twitch no longer lists a VOD.
9. Test normal mode and `-ne` mode separately.
10. Test interruption and failure paths, not only successful downloads.
11. Keep credentials out of logs, documentation examples and shared source archives.
12. Avoid unnecessary dependencies or configuration layers without a concrete requirement.

Inspect the current repository before editing. This document describes the known architecture and behavior, but source code is authoritative if it has changed.

## 18. Current feature status

The project owner reported that the initial roadmap was completed and manually tested:

- Ctrl+C handling and subprocess cleanup.
- MKV output and remuxing.
- Interactive retry behavior and `-ne` / `--no-errors`.
- Database redesign around successfully archived VODs.
- Existing-file / missing-database reconciliation.
- Existing-database / missing-file reconciliation.
- Handling VODs no longer returned by Twitch.
- Final cleanup and testing.

---

## Architecture at a glance

```text
                    Twitch Helix API
                           |
                           v
                      twitch_api.py
                           |
                    User + VOD metadata
                           |
             +-------------+-------------+
             |                           |
             v                           v
         database.py                 filename.py
       Existing archive               Output path
             |                           |
             +-------------+-------------+
                           |
                           v
                       archive.py
                  Download candidates
                           |
                           v
                        main.py
             Reconciliation + user policy
                           |
                           v
                     downloader.py
                         yt-dlp
                           |
                           v
                    downloaded/<creator>/
                       <year>/<month>/
                           |
                    Verify output file
                           |
                           v
                  Update database (v2)
```

**Core rule:** a VOD becomes part of the recorded archive only after its local media file has been successfully downloaded and verified.