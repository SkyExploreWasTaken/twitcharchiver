import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import requests

PROJECT_DIR = Path(__file__).resolve().parent.parent
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

import main as app  # noqa: E402
from chat import ChatDownloader, ChatDownloadError  # noqa: E402
from database import VideoDatabase  # noqa: E402
from downloader import (  # noqa: E402
    Downloader,
    DownloaderError,
    DownloadInterrupted,
    FailingDownloader,
    FakeDownloader,
)
from filename import build_video_path, is_within_root  # noqa: E402
from twitch_api import TwitchAPI, TwitchAPIError  # noqa: E402


def make_video(
    video_id="1001",
    stream_id="9001",
    user_name="ExampleStreamer",
    title="Test Stream",
    created_at="2026-10-01T12:00:00Z",
    duration="1h0m0s",
):
    return {
        "id": video_id,
        "stream_id": stream_id,
        "user_name": user_name,
        "title": title,
        "created_at": created_at,
        "duration": duration,
        "url": f"https://www.twitch.tv/videos/{video_id}",
    }


class FakeTwitchAPI:
    def __init__(self, user=None, videos=None, live_stream=None, error=None):
        self.user = user
        self.videos = videos if videos is not None else []
        self.live_stream = live_stream
        self.error = error

    def get_user(self, handle):
        if self.error:
            raise self.error
        return self.user

    def get_videos(self, user_id):
        if self.error:
            raise self.error
        return list(self.videos)

    def get_live_stream(self, user_id):
        if self.error:
            raise self.error
        return self.live_stream


class InterruptingDownloader:
    def download(self, url, output_path, rate_limit=None, write_thumbnail=False):
        raise DownloadInterrupted("Download interrupted by user.")


class FakeChatDownloader:
    def download_chat(self, video_id, output_path):
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps({"video_id": str(video_id), "comments": [{"id": "c1"}]}),
            encoding="utf-8",
        )
        return output_path


class TestReconciliationAndWorkflow(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.db_path = self.root / "twitch-dl.json"
        self.user = {"id": "42", "display_name": "ExampleStreamer"}
        self.quiet_out = app.OutputLogger(quiet=True)

    def tearDown(self):
        self.temp_dir.cleanup()

    def _run(self, api, downloader, no_errors=False, dry_run=False, **kwargs):
        db = VideoDatabase(self.db_path)
        return app.run(
            "examplestreamer",
            no_errors=no_errors,
            dry_run=dry_run,
            out=self.quiet_out,
            api=api,
            database=db,
            downloader=downloader,
            root=self.root,
            **kwargs,
        )

    def test_new_vod_downloaded_and_recorded(self):
        video = make_video("1001")
        api = FakeTwitchAPI(user=self.user, videos=[video])
        dl = FakeDownloader()

        ok = self._run(api, dl)

        self.assertTrue(ok)
        self.assertEqual(len(dl.downloads), 1)
        db = VideoDatabase(self.db_path)
        self.assertTrue(db.has_video("1001"))
        self.assertTrue(Path(db.get_video("1001")["filename"]).is_file())

    def test_already_archived_vod_skipped(self):
        video = make_video("1002")
        expected = build_video_path(
            "1002", video["user_name"], video["title"], video["created_at"], root=self.root
        )
        expected.parent.mkdir(parents=True, exist_ok=True)
        expected.write_bytes(b"existing-mkv")

        db = VideoDatabase(self.db_path)
        db.add_video(
            video_id="1002",
            stream_id="9001",
            creator=video["user_name"],
            title=video["title"],
            created_at=video["created_at"],
            duration=video["duration"],
            url=video["url"],
            filename=str(expected),
        )
        db.save()

        api = FakeTwitchAPI(user=self.user, videos=[video])
        dl = FakeDownloader()
        ok = self._run(api, dl)

        self.assertTrue(ok)
        self.assertEqual(dl.downloads, [])

    def test_missing_file_removed_and_redownloaded_in_interactive_mode(self):
        video = make_video("1003")
        expected = build_video_path(
            "1003", video["user_name"], video["title"], video["created_at"], root=self.root
        )
        db = VideoDatabase(self.db_path)
        db.add_video(
            video_id="1003",
            stream_id="9001",
            creator=video["user_name"],
            title=video["title"],
            created_at=video["created_at"],
            duration=video["duration"],
            url=video["url"],
            filename=str(expected),
        )
        db.save()

        api = FakeTwitchAPI(user=self.user, videos=[video])
        dl = FakeDownloader()

        with mock.patch("builtins.input", return_value="y"):
            ok = self._run(api, dl, no_errors=False)

        self.assertTrue(ok)
        self.assertEqual(len(dl.downloads), 1)
        self.assertTrue(expected.is_file())

    def test_missing_file_retained_and_skipped_in_interactive_and_no_errors(self):
        video = make_video("1004")
        expected = build_video_path(
            "1004", video["user_name"], video["title"], video["created_at"], root=self.root
        )
        db = VideoDatabase(self.db_path)
        db.add_video(
            video_id="1004",
            stream_id="9001",
            creator=video["user_name"],
            title=video["title"],
            created_at=video["created_at"],
            duration=video["duration"],
            url=video["url"],
            filename=str(expected),
        )
        db.save()

        api = FakeTwitchAPI(user=self.user, videos=[video])
        dl = FakeDownloader()

        with mock.patch("builtins.input", return_value="n"):
            ok_interactive = self._run(api, dl, no_errors=False)
        self.assertTrue(ok_interactive)
        self.assertEqual(dl.downloads, [])
        self.assertTrue(VideoDatabase(self.db_path).has_video("1004"))

        ok_ne = self._run(api, dl, no_errors=True)
        self.assertTrue(ok_ne)
        self.assertEqual(dl.downloads, [])
        self.assertTrue(VideoDatabase(self.db_path).has_video("1004"))

    def test_untracked_existing_file_imported_or_left_untouched_in_no_errors(self):
        video = make_video("1005")
        expected = build_video_path(
            "1005", video["user_name"], video["title"], video["created_at"], root=self.root
        )
        expected.parent.mkdir(parents=True, exist_ok=True)
        expected.write_bytes(b"untracked-mkv")

        api = FakeTwitchAPI(user=self.user, videos=[video])
        dl = FakeDownloader()

        ok_ne = self._run(api, dl, no_errors=True)
        self.assertTrue(ok_ne)
        self.assertEqual(dl.downloads, [])
        self.assertTrue(expected.is_file())
        self.assertFalse(VideoDatabase(self.db_path).has_video("1005"))

        with mock.patch("builtins.input", return_value="y"):
            ok_interactive = self._run(api, dl, no_errors=False)
        self.assertTrue(ok_interactive)
        self.assertEqual(dl.downloads, [])
        self.assertTrue(VideoDatabase(self.db_path).has_video("1005"))

    def test_failed_download_not_added_to_db(self):
        video = make_video("1006")
        api = FakeTwitchAPI(user=self.user, videos=[video])
        dl = FailingDownloader()

        with mock.patch("time.sleep"):
            ok = self._run(api, dl, no_errors=True)

        self.assertFalse(ok)
        self.assertEqual(len(dl.downloads), 3)  # 1 initial + 2 auto retries
        self.assertFalse(VideoDatabase(self.db_path).has_video("1006"))

    def test_current_live_stream_skipped(self):
        live_vod = make_video("1007", stream_id="live-999")
        api = FakeTwitchAPI(
            user=self.user,
            videos=[live_vod],
            live_stream={"id": "live-999", "title": "Live Now"},
        )
        dl = FakeDownloader()

        ok = self._run(api, dl)

        self.assertTrue(ok)
        self.assertEqual(dl.downloads, [])
        self.assertFalse(VideoDatabase(self.db_path).has_video("1007"))

    def test_vod_removed_from_twitch_is_kept_locally(self):
        old_file = self.root / "ExampleStreamer" / "2026" / "09" / "old.mkv"
        old_file.parent.mkdir(parents=True, exist_ok=True)
        old_file.write_bytes(b"archived-mkv")

        db = VideoDatabase(self.db_path)
        db.add_video(
            video_id="1008",
            stream_id="888",
            creator="ExampleStreamer",
            title="Old Stream",
            created_at="2026-09-01T10:00:00Z",
            duration="1h0m0s",
            url="https://www.twitch.tv/videos/1008",
            filename=str(old_file),
        )
        db.save()

        api = FakeTwitchAPI(user=self.user, videos=[])
        dl = FakeDownloader()

        ok = self._run(api, dl)

        self.assertTrue(ok)
        self.assertTrue(old_file.is_file())
        self.assertTrue(VideoDatabase(self.db_path).has_video("1008"))

    def test_interrupted_download_does_not_update_db(self):
        video = make_video("1009")
        api = FakeTwitchAPI(user=self.user, videos=[video])
        dl = InterruptingDownloader()

        ok = self._run(api, dl)

        self.assertFalse(ok)
        self.assertFalse(VideoDatabase(self.db_path).has_video("1009"))

    def test_twitch_api_failure_raises_before_reconciliation(self):
        api = FakeTwitchAPI(error=TwitchAPIError("API down"))
        dl = FakeDownloader()

        with self.assertRaises(TwitchAPIError):
            self._run(api, dl)

    def test_dry_run_makes_no_changes(self):
        video = make_video("1010")
        api = FakeTwitchAPI(user=self.user, videos=[video])
        dl = FakeDownloader()

        ok = self._run(api, dl, dry_run=True)

        self.assertTrue(ok)
        self.assertEqual(dl.downloads, [])
        self.assertFalse(self.db_path.exists())

    def test_thumbnails_and_chat_archival_sidecars(self):
        video = make_video("1011")
        api = FakeTwitchAPI(user=self.user, videos=[video])
        dl = FakeDownloader()
        chat_dl = FakeChatDownloader()

        ok = self._run(
            api,
            dl,
            thumbnails=True,
            chat=True,
            chat_downloader=chat_dl,
        )

        self.assertTrue(ok)
        db = VideoDatabase(self.db_path)
        record = db.get_video("1011")
        self.assertIsNotNone(record)
        self.assertGreater(record["file_size"], 0)

        mkv_path = Path(record["filename"])
        thumb_path = Path(record["thumbnail_file"])
        chat_path = Path(record["chat_file"])

        self.assertTrue(mkv_path.is_file())
        self.assertTrue(thumb_path.is_file())
        self.assertTrue(chat_path.is_file())
        self.assertEqual(thumb_path, mkv_path.with_suffix(".jpg"))
        self.assertEqual(chat_path, mkv_path.with_suffix(".chat.json"))

    def test_already_archived_vod_backfills_missing_thumbnail_and_chat(self):
        video = make_video("1012")
        expected = build_video_path(
            "1012", video["user_name"], video["title"], video["created_at"], root=self.root
        )
        expected.parent.mkdir(parents=True, exist_ok=True)
        expected.write_bytes(b"existing-mkv")

        db = VideoDatabase(self.db_path)
        db.add_video(
            video_id="1012",
            stream_id="9001",
            creator=video["user_name"],
            title=video["title"],
            created_at=video["created_at"],
            duration=video["duration"],
            url=video["url"],
            filename=str(expected),
        )
        db.save()

        api = FakeTwitchAPI(user=self.user, videos=[video])
        dl = FakeDownloader()
        chat_dl = FakeChatDownloader()

        # Dry run must not fetch or modify DB
        ok_dry = self._run(
            api,
            dl,
            dry_run=True,
            thumbnails=True,
            chat=True,
            chat_downloader=chat_dl,
        )
        self.assertTrue(ok_dry)
        self.assertEqual(dl.downloads, [])
        self.assertFalse(expected.with_suffix(".jpg").exists())
        self.assertFalse(expected.with_suffix(".chat.json").exists())

        # Real run backfills both without redownloading the .mkv
        ok = self._run(
            api,
            dl,
            thumbnails=True,
            chat=True,
            chat_downloader=chat_dl,
        )
        self.assertTrue(ok)
        self.assertEqual(dl.downloads, [(video["url"], expected.with_suffix(".jpg"))])

        updated = VideoDatabase(self.db_path).get_video("1012")
        self.assertEqual(updated["file_size"], len(b"existing-mkv"))
        self.assertEqual(updated["thumbnail_file"], str(expected.with_suffix(".jpg")))
        self.assertEqual(updated["chat_file"], str(expected.with_suffix(".chat.json")))
        self.assertTrue(expected.with_suffix(".jpg").is_file())
        self.assertTrue(expected.with_suffix(".chat.json").is_file())


class TestDatabaseAndPaths(unittest.TestCase):
    def test_v1_migration_retains_only_completed_downloads(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "twitch-dl.json"
            db_path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "videos": {
                            "1": {
                                "id": "1",
                                "creator": "C",
                                "title": "Done",
                                "created_at": "2026-01-01T00:00:00Z",
                                "duration": "10m",
                                "url": "https://twitch.tv/videos/1",
                                "filename": "downloaded/C/2026/01/1.mkv",
                                "downloaded": True,
                            },
                            "2": {
                                "id": "2",
                                "creator": "C",
                                "title": "Pending",
                                "downloaded": False,
                                "filename": "downloaded/C/2026/01/2.mkv",
                            },
                            "3": {
                                "id": "3",
                                "creator": "C",
                                "title": "NoFile",
                                "downloaded": True,
                            },
                        },
                    }
                ),
                encoding="utf-8",
            )

            db = VideoDatabase(db_path)
            self.assertEqual(db.data["version"], 3)
            self.assertTrue(db.has_video("1"))
            self.assertFalse(db.has_video("2"))
            self.assertFalse(db.has_video("3"))

    def test_v2_migration_to_v3_preserves_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "twitch-dl.json"
            db_path.write_text(
                json.dumps(
                    {
                        "version": 2,
                        "videos": {
                            "99": {
                                "id": "99",
                                "stream_id": "555",
                                "creator": "Streamer",
                                "title": "Old v2",
                                "created_at": "2026-09-01T00:00:00Z",
                                "duration": "1h",
                                "url": "https://twitch.tv/videos/99",
                                "filename": "downloaded/Streamer/2026/09/99.mkv",
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )

            db = VideoDatabase(db_path)
            self.assertEqual(db.data["version"], 3)
            rec = db.get_video("99")
            self.assertEqual(rec["filename"], "downloaded/Streamer/2026/09/99.mkv")
            self.assertIsNone(rec["file_size"])
            self.assertIsNone(rec["thumbnail_file"])
            self.assertIsNone(rec["chat_file"])

    def test_malformed_v2_record_raises_value_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "twitch-dl.json"
            db_path.write_text(
                json.dumps({"version": 3, "videos": {"1": {"id": "1"}}}),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                VideoDatabase(db_path)

    def test_is_within_root_blocks_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "downloaded"
            root.mkdir()
            self.assertTrue(is_within_root(root / "Creator" / "v.mkv", root))
            self.assertFalse(is_within_root(root / ".." / "secret.txt", root))


class TestDownloaderAndCLIHelpers(unittest.TestCase):
    def test_remove_temporary_files_handles_brackets_in_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "123_User_[FR] Stream [HD]_2026-10-01 12-00-00.mkv"
            part_file = Path(tmp) / "123_User_[FR] Stream [HD]_2026-10-01 12-00-00.f1.part"
            ytdl_file = Path(tmp) / "123_User_[FR] Stream [HD]_2026-10-01 12-00-00.ytdl"
            unrelated = Path(tmp) / "other.mkv"

            part_file.write_bytes(b"part")
            ytdl_file.write_bytes(b"ytdl")
            unrelated.write_bytes(b"keep")

            Downloader._remove_temporary_files(target)

            self.assertFalse(part_file.exists())
            self.assertFalse(ytdl_file.exists())
            self.assertTrue(unrelated.exists())

    @unittest.skipIf(os.name == "nt", "POSIX process-group test")
    def test_terminate_process_tree_kills_posix_process_group(self):
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            start_new_session=True,
        )
        self.assertIsNone(proc.poll())
        Downloader._terminate_process_tree(proc)
        self.assertIsNotNone(proc.poll())

    def test_filter_videos_and_load_handles(self):
        v1 = make_video("1", created_at="2026-10-05T12:00:00Z")
        v2 = make_video("2", created_at="2026-10-03T12:00:00Z")
        v3 = make_video("3", created_at="2026-09-29T12:00:00Z")

        filtered = app.filter_videos([v1, v2, v3], since=date(2026, 10, 1), limit=1)
        self.assertEqual([v["id"] for v in filtered], ["1"])

        with tempfile.TemporaryDirectory() as tmp:
            channels = Path(tmp) / "channels.txt"
            channels.write_text("# comment\nAlice\nbob\nalice\n\n", encoding="utf-8")
            handles = app.load_handles(["Charlie", "alice"], channels)
            self.assertEqual(handles, ["Charlie", "alice", "bob"])


class TestTwitchAPIErrorHandling(unittest.TestCase):
    def test_request_exception_raises_twitch_api_error(self):
        api = TwitchAPI.__new__(TwitchAPI)
        api.client_id = "id"
        api.client_secret = "secret"
        api.access_token = "tok"
        api.session = mock.Mock()
        api.session.get.side_effect = requests.ConnectionError("network down")

        with mock.patch("time.sleep"):
            with self.assertRaises(TwitchAPIError):
                api._request("/users", params={"login": "test"}, max_retries=1)


class TestChatDownloader(unittest.TestCase):
    def test_chat_downloader_paginates_and_writes_json(self):
        page1 = mock.Mock(ok=True, status_code=200)
        page1.json.return_value = {
            "data": {
                "video": {
                    "comments": {
                        "edges": [{"cursor": "c1", "node": {"id": "m1"}}],
                        "pageInfo": {"hasNextPage": True},
                    }
                }
            }
        }
        page2 = mock.Mock(ok=True, status_code=200)
        page2.json.return_value = {
            "data": {
                "video": {
                    "comments": {
                        "edges": [{"cursor": "c2", "node": {"id": "m2"}}],
                        "pageInfo": {"hasNextPage": False},
                    }
                }
            }
        }

        session = mock.Mock()
        session.post.side_effect = [page1, page2]

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "123_vod.chat.json"
            ChatDownloader(session=session).download_chat("123", out_path)
            saved = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["video_id"], "123")
            self.assertEqual(saved["comments"], [{"id": "m1"}, {"id": "m2"}])

    def test_chat_downloader_wraps_network_error(self):
        session = mock.Mock()
        session.post.side_effect = requests.ConnectionError("down")

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("time.sleep"):
                with self.assertRaises(ChatDownloadError):
                    ChatDownloader(session=session).download_chat(
                        "123", Path(tmp) / "out.chat.json", max_retries=1
                    )


if __name__ == "__main__":
    unittest.main()
