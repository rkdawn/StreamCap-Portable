"""Local-only integration checks: remux collision, ntfy JSON routing, rollback chain.

The ntfy transport uses urllib against a contract-test server on 127.0.0.1;
this is not a real ntfy installation or the optional production httpx transport.
"""

import ast
import asyncio
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import tempfile
import threading
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]


def methods(path, class_name, selected, namespace):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    cls.body = [node for node in cls.body if getattr(node, "name", None) in selected]
    exec(compile(ast.Module(body=[cls], type_ignores=[]), str(path), "exec"), namespace)
    return namespace[class_name]


def check_remux(directory):
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("ffmpeg and ffprobe are required")
    source = directory / "collision with spaces.ts"
    subprocess.run([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-n", "-f", "lavfi", "-i",
        "color=c=blue:s=160x90:r=25", "-t", "1", "-c:v", "libx264", "-f", "mpegts", str(source),
    ], check=True, capture_output=True, timeout=30)
    original = source.read_bytes()
    errors = []
    logger = SimpleNamespace(info=lambda *args: None, error=lambda *args: errors.append(args))
    cls = methods(
        ROOT / "app/core/recording/stream_manager.py", "LiveStreamRecorder", {"_do_converts_mp4"},
        {"asyncio": asyncio, "os": os, "shutil": shutil, "subprocess": subprocess, "logger": logger},
    )
    recorder = cls()
    recorder.subprocess_start_info = None
    recorder.services = SimpleNamespace(process_manager=SimpleNamespace(add_process=lambda process: None))
    asyncio.run(asyncio.wait_for(recorder._do_converts_mp4(str(source), False), timeout=15))
    if errors:
        raise RuntimeError(f"Initial remux failed: {errors}")
    output = source.with_suffix(".mp4")
    subprocess.run([ffprobe, "-v", "error", "-show_streams", str(output)],
                   check=True, capture_output=True, timeout=15)
    output_before = output.read_bytes()
    # Reintroduce our generated TS beside the existing MP4 to exercise a collision.
    source.write_bytes(original)
    asyncio.run(asyncio.wait_for(recorder._do_converts_mp4(str(source), True), timeout=10))
    assert errors, "An existing output must be refused, not overwritten"
    assert source.read_bytes() == original, "A failed remux must preserve its source"
    assert output.read_bytes() == output_before, "Existing MP4 was overwritten"
    print("PASS: real remux succeeds; existing MP4 collision exits without a prompt or losing either file")


def check_ntfy():
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append((self.path, payload))
            if self.path != "/service/" or payload.get("topic") != "live":
                self.send_error(400)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"id":"local-contract-success"}')

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        cls = methods(
            ROOT / "app/messages/notification_service.py", "NotificationService", {"send_to_ntfy"},
            {"Any": object, "logger": SimpleNamespace(info=lambda *args: None)},
        )
        notifier = cls()

        async def post(url, data):
            def request():
                req = urllib.request.Request(url, data=json.dumps(data).encode(),
                                             headers={"Content-Type": "application/json"})
                # Do not use machine-wide proxies for this loopback-only test.
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5) as response:
                    return json.load(response)
            return await asyncio.to_thread(request)

        notifier._async_post = post
        endpoint = f"http://127.0.0.1:{server.server_port}/service/live"
        result = asyncio.run(notifier.send_to_ntfy(endpoint, "Local title", "Local body"))
        assert result == {"success": [endpoint], "error": []}
        assert received[0][1]["message"] == "Local body"
        assert received[0][1]["title"] == "Local title"
        print("PASS: production ntfy JSON routing matches loopback API contract (not a real ntfy server)")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def check_rollback(directory):
    spec = importlib.util.spec_from_file_location("rollback_audit_smoke", ROOT / "tools/rollback_issue_fixes.py")
    rollback = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rollback)
    checkpoints = [ROOT / "archive/issue-audit-20261205-checkpoint",
                   ROOT / "archive/issue-fixes-20261205-checkpoint"]
    fixture = directory / "rollback-fixture"
    fixture.mkdir()
    # Copy current targets, never run an apply against the actual worktree.
    for checkpoint in checkpoints:
        manifest = json.loads((checkpoint / "checkpoint.json").read_text(encoding="utf-8"))
        for relative in manifest["before"]:
            source = ROOT / relative
            if source.exists():
                target = fixture / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(source.read_bytes())
    for index, checkpoint in enumerate(checkpoints):
        copy = fixture / "archive" / f"checkpoint-{index}"
        copy.mkdir(parents=True)
        for name in ("checkpoint.json", "before.zip"):
            shutil.copy2(checkpoint / name, copy / name)
        with contextlib.redirect_stdout(io.StringIO()):
            rollback.rollback(fixture, copy, apply=True)
        manifest = json.loads((copy / "checkpoint.json").read_text(encoding="utf-8"))
        for relative, expected in manifest["before"].items():
            target = fixture / relative
            actual = hashlib.sha256(target.read_bytes()).hexdigest() if target.exists() else None
            assert actual == expected, relative
        with zipfile.ZipFile(next(copy.glob("rollback-rescue-*/pre-rollback.zip"))) as archive:
            assert archive.testzip() is None
    print("PASS: actual two-layer rollback rehearsal restores the prior batch, then the earlier stability state")


def main():
    cache = ROOT / ".cache"
    cache.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="issue-audit-", dir=cache) as temporary:
        directory = Path(temporary)
        check_remux(directory)
        check_ntfy()
        check_rollback(directory)


if __name__ == "__main__":
    main()
