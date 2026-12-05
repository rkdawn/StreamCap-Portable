"""Exercise packaged desktop resize, restart and maximize without a global runtime."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import subprocess
import time

import win32api
import win32con
import win32gui
import win32process
from PIL import Image
from pywinauto import Desktop
import win32ui


def screenshot(hwnd, path):
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    dc = win32gui.GetWindowDC(hwnd)
    source = win32ui.CreateDCFromHandle(dc)
    dest = source.CreateCompatibleDC()
    bitmap = win32ui.CreateBitmap()
    bitmap.CreateCompatibleBitmap(source, right-left, bottom-top)
    dest.SelectObject(bitmap)
    try:
        result = ctypes.windll.user32.PrintWindow(hwnd, dest.GetSafeHdc(), 2)
        info = bitmap.GetInfo()
        Image.frombuffer("RGB", (info["bmWidth"], info["bmHeight"]), bitmap.GetBitmapBits(True), "raw", "BGRX", 0, 1).save(path)
        if not result:
            raise RuntimeError("PrintWindow failed")
    finally:
        win32gui.DeleteObject(bitmap.GetHandle())
        dest.DeleteDC()
        source.DeleteDC()
        win32gui.ReleaseDC(hwnd, dc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--portable", action="store_true", help="Verify directory-local data without an environment override")
    parser.add_argument("--ffmpeg-dir", type=Path, help="Supply FFmpeg for a noFF package test")
    parser.add_argument("--expected-initial-size", type=int, nargs=2, metavar=("WIDTH", "HEIGHT"), help="Check persisted dimensions on the first launch, e.g. after relocation")
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    args.data_dir.mkdir(parents=True, exist_ok=True)
    exe = args.executable.resolve()
    env = os.environ.copy()
    if args.portable:
        assert (exe.parent / "portable.flag").is_file()
        assert args.data_dir.resolve() == exe.parent / "data"
        env.pop("STREAMCAP_TEST_DATA_DIR", None)
        env["APPDATA"] = str((args.output_dir / "roaming-sentinel").resolve())
    else:
        env["STREAMCAP_TEST_DATA_DIR"] = str(args.data_dir.resolve())
    env["PATH"] = os.environ["SystemRoot"] + ";" + os.environ["SystemRoot"] + "/System32"
    if args.ffmpeg_dir:
        env["PATH"] = str(args.ffmpeg_dir.resolve()) + ";" + env["PATH"]
    env.pop("FLET_VIEW_PATH", None)
    env.pop("PLATFORM", None)
    temporary = args.data_dir / "tmp"
    temporary.mkdir(exist_ok=True)
    for key in ("TEMP", "TMP", "TMPDIR"):
        env[key] = str(temporary.resolve())
    processes = []

    def launch(index):
        with (args.output_dir / f"stderr-{index}.txt").open("wb") as stderr, (args.output_dir / f"stdout-{index}.txt").open("wb") as stdout:
            process = subprocess.Popen([str(exe)], cwd=args.output_dir.resolve(), env=env, stdout=stdout, stderr=stderr)
        processes.append(process)
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"Exited early: {process.returncode}")
            found = []
            def enum(hwnd, _):
                if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd) == "StreamCap":
                    pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                    handle = win32api.OpenProcess(0x1000, False, pid)
                    try:
                        query = ctypes.windll.kernel32.QueryFullProcessImageNameW
                        query.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_ulong)]
                        buffer = ctypes.create_unicode_buffer(32768)
                        size = ctypes.c_ulong(len(buffer))
                        if query(int(handle), 0, buffer, ctypes.byref(size)) and Path(buffer.value).is_relative_to(exe.parent):
                            found.append(hwnd)
                    finally:
                        handle.Close()
            win32gui.EnumWindows(enum, None)
            if found:
                # A native frame can precede Flet's route/UI initialization.
                # Wait for the actual homepage instead of resizing a startup frame.
                hwnd = found[0]
                wrapper = Desktop(backend="uia").window(handle=hwnd)
                while time.monotonic() < deadline:
                    texts = [control.window_text() for control in wrapper.descendants()]
                    if any("1.01" in text for text in texts) and any("开始录制" in text for text in texts):
                        wrapper.set_focus()
                        time.sleep(2)
                        return process, hwnd
                    if process.poll() is not None:
                        raise RuntimeError(f"Exited before UI initialization: {process.returncode}")
                    time.sleep(0.2)
                raise RuntimeError("Native frame appeared but homepage did not initialize")
            time.sleep(0.2)
        raise RuntimeError("No visible packaged window")

    def config():
        return json.loads((args.data_dir / "config/user_settings.json").read_text(encoding="utf-8"))

    def exit_app(process, hwnd, index):
        win32gui.PostMessage(hwnd, win32con.WM_SYSCOMMAND, win32con.SC_CLOSE, 0)
        time.sleep(1)
        screenshot(hwnd, args.output_dir / f"close-{index}.png")
        wrapper = Desktop(backend="uia").window(handle=hwnd)
        controls = wrapper.descendants()
        (args.output_dir / f"controls-{index}.json").write_text(json.dumps([{"text": c.window_text(), "type": c.element_info.control_type} for c in controls], ensure_ascii=False, indent=2), encoding="utf-8")
        buttons = [c for c in controls if c.window_text() in ("退出程序", "Exit Program", "退出", "Exit") and c.element_info.control_type == "Button"]
        if len(buttons) != 1:
            raise RuntimeError(f"Cannot identify exit confirmation button: {len(buttons)}")
        buttons[0].invoke()
        process.wait(timeout=20)
        if process.returncode:
            raise RuntimeError(f"Close returned {process.returncode}")

    try:
        process, hwnd = launch(1)
        screenshot(hwnd, args.output_dir / "startup.png")
        dpi = ctypes.windll.user32.GetDpiForWindow(hwnd)
        scale = dpi / 96
        target_width, target_height = round(1080 * scale), round(720 * scale)
        initial_bounds = win32gui.GetWindowRect(hwnd)
        if args.expected_initial_size:
            expected_width, expected_height = (round(value * scale) for value in args.expected_initial_size)
            assert not ctypes.windll.user32.IsZoomed(hwnd)
            assert abs(initial_bounds[2] - initial_bounds[0] - expected_width) <= 3, initial_bounds
            assert abs(initial_bounds[3] - initial_bounds[1] - expected_height) <= 3, initial_bounds
        win32gui.SetWindowPos(hwnd, None, 0, 0, target_width, target_height, win32con.SWP_NOMOVE | win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)
        # Native resize-complete event, just as Windows sends after a border drag.
        win32gui.PostMessage(hwnd, win32con.WM_EXITSIZEMOVE, 0, 0)
        time.sleep(3)
        screenshot(hwnd, args.output_dir / "resized.png")
        first = config()
        assert (first.get("window_width"), first.get("window_height")) == (1080, 720), {"saved_size": [first.get("window_width"), first.get("window_height")], "native_bounds": win32gui.GetWindowRect(hwnd), "dpi": dpi}
        exit_app(process, hwnd, 1)
        saved = config()
        assert (saved.get("window_width"), saved.get("window_height")) == (1080, 720), saved
        process, hwnd = launch(2)
        bounds = win32gui.GetWindowRect(hwnd)
        screenshot(hwnd, args.output_dir / "restarted.png")
        assert not ctypes.windll.user32.IsZoomed(hwnd)
        assert abs((bounds[2]-bounds[0]) - target_width) <= 3, bounds
        assert abs((bounds[3]-bounds[1]) - target_height) <= 3, bounds
        win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
        time.sleep(2)
        exit_app(process, hwnd, 2)
        after_max = config()
        assert (saved["window_width"], saved["window_height"]) == (after_max["window_width"], after_max["window_height"])
        process, hwnd = launch(3)
        screenshot(hwnd, args.output_dir / "after-maximize-restart.png")
        assert not ctypes.windll.user32.IsZoomed(hwnd)
        bounds3 = win32gui.GetWindowRect(hwnd)
        assert abs((bounds3[2]-bounds3[0])-target_width) <= 3, bounds3
        assert abs((bounds3[3]-bounds3[1])-target_height) <= 3, bounds3
        exit_app(process, hwnd, 3)
        if args.portable:
            assert not (Path(env["APPDATA"]) / "StreamCap-Test").exists(), "Portable app wrote data to roaming directory"
            assert (args.data_dir / "logs").is_dir()
        result = {"result": "PASS", "portable": args.portable, "data_dir": str(args.data_dir.resolve()), "dpi": dpi, "initial_bounds": initial_bounds, "saved_size": [saved["window_width"], saved["window_height"]], "restarted_bounds": bounds, "after_maximize_bounds": bounds3, "executable": str(exe)}
        (args.output_dir / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result))
    finally:
        # Only stop the launchers this test itself created if an assertion fails.
        for process in processes:
            if process.poll() is None:
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)


if __name__ == "__main__":
    main()
