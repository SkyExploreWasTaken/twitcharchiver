import argparse
import time
from datetime import datetime
from pathlib import Path

from archive import get_download_candidates
from chat import ChatDownloader, ChatDownloadError
from database import VideoDatabase
from downloader import Downloader, DownloaderError, DownloadInterrupted
from filename import (
    DOWNLOAD_ROOT,
    is_within_root,
    parse_created_at,
    resolve_project_path,
    to_stored_path
)
from twitch_api import TwitchAPI, TwitchAPIError


class OutputLogger:
    """Routes output to stdout (unless quiet) and an optional log file."""

    def __init__(self, quiet=False, log_file=None):
        self.quiet = quiet
        self._file = None

        if log_file is not None:
            log_path = Path(log_file)
            log_path.parent.mkdir(parents=True, exist_ok=True)
            self._file = log_path.open("a", encoding="utf-8")

    def write(self, message="", error=False):
        if not self.quiet or error:
            print(message)

        if self._file is not None:
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._file.write(f"[{timestamp}] {message}\n")
            self._file.flush()

    def close(self):
        if self._file is not None:
            self._file.close()
            self._file = None


def ask_yes_no(prompt):
    """Prompt the user for a Y/N response, returning None on Ctrl+C."""
    while True:
        try:
            answer = input(f"{prompt} [Y/N]: ").strip().lower()
        except KeyboardInterrupt:
            print()
            print("Archive interrupted.")
            return None

        if answer in ("y", "yes"):
            return True

        if answer in ("n", "no"):
            return False

        print("Please enter Y or N.")


def parse_since_date(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            f"Invalid date '{value}'. Expected YYYY-MM-DD."
        ) from error


def parse_positive_int(value):
    try:
        parsed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            f"Invalid integer '{value}'."
        ) from error

    if parsed <= 0:
        raise argparse.ArgumentTypeError("Value must be greater than 0.")

    return parsed


def filter_videos(videos, since=None, limit=None):
    """Filter Twitch VODs by creation date and maximum count."""
    filtered = videos

    if since is not None:
        filtered = [
            video
            for video in filtered
            if parse_created_at(video["created_at"]).date() >= since
        ]

    if limit is not None:
        filtered = filtered[:limit]

    return filtered


def load_handles(cli_handles, channels_file=None):
    """Collect deduplicated Twitch handles from CLI arguments and an optional file."""
    handles = []
    seen = set()

    def add_handle(raw):
        cleaned = raw.strip()
        if not cleaned or cleaned.lower() in seen:
            return
        seen.add(cleaned.lower())
        handles.append(cleaned)

    for handle in cli_handles:
        add_handle(handle)

    if channels_file is not None:
        path = Path(channels_file)
        if not path.is_file():
            raise FileNotFoundError(f"Channels file not found: {path}")

        with path.open("r", encoding="utf-8") as file:
            for line in file:
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                add_handle(stripped)

    return handles


def _has_existing_sidecar(stored_path):
    return bool(stored_path and resolve_project_path(stored_path).is_file())


def backfill_archived_extras(
    backfill_items,
    database,
    downloader,
    chat_downloader,
    thumbnails=False,
    chat=False,
    dry_run=False,
    out=None,
):
    """Fetch missing .jpg thumbnails or .chat.json replays for already-archived VODs."""
    if not backfill_items or (not thumbnails and not chat):
        return chat_downloader, True

    for video, database_video, database_path in backfill_items:
        video_id = str(video["id"])
        current_thumb = database_video.get("thumbnail_file")
        current_chat = database_video.get("chat_file")

        need_thumb = thumbnails and not _has_existing_sidecar(current_thumb)
        need_chat = chat and not _has_existing_sidecar(current_chat)

        if not need_thumb and not need_chat:
            continue

        missing_parts = []
        if need_thumb:
            missing_parts.append("thumbnail")
        if need_chat:
            missing_parts.append("chat")

        if dry_run:
            out.write(
                f"[DRY RUN] Would fetch {', '.join(missing_parts)} for "
                f"archived VOD {video_id} - {video['title']}"
            )
            continue

        out.write()
        out.write(
            f"Backfilling {', '.join(missing_parts)} for archived VOD: "
            f"{video['title']}"
        )

        new_thumb = current_thumb
        if need_thumb:
            expected_thumb = database_path.with_suffix(".jpg")
            legacy_thumb = database_path.with_name(database_path.name + ".jpg")
            if not expected_thumb.is_file() and legacy_thumb.is_file():
                legacy_thumb.replace(expected_thumb)

            if expected_thumb.is_file():
                new_thumb = to_stored_path(expected_thumb)
            else:
                try:
                    downloader.download_thumbnail(video["url"], database_path)
                    if expected_thumb.is_file():
                        new_thumb = to_stored_path(expected_thumb)
                except DownloadInterrupted as error:
                    out.write(f"  {error}", error=True)
                    out.write("Archive interrupted.", error=True)
                    return chat_downloader, False
                except DownloaderError as error:
                    out.write(
                        f"  WARNING: Thumbnail fetch failed: {error}",
                        error=True
                    )

        new_chat = current_chat
        if need_chat:
            expected_chat = database_path.with_suffix(".chat.json")
            if expected_chat.is_file():
                new_chat = to_stored_path(expected_chat)
            else:
                if chat_downloader is None:
                    chat_downloader = ChatDownloader()
                try:
                    chat_downloader.download_chat(video_id, expected_chat)
                    if expected_chat.is_file():
                        new_chat = to_stored_path(expected_chat)
                except ChatDownloadError as error:
                    out.write(
                        f"  WARNING: Chat fetch failed: {error}",
                        error=True
                    )

        new_size = database_video.get("file_size")
        if new_size is None and database_path.is_file():
            new_size = database_path.stat().st_size

        if (
            new_thumb != current_thumb
            or new_chat != current_chat
            or new_size != database_video.get("file_size")
        ):
            database.add_video(
                video_id=database_video["id"],
                stream_id=database_video.get("stream_id"),
                creator=database_video["creator"],
                title=database_video["title"],
                created_at=database_video["created_at"],
                duration=database_video["duration"],
                url=database_video["url"],
                filename=database_video["filename"],
                file_size=new_size,
                thumbnail_file=new_thumb,
                chat_file=new_chat,
            )
            database.save()
            out.write("  Updated database with archived extras.")

    return chat_downloader, True


def run(
    handle,
    no_errors=False,
    dry_run=False,
    limit=None,
    since=None,
    rate_limit=None,
    thumbnails=False,
    chat=False,
    out=None,
    api=None,
    database=None,
    downloader=None,
    chat_downloader=None,
    root=None,
):
    if out is None:
        out = OutputLogger()

    if root is None:
        root = DOWNLOAD_ROOT
    else:
        root = Path(root)

    out.write(f"Looking up Twitch user: {handle}")

    if api is None:
        api = TwitchAPI()

    if database is None:
        database = VideoDatabase(root / "twitch-dl.json")

    user = api.get_user(handle)

    if user is None:
        out.write(f"Twitch user not found: {handle}", error=True)
        return False

    creator = user["display_name"]
    user_id = user["id"]

    out.write(f"Found: {creator}")
    out.write()
    out.write("Fetching Twitch videos...")

    all_videos = api.get_videos(user_id)

    twitch_video_ids = {
        str(video["id"])
        for video in all_videos
    }

    videos = filter_videos(all_videos, since=since, limit=limit)

    if len(videos) != len(all_videos):
        out.write(
            f"Found {len(all_videos)} archived videos "
            f"({len(videos)} after filters)."
        )
    else:
        out.write(f"Found {len(videos)} archived videos.")
    out.write()

    known_count = 0
    new_count = 0
    missing_database_count = 0
    removed_database_count = 0
    unavailable_count = 0

    database_changed = False
    backfill_items = []

    for video in videos:
        video_id = str(video["id"])

        if database.has_video(video_id):
            database_video = database.get_video(video_id)
            database_filename = database_video["filename"]
            database_path = resolve_project_path(database_filename)

            if not is_within_root(database_path, root):
                out.write(
                    f"[INVALID PATH] {video_id} - "
                    f"Stored path escapes archive root: {database_path}",
                    error=True
                )
                known_count += 1
                continue

            if database_path.exists():
                known_count += 1
                out.write(
                    f"[KNOWN] {video_id} - {video['title']}"
                )
                if (
                    (thumbnails and not _has_existing_sidecar(database_video.get("thumbnail_file")))
                    or (chat and not _has_existing_sidecar(database_video.get("chat_file")))
                ):
                    backfill_items.append((video, database_video, database_path))
                continue

            missing_database_count += 1

            out.write(
                f"[MISSING] {video_id} - {video['title']}"
            )
            out.write(
                "  Database entry exists, but the local file "
                "is missing."
            )
            out.write(f"  Expected file: {database_path}")

            if dry_run:
                known_count += 1
                out.write("  [DRY RUN] Database entry left untouched.")
                continue

            if no_errors:
                known_count += 1
                out.write(
                    "  Database entry kept because "
                    "--no-errors is enabled."
                )
                out.write("  The VOD will not be downloaded.")
                continue

            else:
                remove_entry = ask_yes_no("Remove this database entry?")

                if remove_entry is None:
                    return False

                if remove_entry:
                    database.remove_video(video_id)
                    database_changed = True
                    removed_database_count += 1
                    out.write("  Database entry removed.")
                else:
                    known_count += 1
                    out.write("  Database entry kept.")
                    out.write("  The VOD will not be downloaded.")
                    continue

        else:
            new_count += 1
            out.write(
                f"[NEW]   {video_id} - {video['title']}"
            )

    for video_id, database_video in database.get_videos().items():
        if str(video_id) in twitch_video_ids:
            continue

        database_path = resolve_project_path(database_video["filename"])

        out.write()
        out.write(
            f"[NOT ON TWITCH] {video_id} - "
            f"{database_video['title']}"
        )

        if not is_within_root(database_path, root):
            out.write(
                f"  WARNING: Stored path escapes archive root: {database_path}",
                error=True
            )
        elif database_path.exists():
            out.write(
                "  Local archive exists and will be kept."
            )
        else:
            out.write(
                "  Local archive is also missing."
            )
            out.write(
                "  VOD is unavailable on Twitch, so it "
                "cannot be redownloaded."
            )

        unavailable_count += 1

    if database_changed and not dry_run:
        database.save()

    out.write()
    out.write("Twitch synchronization complete.")
    out.write(f"{len(videos)} videos evaluated")
    out.write(f"{new_count} not archived")
    out.write(f"{known_count} already archived")
    out.write(f"{missing_database_count} database entries with missing files")
    out.write(f"{removed_database_count} database entries removed")
    out.write(f"{unavailable_count} archived VODs not on Twitch")
    out.write()

    candidates = get_download_candidates(
        videos,
        database,
        root=root
    )

    if not candidates and not backfill_items:
        out.write("Nothing to download.")
        return True

    live_stream = None
    live_stream_id = None
    if candidates:
        live_stream = api.get_live_stream(user_id)

        if live_stream is not None:
            live_stream_id = str(live_stream["id"])

            out.write(
                f"Currently live: {live_stream['title']}"
            )
            out.write(
                f"Live stream ID: {live_stream_id}"
            )
            out.write()

    if not dry_run and downloader is None and (candidates or (thumbnails and backfill_items)):
        try:
            downloader = Downloader()
        except DownloaderError as error:
            out.write(f"Downloader error: {error}", error=True)
            return False

    chat_downloader, backfill_ok = backfill_archived_extras(
        backfill_items,
        database=database,
        downloader=downloader,
        chat_downloader=chat_downloader,
        thumbnails=thumbnails,
        chat=chat,
        dry_run=dry_run,
        out=out,
    )
    if not backfill_ok:
        return False

    downloaded_count = 0
    existing_count = 0
    skipped_count = 0
    failed_count = 0

    for item in candidates:
        video = item.video
        path = item.path

        video_stream_id = video.get("stream_id")

        if (
            live_stream_id is not None
            and video_stream_id is not None
            and str(video_stream_id) == live_stream_id
        ):
            out.write()
            out.write(
                f"Skipping current live stream: "
                f"{video['title']}"
            )
            out.write(f"  Video ID:   {video['id']}")
            out.write(f"  Stream ID:  {video_stream_id}")

            skipped_count += 1
            continue

        if path.exists():
            out.write()
            out.write(
                f"Existing file found: {video['title']}"
            )
            out.write(f"  ID:   {video['id']}")
            out.write(f"  Path: {path}")

            if dry_run:
                skipped_count += 1
                out.write("  [DRY RUN] Existing file left untouched.")
                continue

            if no_errors:
                skipped_count += 1
                out.write(
                    "  Existing file left untouched because "
                    "--no-errors is enabled."
                )
                out.write("  It was not added to the database.")
                continue

            else:
                include_existing = ask_yes_no(
                    "Include this existing file in the database?"
                )

                if include_existing is None:
                    return False

                if include_existing:
                    existing_thumb = path.with_suffix(".jpg")
                    existing_chat = path.with_suffix(".chat.json")
                    database.add_video(
                        video_id=video["id"],
                        stream_id=video.get("stream_id"),
                        creator=video["user_name"],
                        title=video["title"],
                        created_at=video["created_at"],
                        duration=video["duration"],
                        url=video["url"],
                        filename=to_stored_path(path),
                        file_size=path.stat().st_size,
                        thumbnail_file=(
                            to_stored_path(existing_thumb)
                            if existing_thumb.is_file()
                            else None
                        ),
                        chat_file=(
                            to_stored_path(existing_chat)
                            if existing_chat.is_file()
                            else None
                        ),
                    )

                    database.save()

                    existing_count += 1
                    out.write("  Existing file added to database.")
                    continue

                skipped_count += 1
                out.write("  Existing file left untouched.")
                out.write("  It was not added to the database.")
                continue

        if dry_run:
            out.write()
            out.write(f"[DRY RUN] Would download: {video['title']}")
            out.write(f"  ID:   {video['id']}")
            out.write(f"  Path: {path}")
            downloaded_count += 1
            continue

        auto_retries = 0
        max_auto_retries = 2

        while True:
            out.write()
            out.write(f"Downloading: {video['title']}")
            out.write(f"  ID:   {video['id']}")
            out.write(f"  Path: {path}")

            try:
                downloader.download(
                    video["url"],
                    path,
                    rate_limit=rate_limit,
                    write_thumbnail=thumbnails,
                )

            except DownloadInterrupted as error:
                out.write(f"  {error}", error=True)
                out.write()
                out.write("Archive interrupted.", error=True)
                return False

            except DownloaderError as error:
                out.write(f"  FAILED: {error}", error=True)

                if no_errors:
                    if (
                        getattr(error, "transient", True)
                        and auto_retries < max_auto_retries
                    ):
                        auto_retries += 1
                        delay = min(2 ** auto_retries, 10)
                        out.write(
                            f"  Retrying ({auto_retries}/{max_auto_retries}) "
                            f"in {delay}s..."
                        )
                        time.sleep(delay)
                        continue

                    failed_count += 1
                    out.write(
                        "  Skipping because "
                        "--no-errors is enabled."
                    )
                    break

                retry = ask_yes_no("Retry this download?")

                if retry is None:
                    return False

                if retry:
                    out.write()
                    out.write("Retrying...")
                    continue

                failed_count += 1
                out.write("  Skipping download.")
                break

            if not path.is_file() or path.stat().st_size == 0:
                failed_count += 1
                out.write(
                    "  FAILED: download reported success, "
                    "but the final file is missing or empty.",
                    error=True
                )
                break

            thumb_path = path.with_suffix(".jpg")
            thumbnail_file = (
                to_stored_path(thumb_path)
                if thumbnails and thumb_path.is_file()
                else None
            )

            chat_file = None
            if chat:
                if chat_downloader is None:
                    chat_downloader = ChatDownloader()
                chat_target = path.with_suffix(".chat.json")
                try:
                    chat_downloader.download_chat(video["id"], chat_target)
                    if chat_target.is_file():
                        chat_file = to_stored_path(chat_target)
                except ChatDownloadError as error:
                    out.write(f"  WARNING: Chat download failed: {error}", error=True)

            database.add_video(
                video_id=video["id"],
                stream_id=video.get("stream_id"),
                creator=video["user_name"],
                title=video["title"],
                created_at=video["created_at"],
                duration=video["duration"],
                url=video["url"],
                filename=to_stored_path(path),
                file_size=path.stat().st_size,
                thumbnail_file=thumbnail_file,
                chat_file=chat_file,
            )

            database.save()

            downloaded_count += 1
            out.write("  Download complete.")
            out.write("  Added to database.")
            break

    out.write()
    if dry_run:
        out.write("Dry run complete.")
        out.write(f"{downloaded_count} videos would be downloaded")
    else:
        out.write("Archive complete.")
        out.write(f"{downloaded_count} videos downloaded")
    out.write(f"{existing_count} existing files added")
    out.write(f"{skipped_count} videos skipped")
    out.write(f"{failed_count} downloads failed")

    return failed_count == 0


def main():
    parser = argparse.ArgumentParser(
        description="Archive Twitch VODs."
    )

    parser.add_argument(
        "handles",
        nargs="*",
        help="Twitch username(s) to archive"
    )

    parser.add_argument(
        "-c",
        "--channels-file",
        help="Path to a file containing Twitch usernames (one per line)"
    )

    parser.add_argument(
        "-ne",
        "--no-errors",
        action="store_true",
        help="Automatically skip failed downloads"
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulate sync without downloading or modifying twitch-dl.json"
    )

    parser.add_argument(
        "--limit",
        type=parse_positive_int,
        help="Maximum number of newest VODs per channel to consider"
    )

    parser.add_argument(
        "--since",
        type=parse_since_date,
        help="Only consider VODs created on or after YYYY-MM-DD"
    )

    parser.add_argument(
        "--rate-limit",
        help="Pass --limit-rate to yt-dlp (e.g., 5M)"
    )

    parser.add_argument(
        "--thumbnails",
        action="store_true",
        help="Also download VOD thumbnails as .jpg next to the .mkv"
    )

    parser.add_argument(
        "--chat",
        action="store_true",
        help="Also archive VOD chat replay as .chat.json next to the .mkv"
    )

    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="Suppress non-error stdout output"
    )

    parser.add_argument(
        "--log-file",
        help="Append timestamped run output to a log file"
    )

    args = parser.parse_args()

    try:
        handles = load_handles(args.handles, args.channels_file)
    except OSError as error:
        print(f"Error reading channels file: {error}")
        return 1

    if not handles:
        print("Provide at least one Twitch handle or --channels-file.")
        return 1

    out = OutputLogger(quiet=args.quiet, log_file=args.log_file)
    all_success = True

    try:
        api = TwitchAPI()
        database = VideoDatabase(DOWNLOAD_ROOT / "twitch-dl.json")

        for index, handle in enumerate(handles):
            if index > 0:
                out.write()
                out.write("=" * 60)

            success = run(
                handle,
                no_errors=args.no_errors,
                dry_run=args.dry_run,
                limit=args.limit,
                since=args.since,
                rate_limit=args.rate_limit,
                thumbnails=args.thumbnails,
                chat=args.chat,
                out=out,
                api=api,
                database=database,
            )
            if not success:
                all_success = False

    except TwitchAPIError as error:
        out.write(f"Twitch API error: {error}", error=True)
        return 1

    except DownloaderError as error:
        out.write(f"Downloader error: {error}", error=True)
        return 1

    except KeyboardInterrupt:
        out.write()
        out.write("Operation interrupted by user.", error=True)
        return 1

    except Exception as error:
        out.write(f"Error: {error}", error=True)
        return 1

    finally:
        out.close()

    return 0 if all_success else 1


if __name__ == "__main__":
    raise SystemExit(main())