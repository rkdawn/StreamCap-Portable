"""Launch the packaged app with isolated data and capture its real native window."""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["STREAMCAP_TEST_DATA_DIR"] = str(args.data_dir.resolve())
    # Prove this executable does not rely on global Python, Node or FFmpeg.
    env["PATH"] = os.path.join(os.environ["SystemRoot"], "System32") + ";" + os.environ["SystemRoot"]
    env.pop("PLATFORM", None)
    env.pop("FLET_VIEW_PATH", None)
    for key in ("TEMP", "TMP", "TMPDIR"):
        temporary = args.data_dir / "tmp"
        temporary.mkdir(parents=True, exist_ok=True)
        env[key] = str(temporary.resolve())
    with (args.output_dir / "desktop-stdout.txt").open("wb") as stdout, (args.output_dir / "desktop-stderr.txt").open("wb") as stderr:
        process = subprocess.Popen([str(args.executable.resolve())], cwd=args.executable.parent,
                                   env=env, stdout=stdout, stderr=stderr)
    (args.output_dir / "desktop-process.json").write_text(json.dumps({"pid": process.pid, "executable": str(args.executable.resolve()), "data_dir": str(args.data_dir.resolve())}), encoding="utf-8")
    user32 = ctypes.windll.user32
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    found = []

    def enum(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        title = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, title, len(title))
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, len(cls))
        if title.value == "StreamCap" and "FLUTTER" in cls.value.upper():
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            found.append({"hwnd": int(hwnd), "pid": pid.value, "title": title.value, "class": cls.value})
        return True

    callback = callback_type(enum)
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Packaged app exited early: {process.returncode}")
        found.clear()
        user32.EnumWindows(callback, 0)
        if found:
            break
        time.sleep(0.25)
    if not found:
        raise RuntimeError("No visible StreamCap Flutter window within 45 seconds")
    window = found[-1]
    (args.output_dir / "desktop-window.json").write_text(json.dumps(window), encoding="utf-8")
    # Let the first Flutter frame paint, then capture in background without moving focus.
    time.sleep(2)
    hwnd = window["hwnd"]
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    width, height = rect.right - rect.left, rect.bottom - rect.top
    from PIL import Image
    import win32gui
    import win32ui
    dc = win32gui.GetWindowDC(hwnd)
    source = win32ui.CreateDCFromHandle(dc)
    dest = source.CreateCompatibleDC()
    bitmap = win32ui.CreateBitmap()
    bitmap.CreateCompatibleBitmap(source, width, height)
    dest.SelectObject(bitmap)
    try:
        result = user32.PrintWindow(hwnd, dest.GetSafeHdc(), 2)
        info = bitmap.GetInfo()
        image = Image.frombuffer("RGB", (info["bmWidth"], info["bmHeight"]), bitmap.GetBitmapBits(True), "raw", "BGRX", 0, 1)
        screenshot = args.output_dir / "desktop-startup.png"
        image.save(screenshot)
        print(json.dumps({"launcher_pid": process.pid, "window": window, "print_window": result,
                          "screenshot": str(screenshot), "size": [width, height]}))
    finally:
        win32gui.DeleteObject(bitmap.GetHandle())
        dest.DeleteDC()
        source.DeleteDC()
        win32gui.ReleaseDC(hwnd, dc)


if __name__ == "__main__":
    main()
