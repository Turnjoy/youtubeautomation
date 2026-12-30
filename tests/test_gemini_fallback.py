import io
import json
import os
import unittest
import urllib.error
import urllib.parse
from unittest.mock import patch

import run


class GeminiFallbackTest(unittest.TestCase):
    def setUp(self):
        run._last_gemini_call = 0.0

    def _http_error(self, code):
        body = json.dumps({"error": {"message": "free-tier quota exhausted"}}).encode()
        return urllib.error.HTTPError(
            "https://generativelanguage.googleapis.com/",
            code,
            "API error",
            None,
            io.BytesIO(body),
        )

    def _response(self, text):
        body = json.dumps({"candidates": [{"content": {"parts": [{"text": text}]}}]}).encode()
        return io.BytesIO(body)

    def test_quota_error_uses_next_supported_model(self):
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch.object(run, "read_state", return_value=("bible", {})),
            patch.object(run.time, "sleep"),
            patch.object(run.urllib.request, "urlopen", side_effect=[
                self._http_error(429),
                self._response("generated text"),
            ]) as urlopen,
        ):
            result = run.gemini("test prompt")

        self.assertEqual(result, "generated text")
        requested_models = [
            urllib.parse.urlparse(call.args[0].full_url).path.split("/models/")[1].split(":")[0]
            for call in urlopen.call_args_list
        ]
        self.assertEqual(requested_models, ["gemini-4-hydrogen", "gemini-3.8-flash"])

    def test_exhausted_free_tier_chain_fails_clearly(self):
        errors = [self._http_error(429) for _ in range(1 + len(run.GEMINI_FALLBACK_MODELS))]
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
            patch.object(run, "read_state", return_value=("bible", {})),
            patch.object(run.time, "sleep"),
            patch.object(run.urllib.request, "urlopen", side_effect=errors) as urlopen,
        ):
            with self.assertRaisesRegex(RuntimeError, "free-tier fallback chain exhausted"):
                run.gemini("test prompt")

        self.assertEqual(urlopen.call_count, len(errors))


if __name__ == "__main__":
    unittest.main()
