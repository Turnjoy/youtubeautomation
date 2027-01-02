import json
import os
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from agents.james import engineer


class JamesEngineerTest(unittest.TestCase):
    def test_configuration_failures_are_reported_without_code_changes(self):
        messages = (
            "Set the GitHub secret to match the Worker secret",
            "repository secrets to enable production deployment",
            "quota exceeded: RESOURCE_EXHAUSTED",
            "invalid_grant",
        )
        for message in messages:
            with self.subTest(message=message):
                self.assertTrue(engineer._is_configuration_failure(message))

    def test_source_discovery_accepts_traceback_and_worker_diagnostic_paths(self):
        logs = (
            'File "/home/runner/work/youtubeautomation/youtubeautomation/run.py", line 12\n'
            "src/worker.ts:240:18 - error TS2322"
        )
        self.assertEqual(
            [path.as_posix() for path in engineer._candidate_source_paths(logs)],
            ["run.py", "src/worker.ts"],
        )

    def test_validation_subprocess_uses_only_allowlisted_environment(self):
        variables = {
            "JAMES_GITHUB_TOKEN": "james-test-token",
            "JAMES_LLM_API_KEY": "james-test-key",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.https://example.test/.extraheader",
            "GIT_CONFIG_VALUE_0": "Authorization: test",
            "PATH": "safe-path",
            "VISIBLE_SETTING": "not-allowlisted",
        }
        with patch.dict(os.environ, variables, clear=True):
            sanitized = engineer._safe_subprocess_env()

        self.assertEqual(sanitized, {"PATH": "safe-path"})

    def test_openai_compatible_client_uses_only_james_settings(self):
        content = json.dumps({"diagnosis": "A test diagnosis.", "patch": ""})
        response_body = json.dumps({
            "choices": [{"message": {"content": content}}],
        }).encode()
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = response_body
        with (
            patch.dict(os.environ, {
                "JAMES_LLM_API_KEY": "james-test-key",
                "JAMES_LLM_BASE_URL": "https://llm.example/v1",
                "JAMES_LLM_MODEL": "test-model",
            }, clear=False),
            patch.object(engineer.urllib.request, "urlopen", return_value=response) as urlopen,
        ):
            diagnosis, patch_text = engineer._llm_patch("failure logs", [Path("src/worker.ts")])

        request = urlopen.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(request.full_url, "https://llm.example/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer james-test-key")
        self.assertEqual(payload["model"], "test-model")
        self.assertEqual((diagnosis, patch_text), ("A test diagnosis.", ""))

    def test_repair_proposal_opens_a_pull_request_against_main(self):
        created = {"html_url": "https://github.com/Turnjoy/youtubeautomation/pull/99"}
        with patch.object(engineer, "_gh_request", side_effect=[b"[]", json.dumps(created).encode()]) as request:
            url = engineer._open_pull_request("james/repair-run-42-attempt-4", 42, "A repair diagnosis.")

        self.assertEqual(url, created["html_url"])
        self.assertTrue(request.call_args_list[0].args[0].startswith("/pulls?"))
        self.assertEqual(request.call_args_list[1].args[0], "/pulls")
        self.assertEqual(request.call_args_list[1].kwargs["body"]["head"], "james/repair-run-42-attempt-4")
        self.assertEqual(request.call_args_list[1].kwargs["body"]["base"], "main")

    def test_failed_jobs_are_retried_three_times_then_stop(self):
        for attempt in (1, 2, 3):
            with (
                patch.object(engineer, "_run_logs", return_value=("Transient network failure", ["relay"])),
                patch.object(engineer, "_gh_request") as gh_request,
                patch.object(engineer, "_emit"),
            ):
                engineer.supervise(42, attempt, "failure", "")
            gh_request.assert_called_once_with("/actions/runs/42/rerun-failed-jobs", method="POST", body={})

        with (
            patch.object(engineer, "_run_logs", return_value=("Transient network failure", ["relay"])),
            patch.object(engineer, "_gh_request") as gh_request,
            patch.object(engineer, "_emit"),
        ):
            engineer.supervise(42, 4, "failure", "")
        gh_request.assert_not_called()

    def test_patch_paths_reject_workflow_changes_and_traversal(self):
        allowed = (
            "diff --git a/run.py b/run.py\n"
            "--- a/run.py\n"
            "+++ b/run.py\n"
            "@@ -1 +1 @@\n"
            "-old\n"
            "+new\n"
        )
        self.assertEqual(engineer._patch_paths(allowed), ["run.py"])
        rejected = (
            "diff --git a/.github/workflows/daily-relay.yml b/.github/workflows/daily-relay.yml\n",
            "diff --git a/../secrets.txt b/../secrets.txt\n",
        )
        for patch_text in rejected:
            with self.subTest(patch=patch_text), self.assertRaises(RuntimeError):
                engineer._patch_paths(patch_text)


if __name__ == "__main__":
    unittest.main()
