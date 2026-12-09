# TwitchArchiver — Roadmap

> **Source basis:** Verified against `main.py`, `archive.py`, `database.py`, `downloader.py`, `filename.py`, `twitch_api.py`, `README.md`, and `AI-DOCUMENTATION.md`.

---

## Completed (Baseline & Bug Fixes)

- Phase 4 ecosystem & optional archival extras:
  - Database schema v3 with automatic v2→v3 migration (`file_size`, `thumbnail_file`, `chat_file`) (`database.py`)
  - Opt-in `--thumbnails` (`.jpg` sidecar) and `--chat` (`chat.py`, `.chat.json` sidecar) using VOD naming convention (`downloader.py`, `chat.py`, `main.py`)
  - External contract changes documented in `/data/tarchiver-changes.md`
- Phase 3 automated testing:
  - `unittest` regression suite in `tests/test_twitcharchiver.py` (18 tests covering reconciliation, v1 migration, `--dry-run`, filters, POSIX process-group cleanup, `[brackets]` temp cleanup, API errors)
- Phase 2 CLI & unattended automation:
  - `--dry-run` mode without DB or filesystem writes (`main.py`)
  - Multi-channel CLI handles + `-c` / `--channels-file` (`main.py`)
  - `--limit`, `--since`, and `--rate-limit` (`yt-dlp --limit-rate`) controls (`main.py`, `downloader.py`)
  - `OutputLogger` (`-q` / `--quiet`, `--log-file`) and consolidated `ask_yes_no()` (`main.py`)
- Phase 1 runtime hardening:
  - Output `.mkv` non-zero size + optional `ffprobe` validation (`downloader.py`, `main.py`)
  - Database v2 record validation on load and `is_within_root()` path containment check (`database.py`, `filename.py`, `main.py`)
  - `requests.Session()` reuse and bounded HTTP `429` / `5xx` rate-limit retries (`twitch_api.py`)
  - Bounded transient download retries with backoff in `--no-errors` mode (`downloader.py`, `main.py`)

- Non-destructive `-ne` / `--no-errors` mode: keeps existing files and database entries untouched (`main.py`)
- `sys.executable` used for `yt-dlp` invocation (`downloader.py`)
- POSIX process-group termination (`start_new_session=True` + `os.killpg`) alongside Windows `taskkill` (`downloader.py`)
- `glob.escape` in `_remove_temporary_files()` for titles with `[` / `]` (`downloader.py`)
- Working-directory-independent `PROJECT_ROOT` / `DOWNLOAD_ROOT` and stored path resolution (`filename.py`, `main.py`)
- `requests.RequestException` and invalid JSON wrapped in `TwitchAPIError`, plus conditional `twitch.env` writes (`twitch_api.py`)
- `filename.py` `self_test()` asserts `path.name == expected_name`
- Ctrl+C handling and temporary `.part` / `.ytdl` cleanup (`downloader.py`)

---

---


- MKV output and remuxing without re-encoding (`--merge-output-format mkv --remux-video mkv`)
- Interactive retry prompts and `-ne` / `--no-errors` unattended mode (`main.py`)
- Database v2 redesign around successfully archived VODs (`downloaded/twitch-dl.json`) with v1 migration (`database.py`)
- Reconciliation for existing-file / missing-DB, existing-DB / missing-file, and VODs removed from Twitch (`main.py`, `archive.py`)
- Active livestream detection via `stream_id` comparison (`main.py`, `twitch_api.py`)
