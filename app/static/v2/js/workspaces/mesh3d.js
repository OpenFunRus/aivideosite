(() => {
  "use strict";
  const api = window.AIVideoV2;
  if (!api) return;
  const { qs, fetchJson, showToast, escapeHtml } = api;
  const root = qs('[data-v2-view="mesh3d"]');
  if (!root) return;

  const form = qs("#mesh3d-form");
  const count = qs("#mesh3d-count");
  const countLabel = qs("#mesh3d-count-label");
  const file = qs("#mesh3d-file");
  const submit = qs("#mesh3d-submit");
  const status = qs("#mesh3d-submit-status");
  const jobs = qs("#mesh3d-jobs");
  const assets = qs("#mesh3d-assets");
  const buttons = Array.from(root.querySelectorAll("[data-mesh3d-gpu]"));
  const modes = Array.from(root.querySelectorAll("[data-mesh3d-mode]"));
  let mode = "mesh";
  let imageReady = false;
  let slots = new Map();
  let selected = "";
  let submitting = false;
  let polling = false;
  let loading = false;

  count.addEventListener("input", () => { countLabel.textContent = count.value; });

  const setSubmitState = () => {
    submit.disabled = submitting || !selected || !file.files?.length || (mode === "image" && !imageReady);
  };
  file.addEventListener("change", setSubmitState);

  const renderSlots = () => {
    for (const button of buttons) {
      const target = button.dataset.mesh3dGpu;
      const slot = slots.get(target);
      const supported = mode === "mesh" || (target === "rtx3090" && imageReady);
      const available = !!slot?.available && supported;
      button.disabled = !available || submitting;
      button.classList.toggle("available", available);
      if (!available && selected === target) selected = "";
      button.classList.toggle("chosen", selected === target);
      const label = button.querySelector("small");
      if (label) label.textContent = !supported
        ? (target === "rtx2080" ? "Image-to-Mesh пока только на RTX 3090" : "Image-to-Mesh не установлен")
        : available ? "Свободна · нажмите для выбора" : String(slot?.reason || "Занята / недоступна").slice(0, 110);
    }
    qs("#mesh3d-info").textContent = mode === "mesh"
      ? "LATO.2 Remesh · геометрия без текстур и скелета."
      : imageReady ? "Image-to-Mesh · один ракурс; форма с обратной стороны генерируется."
                   : "Установите оригинальную LATO.2 Image-to-Mesh по инструкции на сервере.";
    setSubmitState();
  };
  modes.forEach(button => button.addEventListener("click", () => {
    if (submitting) return;
    mode = button.dataset.mesh3dMode;
    modes.forEach(b => {
      b.classList.toggle("active", b === button);
      b.setAttribute("aria-pressed", String(b === button));
    });
    file.value = "";
    selected = "";
    file.accept = mode === "mesh" ? ".glb,model/gltf-binary" : ".png,.jpg,.jpeg,.webp";
    qs("#mesh3d-file-label").textContent = mode === "mesh" ? "Исходный GLB" : "Изображение объекта";
    qs("#mesh3d-file-help").textContent = mode === "mesh" ? "GLB до 100 МиБ." : "PNG, JPEG или WebP · одно изображение, желательно на простом фоне.";
    renderSlots();
    refreshData();
    updateSlots();
  }));

  const updateSlots = async () => {
    if (polling) return;
    polling = true;
    try {
      const data = await fetchJson("/api/v2/gpu-slots");
      slots = new Map((data.slots || []).map(s => [String(s.target), s]));
      renderSlots();
    } catch (error) {
      selected = "";
      slots = new Map();
      buttons.forEach((b) => {
        b.disabled = true;
        b.classList.remove("chosen", "available");
        const label = b.querySelector("small");
        if (label) label.textContent = "Не удалось получить состояние GPU";
      });
    } finally {
      polling = false;
      setSubmitState();
    }
  };

  buttons.forEach((button) => {
    button.addEventListener("click", () => {
      if (button.disabled || submitting) return;
      selected = button.dataset.mesh3dGpu;
      buttons.forEach((b) => b.classList.toggle("chosen", b === button));
      setSubmitState();
    });
  });
  qs("#mesh3d-refresh").addEventListener("click", updateSlots);
  qs("#mesh3d-refresh-jobs").addEventListener("click", refreshData);

  const fmtDate = (text) => {
    const date = new Date(text || "");
    return Number.isNaN(date.getTime()) ? "" : date.toLocaleString("ru-RU");
  };
  const displayState = (job) => {
    return ({
      queued: "В очереди", running: "Генерация", done: "Готово",
      failed: "Ошибка", canceled: "Отменено",
    })[job.status] || job.status;
  };
  const renderJobs = (items) => {
    jobs.innerHTML = items.length ? items.map((job) => {
      const p = Math.max(0, Math.min(100, Number(job.progress) || 0));
      const title = job.payload?.title || "LowPoly-модель";
      const error = job.error ? '<small class="mesh3d-error">' + escapeHtml(String(job.error).slice(0, 260)) + '</small>' : "";
      const active = job.status === "running" || job.status === "queued";
      return '<div class="mesh3d-list-item" data-mesh3d-job="' + escapeHtml(job.id) + '">' +
        '<div style="min-width:0;flex:1"><strong>' + escapeHtml(title) + '</strong>' +
        '<small>' + (job.payload?.mode === "image" ? "Image → LowPoly" : "GLB → LowPoly") + ' · ' + escapeHtml(displayState(job)) + ' · ' + escapeHtml(job.gpu_target || "") +
        ' · ' + escapeHtml(fmtDate(job.created_at)) + '</small>' +
        '<small>' + escapeHtml(job.stage || "") + '</small>' + error +
        (active ? '<div class="mesh3d-progress"><span style="width:' + p + '%"></span></div>' : "") +
        '</div><div class="mesh3d-item-actions">' +
        (job.status === "queued" ? '<button data-mesh3d-action="cancel">Отменить ожидание</button>' :
        job.status === "failed" ? '<button data-mesh3d-action="retry">Повторить</button>' : "") +
        (!active ? '<button data-mesh3d-action="dismiss">Убрать</button>' : "") +
        '</div></div>';
    }).join("") : '<p class="mesh3d-empty">Задач пока нет.</p>';
  };
  const renderAssets = (items) => {
    qs("#mesh3d-assets-count").textContent = items.length + " моделей";
    assets.innerHTML = items.length ? items.map((item) =>
      '<div class="mesh3d-list-item" data-mesh3d-asset="' + escapeHtml(item.id) + '">' +
      '<div><strong>' + escapeHtml(item.title) + '</strong><small>' +
      'Цель: ' + escapeHtml(String(item.vertices)) + ' вершин · seed ' + escapeHtml(String(item.seed)) +
      ' · ' + escapeHtml(fmtDate(item.created_at)) + '</small></div>' +
      '<div class="mesh3d-item-actions"><a href="' + escapeHtml(item.url) + '?download=true">Скачать GLB</a>' +
      '<button data-mesh3d-action="delete-asset">Удалить</button></div></div>'
    ).join("") : '<p class="mesh3d-empty">Готовые GLB появятся после обработки.</p>';
  };

  async function refreshData() {
    if (loading) return;
    loading = true;
    try {
      const data = await fetchJson("/api/mesh3d/state");
      imageReady = data.image_ready === true;
      renderSlots();
      renderJobs(data.jobs || []);
      renderAssets(data.assets || []);
    } catch (error) {
      status.textContent = error.message;
    } finally {
      loading = false;
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (submitting || !selected || !file.files?.length) return;
    const target = selected;
    const data = new FormData(form);
    data.set("gpu_target", target);
    data.set("mode", mode);
    submitting = true;
    status.textContent = "Загружаем исходник и резервируем GPU…";
    setSubmitState();
    try {
      const result = await fetchJson("/api/mesh3d/generate", { method: "POST", body: data });
      status.textContent = "Задание " + String(result.job_id || "").slice(0, 8) + " добавлено в очередь.";
      showToast("3D-генерация запущена на " + target.toUpperCase());
      file.value = "";
      selected = "";
      await refreshData();
    } catch (error) {
      status.textContent = error.message;
      showToast("3D: " + error.message, "error");
    } finally {
      submitting = false;
      await updateSlots();
      setSubmitState();
    }
  });

  root.addEventListener("click", async (event) => {
    const action = event.target.closest("[data-mesh3d-action]");
    if (!action) return;
    const command = action.dataset.mesh3dAction;
    const jobId = action.closest("[data-mesh3d-job]")?.dataset.mesh3dJob;
    const assetId = action.closest("[data-mesh3d-asset]")?.dataset.mesh3dAsset;
    if (command === "delete-asset" && !confirm("Удалить GLB из библиотеки?")) return;
    action.disabled = true;
    try {
      if (command === "delete-asset" && assetId)
        await fetchJson("/api/mesh3d/assets/" + encodeURIComponent(assetId), {method:"DELETE"});
      else if (command === "cancel" && jobId)
        await fetchJson("/api/jobs/" + encodeURIComponent(jobId) + "/cancel", {method:"POST"});
      else if (command === "retry" && jobId)
        await fetchJson("/api/jobs/" + encodeURIComponent(jobId) + "/retry", {method:"POST"});
      else if (command === "dismiss" && jobId)
        await fetchJson("/api/jobs/" + encodeURIComponent(jobId), {method:"DELETE"});
      await refreshData();
      await updateSlots();
    } catch (error) {
      showToast("3D: " + error.message, "error");
    } finally {
      action.disabled = false;
    }
  });

  window.addEventListener("v2:viewchange", (event) => {
    if (event.detail?.view === "mesh3d") {
      refreshData();
      updateSlots();
    }
  });
  setInterval(() => {
    if (api.state.view === "mesh3d") {
      refreshData();
      updateSlots();
    }
  }, 4000);
  setSubmitState();
})();
