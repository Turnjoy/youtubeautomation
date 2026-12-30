import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from email.message import Message
from pathlib import Path
from unittest.mock import patch
import urllib.error

import run


class DownloadFallbackTest(unittest.TestCase):
    def _http_error(self, status, body):
        return urllib.error.HTTPError(
            "https://images.example/render",
            status,
            "Image request failed",
            Message(),
            io.BytesIO(body.encode("utf-8")),
        )

    def test_payment_and_access_errors_use_local_frame_without_logging_secrets(self):
        secret = "test-api-secret-12345"
        url = f"https://images.example/render?api_key={secret}&seed=2"
        body = json.dumps({"error": "payment required", "api_key": secret})

        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "scene.jpg"
            for status in (402, 403, 429):
                with self.subTest(status=status):
                    output = io.StringIO()
                    with (
                        patch.dict(os.environ, {"GEMINI_API_KEY": secret}),
                        patch.object(run.urllib.request, "urlopen", side_effect=self._http_error(status, body)),
                        patch.object(run.subprocess, "run") as ffmpeg,
                        redirect_stdout(output),
                    ):
                        result = run.download(url, path)

                    self.assertEqual(result, path)
                    self.assertEqual(ffmpeg.call_count, 1)
                    self.assertIn(f"HTTP {status}", output.getvalue())
                    self.assertIn(
                        "https://images.example/render?api_key=%5BREDACTED%5D&seed=2",
                        output.getvalue(),
                    )
                    self.assertIn("payment required", output.getvalue())
                    self.assertIn("REDACTED", output.getvalue())
                    self.assertNotIn(secret, output.getvalue())

    def test_other_http_errors_log_sanitized_details_and_raise(self):
        secret = "test-api-secret-12345"
        url = f"https://images.example/render?api_key={secret}"
        body = json.dumps({"error": "temporary failure", "api_key": secret})
        output = io.StringIO()

        with tempfile.TemporaryDirectory() as temp_dir:
            with (
                patch.dict(os.environ, {"GEMINI_API_KEY": secret}),
                patch.object(run.urllib.request, "urlopen", side_effect=self._http_error(500, body)),
                patch.object(run.subprocess, "run") as ffmpeg,
                redirect_stdout(output),
            ):
                with self.assertRaisesRegex(RuntimeError, "HTTP 500"):
                    run.download(url, Path(temp_dir) / "scene.jpg")

        self.assertIn("temporary failure", output.getvalue())
        self.assertIn("REDACTED", output.getvalue())
        self.assertNotIn(secret, output.getvalue())
        ffmpeg.assert_not_called()


if __name__ == "__main__":
    unittest.main()
