import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import run
from pipeline.relay_state import RelayRoleFailed


class ArtifactRoleCacheTest(unittest.TestCase):
    def test_video_ready_collector_copies_nonempty_video(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            source = Path(tmpdir) / "assembled.mp4"
            destination = Path(tmpdir) / "output" / "ready-video.mp4"
            source.write_bytes(b"video bytes")

            result = run._collect_ready_video(source, destination)

            self.assertEqual(result, destination)
            self.assertEqual(destination.read_bytes(), b"video bytes")

    def test_video_ready_collector_rejects_empty_video(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            source = Path(tmpdir) / "assembled.mp4"
            source.touch()

            with self.assertRaisesRegex(RuntimeError, "missing or empty"):
                run._collect_ready_video(source, Path(tmpdir) / "ready-video.mp4")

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

    def test_failed_agent_passes_fallback_artifact_to_next_agent(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "edited.json"
            state = {"completed_roles": []}

            with (
                patch("pipeline.relay_state.run_role", side_effect=RelayRoleFailed("editor unavailable")),
                patch("pipeline.relay_state.save_state"),
                patch("pipeline.reporter.report_status"),
            ):
                result = run._artifact_role(
                    state,
                    "Script Editor",
                    "youtube",
                    "test topic",
                    path,
                    lambda draft: {"unreachable": draft},
                    json.loads,
                    {"title": "Existing draft"},
                    fallback=lambda: {"title": "Existing draft"},
                )

            self.assertEqual(result, {"title": "Existing draft"})
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), result)
            self.assertIn("Script Editor", state["completed_roles"])
            self.assertIn("Script Editor", state["fallback_roles"])

    def test_final_package_fallback_requires_local_validation(self):
        package = {
            "acts": [{"narration": "We believe in God, follow conscience, and free the mind."}],
            "book_chapter_md": "God, conscience, and we are here to free the mind.",
        }

        self.assertIs(run.validate_final_package(package, "1a"), package)
        with self.assertRaisesRegex(RuntimeError, "required opening phrases missing"):
            run.validate_final_package(
                {"acts": [{"narration": "A story without the required opening."}], "book_chapter_md": ""},
                "1a",
            )


if __name__ == "__main__":
    unittest.main()
