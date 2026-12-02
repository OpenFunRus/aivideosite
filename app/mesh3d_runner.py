"""LATO.2 GPU job adapter. Keeps video workflows untouched.

Two geometry-only modes: existing ComfyUI remeshing and original LATO.2 image inference.
"""
from __future__ import annotations

import shutil
import json
import struct
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Callable

import requests

from . import db
from .comfy import ComfyUIClient, ComfyUICancelled
from .config import settings
from .mesh3d_image import IMAGE_SUFFIXES, generate_image_glb, prepare_image, prepared_path

JOB_KIND = "mesh3d_lato2"
MIN_VERTICES = 200
MAX_VERTICES = 5000
MAX_INPUT_BYTES = 100 * 1024 * 1024
MAX_RUN_SECONDS = 45 * 60


def check_glb(path: Path) -> None:
    """Reject obviously invalid/incomplete binary glTF before sending to GPU."""
    if not path.is_file() or path.stat().st_size < 20:
        raise ValueError("Нужен корректный GLB-файл.")
    with path.open("rb") as stream:
        header = stream.read(12)
    magic, version, declared_size = struct.unpack("<4sII", header)
    if magic != b"glTF" or version != 2 or declared_size != path.stat().st_size:
        raise ValueError("Неверный заголовок GLB 2.0 или размер файла.")


def workflow_for(job_id: str, staged_path: Path, payload: dict[str, Any]) -> dict[str, Any]:
    """ComfyUI API-formatted prompt, verified against LATO2Remesh INPUT_TYPES."""
    vertices = int(payload["vertex_count"])
    seed = int(payload["seed"])
    if not MIN_VERTICES <= vertices <= MAX_VERTICES:
        raise ValueError("Количество вершин должно быть от 200 до 5000.")
    if not 0 <= seed <= (2**31 - 1):
        raise ValueError("Seed должен быть от 0 до 2147483647.")
    if not staged_path.is_file():
        raise FileNotFoundError("Не найден исходный файл модели.")
    return {
        "1": {
            "class_type": "LATO2Remesh",
            "inputs": {
                "input_path": str(staged_path),
                "vertex_count": vertices,
                "seed": seed,
                "filename_prefix": f"mc3d_{job_id}",
                "vflow_steps": 24,
                "tflow_steps": 50,
                "cfg": 3.0,
                "remove_inner_walls": True,
                "rebuild_surface": True,
            },
        },
    }


def mesh3d_ready(client: ComfyUIClient) -> bool:
    try:
        r = client.session.get(f"{client.base_url}/object_info/LATO2Remesh", timeout=5)
        return r.ok and "LATO2Remesh" in r.json()
    except (requests.RequestException, ValueError):
        return False


def assets_dir() -> Path:
    return settings.data_dir / "mesh3d" / "assets"


def mesh_asset_stats(filename: str) -> dict:
    location = assets_dir() / (filename + ".json")
    try:
        return json.loads(location.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def remove_asset_files(filename: str) -> None:
    (assets_dir() / filename).unlink(missing_ok=True)
    (assets_dir() / (filename + ".json")).unlink(missing_ok=True)


def delete_result_for_job(job_id: str) -> None:
    prepared_path(settings.upload_dir, job_id).unlink(missing_ok=True)
    asset = db.mesh3d_asset_for_job(job_id)
    if asset:
        db.delete_mesh3d_asset(str(asset["id"]), str(asset["owner_id"]))
        remove_asset_files(str(asset["filename"]))


def process_mesh3d(
    job: dict[str, Any],
    comfy: ComfyUIClient,
    gpu_label: str,
    progress: Callable[[float, str], None],
    on_prompt_id: Callable[[str], None],
    should_cancel: Callable[[], bool],
) -> None:
    job_id = str(job["id"])
    payload = job["payload"]
    source = Path(str(payload["mesh_source"])).resolve()
    uploads = settings.upload_dir.resolve()
    mode = payload.get("mode", "mesh")
    if mode not in {"mesh", "image", "prepare"}:
        raise ValueError("Неизвестный режим 3D.")
    if source.parent != uploads:
        raise RuntimeError("Источник 3D-задачи находится вне каталога загрузок.")
    if mode in {"image", "prepare"}:
        if source.suffix.lower() not in IMAGE_SUFFIXES:
            raise ValueError("Нужен PNG, JPEG или WebP.")
        if not comfy.health() or not comfy.free_memory():
            raise RuntimeError("Не удалось освободить VRAM основной GPU через ComfyUI.")
        with tempfile.TemporaryDirectory(prefix="lato_image_", dir=settings.temp_dir) as work:
            if mode == "prepare":
                progress(15, "BiRefNet: удаление фона и подготовка")
                prepare_image(source, prepared_path(uploads, job_id),
                              float(payload["image_options"]["crop_padding"]), Path(work))
                progress(100, "Изображение подготовлено")
                return
            progress(15, "LATO.2: изображение → LowPoly")
            result = generate_image_glb(source, Path(work), payload, str(job.get("gpu_target")))
            progress(90, "Сохранение GLB")
            save_mesh_asset(job, result, should_cancel)
            progress(100, "LowPoly GLB готов")
        return
    if source.suffix.lower() != ".glb":
        raise ValueError("Нужен GLB.")
    check_glb(source)
    if not comfy.health() or not mesh3d_ready(comfy):
        raise RuntimeError(
            f"На {gpu_label} недоступен LATO2Remesh. Установите ComfyUI-LATO2 "
            "и перезапустите соответствующий экземпляр ComfyUI."
        )
    # This GPU lane is reserved exclusively for the current job. Unload H3
    # checkpoints cached by the same ComfyUI instance before LATO's separate
    # ~7GB CUDA process starts. A failed /free request is non-fatal.
    progress(4, "Подготовка VRAM для LATO.2")
    comfy.free_memory()
    stage = settings.comfyui_input_dir / "aivideosite3d" / job_id
    stage.mkdir(parents=True, exist_ok=True)
    staged_file = stage / "source.glb"
    prompt_id = None
    try:
        if should_cancel():
            raise ComfyUICancelled("Задача отменена.")
        shutil.copyfile(source, staged_file)
        workflow = workflow_for(job_id, staged_file, payload)
        progress(10, "LATO.2: подготовка GLB")
        resp = comfy.session.post(
            f"{comfy.base_url}/prompt",
            json={"prompt": workflow, "client_id": uuid.uuid4().hex},
            timeout=30,
        )
        if not resp.ok:
            raise RuntimeError(f"ComfyUI отклонил 3D-workflow: {resp.status_code}: {resp.text[-800:]}")
        prompt_id = str(resp.json().get("prompt_id") or "")
        if not prompt_id:
            raise RuntimeError("ComfyUI не вернул идентификатор 3D-задания.")
        on_prompt_id(prompt_id)
        started = time.monotonic()
        while True:
            if should_cancel():
                comfy.cancel_prompt(prompt_id)
                raise ComfyUICancelled("Задача отменена.")
            if time.monotonic() - started > MAX_RUN_SECONDS:
                comfy.cancel_prompt(prompt_id)
                raise TimeoutError("Генерация LATO.2 превысила 45 минут.")
            r = comfy.session.get(f"{comfy.base_url}/history/{prompt_id}", timeout=15)
            r.raise_for_status()
            record = r.json().get(prompt_id)
            if record:
                status = record.get("status") or {}
                if status.get("status_str") == "error":
                    messages = status.get("messages") or []
                    raise RuntimeError("ComfyUI: ошибка LATO.2: " + str(messages)[-900:])
                if status.get("completed"):
                    break
            progress(35, "LATO.2: перестройка геометрии")
            time.sleep(1.25)

        # The node's outputs contain a file in output/lato2. Verify its
        # exact job prefix and location before touching the local filesystem.
        output = (record.get("outputs") or {}).get("1") or {}
        candidates = output.get("files") or []
        expected_prefix = f"mc3d_{job_id}"
        valid = [
            entry for entry in candidates
            if isinstance(entry, dict)
            and entry.get("type") == "output"
            and entry.get("subfolder") == "lato2"
            and Path(str(entry.get("filename") or "")).name == str(entry.get("filename") or "")
            and str(entry.get("filename") or "").startswith(expected_prefix)
            and str(entry.get("filename") or "").endswith(".glb")
        ]
        if len(valid) != 1:
            raise RuntimeError("LATO.2 завершилась без ожидаемого файла GLB.")
        output_root = (settings.comfyui_output_dir / "lato2").resolve()
        source_result = (output_root / valid[0]["filename"]).resolve()
        if source_result.parent != output_root:
            raise RuntimeError("Недопустимый путь результата ComfyUI.")
        save_mesh_asset(job, source_result, should_cancel)
        # The result is safely copied into our independent asset library;
        # avoid accumulating a second copy in ComfyUI/output/lato2.
        source_result.unlink(missing_ok=True)
        progress(100, "LowPoly GLB готов")
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def save_mesh_asset(job: dict[str, Any], result: Path, should_cancel: Callable[[], bool]) -> None:
    job_id = str(job["id"])
    payload = job["payload"]
    check_glb(result)
    if should_cancel():
        raise ComfyUICancelled("Задача отменена.")
    asset_id = uuid.uuid4().hex
    final_name = f"{asset_id}.glb"
    folder = assets_dir()
    folder.mkdir(parents=True, exist_ok=True)
    final_path = folder / final_name
    shutil.copy2(result, final_path)
    try:
        sidecar = Path(str(result) + ".json")
        if payload.get("mode") == "image" and sidecar.is_file():
            shutil.copyfile(sidecar, Path(str(final_path) + ".json"))
        if should_cancel():
            raise ComfyUICancelled("Задача отменена.")
        db.insert_mesh3d_asset(
            asset_id=asset_id,
            job_id=job_id,
            owner_id=str(job.get("owner_id") or "user1"),
            filename=final_name,
            title=str(payload.get("title") or "LowPoly-модель"),
            vertices=int(payload["vertex_count"]),
            seed=int(payload["seed"]),
            size_bytes=final_path.stat().st_size,
        )
    except Exception:
        remove_asset_files(final_name)
        raise
