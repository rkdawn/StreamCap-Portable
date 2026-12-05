import ast
import asyncio
import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "app/core/media/postprocess.py"
SPEC = importlib.util.spec_from_file_location("postprocess_under_test", SOURCE)
POST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(POST)
CACHE = ROOT / ".cache"
CACHE.mkdir(exist_ok=True)


def production_methods(path, class_name, method_names, namespace):
    """Execute selected real methods without importing GUI/network dependencies."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    cls = next(item for item in tree.body if isinstance(item, ast.ClassDef) and item.name == class_name)
    cls.body = [item for item in cls.body if getattr(item, "name", None) in method_names]
    module = ast.Module(body=[cls], type_ignores=[])
    exec(compile(module, str(path), "exec"), namespace)
    return namespace[class_name]


class PostprocessTests(unittest.TestCase):
    def test_quoted_command_and_python_arguments_remain_single_fields(self):
        command = '"C:/Program Files/Python/python.exe" "D:/my scripts/notify.py" --fixed "two words"'
        argv = POST.build_script_argv(command, '主播 A "quoted"', 'D:/video files/a & b.ts', "ts", True, False)
        self.assertEqual(argv[:4], ["C:/Program Files/Python/python.exe", "D:/my scripts/notify.py", "--fixed", "two words"])
        self.assertEqual(argv[4:], [
            "--record_name", '主播 A "quoted"', "--save_file_path", "D:/video files/a & b.ts",
            "--save_type", "ts", "--split_video_by_time", "True", "--converts_to_mp4", "False",
        ])

    def test_non_python_script_retains_five_positional_arguments_and_full_name(self):
        argv = POST.build_script_argv('"D:/python scripts/notify.exe"', "主播 First Last", "D:/a b.ts", "ts", False, True)
        self.assertEqual(argv[1:], [
            "主播 First Last", "D:/a b.ts", "ts", "split_video_by_time: False", "converts_to_mp4: True",
        ])

    def test_empty_command_is_rejected(self):
        with self.assertRaises(ValueError):
            POST.split_script_command("  ")

    @unittest.skipUnless(os.name == "nt", "Windows quoting rules")
    def test_windows_backslashes_are_preserved(self):
        command = r'"C:\Program Files\Python\python.exe" "D:\my scripts\notify.py"'
        self.assertEqual(POST.split_script_command(command), [
            r"C:\Program Files\Python\python.exe", r"D:\my scripts\notify.py",
        ])

    @unittest.skipIf(os.name == "nt", "POSIX quoting rules")
    def test_posix_single_quotes(self):
        self.assertEqual(POST.split_script_command("python3 '/my scripts/a.py'"), ["python3", "/my scripts/a.py"])

    def test_segment_selection_is_exact_and_numerically_sorted(self):
        with tempfile.TemporaryDirectory(dir=CACHE) as temporary:
            directory = Path(temporary)
            for name in (
                "room_[A]_000.ts", "room_[A]_002.ts", "room_[A]_999.ts", "room_[A]_1000.ts",
                "other_room_[A]_000.ts", "room_[A]_000.mp4", "room_[A]_000.ts.bak", "room_[A]_x.ts",
                "room_[A]_other_000.ts", "room_[A]_1.ts",
            ):
                (directory / name).write_bytes(b"test")
            (directory / "room_[A]_003.ts").mkdir()
            selected = POST.recording_segments(str(directory / "room_[A]_%03d.ts"))
            self.assertEqual([Path(p).name for p in selected], [
                "room_[A]_000.ts", "room_[A]_002.ts", "room_[A]_999.ts", "room_[A]_1000.ts",
            ])

    def test_unsegmented_file_is_not_enumerated(self):
        self.assertEqual(POST.recording_segments("not-a-segmented-file.ts"), [])

    def test_actual_script_execution_preserves_unicode_spaces_and_quotes(self):
        logger = types.SimpleNamespace(info=lambda *a: None, error=lambda *a: self.fail(str(a)))
        cls = production_methods(
            ROOT / "app/core/recording/stream_manager.py", "LiveStreamRecorder", {"run_script_async"},
            {"asyncio": asyncio, "logger": logger, "split_script_command": POST.split_script_command},
        )
        recorder = cls()
        recorder.subprocess_start_info = None
        with tempfile.TemporaryDirectory(dir=CACHE) as temporary:
            directory = Path(temporary)
            script = directory / "notify with spaces.py"
            output = directory / "arguments.json"
            script.write_text(
                "import json, sys\nfrom pathlib import Path\n"
                "Path(sys.argv[1]).write_text(json.dumps(sys.argv[2:], ensure_ascii=False), encoding='utf-8')\n",
                encoding="utf-8",
            )
            command = f'"{sys.executable}" -I "{script}" "{output}"'
            args = POST.build_script_argv(command, '主播 A "quoted"', 'D:/a & b/录制.ts', "ts", True, False)
            asyncio.run(recorder.run_script_async(args))
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")), args[-10:])

    def test_storage_content_and_list_are_both_expanded(self):
        class Control:
            def __init__(self, *args, **kwargs):
                self.__dict__.update(kwargs)
                self.controls = kwargs.get("controls", [])

        ft = types.SimpleNamespace(Text=Control, ListView=Control, Column=Control, Colors=types.SimpleNamespace(GREY_600="grey"))
        cls = production_methods(
            ROOT / "app/ui/views/storage_view.py", "StoragePage", {"setup_ui"},
            {"BasePage": object, "ft": ft},
        )
        page = cls()
        page._ = {"storage_path": "Storage"}
        page.current_path = "D:/recordings"
        page.app = types.SimpleNamespace(content_area=types.SimpleNamespace(controls=[], update=lambda: None))
        page.setup_ui()
        self.assertTrue(page.content.expand)
        self.assertTrue(page.file_list.expand)
        self.assertEqual(page.app.content_area.controls, [page.content])

    def test_segmented_ffmpeg_finish_schedules_every_matching_segment(self):
        from unittest.mock import MagicMock

        async def scenario(directory):
            scheduled = []
            pattern = str(directory / "session_%03d.ts")
            for name in ("session_000.ts", "session_001.ts", "session_other_000.ts"):
                (directory / name).write_bytes(b"test")
            logger = MagicMock()
            status = types.SimpleNamespace(RECORDING="recording", NOT_RECORDING_SPACE="no_space")
            cls = production_methods(
                ROOT / "app/core/recording/stream_manager.py", "LiveStreamRecorder", {"start_ffmpeg"},
                {"asyncio": asyncio, "os": os, "time": __import__("time"), "logger": logger,
                 "RecordingStatus": status, "recording_segments": POST.recording_segments},
            )
            recorder = cls()
            recorder.recording = types.SimpleNamespace(rec_id="test", is_recording=True, force_stop=False, manually_stopped=False)
            recorder.subprocess_start_info = None
            recorder.services = types.SimpleNamespace(
                recording_enabled=True, process_manager=MagicMock(), run_coro=lambda coro: scheduled.append(coro),
            )
            recorder._capture_stream_tail = AsyncMock(return_value=b"")
            recorder.remove_active_recorder = AsyncMock()
            recorder._handle_recording_finished = AsyncMock()
            recorder.recheck_live_status = AsyncMock()
            recorder.converts_mp4 = AsyncMock()
            recorder._handle_recording_error = MagicMock()
            recorder._ = {"no_ffmpeg_tip": "missing", "record_stream_error": "error"}
            recorder.user_config = {"convert_to_mp4": True, "delete_original": False}
            recorder.save_format = "ts"
            recorder.segment_record = True
            process = types.SimpleNamespace(returncode=0, stderr=None, wait=AsyncMock())
            with patch.object(asyncio, "create_subprocess_exec", AsyncMock(return_value=process)):
                result = await recorder.start_ffmpeg("name", "url", "stream", ["ffmpeg", pattern], "ts")
            for coro in scheduled:
                await coro
            self.assertTrue(result)
            self.assertEqual([call.args for call in recorder.converts_mp4.call_args_list], [
                (str(directory / "session_000.ts"), False), (str(directory / "session_001.ts"), False),
            ])
            recorder._handle_recording_error.assert_not_called()

        with tempfile.TemporaryDirectory(dir=CACHE) as temporary:
            asyncio.run(scenario(Path(temporary)))


class RollbackTests(unittest.TestCase):
    def test_rollback_preview_conflict_detection_and_full_restoration(self):
        import contextlib
        import hashlib
        import io
        import zipfile

        spec = importlib.util.spec_from_file_location("rollback_test_module", ROOT / "tools/rollback_issue_fixes.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory(dir=CACHE) as temporary:
            root = Path(temporary)
            checkpoint = root / "archive"
            checkpoint.mkdir()
            original = b"previous stability fixes\n"
            modified = b"previous stability fixes and new issue fixes\n"
            added = b"new helper\n"
            digest = lambda data: hashlib.sha256(data).hexdigest()
            manifest = {
                "before": {"existing.py": digest(original), "added.py": None},
                "after": {"existing.py": digest(modified), "added.py": digest(added)},
            }
            (checkpoint / "checkpoint.json").write_text(json.dumps(manifest), encoding="utf-8")
            with zipfile.ZipFile(checkpoint / "before.zip", "w") as archive:
                archive.writestr("existing.py", original)
            (root / "existing.py").write_bytes(modified)
            (root / "added.py").write_bytes(added)
            with contextlib.redirect_stdout(io.StringIO()):
                module.rollback(root, checkpoint)
            self.assertEqual((root / "existing.py").read_bytes(), modified)
            (root / "added.py").write_bytes(b"later user edit")
            with self.assertRaises(RuntimeError):
                module.rollback(root, checkpoint, apply=True)
            self.assertEqual((root / "existing.py").read_bytes(), modified)
            (root / "added.py").write_bytes(added)
            with contextlib.redirect_stdout(io.StringIO()):
                module.rollback(root, checkpoint, apply=True)
                module.rollback(root, checkpoint, apply=True)
            self.assertEqual((root / "existing.py").read_bytes(), original)
            self.assertFalse((root / "added.py").exists())
            rescues = list(checkpoint.glob("rollback-rescue-*/pre-rollback.zip"))
            self.assertEqual(len(rescues), 1)
            with zipfile.ZipFile(rescues[0]) as archive:
                self.assertEqual(archive.read("existing.py"), modified)
                self.assertEqual(archive.read("added.py"), added)


if __name__ == "__main__":
    unittest.main()
