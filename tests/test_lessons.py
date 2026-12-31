import contextlib
import io
import json
import unittest
import urllib.error
from unittest.mock import patch

from pipeline import lessons


class SharedLessonsTest(unittest.TestCase):
    def setUp(self):
        self.previous_lessons = lessons._active_lessons
        self.previous_attempted = lessons._load_attempted
        lessons._active_lessons = ()
        lessons._load_attempted = False

    def tearDown(self):
        lessons._active_lessons = self.previous_lessons
        lessons._load_attempted = self.previous_attempted

    def test_loads_global_and_matching_agent_rules_into_system_prompt(self):
        response = io.BytesIO(json.dumps({
            "lessons": [
                {"target": "all", "message": "Keep claims evidence-based.", "enabled": True},
                {"target": "Script Critic", "message": "Flag vague conclusions.", "enabled": True},
                {"target": "Script Editor", "message": "Use shorter sentences.", "enabled": True},
                {"target": "Script Critic", "message": "Ignore this paused rule.", "enabled": False},
            ]
        }).encode())
        with (
            patch.dict("os.environ", {"WORKER_URL": "https://worker.example", "DASHBOARD_TOKEN": "test-token"}),
            patch("pipeline.lessons.urllib.request.urlopen", return_value=response),
        ):
            lessons.load_active_lessons()

        with lessons.agent_prompt_context("Script Critic"):
            critic_prompt = lessons.system_prompt_with_lessons("Base system prompt")
        with lessons.agent_prompt_context("Script Editor"):
            editor_prompt = lessons.system_prompt_with_lessons("Base system prompt")

        self.assertIn("Keep claims evidence-based.", critic_prompt)
        self.assertIn("Flag vague conclusions.", critic_prompt)
        self.assertNotIn("Use shorter sentences.", critic_prompt)
        self.assertNotIn("Ignore this paused rule.", critic_prompt)
        self.assertIn("Keep claims evidence-based.", editor_prompt)
        self.assertIn("Use shorter sentences.", editor_prompt)
        self.assertNotIn("Flag vague conclusions.", editor_prompt)

    def test_worker_unavailable_warns_and_leaves_prompt_unchanged(self):
        output = io.StringIO()
        with (
            patch.dict("os.environ", {"WORKER_URL": "https://worker.example", "DASHBOARD_TOKEN": "test-token"}),
            patch("pipeline.lessons.urllib.request.urlopen", side_effect=urllib.error.URLError("offline")),
            contextlib.redirect_stdout(output),
        ):
            lessons.load_active_lessons()

        with lessons.agent_prompt_context("Documentary Scriptwriter"):
            prompt = lessons.system_prompt_with_lessons("Base system prompt")

        self.assertIn("Warning: shared lessons unavailable", output.getvalue())
        self.assertEqual(prompt, "Base system prompt")


if __name__ == "__main__":
    unittest.main()
