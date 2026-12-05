import asyncio
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def _load_downloader_module():
    """Load the downloader with tiny dependency stubs without polluting imports."""
    fake_modules = {}
    for name in (
        "streamcap_test",
        "streamcap_test.app",
        "streamcap_test.app.utils",
        "streamcap_test.app.core",
        "streamcap_test.app.core.media",
    ):
        package = types.ModuleType(name)
        package.__path__ = []
        fake_modules[name] = package

    logger_module = types.ModuleType("streamcap_test.app.utils.logger")
    logger_module.logger = types.SimpleNamespace(
        info=lambda *args, **kwargs: None,
        error=lambda *args, **kwargs: None,
        success=lambda *args, **kwargs: None,
    )
    fake_modules[logger_module.__name__] = logger_module
    fake_modules["aiofiles"] = types.ModuleType("aiofiles")
    fake_modules["httpx"] = types.ModuleType("httpx")

    source = ROOT / "app" / "core" / "media" / "direct_downloader.py"
    name = "streamcap_test.app.core.media.direct_downloader"
    spec = importlib.util.spec_from_file_location(name, source)
    module = importlib.util.module_from_spec(spec)
    fake_modules[name] = module
    with patch.dict(sys.modules, fake_modules):
        spec.loader.exec_module(module)
    return module


_DOWNLOADER_MODULE = _load_downloader_module()


class _Response:
    def __init__(self, status_code):
        self.status_code = status_code
        self.history = []
        self.url = "https://example.invalid/live.flv"

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def aiter_bytes(self, chunk_size):
        if False:
            yield b""


class _Client:
    def __init__(self, response):
        self.response = response

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    def stream(self, *args, **kwargs):
        return self.response


class DirectDownloaderErrorTests(unittest.TestCase):
    def _new_downloader(self):
        return _DOWNLOADER_MODULE.DirectStreamDownloader(
            "https://example.invalid/live.flv",
            str(ROOT / "tmp" / "direct-downloader-test" / "live.flv"),
        )

    def test_non_success_http_status_is_reported_as_failure(self):
        _DOWNLOADER_MODULE.httpx.AsyncClient = lambda **kwargs: _Client(_Response(403))
        downloader = self._new_downloader()

        with patch.object(_DOWNLOADER_MODULE.os, "makedirs"):
            asyncio.run(downloader._download_stream())

        self.assertEqual(downloader.error, "HTTP 403")

    def test_network_exception_is_reported_as_failure(self):
        class BrokenClient(_Client):
            def stream(self, *args, **kwargs):
                raise OSError("network unavailable")

        _DOWNLOADER_MODULE.httpx.AsyncClient = lambda **kwargs: BrokenClient(None)
        downloader = self._new_downloader()

        with patch.object(_DOWNLOADER_MODULE.os, "makedirs"):
            asyncio.run(downloader._download_stream())

        self.assertEqual(downloader.error, "network unavailable")


if __name__ == "__main__":
    unittest.main()
