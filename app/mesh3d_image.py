"""Original LATO.2 Image-to-Mesh in an isolated runtime, not the H3 environment."""
from __future__ import annotations

import os
import subprocess
import shutil
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError

IMAGE_SUFFIXES = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
IMAGE_GPU = "rtx3090"
WEIGHTS = ("vflow.pt", "vvae.pt", "offset_head.pt", "tflow.pt", "tvae.pt", "voxel_encoder.pt")
IMAGE_TIMEOUT = 45 * 60


def image_runtime() -> tuple[Path, Path]:
    repo = Path(os.getenv("LATO_IMAGE_REPO", "/opt/ai/LATO.2-image")).expanduser().resolve()
    # Do NOT resolve the venv Python symlink: Python needs its environment path.
    python = Path(os.getenv("LATO_IMAGE_PYTHON", "/opt/ai/lato2-image-envs/lato2-image/bin/python")).expanduser().absolute()
    return repo, python


def image_runtime_ready() -> bool:
    repo, python = image_runtime()
    return (
        python.is_file() and os.access(python, os.X_OK)
        and (repo / "scripts" / "image_e2e_inference.py").is_file()
        and all((repo / "ckpt" / name).is_file() for name in WEIGHTS)
    )


def validate_image(path: Path) -> None:
    try:
        with Image.open(path) as image:
            if image.format != IMAGE_SUFFIXES.get(path.suffix.lower()):
                raise ValueError("Формат картинки не соответствует расширению файла.")
            if image.width * image.height > 24_000_000 or min(image.size) < 16:
                raise ValueError("Изображение должно быть не меньше 16×16 и не больше 24 мегапикселей.")
            if getattr(image, "n_frames", 1) != 1:
                raise ValueError("Нужно одно статичное изображение.")
            image.verify()
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValueError("Не удалось прочитать изображение PNG, JPEG или WebP.") from exc


def image_command(repo: Path, python: Path, inputs: Path, outputs: Path,
                  payload: dict[str, Any]) -> list[str]:
    return [
        str(python), "-u", str(repo / "scripts" / "image_e2e_inference.py"),
        "--image_dir", str(inputs), "--out_dir", str(outputs),
        "--vert_num", str(int(payload["vertex_count"])),
        "--seed", str(int(payload["seed"])),
        "--batch_size", "1", "--num_samples", "1",
        "--ss_steps", "25", "--ss_cfg_strength", "5.0",
        "--vflow_steps", "24", "--tflow_steps", "50", "--cfg_strength", "3.0",
    ]


def _run(command: list[str], repo: Path, env: dict[str, str], log: Path,
         timeout: int) -> None:
    # No shell, no user-controlled program or environment arguments. run() kills
    # and waits for the child on timeout before the worker releases its GPU lease.
    try:
        with log.open("ab") as stream:
            result = subprocess.run(command, cwd=repo, env=env, stdout=stream,
                                    stderr=subprocess.STDOUT, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("LATO.2 Image-to-Mesh: превышено время выполнения.") from exc
    if result.returncode:
        with log.open("rb") as stream:
            stream.seek(max(0, log.stat().st_size - 4000))
            tail = stream.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"LATO.2 Image-to-Mesh: код {result.returncode}\n{tail}")


def generate_image_glb(source: Path, stage: Path, payload: dict[str, Any],
                       gpu_target: str) -> Path:
    if gpu_target != IMAGE_GPU:
        raise RuntimeError("Image-to-Mesh пока доступен только на RTX3090.")
    if not image_runtime_ready():
        raise RuntimeError("Установите оригинальную LATO.2 Image-to-Mesh по инструкции в docs.")
    validate_image(source)
    repo, python = image_runtime()
    inputs = stage / "images"
    outputs = stage / "results"
    inputs.mkdir(parents=True, exist_ok=True)
    outputs.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, inputs / ("source" + source.suffix.lower()))
    env = os.environ.copy()
    # Same CUDA ordinal as the existing primary ComfyUI service.
    env["CUDA_VISIBLE_DEVICES"] = "0"
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONNOUSERSITE"] = "1"
    # Use the prebuilt xFormers wheel rather than compiling flash-attn.
    env["SPARSE_ATTN_BACKEND"] = "xformers"
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    log = stage / "image-inference.log"
    _run(image_command(repo, python, inputs, outputs, payload), repo, env, log, IMAGE_TIMEOUT)
    obj = outputs / "source_pred.obj"
    if not obj.is_file() or obj.stat().st_size == 0:
        with log.open("rb") as stream:
            stream.seek(max(0, log.stat().st_size - 3000))
            tail = stream.read().decode("utf-8", errors="replace")
        raise RuntimeError("LATO.2 не создала сетку с гранями.\n" + tail)
    glb = outputs / "source.glb"
    # OBJ is the upstream Y-up output. Convert without rotating or decimating.
    conversion = (
        "import sys, trimesh; "
        "m=trimesh.load(sys.argv[1], force='mesh', process=False); "
        "assert len(m.vertices)>=3 and len(m.faces)>0, 'empty mesh'; "
        "m.export(sys.argv[2], file_type='glb')"
    )
    _run([str(python), "-c", conversion, str(obj), str(glb)], repo, env, log, 120)
    return glb
