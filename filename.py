import re
from datetime import datetime
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent
DOWNLOAD_ROOT = PROJECT_ROOT / "downloaded"

WINDOWS_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def sanitize_component(value):
    value = WINDOWS_INVALID_CHARS.sub("_", value)
    value = re.sub(r"\s+", " ", value).strip()
    value = value.rstrip(" .")

    if not value:
        value = "_"

    if value.upper() in WINDOWS_RESERVED_NAMES:
        value = f"_{value}"

    return value


def parse_created_at(created_at):
    return datetime.fromisoformat(created_at.replace("Z", "+00:00"))


def resolve_project_path(path):
    """Resolve a stored path relative to PROJECT_ROOT when not absolute."""
    path = Path(path)

    if path.is_absolute():
        return path

    return PROJECT_ROOT / path


def to_stored_path(path):
    """Return a PROJECT_ROOT-relative path string when possible."""
    path = Path(path)

    try:
        return str(path.resolve().relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


def is_within_root(path, root=DOWNLOAD_ROOT):
    """Return True if path resolves inside root."""
    try:
        return Path(path).resolve().is_relative_to(Path(root).resolve())
    except OSError:
        return False


def build_video_path(
    video_id,
    creator,
    title,
    created_at,
    extension="mkv",
    root=DOWNLOAD_ROOT
):
    date = parse_created_at(created_at)

    safe_creator = sanitize_component(creator)
    safe_title = sanitize_component(title)

    extension = extension.lstrip(".")

    filename = (
        f"{video_id}_"
        f"{safe_creator}_"
        f"{safe_title}_"
        f"{date.strftime('%Y-%m-%d %H-%M-%S')}."
        f"{extension}"
    )

    return (
        Path(root)
        / safe_creator
        / date.strftime("%Y")
        / date.strftime("%m")
        / filename
    )


def self_test():
    path = build_video_path(
        video_id="123456789",
        creator="ExampleStreamer",
        title='Minecraft: Episode 42 / Test',
        created_at="2026-09-23T18:37:12Z"
    )

    expected_name = (
        "123456789_ExampleStreamer_"
        "Minecraft_ Episode 42 _ Test_"
        "2026-09-23 18-37-12.mkv"
    )

    assert path.suffix == ".mkv"
    assert path.name == expected_name
    assert path.name.endswith(
        "2026-09-23 18-37-12.mkv"
    )

    print(f"Generated path: {path}")
    print("Filename tests passed.")


if __name__ == "__main__":
    self_test()