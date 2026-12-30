import json
import tempfile
import unittest
from pathlib import Path

import run


class ArtifactRoleCacheTest(unittest.TestCase):
    def test_completed_json_artifact_is_decoded_from_text(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "draft.json"
            path.write_text(json.dumps({"title": "Cached draft"}), encoding="utf-8")
            state = {"completed_roles": ["Documentary Scriptwriter"]}

            result = run._artifact_role(
                state,
                "Documentary Scriptwriter",
                "youtube",
                "origin",
                path,
                lambda: None,
                json.loads,
            )

            self.assertEqual(result, {"title": "Cached draft"})

    def test_completed_text_artifact_is_decoded_with_text_reader(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "critique.txt"
            path.write_text("Cached critique", encoding="utf-8")
            state = {"completed_roles": ["Script Critic"]}

            result = run._artifact_role(
                state,
                "Script Critic",
                "youtube",
                "origin",
                path,
                lambda: None,
                run._read_text,
            )

            self.assertEqual(result, "Cached critique")


if __name__ == "__main__":
    unittest.main()
