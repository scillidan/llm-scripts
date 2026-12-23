# /// script
# requires-python = ">=3.12"
# dependencies = ["requests"]
# ///

import json
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

from llm_utils import llm_common as c


class KimiTests(unittest.TestCase):
    def test_backend_routing(self):
        self.assertEqual(c.llm_backend("deepseek-flash"), "deepseek")
        self.assertEqual(c.llm_backend("kimi-k3.2-flash"), "kimi")
        self.assertEqual(c.llm_backend("k3.2-flash"), "kimi")
        self.assertEqual(c.llm_backend("kimi"), "kimi")
        self.assertEqual(c.llm_backend("gemma"), "llamacpp")

    def test_defaults_and_url(self):
        resp = MagicMock()
        resp.json.return_value = {
            "choices": [{"message": {"content": " ok "}, "finish_reason": "stop"}]
        }
        env = {k: v for k, v in os.environ.items() if "KIMI" not in k}
        env["KIMI_API_KEY"] = "test-key"
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(c.requests, "post", return_value=resp) as post,
        ):
            text = c.call_llm("hi", "kimi", None, 10)
        self.assertEqual(text, "ok")
        url = post.call_args.args[0]
        payload = json.loads(post.call_args.kwargs["data"].decode("utf-8"))
        self.assertEqual(url, "https://api.kimi.com/coding/v1/chat/completions")
        self.assertEqual(payload["model"], "k3.2-flash")
        self.assertNotIn("thinking", payload)
        self.assertNotIn("temperature", payload)
        self.assertNotIn("max_tokens", payload)
        self.assertEqual(
            post.call_args.kwargs["headers"]["Authorization"], "Bearer test-key"
        )

    def test_base_url_env_and_missing_key(self):
        env = {k: v for k, v in os.environ.items() if "KIMI" not in k}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(RuntimeError):
                c.call_kimi("hi", "kimi-k3.2-flash", None, 10)
        env["KIMI_API_KEY"] = "k"
        env["KIMI_BASE_URL"] = "https://example.test/v1/"
        resp = MagicMock()
        resp.json.return_value = {
            "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]
        }
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(c.requests, "post", return_value=resp) as post,
        ):
            c.call_kimi("hi", "kimi-k3.2-flash", None, 10)
        self.assertEqual(
            post.call_args.args[0], "https://example.test/v1/chat/completions"
        )


if __name__ == "__main__":
    unittest.main()
