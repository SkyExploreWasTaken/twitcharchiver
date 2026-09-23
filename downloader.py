import shutil
import subprocess
import time
from pathlib import Path


class DownloaderError(Exception):
    pass


class DownloadInterrupted(DownloaderError):
    pass


class Downloader:
    def __init__(self):
        self.executable = self._find_yt_dlp()

    @staticmethod
    def _find_yt_dlp():
        executable = shutil.which("yt-dlp")

        if executable:
            return executable

        python_executable = shutil.which("python")

        if python_executable:
            try:
                result = subprocess.run(
                    [python_executable, "-m", "yt_dlp", "--version"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=15
                )

                if result.returncode == 0:
                    return [python_executable, "-m", "yt_dlp"]

            except KeyboardInterrupt:
                raise DownloadInterrupted(
                    "Operation interrupted by user."
                )

            except (OSError, subprocess.SubprocessError):
                pass

        raise DownloaderError(
            "yt-dlp could not be found. "
            "Install it with: python -m pip install yt-dlp"
        )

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

    def download(self, url, output_path):
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        if output_path.exists():
            raise DownloaderError(
                f"Destination already exists: {output_path}"
            )

        self._remove_temporary_files(output_path)

        command = self._command(
            url,
            "-o",
            str(output_path),
            "--merge-output-format",
            "mkv",
            "--remux-video",
            "mkv",
            "--no-overwrites"
        )

        process = None

        try:
            process = subprocess.Popen(command)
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

        self._remove_temporary_files(output_path)

        return output_path

    @staticmethod
    def _terminate_process_tree(process):
        if process.poll() is None:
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

        try:
            process.wait(timeout=10)
        except (subprocess.TimeoutExpired, OSError):
            try:
                process.kill()
            except OSError:
                pass

        time.sleep(1)

    @staticmethod
    def _remove_temporary_files(path):
        path = Path(path)

        base_name = path.stem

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
        if isinstance(self.executable, list):
            return self.executable + list(arguments)

        return [self.executable, *arguments]


class FakeDownloader:
    def __init__(self):
        self.downloads = []

    def download(self, url, output_path):
        output_path = Path(output_path)

        output_path.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        output_path.touch()

        self.downloads.append(
            (url, output_path)
        )

        return output_path


class FailingDownloader:
    def __init__(self):
        self.downloads = []

    def download(self, url, output_path):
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