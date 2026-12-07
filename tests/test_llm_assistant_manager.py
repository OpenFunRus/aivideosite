"""GPU model residency and reservation tests; no CUDA or ComfyUI needed."""
import unittest
from unittest.mock import Mock, patch

from app import llm_assistant_manager as manager


class ModelResidencyTests(unittest.TestCase):
    def setUp(self):
        self.m = manager.AssistantManager()
        self.idle = {gpu["comfy"]: True for gpu in manager.GPU_TARGETS}
        self.calls = []
        self.children = []

        def start(gpu):
            child = Mock()
            child.poll.return_value = None
            child.wait.side_effect = lambda **kwargs: setattr(child.poll, "return_value", 0)
            self.children.append(child)
            self.calls.append(gpu["index"])
            self.m.process = child
            self.m.assistant_gpu = gpu["index"]
            self.m.target = gpu["label"]

        self.start = patch.object(self.m, "_start_child", side_effect=start).start()
        patch.object(manager, "_comfy_idle", side_effect=lambda url: self.idle[url]).start()
        self.addCleanup(patch.stopall)

    def test_release_keeps_model_and_reuses_same_process(self):
        self.m.acquire_assistant("a")
        state = self.m.release_assistant("a")
        self.assertTrue(state["assistant_loaded"])
        self.assertFalse(state["assistant_active"])
        self.assertTrue(state["slots"][1]["available"])
        self.assertTrue(state["slots"][1]["assistant_loaded"])
        self.m.acquire_assistant("b")
        self.m.release_assistant("a")
        self.assertEqual(self.m.assistant_request_id, "b")
        self.assertEqual(self.calls, [1])
        self.children[0].terminate.assert_not_called()

    def test_video_on_other_gpu_does_not_evict(self):
        self.m.acquire_assistant("a")
        self.m.release_assistant("a")
        self.m.reserve_video(0, "video")
        self.m.release_video(0, "video")
        self.children[0].terminate.assert_not_called()
        self.assertTrue(self.m.status()["assistant_loaded"])

    def test_video_on_same_gpu_evicts_only_idle_model(self):
        self.m.acquire_assistant("a")
        with self.assertRaises(manager.ResourceBusy):
            self.m.reserve_video(1, "video")
        self.children[0].terminate.assert_not_called()
        self.m.release_assistant("a")
        state = self.m.reserve_video(1, "video")
        self.children[0].terminate.assert_called_once()
        self.assertFalse(state["assistant_loaded"])
        self.assertEqual(state["slots"][1]["busy_kind"], "video")
        self.m.release_video(1, "video")
        self.assertFalse(self.m.status()["assistant_loaded"])
        self.assertEqual(self.calls, [1])
        self.m.acquire_assistant("b")
        self.assertEqual(self.calls, [1, 1])

    def test_reuse_primary_after_secondary_becomes_free(self):
        self.m.reserve_video(1, "video")
        self.m.acquire_assistant("a")
        self.m.release_assistant("a")
        self.m.release_video(1, "video")
        self.m.acquire_assistant("b")
        self.assertEqual(self.calls, [0])

    def test_no_cpu_fallback_when_both_gpus_reserved(self):
        self.m.reserve_video(0, "v0")
        self.m.reserve_video(1, "v1")
        with self.assertRaises(manager.ResourceBusy):
            self.m.acquire_assistant("a")
        self.start.assert_not_called()

    def test_dead_idle_model_is_reaped(self):
        self.m.acquire_assistant("a")
        self.m.release_assistant("a")
        self.children[0].poll.return_value = 1
        self.assertFalse(self.m.status()["assistant_loaded"])
        self.m.acquire_assistant("b")
        self.assertEqual(self.calls, [1, 1])

    def test_sync_preserves_idle_model_unless_gpu_conflicts(self):
        self.m.acquire_assistant("a")
        self.m.release_assistant("a")
        self.m.sync_video([{"gpu": 0, "reservation_id": "v0"}])
        self.children[0].terminate.assert_not_called()
        self.m.sync_video([{"gpu": 1, "reservation_id": "v1"}])
        self.children[0].terminate.assert_called_once()
        self.assertFalse(self.m.status()["assistant_loaded"])


if __name__ == "__main__":
    unittest.main()
