import argparse
from pathlib import Path

from archive import get_download_candidates
from database import VideoDatabase
from downloader import Downloader, DownloaderError, DownloadInterrupted
from filename import DOWNLOAD_ROOT
from twitch_api import TwitchAPI, TwitchAPIError


def ask_retry():
    while True:
        try:
            answer = input("Retry this download? [Y/N]: ").strip().lower()
        except KeyboardInterrupt:
            print()
            print("Archive interrupted.")
            return None

        if answer in ("y", "yes"):
            return True

        if answer in ("n", "no"):
            return False

        print("Please enter Y or N.")


def ask_include_existing():
    while True:
        try:
            answer = input(
                "Include this existing file in the database? [Y/N]: "
            ).strip().lower()
        except KeyboardInterrupt:
            print()
            print("Archive interrupted.")
            return None

        if answer in ("y", "yes"):
            return True

        if answer in ("n", "no"):
            return False

        print("Please enter Y or N.")


def ask_remove_missing_database_entry():
    while True:
        try:
            answer = input(
                "Remove this database entry? [Y/N]: "
            ).strip().lower()
        except KeyboardInterrupt:
            print()
            print("Archive interrupted.")
            return None

        if answer in ("y", "yes"):
            return True

        if answer in ("n", "no"):
            return False

        print("Please enter Y or N.")


def run(handle, no_errors=False):
    print(f"Looking up Twitch user: {handle}")

    api = TwitchAPI()
    database = VideoDatabase(DOWNLOAD_ROOT / "twitch-dl.json")

    user = api.get_user(handle)

    if user is None:
        print(f"Twitch user not found: {handle}")
        return False

    creator = user["display_name"]
    user_id = user["id"]

    print(f"Found: {creator}")
    print()
    print("Fetching Twitch videos...")

    videos = api.get_videos(user_id)

    twitch_video_ids = {
        str(video["id"])
        for video in videos
    }

    print(f"Found {len(videos)} archived videos.")
    print()

    known_count = 0
    new_count = 0
    missing_database_count = 0
    removed_database_count = 0
    unavailable_count = 0

    database_changed = False

    for video in videos:
        video_id = str(video["id"])

        if database.has_video(video_id):
            database_video = database.get_video(video_id)
            database_filename = database_video["filename"]
            database_path = Path(database_filename)

            if database_path.exists():
                known_count += 1
                print(
                    f"[KNOWN] {video_id} - {video['title']}"
                )
                continue

            missing_database_count += 1

            print(
                f"[MISSING] {video_id} - {video['title']}"
            )
            print(
                "  Database entry exists, but the local file "
                "is missing."
            )
            print(f"  Expected file: {database_path}")

            if no_errors:
                print(
                    "  Removing database entry because "
                    "--no-errors is enabled."
                )

                database.remove_video(video_id)
                database_changed = True
                removed_database_count += 1

            else:
                remove_entry = ask_remove_missing_database_entry()

                if remove_entry is None:
                    return False

                if remove_entry:
                    database.remove_video(video_id)
                    database_changed = True
                    removed_database_count += 1
                    print("  Database entry removed.")
                else:
                    known_count += 1
                    print("  Database entry kept.")
                    print("  The VOD will not be downloaded.")
                    continue

        else:
            new_count += 1
            print(
                f"[NEW]   {video_id} - {video['title']}"
            )

    for video_id, database_video in database.get_videos().items():
        if str(video_id) in twitch_video_ids:
            continue

        database_path = Path(database_video["filename"])

        print()
        print(
            f"[NOT ON TWITCH] {video_id} - "
            f"{database_video['title']}"
        )

        if database_path.exists():
            print(
                "  Local archive exists and will be kept."
            )
        else:
            print(
                "  Local archive is also missing."
            )
            print(
                "  VOD is unavailable on Twitch, so it "
                "cannot be redownloaded."
            )

        unavailable_count += 1

    if database_changed:
        database.save()

    print()
    print("Twitch synchronization complete.")
    print(f"{len(videos)} videos found")
    print(f"{new_count} not archived")
    print(f"{known_count} already archived")
    print(f"{missing_database_count} database entries with missing files")
    print(f"{removed_database_count} database entries removed")
    print(f"{unavailable_count} archived VODs not on Twitch")
    print()

    candidates = get_download_candidates(
        videos,
        database,
        root=DOWNLOAD_ROOT
    )

    if not candidates:
        print("Nothing to download.")
        return True

    live_stream = api.get_live_stream(user_id)

    live_stream_id = None

    if live_stream is not None:
        live_stream_id = str(live_stream["id"])

        print(
            f"Currently live: {live_stream['title']}"
        )
        print(
            f"Live stream ID: {live_stream_id}"
        )
        print()

    try:
        downloader = Downloader()
    except DownloaderError as error:
        print(f"Downloader error: {error}")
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
            print()
            print(
                f"Skipping current live stream: "
                f"{video['title']}"
            )
            print(f"  Video ID:   {video['id']}")
            print(f"  Stream ID:  {video_stream_id}")

            skipped_count += 1
            continue

        if path.exists():
            print()
            print(
                f"Existing file found: {video['title']}"
            )
            print(f"  ID:   {video['id']}")
            print(f"  Path: {path}")

            if no_errors:
                print(
                    "  Removing existing file because "
                    "--no-errors is enabled."
                )

                try:
                    path.unlink()
                except OSError as error:
                    print(
                        f"  FAILED to remove existing file: {error}"
                    )
                    failed_count += 1
                    continue

            else:
                include_existing = ask_include_existing()

                if include_existing is None:
                    return False

                if include_existing:
                    database.add_video(
                        video_id=video["id"],
                        stream_id=video.get("stream_id"),
                        creator=video["user_name"],
                        title=video["title"],
                        created_at=video["created_at"],
                        duration=video["duration"],
                        url=video["url"],
                        filename=str(path)
                    )

                    database.save()

                    existing_count += 1
                    print("  Existing file added to database.")
                    continue

                skipped_count += 1
                print("  Existing file left untouched.")
                print("  It was not added to the database.")
                continue

        while True:
            print()
            print(f"Downloading: {video['title']}")
            print(f"  ID:   {video['id']}")
            print(f"  Path: {path}")

            try:
                downloader.download(
                    video["url"],
                    path
                )

            except DownloadInterrupted as error:
                print(f"  {error}")
                print()
                print("Archive interrupted.")
                return False

            except DownloaderError as error:
                print(f"  FAILED: {error}")

                if no_errors:
                    failed_count += 1
                    print(
                        "  Skipping because "
                        "--no-errors is enabled."
                    )
                    break

                retry = ask_retry()

                if retry is None:
                    return False

                if retry:
                    print()
                    print("Retrying...")
                    continue

                failed_count += 1
                print("  Skipping download.")
                break

            if not path.exists():
                failed_count += 1
                print(
                    "  FAILED: download reported success, "
                    "but the final file does not exist."
                )
                break

            database.add_video(
                video_id=video["id"],
                stream_id=video.get("stream_id"),
                creator=video["user_name"],
                title=video["title"],
                created_at=video["created_at"],
                duration=video["duration"],
                url=video["url"],
                filename=str(path)
            )

            database.save()

            downloaded_count += 1
            print("  Download complete.")
            print("  Added to database.")
            break

    print()
    print("Archive complete.")
    print(f"{downloaded_count} videos downloaded")
    print(f"{existing_count} existing files added")
    print(f"{skipped_count} videos skipped")
    print(f"{failed_count} downloads failed")

    return failed_count == 0


def main():
    parser = argparse.ArgumentParser(
        description="Archive Twitch VODs."
    )

    parser.add_argument(
        "handle",
        help="Twitch username to archive"
    )

    parser.add_argument(
        "-ne",
        "--no-errors",
        action="store_true",
        help="Automatically skip failed downloads"
    )

    args = parser.parse_args()

    handle = args.handle.strip()

    if not handle:
        print("Twitch handle cannot be empty.")
        return 1

    try:
        success = run(
            handle,
            no_errors=args.no_errors
        )

    except TwitchAPIError as error:
        print(f"Twitch API error: {error}")
        return 1

    except DownloaderError as error:
        print(f"Downloader error: {error}")
        return 1

    except KeyboardInterrupt:
        print()
        print("Operation interrupted by user.")
        return 1

    except Exception as error:
        print(f"Error: {error}")
        return 1

    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())