"""Exercise the production command builder against a local HTTP media source.

Requires ffmpeg and ffprobe on PATH. No platform accounts or external network.
Temporary media stays in the project's .cache directory and is removed on exit.
"""

import argparse
import functools
import importlib.util
import json
import shutil
import subprocess
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


def run(command):
    return subprocess.run(command, check=True, capture_output=True, text=True, timeout=45)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg", default=shutil.which("ffmpeg"))
    parser.add_argument("--ffprobe", default=shutil.which("ffprobe"))
    args = parser.parse_args()
    if not args.ffmpeg or not args.ffprobe:
        parser.error("ffmpeg and ffprobe are required")

    source = ROOT / "app/core/media/ffmpeg_builders/base.py"
    spec = importlib.util.spec_from_file_location("smoke_ffmpeg_builder", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    class Builder(module.FFmpegCommandBuilder):
        def build_command(self):
            return self._get_basic_ffmpeg_command()

    cache = ROOT / ".cache"
    cache.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ffmpeg-http-", dir=cache) as temporary:
        directory = Path(temporary)
        sample = directory / "sample.ts"
        output = directory / "recording with spaces.ts"
        run([
            args.ffmpeg, "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=blue:s=160x90:r=25",
            "-t", "30", "-c:v", "mpeg2video", "-f", "mpegts", str(sample),
        ])
        handler = functools.partial(QuietHandler, directory=str(directory))
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/sample.ts"
            command = Builder(record_url=url).build_command()
            command[0] = args.ffmpeg
            command.extend(["-t", "1", "-c:v", "copy", "-f", "mpegts", str(output)])
            run(command)
            result = run([
                args.ffprobe, "-v", "error", "-count_packets", "-select_streams", "v:0",
                "-show_entries", "stream=codec_name,nb_read_packets", "-of", "json", str(output),
            ])
            streams = json.loads(result.stdout)["streams"]
            if not streams or int(streams[0].get("nb_read_packets", 0)) <= 0:
                raise RuntimeError("No video packets were recorded")
            print(json.dumps({"result": "PASS", "bytes": output.stat().st_size, "streams": streams}))
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=5)


if __name__ == "__main__":
    main()
