"""Local FFmpeg segmented TS -> MP4 integration check, with no external network."""

import ast
import asyncio
import importlib.util
import shutil
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]


def main():
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("ffmpeg and ffprobe are required on PATH")
    source = ROOT / "app/core/media/postprocess.py"
    spec = importlib.util.spec_from_file_location("postprocess_smoke", source)
    post = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(post)
    stream_source = ROOT / "app/core/recording/stream_manager.py"
    tree = ast.parse(stream_source.read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "LiveStreamRecorder")
    cls.body = [node for node in cls.body if getattr(node, "name", None) == "_do_converts_mp4"]
    logger = SimpleNamespace(info=lambda *a: None, error=lambda *a: print("ERROR:", *a))
    namespace = {"asyncio": asyncio, "os": __import__("os"), "shutil": shutil, "subprocess": subprocess, "logger": logger}
    exec(compile(ast.Module(body=[cls], type_ignores=[]), str(stream_source), "exec"), namespace)
    recorder = namespace["LiveStreamRecorder"]()
    recorder.subprocess_start_info = None
    recorder.services = SimpleNamespace(process_manager=SimpleNamespace(add_process=lambda process: None))
    cache = ROOT / ".cache"
    cache.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="postprocess-", dir=cache) as temporary:
        directory = Path(temporary)
        pattern = str(directory / "recording with spaces_%03d.ts")
        subprocess.run([
            ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=blue:s=160x90:r=25",
            "-t", "3", "-c:v", "libx264", "-g", "25", "-sc_threshold", "0",
            "-f", "segment", "-segment_time", "1", "-reset_timestamps", "1", pattern,
        ], check=True, capture_output=True, timeout=45)
        unrelated = directory / "recording with spaces_other_000.ts"
        unrelated.write_bytes(b"must not be converted")
        segments = post.recording_segments(pattern)
        if len(segments) < 3:
            raise RuntimeError(f"Expected at least 3 TS segments, got {segments}")

        async def convert_all():
            for filename in segments:
                await recorder._do_converts_mp4(filename, is_original_delete=False)

        asyncio.run(asyncio.wait_for(convert_all(), timeout=45))
        for filename in segments:
            output = Path(filename).with_suffix(".mp4")
            subprocess.run([
                ffprobe, "-v", "error", "-show_entries", "stream=codec_name", "-of", "json", str(output),
            ], check=True, capture_output=True, timeout=15)
            if output.stat().st_size == 0:
                raise RuntimeError(f"Empty MP4: {output}")
        assert unrelated.read_bytes() == b"must not be converted"
        assert not unrelated.with_suffix(".mp4").exists()
        print(f"PASS: {len(segments)} TS segments converted via production method; unrelated recording untouched")


if __name__ == "__main__":
    main()
