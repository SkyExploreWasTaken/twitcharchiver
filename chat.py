import json
import os
import time
from pathlib import Path

import requests


GQL_URL = "https://gql.twitch.tv/gql"
TWITCH_WEB_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"
COMMENTS_QUERY_HASH = (
    "b70a3591ff0f4e0313d126c6a1502d79a1c02baebb288227c582044aa76adf6a"
)


class ChatDownloadError(Exception):
    pass


class ChatDownloader:
    """Downloads Twitch VOD chat replay via Twitch GQL and writes .chat.json."""

    def __init__(self, session=None):
        self.session = session or requests.Session()

    def download_chat(self, video_id, output_path, max_retries=3):
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        comments = []
        cursor = None

        while True:
            variables = {"videoID": str(video_id)}
            if cursor is None:
                variables["contentOffsetSeconds"] = 0
            else:
                variables["cursor"] = cursor

            payload = {
                "operationName": "VideoCommentsByOffsetOrCursor",
                "variables": variables,
                "extensions": {
                    "persistedQuery": {
                        "version": 1,
                        "sha256Hash": COMMENTS_QUERY_HASH,
                    }
                },
            }

            data = self._post_gql(payload, max_retries=max_retries)
            video_node = (data.get("data") or {}).get("video")
            if not video_node:
                break

            comments_conn = video_node.get("comments") or {}
            edges = comments_conn.get("edges") or []
            for edge in edges:
                node = edge.get("node")
                if node is not None:
                    comments.append(node)

            page_info = comments_conn.get("pageInfo") or {}
            if not page_info.get("hasNextPage") or not edges:
                break

            cursor = edges[-1].get("cursor")
            if not cursor:
                break

        temp_path = output_path.with_suffix(output_path.suffix + ".tmp")
        with temp_path.open("w", encoding="utf-8") as file:
            json.dump(
                {
                    "video_id": str(video_id),
                    "comments": comments,
                },
                file,
                ensure_ascii=False,
            )
            file.write("\n")

        os.replace(temp_path, output_path)
        return output_path

    def _post_gql(self, payload, max_retries=3):
        headers = {"Client-Id": TWITCH_WEB_CLIENT_ID}

        for attempt in range(max_retries + 1):
            try:
                response = self.session.post(
                    GQL_URL,
                    json=payload,
                    headers=headers,
                    timeout=15,
                )
            except requests.RequestException as error:
                if attempt < max_retries:
                    time.sleep(min(2 ** attempt, 15))
                    continue
                raise ChatDownloadError(
                    f"Twitch chat request failed: {error}"
                ) from error

            if response.status_code in (429, 500, 502, 503, 504):
                if attempt < max_retries:
                    time.sleep(min(2 ** attempt, 15))
                    continue

            if not response.ok:
                raise ChatDownloadError(
                    f"Twitch chat request failed: "
                    f"{response.status_code} {response.text}"
                )

            try:
                return response.json()
            except ValueError as error:
                raise ChatDownloadError(
                    f"Invalid JSON in Twitch chat response: {error}"
                ) from error
