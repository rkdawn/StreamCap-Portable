"""PyInstaller runtime hook: isolate test data and support directory-local portable mode."""
import os
from pathlib import Path
import sys
import tempfile


def configure_runtime(executable=None, environ=None):
    env = os.environ if environ is None else environ
    directory = Path(executable or sys.executable).resolve().parent
    portable = (directory / "portable.flag").is_file()
    if portable:
        root = directory / "data"
        # Use the tools shipped in this folder, not an unrelated system version.
        bins = [directory / "_internal" / name for name in ("ffmpeg", "node")
                if (directory / "_internal" / name / f"{name}.exe").is_file()]
        if bins:
            env["PATH"] = os.pathsep.join([*(str(p) for p in bins), env.get("PATH", "")])
    else:
        root = Path(env.get("STREAMCAP_TEST_DATA_DIR") or
                    (Path(env.get("APPDATA", Path.home() / "AppData/Roaming")) / "StreamCap-Test"))
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    env["STREAMCAP_TEST_DATA_DIR"] = str(root)
    temporary = root / "tmp"
    temporary.mkdir(exist_ok=True)
    for key in ("TEMP", "TMP", "TMPDIR"):
        env[key] = str(temporary)
    tempfile.tempdir = str(temporary)
    return root


if __name__ == "__main__":
    configure_runtime()
