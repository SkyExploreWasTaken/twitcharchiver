from pathlib import Path

from database import VideoDatabase
from filename import build_video_path


class ArchiveItem:
    def __init__(self, video, path):
        self.video = video
        self.path = path


def get_download_candidates(
    videos,
    database,
    root="downloaded"
):
    candidates = []

    for video in videos:
        video_id = str(video["id"])

        if database.has_video(video_id):
            continue

        path = build_video_path(
            video_id=video_id,
            creator=video["user_name"],
            title=video["title"],
            created_at=video["created_at"],
            root=root
        )

        candidates.append(
            ArchiveItem(
                video=video,
                path=path
            )
        )

    return candidates