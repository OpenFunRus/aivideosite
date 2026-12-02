"""Offline regression checks for LATO.2 queue/workflow; no GPU or ComfyUI needed."""
import os
import struct
import tempfile
import unittest
import uuid
from pathlib import Path

_testdir = tempfile.TemporaryDirectory(prefix="aivideosite-mesh3d-test-")
os.environ.setdefault("DATA_DIR", _testdir.name)

from app import db  # noqa: E402
from app.main import app  # noqa: E402
from app.mesh3d_runner import JOB_KIND, check_glb, workflow_for
from app.mesh3d_image import image_command, validate_image, image_options
from PIL import Image  # noqa: E402


def fake_glb(path: Path) -> None:
    payload = b'{"asset":{"version":"2.0"}}'
    pad = b" " * ((4 - len(payload) % 4) % 4)
    chunk = payload + pad
    data = struct.pack("<4sII", b"glTF", 2, 20 + len(chunk))
    data += struct.pack("<I4s", len(chunk), b"JSON") + chunk
    path.write_bytes(data)


class Mesh3DTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init_db()

    def test_api_routes_registered_without_legacy_video_routes(self):
        names = {route.path for route in app.routes}
        self.assertIn("/api/mesh3d/state", names)
        self.assertIn("/api/mesh3d/generate", names)
        self.assertIn("/api/mesh3d/prepared/{job_id}", names)
        self.assertIn("/api/mesh3d/assets/{asset_id}/file", names)
        self.assertIn("/api/v2/generate", names)
        self.assertIn("/api/v2/audio", names)

    def test_lato_workflow_matches_node_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "one.glb"
            fake_glb(path)
            check_glb(path)
            job_id = uuid.uuid4().hex
            data = workflow_for(job_id, path, {"vertex_count": 1600, "seed": 42})
            node = data["1"]
            self.assertEqual(node["class_type"], "LATO2Remesh")
            self.assertEqual(node["inputs"]["vertex_count"], 1600)
            self.assertEqual(node["inputs"]["seed"], 42)
            self.assertTrue(node["inputs"]["rebuild_surface"])
            self.assertTrue(node["inputs"]["remove_inner_walls"])
            self.assertEqual(node["inputs"]["input_path"], str(path))
            self.assertIn(job_id, node["inputs"]["filename_prefix"])

    def test_image_command_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.png"
            Image.new("RGB", (64, 64), "white").save(source)
            validate_image(source)
            cmd = image_command(root, root / "bin/python", root / "images",
                                root / "results", {"vertex_count": 1600, "seed": 42})
            self.assertEqual(cmd[2], str(root / "scripts/image_e2e_inference.py"))
            self.assertEqual(cmd[cmd.index("--vert_num") + 1], "1600")
            self.assertEqual(cmd[cmd.index("--seed") + 1], "42")
            source.write_bytes(b"not an image")
            with self.assertRaises(ValueError):
                validate_image(source)

    def test_advanced_conditioned_command(self):
        opt = image_options({"ss_steps": 40, "fill_open_rings": False})
        self.assertEqual(opt["ss_steps"], 40)
        root = Path("/tmp/lato")
        cmd = image_command(root, root / "python", root / "in", root / "out",
                            {"vertex_count": 600, "seed": 42, "conditioned": True, "image_options": opt})
        self.assertIn("generate", cmd)
        self.assertIn("--no-fill_open_rings", cmd)
        self.assertEqual(cmd[cmd.index("--ss_steps")+1], "40")
        for raw in ({"ss_steps": 1000}, {"crop_padding": float("nan")},
                    {"ss_cfg_min": 0.9, "ss_cfg_max": 0.2}, {"fill_open_rings": "false"}):
            with self.assertRaises(ValueError):
                image_options(raw)

    def test_invalid_glb_and_vertex_count_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "one.glb"
            path.write_bytes(b"not-a-glb")
            with self.assertRaises(ValueError):
                check_glb(path)
            fake_glb(path)
            for count in (0, 100, 5500):
                with self.assertRaises(ValueError):
                    workflow_for("id", path, {"vertex_count": count, "seed": 42})
            with self.assertRaises(ValueError):
                workflow_for("id", path, {"vertex_count": 1500, "seed": -2})

    def test_mesh_jobs_use_gpu_lane_but_assets_are_separate(self):
        job_id = uuid.uuid4().hex
        owner = "meshtest_" + uuid.uuid4().hex[:8]
        db.enqueue_job(
            job_id, JOB_KIND, {"title": "LowPoly", "vertex_count": 1500, "seed": 42},
            owner_id=owner, gpu_target="rtx3090",
        )
        claimed = db.claim_next_job({"generate", JOB_KIND}, gpu_target="rtx3090")
        self.assertIsNotNone(claimed)
        self.assertEqual(claimed["id"], job_id)
        self.assertEqual(claimed["kind"], JOB_KIND)
        asset_id = uuid.uuid4().hex
        db.insert_mesh3d_asset(
            asset_id=asset_id, job_id=job_id, owner_id=owner,
            filename=asset_id + ".glb", title="LowPoly", vertices=1500, seed=42, size_bytes=123,
        )
        self.assertIsNone(db.get_mesh3d_asset(asset_id, "other_user"))
        self.assertEqual(db.get_mesh3d_asset(asset_id, owner)["title"], "LowPoly")
        self.assertEqual(len(db.list_mesh3d_assets(owner)), 1)
        self.assertTrue(db.delete_mesh3d_asset(asset_id, owner))
        db.mark_cancelled(job_id)


if __name__ == "__main__":
    unittest.main()
