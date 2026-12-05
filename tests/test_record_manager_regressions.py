import asyncio
import importlib.util
import sys
import types
import unittest
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def _load_source(name: str, path: Path, modules: dict[str, types.ModuleType]):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    modules[name] = module
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module


def _make_package(modules, name):
    package = types.ModuleType(name)
    package.__path__ = []
    modules[name] = package
    return package


def _load_record_manager():
    prefix = "streamcap_record_manager_test"
    modules = {}
    for suffix in (
        "",
        ".app",
        ".app.messages",
        ".app.models",
        ".app.models.recording",
        ".app.utils",
        ".app.core",
        ".app.core.platforms",
        ".app.core.platforms.platform_handlers",
        ".app.core.runtime",
        ".app.core.recording",
    ):
        _make_package(modules, prefix + suffix)

    messages = modules[f"{prefix}.app.messages"]
    messages.desktop_notify = types.SimpleNamespace(
        should_push_notification=lambda app: False,
        send_notification=lambda **kwargs: None,
    )
    messages.message_pusher = types.SimpleNamespace(MessagePusher=lambda settings: SimpleNamespace(
        should_push_message=lambda *args, **kwargs: False,
    ))

    logger_module = types.ModuleType(f"{prefix}.app.utils.logger")
    logger_module.logger = types.SimpleNamespace(
        info=lambda *args, **kwargs: None,
        debug=lambda *args, **kwargs: None,
        warning=lambda *args, **kwargs: None,
        error=lambda *args, **kwargs: None,
        exception=lambda *args, **kwargs: None,
    )
    modules[logger_module.__name__] = logger_module

    utils_module = types.ModuleType(f"{prefix}.app.utils.utils")
    utils_module.is_time_interval_exceeded = lambda *args, **kwargs: False
    modules[utils_module.__name__] = utils_module
    modules[f"{prefix}.app.utils"].utils = utils_module

    platform_module = types.ModuleType(f"{prefix}.app.core.platforms.platform_handlers")
    platform_module.get_platform_info = lambda url: ("Test", "test")
    modules[platform_module.__name__] = platform_module
    modules[f"{prefix}.app.core.platforms"].platform_handlers = platform_module

    process_module = types.ModuleType(f"{prefix}.app.core.runtime.process_manager")
    process_module.BackgroundService = types.SimpleNamespace(
        get_instance=lambda: SimpleNamespace(add_task=lambda *args, **kwargs: None)
    )
    modules[process_module.__name__] = process_module

    stream_module = types.ModuleType(f"{prefix}.app.core.recording.stream_manager")
    modules[stream_module.__name__] = stream_module

    manager_model_module = _load_source(
        f"{prefix}.app.models.recording.recording_model",
        ROOT / "app" / "models" / "recording" / "recording_model.py",
        modules,
    )
    status_module = types.ModuleType(f"{prefix}.app.models.recording.recording_status_model")
    status_module.RecordingStatus = SimpleNamespace(
        STATUS_CHECKING="checking",
        MONITORING="monitoring",
        PREPARING_RECORDING="preparing",
        RECORDING="recording",
        RECORDING_ERROR="error",
        STOPPED_MONITORING="stopped",
        NOT_RECORDING="not_recording",
        NOT_RECORDING_SPACE="no_space",
        LIVE_STATUS_CHECK_ERROR="live_check_error",
        LIVE_BROADCASTING="live_broadcasting",
        NOT_IN_SCHEDULED_CHECK="not_scheduled",
    )
    modules[status_module.__name__] = status_module

    class FakeRecorder:
        instances = []
        next_stream_info = SimpleNamespace(
            is_live=True,
            anchor_name="Platform Name",
            title="Live title",
        )

        def __init__(self, services, recording, recording_info):
            self.recording = recording
            self.start_called = 0
            self.stream_info = self.next_stream_info
            self.instances.append(self)

        async def fetch_stream(self):
            return self.stream_info

        def start_recording(self, stream_info):
            self.start_called += 1

        async def end_message_push(self):
            return None

    stream_module.LiveStreamRecorder = FakeRecorder
    manager_module = _load_source(
        f"{prefix}.app.core.recording.record_manager",
        ROOT / "app" / "core" / "recording" / "record_manager.py",
        modules,
    )
    return manager_module.RecordingManager, manager_model_module.Recording, FakeRecorder


class CheckIfLiveRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.RecordingManager, cls.Recording, cls.FakeRecorder = _load_record_manager()

    def setUp(self):
        self.FakeRecorder.instances.clear()
        self.FakeRecorder.next_stream_info = SimpleNamespace(
            is_live=True,
            anchor_name="Platform Name",
            title="Live title",
        )
        self.recording = self.Recording(
            "test-id",
            "https://example.invalid/room",
            "User Name",
            "ts",
            "OD",
            False,
            "1800",
            True,
            False,
            None,
            None,
            None,
            False,
            True,
            False,
        )
        self.recording.platform = "Test"
        self.recording.platform_key = "test"
        self.recording.showed_checking_status = True
        self.recording.display_title = "User Name - Original"

        self.services = SimpleNamespace(
            recording_enabled=True,
            settings_config=SimpleNamespace(
                user_config={"language": "zh_CN", "remove_emojis": False},
                get_video_save_path=lambda: "recordings",
            ),
            tray_manager=None,
            run_coro=lambda coro: coro.close() if asyncio.iscoroutine(coro) else None,
            snapshot_bridges=lambda: [],
            broadcast_card_update=lambda recording: None,
            broadcast_pubsub=lambda *args, **kwargs: None,
            broadcast_snack=lambda *args, **kwargs: None,
        )
        self.manager = self.RecordingManager.__new__(self.RecordingManager)
        self.manager.services = self.services
        self.manager.settings = self.services.settings_config
        self.manager.loop_time_seconds = 180
        self.manager.platform_semaphores = defaultdict(lambda: asyncio.Semaphore(1))
        self.manager.active_recorders = {}
        self.manager._ = {
            "live_room": "Live room",
            "is_live": "LIVE",
            "OD": "Original",
            "notify": "Notify",
            "live_recording_started_message": "started",
            "push_content": "[room_name] [title] [time]",
            "status_notify": "Status",
        }
        self.manager.check_free_space = lambda output_dir=None: asyncio.sleep(0)

    def test_notify_only_monitor_does_not_record_without_manual_override(self):
        asyncio.run(self.manager.check_if_live(self.recording))

        self.assertEqual(self.FakeRecorder.instances[-1].start_called, 0)
        self.assertFalse(self.recording.is_recording)
        self.assertEqual(self.recording.status_info, "live_broadcasting")
        self.assertFalse(self.recording.is_checking)

    def test_manual_start_overrides_notify_only_mode(self):
        asyncio.run(self.manager.check_if_live(self.recording, manual_start=True))

        self.assertEqual(self.FakeRecorder.instances[-1].start_called, 1)
        self.assertTrue(self.recording.is_recording)
        self.assertFalse(self.recording.is_checking)

    def test_offline_check_preserves_custom_streamer_name(self):
        self.recording.is_live = True
        self.recording.display_title = "[LIVE] User Name - Original"
        self.FakeRecorder.next_stream_info = SimpleNamespace(is_live=False, anchor_name="Platform Name", title="")

        asyncio.run(self.manager.check_if_live(self.recording))

        self.assertEqual(self.recording.streamer_name, "User Name")
        self.assertTrue(self.recording.title.startswith("User Name -"))
        self.assertFalse(self.recording.is_checking)

    def test_live_check_exception_releases_marker_and_can_retry(self):
        async def failing_check(*args, **kwargs):
            raise OSError("temporary platform failure")

        with patch.object(self.manager, "_check_if_live", failing_check):
            asyncio.run(self.manager.check_if_live(self.recording))

        self.assertFalse(self.recording.is_checking)
        self.assertEqual(self.recording.status_info, "live_check_error")
        asyncio.run(self.manager.check_if_live(self.recording, manual_start=True))
        self.assertTrue(self.recording.is_recording)

    def test_cancelled_live_check_releases_marker(self):
        async def cancelled_check(*args, **kwargs):
            raise asyncio.CancelledError

        with patch.object(self.manager, "_check_if_live", cancelled_check):
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(self.manager.check_if_live(self.recording))
        self.assertFalse(self.recording.is_checking)

    def test_in_progress_live_check_is_not_duplicated(self):
        self.recording.is_checking = True
        asyncio.run(self.manager.check_if_live(self.recording, manual_start=True))
        self.assertEqual(self.FakeRecorder.instances, [])
        self.assertTrue(self.recording.is_checking)

    def test_missing_save_volume_disables_recording_without_using_other_volume(self):
        source_globals = self.RecordingManager.check_free_space.__globals__
        self.manager._["not_disk_space_tip"] = "Storage unavailable"
        with patch.object(source_globals["utils"], "check_disk_capacity", create=True,
                          side_effect=OSError("volume missing")) as capacity:
            asyncio.run(self.RecordingManager.check_free_space(self.manager, "missing-volume"))
        capacity.assert_called_once_with("missing-volume")
        self.assertFalse(self.services.recording_enabled)

    def test_persistence_rewrites_stale_snapshot_without_holding_thread_lock(self):
        state = self.RecordingManager.persist_recordings.__globals__["GlobalRecordingState"]
        saved = []

        async def scenario():
            stale_started = asyncio.Event()
            release_stale = asyncio.Event()

            async def save(data):
                acquired = state.lock.acquire(blocking=False)
                self.assertTrue(acquired, "Thread lock must not be held while awaiting persistence")
                if acquired:
                    state.lock.release()
                if not data:
                    stale_started.set()
                    await release_stale.wait()
                saved.append(data)

            self.services.config_manager = SimpleNamespace(save_recordings_config=save)
            stale_task = asyncio.create_task(self.manager.persist_recordings())
            await stale_started.wait()
            await self.manager.add_recording(SimpleNamespace(to_dict=lambda: {"rec_id": "new"}))
            release_stale.set()
            await stale_task

        with patch.object(state, "recordings", []), patch.object(state, "generation", 0):
            asyncio.run(asyncio.wait_for(scenario(), timeout=2))
        self.assertEqual(saved, [[{"rec_id": "new"}], [], [{"rec_id": "new"}]])

    def test_periodic_interval_reads_current_settings_and_validates_input(self):
        config = self.manager.settings.user_config
        config["loop_time_seconds"] = "12"
        self.assertEqual(self.manager._get_periodic_check_interval(), 12)
        config["loop_time_seconds"] = "27"
        self.assertEqual(self.manager._get_periodic_check_interval(), 27)
        for value, expected in ((0, 1), (-4, 1), (None, 180), ("invalid", 180)):
            with self.subTest(value=value):
                config["loop_time_seconds"] = value
                self.assertEqual(self.manager._get_periodic_check_interval(), expected)

    def test_periodic_failure_retries_with_current_interval(self):
        sleeps = []
        checks = []
        tasks = []
        self.manager.settings.user_config.update(
            check_live_on_browser_refresh=False, loop_time_seconds=5,
        )

        async def check_space():
            checks.append("space")
            if len(checks) == 1:
                self.manager.settings.user_config["loop_time_seconds"] = 17
                raise OSError("save volume temporarily unavailable")

        async def check_status():
            checks.append("status")
            raise asyncio.CancelledError

        async def record_sleep(delay):
            sleeps.append(delay)

        async def run_periodic():
            create_task = asyncio.create_task

            def capture_task(coro):
                task = create_task(coro)
                tasks.append(task)
                return task

            with patch.object(asyncio, "create_task", capture_task):
                await self.manager.setup_periodic_live_check()
            with self.assertRaises(asyncio.CancelledError):
                await tasks[0]

        previous = self.RecordingManager.is_periodic_task_running()
        self.RecordingManager.set_periodic_task_running(False)
        try:
            with patch.object(self.manager, "check_free_space", check_space), \
                    patch.object(self.manager, "check_all_live_status", check_status), \
                    patch.object(asyncio, "sleep", record_sleep):
                asyncio.run(run_periodic())
        finally:
            self.RecordingManager.set_periodic_task_running(previous)

        self.assertEqual(checks, ["space", "space", "status"])
        self.assertEqual(sleeps, [17])


if __name__ == "__main__":
    unittest.main()
