import io
import json
import os
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from model_api import deepseek
from profile_engine import ProviderUnavailable, RateLimited


class DeepSeekTests(unittest.TestCase):
    config = {"model": "deepseek-flash", "timeout_seconds": 20}

    @patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test-only"})
    @patch("model_api.request.build_opener")
    def test_accepts_json_only_reply(self, factory):
        stream = io.BytesIO(json.dumps({"choices": [{"finish_reason":"stop", "message":{"content":"{\"ok\":true}"}}]}).encode())
        send = factory.return_value.open
        send.return_value = stream
        self.assertEqual(deepseek("返回 JSON", self.config), {"ok": True})
        self.assertEqual(json.loads(send.call_args.args[0].data)["response_format"], {"type": "json_object"})
        self.assertEqual(json.loads(send.call_args.args[0].data)["thinking"]["type"], "disabled")
        send.return_value = io.BytesIO(json.dumps({
            "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}]}).encode())
        deepseek("返回 JSON", dict(self.config, reasoning=True))
        self.assertEqual(json.loads(send.call_args.args[0].data)["thinking"]["type"], "enabled")

    @patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test-only"})
    @patch("model_api.request.build_opener")
    def test_billing_or_rate_limit_are_reported_to_scheduler(self, factory):
        for code, failure in ((402, ProviderUnavailable), (429, RateLimited)):
            factory.return_value.open.side_effect = HTTPError("https://example.org", code, "private", None, None)
            with self.assertRaisesRegex(failure, str(code)):
                deepseek("return a JSON object", self.config)
