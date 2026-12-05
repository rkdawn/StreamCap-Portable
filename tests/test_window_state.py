"""Isolated regressions for desktop window persistence and short announcements."""
import ast
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from typing import Callable
import unittest
from unittest.mock import AsyncMock, MagicMock
from test_issue_fixes import production_methods

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("window_state", ROOT / "app/lifecycle/window_state.py")
state = importlib.util.module_from_spec(spec)
spec.loader.exec_module(state)


class WindowStateTests(unittest.IsolatedAsyncioTestCase):
    def test_restore_enabled_by_default(self):
        self.assertEqual(state.restored_size({"window_width": 1050, "window_height": 700}, 1200, 800), (1050, 700))

    def test_explicit_disabled_is_preserved(self):
        self.assertEqual(state.restored_size({"remember_window_size": False, "window_width": 1050, "window_height": 700}, 1200, 800), (1200, 800))

    def test_invalid_sizes_use_safe_default(self):
        for value in (None, "bad", float("nan"), float("inf"), True, -1, 999999):
            with self.subTest(value=value):
                self.assertEqual(state.restored_size({"window_width": value, "window_height": 700}, 1200, 800), (1200, 800))

    async def test_normal_resize_saved_and_duplicate_ignored(self):
        window = SimpleNamespace(width=1080, height=710, maximized=False, minimized=False, full_screen=False)
        page = SimpleNamespace(web=False, window=window)
        app = SimpleNamespace(settings=SimpleNamespace(user_config={}), config_manager=SimpleNamespace(save_user_config=AsyncMock()))
        await state.save_window_size(page, app)
        self.assertEqual(app.settings.user_config, {"window_width": 1080, "window_height": 710})
        await state.save_window_size(page, app)
        app.config_manager.save_user_config.assert_awaited_once()
        for flag in ("maximized", "minimized", "full_screen"):
            setattr(window, flag, True)
            window.width = 1920
            await state.save_window_size(page, app)
            setattr(window, flag, False)
        self.assertEqual(app.settings.user_config["window_width"], 1080)
        app.config_manager.save_user_config.assert_awaited_once()

    async def test_disabled_and_web_do_not_save(self):
        app = SimpleNamespace(settings=SimpleNamespace(user_config={"remember_window_size": False}), config_manager=SimpleNamespace(save_user_config=AsyncMock()))
        await state.save_window_size(SimpleNamespace(web=False), app)
        await state.save_window_size(SimpleNamespace(web=True), app)
        app.config_manager.save_user_config.assert_not_awaited()


class WindowEventTests(unittest.IsolatedAsyncioTestCase):
    async def test_close_with_stale_dimensions_does_not_overwrite_last_resize(self):
        tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8-sig"))
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "handle_window_event")
        namespace = {
            "Callable": Callable,
            "ft": SimpleNamespace(Page=object, WindowEventType=SimpleNamespace(RESIZED="resized", CLOSE="close")),
            "App": object,
            "save_window_size": AsyncMock(),
            "handle_app_close": AsyncMock(),
        }
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(ROOT / "main.py"), "exec"), namespace)
        page, app, overlay = object(), object(), object()
        handler = namespace["handle_window_event"](page, app, overlay)
        await handler(SimpleNamespace(type="resized"))
        namespace["save_window_size"].assert_awaited_once_with(page, app)
        namespace["save_window_size"].reset_mock()
        await handler(SimpleNamespace(type="close"))
        namespace["save_window_size"].assert_not_awaited()
        namespace["handle_app_close"].assert_awaited_once_with(page, app, overlay)


class AnnouncementTests(unittest.TestCase):
    def test_zero_one_three_and_four_announcements(self):
        cls = production_methods(ROOT / "app/ui/views/home_view.py", "HomePage", {"create_announcements_area"}, {"ft": MagicMock(), "PageBase": object})
        view = cls()
        view._ = {"announcement": "Announcements"}
        for count in (0, 1, 3, 4):
            view.app = SimpleNamespace(about=SimpleNamespace(about_config={"version_updates": [{"announcement": {"zh_CN": [{"title": "Title", "content": "Content"}] * count}}]}), language_code="zh_CN", page=SimpleNamespace(theme_mode="light"))
            self.assertIsNotNone(view.create_announcements_area())


if __name__ == "__main__":
    unittest.main()
