import importlib.util
import unittest
from pathlib import Path


_SOURCE = (
    Path(__file__).resolve().parents[1]
    / "app"
    / "core"
    / "media"
    / "ffmpeg_builders"
    / "base.py"
)
_SPEC = importlib.util.spec_from_file_location("streamcap_ffmpeg_builder_base", _SOURCE)
_BASE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_BASE)


class _CommandBuilder(_BASE.FFmpegCommandBuilder):
    def build_command(self):
        return self._get_basic_ffmpeg_command()


class FFmpegCommandOptionTests(unittest.TestCase):
    def test_removed_thread_queue_option_is_not_emitted(self):
        command = _CommandBuilder(record_url="https://example.invalid/live.m3u8").build_command()

        self.assertNotIn("-thread_queue_size", command)

    def test_http_reconnect_options_are_valid_input_options(self):
        command = _CommandBuilder(record_url="https://example.invalid/live.m3u8").build_command()

        input_index = command.index("-i")
        for option, value in (
            ("-reconnect_delay_max", "60"),
            ("-reconnect_streamed", "1"),
            ("-reconnect_at_eof", "1"),
        ):
            with self.subTest(option=option):
                option_index = command.index(option)
                self.assertLess(option_index, input_index)
                self.assertEqual(command[option_index + 1], value)

    def test_reconnect_options_are_omitted_for_rtmp(self):
        command = _CommandBuilder(record_url="rtmp://example.invalid/live").build_command()

        self.assertNotIn("-reconnect_delay_max", command)
        self.assertNotIn("-reconnect_streamed", command)
        self.assertNotIn("-reconnect_at_eof", command)

    def test_headers_and_proxy_are_preserved(self):
        command = _CommandBuilder(
            record_url="https://example.invalid/live.m3u8",
            headers="Referer: https://example.invalid/\r\n",
            proxy="http://127.0.0.1:8080",
        ).build_command()

        self.assertEqual(command[command.index("-http_proxy") + 1], "http://127.0.0.1:8080")
        self.assertEqual(command[command.index("-headers") + 1], "Referer: https://example.invalid/\r\n")


if __name__ == "__main__":
    unittest.main()
