import os
import unittest
from unittest.mock import patch

from pipeline import james_engineer


class JamesEngineerTest(unittest.TestCase):
    def test_configuration_failures_are_reported_without_code_patch(self):
        messages = (
            "GitHub Secret YOUTUBE_CLIENT_SECRET_JSON is required",
            "CLOUDFLARE_API_TOKEN is required",
            "Set the CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID repository secrets to enable production deployment.",
            "Gemini free-tier fallback chain exhausted: RESOURCE_EXHAUSTED",
            "invalid_grant",
        )
        for message in messages:
            with self.subTest(message=message):
                self.assertTrue(james_engineer._is_configuration_failure(message))

    def test_source_discovery_accepts_traceback_and_worker_diagnostic_paths(self):
        logs = (
            'File "/home/runner/work/youtubeautomation/youtubeautomation/run.py", line 12\n'
            "src/worker.ts:240:18 - error TS2322"
        )
        self.assertEqual(
            [path.as_posix() for path in james_engineer._candidate_source_paths(logs)],
            ["run.py", "src/worker.ts"],
        )

    def test_validation_subprocess_drops_tokens_and_git_config_overrides(self):
        variables = {
            "GITHUB_TOKEN": "test-token-value",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.https://example.test/.extraheader",
            "GIT_CONFIG_VALUE_0": "Authorization: test",
            "VISIBLE_SETTING": "keep",
        }
        with patch.dict(os.environ, variables, clear=False):
            sanitized = james_engineer._safe_subprocess_env()

        self.assertNotIn("GITHUB_TOKEN", sanitized)
        self.assertNotIn("GIT_CONFIG_COUNT", sanitized)
        self.assertNotIn("GIT_CONFIG_KEY_0", sanitized)
        self.assertNotIn("GIT_CONFIG_VALUE_0", sanitized)
        self.assertEqual(sanitized["VISIBLE_SETTING"], "keep")

    def test_missing_credentials_are_reported_without_rerunning(self):
        with (
            patch.object(james_engineer, "_run_logs", return_value=(
                "GitHub Secret YOUTUBE_CLIENT_SECRET_JSON is required", ["relay"]
            )),
            patch.object(james_engineer, "_gh_request") as gh_request,
            patch.object(james_engineer, "_report") as report,
        ):
            james_engineer.supervise(42, 1, "failure", "")

        gh_request.assert_not_called()
        self.assertEqual(report.call_args.args[0], "failed")
        self.assertIn("did not modify code", report.call_args.args[1])

    def test_failed_jobs_are_retried_three_times_then_stop(self):
        for attempt in (1, 2, 3):
            with (
                patch.object(james_engineer, "_run_logs", return_value=("Transient network failure", ["relay"])),
                patch.object(james_engineer, "_gh_request") as gh_request,
                patch.object(james_engineer, "_report"),
            ):
                james_engineer.supervise(42, attempt, "failure", "")
            gh_request.assert_called_once_with("/actions/runs/42/rerun-failed-jobs", method="POST", body={})

        with (
            patch.object(james_engineer, "_run_logs", return_value=("Transient network failure", ["relay"])),
            patch.object(james_engineer, "_gh_request") as gh_request,
            patch.object(james_engineer, "_report"),
        ):
            james_engineer.supervise(42, 4, "failure", "")
        gh_request.assert_not_called()

    def test_only_project_source_files_are_patchable(self):
        patch = (
            "diff --git a/run.py b/run.py\n"
            "--- a/run.py\n"
            "+++ b/run.py\n"
            "@@ -1 +1 @@\n"
            "-old\n"
            "+new\n"
        )
        self.assertEqual(james_engineer._patch_paths(patch), ["run.py"])

        forbidden = patch.replace("a/run.py b/run.py", "a/.github/workflows/daily-relay.yml b/.github/workflows/daily-relay.yml")
        with self.assertRaisesRegex(RuntimeError, "protected path"):
            james_engineer._patch_paths(forbidden)

    def test_patch_rejects_path_traversal_and_renames(self):
        traversal = "diff --git a/../secrets.txt b/../secrets.txt\n"
        rename = "diff --git a/run.py b/pipeline/run.py\n"

        for patch in (traversal, rename):
            with self.subTest(patch=patch), self.assertRaises(RuntimeError):
                james_engineer._patch_paths(patch)


if __name__ == "__main__":
    unittest.main()
