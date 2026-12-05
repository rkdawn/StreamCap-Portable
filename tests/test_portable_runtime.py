"""Verify portable runtime selection without changing the real process environment."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("portable_runtime", ROOT / "tools/windows_test_runtime.py")
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)


class PortableRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="portable-runtime-", dir=ROOT / ".cache")
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.exe = self.base / "中文 portable folder/StreamCap.exe"
        self.exe.parent.mkdir()
        self.env = {"APPDATA": str(self.base / "roaming"), "PATH": "original-tools"}
        patcher = patch.object(tempfile, "tempdir", tempfile.tempdir)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_nonportable_keeps_isolated_appdata(self):
        result = runtime.configure_runtime(self.exe, self.env)
        self.assertEqual(result, self.base / "roaming/StreamCap-Test")
        self.assertEqual(self.env["STREAMCAP_TEST_DATA_DIR"], str(result))

    def test_nonportable_preserves_explicit_test_override(self):
        self.env["STREAMCAP_TEST_DATA_DIR"] = str(self.base / "test-override")
        self.assertEqual(runtime.configure_runtime(self.exe, self.env), self.base / "test-override")

    def test_portable_ignores_inherited_override_and_keeps_temporary_files_local(self):
        (self.exe.parent / "portable.flag").touch()
        self.env["STREAMCAP_TEST_DATA_DIR"] = str(self.base / "wrong-location")
        result = runtime.configure_runtime(self.exe, self.env)
        self.assertEqual(result, self.exe.parent / "data")
        for key in ("TEMP", "TMP", "TMPDIR"):
            self.assertEqual(self.env[key], str(result / "tmp"))
        self.assertFalse((self.base / "roaming").exists())
        self.assertFalse((self.base / "wrong-location").exists())

    def test_bundled_tools_precede_system_tools(self):
        (self.exe.parent / "portable.flag").touch()
        for name in ("ffmpeg", "node"):
            p = self.exe.parent / "_internal" / name / f"{name}.exe"
            p.parent.mkdir(parents=True)
            p.touch()
        runtime.configure_runtime(self.exe, self.env)
        entries = self.env["PATH"].split(os.pathsep)
        self.assertEqual(entries[0], str(self.exe.parent / "_internal/ffmpeg"))
        self.assertEqual(entries[1], str(self.exe.parent / "_internal/node"))
        self.assertEqual(entries[-1], "original-tools")

    def test_noff_does_not_add_nonexistent_ffmpeg(self):
        (self.exe.parent / "portable.flag").touch()
        node = self.exe.parent / "_internal/node/node.exe"
        node.parent.mkdir(parents=True)
        node.touch()
        runtime.configure_runtime(self.exe, self.env)
        self.assertNotIn(str(self.exe.parent / "_internal/ffmpeg"), self.env["PATH"])
        self.assertIn(str(node.parent), self.env["PATH"])


if __name__ == "__main__":
    unittest.main()
