"""Build a self-contained, isolated Windows test package without modifying source fixes."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.01"
STAGE = ROOT / "build" / "windows-test-1.01" / "source"
DIST = ROOT / "dist" / "windows-test-1.01"
WORK = ROOT / "build" / "windows-test-1.01" / "pyinstaller"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--portable", action="store_true", help="Create portable.flag for executable-local data")
    parser.add_argument("--build-tag", default="windows-test-1.01-r3")
    args = parser.parse_args()
    if not args.build_tag.replace("-", "").replace(".", "").isalnum():
        parser.error("Invalid build tag")
    global STAGE, DIST, WORK
    STAGE = ROOT / "build" / args.build_tag / "source"
    DIST = ROOT / "dist" / args.build_tag
    WORK = ROOT / "build" / args.build_tag / "pyinstaller"
    if STAGE.exists():
        raise SystemExit(f"Staging directory already exists; preserve or inspect it before a new build: {STAGE}")
    STAGE.mkdir(parents=True)
    for directory in ("app", "assets", "config", "locales"):
        shutil.copytree(ROOT / directory, STAGE / directory,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.log"))
    # Never package user settings, accounts, cookies, recordings or authentication data.
    allowed_config = {"default_settings.json", "language.json", "version.json"}
    staged_config = {p.name for p in (STAGE / "config").iterdir()}
    if staged_config != allowed_config:
        raise RuntimeError(f"Unexpected configuration files; refusing to package: {staged_config - allowed_config}")
    for name in ("main.py", "pyproject.toml", "version_info.txt", "LICENSE"):
        shutil.copy2(ROOT / name, STAGE / name)

    paths = STAGE / "app/core/runtime/paths.py"
    text = paths.read_text(encoding="utf-8")
    assert 'APP_NAME = "StreamCap"' in text
    text = text.replace('APP_NAME = "StreamCap"', 'APP_NAME = "StreamCap-Test"', 1)
    old = 'user_data_dir = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / APP_NAME'
    new = 'user_data_dir = Path(os.environ["STREAMCAP_TEST_DATA_DIR"]) if os.environ.get("STREAMCAP_TEST_DATA_DIR") else Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / APP_NAME'
    assert old in text
    paths.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")

    version = STAGE / "config/version.json"
    info = json.loads(version.read_text(encoding="utf-8"))
    info["version_updates"].insert(0, {
        "version": VERSION, "kernel_version": importlib.metadata.version("streamget"),
        "release_date": "2026-12-05",
        "updates": {"zh_CN": ["修复录制、监控、路径、设置与转码问题", "内置运行环境，使用独立测试数据目录"],
                    "en": ["Recording, monitoring, paths, settings and remux fixes", "Bundled runtime and isolated test data"]},
        "announcement": {"zh_CN": [], "en": []},
    })
    version.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    metadata = STAGE / "version_info.txt"
    text = metadata.read_text(encoding="utf-8").replace("(1, 0, 3, 0)", "(1, 1, 0, 0)")
    text = text.replace("'1.0.3'", "'1.01'").replace("'Live Stream Recorder'", "'StreamCap repair test build'")
    metadata.write_text(text, encoding="utf-8", newline="\n")

    # Runtime paths are chosen before app imports, including portable mode.
    hook = STAGE.parent / "runtime_test_paths.py"
    shutil.copy2(ROOT / "tools/windows_test_runtime.py", hook)

    source_files = sorted(p for p in STAGE.rglob("*") if p.is_file())
    manifest = {"version": VERSION, "portable": args.portable, "runtime_hook_sha256": hashlib.sha256(hook.read_bytes()).hexdigest(), "base": subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip(),
                "source_sha256": {str(p.relative_to(STAGE)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files},
                "dependencies": {d.metadata["Name"]: d.version for d in importlib.metadata.distributions()}}
    (STAGE.parent / "build-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.prepare_only:
        print(STAGE)
        return

    spec = importlib.util.spec_from_file_location("upstream_build", ROOT / "scripts/build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.ROOT = STAGE
    module.VENDOR_DIR = ROOT / "vendor"
    command = module.pyinstaller_command(argparse.Namespace(bundle_ffmpeg=True, bundle_node=True, clean=False), "windows")
    command[-1:-1] = ["--distpath", str(DIST), "--workpath", str(WORK), "--specpath", str(STAGE.parent),
                      "--runtime-hook", str(hook), "--collect-all", "flet_video", "--collect-all", "flet_web"]
    env = os.environ.copy()
    env["FLET_VIEW_PATH"] = str(ROOT / "build/flet-runtime-0.85.3")
    env["PYINSTALLER_CONFIG_DIR"] = str(ROOT / ".cache/pyinstaller")
    for key in ("TEMP", "TMP", "TMPDIR"):
        env[key] = str(ROOT / "tmp")
    print("Building", DIST, flush=True)
    subprocess.run(command, cwd=STAGE, env=env, check=True)
    licenses = DIST / "StreamCap/licenses"
    licenses.mkdir(exist_ok=True)
    shutil.copy2(ROOT / "LICENSE", licenses / "StreamCap-Apache-2.0.txt")
    for name in ("FFmpeg-GPL-3.0.txt", "Node-LICENSE.txt"):
        shutil.copy2(ROOT / "dist/windows-test-1.01/StreamCap/licenses" / name, licenses / name)
    if args.portable:
        (DIST / "StreamCap/portable.flag").write_text("StreamCap portable mode: keep this file beside StreamCap.exe.\n", encoding="utf-8")
    print("BUILT", DIST / "StreamCap/StreamCap.exe", flush=True)


if __name__ == "__main__":
    main()
