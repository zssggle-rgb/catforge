import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from response_cache import ValidatedResponses


class ValidatedResponsesTests(unittest.TestCase):
    def test_only_verified_same_prompt_and_provider_reuses_the_answer(self):
        with tempfile.TemporaryDirectory() as folder:
            provider = Mock(return_value={"notes": {}})
            responses = ValidatedResponses(Path(folder), provider, "version-1")
            model = {"model_provider": "deepseek", "model": "deepseek-flash"}
            responses.call("same prompt", model)
            responses.call("same prompt", model)
            self.assertEqual(provider.call_count, 2)
            responses.validated()
            responses.call("same prompt", model)
            self.assertEqual(provider.call_count, 2)
            responses.call("edited prompt", model)
            responses.call("same prompt", dict(model, model="different-model"))
            self.assertEqual(provider.call_count, 4)
