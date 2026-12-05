"""Trace real Flet window events against an isolated staged test build."""
import ctypes
import os
from pathlib import Path
import runpy
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / 'build/windows-test-1.01-r2/source'
DATA = ROOT / 'tmp/window-event-diagnostic'


def child():
    sys.path.insert(0, str(STAGE))
    import flet as ft
    original_run = ft.run

    def traced_run(*, main, **kwargs):
        async def traced_main(page):
            await main(page)
            original_event = page.window.on_event

            async def trace(e):
                w = page.window
                print('TRACE', e.type, w.width, w.height, w.maximized, w.minimized, page.width, page.height, flush=True)
                await original_event(e)
            page.window.on_event = trace
            page.update()
        return original_run(main=traced_main, **kwargs)
    ft.run = traced_run
    sys.argv = [str(STAGE / 'main.py')]
    runpy.run_path(str(STAGE / 'main.py'), run_name='__main__')


def parent():
    import win32api
    import win32con
    import win32gui
    import win32process
    from pywinauto import Desktop
    DATA.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env['STREAMCAP_TEST_DATA_DIR'] = str(DATA / 'data')
    env['FLET_VIEW_PATH'] = str(ROOT / 'build/flet-runtime-0.85.3/flet')
    output = DATA / 'events.txt'
    with output.open('wb') as stream:
        proc = subprocess.Popen([sys.executable, '-I', __file__, '--child'], env=env, stdout=stream, stderr=stream, cwd=ROOT)
    try:
        deadline = time.monotonic() + 45
        hwnd = None
        while time.monotonic() < deadline:
            found = []
            def enum(handle, _):
                if win32gui.IsWindowVisible(handle) and win32gui.GetWindowText(handle) == 'StreamCap':
                    pid = win32process.GetWindowThreadProcessId(handle)[1]
                    process_handle = win32api.OpenProcess(0x1000, False, pid)
                    try:
                        query = ctypes.windll.kernel32.QueryFullProcessImageNameW
                        query.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_ulong)]
                        buffer = ctypes.create_unicode_buffer(32768)
                        size = ctypes.c_ulong(len(buffer))
                        if query(int(process_handle), 0, buffer, ctypes.byref(size)) and Path(buffer.value).resolve() == (Path(env['FLET_VIEW_PATH']) / 'flet.exe').resolve():
                            found.append(handle)
                    finally:
                        process_handle.Close()
            win32gui.EnumWindows(enum, None)
            if found:
                hwnd = found[-1]
                break
            if proc.poll() is not None:
                raise RuntimeError('App exited early')
            time.sleep(.2)
        if hwnd is None:
            raise RuntimeError('No window')
        time.sleep(3)
        dpi = ctypes.windll.user32.GetDpiForWindow(hwnd)
        print('DPI', dpi, 'BEFORE', win32gui.GetWindowRect(hwnd))
        win32gui.SetWindowPos(hwnd, None, 0, 0, round(1080*dpi/96), round(720*dpi/96), win32con.SWP_NOMOVE | win32con.SWP_NOZORDER)
        win32gui.PostMessage(hwnd, win32con.WM_EXITSIZEMOVE, 0, 0)
        time.sleep(3)
        print('AFTER', win32gui.GetWindowRect(hwnd))
        win32gui.PostMessage(hwnd, win32con.WM_SYSCOMMAND, win32con.SC_CLOSE, 0)
        time.sleep(1)
        controls = Desktop(backend='uia').window(handle=hwnd).descendants()
        buttons = [c for c in controls if c.element_info.control_type == 'Button' and c.window_text() in ('退出程序', 'Exit Program', '退出', 'Exit')]
        if len(buttons) != 1:
            raise RuntimeError('No unique exit button')
        buttons[0].invoke()
        proc.wait(timeout=20)
    finally:
        if proc.poll() is None:
            subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], capture_output=True)
        text = output.read_text(encoding='utf-8', errors='replace')
        for line in text.splitlines():
            if 'TRACE' in line or 'Error' in line or 'Exception' in line:
                print(line)


if __name__ == '__main__':
    child() if '--child' in sys.argv else parent()
