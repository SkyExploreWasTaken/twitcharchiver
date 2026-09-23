import json
import os
import tempfile
from pathlib import Path


class VideoDatabase:
    CURRENT_VERSION = 2

    def __init__(self, path="twitch-dl.json"):
        self.path = Path(path)
        self.data = {
            "version": self.CURRENT_VERSION,
            "videos": {}
        }

        self.load()

    def load(self):
        if not self.path.exists():
            return

        with self.path.open("r", encoding="utf-8") as file:
            data = json.load(file)

        if not isinstance(data, dict):
            raise ValueError("Database root must be a JSON object")

        version = data.get("version")

        if version == 1:
            self._migrate_v1(data)
            self.save()
            return

        if version != self.CURRENT_VERSION:
            raise ValueError(
                f"Unsupported database version: {version}"
            )

        if not isinstance(data.get("videos"), dict):
            raise ValueError("Database 'videos' must be an object")

        self.data = data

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
                "filename": filename
            }

        self.data = {
            "version": self.CURRENT_VERSION,
            "videos": migrated_videos
        }

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)

        temporary_path = self.path.with_suffix(
            self.path.suffix + ".tmp"
        )

        with temporary_path.open("w", encoding="utf-8") as file:
            json.dump(
                self.data,
                file,
                indent=2,
                ensure_ascii=False
            )
            file.write("\n")

        os.replace(temporary_path, self.path)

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
        stream_id=None
    ):
        video_id = str(video_id)

        self.data["videos"][video_id] = {
            "id": video_id,
            "stream_id": stream_id,
            "creator": creator,
            "title": title,
            "created_at": created_at,
            "duration": duration,
            "url": url,
            "filename": str(filename)
        }

    def remove_video(self, video_id):
        self.data["videos"].pop(str(video_id), None)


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