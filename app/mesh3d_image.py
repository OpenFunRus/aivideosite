"""Original LATO.2 Image-to-Mesh in an isolated runtime, not the H3 environment."""
from __future__ import annotations

import os
import math
import subprocess
import shutil
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, UnidentifiedImageError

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


ADAPTER = Path(__file__).with_name("lato_image_entry.py").resolve()
# name: (default, min, max, numeric type)
IMAGE_OPTIONS = {
    "ss_steps": (25, 10, 100, int),
    "ss_cfg_strength": (5.0, 0, 10, float),
    "ss_cfg_min": (0.5, 0, 1, float),
    "ss_cfg_max": (1.0, 0, 1, float),
    "ss_rescale_t": (3.0, 0.1, 10, float),
    "vflow_steps": (24, 8, 96, int),
    "cfg_strength": (3.0, 0, 10, float),
    "rescale_t": (1.0, 0.1, 10, float),
    "inference_threshold": (0.5, 0.1, 0.9, float),
    "tflow_steps": (50, 10, 150, int),
    "edge_threshold": (0.0, -0.5, 0.5, float),
    "max_ring_size": (12, 3, 24, int),
    "crop_padding": (1.2, 1.05, 1.5, float),
}


def image_options(raw):
    if not isinstance(raw, dict):
        raise ValueError("Настройки должны быть объектом JSON.")
    result = {}
    for key, (default, low, high, cast) in IMAGE_OPTIONS.items():
        value = raw.get(key, default)
        if isinstance(value, bool):
            raise ValueError(f"Недопустимый параметр {key}.")
        try:
            number = float(value)
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError(f"Недопустимый параметр {key}.") from exc
        if not math.isfinite(number) or not low <= number <= high or (cast is int and not number.is_integer()):
            raise ValueError(f"{key}: допустимо {low}–{high}.")
        result[key] = cast(number)
    for key in ("fill_open_rings", "fix_normals"):
        value = raw.get(key, True)
        if not isinstance(value, bool):
            raise ValueError(f"{key}: требуется true или false.")
        result[key] = value
    if result["ss_cfg_min"] > result["ss_cfg_max"]:
        raise ValueError("SS CFG interval: минимум больше максимума.")
    return result


def prepared_path(upload_dir: Path, job_id: str) -> Path:
    return upload_dir / f"mesh3d_cond_{job_id}.png"


def image_command(repo: Path, python: Path, inputs: Path, outputs: Path,
                  payload: dict[str, Any]) -> list[str]:
    opt = image_options(payload.get("image_options", {}))
    entry = ([str(ADAPTER), "generate", str(repo)] if payload.get("conditioned")
             else [str(repo / "scripts" / "image_e2e_inference.py")])
    command = [
        str(python), "-u", *entry,
        "--image_dir", str(inputs), "--out_dir", str(outputs),
        "--vert_num", str(int(payload["vertex_count"])),
        "--seed", str(int(payload["seed"])),
        "--batch_size", "1", "--num_samples", "1",
    ]
    for key, value in opt.items():
        if key not in {"ss_cfg_min", "ss_cfg_max", "fill_open_rings", "fix_normals"}:
            command.extend(["--" + key, str(value)])
    command.extend(["--ss_cfg_interval", str(opt["ss_cfg_min"]), str(opt["ss_cfg_max"])])
    command.append("--fill_open_rings" if opt["fill_open_rings"] else "--no-fill_open_rings")
    return command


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


def image_environment():
    env = os.environ.copy()
    env.update(CUDA_VISIBLE_DEVICES="0", PYTHONUNBUFFERED="1",
               PYTHONNOUSERSITE="1", SPARSE_ATTN_BACKEND="xformers")
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    return env


def prepare_image(source: Path, destination: Path, padding: float, stage: Path):
    validate_image(source)
    if not image_runtime_ready():
        raise RuntimeError("LATO.2 Image-to-Mesh не установлен.")
    repo, python = image_runtime()
    temporary = stage / "conditioned.png"
    _run([str(python), "-u", str(ADAPTER), "prepare", str(repo),
          str(source), str(temporary), str(padding)], repo, image_environment(),
         stage / "prepare.log", 300)
    with Image.open(temporary) as image:
        if image.mode != "RGB" or image.size != (518, 518):
            raise RuntimeError("Неожиданный формат conditioning image.")
    shutil.copyfile(temporary, destination)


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
    env = image_environment()
    log = stage / "image-inference.log"
    _run(image_command(repo, python, inputs, outputs, payload), repo, env, log, IMAGE_TIMEOUT)
    if payload.get("conditioned"):
        with Image.open(source) as expected, Image.open(outputs / "source_cond.png") as actual:
            if expected.size != actual.size or ImageChops.difference(expected.convert("RGB"), actual.convert("RGB")).getbbox():
                raise RuntimeError("LATO.2 получила не то изображение, которое было подготовлено.")
    obj = outputs / "source_pred.obj"
    if not obj.is_file() or obj.stat().st_size == 0:
        with log.open("rb") as stream:
            stream.seek(max(0, log.stat().st_size - 3000))
            tail = stream.read().decode("utf-8", errors="replace")
        raise RuntimeError("LATO.2 не создала сетку с гранями.\n" + tail)
    glb = outputs / "source.glb"
    # OBJ is the upstream Y-up output. Convert without rotating or decimating.
    conversion = (
        "import sys, json, numpy as np, trimesh; "
        "m=trimesh.load(sys.argv[1], force='mesh', process=False); "
        "assert len(m.vertices)>=3 and len(m.faces)>0, 'empty mesh'; "
        "trimesh.repair.fix_normals(m, multibody=True) if sys.argv[3]=='1' else None; "
        "m.export(sys.argv[2], file_type='glb'); "
        "counts=np.bincount(m.edges_unique_inverse); "
        "stats=dict(vertices=int(len(m.vertices)), triangles=int(len(m.faces)), "
        "open_edges=int(np.count_nonzero(counts==1)), "
        "nonmanifold_edges=int(np.count_nonzero(counts>2)), "
        "winding_consistent=bool(m.is_winding_consistent), watertight=bool(m.is_watertight)); "
        "open(sys.argv[2]+'.json','w').write(json.dumps(stats))"
    )
    _run([str(python), "-c", conversion, str(obj), str(glb),
          "1" if image_options(payload.get("image_options", {}))["fix_normals"] else "0"],
         repo, env, log, 120)
    return glb
