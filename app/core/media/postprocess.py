"""Path-safe helpers for recording post-processing (no shell execution)."""

import os
import re
import shlex
from pathlib import Path


def split_script_command(command: str) -> list[str]:
    """Parse the configured command with the host platform's quoting rules."""
    command = command.strip()
    if not command:
        raise ValueError("Custom script command is empty")
    if os.name != "nt":
        return shlex.split(command)

    import ctypes
    from ctypes import wintypes

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32.CommandLineToArgvW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    shell32.CommandLineToArgvW.restype = ctypes.POINTER(wintypes.LPWSTR)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    count = ctypes.c_int()
    argv = shell32.CommandLineToArgvW(command, ctypes.byref(count))
    if not argv:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return [argv[index] for index in range(count.value)]
    finally:
        kernel32.LocalFree(ctypes.cast(argv, ctypes.c_void_p))


def build_script_argv(
    command: str,
    record_name: str,
    save_file_path: str,
    save_type: str,
    split_video_by_time: bool,
    converts_to_mp4: bool,
) -> list[str]:
    argv = split_script_command(command)
    executable = Path(argv[0]).name.lower()
    if re.fullmatch(r"python(?:w|\d+(?:\.\d+)*)?(?:\.exe)?", executable):
        argv.extend([
            "--record_name", record_name,
            "--save_file_path", save_file_path,
            "--save_type", save_type,
            "--split_video_by_time", str(split_video_by_time),
            "--converts_to_mp4", str(converts_to_mp4),
        ])
    else:
        # Preserve the existing five positional fields, without truncating names.
        argv.extend([
            record_name, save_file_path, save_type,
            f"split_video_by_time: {split_video_by_time}",
            f"converts_to_mp4: {converts_to_mp4}",
        ])
    return argv


def recording_segments(save_pattern: str) -> list[str]:
    """Select only numbered files belonging to this FFmpeg segment pattern."""
    path = Path(save_pattern)
    parts = re.split(r"(%0?\d*d)", path.name)
    if len(parts) != 3:
        return []
    prefix, token, suffix = parts
    width_text = token[1:-1]
    width = int(width_text or "0")
    # FFmpeg's printf width is a minimum, not a maximum (1000 follows 999).
    expression = re.compile(re.escape(prefix) + rf"([0-9]{{{max(1, width)},}})" + re.escape(suffix))
    matches = []
    for entry in path.parent.iterdir():
        match = expression.fullmatch(entry.name)
        if match and entry.is_file():
            matches.append((int(match.group(1)), entry.name, str(entry)))
    return [filename for _, _, filename in sorted(matches)]
