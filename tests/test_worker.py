"""Dispatcher regression checks without GPUs or ComfyUI."""
import os
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

_test_data = tempfile.TemporaryDirectory(prefix="aivideosite-worker-test-")
os.environ.setdefault("DATA_DIR", _test_data.name)

from app import worker as w


class DispatcherTests(unittest.TestCase):
    def test_dispatcher_recovers_after_sqlite_error(self):
        dispatcher = w.JobWorker()
        job = {"id": "queued-job", "kind": "generate"}

        def dispatch_job(*args):
            dispatcher.stop()

        with (
            patch.object(w.db, "claim_next_job", side_effect=[
                sqlite3.OperationalError("database is locked"), job, None, None
            ]) as claim,
            patch.object(dispatcher, "_start_gpu_job", side_effect=dispatch_job) as start,
            self.assertLogs("app.worker", level="ERROR") as logs,
        ):
            dispatcher.start()
            try:
                dispatcher.join(timeout=5)
                self.assertFalse(dispatcher.is_alive())
                self.assertEqual(claim.call_count, 4)
                start.assert_called_once_with(dispatcher._gpu_lanes[0], job)
                self.assertTrue(any("iteration failed" in line for line in logs.output))
            finally:
                dispatcher.stop()
                dispatcher.join(timeout=2)

    def test_failed_thread_start_releases_gpu_slot(self):
        dispatcher = w.JobWorker()
        lane = dispatcher._gpu_lanes[0]
        job = {"id": "job", "kind": "generate"}
        with (
            patch.object(threading.Thread, "start", side_effect=RuntimeError("cannot start thread")),
            patch.object(w.db, "is_cancel_requested", return_value=False),
            patch.object(w.db, "fail_job") as fail,
            patch.object(w, "_release_video_reservation") as release,
            self.assertLogs("app.worker", level="ERROR"),
        ):
            dispatcher._start_gpu_job(lane, job)
        self.assertFalse(lane["busy"])
        self.assertIsNone(lane["job_id"])
        self.assertFalse(dispatcher._active_threads)
        self.assertFalse(dispatcher._job_clients)
        fail.assert_called_once()
        release.assert_called_once_with(0, "job")

    def test_mesh_cleanup_error_does_not_leave_gpu_busy(self):
        dispatcher = w.JobWorker()
        lane = dispatcher._gpu_lanes[0]
        job = {"id": "mesh-job", "kind": w.MESH3D_KIND}
        lane["busy"] = True
        lane["job_id"] = job["id"]
        dispatcher._job_clients[job["id"]] = lane["client"]
        dispatcher._active_threads.add(threading.current_thread())
        with (
            patch.object(w.db, "update_job"),
            patch.object(dispatcher, "_process", return_value=None),
            patch.object(w.db, "is_cancel_requested", return_value=False),
            patch.object(w.db, "complete_job", return_value=True),
            patch.object(w.db, "get_job", side_effect=sqlite3.OperationalError("database is locked")),
            patch.object(w, "_release_video_reservation") as release,
            self.assertLogs("app.worker", level="ERROR"),
        ):
            dispatcher._run_claimed_job(job, lane["client"], lane["label"], lane)
        self.assertFalse(lane["busy"])
        self.assertIsNone(lane["job_id"])
        self.assertFalse(dispatcher._active_threads)
        self.assertFalse(dispatcher._job_clients)
        release.assert_called_once_with(0, "mesh-job")


if __name__ == "__main__":
    unittest.main()
