import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:
    fcntl = None


class VideoDatabase:
    CURRENT_VERSION = 3

    def __init__(self, path="twitch-dl.json"):
        self.path = Path(path)
        self._removed_ids = set()
        self.data = {
            "version": self.CURRENT_VERSION,
            "videos": {}
        }

        self.load()

    @contextmanager
    def _file_lock(self):
        """Serialize concurrent database reads/migrations/writes across processes."""
        if fcntl is None:
            yield
            return

        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        with lock_path.open("a+", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def _read_and_parse(self):
        with self.path.open("r", encoding="utf-8") as file:
            data = json.load(file)

        if not isinstance(data, dict):
            raise ValueError("Database root must be a JSON object")

        return data

    def load(self):
        with self._file_lock():
            if not self.path.exists():
                return

            data = self._read_and_parse()
            version = data.get("version")

            if version == 1:
                self._migrate_v1(data)
                self._write_locked()
                return

            if version == 2:
                self._migrate_v2(data)
                self._write_locked()
                return

            if version != self.CURRENT_VERSION:
                raise ValueError(
                    f"Unsupported database version: {version}"
                )

            if not isinstance(data.get("videos"), dict):
                raise ValueError("Database 'videos' must be an object")

            self._validate_videos(data["videos"])
            self.data = data

    @staticmethod
    def _validate_videos(videos):
        """Validate individual v2 video records on load."""
        required_strings = (
            "id",
            "creator",
            "title",
            "created_at",
            "duration",
            "url",
            "filename"
        )

        for video_id, record in videos.items():
            if not isinstance(record, dict):
                raise ValueError(
                    f"Database entry '{video_id}' must be an object. "
                    "Inspect or remove the malformed entry in twitch-dl.json."
                )

            for field in required_strings:
                value = record.get(field)
                if not isinstance(value, str) or not value:
                    raise ValueError(
                        f"Database entry '{video_id}' has invalid or missing "
                        f"'{field}'. Inspect or remove it in twitch-dl.json."
                    )

            stream_id = record.get("stream_id")
            if stream_id is not None and not isinstance(stream_id, str):
                raise ValueError(
                    f"Database entry '{video_id}' has invalid 'stream_id'. "
                    "Inspect or remove it in twitch-dl.json."
                )

            file_size = record.get("file_size")
            if file_size is not None and (
                isinstance(file_size, bool)
                or not isinstance(file_size, int)
                or file_size < 0
            ):
                raise ValueError(
                    f"Database entry '{video_id}' has invalid 'file_size'. "
                    "Inspect or remove it in twitch-dl.json."
                )

            for optional_path_field in ("thumbnail_file", "chat_file"):
                optional_val = record.get(optional_path_field)
                if optional_val is not None and not isinstance(optional_val, str):
                    raise ValueError(
                        f"Database entry '{video_id}' has invalid "
                        f"'{optional_path_field}'. Inspect or remove it in twitch-dl.json."
                    )

    def _migrate_v1(self, data):
        videos = data.get("videos")

        if not isinstance(videos, dict):
            raise ValueError("Database 'videos' must be an object")

        migrated_videos = {}

        for video_id, video in videos.items():
            if not isinstance(video, dict):
                continue

            if not video.get("downloaded"):
                continue

            filename = video.get("filename")

            if not filename:
                continue

            migrated_videos[str(video_id)] = {
                "id": str(video.get("id", video_id)),
                "stream_id": video.get("stream_id"),
                "creator": video.get("creator"),
                "title": video.get("title"),
                "created_at": video.get("created_at"),
                "duration": video.get("duration"),
                "url": video.get("url"),
                "filename": filename,
                "file_size": None,
                "thumbnail_file": None,
                "chat_file": None,
            }

        self.data = {
            "version": self.CURRENT_VERSION,
            "videos": migrated_videos
        }

    def _migrate_v2(self, data):
        videos = data.get("videos")

        if not isinstance(videos, dict):
            raise ValueError("Database 'videos' must be an object")

        self._validate_videos(videos)
        migrated_videos = {}

        for video_id, video in videos.items():
            migrated_videos[str(video_id)] = {
                "id": video["id"],
                "stream_id": video.get("stream_id"),
                "creator": video["creator"],
                "title": video["title"],
                "created_at": video["created_at"],
                "duration": video["duration"],
                "url": video["url"],
                "filename": video["filename"],
                "file_size": video.get("file_size"),
                "thumbnail_file": video.get("thumbnail_file"),
                "chat_file": video.get("chat_file"),
            }

        self.data = {
            "version": self.CURRENT_VERSION,
            "videos": migrated_videos
        }

    def _write_locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(
            dir=self.path.parent,
            prefix=f".{self.path.name}.",
            suffix=".tmp",
        )
        temporary_path = Path(temp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(
                    self.data,
                    file,
                    indent=2,
                    ensure_ascii=False
                )
                file.write("\n")
            os.chmod(temporary_path, 0o664)
            os.replace(temporary_path, self.path)
        except BaseException:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def save(self):
        with self._file_lock():
            if self.path.exists():
                try:
                    disk_data = self._read_and_parse()
                    if disk_data.get("version") == self.CURRENT_VERSION:
                        disk_videos = disk_data.get("videos", {})
                        merged = dict(disk_videos)
                        for removed_id in self._removed_ids:
                            merged.pop(removed_id, None)
                        merged.update(self.data["videos"])
                        self.data["videos"] = merged
                except (OSError, ValueError):
                    pass

            self._write_locked()
            self._removed_ids.clear()

    def has_video(self, video_id):
        return str(video_id) in self.data["videos"]

    def get_video(self, video_id):
        return self.data["videos"].get(str(video_id))

    def get_videos(self):
        return self.data["videos"]

    def add_video(
        self,
        video_id,
        creator,
        title,
        created_at,
        duration,
        url,
        filename,
        stream_id=None,
        file_size=None,
        thumbnail_file=None,
        chat_file=None,
    ):
        video_id = str(video_id)
        self._removed_ids.discard(video_id)

        self.data["videos"][video_id] = {
            "id": video_id,
            "stream_id": stream_id,
            "creator": creator,
            "title": title,
            "created_at": created_at,
            "duration": duration,
            "url": url,
            "filename": str(filename),
            "file_size": file_size,
            "thumbnail_file": str(thumbnail_file) if thumbnail_file else None,
            "chat_file": str(chat_file) if chat_file else None,
        }

    def remove_video(self, video_id):
        video_id = str(video_id)
        self._removed_ids.add(video_id)
        self.data["videos"].pop(video_id, None)


def self_test():
    with tempfile.TemporaryDirectory() as directory:
        database_path = Path(directory) / "test.json"

        db = VideoDatabase(database_path)

        assert not db.has_video("123456789")

        db.add_video(
            video_id="123456789",
            stream_id="987654321",
            creator="ExampleStreamer",
            title="Minecraft: Episode 42 / Test",
            created_at="2026-09-23T18:37:12Z",
            duration="3h12m42s",
            url="https://www.twitch.tv/videos/123456789",
            filename=(
                "downloaded/ExampleStreamer/2026/09/"
                "123456789_ExampleStreamer_Test_"
                "2026-09-23 18-37-12.mkv"
            )
        )

        assert db.has_video("123456789")
        assert len(db.get_videos()) == 1

        video = db.get_video("123456789")

        assert video["id"] == "123456789"
        assert video["stream_id"] == "987654321"
        assert video["title"] == "Minecraft: Episode 42 / Test"
        assert video["filename"].endswith(".mkv")
        assert "downloaded" not in video

        db.save()

        db2 = VideoDatabase(database_path)

        assert db2.has_video("123456789")
        assert db2.get_video("123456789")["filename"].endswith(".mkv")

        db2.remove_video("123456789")

        assert not db2.has_video("123456789")

        print("All database tests passed.")


if __name__ == "__main__":
    self_test()