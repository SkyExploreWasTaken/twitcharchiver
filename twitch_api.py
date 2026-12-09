import os
import time
from pathlib import Path

import requests


API_BASE = "https://api.twitch.tv/helix"
OAUTH_URL = "https://id.twitch.tv/oauth2/token"

ENV_FILE = Path(__file__).resolve().parent / "twitch.env"


class TwitchAPIError(Exception):
    pass


def load_env_file():
    values = {}

    if not ENV_FILE.exists():
        return values

    with ENV_FILE.open("r", encoding="utf-8") as file:
        for line in file:
            line = line.strip()

            if not line or line.startswith("#") or "=" not in line:
                continue

            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()

            if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
                value = value[1:-1]

            values[key] = value

    return values


def save_env_file(values):
    with ENV_FILE.open("w", encoding="utf-8") as file:
        for key, value in values.items():
            file.write(f'{key}="{value}"\n')


def get_credentials():
    env_values = load_env_file()

    client_id = env_values.get("TWITCH_CLIENT_ID")
    client_secret = env_values.get("TWITCH_CLIENT_SECRET")
    env_updated = False

    if not client_id:
        client_id = input("Enter your Twitch Client ID: ").strip()

        if not client_id:
            raise TwitchAPIError("Twitch Client ID cannot be empty.")

        env_values["TWITCH_CLIENT_ID"] = client_id
        env_updated = True

    if not client_secret:
        client_secret = input("Enter your Twitch Client Secret: ").strip()

        if not client_secret:
            raise TwitchAPIError("Twitch Client Secret cannot be empty.")

        env_values["TWITCH_CLIENT_SECRET"] = client_secret
        env_updated = True

    if env_updated:
        save_env_file(env_values)

    return client_id, client_secret


class TwitchAPI:
    def __init__(self, client_id=None, client_secret=None):
        if client_id is None or client_secret is None:
            env_client_id, env_client_secret = get_credentials()

            client_id = client_id or env_client_id
            client_secret = client_secret or env_client_secret

        self.client_id = client_id
        self.client_secret = client_secret
        self.session = requests.Session()
        self.access_token = self._get_access_token()

    def _get_access_token(self):
        try:
            response = self.session.post(
                OAUTH_URL,
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "grant_type": "client_credentials"
                },
                timeout=15
            )
        except requests.RequestException as error:
            raise TwitchAPIError(
                f"Failed to get access token: {error}"
            ) from error

        if not response.ok:
            raise TwitchAPIError(
                f"Failed to get access token: "
                f"{response.status_code} {response.text}"
            )

        try:
            data = response.json()
        except ValueError as error:
            raise TwitchAPIError(
                f"Invalid JSON in access token response: {error}"
            ) from error

        if "access_token" not in data:
            raise TwitchAPIError(
                "Twitch response did not contain an access token."
            )

        return data["access_token"]

    @staticmethod
    def _retry_delay(response, attempt):
        """Compute bounded retry delay from Twitch rate-limit headers or backoff."""
        retry_after = response.headers.get("Retry-After")
        if retry_after:
            try:
                return max(0.5, min(float(retry_after), 60.0))
            except ValueError:
                pass

        if response.status_code == 429:
            reset_at = response.headers.get("Ratelimit-Reset")
            if reset_at:
                try:
                    return max(0.5, min(float(reset_at) - time.time(), 60.0))
                except ValueError:
                    pass

        return float(min(2 ** attempt, 30))

    def _request(self, endpoint, params=None, max_retries=3):
        url = f"{API_BASE}{endpoint}"
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Client-Id": self.client_id
        }

        for attempt in range(max_retries + 1):
            try:
                response = self.session.get(
                    url,
                    headers=headers,
                    params=params,
                    timeout=15
                )
            except requests.RequestException as error:
                if attempt < max_retries:
                    time.sleep(min(2 ** attempt, 30))
                    continue
                raise TwitchAPIError(
                    f"Twitch API request failed: {error}"
                ) from error

            if response.status_code in (429, 500, 502, 503, 504):
                if attempt < max_retries:
                    time.sleep(self._retry_delay(response, attempt))
                    continue

            if not response.ok:
                raise TwitchAPIError(
                    f"Twitch API request failed: "
                    f"{response.status_code} {response.text}"
                )

            try:
                return response.json()
            except ValueError as error:
                raise TwitchAPIError(
                    f"Invalid JSON in Twitch API response: {error}"
                ) from error

    def get_user(self, login):
        data = self._request(
            "/users",
            params={"login": login}
        )

        users = data.get("data", [])

        if not users:
            return None

        return users[0]

    def get_videos(self, user_id):
        videos = []
        cursor = None

        while True:
            params = {
                "user_id": user_id,
                "type": "archive",
                "first": 100
            }

            if cursor:
                params["after"] = cursor

            data = self._request(
                "/videos",
                params=params
            )

            videos.extend(data.get("data", []))

            cursor = data.get("pagination", {}).get("cursor")

            if not cursor:
                break

        return videos

    def get_live_stream(self, user_id):
        data = self._request(
            "/streams",
            params={"user_id": user_id}
        )

        streams = data.get("data", [])

        if not streams:
            return None

        return streams[0]


def self_test():
    api = TwitchAPI()

    print("Authentication successful.")

    login = input("Enter a Twitch handle to test: ").strip()

    user = api.get_user(login)

    if user is None:
        print(f"Twitch user not found: {login}")
        return

    print()
    print("User found:")
    print(f"  ID:           {user['id']}")
    print(f"  Login:        {user['login']}")
    print(f"  Display name: {user['display_name']}")
    print()

    live_stream = api.get_live_stream(user["id"])

    if live_stream is None:
        print("Stream status: OFFLINE")
    else:
        print("Stream status: LIVE")
        print(f"  Stream ID:  {live_stream['id']}")
        print(f"  Title:      {live_stream['title']}")
        print(f"  Started:    {live_stream['started_at']}")

    print()

    videos = api.get_videos(user["id"])

    print(f"Archive videos found: {len(videos)}")

    for video in videos[:10]:
        print()
        print(f"  ID:       {video['id']}")
        print(f"  Title:    {video['title']}")
        print(f"  Created:  {video['created_at']}")
        print(f"  Duration: {video['duration']}")
        print(f"  URL:      {video['url']}")
        print(f"  Type:     {video['type']}")


if __name__ == "__main__":
    self_test()