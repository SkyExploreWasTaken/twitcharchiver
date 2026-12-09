import glob
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path


class DownloaderError(Exception):
    def __init__(self, message, transient=True):
        super().__init__(message)
        self.transient = transient


class DownloadInterrupted(DownloaderError):
    pass


class Downloader:
    def __init__(self):
        self.executable = self._find_yt_dlp()

    @staticmethod
    def _find_yt_dlp():
        python_executable = sys.executable

        if not python_executable:
            raise DownloaderError(
                "Python could not be found."
            )

        try:
            result = subprocess.run(
                [python_executable, "-m", "yt_dlp", "--version"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=15
            )

        except KeyboardInterrupt:
            raise DownloadInterrupted(
                "Operation interrupted by user."
            )

        except (OSError, subprocess.SubprocessError) as error:
            raise DownloaderError(
                f"Failed to check yt-dlp: {error}"
            ) from error

        if result.returncode != 0:
            raise DownloaderError(
                "yt-dlp is not installed in the current Python environment. "
                "Install it with: python -m pip install yt-dlp"
            )

        return [python_executable, "-m", "yt_dlp"]

    def get_version(self):
        command = self._command("--version")

        try:
            result = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=15
            )

        except KeyboardInterrupt:
            raise DownloadInterrupted(
                "Operation interrupted by user."
            )

        except OSError as error:
            raise DownloaderError(
                f"Failed to run yt-dlp: {error}"
            ) from error

        if result.returncode != 0:
            raise DownloaderError(
                f"Failed to run yt-dlp:\n{result.stderr.strip()}"
            )

        return result.stdout.strip()

    def download(
        self,
        url,
        output_path,
        rate_limit=None,
        write_thumbnail=False,
    ):
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        if output_path.exists():
            raise DownloaderError(
                f"Destination already exists: {output_path}",
                transient=False
            )

        self._remove_temporary_files(output_path)

        command_args = [
            url,
            "-o",
            str(output_path),
            "--merge-output-format",
            "mkv",
            "--remux-video",
            "mkv",
            "--no-overwrites",
        ]

        if rate_limit:
            command_args.extend(["--limit-rate", str(rate_limit)])

        if write_thumbnail:
            command_args.extend([
                "-o",
                f"thumbnail:{output_path.with_suffix('')}",
                "--write-thumbnail",
                "--convert-thumbnails",
                "jpg",
            ])

        command = self._command(*command_args)

        process = None

        try:
            popen_kwargs = {}
            if os.name != "nt":
                popen_kwargs["start_new_session"] = True

            process = subprocess.Popen(command, **popen_kwargs)
            result = process.wait()

        except KeyboardInterrupt:
            print()
            print("Download interrupted by user.")

            if process is not None:
                self._terminate_process_tree(process)

            self._remove_temporary_files(output_path)

            raise DownloadInterrupted(
                "Download interrupted by user."
            )

        except OSError as error:
            if process is not None:
                self._terminate_process_tree(process)

            self._remove_temporary_files(output_path)

            raise DownloaderError(
                f"Failed to start yt-dlp: {error}"
            ) from error

        if result != 0:
            self._remove_temporary_files(output_path)

            raise DownloaderError(
                f"yt-dlp failed with exit code {result}."
            )

        if not output_path.exists():
            self._remove_temporary_files(output_path)

            raise DownloaderError(
                "yt-dlp completed successfully, but the expected "
                "output file was not found."
            )

        self._validate_output_file(output_path)

        self._remove_temporary_files(output_path)

        return output_path

    def download_thumbnail(self, url, output_path):
        """Download only the VOD thumbnail as .jpg next to output_path."""
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        thumb_path = output_path.with_suffix(".jpg")
        legacy_thumb_path = output_path.with_name(output_path.name + ".jpg")
        if not thumb_path.is_file() and legacy_thumb_path.is_file():
            legacy_thumb_path.replace(thumb_path)
            return thumb_path

        command = self._command(
            url,
            "-o",
            str(output_path.with_suffix("")),
            "--skip-download",
            "--write-thumbnail",
            "--convert-thumbnails",
            "jpg",
        )

        try:
            result = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=60,
            )
        except KeyboardInterrupt:
            raise DownloadInterrupted("Thumbnail download interrupted by user.")
        except (OSError, subprocess.SubprocessError) as error:
            raise DownloaderError(
                f"Failed to download thumbnail: {error}"
            ) from error

        if result.returncode != 0 or not thumb_path.is_file():
            details = result.stderr.strip() or f"exit code {result.returncode}"
            raise DownloaderError(f"Thumbnail download failed: {details}")

        return thumb_path

    @staticmethod
    def _validate_output_file(output_path):
        """Verify the output file is non-empty and, if ffprobe is present, readable."""
        if not output_path.is_file() or output_path.stat().st_size == 0:
            raise DownloaderError(
                f"Downloaded output file is empty or invalid: {output_path}",
                transient=False
            )

        ffprobe_executable = shutil.which("ffprobe")
        if not ffprobe_executable:
            return

        try:
            result = subprocess.run(
                [
                    ffprobe_executable,
                    "-v",
                    "error",
                    "-show_entries",
                    "format=format_name",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    str(output_path)
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=15
            )
        except KeyboardInterrupt:
            raise DownloadInterrupted(
                "Operation interrupted by user."
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise DownloaderError(
                f"Failed to validate output file with ffprobe: {error}"
            ) from error

        if result.returncode != 0 or not result.stdout.strip():
            details = result.stderr.strip() or "unknown ffprobe error"
            raise DownloaderError(
                f"Downloaded file failed ffprobe validation: {details}"
            )

    @staticmethod
    def _terminate_process_tree(process):
        if process.poll() is None:
            if os.name == "nt":
                try:
                    subprocess.run(
                        [
                            "taskkill",
                            "/PID",
                            str(process.pid),
                            "/T",
                            "/F"
                        ],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=10
                    )
                except (OSError, subprocess.SubprocessError):
                    pass
            else:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except OSError:
                    pass

        try:
            process.wait(timeout=10)
        except (subprocess.TimeoutExpired, OSError):
            if os.name != "nt":
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except OSError:
                    pass
            try:
                process.kill()
            except OSError:
                pass

        time.sleep(1)

    @staticmethod
    def _remove_temporary_files(path):
        path = Path(path)

        base_name = glob.escape(path.stem)

        patterns = [
            f"{base_name}.*.part*",
            f"{base_name}.part*",
            f"{base_name}.*.ytdl",
            f"{base_name}.ytdl"
        ]

        for _ in range(20):
            temporary_files = []

            for pattern in patterns:
                try:
                    temporary_files.extend(
                        path.parent.glob(pattern)
                    )
                except OSError:
                    pass

            temporary_files = list(set(temporary_files))

            if not temporary_files:
                return

            for temporary_file in temporary_files:
                try:
                    temporary_file.unlink()
                except FileNotFoundError:
                    pass
                except PermissionError:
                    pass
                except OSError:
                    pass

            remaining = [
                file
                for file in temporary_files
                if file.exists()
            ]

            if not remaining:
                return

            time.sleep(0.5)

    def _command(self, *arguments):
        return self.executable + list(arguments)

class FakeDownloader:
    def __init__(self):
        self.downloads = []

    def download(
        self,
        url,
        output_path,
        rate_limit=None,
        write_thumbnail=False,
    ):
        output_path = Path(output_path)

        output_path.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        output_path.write_bytes(b"fake-mkv-data")

        if write_thumbnail:
            output_path.with_suffix(".jpg").write_bytes(b"fake-jpg-data")

        self.downloads.append(
            (url, output_path)
        )

        return output_path

    def download_thumbnail(self, url, output_path):
        output_path = Path(output_path)
        thumb_path = output_path.with_suffix(".jpg")
        thumb_path.parent.mkdir(parents=True, exist_ok=True)
        thumb_path.write_bytes(b"fake-jpg-data")
        self.downloads.append((url, thumb_path))
        return thumb_path


class FailingDownloader:
    def __init__(self):
        self.downloads = []

    def download(
        self,
        url,
        output_path,
        rate_limit=None,
        write_thumbnail=False,
    ):
        self.downloads.append(
            (url, output_path)
        )

        raise DownloaderError("Simulated download failure.")


def self_test():
    downloader = Downloader()

    print(f"yt-dlp found: {downloader.get_version()}")
    print("Downloader tests passed.")


if __name__ == "__main__":
    self_test()