"""Source-backed regressions for the second, independently reversible issue audit."""

import ast
import asyncio
import importlib.util
import json
import ntpath
import os
import shutil
import tempfile
import time
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from test_issue_fixes import production_methods
import test_record_manager_regressions as manager_regressions


ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".cache"


def status_types():
    spec = importlib.util.spec_from_file_location("audit_status", ROOT / "app/models/recording/recording_status_model.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.RecordingStatus, module.CardStateType


def state_classes():
    status, state = status_types()
    namespace = {"Recording": object, "RecordingStatus": status, "CardStateType": state,
                 "ft": MagicMock()}
    cls = production_methods(
        ROOT / "app/ui/components/state/recording_card_state.py", "RecordingCardState",
        {"get_card_state"}, namespace,
    )
    cls.ERROR_STATUSES = [status.RECORDING_ERROR, status.LIVE_STATUS_CHECK_ERROR]
    filters = production_methods(
        ROOT / "app/ui/filters/recording_filters.py", "RecordingFilters",
        {"_is_error_status", "_is_live_status", "_is_offline_status", "_is_stopped_status"},
        {"RecordingStatus": status, "RecordingCardState": cls, "CardStateType": state},
    )
    return status, state, cls, filters


class PathAuditTests(unittest.TestCase):
    def test_root_and_unc_output_directories_stay_absolute(self):
        fake_os = types.SimpleNamespace(path=ntpath, makedirs=MagicMock())
        cls = production_methods(
            ROOT / "app/core/recording/stream_manager.py", "LiveStreamRecorder", {"_get_output_dir"},
            {"StreamData": object, "datetime": datetime, "os": fake_os},
        )
        recorder = cls()
        recorder.user_config = {"folder_name_platform": True, "folder_name_author": True}
        recorder.services = types.SimpleNamespace(
            recording_manager=types.SimpleNamespace(persist_recordings=AsyncMock()),
            run_coro=lambda coro: coro.close(),
        )
        stream = types.SimpleNamespace(platform="Platform", anchor_name="Anchor", title="")
        for root in ("D:/", "D:\\", "\\\\server\\share\\"):
            with self.subTest(root=root):
                recorder.output_dir = root
                recorder.recording = types.SimpleNamespace(recording_dir=None)
                result = recorder._get_output_dir(stream)
                self.assertTrue(ntpath.isabs(result), result)
                self.assertEqual(ntpath.normpath(result), ntpath.normpath(ntpath.join(root, "Platform", "Anchor")))

    def test_disk_capacity_uses_target_directory_not_its_parent(self):
        tree = ast.parse((ROOT / "app/utils/utils.py").read_text(encoding="utf-8"))
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "check_disk_capacity")
        namespace = {"os": os, "Path": Path, "shutil": shutil}
        exec(compile(ast.Module(body=[node], type_ignores=[]), "capacity", "exec"), namespace)
        with tempfile.TemporaryDirectory(dir=CACHE) as temporary:
            target = Path(temporary)
            usage = types.SimpleNamespace(free=5 * 1024**3, total=10 * 1024**3, used=5 * 1024**3)
            with patch.object(shutil, "disk_usage", return_value=usage) as probe:
                self.assertEqual(namespace["check_disk_capacity"](target), 5)
                probe.assert_called_once_with(str(target))
            with patch.object(shutil, "disk_usage", return_value=usage) as probe:
                namespace["check_disk_capacity"](target / "not-created" / "nested")
                probe.assert_called_once_with(str(target))


class DetectionAuditTests(unittest.TestCase):
    def setUp(self):
        # Reuse the existing isolated loader and fixtures without duplicating its tests.
        fixture = manager_regressions.CheckIfLiveRegressionTests()
        fixture.setUpClass()
        fixture.setUp()
        self.fixture = fixture
        self.manager = fixture.manager
        self.recording = fixture.recording
        self.services = fixture.services

    def test_exception_broadcast_is_not_still_checking(self):
        seen = []
        self.services.broadcast_card_update = lambda rec: seen.append((rec.is_checking, rec.status_info))
        with patch.object(self.manager, "_check_if_live", AsyncMock(side_effect=OSError("failure"))):
            asyncio.run(self.manager.check_if_live(self.recording))
        self.assertEqual(seen[-1], (False, "live_check_error"))

    def test_monitor_stopped_during_fetch_does_not_start_or_push(self):
        fixture = self.fixture
        self.recording.only_notify_no_record = False

        async def fetch(recorder):
            self.recording.monitor_status = False
            return recorder.stream_info

        with patch.object(fixture.FakeRecorder, "fetch_stream", fetch):
            asyncio.run(self.manager.check_if_live(self.recording))
        self.assertEqual(fixture.FakeRecorder.instances[-1].start_called, 0)
        self.assertFalse(self.recording.is_recording)
        self.assertFalse(self.recording.is_live)

    def test_fetch_does_not_release_manager_check_guard(self):
        handler = types.SimpleNamespace(get_stream_info=AsyncMock(return_value="stream"))
        cls = production_methods(
            ROOT / "app/core/recording/stream_manager.py", "LiveStreamRecorder", {"fetch_stream"},
            {"StreamData": object, "logger": MagicMock(),
             "platform_handlers": types.SimpleNamespace(get_platform_handler=lambda **kwargs: handler)},
        )
        rec = cls()
        rec.live_url = "https://example.invalid/room"
        rec.proxy = rec.cookies = None
        rec.quality = "OD"
        rec.platform = "Test"
        rec.platform_key = "test"
        rec.account_config = {}
        rec.recording = types.SimpleNamespace(is_checking=True)
        self.assertEqual(asyncio.run(rec.fetch_stream()), "stream")
        self.assertTrue(rec.recording.is_checking)

    def test_completed_stop_does_not_poison_next_recording(self):
        self.recording.force_stop = True
        self.recording.manually_stopped = True
        asyncio.run(self.manager.check_if_live(self.recording, manual_start=True))
        self.assertFalse(self.recording.force_stop)
        self.assertFalse(self.recording.manually_stopped)
        self.assertTrue(self.recording.is_recording)

    def test_custom_recording_directory_is_used_for_disk_space_check(self):
        self.recording.recording_dir = "custom-volume/recordings"
        self.manager.check_free_space = AsyncMock()
        asyncio.run(self.manager.check_if_live(self.recording))
        self.manager.check_free_space.assert_awaited_once_with("custom-volume/recordings")

    def test_cancelled_periodic_task_releases_global_running_marker(self):
        manager_type = type(self.manager)
        previous = manager_type.is_periodic_task_running()
        manager_type.set_periodic_task_running(False)
        self.manager.settings.user_config["check_live_on_browser_refresh"] = False
        self.manager.check_free_space = AsyncMock(side_effect=asyncio.CancelledError)
        tasks = []

        async def scenario():
            original = asyncio.create_task

            def spawn(coro):
                task = original(coro)
                tasks.append(task)
                return task

            with patch.object(asyncio, "create_task", spawn):
                await self.manager.setup_periodic_live_check()
            with self.assertRaises(asyncio.CancelledError):
                await tasks[0]
            self.assertFalse(manager_type.is_periodic_task_running())
            self.assertFalse(self.manager.periodic_task_started)

        try:
            asyncio.run(scenario())
        finally:
            manager_type.set_periodic_task_running(previous)

    def test_card_detection_is_scheduled_on_backend_not_page_loop(self):
        cls = production_methods(
            ROOT / "app/ui/components/business/recording_card.py", "RecordingCardManager", {"create_card"},
            {"Recording": object},
        )
        manager = cls()
        manager.cards_obj = {}
        backend_calls = []
        page_calls = []
        self.services.run_coro = lambda coro: (backend_calls.append(coro), coro.close())
        manager.app = types.SimpleNamespace(
            settings=types.SimpleNamespace(user_config={"check_live_on_browser_refresh": True}),
            recording_enabled=True, services=self.services, record_manager=self.manager,
            page=types.SimpleNamespace(run_task=lambda *args: page_calls.append(args)),
        )
        manager._ = {"live_room": "Live room"}
        manager._create_card_components = lambda rec: {"card": object()}
        manager.start_update_task = lambda rec: None
        asyncio.run(manager.create_card(self.recording))
        self.assertEqual(len(backend_calls), 1)
        self.assertEqual(page_calls, [])


class FilterAuditTests(unittest.TestCase):
    def test_filters_follow_card_state_priority(self):
        status, state, cards, filters = state_classes()
        cases = [
            dict(is_recording=True, is_checking=False, is_live=True, monitor_status=False, status_info=status.NOT_IN_SCHEDULED_CHECK),
            dict(is_recording=True, is_checking=False, is_live=False, monitor_status=True, status_info=status.RECORDING_ERROR),
            dict(is_recording=False, is_checking=True, is_live=False, monitor_status=True, status_info=status.STATUS_CHECKING),
            dict(is_recording=False, is_checking=False, is_live=False, monitor_status=True, status_info=status.MONITORING),
            dict(is_recording=False, is_checking=False, is_live=True, monitor_status=True, status_info=status.LIVE_BROADCASTING),
            dict(is_recording=False, is_checking=False, is_live=False, monitor_status=False, status_info=status.STOPPED_MONITORING),
        ]
        for case in cases:
            with self.subTest(case=case):
                recording = types.SimpleNamespace(**case)
                displayed = cards.get_card_state(recording)
                for method, expected in ((filters._is_error_status, state.ERROR), (filters._is_live_status, state.LIVE),
                                         (filters._is_offline_status, state.OFFLINE), (filters._is_stopped_status, state.STOPPED)):
                    self.assertEqual(method(recording), displayed == expected)
        self.assertEqual(cards.get_card_state(types.SimpleNamespace(**cases[0])), state.RECORDING)


class NotificationAuditTests(unittest.TestCase):
    def test_ntfy_json_is_posted_to_server_root_with_separate_topic(self):
        cls = production_methods(
            ROOT / "app/messages/notification_service.py", "NotificationService", {"send_to_ntfy"},
            {"Any": object, "logger": MagicMock()},
        )
        notifier = cls()
        notifier._async_post = AsyncMock(return_value={"id": "published"})
        result = asyncio.run(notifier.send_to_ntfy(
            " https://notify.invalid/prefix/mytopic , https://notify.invalid/other ",
            title="Title", content="Body", tags=None,
        ))
        self.assertEqual([c.args[0] for c in notifier._async_post.call_args_list], [
            "https://notify.invalid/prefix/", "https://notify.invalid/",
        ])
        self.assertEqual([c.args[1]["topic"] for c in notifier._async_post.call_args_list], ["mytopic", "other"])
        self.assertEqual(result["error"], [])


class CustomSourceAuditTests(unittest.TestCase):
    def test_hls_source_is_not_mistaken_for_flv_direct_download(self):
        class StreamData:
            def __init__(self, **kwargs):
                self.flv_url = self.m3u8_url = None
                self.__dict__.update(kwargs)

        cls = production_methods(
            ROOT / "app/core/platforms/platform_handlers/handlers.py", "CustomHandler", {"get_stream_info"},
            {"PlatformHandler": object, "StreamData": StreamData, "trace_error_decorator": lambda fn: fn},
        )
        stream = asyncio.run(cls().get_stream_info("https://example.invalid/live.m3u8?sign=test"))
        self.assertIsNone(stream.flv_url)
        self.assertEqual(stream.m3u8_url, stream.record_url)


class ConversionAuditTests(unittest.TestCase):
    def test_cancelled_remux_terminates_child_and_preserves_source(self):
        cls = production_methods(
            ROOT / "app/core/recording/stream_manager.py", "LiveStreamRecorder", {"_do_converts_mp4"},
            {"asyncio": asyncio, "os": os, "shutil": shutil, "subprocess": __import__("subprocess"), "logger": MagicMock()},
        )
        recorder = cls()
        recorder.subprocess_start_info = None
        recorder.services = types.SimpleNamespace(process_manager=MagicMock())
        process = types.SimpleNamespace(returncode=None, kill=MagicMock(), wait=AsyncMock(),
                                        communicate=AsyncMock(side_effect=asyncio.CancelledError))
        with tempfile.TemporaryDirectory(dir=CACHE) as temporary:
            source = Path(temporary) / "source.ts"
            source.write_bytes(b"preserve")
            with patch.object(asyncio, "create_subprocess_exec", AsyncMock(return_value=process)):
                with self.assertRaises(asyncio.CancelledError):
                    asyncio.run(recorder._do_converts_mp4(str(source), True))
            process.kill.assert_called_once()
            process.wait.assert_awaited_once()
            self.assertEqual(source.read_bytes(), b"preserve")

    def test_existing_mp4_is_rejected_even_if_ffmpeg_would_return_zero(self):
        cls = production_methods(
            ROOT / "app/core/recording/stream_manager.py", "LiveStreamRecorder", {"_do_converts_mp4"},
            {"asyncio": asyncio, "os": os, "shutil": shutil, "subprocess": __import__("subprocess"), "logger": MagicMock()},
        )
        recorder = cls()
        recorder.subprocess_start_info = None
        recorder.services = types.SimpleNamespace(process_manager=MagicMock())
        with tempfile.TemporaryDirectory(dir=CACHE) as temporary:
            source = Path(temporary) / "recording.ts"
            source.write_bytes(b"original")
            output = source.with_suffix(".mp4")
            output.write_bytes(b"existing mp4")
            process = types.SimpleNamespace(returncode=0, communicate=AsyncMock(return_value=(b"", b"already exists")))
            with patch.object(asyncio, "create_subprocess_exec", AsyncMock(return_value=process)) as spawn:
                asyncio.run(recorder._do_converts_mp4(str(source), is_original_delete=True))
            spawn.assert_not_awaited()
            self.assertEqual(source.read_bytes(), b"original")
            self.assertEqual(output.read_bytes(), b"existing mp4")

    def test_remux_uses_noninteractive_no_overwrite_options(self):
        cls = production_methods(
            ROOT / "app/core/recording/stream_manager.py", "LiveStreamRecorder", {"_do_converts_mp4"},
            {"asyncio": asyncio, "os": os, "shutil": shutil, "subprocess": __import__("subprocess"), "logger": MagicMock()},
        )
        recorder = cls()
        recorder.subprocess_start_info = None
        recorder.services = types.SimpleNamespace(process_manager=MagicMock())
        with tempfile.TemporaryDirectory(dir=CACHE) as temporary:
            source = Path(temporary) / "recording.ts"
            source.write_bytes(b"original")
            process = types.SimpleNamespace(returncode=1, communicate=AsyncMock(return_value=(b"", b"failed")))
            with patch.object(asyncio, "create_subprocess_exec", AsyncMock(return_value=process)) as spawn:
                asyncio.run(recorder._do_converts_mp4(str(source), is_original_delete=True))
            self.assertIn("-nostdin", spawn.call_args.args)
            self.assertIn("-n", spawn.call_args.args)
            self.assertEqual(source.read_bytes(), b"original")


class SettingsAuditTests(unittest.TestCase):
    def test_two_settings_sessions_keep_backend_configuration_identity(self):
        class Base:
            def __init__(self, app):
                self.app = app
                self.page = app.page

        cls = production_methods(
            ROOT / "app/ui/views/settings_view.py", "SettingsPage", {"__init__", "load_language", "init_unsaved_changes"},
            {"PageBase": Base, "DelayedTaskExecutor": lambda *args: None},
        )
        cls.on_keyboard = lambda *args: None
        shared = types.SimpleNamespace(
            user_config={"language": "Chinese", "delete_original": False},
            cookies_config={}, accounts_config={}, language_code="zh_CN",
        )
        cm = types.SimpleNamespace(load_language_config=lambda: {"Chinese": "zh_CN", "English": "en"},
                                   load_default_config=lambda: {})
        app = types.SimpleNamespace(config_manager=cm, services=types.SimpleNamespace(settings_config=shared),
                                    page=types.SimpleNamespace())
        first = cls(app)
        second = cls(app)
        self.assertIs(first.user_config, second.user_config)
        self.assertIs(first.user_config, shared.user_config)
        self.assertIs(first.cookies_config, shared.cookies_config)
        self.assertIs(first.accounts_config, shared.accounts_config)
        first.user_config["delete_original"] = True
        self.assertTrue(shared.user_config["delete_original"])
        first.user_config["language"] = "English"
        first.load_language()
        self.assertEqual(shared.language_code, "en")

    def test_restore_defaults_preserves_shared_dictionary(self):
        class Control:
            def __init__(self, *args, **kwargs):
                self.__dict__.update(kwargs)

            def update(self):
                pass

        ft = types.SimpleNamespace(AlertDialog=Control, Text=Control, TextButton=Control,
                                   MainAxisAlignment=types.SimpleNamespace(END="end"),
                                   Colors=types.SimpleNamespace(PRIMARY="primary"))
        cls = production_methods(
            ROOT / "app/ui/views/settings_view.py", "SettingsPage", {"restore_default_config"},
            {"PageBase": object, "ft": ft, "logger": MagicMock()},
        )
        page = cls()
        shared = {"language": "Chinese", "delete_original": False, "old": True}
        page.user_config = shared
        page.default_config = {"language": "English", "delete_original": True}
        page._ = {key: key for key in ("confirm", "query_restore_config_tip", "cancel", "sure", "success_restore_tip")}
        page.app = types.SimpleNamespace(
            language_manager=MagicMock(), services=types.SimpleNamespace(settings_config=MagicMock()),
            shutdown_manager=types.SimpleNamespace(reschedule=AsyncMock()),
            snack_bar=types.SimpleNamespace(show_snack_bar=AsyncMock()),
            dialog_area=Control(content=None),
        )
        page.page = types.SimpleNamespace(run_task=lambda *args: None)
        page.load = AsyncMock()
        page.config_manager = types.SimpleNamespace(save_user_config=AsyncMock())

        async def restore():
            await page.restore_default_config(None)
            await page.app.dialog_area.content.actions[1].on_click(None)

        asyncio.run(restore())
        self.assertIs(page.user_config, shared)
        self.assertEqual(shared, {"language": "Chinese", "delete_original": True})


class RecorderLifecycleAuditTests(unittest.TestCase):
    def make_recorder(self, methods):
        from test_issue_fixes import POST

        status, _ = status_types()
        cls = production_methods(
            ROOT / "app/core/recording/stream_manager.py", "LiveStreamRecorder", methods,
            {"asyncio": asyncio, "os": os, "time": time, "logger": MagicMock(),
             "RecordingStatus": status, "recording_segments": POST.recording_segments},
        )
        recorder = cls()
        recorder.recording = types.SimpleNamespace(rec_id="test", is_recording=True, force_stop=False,
                                                   manually_stopped=False, record_url="old")
        recorder.services = types.SimpleNamespace(recording_enabled=True, process_manager=MagicMock(),
                                                  recording_manager=types.SimpleNamespace(active_recorders={}))
        recorder.remove_active_recorder = AsyncMock()
        recorder._handle_recording_error = MagicMock()
        recorder._handle_recording_finished = AsyncMock()
        recorder.recheck_live_status = AsyncMock()
        recorder._capture_stream_tail = AsyncMock(return_value=b"")
        recorder.subprocess_start_info = None
        recorder._ = {"no_ffmpeg_tip": "missing", "record_stream_error": "failed"}
        recorder.user_config = {}
        recorder.should_stop = False
        recorder.save_format = "ts"
        return recorder

    def test_stop_before_ffmpeg_task_runs_does_not_start_process(self):
        recorder = self.make_recorder({"start_ffmpeg"})
        recorder.should_stop = True
        with patch.object(asyncio, "create_subprocess_exec", AsyncMock()) as spawn:
            self.assertFalse(asyncio.run(recorder.start_ffmpeg("name", "room", "url", ["ffmpeg", "out.ts"], "ts")))
        spawn.assert_not_called()
        self.assertTrue(recorder.should_stop)
        self.assertFalse(recorder.recording.is_recording)
        recorder.remove_active_recorder.assert_awaited()

    def test_stop_before_direct_task_runs_does_not_start_downloader(self):
        recorder = self.make_recorder({"start_direct_download"})
        recorder.should_stop = True
        recorder.direct_downloader = types.SimpleNamespace(start_download=AsyncMock())
        self.assertFalse(asyncio.run(recorder.start_direct_download("name", "room", "url", "out.flv", "flv")))
        recorder.direct_downloader.start_download.assert_not_awaited()
        self.assertTrue(recorder.should_stop)

    def test_cancel_kills_process_before_unregistering_recorder(self):
        recorder = self.make_recorder({"start_ffmpeg"})
        events = []
        process = types.SimpleNamespace(returncode=None, stderr=None, stdin=None)

        def kill():
            events.append("kill")
            process.returncode = -1

        async def wait():
            events.append("wait")

        async def unregister():
            events.append("unregister")

        process.kill = kill
        process.wait = wait
        recorder.remove_active_recorder = unregister

        async def cancelled_sleep(delay):
            raise asyncio.CancelledError

        with patch.object(asyncio, "create_subprocess_exec", AsyncMock(return_value=process)), \
                patch.object(asyncio, "sleep", cancelled_sleep):
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(recorder.start_ffmpeg("name", "room", "url", ["ffmpeg", "out.ts"], "ts"))
        self.assertEqual(events, ["kill", "wait", "unregister"])

    def test_old_ffmpeg_cleanup_does_not_clear_new_recorder_url(self):
        recorder = self.make_recorder({"start_ffmpeg"})
        process = types.SimpleNamespace(returncode=0, stderr=None, wait=AsyncMock())

        async def start_new():
            recorder.services.recording_manager.active_recorders["test"] = object()
            recorder.recording.record_url = "new-stream-url"

        recorder.recheck_live_status = start_new
        with patch.object(asyncio, "create_subprocess_exec", AsyncMock(return_value=process)):
            self.assertTrue(asyncio.run(recorder.start_ffmpeg("name", "room", "old", ["ffmpeg", "out.ts"], "ts")))
        self.assertEqual(recorder.recording.record_url, "new-stream-url")

    def test_forced_shutdown_clears_recording_flag_after_process_exit(self):
        recorder = self.make_recorder({"start_ffmpeg"})
        process = types.SimpleNamespace(returncode=None, stderr=None, stdin=None, kill=lambda: None,
                                        send_signal=lambda signal: None)

        async def wait():
            process.returncode = 0

        async def sleep(delay):
            pass

        async def spawn(*args, **kwargs):
            recorder.services.recording_enabled = False
            return process

        recorder.services.run_coro = lambda coro: coro.close()
        recorder.stop_recording_notify = AsyncMock()
        process.wait = wait
        with patch.object(asyncio, "create_subprocess_exec", spawn), patch.object(asyncio, "sleep", sleep):
            self.assertTrue(asyncio.run(recorder.start_ffmpeg("name", "room", "url", ["ffmpeg", "out.ts"], "ts")))
        self.assertFalse(recorder.recording.is_recording)


if __name__ == "__main__":
    unittest.main()
