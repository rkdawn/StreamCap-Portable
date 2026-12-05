import asyncio
import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def _load_with_stubs(source: Path, package_prefix: str, extra_modules: dict[str, types.ModuleType]):
    modules = {}
    package_names = [
        package_prefix,
        f"{package_prefix}.app",
        f"{package_prefix}.app.utils",
        f"{package_prefix}.app.core",
        f"{package_prefix}.app.core.config",
        f"{package_prefix}.app.messages",
    ]
    for name in package_names:
        package = types.ModuleType(name)
        package.__path__ = []
        modules[name] = package

    logger_module = types.ModuleType(f"{package_prefix}.app.utils.logger")
    logger_module.logger = types.SimpleNamespace(
        info=lambda *args, **kwargs: None,
        error=lambda *args, **kwargs: None,
        warning=lambda *args, **kwargs: None,
    )
    modules[logger_module.__name__] = logger_module
    modules.update(extra_modules)

    module_name = f"{package_prefix}.app.{source.parent.name}.{source.stem}"
    if source.name == "config_manager.py":
        module_name = f"{package_prefix}.app.core.config.config_manager"
    elif source.name == "notification_service.py":
        module_name = f"{package_prefix}.app.messages.notification_service"

    spec = importlib.util.spec_from_file_location(module_name, source)
    module = importlib.util.module_from_spec(spec)
    modules[module_name] = module
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module


class ConfigRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (ROOT / ".cache").mkdir(exist_ok=True)
        cls.module = _load_with_stubs(
            ROOT / "app" / "core" / "config" / "config_manager.py",
            "streamcap_config_test",
            {},
        )

    def _manager(self, directory: Path):
        manager = self.module.ConfigManager.__new__(self.module.ConfigManager)
        manager.user_config_path = str(directory / "user_settings.json")
        manager.default_config_path = str(directory / "default_settings.json")
        Path(manager.default_config_path).write_text('{"default": true}', encoding="utf-8")
        return manager

    def test_corrupt_config_keeps_existing_backup_and_creates_next_backup(self):
        with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as temporary_dir:
            directory = Path(temporary_dir)
            manager = self._manager(directory)
            Path(manager.user_config_path).write_text("{invalid", encoding="utf-8")
            existing_backup = Path(f"{manager.user_config_path}.bak")
            existing_backup.write_text("previous backup", encoding="utf-8")

            manager.init_user_config()

            self.assertEqual(existing_backup.read_text(encoding="utf-8"), "previous backup")
            self.assertEqual(Path(f"{manager.user_config_path}.bak.1").read_text(encoding="utf-8"), "{invalid")
            self.assertEqual(json.loads(Path(manager.user_config_path).read_text(encoding="utf-8")), {"default": True})

    def test_backup_failure_does_not_overwrite_corrupt_config(self):
        with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as temporary_dir:
            directory = Path(temporary_dir)
            manager = self._manager(directory)
            Path(manager.user_config_path).write_text("{invalid", encoding="utf-8")

            with patch.object(self.module.shutil, "copy2", side_effect=OSError("read-only")):
                manager.init_user_config()

            self.assertEqual(Path(manager.user_config_path).read_text(encoding="utf-8"), "{invalid")

    def test_empty_object_is_a_valid_user_config(self):
        with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as temporary_dir:
            directory = Path(temporary_dir)
            manager = self._manager(directory)
            Path(manager.user_config_path).write_text("{}", encoding="utf-8")

            manager.init_user_config()

            self.assertEqual(Path(manager.user_config_path).read_text(encoding="utf-8"), "{}")


class TelegramResultTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        httpx_stub = types.ModuleType("httpx")
        cls.module = _load_with_stubs(
            ROOT / "app" / "messages" / "notification_service.py",
            "streamcap_notification_test",
            {"httpx": httpx_stub},
        )

    def test_telegram_api_ok_is_reported_as_success(self):
        service = self.module.NotificationService()

        async def successful_post(*args, **kwargs):
            return {"ok": True, "result": {}}

        service._async_post = successful_post
        result = asyncio.run(service.send_to_telegram(123, "test-token", "hello"))

        self.assertEqual(result, {"success": [1], "error": []})

    def test_telegram_api_error_is_not_reported_as_success(self):
        service = self.module.NotificationService()

        async def failed_post(*args, **kwargs):
            return {"ok": False, "description": "chat not found"}

        service._async_post = failed_post
        result = asyncio.run(service.send_to_telegram(123, "test-token", "hello"))

        self.assertEqual(result, {"success": [], "error": [1]})


if __name__ == "__main__":
    unittest.main()
