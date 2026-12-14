# /// script
# requires-python = ">=3.12"
# dependencies = ["requests"]
# ///

import argparse
import io
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

from llm_utils import llm_common as c


class FakeStdin:
    def __init__(self, data: bytes):
        self.buffer = io.BytesIO(data)

    def isatty(self):
        return False


class InputTests(unittest.TestCase):
    def ns(self, **kw):
        base = dict(message=None, clipboard=False, stdin=False)
        base.update(kw)
        return SimpleNamespace(**base)

    def test_message_and_conflict(self):
        self.assertEqual(c.resolve_input(self.ns(message="hi"), silent=True), "hi")
        with self.assertRaises(SystemExit) as cm:
            c.resolve_input(self.ns(message="a", clipboard=True), silent=True)
        self.assertEqual(cm.exception.code, 2)

    def test_clipboard_source(self):
        with patch.object(c, "read_clipboard", return_value="clip"):
            self.assertEqual(
                c.resolve_input(self.ns(clipboard=True), silent=True), "clip"
            )

    def test_auto_stdin(self):
        old = sys.stdin
        try:
            sys.stdin = FakeStdin("from-pipe\r\nsecond\r\n".encode("utf-8"))
            self.assertEqual(
                c.resolve_input(self.ns(), silent=True), "from-pipe\nsecond"
            )
        finally:
            sys.stdin = old

    def test_override(self):
        with patch.object(c, "read_clipboard", return_value="c"):
            self.assertEqual(
                c.resolve_override_input(self.ns(clipboard=True), silent=True), "c"
            )
        self.assertIsNone(c.resolve_override_input(self.ns(), silent=True))
        with self.assertRaises(SystemExit) as cm:
            c.resolve_override_input(self.ns(clipboard=True, stdin=True), silent=True)
        self.assertEqual(cm.exception.code, 2)

    def test_emit_copy(self):
        with (
            patch.object(c, "copy_to_clipboard") as copy,
            patch.object(sys, "stdout", io.StringIO()) as out,
        ):
            c.emit("result", copy=True)
        copy.assert_called_once_with("result")
        self.assertEqual(out.getvalue(), "result\n")

    def test_cli_help_options(self):
        text_parser = argparse.ArgumentParser()
        c.add_common_cli(text_parser, text_input=True)
        text_help = text_parser.format_help()
        self.assertIn("--message", text_help)
        self.assertIn("--clipboard", text_help)
        self.assertIn("--copy", text_help)
        self.assertNotIn("--stdin", text_help)

        git_parser = argparse.ArgumentParser()
        c.add_common_cli(git_parser)
        self.assertIn("--stdin", git_parser.format_help())


if __name__ == "__main__":
    unittest.main()
