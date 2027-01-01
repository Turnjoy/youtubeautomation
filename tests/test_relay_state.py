import unittest

from pipeline.relay_state import _apply_remote


class RelayStateTest(unittest.TestCase):
    def test_retrying_media_generation_invalidates_ready_video_collector(self):
        state = {
            "completed_roles": ["Voice Producer", "Video Assembler", "Video Ready Collector", "YouTube Uploader"],
            "fallback_roles": [],
            "remote_revision": 0,
        }

        _apply_remote(state, {"revision": 1, "action": "retry_role", "role": "Voice Producer"})

        self.assertNotIn("Video Assembler", state["completed_roles"])
        self.assertNotIn("Video Ready Collector", state["completed_roles"])
        self.assertNotIn("YouTube Uploader", state["completed_roles"])
        self.assertEqual(state["requested_role"], "Voice Producer")

    def test_retrying_collector_keeps_assembled_video_checkpoint(self):
        state = {
            "completed_roles": ["Video Assembler", "Video Ready Collector", "YouTube Uploader"],
            "fallback_roles": [],
            "remote_revision": 0,
        }

        _apply_remote(state, {"revision": 1, "action": "retry_role", "role": "Video Ready Collector"})

        self.assertIn("Video Assembler", state["completed_roles"])
        self.assertNotIn("Video Ready Collector", state["completed_roles"])
        self.assertIn("YouTube Uploader", state["completed_roles"])

    def test_retrying_assembler_invalidates_collector_and_uploader(self):
        state = {
            "completed_roles": ["Video Assembler", "Video Ready Collector", "YouTube Uploader"],
            "fallback_roles": [],
            "remote_revision": 0,
        }

        _apply_remote(state, {"revision": 1, "action": "retry_role", "role": "Video Assembler"})

        self.assertNotIn("Video Assembler", state["completed_roles"])
        self.assertNotIn("Video Ready Collector", state["completed_roles"])
        self.assertNotIn("YouTube Uploader", state["completed_roles"])
        self.assertEqual(state["requested_role"], "Video Assembler")


if __name__ == "__main__":
    unittest.main()
