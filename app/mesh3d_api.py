"""Authenticated 3D mesh workbench API; reuse existing GPU reservations and SQLite jobs."""
from __future__ import annotations

import asyncio
import json
import shutil
import uuid
from pathlib import Path
from typing import Callable

from fastapi import Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from . import db
from .comfy import ComfyUIClient
from .config import settings
from .mesh3d_image import IMAGE_GPU, IMAGE_SUFFIXES, image_runtime_ready, validate_image, image_options, prepared_path
from .mesh3d_runner import (
    JOB_KIND, MAX_INPUT_BYTES, MAX_VERTICES, MIN_VERTICES,
    assets_dir, check_glb, mesh3d_ready, mesh_asset_stats, remove_asset_files,
)


def register_mesh3d_routes(
    app,
    require_user: Callable,
    validate_gpu: Callable,
    reserve_gpu: Callable,
    release_gpu: Callable,
) -> None:
    """Register after app/main.py has defined auth and its GPU lease helpers."""

    @app.get("/api/mesh3d/state")
    async def mesh3d_state(owner_id: str = Depends(require_user)):
        jobs = []
        for job in db.list_jobs(150, owner_id=owner_id):
            if job["kind"] != JOB_KIND:
                continue
            payload = job.get("payload") or {}
            jobs.append({
                "id": job["id"], "status": job["status"], "error": job.get("error"),
                "stage": job.get("stage"), "progress": job.get("progress"),
                "gpu_target": job.get("gpu_target"), "created_at": job.get("created_at"),
                "payload": {
                    "title": payload.get("title"), "mode": payload.get("mode", "mesh"),
                    "vertex_count": payload.get("vertex_count"), "seed": payload.get("seed"),
                    "image_options": payload.get("image_options"),
                },
            })
        return {
            "jobs": jobs[:70],
            "image_ready": image_runtime_ready(),
            "assets": [
                {**asset, "stats": mesh_asset_stats(asset["filename"]),
                 "url": f"/api/mesh3d/assets/{asset['id']}/file"}
                for asset in db.list_mesh3d_assets(owner_id)
            ],
        }

    @app.post("/api/mesh3d/generate")
    async def mesh3d_generate(
        source: UploadFile | None = File(None),
        prepared_id: str = Form(""),
        options: str = Form("{}"),
        mode: str = Form("mesh"),
        title: str = Form("LowPoly-модель"),
        vertex_count: int = Form(2000),
        seed: int = Form(42),
        gpu_target: str = Form(...),
        owner_id: str = Depends(require_user),
    ):
        target = validate_gpu(gpu_target)
        if not MIN_VERTICES <= vertex_count <= MAX_VERTICES:
            raise HTTPException(422, "Вершин должно быть от 200 до 5000.")
        if not 0 <= seed <= 2**31 - 1:
            raise HTTPException(422, "Seed должен быть от 0 до 2147483647.")
        name = title.strip()[:100] or "LowPoly-модель"
        try:
            if len(options) > 4096:
                raise ValueError("Слишком много настроек.")
            advanced = image_options(json.loads(options))
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, str(exc)) from exc
        conditioned = None
        if prepared_id:
            if mode != "image" or source is not None:
                raise HTTPException(422, "Выберите подготовленное изображение без повторной загрузки.")
            preparation = db.get_job(prepared_id, owner_id)
            if not preparation or preparation["kind"] != JOB_KIND or preparation["status"] != "done" or preparation["payload"].get("mode") != "prepare":
                raise HTTPException(404, "Подготовленное изображение не найдено.")
            conditioned = prepared_path(settings.upload_dir, preparation["id"])
            if not conditioned.is_file():
                raise HTTPException(404, "Файл подготовленного изображения отсутствует.")
            if advanced["crop_padding"] != preparation["payload"]["image_options"]["crop_padding"]:
                raise HTTPException(409, "Изменился crop padding. Подготовьте изображение заново.")
        elif source is None:
            raise HTTPException(422, "Загрузите исходный файл.")
        extension = ".png" if conditioned else Path(source.filename or "").suffix.lower()
        if mode not in {"mesh", "image", "prepare"}:
            raise HTTPException(422, "Неизвестный режим 3D.")
        if mode == "mesh":
            if extension != ".glb":
                raise HTTPException(415, "Для ремешинга нужен .glb.")
            url = settings.comfyui_url if target == "rtx3090" else settings.comfyui_secondary_url
            if not await asyncio.to_thread(mesh3d_ready, ComfyUIClient(url)):
                raise HTTPException(503, f"На {target} не обнаружен узел LATO2Remesh.")
        else:
            if extension not in IMAGE_SUFFIXES:
                raise HTTPException(415, "Нужен PNG, JPEG или WebP.")
            if target != IMAGE_GPU:
                raise HTTPException(422, "Image-to-Mesh пока доступен только на RTX3090.")
            if not image_runtime_ready():
                raise HTTPException(503, "Установите оригинальную LATO.2 Image-to-Mesh по инструкции.")
        limit = MAX_INPUT_BYTES if mode == "mesh" else settings.max_image_upload_bytes

        job_id = uuid.uuid4().hex
        reserve_gpu(target, job_id)
        destination = settings.upload_dir / f"mesh3d_{job_id}{extension}"
        try:
            count = 0
            if conditioned:
                shutil.copyfile(conditioned, destination)
            else:
                with destination.open("wb") as stream:
                    while chunk := await source.read(1024 * 1024):
                        count += len(chunk)
                        if count > limit:
                            raise HTTPException(413, "Файл превышает лимит загрузки.")
                        stream.write(chunk)
            try:
                if mode == "mesh":
                    check_glb(destination)
                else:
                    await asyncio.to_thread(validate_image, destination)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc

            db.enqueue_job(
                job_id,
                JOB_KIND,
                {
                    "title": name, "mode": mode,
                    "mesh_source": str(destination),
                    "vertex_count": vertex_count,
                    "seed": seed,
                    "image_options": advanced,
                    "conditioned": conditioned is not None,
                },
                owner_id=owner_id,
                gpu_target=target,
            )
        except Exception:
            destination.unlink(missing_ok=True)
            release_gpu(target, job_id)
            raise
        finally:
            if source is not None:
                await source.close()
        return {"ok": True, "job_id": job_id, "gpu_target": target}

    @app.get("/api/mesh3d/prepared/{job_id}")
    async def mesh3d_prepared(job_id: str, owner_id: str = Depends(require_user)):
        job = db.get_job(job_id, owner_id)
        if not job or job["kind"] != JOB_KIND or job["status"] != "done" or job["payload"].get("mode") != "prepare":
            raise HTTPException(404, "Изображение ещё не готово.")
        location = prepared_path(settings.upload_dir, job["id"])
        if not location.is_file():
            raise HTTPException(404, "Изображение удалено.")
        return FileResponse(location, media_type="image/png", headers={"Cache-Control": "private, no-store"})

    @app.get("/api/mesh3d/assets/{asset_id}/file")
    async def mesh3d_file(
        asset_id: str,
        download: bool = False,
        owner_id: str = Depends(require_user),
    ):
        asset = db.get_mesh3d_asset(asset_id, owner_id)
        if not asset:
            raise HTTPException(404, "3D-модель не найдена.")
        location = (assets_dir() / asset["filename"]).resolve()
        if location.parent != assets_dir().resolve() or not location.is_file():
            raise HTTPException(404, "Файл 3D-модели отсутствует.")
        return FileResponse(
            location, media_type="model/gltf-binary",
            filename=f"{asset['title'][:45].replace('/', '-')}_{asset_id[:8]}.glb",
            content_disposition_type="attachment" if download else "inline",
        )

    @app.delete("/api/mesh3d/assets/{asset_id}")
    async def mesh3d_delete(asset_id: str, owner_id: str = Depends(require_user)):
        asset = db.get_mesh3d_asset(asset_id, owner_id)
        if not asset:
            raise HTTPException(404, "3D-модель не найдена.")
        if not db.delete_mesh3d_asset(asset_id, owner_id):
            raise HTTPException(409, "Не удалось удалить модель.")
        remove_asset_files(asset["filename"])
        return {"ok": True}
